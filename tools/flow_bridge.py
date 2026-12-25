"""Host-side bridge: generate images or videos in Google Flow through the user's logged-in ego-browser.

Maintains a bounded pool of persistent ego-browser TaskSpaces so queued and back-to-back
requests reuse open Flow tabs directly without repeatedly opening and closing browser spaces.

Run on the Windows HOST (not in Docker):  python tools/flow_bridge.py
Self-check (no network):                  python tools/flow_bridge.py --selftest
"""
from __future__ import annotations

import atexit
import base64
import binascii
import collections
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST, PORT = "127.0.0.1", 18701
RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4")
VIDEO_RATIOS = ("16:9", "9:16")
MAX_PROMPT = 4000
MAX_REF_IMAGES = 4
MAX_REF_IMAGE_BYTES = 20 * 1024 * 1024
MAX_REF_TOTAL_BYTES = 50 * 1024 * 1024
MAX_BODY = 80 * 1024 * 1024
REF_IMAGE_MIMES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/avif": ".avif",
}
DEFAULT_PROFILES = "flow_01,flow_02,flow_03"
DEFAULT_MAX_CONCURRENCY = 4
DEFAULT_MAX_PER_PROFILE = 2
DEFAULT_MAX_QUEUE = 128
DEFAULT_QUEUE_TIMEOUT = 900
DEFAULT_SPACE_IDLE_TTL = 60
DEFAULT_MAX_JOBS_PER_SPACE = 50
DEFAULT_PROFILES_CACHE_TTL = 5.0
DEFAULT_PROFILE_COOLDOWN = 120

EGO_START_LOCK = threading.Lock()
_PROFILES_LOCK = threading.Lock()
_PROFILES_INFLIGHT: tuple[threading.Event, list] | None = None
_PROFILES_CACHE: tuple[float, list[dict]] | None = None

# Auto moves to the next profile only for these: nothing was generated or charged.
SWITCH = ("not_signed_in", "no_access", "no_profile", "no_credits")
NO_PROFILE = "no Flow profile is selected: tick at least one in the admin UI under Flow accounts"
NO_CREDITS = re.compile(r"(?:not|n't) (?:have )?enough (?:\w+ )?credits|insufficient (?:\w+ )?credits"
                        r"|out of (?:\w+ )?credits|không (?:có )?đủ (?:số )?tín dụng|hết tín dụng")
RATE_LIMIT = re.compile(r"đạt đến giới hạn|đạt giới hạn|vượt quá giới hạn|giới hạn.{0,40}mô hình"
                        r"|hạn mức|còn 0 lượt|còn 0 ảnh|hết lượt tạo|chuyển sang.{0,40}mô hình khác|chuyển sang.{0,30}nano banana"
                        r"|daily limit|usage limit|rate limit|daily image generation quota|quota for|0 images left"
                        r"|reached (?:your |the )?limit|limit reached"
                        r"|switch to (?:another model|nano banana)|try again later")
TAKEOVER = re.compile(r"control of this task space is with the user|takeover in the browser")
POLICY = re.compile(r"polic|guideline|violat|chính sách|vi phạm|nguyên tắc")
FAILURE = re.compile(r"something went wrong|\berror\b|\bfail(?:ed|ure|s)?\b"
                     r"|(?<!xin )\blỗi\b|không thành công|thất bại")
CANNOT = re.compile(r"\bcan't\b|\bcannot\b|\bunable\b|không thể")

