"""Host-side bridge: generate one image or video in Google Flow through the user's logged-in ego-browser.

Run on the Windows HOST (not in Docker):  python tools/flow_bridge.py
Self-check (no network):                  python tools/flow_bridge.py --selftest
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Sequence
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
DEFAULT_MAX_QUEUE = 32
EGO_START_LOCK = threading.Lock()
_PROFILES_LOCK = threading.Lock()
_PROFILES_INFLIGHT: tuple[threading.Event, list] | None = None
# Auto moves to the next profile only for these: nothing was generated or charged.
SWITCH = ("not_signed_in", "no_access", "no_profile", "no_credits")
NO_PROFILE = "no Flow profile is selected: tick at least one in the admin UI under Flow accounts"
NO_CREDITS = re.compile(r"(?:not|n't) (?:have )?enough (?:\w+ )?credits|insufficient (?:\w+ )?credits"
                        r"|out of (?:\w+ )?credits|không (?:có )?đủ (?:số )?tín dụng|hết tín dụng")
POLICY = re.compile(r"polic|guideline|violat|chính sách|vi phạm|nguyên tắc")
FAILURE = re.compile(r"something went wrong|\berror\b|\bfail(?:ed|ure|s)?\b"
                     r"|(?<!xin )\blỗi\b|không thành công|thất bại")
CANNOT = re.compile(r"\bcan't\b|\bcannot\b|\bunable\b|không thể")

SCRIPT = r"""
const fs = await import("node:fs/promises");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let approved = false, credits = null, reply = "";
const fail = (flow, message) => { throw Object.assign(new Error(message), { flow }); };
try {
  const deadline = Date.now() + TIMEOUT * 1000;
  // Never the default profile: a missing name fails instead of falling back to it.
  const profile = (await profiles()).find((p) => p.name === PROFILE && !p.isDefault);
  if (!profile) fail("no_profile", "ego-browser profile not found: " + PROFILE);
  const task = await createTaskSpace(SPACE, { profileId: profile.id });
  const page = task.page("p1");
  await page.goto("https://flow.google.com");
  const skip = "loc=role:button[name='Skip']";
  try {
    await page.waitForSelector(skip, { timeout: 8000 });
    await page.click(skip);
  } catch {} // no onboarding overlay
  const box = 'loc=css:[contenteditable="true"]';
  try {
    await page.waitForSelector(box, { timeout: 30000 });
  } catch {
    if (new URL(await page.url()).hostname === "accounts.google.com")
      fail("not_signed_in", "not signed in to Google");
    fail("no_access", "no access to Google Flow (the composer never appeared)");
  }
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
  // Everything on the page belongs to this request: each job is a new project.
  const probe = () => page.evaluate(() => {
    if (!location.pathname.includes("/project/")) return null;
    const norm = (s) => (s || "").normalize("NFC").replace(/\u2019/g, "'").trim();
    const labels = [...document.querySelectorAll("button[aria-label]")]
      .map((b) => b.getAttribute("aria-label").normalize("NFC"));
    const replies = [...document.querySelectorAll("flow-chat-feed flow-a2ui-message-renderer")]
      .map((r) => norm(r.innerText)).filter(Boolean);
    // Spend approval: the question sits in the block around the radio group.
    const group = [...document.querySelectorAll('[role="radiogroup"], mat-radio-group')]
      .find((g) => /Từ chối|\bReject\b/.test(norm(g.innerText)));
    let el = group;
    for (let i = 0; i < 3 && el?.parentElement && !/tín dụng|credit/i.test(norm(el.innerText)); i++) el = el.parentElement;
    const tiles = [...document.querySelectorAll("flow-video-tile")];
    return {
      idle: labels.some((l) => l === "Start generation" || l === "Bắt đầu tạo") &&
        !labels.some((l) => l === "Stop" || l === "Dừng"),
      reply: replies.at(-1) || "",
      question: el ? norm(el.innerText) : null,
      vi: !!group && norm(group.innerText).includes("Từ chối"),
      tiles: tiles.length,
      tileText: norm(tiles.map((t) => t.innerText).join(" ")),
      thumbnail: !!document.querySelector("flow-video-tile img.thumbnail"),
    };
  });
  const FAILED = /generation failed|failed to generate|(couldn't|could not|unable to) generate|something went wrong|violat|policy|không thể tạo|không thành công|đã xảy ra lỗi|vi phạm|chính sách/i;
  const grace = KIND === "video" ? 15000 : 30000;
  let idleSince = null;
  const playerSrc = () => page.evaluate(() => {
    const url = document.querySelector("flow-video-tile video")?.currentSrc;
    return url && url.startsWith("https://flow.google.com/asb/") ? url : null;
  });
  const findVideo = async () => {
    // Already playing: clicking again would only pause it.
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
    // The <video> only exists after a click on the tile; hovering does nothing in the chat feed.
    await page.mouse.click(at.x, at.y);
    await sleep(3000);
    return await playerSrc();
  };
  const findImage = (allowLooseRatio = false) => {
    const [w, h] = RATIO.split(":").map(Number);
    return page.evaluate(({ before, want, hasRefs, allowLooseRatio }) => {
      if (!location.pathname.includes("/project/")) return null;
      const matchesAsb = (i) =>
        i.complete && i.naturalWidth > 300 &&
        i.src.startsWith("https://flow.google.com/asb/") && !before.includes(i.src);
      const matchesRatio = (i) => Math.abs(i.naturalWidth / i.naturalHeight / want - 1) < 0.08;
      // Assistant A2UI message renderer only holds generated output, never user-uploaded refs.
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
      await sleep(3000);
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
        approved = true; // set before clicking: never approve twice
        credits = Number(price[1].replace(",", "."));
        await page.click(`loc=role:radio[name="${state.vi ? "Phê duyệt" : "Approve"}"]`);
        continue;
      }
      const src = await (KIND === "video" ? findVideo() : findImage(false));
      if (src) return src;
      if (!state.idle) { idleSince = null; continue; }
      idleSince ??= Date.now();
      if (Date.now() - idleSince < grace || state.thumbnail) continue;
      if (KIND === "image" && REF_FILES.length > 0) {
        const loose = await findImage(true);
        if (loose) return loose;
      }
      // Once approved (or a tile exists) a render takes minutes: idle alone proves nothing.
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
  // fetch() from the Flow page fails on CORS: follow the redirect in a tab, then fetch same-origin.
    const p2 = await task.newPage();
    try {
      await p2.goto(src, { timeout: 30000 });
      const res = await p2.fetch(await p2.url(), { saveAs: OUT, timeout: 120000 });
      if (!res.ok) throw new Error("Video download failed: HTTP " + res.status);
    } finally {
      await p2.close();
    }
    await fs.writeFile(OUT + ".json", JSON.stringify({ mime: "video/mp4", credits }), "utf8");
  } else {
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
  await fs.writeFile(OUT + ".json", JSON.stringify({ mime: head.slice(5).split(";")[0] }), "utf8");
  }
} catch (err) {
  await fs.writeFile(OUT + ".json", JSON.stringify({ error: String((err && err.message) || err),
    code: (err && err.flow) || "error", reply: reply.slice(0, 600), credits, approved }), "utf8");
}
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


def ego_profiles() -> list[dict]:
    """Asked from ego-browser every time: never cached; coalesces simultaneous in-flight calls."""
    global _PROFILES_INFLIGHT
    with _PROFILES_LOCK:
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
        box.append(result)
        return [dict(p) for p in result]
    except BaseException as exc:
        box.append(exc)
        raise
    finally:
        with _PROFILES_LOCK:
            _PROFILES_INFLIGHT = None
        event.set()


def flow_profiles() -> list[dict]:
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
    live = [{**p, "selected": not p["isDefault"] and p[key] in wanted, "missing": False}
            for p in sorted(ego_profiles(), key=lambda p: p["name"].casefold())]  # listed order = Auto order
    found = {p[key] for p in live}
    return live + [{**p, "isDefault": False, "selected": True, "missing": True}
                   for p in saved if p[key] not in found]


def selected_profiles() -> list[str]:
    """Names usable right now, in listed order."""
    return [p["name"] for p in flow_profiles() if p["selected"] and not p["missing"]]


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
    # Output goes to a file, not a pipe: a surviving grandchild cannot hang us.
    with path.open("rb") as stdin, log.open("wb") as out:
        proc = subprocess.Popen(cmd, stdin=stdin, stdout=out, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            proc.kill()
            proc.wait()
            raise RuntimeError("ego-browser timed out") from None
    return log.read_text(encoding="utf-8", errors="replace")


def classify(code: str, reply: str, message: str = "") -> tuple[int, str]:
    """HTTP status and message for a failed attempt; reply is Flow's own text."""
    if code in ("not_signed_in", "no_access", "no_profile"):
        return 503, message
    if code == "timeout":
        return 504, message + (f" | last Flow reply: {reply}" if reply else "")
    if code not in ("declined", "failed"):
        return 502, message
    text = unicodedata.normalize("NFC", reply).lower().replace("\u2019", "'")
    status = next((status for pattern, status in ((NO_CREDITS, 402), (POLICY, 400), (FAILURE, 502), (CANNOT, 400))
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


def generate(prompt: str, ratio: str, timeout: int, kind: str, duration: int | None,
             resolution: str | None, profile: str,
             images: Sequence[tuple[bytes, str]] = (),
             background: str | None = None) -> tuple[int, dict, str]:
    """One attempt on one profile: (HTTP status, body, outcome code)."""
    space = f"flow-{kind}-{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        out = Path(tmp, "media.bin")
        meta = Path(tmp, "media.bin.json")
        ref_files: list[str] = []
        for idx, (img_bytes, ext) in enumerate(images):
            ref_path = Path(tmp, f"ref-{idx}{ext}")
            ref_path.write_bytes(img_bytes)
            ref_files.append(ref_path.as_posix())
        try:
            output = run_ego(build_script(SCRIPT, TEXT=build_text(prompt, ratio, kind, duration, resolution, background),
                                          RATIO=ratio, TIMEOUT=timeout, SPACE=space, OUT=out.as_posix(),
                                          KIND=kind, PROFILE=profile, REF_FILES=ref_files), tmp,
                             timeout + (240 if kind == "video" else 60))  # video: extra download
            if not meta.is_file():
                raise RuntimeError("ego-browser produced no result: " + output[-400:])
            result = json.loads(meta.read_text(encoding="utf-8"))
            if result.get("credits") is not None:
                print(f"flow {kind}: approved {result['credits']} credits", flush=True)
            if "error" in result:
                code = result.get("code", "error")
                status, message = classify(code, result.get("reply", ""), result["error"])
                if status == 402 and code == "declined" and not result.get("approved"):
                    code = "no_credits"
                return status, {"error": message}, code
            data = out.read_bytes()
            if kind == "video" and data[4:8] != b"ftyp":
                raise RuntimeError("downloaded file is not an MP4")
            body = {"b64": base64.b64encode(data).decode(), "mime": result["mime"]}
            if kind == "video":
                body["credits"] = result.get("credits")
            return 200, body, "ok"
        finally:
            try:
                run_ego(build_script(CLEANUP, SPACE=space), tmp, 60)
            except Exception:  # noqa: BLE001 - cleanup is best effort
                pass


class FlowPool:
    """Bounded parallel slot scheduler across Flow profiles with queueing and least-loaded pick."""

    def __init__(self, max_concurrency: int, max_per_profile: int, max_queue: int) -> None:
        self.max_concurrency = max(1, max_concurrency)
        self.max_per_profile = max(1, max_per_profile)
        self.max_queue = max(0, max_queue)
        self._cond = threading.Condition()
        self._active_total = 0
        self._active_by_profile: dict[str, int] = {}
        self._waiting = 0

    def acquire(self, candidates: list[str], deadline: float) -> str | None:
        """Reserve a slot on the least-loaded eligible profile, waiting up to deadline."""
        with self._cond:
            picked = self._pick(candidates)
            if picked is not None:
                self._take(picked)
                return picked
            if self._waiting >= self.max_queue:
                raise OverflowError("Flow queue is full; retry later")
            self._waiting += 1
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return None
                    self._cond.wait(timeout=remaining)
                    picked = self._pick(candidates)
                    if picked is not None:
                        self._take(picked)
                        return picked
            finally:
                self._waiting -= 1

    def release(self, profile: str) -> None:
        with self._cond:
            self._active_total = max(0, self._active_total - 1)
            left = self._active_by_profile.get(profile, 1) - 1
            if left > 0:
                self._active_by_profile[profile] = left
            else:
                self._active_by_profile.pop(profile, None)
            self._cond.notify_all()

    def _pick(self, candidates: list[str]) -> str | None:
        if self._active_total >= self.max_concurrency:
            return None
        best = None
        best_load = self.max_per_profile
        for name in candidates:
            load = self._active_by_profile.get(name, 0)
            if load < best_load:
                best, best_load = name, load
                if load == 0:
                    break
        return best

    def _take(self, profile: str) -> None:
        self._active_total += 1
        self._active_by_profile[profile] = self._active_by_profile.get(profile, 0) + 1


def run_job(prompt: str, ratio: str, timeout: int, kind: str, duration: int | None,
            resolution: str | None, profile: str | None,
            images: Sequence[tuple[bytes, str]] = (),
            background: str | None = None, attempt=generate,
            pool: FlowPool | None = None, allowed: list[str] | None = None) -> tuple[int, dict]:
    """An explicit profile is tried alone; Auto spreads across least-loaded profiles and fails over on SWITCH."""
    names = [profile] if profile else (list(allowed) if allowed is not None else selected_profiles())
    if not names:
        return 400, {"error": NO_PROFILE}
    scheduler = pool or POOL
    deadline = time.monotonic() + timeout
    remaining = list(names)
    last_name: str | None = None
    status, body = 502, {"error": "no Flow profile attempted"}
    while remaining:
        try:
            name = scheduler.acquire(remaining, deadline)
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
        try:
            left = max(30, int(deadline - time.monotonic()))
            try:
                status, body, code = attempt(
                    prompt, ratio, left, kind, duration, resolution, name,
                    **({"images": images} if images else {}),
                    **({"background": background} if background else {}))
            except Exception as exc:  # noqa: BLE001
                status, body, code = 502, {"error": str(exc)}, "error"
        finally:
            scheduler.release(name)
        sys.stdout.write(f"flow {kind}: profile {name}: {code} {status}\n")
        sys.stdout.flush()
        if code not in SWITCH:
            break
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
    return prompt, ratio, min(600, max(30, timeout)), kind, duration, resolution, profile, images, background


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
POOL = FlowPool(
    max_concurrency=load_int_env("FLOW_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY, 1, 32),
    max_per_profile=load_int_env("FLOW_MAX_PER_PROFILE", DEFAULT_MAX_PER_PROFILE, 1, 16),
    max_queue=load_int_env("FLOW_MAX_QUEUE", DEFAULT_MAX_QUEUE, 0, 256),
)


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
        if self.path != "/profiles":
            return self.reply(404, {"error": "not found"})
        try:
            self.reply(200, {"profiles": flow_profiles()})
        except Exception as exc:  # noqa: BLE001
            self.reply(502, {"error": str(exc)})

    def do_POST(self) -> None:
        if not self.authorized():
            return self.reply(401, {"error": "unauthorized"})
        if self.path != "/generate":
            return self.reply(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError("invalid body size")
            allowed = selected_profiles()
            job = parse_job(json.loads(self.rfile.read(length).decode("utf-8")), allowed=allowed)
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - ego-browser unavailable
            return self.reply(503, {"error": f"could not list ego-browser profiles: {exc}"})
        try:
            status, body = run_job(*job, allowed=allowed)
        except Exception as exc:  # noqa: BLE001
            status, body = 502, {"error": str(exc)}
        self.reply(status, body)


def selftest() -> None:
    global SELECTION
    SELECTION = Path(tempfile.gettempdir(), f"no-selection-{uuid.uuid4().hex}.json")  # ignore the real one
    live = [{"id": n, "name": n, "isDefault": False} for n in PROFILES]
    globals()["ego_profiles"] = lambda: live  # never the real browser
    hostile = 'a "b" \'c\' `d` ${process.exit(1)}\n\\ </script> \u2028 tiếng Việt'
    script = build_script("// body\n", PROMPT=hostile)
    first, rest = script.split("\n", 1)
    assert rest == "// body\n" and first.isascii()
    assert json.loads(first.removeprefix("const PROMPT = ").removesuffix(";")) == hostile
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
        f"data:image/png;base64,{png_b64}",  # not a list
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
        ["data:image/png;base64," + base64.b64encode(b"x" * (18 * 1024 * 1024)).decode()] * 3,  # 54 MiB > 50 MiB total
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
    # The list is live; the saved selection follows ids through rename, delete and add.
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
            ("Xin lỗi, bạn muốn gì?", 502), ("This costs 3 credits.", 502)):
        assert classify("declined", reply, "m") == (status, "m: " + reply), reply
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

        status, body = run_job("x", "1:1", 60, "image", None, None, profile, attempt=stub)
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
    # Only an unapproved, finished turn counts as "no credits".
    real, script_result = run_ego, {}

    def fake_ego(script, workdir, timeout):
        if "const OUT" in script:
            Path(workdir, "media.bin.json").write_text(json.dumps(script_result), encoding="utf-8")
        return ""

    globals()["run_ego"] = fake_ego
    try:
        for code, approved, outcome in (("declined", False, "no_credits"), ("failed", True, "failed"),
                                        ("timeout", False, "timeout"), ("declined", True, "declined")):
            script_result = {"error": "m", "code": code, "approved": approved, "reply": "not enough credits"}
            assert generate("x", "1:1", 30, "video", 5, "720p", "a")[2] == outcome, (code, approved)
    finally:
        globals()["run_ego"] = real

    # Parallel scheduling: least-loaded spread across profiles, queueing instead of 429, queue overflow 429.
    barrier = threading.Barrier(3, timeout=3)
    picked_profiles: list[str] = []
    pick_lock = threading.Lock()
    parallel_pool = FlowPool(max_concurrency=3, max_per_profile=2, max_queue=4)

    def concurrent_stub(*args):
        with pick_lock:
            picked_profiles.append(args[-1])
        barrier.wait()  # proves all 3 jobs run simultaneously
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

    # Queuing when full: 2nd job waits for 1st to finish instead of failing with 429.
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
    # 3rd job overflows max_queue=1 -> 429
    overflow = run_job("x", "1:1", 10, "image", None, None, "a", attempt=second_job, pool=small_pool)
    assert overflow[0] == 429, overflow
    release_first.set()
    t1.join(5)
    t2.join(5)
    # Reference image temp file writing & REF_FILES injection in generate().
    captured_refs: list[tuple[list[str], list[bytes]]] = []

    def fake_ego_refs(script, workdir, timeout):
        if "const OUT" in script:
            for line in script.splitlines():
                if line.startswith("const REF_FILES = "):
                    paths = json.loads(line.removeprefix("const REF_FILES = ").removesuffix(";"))
                    captured_refs.append((paths, [Path(p).read_bytes() for p in paths]))
                    break
            Path(workdir, "media.bin").write_bytes(b"out-image")
            Path(workdir, "media.bin.json").write_text(json.dumps({"mime": "image/png"}), encoding="utf-8")
        return ""

    globals()["run_ego"] = fake_ego_refs
    try:
        st, body, outcome = generate(
            "edit this", "16:9", 30, "image", None, None, "a",
            images=((b"ref-one", ".png"), (b"ref-two", ".jpg")),
        )
        assert st == 200 and outcome == "ok" and body["mime"] == "image/png"
        assert len(captured_refs) == 1
        paths, contents = captured_refs[0]
        assert len(paths) == 2 and paths[0].endswith("/ref-0.png") and paths[1].endswith("/ref-1.jpg")
        assert contents == [b"ref-one", b"ref-two"]
        assert all(not Path(p).exists() for p in paths)  # temp dir cleaned up
    finally:
        globals()["run_ego"] = real

    assert order == ["first-start", "first-end", "second"], order
    assert all(s == 200 for s, _ in q_results), q_results
    print("selftest OK")


def main() -> None:
    if "--selftest" in sys.argv:
        return selftest()
    Handler.token = load_env("FLOW_BRIDGE_TOKEN")
    if not Handler.token:
        sys.exit("FLOW_BRIDGE_TOKEN is empty: set it in the environment or in .env")
    print(f"flow bridge listening on http://{HOST}:{PORT} "
          f"(concurrency={POOL.max_concurrency}, per_profile={POOL.max_per_profile}, queue={POOL.max_queue})")
    BridgeServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