# Persistent ego-browser worker daemon: keeps one TaskSpace + Flow page alive across
# sequential jobs and exposes a localhost-only authenticated HTTP control socket.
WORKER_SCRIPT = r"""
const http = await import("node:http");
const fs = await import("node:fs/promises");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const fail = (flow, message) => { throw Object.assign(new Error(message), { flow }); };

let task = null;
let page = null;
const box = 'loc=css:[contenteditable="true"]';
const skip = "loc=role:button[name='Skip']";
const FAILED = /generation failed|failed to generate|(couldn't|could not|unable to) generate|something went wrong|violat|policy|không thể tạo|không thành công|đã xảy ra lỗi|vi phạm|chính sách/i;

async function ensureComposer(forceHome) {
  const curUrl = await page.url().catch(() => "");
  if (forceHome || !curUrl.startsWith("https://flow.google.com") || curUrl.includes("/project/")) {
    await page.goto("https://flow.google.com");
    try {
      await page.waitForSelector(skip, { timeout: 3000 });
      await page.click(skip);
    } catch {}
  }
  try {
    await page.waitForSelector(box, { timeout: 30000 });
  } catch {
    if (new URL(await page.url()).hostname === "accounts.google.com")
      fail("not_signed_in", "not signed in to Google");
    fail("no_access", "no access to Google Flow (the composer never appeared)");
  }
}

async function runOne(job) {
  let approved = false, credits = null, reply = "";
  const KIND = job.kind;
  const RATIO = job.ratio;
  const TEXT = job.text;
  const OUT = job.out;
  const REF_FILES = job.refFiles || [];
  const TIMEOUT = job.timeout || 240;
  const deadline = Date.now() + TIMEOUT * 1000;
  try {
    await ensureComposer(!!job.reset);
    if (REF_FILES.length > 0) {
      const uploadBtn = 'loc=css:button.add-ingredient-button';
      try {
        await page.waitForSelector(uploadBtn, { timeout: 10000 });
      } catch {
        fail("error", "Flow composer upload button not found");
      }
      const chooserPromise = page.waitForFileChooser({ timeout: 15000 });
      await page.click(uploadBtn);
      const chooser = await chooserPromise;
      const uploadReceipt = await chooser.setFiles(REF_FILES);
      if (uploadReceipt && uploadReceipt.dialog) {
        await page.acceptDialog().catch(() => {});
      }
      try {
        await page.waitForFunction((expected) => {
          const chips = [...document.querySelectorAll("flow-static-image-chip img.chip-image")];
          if (chips.length < expected) return false;
          if (!chips.every((img) => img.complete && img.naturalWidth > 0)) return false;
          const bar = document.querySelector("flow-ingredient-bar");
          if (bar && bar.querySelector('mat-spinner, mat-progress-spinner, [role="progressbar"]')) return false;
          return true;
        }, REF_FILES.length, { timeout: 30000 });
      } catch {
        fail("error", "Timed out waiting for reference images to attach in Flow");
      }
      await sleep(500);
    }
    await page.click(box);
    await page.keyboard.insertText(TEXT);
    const before = await page.evaluate(() => [...document.images].map((i) => i.src));
    await page.click('loc=css:button[aria-label="Start generation"], button[aria-label="Bắt đầu tạo"]');
    const tail = async () => " | page: " + await page.evaluate(() => document.body.innerText.slice(-300));
    const probe = () => page.evaluate(() => {
      if (!location.pathname.includes("/project/")) return null;
      const norm = (s) => (s || "").normalize("NFC").replace(/\u2019/g, "'").trim();
      const labels = [...document.querySelectorAll("button[aria-label]")]
        .map((b) => b.getAttribute("aria-label").normalize("NFC"));
      const a2uiReplies = [...document.querySelectorAll("flow-chat-feed flow-a2ui-message-renderer")]
        .map((r) => norm(r.innerText)).filter(Boolean);
      const feedEl = document.querySelector("flow-chat-feed");
      let fallbackReply = "";
      if (!a2uiReplies.length && feedEl) {
        const nodes = [...feedEl.querySelectorAll(
          "flow-model-message, [class*='model'], [class*='assistant'], .markdown, p"
        )].map((n) => norm(n.innerText)).filter(Boolean);
        fallbackReply = nodes.at(-1) || norm(feedEl.innerText).slice(-500);
      }
      const pageTail = norm(document.body.innerText).slice(-450);
      const limitHint = /giới hạn|hạn mức|còn 0 lượt|còn 0 ảnh|hết lượt tạo|chuyển sang.*nano banana|switch to.*nano banana|daily limit|usage limit|reached.*limit|0 images left|daily image generation quota/i.test(pageTail);
      const group = [...document.querySelectorAll('[role="radiogroup"], mat-radio-group')]
        .find((g) => /Từ chối|\bReject\b/.test(norm(g.innerText)));
      let el = group;
      for (let i = 0; i < 3 && el?.parentElement && !/tín dụng|credit/i.test(norm(el.innerText)); i++) el = el.parentElement;
      const tiles = [...document.querySelectorAll("flow-video-tile")];
      return {
        idle: labels.some((l) => l === "Start generation" || l === "Bắt đầu tạo") &&
          !labels.some((l) => l === "Stop" || l === "Dừng"),
        reply: a2uiReplies.at(-1) || fallbackReply || (limitHint ? pageTail : ""),
        limitHint,
        question: el ? norm(el.innerText) : null,
        vi: !!group && norm(group.innerText).includes("Từ chối"),
        tiles: tiles.length,
        tileText: norm(tiles.map((t) => t.innerText).join(" ")),
        thumbnail: !!document.querySelector("flow-video-tile img.thumbnail"),
      };
    });
    const grace = KIND === "video" ? 15000 : 12000;
    let idleSince = null;
    const playerSrc = () => page.evaluate(() => {
      const url = document.querySelector("flow-video-tile video")?.currentSrc;
      return url && url.startsWith("https://flow.google.com/asb/") ? url : null;
    });
    const findVideo = async () => {
      const playing = await playerSrc();
      if (playing) return playing;
      const at = await page.evaluate(() => {
        if (!location.pathname.includes("/project/")) return null;
        const tile = document.querySelector("flow-video-tile img.thumbnail")?.closest("flow-video-tile");
        if (!tile) return null;
        tile.scrollIntoView({ block: "center" });
        const r = tile.getBoundingClientRect();
        return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
      });
      if (!at) return null;
      await page.mouse.click(at.x, at.y);
      await sleep(3000);
      return await playerSrc();
    };
    const findImage = (allowLooseRatio = false) => {
      const [w, h] = RATIO.split(":").map(Number);
      return page.evaluate(({ before, want, hasRefs, allowLooseRatio }) => {
        if (!location.pathname.includes("/project/")) return null;
        const matchesAsb = (i) =>
          i.complete && Math.max(i.naturalWidth, i.naturalHeight) > 300 &&
          i.src.startsWith("https://flow.google.com/asb/") && !before.includes(i.src);
        const matchesRatio = (i) => Math.abs(i.naturalWidth / i.naturalHeight / want - 1) < 0.08;
        const a2uiImgs = [...document.querySelectorAll("flow-a2ui-message-renderer img")];
        const a2uiHit = a2uiImgs.find((i) => matchesAsb(i) && matchesRatio(i)) ||
          (allowLooseRatio ? a2uiImgs.find((i) => matchesAsb(i)) : null);
        if (a2uiHit) return a2uiHit.src;
        if (hasRefs) return null;
        const hit = [...document.images].find((i) => matchesAsb(i) && matchesRatio(i));
        return hit ? hit.src : null;
      }, { before, want: w / h, hasRefs: REF_FILES.length > 0, allowLooseRatio });
    };
    const waitForMedia = async () => {
      while (Date.now() < deadline) {
        await sleep(2000);
        const state = await probe();
        if (!state) continue;
        reply = state.reply || reply;
        if (state.question && !approved) {
          idleSince = null;
          if (KIND !== "video") continue;
          const question = state.question;
          const videos = [...question.matchAll(/(?<![\d.,])(\d+(?:[.,]\d+)?)\s*video/gi)].map((m) => m[1]);
          const price = question.match(/(\d+(?:[.,]\d+)?)\s*(?:tín dụng|credit)/i);
          if (!price || !videos.length || videos.some((n) => n !== "1")) {
            await page.click(`loc=role:radio[name="${state.vi ? "Từ chối" : "Reject"}"]`);
            fail("error", "Rejected the spend approval: " + question.slice(0, 600));
          }
          approved = true;
          credits = Number(price[1].replace(",", "."));
          await page.click(`loc=role:radio[name="${state.vi ? "Phê duyệt" : "Approve"}"]`);
          continue;
        }
        const src = await (KIND === "video" ? findVideo() : findImage(false));
        if (src) return src;
        if (!state.idle) { idleSince = null; continue; }
        if (state.limitHint && !approved && !state.tiles) {
          fail("declined", "Flow model limit reached");
        }
        idleSince ??= Date.now();
        if (Date.now() - idleSince < grace || state.thumbnail) continue;
        if (KIND === "image" && REF_FILES.length > 0) {
          const loose = await findImage(true);
          if (loose) return loose;
        }
        if (!approved && !state.tiles) {
          if (state.reply) fail("declined", "Flow did not start a generation");
        } else if (FAILED.test(state.reply + " " + state.tileText)) {
          reply = state.reply || state.tileText;
          fail("failed", "Flow reported that the generation failed");
        }
      }
      fail("timeout", `Timed out waiting for the generated ${KIND}` + (reply ? "" : await tail()));
    };
    const src = await waitForMedia();
    if (KIND === "video") {
      const p2 = await task.newPage();
      try {
        await p2.goto(src, { timeout: 30000 });
        const res = await p2.fetch(await p2.url(), { saveAs: OUT, timeout: 120000 });
        if (!res.ok) throw new Error("Video download failed: HTTP " + res.status);
      } finally {
        await p2.close().catch(() => {});
      }
      return { mime: "video/mp4", credits };
    }
    const fullSrc = src.replace(/=s\d+[^/]*$/, "=s0");
    const dataUrl = await page.evaluate(async ({ primary, fallback }) => {
      let res = await fetch(primary, { credentials: "include" });
      if (!res.ok && fallback && fallback !== primary) {
        res = await fetch(fallback, { credentials: "include" });
      }
      if (!res.ok) throw new Error("Image download failed: HTTP " + res.status);
      const blob = await res.blob();
      return await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
      });
    }, { primary: fullSrc, fallback: src });
    const [head, b64] = dataUrl.split(",", 2);
    await fs.writeFile(OUT, Buffer.from(b64, "base64"));
    return { mime: head.slice(5).split(";")[0] };
  } catch (err) {
    return {
      error: String((err && err.message) || err),
      code: (err && err.flow) || "error",
      reply: reply.slice(0, 600),
      credits,
      approved,
    };
  }
}

try {
  const profile = (await profiles()).find((p) => p.name === PROFILE && !p.isDefault);
  if (!profile) fail("no_profile", "ego-browser profile not found: " + PROFILE);
  task = await createTaskSpace(SPACE, { profileId: profile.id });
  page = task.page("p1");
  await ensureComposer(true);
} catch (err) {
  if (task) await task.finish({ keep: [] }).catch(() => {});
  await fs.writeFile(PORT_FILE, JSON.stringify({
    error: String((err && err.message) || err),
    code: (err && err.flow) || "error",
  }), "utf8");
  process.exit(1);
}

const srv = http.createServer(async (req, res) => {
  if (req.headers["x-worker-secret"] !== SECRET) {
    res.writeHead(401, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error: "unauthorized" }));
    return;
  }
  const chunks = [];
  for await (const c of req) chunks.push(c);
  let body = {};
  try { body = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}"); } catch {}
  if (body.op === "ping") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ ok: true }));
    return;
  }
  if (body.op === "quit") {
    if (task) await task.finish({ keep: [] }).catch(() => {});
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ bye: true }));
    srv.close();
    process.exit(0);
    return;
  }
  if (body.op === "run") {
    const result = await runOne(body);
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify(result));
    return;
  }
  res.writeHead(404, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ error: "unknown op" }));
});
await new Promise((r) => srv.listen(0, "127.0.0.1", r));
await fs.writeFile(PORT_FILE, JSON.stringify({ port: srv.address().port }), "utf8");
await new Promise(() => {});
"""

CLEANUP = r"""
const task = await useTaskSpace(SPACE);
await task.finish({ keep: [] });
"""

# Lists profiles only: no task space, so no profile is opened or signed in to.
PROFILES_SCRIPT = r"""
const fs = await import("node:fs/promises");
const list = (await profiles()).map((p) => ({ id: p.id, name: p.name, isDefault: !!p.isDefault }));
await fs.writeFile(OUT, JSON.stringify(list), "utf8");
"""


def ego_profiles(max_age: float = 0.0) -> list[dict]:
    """Query ego-browser profiles; coalesces simultaneous in-flight calls and supports short TTL."""
    global _PROFILES_INFLIGHT, _PROFILES_CACHE
    with _PROFILES_LOCK:
        if max_age > 0 and _PROFILES_CACHE is not None:
            ts, cached = _PROFILES_CACHE
            if time.monotonic() - ts <= max_age:
                return [dict(p) for p in cached]
        inflight = _PROFILES_INFLIGHT
        if inflight is None:
            event, box = threading.Event(), []
            _PROFILES_INFLIGHT = (event, box)
            leader = True
        else:
            event, box = inflight
            leader = False
    if not leader:
        event.wait()
        if isinstance(box[0], BaseException):
            raise box[0]
        return [dict(p) for p in box[0]]
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            out = Path(tmp, "profiles.json")
            output = run_ego(build_script(PROFILES_SCRIPT, OUT=out.as_posix()), tmp, 15)
            if not out.is_file():
                raise RuntimeError("ego-browser listed no profiles: " + output[-400:])
            result = json.loads(out.read_text(encoding="utf-8"))
        with _PROFILES_LOCK:
            _PROFILES_CACHE = (time.monotonic(), [dict(p) for p in result])
        box.append(result)
        return [dict(p) for p in result]
    except BaseException as exc:
        box.append(exc)
        raise
    finally:
        with _PROFILES_LOCK:
            _PROFILES_INFLIGHT = None
        event.set()


def flow_profiles(max_age: float = 0.0) -> list[dict]:
    """Live profiles marked with the saved selection (by id, so a rename keeps it), then missing ones.

    Nothing saved: FLOW_PROFILES names. An unreadable selection file selects nothing.
    """
    try:
        saved = [{"id": str(p["id"]), "name": str(p["name"])}
                 for p in json.loads(SELECTION.read_text(encoding="utf-8"))["selected"]]
        key = "id"
    except FileNotFoundError:
        saved, key = [{"id": None, "name": name} for name in PROFILES], "name"
    except (OSError, ValueError, KeyError, TypeError):
        saved, key = [], "id"
    wanted = {p[key] for p in saved}
    # The default profile is never usable.
    raw_profiles = ego_profiles(max_age=max_age) if max_age > 0 else ego_profiles()
    live = [{**p, "selected": not p["isDefault"] and p[key] in wanted, "missing": False}
            for p in sorted(raw_profiles, key=lambda p: p["name"].casefold())]  # listed order = Auto order
    found = {p[key] for p in live}
    return live + [{**p, "isDefault": False, "selected": True, "missing": True}
                   for p in saved if p[key] not in found]


def selected_profiles(max_age: float = 0.0) -> list[str]:
    """Names usable right now, in listed order."""
    return [p["name"] for p in flow_profiles(max_age=max_age) if p["selected"] and not p["missing"]]


def build_script(body: str, **values) -> str:
    """Inputs enter the script only as JSON literals (ASCII-escaped), never as code."""
    return "".join(f"const {k} = {json.dumps(v)};\n" for k, v in values.items()) + body


def ego_dirs() -> list[Path]:
    """Where ego lite may be installed: registry entries, then the standard folders (Windows)."""
    if os.name != "nt":
        return []
    import winreg
    found = []
    current = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key, value in ((rf"{current}\App Paths\ego.exe", ""),
                           (rf"{current}\Uninstall\Citro Labs ego lite", "InstallLocation")):
            try:
                with winreg.OpenKey(hive, key) as opened:
                    text = str(winreg.QueryValueEx(opened, value)[0]).strip('"')
            except OSError:
                continue
            if text:
                found.append(Path(text) if value else Path(text).parent)
    return found + [Path(os.environ[name], "Citro Labs", "ego lite", "Application")
                    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA") if os.environ.get(name)]


def find_ego() -> str | None:
    """ego-browser from PATH, else from the install. Resolved per call, so upgrades keep working."""
    exe = shutil.which("ego-browser")
    if exe or os.name != "nt":
        return exe
    candidates = [Path.home() / ".local/share/ego/active_version_dir/ego-browser.exe"]
    for base in ego_dirs():
        versions = sorted((p for p in base.glob("*") if re.fullmatch(r"\d+(\.\d+)+", p.name)),
                          key=lambda p: [int(n) for n in p.name.split(".")], reverse=True)
        candidates += [folder / "ego-browser.exe" for folder in (base / "Current", *versions)]
    return next((str(p) for p in candidates if p.is_file()), None)


def start_ego_lite() -> None:
    """Open ego lite when it is installed and not running."""
    with EGO_START_LOCK:
        app = next((p / "ego.exe" for p in ego_dirs() if (p / "ego.exe").is_file()), None)
        if not app:
            return
        running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ego.exe", "/NH"], capture_output=True,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        if b"ego.exe" not in running.stdout.lower():
            os.startfile(app)
            time.sleep(5)


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        proc.kill()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass


def run_ego(script: str, workdir: str, timeout: float) -> str:
    """Run one ego-browser round; return its output. Kills the process tree on timeout."""
    exe = find_ego()
    if not exe:
        raise RuntimeError("ego-browser not found: install ego lite from https://lite.ego.app/")
    start_ego_lite()
    cmd = [exe, "nodejs"]
    if exe.lower().endswith((".cmd", ".bat")):
        cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/c", *cmd]
    path = Path(workdir, f"round-{uuid.uuid4().hex}.mjs")
    path.write_text(script, encoding="utf-8")
    log = path.with_suffix(".log")
    with path.open("rb") as stdin, log.open("wb") as out:
        proc = subprocess.Popen(cmd, stdin=stdin, stdout=out, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired:
            _kill_proc_tree(proc)
            raise RuntimeError("ego-browser timed out") from None
    return log.read_text(encoding="utf-8", errors="replace")


def classify(code: str, reply: str, message: str = "") -> tuple[int, str]:
    """HTTP status and message for a failed attempt; reply is Flow's own text."""
    if TAKEOVER.search(message.lower()):
        return 503, message
    if code in ("not_signed_in", "no_access", "no_profile"):
        return 503, message
    if code == "timeout":
        return 504, message + (f" | last Flow reply: {reply}" if reply else "")
    if code not in ("declined", "failed"):
        return 502, message
    text = unicodedata.normalize("NFC", reply).lower().replace("\u2019", "'")
    status = next((status for pattern, status in ((NO_CREDITS, 402), (RATE_LIMIT, 402), (POLICY, 400),
                                                  (FAILURE, 502), (CANNOT, 400))
                   if pattern.search(text)), 502)
    return status, f"{message}: {reply}"


def build_text(prompt: str, ratio: str, kind: str, duration: int | None, resolution: str | None,
               background: str | None = None) -> str:
    if kind == "video":
        return f"create 1 video {duration} seconds, {ratio}, {resolution}. {prompt}"
    if background == "transparent":
        return (f"Create 1 image using Nano Banana 3 with a fully transparent background "
                f"(no background, isolated subject on transparent alpha PNG): {prompt}, aspect ratio {ratio}")
    if background == "opaque":
        return f"Tạo đúng 1 hình ảnh có nền đầy đủ (không trong suốt): {prompt}, tỉ lệ {ratio}"
    return f"Tạo đúng 1 hình ảnh: {prompt}, tỉ lệ {ratio}"


def parse_images(raw: object) -> tuple[tuple[bytes, str], ...]:
    """Validate optional base64 image data URLs -> immutable tuple of (decoded_bytes, ext)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError("images must be a list of image data URLs")
    if len(raw) > MAX_REF_IMAGES:
        raise ValueError(f"images supports at most {MAX_REF_IMAGES} reference images")
    parsed: list[tuple[bytes, str]] = []
    total_bytes = 0
    mib = 1024 * 1024
    for idx, item in enumerate(raw):
        if not isinstance(item, str):
            raise ValueError(f"images[{idx}] must be an image data URL string")
        head, sep, b64 = item.partition(";base64,")
        if not sep or not head.startswith("data:"):
            raise ValueError(f"images[{idx}] must be a base64 image data URL")
        mime = head[5:].strip().lower()
        ext = REF_IMAGE_MIMES.get(mime)
        if not ext:
            raise ValueError(f"images[{idx}] unsupported image MIME type: {mime or 'empty'}")
        try:
            decoded = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"images[{idx}] invalid base64 payload") from exc
        if not decoded:
            raise ValueError(f"images[{idx}] image data is empty")
        if len(decoded) > MAX_REF_IMAGE_BYTES:
            raise ValueError(f"images[{idx}] exceeds {MAX_REF_IMAGE_BYTES // mib} MiB limit")
        total_bytes += len(decoded)
        if total_bytes > MAX_REF_TOTAL_BYTES:
            raise ValueError(f"total reference image size exceeds {MAX_REF_TOTAL_BYTES // mib} MiB limit")
        parsed.append((decoded, ext))
    return tuple(parsed)


class SpaceBootError(RuntimeError):
    """Raised when a persistent Flow TaskSpace fails to boot (carries Flow outcome code)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class SpaceWorker:
    """One persistent ego-browser TaskSpace worker process bound to a single Google Flow profile."""

    def __init__(self, profile: str, boot_timeout: float = 55.0) -> None:
        self.profile = profile
        self.space = f"flow-pool-{uuid.uuid4().hex}"
        self.secret = secrets.token_hex(24)
        self.workdir = tempfile.mkdtemp(prefix="flow-space-")
        self.port: int = 0
        self.proc: subprocess.Popen | None = None
        self.jobs_run: int = 0
        self.last_used: float = time.monotonic()
        self.alive: bool = False
        self._closed: bool = False
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._boot(boot_timeout)

    def _boot(self, boot_timeout: float) -> None:
        exe = find_ego()
        if not exe:
            self._cleanup_dir()
            raise SpaceBootError("error", "ego-browser not found: install ego lite from https://lite.ego.app/")
        start_ego_lite()
        cmd = [exe, "nodejs"]
        if exe.lower().endswith((".cmd", ".bat")):
            cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/c", *cmd]
        port_file = Path(self.workdir, "port.json")
        script_file = Path(self.workdir, "worker.mjs")
        log_file = Path(self.workdir, "worker.log")
        script_file.write_text(
            build_script(
                WORKER_SCRIPT,
                PROFILE=self.profile,
                SPACE=self.space,
                PORT_FILE=port_file.as_posix(),
                SECRET=self.secret,
            ),
            encoding="utf-8",
        )
        with script_file.open("rb") as stdin, log_file.open("wb") as out:
            self.proc = subprocess.Popen(cmd, stdin=stdin, stdout=out, stderr=subprocess.STDOUT)

        deadline = time.monotonic() + boot_timeout
        while time.monotonic() < deadline:
            if port_file.is_file():
                try:
                    info = json.loads(port_file.read_text(encoding="utf-8"))
                except ValueError:
                    time.sleep(0.05)
                    continue
                if "port" in info:
                    self.port = int(info["port"])
                    self.alive = True
                    self.last_used = time.monotonic()
                    return
                code = str(info.get("code") or "error")
                err = str(info.get("error") or "failed to boot Flow TaskSpace")
                if TAKEOVER.search(err.lower()):
                    code = "no_access"
                self.close()
                raise SpaceBootError(code, err)
            if self.proc.poll() is not None:
                log_tail = ""
                if log_file.is_file():
                    log_tail = log_file.read_text(encoding="utf-8", errors="replace")[-400:]
                self.close()
                raise SpaceBootError("error", "ego-browser worker exited during boot: " + log_tail)
            time.sleep(0.1)

        self.close()
        raise SpaceBootError("timeout", "Timed out booting Flow TaskSpace")

    def _call(self, payload: dict, timeout: float) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Worker-Secret": self.secret,
            },
        )
        with self._opener.open(req, timeout=timeout) as resp:
            return json.load(resp)

    def run_job(
        self,
        prompt: str,
        ratio: str,
        timeout: int,
        kind: str,
        duration: int | None,
        resolution: str | None,
        images: Sequence[tuple[bytes, str]] = (),
        background: str | None = None,
    ) -> tuple[int, dict, str, bool]:
        """Run one job in this live TaskSpace. Returns (http_status, body, outcome_code, keep_alive)."""
        if not self.alive or (self.proc is not None and self.proc.poll() is not None):
            self.alive = False
            raise RuntimeError("Flow TaskSpace worker is not running")
        with tempfile.TemporaryDirectory(prefix="flow-job-", ignore_cleanup_errors=True) as job_tmp:
            out = Path(job_tmp, "media.bin")
            ref_files: list[str] = []
            for idx, (img_bytes, ext) in enumerate(images):
                ref_path = Path(job_tmp, f"ref-{idx}{ext}")
                ref_path.write_bytes(img_bytes)
                ref_files.append(ref_path.as_posix())
            payload = {
                "op": "run",
                "text": build_text(prompt, ratio, kind, duration, resolution, background),
                "ratio": ratio,
                "timeout": timeout,
                "kind": kind,
                "out": out.as_posix(),
                "refFiles": ref_files,
                "reset": self.jobs_run > 0,
            }
            try:
                result = self._call(payload, timeout=timeout + (240 if kind == "video" else 60))
            except Exception as exc:  # noqa: BLE001
                self.alive = False
                raise RuntimeError(f"Flow worker RPC failed: {exc}") from exc

            self.jobs_run += 1
            self.last_used = time.monotonic()

            if result.get("credits") is not None:
                print(f"flow {kind}: approved {result['credits']} credits", flush=True)
            if "error" in result:
                code = str(result.get("code") or "error")
                err_msg = str(result["error"])
                if TAKEOVER.search(err_msg.lower()):
                    code = "no_access"
                status, message = classify(code, str(result.get("reply") or ""), err_msg)
                if status == 402 and code in ("declined", "failed") and not result.get("approved"):
                    code = "no_credits"
                # Keep the warm TaskSpace only if the page itself is healthy (clean prompt refusal);
                # recycle on profile/auth/timeout/DOM errors so the next job gets a fresh space.
                keep = code == "declined" and status != 402
                if not keep:
                    self.alive = False
                return status, {"error": message}, code, keep

            if not out.is_file():
                self.alive = False
                raise RuntimeError("Flow worker returned success without writing media file")
            data = out.read_bytes()
            if kind == "video" and data[4:8] != b"ftyp":
                self.alive = False
                raise RuntimeError("downloaded file is not an MP4")
            body = {"b64": base64.b64encode(data).decode(), "mime": result["mime"]}
            if kind == "video":
                body["credits"] = result.get("credits")
            return 200, body, "ok", True

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.alive = False
        graceful = False
        if self.port and self.proc is not None and self.proc.poll() is None:
            try:
                self._call({"op": "quit"}, timeout=15)
                self.proc.wait(timeout=10)
                graceful = True
            except Exception:  # noqa: BLE001
                pass
        if self.proc is not None and self.proc.poll() is None:
            _kill_proc_tree(self.proc)
        if not graceful and self.port:
            try:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                    run_ego(build_script(CLEANUP, SPACE=self.space), tmp, 30)
            except Exception:  # noqa: BLE001
                pass
        self._cleanup_dir()

    def _cleanup_dir(self) -> None:
        shutil.rmtree(self.workdir, ignore_errors=True)


class SpacePool:
    """Persistent TaskSpace pool: keeps warm ego spaces alive while queued work or idle TTL remains."""

    def __init__(
        self,
        idle_ttl: float = DEFAULT_SPACE_IDLE_TTL,
        max_jobs_per_space: int = DEFAULT_MAX_JOBS_PER_SPACE,
        worker_factory: Callable[[str], SpaceWorker] = SpaceWorker,
        reaper_interval: float = 5.0,
    ) -> None:
        self.idle_ttl = max(0.0, float(idle_ttl))
        self.max_jobs_per_space = max(1, int(max_jobs_per_space))
        self._worker_factory = worker_factory
        self._lock = threading.Lock()
        self._idle: dict[str, list[SpaceWorker]] = {}
        self._checked_out: set[SpaceWorker] = set()
        self._stats = {
            "spaces_created": 0,
            "spaces_reused": 0,
            "spaces_closed": 0,
            "jobs_completed": 0,
            "jobs_failed": 0,
        }
        self._stop = threading.Event()
        self._reaper_interval = max(0.05, float(reaper_interval))
        self._reaper: threading.Thread | None = None
        self._waiter_check: Callable[[str], bool] = lambda _p: False

    def bind_waiter_check(self, fn: Callable[[str], bool]) -> None:
        self._waiter_check = fn

    def start_reaper(self) -> None:
        with self._lock:
            if self._reaper is not None and self._reaper.is_alive():
                return
            self._stop.clear()
            self._reaper = threading.Thread(target=self._reap_loop, name="flow-space-reaper", daemon=True)
            self._reaper.start()

    def has_warm(self, profile: str) -> bool:
        with self._lock:
            bucket = self._idle.get(profile)
            return bool(bucket)

    def checkout(self, profile: str) -> tuple[SpaceWorker, bool]:
        """Return (worker, reused). Reuses a live idle space for profile if one is warm."""
        while True:
            worker: SpaceWorker | None = None
            with self._lock:
                bucket = self._idle.get(profile)
                if bucket:
                    worker = bucket.pop()
                    if not bucket:
                        self._idle.pop(profile, None)
                    self._checked_out.add(worker)
            if worker is None:
                break
            proc = getattr(worker, "proc", None)
            if worker.alive and (proc is None or proc.poll() is None):
                with self._lock:
                    self._stats["spaces_reused"] += 1
                return worker, True
            self._discard_checked_out(worker)

        worker = self._worker_factory(profile)
        with self._lock:
            self._checked_out.add(worker)
            self._stats["spaces_created"] += 1
        return worker, False

    def checkin(self, worker: SpaceWorker, *, keep: bool, ok: bool) -> None:
        """Return a worker to the warm pool if healthy and still needed, else close asynchronously."""
        should_keep = False
        with self._lock:
            self._checked_out.discard(worker)
            if ok:
                self._stats["jobs_completed"] += 1
            else:
                self._stats["jobs_failed"] += 1
            if keep and worker.alive and worker.jobs_run < self.max_jobs_per_space:
                if self._waiter_check(worker.profile) or self.idle_ttl > 0:
                    worker.last_used = time.monotonic()
                    self._idle.setdefault(worker.profile, []).append(worker)
                    should_keep = True
        if not should_keep:
            self._close_async(worker)

    def _discard_checked_out(self, worker: SpaceWorker) -> None:
        with self._lock:
            self._checked_out.discard(worker)
        self._close_async(worker)

    def _close_async(self, worker: SpaceWorker) -> None:
        def _do() -> None:
            try:
                worker.close()
            finally:
                with self._lock:
                    self._stats["spaces_closed"] += 1

        threading.Thread(target=_do, name="flow-space-close", daemon=True).start()

    def reap_once(self) -> int:
        """Close idle workers past idle_ttl ONLY when no queued jobs are waiting for their profile."""
        now = time.monotonic()
        expired: list[SpaceWorker] = []
        with self._lock:
            for profile in list(self._idle):
                if self._waiter_check(profile):
                    continue
                kept: list[SpaceWorker] = []
                for w in self._idle[profile]:
                    proc = getattr(w, "proc", None)
                    dead = (not w.alive) or (proc is not None and proc.poll() is not None)
                    if dead or (now - w.last_used) >= self.idle_ttl:
                        expired.append(w)
                    else:
                        kept.append(w)
                if kept:
                    self._idle[profile] = kept
                else:
                    self._idle.pop(profile, None)
        for w in expired:
            try:
                w.close()
            finally:
                with self._lock:
                    self._stats["spaces_closed"] += 1
        return len(expired)

    def _reap_loop(self) -> None:
        while not self._stop.wait(self._reaper_interval):
            try:
                self.reap_once()
            except Exception:  # noqa: BLE001
                pass

    def snapshot(self) -> dict:
        with self._lock:
            warm = {p: len(ws) for p, ws in self._idle.items()}
            return {
                "warm_spaces_total": sum(warm.values()),
                "warm_spaces_by_profile": warm,
                "checked_out_spaces": len(self._checked_out),
                "idle_ttl_seconds": self.idle_ttl,
                "max_jobs_per_space": self.max_jobs_per_space,
                "stats": dict(self._stats),
            }

    def close_all(self) -> None:
        self._stop.set()
        to_close: list[SpaceWorker] = []
        with self._lock:
            for ws in self._idle.values():
                to_close.extend(ws)
            self._idle.clear()
            to_close.extend(self._checked_out)
            self._checked_out.clear()
        for w in to_close:
            try:
                w.close()
            finally:
                with self._lock:
                    self._stats["spaces_closed"] += 1


class _QueueWaiter:
    __slots__ = ("candidates", "event", "assigned", "cancelled")

    def __init__(self, candidates: list[str]) -> None:
        self.candidates = tuple(candidates)
        self.event = threading.Event()
        self.assigned: str | None = None
        self.cancelled = False


class FlowPool:
    """Bounded FIFO parallel slot scheduler across Flow profiles with warm-space affinity & cooldown."""

    def __init__(
        self,
        max_concurrency: int,
        max_per_profile: int,
        max_queue: int,
        warm_check: Callable[[str], bool] | None = None,
    ) -> None:
        self.max_concurrency = max(1, max_concurrency)
        self.max_per_profile = max(1, max_per_profile)
        self.max_queue = max(0, max_queue)
        self._warm_check = warm_check or (lambda _p: False)
        self._lock = threading.Lock()
        self._active_total = 0
        self._active_by_profile: dict[str, int] = {}
        self._cooldown_until: dict[str, float] = {}
        self._waiters: collections.deque[_QueueWaiter] = collections.deque()

    def set_warm_check(self, fn: Callable[[str], bool]) -> None:
        self._warm_check = fn

    def cooldown(self, profile: str, seconds: float) -> None:
        """Temporarily deprioritize a broken/rate-limited profile so bursts route to healthy ones."""
        if seconds <= 0:
            return
        until = time.monotonic() + float(seconds)
        with self._lock:
            self._cooldown_until[profile] = max(self._cooldown_until.get(profile, 0.0), until)

    def clear_cooldown(self, profile: str) -> None:
        with self._lock:
            self._cooldown_until.pop(profile, None)

    def has_waiting_for(self, profile: str) -> bool:
        with self._lock:
            return any(not w.cancelled and profile in w.candidates for w in self._waiters)

    def acquire(self, candidates: list[str], deadline: float) -> str | None:
        """Reserve a slot on the least-loaded eligible profile (FIFO fairness when queued)."""
        waiter: _QueueWaiter | None = None
        with self._lock:
            if not self._waiters:
                picked = self._pick(candidates)
                if picked is not None:
                    self._take(picked)
                    return picked
            if len(self._waiters) >= self.max_queue:
                raise OverflowError("Flow queue is full; retry later")
            waiter = _QueueWaiter(candidates)
            self._waiters.append(waiter)
            # In case a slot is free for our candidates even while an earlier waiter wants another profile:
            self._dispatch_locked()

        remaining = deadline - time.monotonic()
        if remaining > 0:
            waiter.event.wait(timeout=remaining)
        with self._lock:
            if waiter.assigned is not None:
                return waiter.assigned
            waiter.cancelled = True
            try:
                self._waiters.remove(waiter)
            except ValueError:
                pass
            return None

    def release(self, profile: str) -> None:
        with self._lock:
            self._active_total = max(0, self._active_total - 1)
            left = self._active_by_profile.get(profile, 1) - 1
            if left > 0:
                self._active_by_profile[profile] = left
            else:
                self._active_by_profile.pop(profile, None)
            self._dispatch_locked()

    def _dispatch_locked(self) -> None:
        """Wake eligible waiters in strict FIFO order while slots remain available."""
        if not self._waiters or self._active_total >= self.max_concurrency:
            return
        remaining: collections.deque[_QueueWaiter] = collections.deque()
        while self._waiters:
            w = self._waiters.popleft()
            if w.cancelled:
                continue
            picked = self._pick(w.candidates)
            if picked is not None:
                self._take(picked)
                w.assigned = picked
                w.event.set()
            else:
                remaining.append(w)
        self._waiters = remaining

    def _pick(self, candidates: Sequence[str]) -> str | None:
        if self._active_total >= self.max_concurrency:
            return None
        now = time.monotonic()
        # Clean up expired cooldowns
        for p in [k for k, v in self._cooldown_until.items() if v <= now]:
            self._cooldown_until.pop(p, None)
        # Prefer non-cooled profiles; only fall back to cooled ones if every candidate is on cooldown.
        healthy = [n for n in candidates if n not in self._cooldown_until]
        pool_candidates = healthy if healthy else list(candidates)
        best: str | None = None
        best_key: tuple[int, int, float] | None = None
        for name in pool_candidates:
            load = self._active_by_profile.get(name, 0)
            if load >= self.max_per_profile:
                continue
            warm_rank = 0 if self._warm_check(name) else 1
            cool_until = self._cooldown_until.get(name, 0.0)
            key = (load, warm_rank, cool_until)
            if best_key is None or key < best_key:
                best, best_key = name, key
                if key == (0, 0, 0.0):
                    break
        return best

    def _take(self, profile: str) -> None:
        self._active_total += 1
        self._active_by_profile[profile] = self._active_by_profile.get(profile, 0) + 1

    def snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            cooldowns = {
                k: round(v - now, 1)
                for k, v in self._cooldown_until.items()
                if v > now
            }
            return {
                "active_total": self._active_total,
                "active_by_profile": dict(self._active_by_profile),
                "waiting": len(self._waiters),
                "max_concurrency": self.max_concurrency,
                "max_per_profile": self.max_per_profile,
                "max_queue": self.max_queue,
                "cooldown_by_profile": cooldowns,
            }


def generate(prompt: str, ratio: str, timeout: int, kind: str, duration: int | None,
             resolution: str | None, profile: str,
             images: Sequence[tuple[bytes, str]] = (),
             background: str | None = None,
             space_pool: SpacePool | None = None) -> tuple[int, dict, str]:
    """One attempt on one profile using a persistent TaskSpace from space_pool."""
    sp = space_pool or SPACES
    try:
        worker, _reused = sp.checkout(profile)
    except SpaceBootError as exc:
        status, message = classify(exc.code, "", str(exc))
        return status, {"error": message}, exc.code
    keep = False
    ok = False
    try:
        status, body, code, keep = worker.run_job(
            prompt, ratio, timeout, kind, duration, resolution,
            images=images, background=background,
        )
        ok = status == 200
        return status, body, code
    except Exception as exc:  # noqa: BLE001
        keep = False
        return 502, {"error": str(exc)}, "error"
    finally:
        sp.checkin(worker, keep=keep, ok=ok)


class _LiveJobs:
    """Thread-safe registry of currently queued/running Flow bridge jobs keyed by task_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}

    def register(self, job_id: str, kind: str, ratio: str, profile: str | None) -> None:
        with self._lock:
            self._jobs[job_id] = {
                "state": "queued",
                "kind": kind,
                "ratio": ratio,
                "profile": profile,
                "queued_at": time.time(),
                "started_at": None,
            }

    def set_running(self, job_id: str, profile: str) -> None:
        with self._lock:
            entry = self._jobs.get(job_id)
            if entry is not None:
                self._jobs[job_id] = {
                    **entry,
                    "state": "running",
                    "profile": profile,
                    "started_at": time.time(),
                }

    def set_queued(self, job_id: str) -> None:
        with self._lock:
            entry = self._jobs.get(job_id)
            if entry is not None:
                self._jobs[job_id] = {
                    **entry,
                    "state": "queued",
                    "started_at": None,
                }

    def finish(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self._jobs.items()}


LIVE_JOBS = _LiveJobs()


def run_job(prompt: str, ratio: str, timeout: int, kind: str, duration: int | None,
            resolution: str | None, profile: str | None,
            images: Sequence[tuple[bytes, str]] = (),
            background: str | None = None, attempt=generate,
            pool: FlowPool | None = None, allowed: list[str] | None = None,
            queue_timeout: int | None = None, task_id: str | None = None) -> tuple[int, dict]:
    """An explicit profile is tried alone; Auto spreads across least-loaded profiles and fails over on SWITCH."""
    names = [profile] if profile else (list(allowed) if allowed is not None else selected_profiles())
    if not names:
        return 400, {"error": NO_PROFILE}
    scheduler = pool or POOL
    wait_budget = max(timeout, QUEUE_TIMEOUT if queue_timeout is None else queue_timeout)
    queue_deadline = time.monotonic() + wait_budget
    remaining = list(names)
    last_name: str | None = None
    status, body = 502, {"error": "no Flow profile attempted"}
    if task_id:
        LIVE_JOBS.register(task_id, kind, ratio, profile)
    try:
        while remaining:
            if task_id:
                LIVE_JOBS.set_queued(task_id)
            try:
                name = scheduler.acquire(remaining, queue_deadline)
            except OverflowError as exc:
                if last_name is not None:
                    break
                return 429, {"error": str(exc)}
            if name is None:
                if last_name is not None:
                    break
                return 429, {"error": "Flow bridge is busy: timed out waiting for a free slot"}
            remaining.remove(name)
            last_name = name
            if task_id:
                LIVE_JOBS.set_running(task_id, name)
            try:
                try:
                    status, body, code = attempt(
                        prompt, ratio, timeout, kind, duration, resolution, name,
                        **({"images": images} if images else {}),
                        **({"background": background} if background else {}))
                except Exception as exc:  # noqa: BLE001
                    status, body, code = 502, {"error": str(exc)}, "error"
            finally:
                scheduler.release(name)
            sys.stdout.write(f"flow {kind}: profile {name}: {code} {status}\n")
            sys.stdout.flush()
            if code in SWITCH:
                scheduler.cooldown(name, PROFILE_COOLDOWN)
                continue
            if code == "ok":
                scheduler.clear_cooldown(name)
            break
    finally:
        if task_id:
            LIVE_JOBS.finish(task_id)
    if "error" in body and last_name is not None:
        body = {**body, "error": f"profile {last_name}: {body['error']}"}
    return status, {**body, **({"profile": last_name} if last_name is not None else {})}


def parse_job(data: object, allowed: list[str] | None = None) -> tuple[
    str, str, int, str, int | None, str | None, str | None, tuple[tuple[bytes, str], ...], str | None
]:
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")
    prompt, ratio, timeout = data.get("prompt"), data.get("ratio"), data.get("timeout", 240)
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT:
        raise ValueError(f"prompt must be a non-empty string of at most {MAX_PROMPT} characters")
    kind = data.get("kind", "image")
    if kind not in ("image", "video"):
        raise ValueError("kind must be image or video")
    ratios = VIDEO_RATIOS if kind == "video" else RATIOS
    if ratio not in ratios:
        raise ValueError("ratio must be one of " + ", ".join(ratios))
    if not isinstance(timeout, int):
        raise ValueError("timeout must be an integer")
    duration = resolution = None
    if kind == "video":
        duration, resolution = data.get("duration", 5), data.get("resolution", "720p")
        if type(duration) is not int or not 3 <= duration <= 10:
            raise ValueError("duration must be an integer from 3 to 10")
        if resolution not in ("360p", "720p"):
            raise ValueError("resolution must be 360p or 720p")
    profile = data.get("profile")
    usable = selected_profiles() if allowed is None else allowed
    if not usable:
        raise ValueError(NO_PROFILE)
    if profile in (None, "", "auto"):
        profile = None
    elif profile not in usable:
        raise ValueError("profile must be auto or one of " + ", ".join(usable))
    images = parse_images(data.get("images"))
    raw_bg = data.get("background")
    if raw_bg in (None, "", "auto"):
        background = None
    elif isinstance(raw_bg, str) and raw_bg.strip().lower() in ("transparent", "opaque"):
        background = raw_bg.strip().lower()
    else:
        raise ValueError("background must be auto, transparent, or opaque")
    return prompt, ratio, min(1800, max(30, timeout)), kind, duration, resolution, profile, images, background


def load_env(name: str) -> str:
    """The environment, else the repo's .env."""
    found = os.environ.get(name, "").strip()
    env = Path(__file__).resolve().parent.parent / ".env"
    if not found and env.is_file():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                found = value.strip().strip("\"'")
    return found


def load_int_env(name: str, default: int, minimum: int = 1, maximum: int = 64) -> int:
    raw = load_env(name)
    if not raw:
        return default
    try:
        return max(minimum, min(maximum, int(raw)))
    except ValueError:
        return default


PROFILES = [p.strip() for p in (load_env("FLOW_PROFILES") or DEFAULT_PROFILES).split(",") if p.strip()]
SELECTION = Path(__file__).resolve().parent.parent / "data" / "flow_profiles.json"  # written by app.py
QUEUE_TIMEOUT = load_int_env("FLOW_QUEUE_TIMEOUT", DEFAULT_QUEUE_TIMEOUT, 30, 3600)
PROFILES_CACHE_TTL = float(load_int_env("FLOW_PROFILES_CACHE_TTL", int(DEFAULT_PROFILES_CACHE_TTL), 0, 60))
PROFILE_COOLDOWN = float(load_int_env("FLOW_PROFILE_COOLDOWN", DEFAULT_PROFILE_COOLDOWN, 0, 3600))

SPACES = SpacePool(
    idle_ttl=load_int_env("FLOW_SPACE_IDLE_TTL", DEFAULT_SPACE_IDLE_TTL, 0, 3600),
    max_jobs_per_space=load_int_env("FLOW_MAX_JOBS_PER_SPACE", DEFAULT_MAX_JOBS_PER_SPACE, 1, 500),
)
POOL = FlowPool(
    max_concurrency=load_int_env("FLOW_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY, 1, 32),
    max_per_profile=load_int_env("FLOW_MAX_PER_PROFILE", DEFAULT_MAX_PER_PROFILE, 1, 16),
    max_queue=load_int_env("FLOW_MAX_QUEUE", DEFAULT_MAX_QUEUE, 0, 512),
    warm_check=SPACES.has_warm,
)
SPACES.bind_waiter_check(POOL.has_waiting_for)


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows SO_REUSEADDR would let a second bridge listen on the same port.
    allow_reuse_address = os.name != "nt"


class Handler(BaseHTTPRequestHandler):
    token = ""
    timeout = 30  # socket timeout for slow clients

    def reply(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self) -> bool:
        auth = self.headers.get("Authorization", "").encode("utf-8", "replace")
        return hmac.compare_digest(auth, f"Bearer {self.token}".encode())

    def do_GET(self) -> None:
        if not self.authorized():
            return self.reply(401, {"error": "unauthorized"})
        if self.path == "/status":
            return self.reply(200, {
                "pool": POOL.snapshot(),
                "spaces": SPACES.snapshot(),
                "jobs_by_task_id": LIVE_JOBS.snapshot(),
            })
        if self.path.startswith("/profiles"):
            try:
                force = "refresh=1" in self.path
                self.reply(200, {"profiles": flow_profiles(max_age=0.0 if force else PROFILES_CACHE_TTL)})
            except Exception as exc:  # noqa: BLE001
                self.reply(502, {"error": str(exc)})
            return
        return self.reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self.authorized():
            return self.reply(401, {"error": "unauthorized"})
        if self.path != "/generate":
            return self.reply(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError("invalid body size")
            raw_payload = json.loads(self.rfile.read(length).decode("utf-8"))
            allowed = selected_profiles(max_age=PROFILES_CACHE_TTL)
            job = parse_job(raw_payload, allowed=allowed)
            raw_tid = raw_payload.get("task_id") if isinstance(raw_payload, dict) else None
            task_id = raw_tid.strip()[:64] if isinstance(raw_tid, str) and raw_tid.strip() else None
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - ego-browser unavailable
            return self.reply(503, {"error": f"could not list ego-browser profiles: {exc}"})
        try:
            status, body = run_job(*job, allowed=allowed, task_id=task_id)
        except Exception as exc:  # noqa: BLE001
            status, body = 502, {"error": str(exc)}
        self.reply(status, body)


def selftest() -> None:
    global SELECTION
    SELECTION = Path(tempfile.gettempdir(), f"no-selection-{uuid.uuid4().hex}.json")  # ignore the real one
    live = [{"id": n, "name": n, "isDefault": False} for n in PROFILES]
    globals()["ego_profiles"] = lambda max_age=0.0: [dict(p) for p in live]  # never the real browser
    hostile = 'a "b" \'c\' `d` ${process.exit(1)}\n\\ </script> \u2028 tiếng Việt'
    script = build_script("// body\n", PROMPT=hostile)
    first, rest = script.split("\n", 1)
    assert rest == "// body\n" and first.isascii()
    assert json.loads(first.removeprefix("const PROMPT = ").removesuffix(";")) == hostile
    # Verify 9:16 portrait fix is present in WORKER_SCRIPT
    assert "Math.max(i.naturalWidth, i.naturalHeight) > 300" in WORKER_SCRIPT
    assert parse_job({"prompt": "x", "ratio": "1:1", "timeout": 5}) == ("x", "1:1", 30, "image", None, None, None, (), None)
    assert parse_job({"prompt": "x", "ratio": "9:16", "kind": "video"}) == ("x", "9:16", 240, "video", 5, "720p", None, (), None)
    assert parse_job({"prompt": "x", "ratio": "1:1", "background": "transparent"})[8] == "transparent"
    assert parse_job({"prompt": "x", "ratio": "1:1", "background": "opaque"})[8] == "opaque"
    assert parse_job({"prompt": "x", "ratio": "1:1", "background": "auto"})[8] is None
    for bad_bg in ("white", 123, True):
        try:
            parse_job({"prompt": "x", "ratio": "1:1", "background": bad_bg})
        except ValueError:
            continue
        raise AssertionError(f"Expected ValueError for bad background: {bad_bg}")
    assert "Nano Banana 3" in build_text("apple", "1:1", "image", None, None, "transparent")
    assert "transparent" in build_text("apple", "1:1", "image", None, None, "transparent")
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
    jpg_b64 = base64.b64encode(b"\xff\xd8\xff\xe0fake").decode()
    parsed_refs = parse_job({
        "prompt": "x", "ratio": "1:1",
        "images": [f"data:image/png;base64,{png_b64}", f"data:image/jpeg;base64,{jpg_b64}"],
    })[7]
    assert parsed_refs == ((b"\x89PNG\r\n\x1a\nfake", ".png"), (b"\xff\xd8\xff\xe0fake", ".jpg"))
    for mime, ext in REF_IMAGE_MIMES.items():
        assert parse_images([f"data:{mime};base64,{png_b64}"]) == ((b"\x89PNG\r\n\x1a\nfake", ext),), mime
    assert len(parse_images([f"data:image/png;base64,{png_b64}"] * MAX_REF_IMAGES)) == MAX_REF_IMAGES
    for bad_imgs in (
        f"data:image/png;base64,{png_b64}",
        123,
        [123],
        ["https://example.com/a.png"],
        ["data:image/png,notbase64"],
        ["data:video/mp4;base64," + png_b64],
        ["data:application/pdf;base64," + png_b64],
        ["data:image/svg+xml;base64," + png_b64],
        ["data:image/png;base64,!!!not-base64!!!"],
        ["data:image/png;base64,"],
        [f"data:image/png;base64,{png_b64}"] * (MAX_REF_IMAGES + 1),
        ["data:image/png;base64," + base64.b64encode(b"x" * (MAX_REF_IMAGE_BYTES + 1)).decode()],
        ["data:image/png;base64," + base64.b64encode(b"x" * (18 * 1024 * 1024)).decode()] * 3,
    ):
        try:
            parse_job({"prompt": "x", "ratio": "1:1", "images": bad_imgs})
        except ValueError:
            continue
        raise AssertionError(f"Expected ValueError for bad images: {type(bad_imgs)}")
    video = {"prompt": "x", "ratio": "16:9", "kind": "video"}
    assert parse_job({**video, "duration": 10, "resolution": "360p"})[4:6] == (10, "360p")
    for bad in ({"prompt": " ", "ratio": "1:1"}, {"prompt": "x", "ratio": "2:1"}, [],
                {"prompt": "x", "ratio": "1:1", "kind": "video"}, {"prompt": "x", "ratio": "1:1", "kind": "audio"},
                *({**video, "duration": d} for d in (0, 2, 11, "5", 5.0, True, None)),
                *({**video, "resolution": r} for r in ("1080p", "", None))):
        try:
            parse_job(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    for given in ("", "auto", None, *PROFILES):
        assert parse_job({**video, "profile": given})[6] == (given if given in PROFILES else None)
    for given in ("Default", "flow_99", 0, False, ["auto"]):
        try:
            parse_job({**video, "profile": given})
        except ValueError:
            continue
        raise AssertionError(given)

    def ego(*pairs):
        live[:] = [{"id": i, "name": n, "isDefault": i == "0"} for i, n in pairs]

    def marks():
        return [(p["name"], p["selected"], p["missing"]) for p in flow_profiles()]

    def refused(given):
        try:
            parse_job({**video, "profile": given})
        except ValueError:
            return True
        return False

    ego(("0", "main"), ("1", "x"), ("2", "y"))
    try:
        SELECTION.write_text(json.dumps({"selected": [{"id": "1", "name": "x"}, {"id": "0", "name": "main"}]}),
                             encoding="utf-8")
        assert selected_profiles() == ["x"] and refused("y") and refused("main") and not refused("x")
        ego(("0", "main"), ("1", "renamed"), ("2", "y"), ("3", "new"))
        assert marks() == [("main", False, False), ("new", False, False), ("renamed", True, False),
                           ("y", False, False)]
        assert not refused("renamed") and refused("x") and refused("new")
        ego(("0", "main"), ("2", "y"))
        assert marks()[-1] == ("x", True, True) and selected_profiles() == [] and refused("x")
        for text in ('{"selected": []}', "junk"):
            SELECTION.write_text(text, encoding="utf-8")
            assert refused(None) and run_job("x", "1:1", 60, "image", None, None, None)[0] == 400, text
    finally:
        SELECTION.unlink(missing_ok=True)
    assert build_text("p", "16:9", "video", 5, "360p") == "create 1 video 5 seconds, 16:9, 360p. p"
    for reply, status in (
            ("You don\u2019t have enough credits to make this.", 402), ("Bạn không đủ tín dụng.", 402),
            ("Insufficient AI credits", 402), ("This may violate our policies.", 400),
            ("Xin lỗi, yêu cầu vi phạm chính sách.", 400), ("Something went wrong.", 502),
            ("Đã xảy ra lỗi.", 502), ("Video generation failed", 502), ("Tạo không thành công", 502),
            ("I can't send emails or handle general tasks.", 400), ("Xin lỗi, tôi không thể làm việc này.", 400),
            ("Xin lỗi, bạn muốn gì?", 502), ("This costs 3 credits.", 502),
            ("Bạn đã đạt đến giới hạn, hoặc chọn chuyển sang một mô hình khác bên dưới.", 402),
            ("You have reached your daily limit. Switch to Nano Banana 2.1", 402)):
        assert classify("declined", reply, "m") == (status, "m: " + reply), reply
    assert classify("error", "", "Control of this task space is with the user")[0] == 503
    for code, status in (("not_signed_in", 503), ("no_access", 503), ("no_profile", 503),
                         ("timeout", 504), ("error", 502)):
        assert classify(code, "policy", "m")[0] == status, code
    assert classify("timeout", "still working", "m")[1] == "m | last Flow reply: still working"

    def tried(codes, profile=None):
        seen = []

        def stub(*args):
            seen.append(args[-1])
            code = codes[len(seen) - 1]
            if code == "crash":
                raise RuntimeError("ego-browser timed out")
            return (200, {}, code) if code == "ok" else (502, {"error": "e"}, code)

        status, body = run_job("x", "1:1", 60, "image", None, None, profile,
                               attempt=stub, pool=FlowPool(4, 2, 16))
        assert body["profile"] == seen[-1] and (status == 200 or body["error"].startswith(f"profile {seen[-1]}: "))
        return seen

    PROFILES[:] = ["a", "b", "c"]
    live[:] = [{"id": n, "name": n, "isDefault": False} for n in PROFILES]
    for code in SWITCH:
        assert tried([code, "ok"]) == ["a", "b"], code
        assert tried([code], "b") == ["b"], code
    assert tried(["no_access", "no_profile", "no_credits"]) == ["a", "b", "c"]
    for code in ("ok", "declined", "failed", "timeout", "error", "crash"):
        assert tried([code]) == ["a"], code

    # Profile cooldown: once profile "a" fails with SWITCH, subsequent jobs skip "a" until cooldown expires.
    cool_pool = FlowPool(max_concurrency=2, max_per_profile=2, max_queue=8)
    cool_seen: list[str] = []

    def cool_stub(*args):
        p = args[-1]
        cool_seen.append(p)
        if p == "a":
            return 503, {"error": "no access"}, "no_access"
        return 200, {}, "ok"

    st1, b1 = run_job("x", "1:1", 30, "image", None, None, None, attempt=cool_stub, pool=cool_pool, allowed=["a", "b"])
    assert st1 == 200 and b1["profile"] == "b" and cool_seen == ["a", "b"]
    assert "a" in cool_pool.snapshot()["cooldown_by_profile"]
    cool_seen.clear()
    for _ in range(5):
        st_n, b_n = run_job("x", "1:1", 30, "image", None, None, None, attempt=cool_stub, pool=cool_pool, allowed=["a", "b"])
        assert st_n == 200 and b_n["profile"] == "b"
    assert cool_seen == ["b"] * 5, cool_seen

    # Parallel scheduling: least-loaded spread across profiles, FIFO queueing, overflow 429.
    barrier = threading.Barrier(3, timeout=3)
    picked_profiles: list[str] = []
    pick_lock = threading.Lock()
    parallel_pool = FlowPool(max_concurrency=3, max_per_profile=2, max_queue=4)

    def concurrent_stub(*args):
        with pick_lock:
            picked_profiles.append(args[-1])
        barrier.wait()
        return 200, {"ok": True}, "ok"

    results: list[tuple[int, dict]] = []
    threads = [threading.Thread(
        target=lambda: results.append(run_job("x", "1:1", 10, "image", None, None, None,
                                              attempt=concurrent_stub, pool=parallel_pool))
    ) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(results) == 3 and all(s == 200 for s, _ in results)
    assert sorted(picked_profiles) == ["a", "b", "c"], picked_profiles

    # Queuing when full + overflow 429
    small_pool = FlowPool(max_concurrency=1, max_per_profile=1, max_queue=1)
    started = threading.Event()
    release_first = threading.Event()
    order: list[str] = []

    def blocking_first(*args):
        order.append("first-start")
        started.set()
        release_first.wait(3)
        order.append("first-end")
        return 200, {}, "ok"

    def second_job(*args):
        order.append("second")
        return 200, {}, "ok"

    q_results: list[tuple[int, dict]] = []
    t1 = threading.Thread(target=lambda: q_results.append(
        run_job("x", "1:1", 10, "image", None, None, "a", attempt=blocking_first, pool=small_pool)))
    t2 = threading.Thread(target=lambda: q_results.append(
        run_job("x", "1:1", 10, "image", None, None, "a", attempt=second_job, pool=small_pool)))
    t1.start()
    assert started.wait(2)
    t2.start()
    time.sleep(0.05)
    overflow = run_job("x", "1:1", 10, "image", None, None, "a", attempt=second_job, pool=small_pool)
    assert overflow[0] == 429, overflow
    release_first.set()
    t1.join(5)
    t2.join(5)
    assert order == ["first-start", "first-end", "second"], order
    assert all(s == 200 for s, _ in q_results), q_results

    # Persistent SpacePool + 50-request concurrent burst test!
    class FakeWorker:
        def __init__(self, profile: str) -> None:
            self.profile = profile
            self.jobs_run = 0
            self.last_used = time.monotonic()
            self.alive = True
            self.proc = None
            self.closed = False
            self.ref_counts: list[int] = []

        def run_job(self, prompt, ratio, timeout, kind, duration, resolution, images=(), background=None):
            self.jobs_run += 1
            self.ref_counts.append(len(images))
            time.sleep(0.01)
            if prompt == "fail-dom":
                self.alive = False
                return 502, {"error": "dom error"}, "error", False
            if prompt == "no-credits":
                return 402, {"error": "no credits"}, "no_credits", False
            return 200, {"b64": base64.b64encode(b"ok").decode(), "mime": "image/png"}, "ok", True

        def close(self) -> None:
            self.closed = True
            self.alive = False

    sp50 = SpacePool(idle_ttl=0.15, max_jobs_per_space=50, worker_factory=FakeWorker)
    fp50 = FlowPool(max_concurrency=4, max_per_profile=2, max_queue=64, warm_check=sp50.has_warm)
    sp50.bind_waiter_check(fp50.has_waiting_for)

    def attempt50(prompt, ratio, timeout, kind, duration, resolution, profile, images=(), background=None):
        return generate(prompt, ratio, timeout, kind, duration, resolution, profile,
                        images=images, background=background, space_pool=sp50)

    burst_results: list[tuple[int, dict]] = []
    burst_lock = threading.Lock()
    burst_threads = []
    for i in range(50):
        def _run(idx=i):
            r = run_job(f"p-{idx}", "1:1", 30, "image", None, None, None,
                        attempt=attempt50, pool=fp50, allowed=["a", "b", "c"], queue_timeout=30)
            with burst_lock:
                burst_results.append(r)
        t = threading.Thread(target=_run)
        burst_threads.append(t)
        t.start()
    for t in burst_threads:
        t.join(10)
    assert len(burst_results) == 50 and all(s == 200 for s, _ in burst_results), burst_results[:5]
    snap = sp50.snapshot()
    assert snap["stats"]["spaces_created"] <= 4, snap
    assert snap["stats"]["spaces_reused"] >= 46, snap
    assert snap["stats"]["jobs_completed"] == 50, snap
    assert snap["warm_spaces_total"] == snap["stats"]["spaces_created"], snap
    # Idle TTL reaps all warm spaces once queue is empty
    time.sleep(0.2)
    reaped = sp50.reap_once()
    assert reaped == snap["stats"]["spaces_created"] and sp50.snapshot()["warm_spaces_total"] == 0

    # Unhealthy worker eviction on DOM error -> closed and replaced cleanly
    st_err, _ = run_job("fail-dom", "1:1", 30, "image", None, None, "a", attempt=attempt50, pool=fp50, allowed=["a"])
    assert st_err == 502
    time.sleep(0.05)
    assert sp50.snapshot()["warm_spaces_total"] == 0
    st_ok, _ = run_job("ok-after", "1:1", 30, "image", None, None, "a", attempt=attempt50, pool=fp50, allowed=["a"])
    assert st_ok == 200
    sp50.close_all()

    print("selftest OK")


def main() -> None:
    if "--selftest" in sys.argv:
        return selftest()
    Handler.token = load_env("FLOW_BRIDGE_TOKEN")
    if not Handler.token:
        sys.exit("FLOW_BRIDGE_TOKEN is empty: set it in the environment or in .env")
    SPACES.start_reaper()
    atexit.register(SPACES.close_all)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_a: (SPACES.close_all(), sys.exit(0)))
        except (ValueError, OSError):
            pass
    print(f"flow bridge listening on http://{HOST}:{PORT} "
          f"(concurrency={POOL.max_concurrency}, per_profile={POOL.max_per_profile}, "
          f"queue={POOL.max_queue}, idle_ttl={int(SPACES.idle_ttl)}s)", flush=True)
    BridgeServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
