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
MAX_PROMPT = 15000
MAX_REF_IMAGES = 4
MAX_REF_IMAGE_BYTES = 40 * 1024 * 1024
MAX_REF_TOTAL_BYTES = 100 * 1024 * 1024
MAX_BODY = 160 * 1024 * 1024
REF_IMAGE_MIMES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/avif": ".avif",
}
REF_VIDEO_MIMES = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-m4v": ".m4v",
    "video/3gpp": ".3gp",
    "video/x-msvideo": ".avi",
    "video/webm": ".webm",
}
REF_MEDIA_MIMES = {**REF_IMAGE_MIMES, **REF_VIDEO_MIMES}
DEFAULT_PROFILES = "flow_01,flow_02,flow_03"
DEFAULT_MAX_CONCURRENCY = 4
DEFAULT_MAX_PER_PROFILE = 2
DEFAULT_MAX_QUEUE = 128
DEFAULT_QUEUE_TIMEOUT = 900
DEFAULT_SPACE_IDLE_TTL = 60
DEFAULT_MAX_JOBS_PER_SPACE = 50
DEFAULT_PROFILES_CACHE_TTL = 5.0
DEFAULT_PROFILE_COOLDOWN = 120
DEFAULT_SWW_COOLDOWN = 3600  # 1 hour hard rest after "Something went wrong"

EGO_START_LOCK = threading.Lock()
_PROFILES_LOCK = threading.Lock()
_PROFILES_INFLIGHT: tuple[threading.Event, list] | None = None
_PROFILES_CACHE: tuple[float, list[dict]] | None = None

# Auto moves to the next profile only for these: nothing was generated or charged.
SWITCH = ("not_signed_in", "no_access", "no_profile", "no_credits", "needs_consent", "not_started")
NO_PROFILE = "no Flow profile is selected: tick at least one in the admin UI under Flow accounts"
NO_CREDITS = re.compile(r"(?:not|n't) (?:have )?enough (?:\w+ )?credits|insufficient (?:\w+ )?credits"
                        r"|out of (?:\w+ )?credits|choose a lower-cost option|lower-cost option"
                        r"|không (?:có )?đủ (?:số )?tín dụng|hết tín dụng|tùy chọn (?:chi phí )?thấp hơn")
RATE_LIMIT = re.compile(r"đạt đến giới hạn|đạt giới hạn|vượt quá giới hạn|giới hạn.{0,40}mô hình"
                        r"|hạn mức|còn 0 lượt|còn 0 ảnh|hết lượt tạo|chuyển sang.{0,40}mô hình khác|chuyển sang.{0,30}nano banana"
                        r"|daily limit|usage limit|rate limit|daily image generation quota|quota for|0 images left"
                        r"|reached (?:your |the )?limit|limit reached"
                        r"|switch to (?:another model|nano banana)|try again later")
HIGH_DEMAND = re.compile(
    r"high demand|heavy traffic|experiencing (?:high|unusually high) (?:demand|load|traffic)"
    r"|currently overloaded|overloaded|temporarily unavailable|too many requests"
    r"|asking too fast|slow down|nhu cầu cao|lưu lượng (?:truy cập )?cao|quá tải"
    r"|hỏi quá nhanh|hỏi chậm chút|tạm thời không khả dụng"
)
TAKEOVER = re.compile(r"control of this task space is with the user|takeover in the browser")
POLICY = re.compile(r"polic|guideline|violat|chính sách|vi phạm|nguyên tắc")
FAILURE = re.compile(r"something went wrong|\berror\b|\bfail(?:ed|ure|s)?\b"
                     r"|(?<!xin )\blỗi\b|không thành công|thất bại")
SOMETHING_WENT_WRONG = re.compile(r"something went wrong|đã xảy ra lỗi", re.IGNORECASE)
CANNOT = re.compile(r"\bcan't\b|\bcannot\b|\bunable\b|không thể")

# Which media on the page is the result. Passed to page.evaluate, so it is self-contained;
# tests/test_flow_page.py runs it against HTML fixtures.
PAGE_JS = r"""
const flowScan = ({ files, approved, before, want, loose, scroll }) => {
  if (!location.pathname.includes("/project/") && !location.pathname.includes("/video/")) return null;
  // Tile and ingredient chip share the asset; only the size suffix after the last "=" differs.
  const asset = (url) => (url || "").replace(/=[^=]*$/, "");
  const isAsb = (url) => !!url && url.startsWith("https://flow.google.com/asb/");
  const urls = (root, media) => [...root.querySelectorAll(media)]
    .flatMap((m) => [m.src, m.currentSrc, m.poster]).filter(Boolean);
  const chips = [...document.querySelectorAll(
    "flow-image-ingredient-chip, flow-video-ingredient-chip, flow-static-image-chip, flow-static-video-chip")];
  const ignored = new Set([...before, ...chips.flatMap((c) => urls(c, "img, video"))].map(asset));
  const attached = chips.filter((c) => {
    if (!c.closest("flow-chat-ingredient-row")) return false;
    const m = c.querySelector("img, video");
    // A video chip that shows no media at all counts: its tile is in `before` (approval, composer chip).
    if (!m) return c.matches("flow-video-ingredient-chip");
    return m.tagName === "IMG" ? m.complete && m.naturalWidth > 0 : !!(m.currentSrc || m.src || m.poster);
  }).length;
  // Until every reference shows its chip, a source tile cannot be told from a result.
  const images = attached < files ? [] : [
    ...document.querySelectorAll("flow-a2ui-message-renderer img"),
    ...(files ? document.querySelectorAll("flow-image-tile img") : document.images),
  ].filter((i) => i.complete && Math.max(i.naturalWidth, i.naturalHeight) > 300 &&
    isAsb(i.src) && !ignored.has(asset(i.src)) &&
    !i.closest("flow-agent-session-thumbnail")); // side bar: may show another session
  const image = images.find((i) => Math.abs(i.naturalWidth / i.naturalHeight / want - 1) < 0.08) ||
    (loose ? images[0] : null);
  const all = [...document.querySelectorAll("flow-video-tile")];
  const tileUrls = (t) => urls(t, "img.thumbnail, video");
  // With reference files nothing is generated before the approval: every tile until then is a source.
  const tiles = files && !approved ? [] : all.filter((t) => !tileUrls(t).some((u) => ignored.has(asset(u))));
  const last = (list) => list.filter((t) => t.closest("flow-a2ui-message-renderer")).at(-1) || list.at(-1);
  const playerOf = (t) => {
    const v = t.querySelector("video");
    return v ? (v.currentSrc || v.src || null) : null;
  };
  const playing = last(tiles.filter((t) => isAsb(playerOf(t))));
  const tile = last(tiles.filter((t) => t.querySelector("img.thumbnail, video")));
  // New Flow opens the result in a video editor: a <video> outside flow-video-tile.
  const inChipOrSide = (el) => !!el.closest(
    "flow-static-video-chip, flow-video-ingredient-chip, flow-chat-ingredient-row, flow-agent-session-thumbnail");
  const vidUrls = (v) => [v.src, v.currentSrc, v.poster,
    ...[...v.querySelectorAll("source")].map((s) => s.src)].filter(Boolean);
  const newVideos = files && !approved ? [] : [...document.querySelectorAll("video")]
    .filter((v) => !inChipOrSide(v) && vidUrls(v).some((u) => !ignored.has(asset(u))));
  const resultVideo = last(newVideos);
  const resultVideoSrc = resultVideo
    ? (resultVideo.currentSrc || resultVideo.src ||
       [...resultVideo.querySelectorAll("source")].map((s) => s.src).find(Boolean) || null)
    : null;
  const player = playing ? playerOf(playing) : resultVideoSrc;
  let at = null;
  const clickable = tile || resultVideo;
  if (scroll && clickable && !player) {
    clickable.scrollIntoView({ block: "center" });
    const r = clickable.getBoundingClientRect();
    at = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }
  return {
    at,
    chips: attached,
    image: image ? image.src : null,
    player,
    tiles: tiles.length,
    tileUrls: all.flatMap(tileUrls),
    tileText: tiles.map((t) => t.innerText).join(" ").normalize("NFC"),
    thumbnail: !!tile || !!resultVideo,
  };
};
"""

# Persistent ego-browser worker daemon: keeps one TaskSpace + Flow page alive across
# sequential jobs and exposes a localhost-only authenticated HTTP control socket.
WORKER_SCRIPT = PAGE_JS + r"""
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
  if (forceHome || !curUrl.startsWith("https://flow.google.com") ||
      /^https:\/\/flow\.google\.com\/(project|video)\//.test(curUrl)) {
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

async function fetchCredits() {
  try {
    return await page.evaluate(async () => {
      const wiz = window.WIZ_global_data || {};
      if (!wiz.SNlM0e) return null;
      const body = new URLSearchParams();
      body.set("f.req", JSON.stringify([[["nzlxg", "[]", null, "generic"]]]));
      body.set("at", wiz.SNlM0e);
      const url = `/_/AiSandboxAngularFrontend/data/batchexecute?rpcids=nzlxg&source-path=%2F&bl=${encodeURIComponent(wiz.cfb2h || "")}&f.sid=${encodeURIComponent(wiz.FdrFJe || "")}&hl=en&rt=c`;
      const res = await fetch(url, { method: "POST", credentials: "include", body });
      if (!res.ok) return null;
      const txt = await res.text();
      const m = txt.match(/\["wrb\.fr","nzlxg","((?:\\.|[^"\\])*)"/);
      if (!m) return null;
      const arr = JSON.parse(JSON.parse('"' + m[1] + '"'));
      if (!Array.isArray(arr)) return null;
      const resetAt = Array.isArray(arr[6]) && typeof arr[6][0] === "number" ? arr[6][0] : null;
      // Google batchexecute/protobuf omits zero integers as null: when resetAt is present, null means 0 credits.
      const remaining = typeof arr[0] === "number" ? arr[0]
        : (typeof arr[5] === "number" ? arr[5] : (resetAt !== null ? 0 : null));
      const limit = typeof arr[5] === "number" ? arr[5] : null;
      return remaining === null ? null : { remaining, limit, reset_at: resetAt };
    });
  } catch {
    return null;
  }
}

// Accepting Google's upload terms is the owner's decision: without it, nothing is clicked.
async function dismissMediaConsentDialog(accept) {
  let asked = false;
  try {
    asked = await page.evaluate((accept) => {
      const btns = [...document.querySelectorAll("mat-dialog-container button, [role='dialog'] button")];
      if (!btns.length) return false;
      const text = (b) => (b.innerText || "").normalize("NFC").trim();
      const target =
        btns.find((b) => /do not show again|không hiển thị lại/i.test(text(b))) ||
        btns.find((b) => /i agree|tôi đồng ý|^agree$|^đồng ý$/i.test(text(b)));
      if (target) {
        if (accept) target.click();
        return true;
      }
      return false;
    }, accept);
  } catch {}
  if (asked && !accept) {
    fail("needs_consent", "Flow asks to accept its upload terms: open https://flow.google.com with this profile, "
      + "add a file and accept once (images and videos are asked separately), or turn on accepting the terms "
      + "in the admin page under Flow accounts");
  }
}

async function runOne(job) {
  let approved = false, credits = null, reply = "", creditInfo = null;
  const KIND = job.kind;
  const RATIO = job.ratio;
  const TEXT = job.text;
  const OUT = job.out;
  const REF_FILES = job.refFiles || [];
  const TIMEOUT = job.timeout || 240;
  const REQUIRED_CREDITS = typeof job.requiredCredits === "number" ? job.requiredCredits : 0;
  const deadline = Date.now() + TIMEOUT * 1000;
  try {
    await ensureComposer(!!job.reset);
    if (KIND === "video" && REQUIRED_CREDITS > 0) {
      creditInfo = await fetchCredits();
      if (creditInfo && typeof creditInfo.remaining === "number" && creditInfo.remaining < REQUIRED_CREDITS) {
        return {
          error: `Not enough Flow credits (${creditInfo.remaining} available${job.mode ? "" : `, need ${REQUIRED_CREDITS}`})`,
          code: "no_credits",
          reply: `You don't have enough credits (${creditInfo.remaining} < ${REQUIRED_CREDITS}).`,
          creditInfo,
          credits: null,
          approved: false,
        };
      }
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
      // First-time video upload pops a "Rights to use this video" Material dialog.
      await sleep(700);
      await dismissMediaConsentDialog(job.acceptTerms);
      const hasVideoRef = REF_FILES.some((f) => /\.(mp4|mov|m4v|3gp|avi|webm)$/i.test(f));
      const waitUploadMs = hasVideoRef ? 60000 : 30000;
      const uploadDeadline = Date.now() + waitUploadMs;
      let attached = false;
      while (Date.now() < uploadDeadline) {
        await dismissMediaConsentDialog(job.acceptTerms);
        attached = await page.evaluate((expected) => {
          if (/flow is experiencing high demand/i.test(document.body.innerText)) return "high_demand";
          const imgChips = [...document.querySelectorAll("flow-static-image-chip img.chip-image")];
          const vidChips = [...document.querySelectorAll("flow-static-video-chip video.chip-video")];
          if (imgChips.length + vidChips.length < expected) return false;
          if (!imgChips.every((img) => img.complete && img.naturalWidth > 0)) return false;
          if (!vidChips.every((vid) => vid.readyState >= 1 || !!(vid.src || vid.currentSrc))) return false;
          const bar = document.querySelector("flow-ingredient-bar");
          if (bar && bar.querySelector('mat-spinner, mat-progress-spinner, [role="progressbar"]')) return false;
          return true;
        }, REF_FILES.length);
        if (attached === "high_demand") fail("upload_high_demand", "Flow is experiencing high demand during upload");
        if (attached) break;
        await sleep(500);
      }
      if (!attached) {
        fail("error", "Timed out waiting for reference files to attach in Flow");
      }
      await sleep(500);
      await dismissMediaConsentDialog(job.acceptTerms); // it can show up late
    }
    await page.click(box);
    await page.keyboard.insertText(TEXT);
    // Taken with the references attached and right before Start: none of these can be the result.
    const beforeState = await page.evaluate(() => {
      const norm = (s) => (s || "").normalize("NFC").replace(/\u2019/g, "'").trim();
      return {
        path: location.pathname,
        a2uiCount: document.querySelectorAll("flow-chat-feed flow-a2ui-message-renderer").length,
        media: [...document.querySelectorAll("img, video")]
          .flatMap((m) => [m.src, m.currentSrc, m.poster]).filter(Boolean),
        tail: norm(document.body.innerText).slice(-600),
      };
    });
    const before = beforeState.media;
    const startBtn = 'loc=css:button[aria-label="Start generation"], button[aria-label="Bắt đầu tạo"]';
    const domClickStart = () => page.evaluate(() => {
      const norm = (s) => (s || "").normalize("NFC").trim();
      const b = [...document.querySelectorAll("button[aria-label]")].find((el) =>
        /^(Start generation|Bắt đầu tạo)$/.test(norm(el.getAttribute("aria-label"))));
      if (!b || b.disabled || b.getAttribute("aria-disabled") === "true") return false;
      b.click();
      return true;
    }).catch(() => false);
    const dismissOverlay = async () => {
      if (page.keyboard && typeof page.keyboard.press === "function") {
        await page.keyboard.press("Escape").catch(() => {});
        await sleep(200);
      }
    };
    const clickStart = async () => {
      try {
        await page.click(startBtn);
      } catch (clickErr) {
        // A dialog/backdrop can intercept pointer events: dismiss with Escape and retry real click first.
        await dismissOverlay();
        try {
          await page.click(startBtn);
        } catch (retryErr) {
          const clicked = await domClickStart();
          if (!clicked) throw retryErr || clickErr;
        }
      }
    };
    await clickStart();
    const tail = async () => " | " + await page.evaluate(() => {
      const dlg = document.querySelector("[role='dialog'], mat-dialog-container");
      const btn = [...document.querySelectorAll("button[aria-label]")].find((el) =>
        /^(Start generation|Bắt đầu tạo)$/.test((el.getAttribute("aria-label") || "").normalize("NFC").trim()));
      const btnState = btn ? (btn.disabled || btn.getAttribute("aria-disabled") === "true" ? "disabled" : "enabled") : "missing";
      return `url=${location.pathname} start=${btnState} dialog=${dlg ? "yes" : "no"} page: ` + document.body.innerText.slice(-300);
    });
    const probe = () => page.evaluate(({ path, a2uiCount, tail: prevTail }) => {
      if (!location.pathname.includes("/project/") && !location.pathname.includes("/video/")) {
        return /flow is experiencing high demand/i.test(document.body.innerText) ? "high_demand" : null;
      }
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
        fallbackReply = nodes.at(-1) || norm(feedEl.innerText).slice(-600);
      }
      const pageTail = norm(document.body.innerText).slice(-600);
      const isNewProject = location.pathname !== path;
      const newParts = [];
      if (a2uiReplies.length > a2uiCount) newParts.push(a2uiReplies.slice(a2uiCount).join(" "));
      if (isNewProject || pageTail !== prevTail) newParts.push(fallbackReply, pageTail);
      const newText = newParts.filter(Boolean).join(" ");
      const limitHint = /giới hạn|hạn mức|còn 0 lượt|còn 0 ảnh|hết lượt tạo|chuyển sang.*nano banana|switch to.*nano banana|daily limit|usage limit|reached.*limit|0 images left|daily image generation quota/i.test(newText);
      const noCreditsText = a2uiReplies.length > a2uiCount ? a2uiReplies.slice(a2uiCount).join(" ") : newText;
      const noCreditsHint = /choose a lower-cost option|lower-cost option|(?:not|n't) (?:have )?enough (?:\w+ )?credits|insufficient (?:\w+ )?credits|out of (?:\w+ )?credits|không (?:có )?đủ (?:số )?tín dụng|hết tín dụng|tùy chọn (?:chi phí )?thấp hơn/i.test(noCreditsText);
      const offeredCredits = noCreditsHint
        ? [...noCreditsText.matchAll(/\((\d+(?:[.,]\d+)?)\s*(?:credits?|tín dụng)\)/gi)]
            .map((m) => Math.floor(Number(m[1].replace(",", "."))))
            .filter((n) => Number.isFinite(n) && n >= 0)
        : [];
      const maxOfferedCredits = offeredCredits.length ? Math.max(...offeredCredits) : null;
      const hasRetryButton = [...document.querySelectorAll("button")].some((b) =>
        !b.disabled && b.getAttribute("aria-disabled") !== "true" &&
        /^(try again|thử lại)$/i.test(norm(b.innerText)));
      const highDemandHint = /high demand|heavy traffic|experiencing (?:high|unusually high) (?:demand|load|traffic)|currently overloaded|overloaded|temporarily unavailable|too many requests|asking too fast|slow down|nhu cầu cao|lưu lượng (?:truy cập )?cao|quá tải|hỏi quá nhanh|hỏi chậm chút|tạm thời không khả dụng/i.test(newText);
      const errorHint = /(something went wrong|please try again|generation failed|failed to generate|đã xảy ra lỗi|hãy thử lại|không thể tạo|không thành công)/i.test(newText)
        || (hasRetryButton && /error|lỗi|try again|thử lại/i.test(pageTail));
      const group = [...document.querySelectorAll('[role="radiogroup"], mat-radio-group')]
        .find((g) => /Từ chối|\bReject\b/.test(norm(g.innerText)));
      let el = group;
      for (let i = 0; i < 3 && el?.parentElement && !/tín dụng|credit/i.test(norm(el.innerText)); i++) el = el.parentElement;
      const hasStop = labels.some((l) => l === "Stop" || l === "Dừng");
      const startEnabled = [...document.querySelectorAll("button[aria-label]")].some((b) =>
        /^(Start generation|Bắt đầu tạo)$/.test(norm(b.getAttribute("aria-label"))) &&
        !b.disabled && b.getAttribute("aria-disabled") !== "true");
      return {
        idle: labels.some((l) => l === "Start generation" || l === "Bắt đầu tạo") && !hasStop,
        startEnabled,
        hasStop,
        reply: a2uiReplies.at(-1) || fallbackReply || ((limitHint || noCreditsHint || highDemandHint || errorHint) ? pageTail : ""),
        limitHint,
        noCreditsHint,
        maxOfferedCredits,
        highDemandHint,
        errorHint,
        hasRetryButton,
        uploadFailed: /failed to upload|upload failed|tải lên thất bại|không thể tải lên/i.test(pageTail),
        question: el ? norm(el.innerText) : null,
        vi: !!group && norm(group.innerText).includes("Từ chối"),
      };
    }, beforeState);
    const grace = KIND === "video" ? 15000 : 12000;
    let idleSince = null;
    let unnamedSince = null;
    const [w, h] = RATIO.split(":").map(Number);
    const scan = (opts = {}) => page.evaluate(flowScan,
      { files: REF_FILES.length, approved, before, want: w / h, loose: false, scroll: false, ...opts });
    const findVideo = async () => {
      const found = await scan({ scroll: true });
      // Already playing: clicking again would only pause it.
      if (found?.player) return found.player;
      if (!found?.at) return null;
      await page.mouse.click(found.at.x, found.at.y);
      await sleep(3000);
      return (await scan())?.player;
    };
    const findImage = async (loose = false) => (await scan({ loose }))?.image;
    const clickRetry = () => page.evaluate(() => {
      const norm = (s) => (s || "").normalize("NFC").trim();
      const btns = [...document.querySelectorAll("button")].filter((b) =>
        !b.disabled && b.getAttribute("aria-disabled") !== "true" &&
        /^(try again|thử lại)$/i.test(norm(b.innerText)));
      const b = btns.at(-1);
      if (!b) return false;
      b.click();
      return true;
    }).catch(() => false);
    const START_TIMEOUT_MS = typeof job.startTimeoutMs === "number" ? Math.max(1000, job.startTimeoutMs) : 25000;
    const START_RETRY_MS = Math.min(4000, Math.floor(START_TIMEOUT_MS / 2));
    const RETRY_DELAY_MS = typeof job.retryDelayMs === "number" ? Math.max(0, job.retryDelayMs) : 2500;
    const GRACE_MS = typeof job.graceMs === "number" ? Math.max(1000, job.graceMs) : grace;
    const waitForMedia = async () => {
      const startAttemptAt = Date.now();
      let enteredWorkspace = false;
      let startRetried = false;
      let projectStartRetried = false;
      let tryAgainCount = 0;
      let tryAgainAt = 0;
      while (Date.now() < deadline) {
        await sleep(2000);
        const chat = await probe();
        if (chat === "high_demand") fail(REF_FILES.length && !approved ? "upload_high_demand" : "high_demand", "Flow is experiencing high demand");
        const media = await scan();
        if (!chat || !media) {
          if (!enteredWorkspace) {
            const elapsed = Date.now() - startAttemptAt;
            if (!startRetried && elapsed >= START_RETRY_MS) {
              startRetried = true;
              await dismissOverlay();
              await clickStart().catch(() => {});
            } else if (elapsed >= START_TIMEOUT_MS) {
              fail("not_started", "Flow did not leave the home page after Start generation" + await tail());
            }
          }
          continue;
        }
        enteredWorkspace = true;
        const state = { ...media, ...chat };
        reply = state.reply || reply;
        // Flow attaches the chip locally at once; the real upload can still fail after Start.
        if (REF_FILES.length > 0 && !approved && !state.hasStop &&
            (state.uploadFailed || /no images in your project yet|didn't attach the input image|attach the image you'd like to use|attach or upload the input image/i.test(reply))) {
          if (state.highDemandHint) fail("upload_high_demand", "Flow is experiencing high demand during upload");
          fail("error", "Flow failed to upload the reference file" + await tail());
        }
        if (state.question && !approved) {
          idleSince = null;
          if (KIND !== "video") continue;
          const question = state.question;
          const videos = [...question.matchAll(/(?<![\d.,])(\d+(?:[.,]\d+)?)\s*video/gi)].map((m) => m[1]);
          const price = question.match(/(\d+(?:[.,]\d+)?)\s*(?:tín dụng|credit)/i);
          const reject = () => page.click(`loc=role:radio[name="${state.vi ? "Từ chối" : "Reject"}"]`);
          if (!price || !videos.length || videos.some((n) => n !== "1")) {
            await reject();
            fail("error", "Rejected the spend approval: " + question.slice(0, 600));
          }
          // Until the chat names every reference, the source video could be taken for the result.
          if (state.chips < REF_FILES.length) {
            unnamedSince ??= Date.now();
            if (Date.now() - unnamedSince < 20000) continue;
            await reject();
            fail("error", `Rejected the spend approval: the references were not attached (${state.chips} of ${REF_FILES.length})`);
          }
          const asked = Number(price[1].replace(",", "."));
          creditInfo = (await fetchCredits()) || creditInfo;
          if (creditInfo && asked > creditInfo.remaining) {
            await reject();
            fail("no_credits", `Not enough Flow credits (${creditInfo.remaining} available, Flow asks ${asked})`);
          }
          // Nothing is generated yet: with references, every tile so far is a source.
          if (REF_FILES.length > 0) before.push(...((await scan())?.tileUrls || []));
          approved = true;
          credits = asked;
          await page.click(`loc=role:radio[name="${state.vi ? "Phê duyệt" : "Approve"}"]`);
          continue;
        }
        const src = await (KIND === "video" ? findVideo() : findImage(false));
        if (src) return src;
        const hasPendingVideo = KIND === "video" && (approved || state.tiles > 0);
        if (state.noCreditsHint && !state.hasStop && !hasPendingVideo) {
          if (typeof state.maxOfferedCredits === "number") {
            creditInfo = { ...(creditInfo || {}), remaining: state.maxOfferedCredits };
          }
          fail("no_credits", typeof state.maxOfferedCredits === "number"
            ? `Not enough Flow credits (Flow suggests options up to ${state.maxOfferedCredits} credits)`
            : "Not enough Flow credits");
        }
        if (state.limitHint && !state.hasStop && !hasPendingVideo) {
          fail("declined", "Flow model limit reached");
        }
        if (state.highDemandHint && !state.hasStop && (!hasPendingVideo || state.hasRetryButton)) {
          if (tryAgainCount > 0 && Date.now() - tryAgainAt < 8000) continue;
          const maxHdRetries = KIND === "image" ? 2 : (!approved ? 1 : 0);
          if (state.hasRetryButton && tryAgainCount < maxHdRetries) {
            if (RETRY_DELAY_MS > 0) await sleep(RETRY_DELAY_MS);
            const retried = await clickRetry();
            if (retried) {
              tryAgainCount += 1;
              tryAgainAt = Date.now();
              idleSince = null;
              continue;
            }
          }
          fail("high_demand", "Flow is under high demand");
        }
        if (state.errorHint && !state.hasStop && (!hasPendingVideo || state.hasRetryButton)) {
          if (tryAgainCount > 0 && Date.now() - tryAgainAt < 8000) continue;
          // Before video spend approval, nothing has been charged so 1 Try again click is safe.
          if (state.hasRetryButton && tryAgainCount < 1 && (KIND === "image" || !approved)) {
            if (KIND === "video" && RETRY_DELAY_MS > 0) await sleep(RETRY_DELAY_MS);
            const retried = await clickRetry();
            if (retried) {
              tryAgainCount += 1;
              tryAgainAt = Date.now();
              idleSince = null;
              continue;
            }
          }
          fail("failed", "Flow reported that the generation failed");
        }
        if (!state.idle) { idleSince = null; continue; }
        idleSince ??= Date.now();
        if (Date.now() - idleSince < GRACE_MS || (KIND === "video" && state.thumbnail)) continue;
        if (KIND === "image" && REF_FILES.length > 0) {
          const loose = await findImage(true);
          if (loose) return loose;
        }
        if (!approved && !state.tiles) {
          if (state.reply) fail("declined", "Flow did not start a generation");
          if (state.startEnabled) {
            if (!projectStartRetried) {
              projectStartRetried = true;
              idleSince = null;
              await dismissOverlay();
              await clickStart().catch(() => {});
              continue;
            }
            fail("not_started", "Flow stayed idle in project with unsent prompt" + await tail());
          }
        } else if (FAILED.test(state.reply + " " + state.tileText)) {
          reply = state.reply || state.tileText;
          fail("failed", "Flow reported that the generation failed");
        }
      }
      fail("timeout", `Timed out waiting for the generated ${KIND}` + (reply ? "" : await tail()));
    };
    const src = await waitForMedia();
    if (KIND === "video") {
      if (/^https?:/i.test(src)) {
        const p2 = await task.newPage();
        try {
          await p2.goto(src, { timeout: 30000 });
          const res = await p2.fetch(await p2.url(), { saveAs: OUT, timeout: 120000 });
          if (!res.ok) throw new Error("Video download failed: HTTP " + res.status);
        } finally {
          await p2.close().catch(() => {});
        }
      } else {
        // blob:/data: URL from the new video editor: fetch inside the Flow page.
        const dataUrl = await page.evaluate(async (url) => {
          if (url.startsWith("data:")) return url;
          const res = await fetch(url, { credentials: "include" });
          if (!res.ok) throw new Error("Video download failed: HTTP " + res.status);
          const blob = await res.blob();
          return await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.onerror = () => reject(reader.error);
            reader.readAsDataURL(blob);
          });
        }, src);
        await fs.writeFile(OUT, Buffer.from(dataUrl.split(",", 2)[1] || "", "base64"));
      }
      const creditInfo = await fetchCredits();
      return { mime: "video/mp4", credits, creditInfo };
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
  } catch (failure) {
    let err = failure;
    if (REF_FILES.length && !job.acceptTerms && !approved) {
      // A dialog that came late is the real cause, not the step that timed out behind it.
      try { await dismissMediaConsentDialog(false); } catch (consent) { err = consent; }
    }
    return {
      error: String((err && err.message) || err),
      code: (err && err.flow) || "error",
      reply: reply.slice(0, 600),
      credits,
      approved,
      ...(approved ? {} : { creditInfo }),
    };
  }
}

let bootCredits = null;
try {
  const profile = (await profiles()).find((p) => p.name === PROFILE);
  if (!profile) fail("no_profile", "ego-browser profile not found: " + PROFILE);
  task = await createTaskSpace(SPACE, { profileId: profile.id });
  page = task.page("p1");
  await ensureComposer(true);
  bootCredits = await fetchCredits();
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
  if (body.op === "credits") {
    const creditInfo = await fetchCredits();
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ credits: creditInfo }));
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
await fs.writeFile(PORT_FILE, JSON.stringify({ port: srv.address().port, credits: bootCredits }), "utf8");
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

# Batch credit check across selected profiles via Flow's nzlxg RPC (runs on bridge startup or on demand).
CHECK_CREDITS_SCRIPT = r"""
const fs = await import("node:fs/promises");
const allProfiles = await profiles();
const out = await Promise.all(NAMES.map(async (name) => {
  const p = allProfiles.find((x) => x.name === name);
  if (!p) return { name, error: "no_profile" };
  const space = "flow-cr-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7);
  let task = null;
  try {
    task = await createTaskSpace(space, { profileId: p.id });
    const page = task.page("p1");
    await page.goto("https://flow.google.com");
    try {
      await page.waitForFunction(() => !!(window.WIZ_global_data && window.WIZ_global_data.SNlM0e), undefined, { timeout: 25000 });
    } catch {
      const host = new URL(await page.url()).hostname;
      return { name, error: host === "accounts.google.com" ? "not_signed_in" : "no_access" };
    }
    const res = await page.evaluate(async () => {
      const wiz = window.WIZ_global_data || {};
      if (!wiz.SNlM0e) return null;
      const body = new URLSearchParams();
      body.set("f.req", JSON.stringify([[["nzlxg", "[]", null, "generic"]]]));
      body.set("at", wiz.SNlM0e);
      const url = `/_/AiSandboxAngularFrontend/data/batchexecute?rpcids=nzlxg&source-path=%2F&bl=${encodeURIComponent(wiz.cfb2h || "")}&f.sid=${encodeURIComponent(wiz.FdrFJe || "")}&hl=en&rt=c`;
      const r = await fetch(url, { method: "POST", credentials: "include", body });
      if (!r.ok) return null;
      const txt = await r.text();
      const m = txt.match(/\["wrb\.fr","nzlxg","((?:\\.|[^"\\])*)"/);
      if (!m) return null;
      const arr = JSON.parse(JSON.parse('"' + m[1] + '"'));
      if (!Array.isArray(arr)) return null;
      const resetAt = Array.isArray(arr[6]) && typeof arr[6][0] === "number" ? arr[6][0] : null;
      // Google batchexecute/protobuf omits zero integers as null: when resetAt is present, null means 0 credits.
      const remaining = typeof arr[0] === "number" ? arr[0]
        : (typeof arr[5] === "number" ? arr[5] : (resetAt !== null ? 0 : null));
      const limit = typeof arr[5] === "number" ? arr[5] : null;
      return remaining === null ? null : { remaining, limit, reset_at: resetAt };
    });
    return res ? { name, ...res } : { name, error: "unavailable" };
  } catch (e) {
    return { name, error: String((e && e.message) || e).slice(0, 200) };
  } finally {
    if (task) await task.finish({ keep: [] }).catch(() => {});
  }
}));
await fs.writeFile(OUT, JSON.stringify(out), "utf8");
"""


def video_credit_cost(duration: int | None, resolution: str | None) -> int:
    """Flow video credit pricing: 1 credit/sec for 360p, 3 credits/sec for 720p."""
    dur = max(1, int(duration if duration is not None else 5))
    rate = 1 if resolution == "360p" else 3
    return dur * rate


def video_credit_minimum(duration: int | None, resolution: str | None, mode: str | None) -> int:
    """Credits a profile needs before it is tried. Flow alone prices an edit or extend, in its approval
    question; the cheapest plain rate is only a lower bound for them, never a price to show.
    An edit keeps the clip's length, so the requested duration says nothing about it."""
    return 1 if mode == "edit" else video_credit_cost(duration, "360p" if mode else resolution)


class ProfileCreditsStore:
    """Thread-safe cache of per-profile Google Flow credit balances (used to gate video generation only)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        self._checking = False

    def update(self, profile: str, info: dict | None) -> None:
        if not profile or not isinstance(info, dict):
            return
        rem = info.get("remaining")
        if not isinstance(rem, (int, float)) or isinstance(rem, bool):
            return
        entry = {
            "remaining": int(rem),
            "limit": int(info["limit"]) if isinstance(info.get("limit"), (int, float)) else None,
            "reset_at": int(info["reset_at"]) if isinstance(info.get("reset_at"), (int, float)) else None,
            "checked_at": time.time(),
            "error": None,
        }
        with self._lock:
            self._data[profile] = entry

    def record_error(self, profile: str, err: str) -> None:
        if not profile:
            return
        with self._lock:
            prev = self._data.get(profile, {})
            self._data[profile] = {**prev, "error": err, "checked_at": time.time()}

    def spend(self, profile: str, spent: int | float | None) -> None:
        if not profile or spent is None or spent <= 0:
            return
        with self._lock:
            cur = self._data.get(profile)
            if cur and isinstance(cur.get("remaining"), int):
                self._data[profile] = {
                    **cur,
                    "remaining": max(0, cur["remaining"] - int(round(spent))),
                    "checked_at": time.time(),
                }

    def get(self, profile: str) -> dict | None:
        with self._lock:
            cur = self._data.get(profile)
            return dict(cur) if cur else None

    def known_remaining(self, profile: str, now: float | None = None) -> int | None:
        """Return known remaining credits if checked and not past reset_at, else None."""
        cur = self.get(profile)
        if not cur or not isinstance(cur.get("remaining"), int):
            return None
        ts = time.time() if now is None else now
        reset_at = cur.get("reset_at")
        if isinstance(reset_at, int) and reset_at > 0 and ts >= reset_at:
            return None  # credits have likely reset; allow re-check on next load
        return cur["remaining"]

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self._data.items()}

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


PROFILE_CREDITS = ProfileCreditsStore()
_CREDITS_CHECK_LOCK = threading.Lock()


def check_profiles_credits(names: list[str] | None = None) -> dict[str, dict]:
    """Check Google Flow credits for selected profiles (reusing warm spaces first, else lightweight ego check)."""
    targets = list(names) if names is not None else selected_profiles(max_age=PROFILES_CACHE_TTL)
    if not targets:
        return {}
    with _CREDITS_CHECK_LOCK:
        # First query any already-warm idle workers (zero browser boot!)
        remaining_to_boot: list[str] = []
        for name in targets:
            info = SPACES.query_warm_credits(name)
            if info is not None:
                PROFILE_CREDITS.update(name, info)
            else:
                remaining_to_boot.append(name)
        if remaining_to_boot:
            # Batch at most 4 profiles at a time so we don't overload ego-browser
            for i in range(0, len(remaining_to_boot), 4):
                batch = remaining_to_boot[i:i + 4]
                with tempfile.TemporaryDirectory(prefix="flow-credits-", ignore_cleanup_errors=True) as tmp:
                    out = Path(tmp, "credits.json")
                    try:
                        run_ego(build_script(CHECK_CREDITS_SCRIPT, NAMES=batch, OUT=out.as_posix()), tmp, 75)
                        if out.is_file():
                            for item in json.loads(out.read_text(encoding="utf-8")):
                                pname = item.get("name")
                                if not pname:
                                    continue
                                if "remaining" in item:
                                    PROFILE_CREDITS.update(pname, item)
                                elif item.get("error"):
                                    PROFILE_CREDITS.record_error(pname, str(item["error"]))
                    except Exception as exc:  # noqa: BLE001
                        print(f"flow credits check failed for {batch}: {exc}", flush=True)
    return {name: PROFILE_CREDITS.get(name) or {} for name in targets}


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
    raw_profiles = ego_profiles(max_age=max_age) if max_age > 0 else ego_profiles()
    credits_map = PROFILE_CREDITS.snapshot()
    live = []
    for p in sorted(raw_profiles, key=lambda p: p["name"].casefold()):  # listed order = Auto order
        cinfo = credits_map.get(p["name"])
        live.append({
            **p,
            "selected": p[key] in wanted,
            "missing": False,
            **({"credits": cinfo.get("remaining"),
                "credits_limit": cinfo.get("limit"),
                "credits_reset_at": cinfo.get("reset_at"),
                "credits_checked_at": cinfo.get("checked_at"),
                "credits_error": cinfo.get("error")} if cinfo else {}),
        })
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
    if code in ("not_signed_in", "no_access", "no_profile", "needs_consent"):
        return 503, message
    if code in ("high_demand", "upload_high_demand"):
        return 503, (f"{message}: {reply}" if reply else message)
    if code == "timeout":
        return 504, message + (f" | last Flow reply: {reply}" if reply else "")
    if code == "no_credits":
        return 402, message
    if code not in ("declined", "failed"):
        return 502, message
    text = unicodedata.normalize("NFC", reply).lower().replace("\u2019", "'")
    status = next((status for pattern, status in ((NO_CREDITS, 402), (HIGH_DEMAND, 503), (RATE_LIMIT, 402),
                                                  (POLICY, 400), (FAILURE, 502), (CANNOT, 400))
                   if pattern.search(text)), 502)
    return status, f"{message}: {reply}"


def accept_terms() -> bool:
    """The owner's saved consent to Google's upload terms; off unless the file says true."""
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))["accept_terms"] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def build_text(prompt: str, ratio: str, kind: str, duration: int | None, resolution: str | None,
               background: str | None = None, mode: str | None = None) -> str:
    if mode == "edit":
        return f"Edit the attached video (do not create a new one from scratch, 1 video): {prompt}"
    if mode == "extend":
        return (f"Extend the attached video by {duration} seconds, continuing seamlessly from its last frame "
                f"(1 video). {prompt}")
    if kind == "video":
        return f"create 1 video {duration} seconds, {ratio}, {resolution}. {prompt}"
    if background == "transparent":
        return (f"Create 1 image using Nano Banana 3 with a fully transparent background "
                f"(no background, isolated subject on transparent alpha PNG): {prompt}, aspect ratio {ratio}")
    if background == "opaque":
        return f"Tạo đúng 1 hình ảnh có nền đầy đủ (không trong suốt): {prompt}, tỉ lệ {ratio}"
    return f"Tạo đúng 1 hình ảnh: {prompt}, tỉ lệ {ratio}"


def parse_images(raw: object) -> tuple[tuple[bytes, str], ...]:
    """Validate optional base64 reference image/video data URLs -> immutable tuple of (decoded_bytes, ext)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError("images must be a list of image/video data URLs")
    if len(raw) > MAX_REF_IMAGES:
        raise ValueError(f"images supports at most {MAX_REF_IMAGES} reference files")
    parsed: list[tuple[bytes, str]] = []
    total_bytes = 0
    mib = 1024 * 1024
    for idx, item in enumerate(raw):
        if not isinstance(item, str):
            raise ValueError(f"images[{idx}] must be an image/video data URL string")
        head, sep, b64 = item.partition(";base64,")
        if not sep or not head.startswith("data:"):
            raise ValueError(f"images[{idx}] must be a base64 image/video data URL")
        mime = head[5:].strip().lower()
        ext = REF_MEDIA_MIMES.get(mime)
        if not ext:
            raise ValueError(f"images[{idx}] unsupported reference MIME type: {mime or 'empty'}")
        try:
            decoded = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"images[{idx}] invalid base64 payload") from exc
        if not decoded:
            raise ValueError(f"images[{idx}] reference data is empty")
        if len(decoded) > MAX_REF_IMAGE_BYTES:
            raise ValueError(f"images[{idx}] exceeds {MAX_REF_IMAGE_BYTES // mib} MiB limit")
        total_bytes += len(decoded)
        if total_bytes > MAX_REF_TOTAL_BYTES:
            raise ValueError(f"total reference media size exceeds {MAX_REF_TOTAL_BYTES // mib} MiB limit")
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
                    if isinstance(info.get("credits"), dict):
                        PROFILE_CREDITS.update(self.profile, info["credits"])
                        rem = info["credits"].get("remaining")
                        print(f"flow boot: profile {self.profile}: credits={rem}", flush=True)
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
        mode: str | None = None,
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
                "text": build_text(prompt, ratio, kind, duration, resolution, background, mode),
                "ratio": ratio,
                "timeout": timeout,
                "kind": kind,
                "out": out.as_posix(),
                "refFiles": ref_files,
                "reset": self.jobs_run > 0,
                "acceptTerms": accept_terms(),  # read per job: no restart needed
                "mode": mode,
                "requiredCredits": video_credit_minimum(duration, resolution, mode) if kind == "video" else 0,
            }
            try:
                result = self._call(payload, timeout=timeout + (240 if kind == "video" else 60))
            except Exception as exc:  # noqa: BLE001
                self.alive = False
                raise RuntimeError(f"Flow worker RPC failed: {exc}") from exc

            self.jobs_run += 1
            self.last_used = time.monotonic()

            if isinstance(result.get("creditInfo"), dict):
                PROFILE_CREDITS.update(self.profile, result["creditInfo"])
            if result.get("credits") is not None:
                print(f"flow {kind}: approved {result['credits']} credits", flush=True)
                if not isinstance(result.get("creditInfo"), dict):
                    PROFILE_CREDITS.spend(self.profile, result["credits"])
            if "error" in result:
                code = str(result.get("code") or "error")
                err_msg = str(result["error"])
                reply_str = str(result.get("reply") or "")
                if TAKEOVER.search(err_msg.lower()):
                    code = "no_access"
                if code == "high_demand" and result.get("approved"):
                    code = "failed"
                status, message = classify(code, reply_str, err_msg)
                if status == 402 and code in ("declined", "failed") and not result.get("approved"):
                    code = "no_credits"
                elif status == 503 and code in ("declined", "failed") and not result.get("approved"):
                    norm_reply = unicodedata.normalize("NFC", reply_str).lower().replace("\u2019", "'")
                    if HIGH_DEMAND.search(norm_reply):
                        code = "high_demand"
                # Keep the warm TaskSpace if the page itself is healthy (clean refusal or video credit skip);
                # recycle on profile/auth/timeout/DOM/high_demand errors so the next job gets a fresh space.
                keep = (code == "declined" and status != 402) or (code == "no_credits" and kind == "video")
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

    def query_warm_credits(self, profile: str) -> dict | None:
        """Query live credits from an idle warm worker if one is available (without creating a new space)."""
        worker: SpaceWorker | None = None
        with self._lock:
            bucket = self._idle.get(profile)
            if bucket:
                worker = bucket.pop()
                if not bucket:
                    self._idle.pop(profile, None)
                self._checked_out.add(worker)
        if worker is None:
            return None
        info: dict | None = None
        alive = False
        try:
            proc = getattr(worker, "proc", None)
            if worker.alive and (proc is None or proc.poll() is None):
                res = worker._call({"op": "credits"}, timeout=15)
                if isinstance(res.get("credits"), dict):
                    info = res["credits"]
                alive = True
        except Exception:  # noqa: BLE001
            worker.alive = False
        finally:
            with self._lock:
                self._checked_out.discard(worker)
                if alive and worker.alive:
                    worker.last_used = time.monotonic()
                    self._idle.setdefault(profile, []).append(worker)
            if not alive or not worker.alive:
                self._close_async(worker)
        return info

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
    __slots__ = ("candidates", "kind", "event", "assigned", "cancelled")

    def __init__(self, candidates: list[str], kind: str = "all") -> None:
        self.candidates = tuple(candidates)
        self.kind = kind
        self.event = threading.Event()
        self.assigned: str | None = None
        self.cancelled = False


class FlowPool:
    """Bounded FIFO parallel slot scheduler across Flow profiles with warm-space affinity & per-kind cooldown."""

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
        # Cooldowns scoped by kind: "all" (auth/access/missing), "image" (image daily limit), "video" (video credits).
        self._cooldown_until: dict[str, dict[str, float]] = {"all": {}, "image": {}, "video": {}}
        # Hard rest (e.g., 1h after "Something went wrong"): profile is strictly excluded until expiry.
        self._rest_until: dict[str, float] = {}
        self._waiters: collections.deque[_QueueWaiter] = collections.deque()

    def set_warm_check(self, fn: Callable[[str], bool]) -> None:
        self._warm_check = fn

    def set_limits(
        self,
        max_concurrency: int | None = None,
        max_per_profile: int | None = None,
        max_queue: int | None = None,
    ) -> dict:
        """Hot-swap pool limits at runtime and immediately wake queued waiters if capacity increased."""
        with self._lock:
            if max_concurrency is not None:
                self.max_concurrency = min(32, max(1, int(max_concurrency)))
            if max_per_profile is not None:
                self.max_per_profile = min(16, max(1, int(max_per_profile)))
            if max_queue is not None:
                self.max_queue = min(512, max(0, int(max_queue)))
            self._dispatch_locked()
            return {
                "active_total": self._active_total,
                "active_by_profile": dict(self._active_by_profile),
                "waiting": len(self._waiters),
                "max_concurrency": self.max_concurrency,
                "max_per_profile": self.max_per_profile,
                "max_queue": self.max_queue,
            }

    def cooldown(self, profile: str, seconds: float, kind: str = "all") -> None:
        """Temporarily deprioritize a broken/rate-limited profile (scoped to kind or 'all')."""
        if seconds <= 0:
            return
        bucket = kind if kind in self._cooldown_until else "all"
        until = time.monotonic() + float(seconds)
        with self._lock:
            m = self._cooldown_until[bucket]
            m[profile] = max(m.get(profile, 0.0), until)

    def clear_cooldown(self, profile: str, kind: str = "all") -> None:
        with self._lock:
            self._cooldown_until["all"].pop(profile, None)
            if kind in self._cooldown_until:
                self._cooldown_until[kind].pop(profile, None)

    def rest(self, profile: str, seconds: float) -> None:
        """Hard-exclude a profile for `seconds` (never overridden even if it is the only candidate)."""
        if seconds <= 0:
            return
        until = time.monotonic() + float(seconds)
        with self._lock:
            self._rest_until[profile] = max(self._rest_until.get(profile, 0.0), until)

    def rest_remaining(self, profile: str) -> float:
        now = time.monotonic()
        with self._lock:
            until = self._rest_until.get(profile, 0.0)
            if until <= now:
                self._rest_until.pop(profile, None)
                return 0.0
            return until - now

    def has_waiting_for(self, profile: str) -> bool:
        with self._lock:
            return any(not w.cancelled and profile in w.candidates for w in self._waiters)

    def acquire(self, candidates: list[str], deadline: float, kind: str = "all") -> str | None:
        """Reserve a slot on the least-loaded eligible profile (FIFO fairness when queued)."""
        waiter: _QueueWaiter | None = None
        with self._lock:
            if not self._waiters:
                picked = self._pick(candidates, kind=kind)
                if picked is not None:
                    self._take(picked)
                    return picked
            if len(self._waiters) >= self.max_queue:
                raise OverflowError("Flow queue is full; retry later")
            waiter = _QueueWaiter(candidates, kind=kind)
            self._waiters.append(waiter)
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
        if not self._waiters:
            return
        remaining: collections.deque[_QueueWaiter] = collections.deque()
        while self._waiters:
            w = self._waiters.popleft()
            if w.cancelled:
                continue
            if all(self._rest_until.get(n, 0) > time.monotonic() for n in w.candidates):
                w.event.set()
                continue
            picked = self._pick(w.candidates, kind=w.kind)
            if picked is not None:
                self._take(picked)
                w.assigned = picked
                w.event.set()
            else:
                remaining.append(w)
        self._waiters = remaining

    def _cooldown_for(self, profile: str, kind: str, now: float) -> float:
        all_t = self._cooldown_until["all"].get(profile, 0.0)
        kind_t = self._cooldown_until.get(kind, {}).get(profile, 0.0) if kind != "all" else 0.0
        val = max(all_t, kind_t)
        return val if val > now else 0.0

    def _pick(self, candidates: Sequence[str], kind: str = "all") -> str | None:
        if self._active_total >= self.max_concurrency:
            return None
        now = time.monotonic()
        for bucket in self._cooldown_until.values():
            for p in [k for k, v in bucket.items() if v <= now]:
                bucket.pop(p, None)
        for p in [k for k, v in self._rest_until.items() if v <= now]:
            self._rest_until.pop(p, None)
        active_candidates = [n for n in candidates if self._rest_until.get(n, 0.0) <= now]
        if not active_candidates:
            return None
        healthy = [n for n in active_candidates if self._cooldown_for(n, kind, now) == 0.0]
        pool_candidates = healthy if healthy else active_candidates
        best: str | None = None
        best_key: tuple[int, int, float] | None = None
        for name in pool_candidates:
            load = self._active_by_profile.get(name, 0)
            if load >= self.max_per_profile:
                continue
            warm_rank = 0 if self._warm_check(name) else 1
            cool_until = self._cooldown_for(name, kind, now)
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
            cooldowns: dict[str, float] = {}
            for bucket in self._cooldown_until.values():
                for k, v in bucket.items():
                    if v > now:
                        cooldowns[k] = max(cooldowns.get(k, 0.0), round(v - now, 1))
            resting = {k: round(v - now, 1) for k, v in self._rest_until.items() if v > now}
            return {
                "active_total": self._active_total,
                "active_by_profile": dict(self._active_by_profile),
                "waiting": len(self._waiters),
                "max_concurrency": self.max_concurrency,
                "max_per_profile": self.max_per_profile,
                "max_queue": self.max_queue,
                "cooldown_by_profile": cooldowns,
                "resting_by_profile": resting,
            }


def generate(prompt: str, ratio: str, timeout: int, kind: str, duration: int | None,
             resolution: str | None, profile: str,
             images: Sequence[tuple[bytes, str]] = (),
             background: str | None = None,
             mode: str | None = None,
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
            images=images, background=background, mode=mode,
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
            background: str | None = None, mode: str | None = None, attempt=generate,
            pool: FlowPool | None = None, allowed: list[str] | None = None,
            queue_timeout: int | None = None, task_id: str | None = None,
            credits_store: ProfileCreditsStore | None = None,
            high_demand_retries: int = 2, high_demand_delay: float = 3.0,
            sww_cooldown: float | None = None) -> tuple[int, dict]:
    """An explicit profile is tried alone; Auto spreads across least-loaded profiles and fails over on SWITCH.

    For kind == 'video', known credit balances gate profile eligibility (see video_credit_minimum);
    kind == 'image' is never gated by credits.
    """
    names = [profile] if profile else (list(allowed) if allowed is not None else selected_profiles())
    if not names:
        return 400, {"error": NO_PROFILE}
    cstore = credits_store or PROFILE_CREDITS
    remaining = list(names)
    if kind == "video":
        needed = video_credit_minimum(duration, resolution, mode)
        eligible: list[str] = []
        skipped_low: list[tuple[str, int]] = []
        for n in remaining:
            known = cstore.known_remaining(n)
            if known is not None and known < needed:
                skipped_low.append((n, known))
            else:
                eligible.append(n)
        if not eligible:
            best_name, best_cr = max(skipped_low, key=lambda x: x[1])
            return 402, {
                "error": (f"profile {best_name}: not enough Flow credits to {mode} the video "
                          f"(max available: {best_cr})") if mode else
                         (f"profile {best_name}: not enough Flow credits for {duration}s {resolution} video "
                          f"(requires {needed} credits, max available: {best_cr})"),
                "profile": best_name,
            }
        # Prefer higher known credit balances for video so low-balance profiles are tried last.
        eligible.sort(key=lambda n: (
            0 if (cstore.known_remaining(n) is not None) else 1,
            -(cstore.known_remaining(n) or 0),
        ))
        remaining = eligible
    scheduler = pool or POOL
    sww_rest_sec = SWW_COOLDOWN if sww_cooldown is None else float(sww_cooldown)
    wait_budget = max(timeout, QUEUE_TIMEOUT if queue_timeout is None else queue_timeout)
    queue_deadline = time.monotonic() + wait_budget
    hd_retries_left = max(0, int(high_demand_retries)) if kind == "image" else 0
    retry_pool = list(remaining)
    last_name: str | None = None
    status, body = 502, {"error": "no Flow profile attempted"}
    if task_id:
        LIVE_JOBS.register(task_id, kind, ratio, profile)
    try:
        while remaining:
            if task_id:
                LIVE_JOBS.set_queued(task_id)
            try:
                name = scheduler.acquire(remaining, queue_deadline, kind=kind)
            except OverflowError as exc:
                if last_name is not None:
                    break
                return 429, {"error": str(exc)}
            if name is None:
                if last_name is not None:
                    break
                seconds, profile_name = min((scheduler.rest_remaining(n), n) for n in remaining)
                if seconds > 0:
                    mins = max(1, round(seconds / 60))
                    return 503, {"error": f"profile {profile_name}: resting for {mins}m", "profile": profile_name}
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
                        **({"background": background} if background else {}),
                        **({"mode": mode} if mode else {}))
                except Exception as exc:  # noqa: BLE001
                    status, body, code = 502, {"error": str(exc)}, "error"
                # Mark the profile before release dispatches the next queued job.
                if code == "upload_high_demand":
                    scheduler.rest(name, 900)
                elif code == "failed" and SOMETHING_WENT_WRONG.search(str(body.get("error") or "")):
                    scheduler.rest(name, sww_rest_sec)
            finally:
                scheduler.release(name)
            sys.stdout.write(f"flow {kind}: profile {name}: {code} {status}\n")
            sys.stdout.flush()
            if code == "upload_high_demand":
                continue
            if code in SWITCH:
                # Credits/quota cooldown is scoped to the current kind so video credit exhaustion
                # never blocks image generation (and image daily limit never blocks video).
                cool_scope = kind if code == "no_credits" else "all"
                scheduler.cooldown(name, PROFILE_COOLDOWN, kind=cool_scope)
                continue
            if code == "high_demand":
                cool_sec = min(PROFILE_COOLDOWN, 20.0 if kind == "image" else 30.0)
                scheduler.cooldown(name, cool_sec, kind=kind)
                if remaining:
                    continue
                if kind == "image" and hd_retries_left > 0 and time.monotonic() < queue_deadline:
                    hd_retries_left -= 1
                    wait_sec = min(max(0.0, float(high_demand_delay)), max(0.0, queue_deadline - time.monotonic()))
                    if wait_sec > 0:
                        time.sleep(wait_sec)
                    remaining = list(retry_pool)
                    continue
            if code == "failed" and SOMETHING_WENT_WRONG.search(str(body.get("error") or "")):
                if sww_rest_sec > 0:
                    sys.stdout.write(f"flow {kind}: profile {name}: resting {int(sww_rest_sec)}s after Something went wrong\n")
                    sys.stdout.flush()
                if kind == "image" and remaining:
                    remaining = [n for n in remaining if scheduler.rest_remaining(n) <= 0]
                    if remaining:
                        continue
            elif code == "failed" and kind == "video":
                scheduler.cooldown(name, min(PROFILE_COOLDOWN, 20.0), kind="video")
            if code == "ok":
                scheduler.clear_cooldown(name, kind=kind)
            break
    finally:
        if task_id:
            LIVE_JOBS.finish(task_id)
    if "error" in body and last_name is not None:
        body = {**body, "error": f"profile {last_name}: {body['error']}"}
    return status, {**body, **({"profile": last_name} if last_name is not None else {})}


def parse_job(data: object, allowed: list[str] | None = None) -> tuple[
    str, str, int, str, int | None, str | None, str | None, tuple[tuple[bytes, str], ...], str | None,
    str | None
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
    mode = data.get("mode")
    if mode is not None and (mode not in ("edit", "extend") or kind != "video"
                             or sum(ext in REF_VIDEO_MIMES.values() for _, ext in images) != 1):
        raise ValueError("mode must be edit or extend, for kind video with exactly one reference video")
    return prompt, ratio, min(1800, max(30, timeout)), kind, duration, resolution, profile, images, background, mode


def parse_queue_timeout(data: object) -> int | None:
    """Optional seconds a job may wait for a slot (None = QUEUE_TIMEOUT). ValueError on a bad value."""
    value = data.get("queue_timeout") if isinstance(data, dict) else None
    if value is None:
        return None
    if type(value) is not int or not 30 <= value <= 7200:
        raise ValueError("queue_timeout must be an integer from 30 to 7200")
    return value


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
SETTINGS = SELECTION.with_name("flow_settings.json")  # written by app.py
CONFIG_FILE = SELECTION.with_name("flow_config.json")  # written by app.py / POST /config
QUEUE_TIMEOUT = load_int_env("FLOW_QUEUE_TIMEOUT", DEFAULT_QUEUE_TIMEOUT, 30, 3600)
PROFILES_CACHE_TTL = float(load_int_env("FLOW_PROFILES_CACHE_TTL", int(DEFAULT_PROFILES_CACHE_TTL), 0, 60))
PROFILE_COOLDOWN = float(load_int_env("FLOW_PROFILE_COOLDOWN", DEFAULT_PROFILE_COOLDOWN, 0, 3600))
SWW_COOLDOWN = float(load_int_env("FLOW_SWW_COOLDOWN", DEFAULT_SWW_COOLDOWN, 0, 86400))

_CONFIG_BOUNDS = {
    "max_concurrency": (1, 32),
    "max_per_profile": (1, 16),
    "max_queue": (0, 512),
}


def load_saved_config() -> dict[str, int]:
    """Read persisted pool limits from data/flow_config.json; ignore missing or corrupt entries."""
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key, (lo, hi) in _CONFIG_BOUNDS.items():
        val = raw.get(key)
        if type(val) is int and lo <= val <= hi:
            out[key] = val
    return out


def save_config(values: dict[str, int]) -> dict[str, int]:
    """Persist validated pool limits atomically so hot-swapped values survive bridge restarts."""
    merged = {**load_saved_config()}
    for key, (lo, hi) in _CONFIG_BOUNDS.items():
        val = values.get(key)
        if type(val) is int and lo <= val <= hi:
            merged[key] = val
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
    except OSError:
        pass
    return merged


_SAVED_CONFIG = load_saved_config()
SPACES = SpacePool(
    idle_ttl=load_int_env("FLOW_SPACE_IDLE_TTL", DEFAULT_SPACE_IDLE_TTL, 0, 3600),
    max_jobs_per_space=load_int_env("FLOW_MAX_JOBS_PER_SPACE", DEFAULT_MAX_JOBS_PER_SPACE, 1, 500),
)
POOL = FlowPool(
    max_concurrency=_SAVED_CONFIG.get(
        "max_concurrency", load_int_env("FLOW_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY, 1, 32)),
    max_per_profile=_SAVED_CONFIG.get(
        "max_per_profile", load_int_env("FLOW_MAX_PER_PROFILE", DEFAULT_MAX_PER_PROFILE, 1, 16)),
    max_queue=_SAVED_CONFIG.get(
        "max_queue", load_int_env("FLOW_MAX_QUEUE", DEFAULT_MAX_QUEUE, 0, 512)),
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
                "credits_by_profile": PROFILE_CREDITS.snapshot(),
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
        if self.path == "/profiles/check-credits":
            try:
                check_profiles_credits()
                self.reply(200, {"profiles": flow_profiles(max_age=PROFILES_CACHE_TTL)})
            except Exception as exc:  # noqa: BLE001
                self.reply(502, {"error": str(exc)})
            return
        if self.path == "/config":
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 < length <= 4096:
                    raise ValueError("invalid body size")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("body must be a JSON object")
                def _opt_int(key: str, lo: int, hi: int) -> int | None:
                    val = data.get(key)
                    if val is None:
                        return None
                    if type(val) is not int or not lo <= val <= hi:
                        raise ValueError(f"{key} must be an integer from {lo} to {hi}")
                    return val
                mc = _opt_int("max_concurrency", 1, 32)
                mp = _opt_int("max_per_profile", 1, 16)
                mq = _opt_int("max_queue", 0, 512)
                snap = POOL.set_limits(max_concurrency=mc, max_per_profile=mp, max_queue=mq)
                save_config({
                    "max_concurrency": snap["max_concurrency"],
                    "max_per_profile": snap["max_per_profile"],
                    "max_queue": snap["max_queue"],
                })
                self.reply(200, {"pool": POOL.snapshot()})
            except ValueError as exc:
                self.reply(400, {"error": str(exc)})
            return
        if self.path != "/generate":
            return self.reply(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError("invalid body size")
            raw_payload = json.loads(self.rfile.read(length).decode("utf-8"))
            allowed = selected_profiles(max_age=PROFILES_CACHE_TTL)
            job = parse_job(raw_payload, allowed=allowed)
            queue_timeout = parse_queue_timeout(raw_payload)
            raw_tid = raw_payload.get("task_id") if isinstance(raw_payload, dict) else None
            task_id = raw_tid.strip()[:64] if isinstance(raw_tid, str) and raw_tid.strip() else None
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - ego-browser unavailable
            return self.reply(503, {"error": f"could not list ego-browser profiles: {exc}"})
        try:
            status, body = run_job(*job, allowed=allowed, task_id=task_id, queue_timeout=queue_timeout)
        except Exception as exc:  # noqa: BLE001
            status, body = 502, {"error": str(exc)}
        self.reply(status, body)


def selftest() -> None:
    global SELECTION, SETTINGS, CONFIG_FILE
    SELECTION = Path(tempfile.gettempdir(), f"no-selection-{uuid.uuid4().hex}.json")  # ignore the real one
    SETTINGS = SELECTION.with_name(f"no-settings-{uuid.uuid4().hex}.json")
    CONFIG_FILE = SELECTION.with_name(f"no-config-{uuid.uuid4().hex}.json")
    live = [{"id": n, "name": n, "isDefault": False} for n in PROFILES]
    globals()["ego_profiles"] = lambda max_age=0.0: [dict(p) for p in live]  # never the real browser
    hostile = 'a "b" \'c\' `d` ${process.exit(1)}\n\\ </script> \u2028 tiếng Việt'
    script = build_script("// body\n", PROMPT=hostile)
    first, rest = script.split("\n", 1)
    assert rest == "// body\n" and first.isascii()
    assert json.loads(first.removeprefix("const PROMPT = ").removesuffix(";")) == hostile
    # Verify 9:16 portrait fix is present in WORKER_SCRIPT
    assert "Math.max(i.naturalWidth, i.naturalHeight) > 300" in WORKER_SCRIPT
    assert "flow-static-video-chip video.chip-video" in WORKER_SCRIPT
    assert "resultVideoSrc" in WORKER_SCRIPT and 'includes("/video/")' in WORKER_SCRIPT
    assert "nzlxg" in WORKER_SCRIPT
    assert video_credit_cost(5, "360p") == 5
    assert video_credit_cost(10, "360p") == 10
    assert video_credit_cost(5, "720p") == 15
    assert video_credit_cost(10, "720p") == 30
    assert parse_job({"prompt": "x", "ratio": "1:1", "timeout": 5}) == ("x", "1:1", 30, "image", None, None, None, (), None, None)
    assert parse_job({"prompt": "x", "ratio": "9:16", "kind": "video"}) == ("x", "9:16", 240, "video", 5, "720p", None, (), None, None)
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
    mp4_b64 = base64.b64encode(b"\x00\x00\x00\x18ftypmp42fake").decode()
    parsed_refs = parse_job({
        "prompt": "x", "ratio": "1:1",
        "images": [
            f"data:image/png;base64,{png_b64}",
            f"data:image/jpeg;base64,{jpg_b64}",
            f"data:video/mp4;base64,{mp4_b64}",
        ],
    })[7]
    assert parsed_refs == (
        (b"\x89PNG\r\n\x1a\nfake", ".png"),
        (b"\xff\xd8\xff\xe0fake", ".jpg"),
        (b"\x00\x00\x00\x18ftypmp42fake", ".mp4"),
    )
    for mime, ext in REF_MEDIA_MIMES.items():
        assert parse_images([f"data:{mime};base64,{png_b64}"]) == ((b"\x89PNG\r\n\x1a\nfake", ext),), mime
    assert len(parse_images([f"data:image/png;base64,{png_b64}"] * MAX_REF_IMAGES)) == MAX_REF_IMAGES
    for bad_imgs in (
        f"data:image/png;base64,{png_b64}",
        123,
        [123],
        ["https://example.com/a.png"],
        ["data:image/png,notbase64"],
        ["data:audio/mpeg;base64," + png_b64],
        ["data:application/pdf;base64," + png_b64],
        ["data:image/svg+xml;base64," + png_b64],
        ["data:image/png;base64,!!!not-base64!!!"],
        ["data:image/png;base64,"],
        [f"data:image/png;base64,{png_b64}"] * (MAX_REF_IMAGES + 1),
        ["data:image/png;base64," + base64.b64encode(b"x" * (MAX_REF_IMAGE_BYTES + 1)).decode()],
        ["data:video/mp4;base64," + base64.b64encode(b"x" * (36 * 1024 * 1024)).decode()] * 3,
    ):
        try:
            parse_job({"prompt": "x", "ratio": "1:1", "images": bad_imgs})
        except ValueError:
            continue
        raise AssertionError(f"Expected ValueError for bad images: {type(bad_imgs)}")
    assert len(parse_job({"prompt": "p" * 15000, "ratio": "1:1"})[0]) == 15000
    try:
        parse_job({"prompt": "p" * 15001, "ratio": "1:1"})
    except ValueError as exc:
        assert "15000" in str(exc)
    else:
        raise AssertionError("Expected ValueError for a 15001 character prompt")
    assert parse_queue_timeout({}) is None and parse_queue_timeout({"queue_timeout": 3600}) == 3600
    for bad_wait in (29, 7201, "60", 60.0, True):
        try:
            parse_queue_timeout({"queue_timeout": bad_wait})
        except ValueError:
            continue
        raise AssertionError(bad_wait)
    video = {"prompt": "x", "ratio": "16:9", "kind": "video"}
    assert parse_job({**video, "duration": 10, "resolution": "360p"})[4:6] == (10, "360p")
    clip, still = f"data:video/mp4;base64,{mp4_b64}", f"data:image/png;base64,{png_b64}"
    assert parse_job({**video, "images": [clip]})[9] is None
    for mode in ("edit", "extend"):
        assert parse_job({**video, "images": [still, clip], "mode": mode})[9] == mode
    for bad in ({**video, "mode": "edit"}, {**video, "mode": "edit", "images": [still]},
                {**video, "mode": "extend", "images": [clip, clip]},
                {"prompt": "x", "ratio": "1:1", "mode": "edit", "images": [clip]},
                *({**video, "mode": m, "images": [clip]} for m in ("", "auto", "restyle", 1, ["edit"])),
                {"prompt": " ", "ratio": "1:1"}, {"prompt": "x", "ratio": "2:1"}, [],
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
        assert selected_profiles() == ["main", "x"] and refused("y") and not refused("main") and not refused("x")
        ego(("0", "main"), ("1", "renamed"), ("2", "y"), ("3", "new"))
        assert marks() == [("main", True, False), ("new", False, False), ("renamed", True, False),
                           ("y", False, False)]
        assert not refused("renamed") and refused("x") and refused("new")
        ego(("0", "main"), ("2", "y"))
        assert marks()[-1] == ("x", True, True) and selected_profiles() == ["main"] and refused("x")
        # isDefault only means "used last": Auto picks it, and neither browser script filters on it.
        assert run_job("x", "1:1", 60, "image", None, None, None, attempt=lambda *a: (200, {}, "ok"),
                       pool=FlowPool(1, 1, 1)) == (200, {"profile": "main"})
        assert not any("isDefault" in s for s in (WORKER_SCRIPT, CHECK_CREDITS_SCRIPT))
        for text in ('{"selected": []}', "junk"):
            SELECTION.write_text(text, encoding="utf-8")
            assert refused(None) and run_job("x", "1:1", 60, "image", None, None, None)[0] == 400, text
    finally:
        SELECTION.unlink(missing_ok=True)
    assert build_text("p", "16:9", "video", 5, "360p") == "create 1 video 5 seconds, 16:9, 360p. p"
    edit_text = build_text("p", "16:9", "video", 5, "360p", mode="edit")
    assert edit_text.startswith("Edit the attached video") and edit_text.endswith(": p"), edit_text
    extend_text = build_text("p", "16:9", "video", 3, "360p", mode="extend")
    assert extend_text.startswith("Extend the attached video by 3 seconds") and extend_text.endswith(" p"), extend_text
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
                         ("timeout", 504), ("error", 502), ("no_credits", 402)):
        assert classify(code, "policy", "m")[0] == status, code
    assert classify("timeout", "still working", "m")[1] == "m | last Flow reply: still working"

    # Upload terms: off unless the saved value is true, read again for each job.
    worker = SpaceWorker.__new__(SpaceWorker)
    worker.profile, worker.proc, worker.jobs_run = "a", None, 0
    sent: list[bool] = []

    def consent_call(payload, timeout):
        sent.append(payload["acceptTerms"])
        return {"error": "Flow asks to accept its upload terms", "code": "needs_consent"}

    worker._call = consent_call
    try:
        for text in (None, "junk", "[]", '{"accept_terms": "true"}', '{"accept_terms": true}'):
            if text is not None:
                SETTINGS.write_text(text, encoding="utf-8")
            worker.alive = True
            status, _, code, keep = worker.run_job("x", "1:1", 60, "image", None, None)
            assert (status, code, keep, worker.alive) == (503, "needs_consent", False, False)
    finally:
        SETTINGS.unlink(missing_ok=True)
    assert sent == [False, False, False, False, True] and "needs_consent" in SWITCH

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

        def run_job(self, prompt, ratio, timeout, kind, duration, resolution, images=(), background=None, mode=None):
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

    # Video-only credit gating: 360p = 1 cr/s, 720p = 3 cr/s; images are NEVER blocked by 0 credits.
    cs = ProfileCreditsStore()
    cs.update("a", {"remaining": 0, "limit": 50, "reset_at": int(time.time()) + 3600})
    cs.update("b", {"remaining": 10, "limit": 50, "reset_at": int(time.time()) + 3600})
    cs.update("c", {"remaining": 30, "limit": 50, "reset_at": int(time.time()) + 3600})
    seen_cr: list[tuple[str, str]] = []

    def cr_stub(prompt, ratio, timeout, kind, duration, resolution, prof, **_kw):
        seen_cr.append((kind, prof))
        return 200, {}, "ok"

    cr_pool = FlowPool(max_concurrency=4, max_per_profile=2, max_queue=16)
    # 5s 720p needs 15 cr -> skips a (0) and b (10), picks c (30)!
    st_v720, b_v720 = run_job("v", "16:9", 30, "video", 5, "720p", None,
                              attempt=cr_stub, pool=cr_pool, allowed=["a", "b", "c"], credits_store=cs)
    assert st_v720 == 200 and b_v720["profile"] == "c" and seen_cr == [("video", "c")], (st_v720, b_v720, seen_cr)
    # 5s 360p needs 5 cr -> skips a (0), picks b (10)!
    seen_cr.clear()
    st_v360, b_v360 = run_job("v", "16:9", 30, "video", 5, "360p", None,
                              attempt=cr_stub, pool=cr_pool, allowed=["a", "b"], credits_store=cs)
    assert st_v360 == 200 and b_v360["profile"] == "b" and seen_cr == [("video", "b")], (st_v360, b_v360, seen_cr)
    # 10s 720p needs 30 cr -> only a (0) & b (10) allowed -> fast 402 without even calling attempt!
    seen_cr.clear()
    st_402, b_402 = run_job("v", "16:9", 30, "video", 10, "720p", None,
                            attempt=cr_stub, pool=cr_pool, allowed=["a", "b"], credits_store=cs)
    assert st_402 == 402 and seen_cr == [], (st_402, b_402, seen_cr)
    # Edit/extend: the estimate is a lower bound, so 10 credits are enough to ask Flow for its price...
    for mode in ("edit", "extend"):
        seen_kw: list[dict] = []
        st_mode, _ = run_job("v", "16:9", 30, "video", 5, "720p", "b", mode=mode, pool=cr_pool, credits_store=cs,
                             attempt=lambda *_a, **kw: (seen_kw.append(kw), (200, {}, "ok"))[1])
        assert st_mode == 200 and seen_kw == [{"mode": mode}], (st_mode, seen_kw)
        # ...and it is never stated as the price.
        st_low, b_low = run_job("v", "16:9", 30, "video", 5, "720p", "a", mode=mode,
                                attempt=cr_stub, pool=cr_pool, credits_store=cs)
        assert st_low == 402 and "requires" not in b_low["error"], b_low
    # An edit ignores the requested duration: 9 credits are not refused before asking.
    cs.update("d", {"remaining": 9, "limit": 50, "reset_at": int(time.time()) + 3600})
    st_edit, b_edit = run_job("v", "16:9", 30, "video", 10, "720p", "d", mode="edit", pool=cr_pool,
                              credits_store=cs, attempt=lambda *_a, **_kw: (200, {}, "ok"))
    assert st_edit == 200, b_edit
    # Image on profile "a" (0 credits!) MUST still succeed!
    st_img0, b_img0 = run_job("i", "1:1", 30, "image", None, None, "a",
                              attempt=cr_stub, pool=cr_pool, allowed=["a"], credits_store=cs)
    assert st_img0 == 200 and b_img0["profile"] == "a" and seen_cr == [("image", "a")], (st_img0, b_img0, seen_cr)
    # Video no_credits cooldown on "a" does NOT block image on "a".
    cr_pool.cooldown("a", 60, kind="video")
    seen_cr.clear()
    st_img_after, b_img_after = run_job("i", "1:1", 30, "image", None, None, None,
                                        attempt=cr_stub, pool=cr_pool, allowed=["a", "b"], credits_store=cs)
    assert st_img_after == 200 and b_img_after["profile"] == "a", (st_img_after, b_img_after)
    # New Flow lower-cost suggestion classifies as 402 (insufficient credits) and video prefers higher balance.
    assert classify("declined", "Choose a lower-cost option below. Use Omni 1.2 Flash at 360p for 5s (5 credits)")[0] == 402
    seen_cr.clear()
    st_pref, b_pref = run_job("v", "16:9", 30, "video", 5, "360p", None,
                              attempt=cr_stub, pool=FlowPool(4, 2, 8), allowed=["b", "c"], credits_store=cs)
    assert st_pref == 200 and b_pref["profile"] == "c" and seen_cr == [("video", "c")], (st_pref, b_pref, seen_cr)
    # Hot-swap pool limits: raising max_concurrency wakes a queued waiter immediately.
    hs_pool = FlowPool(max_concurrency=1, max_per_profile=2, max_queue=4)
    assert hs_pool.acquire(["a", "b"], time.monotonic() + 5) == "a"
    woke: list[str | None] = []
    wt = threading.Thread(target=lambda: woke.append(hs_pool.acquire(["a", "b"], time.monotonic() + 5)))
    wt.start()
    time.sleep(0.05)
    assert woke == [], "waiter should block while max_concurrency=1"
    hs_snap = hs_pool.set_limits(max_concurrency=2)
    wt.join(timeout=2)
    assert hs_snap["max_concurrency"] == 2 and len(woke) == 1 and woke[0] in ("a", "b"), (hs_snap, woke)
    # Persisted flow_config.json round-trip ignores invalid/bool fields.
    assert load_saved_config() == {}
    save_config({"max_concurrency": 10, "max_per_profile": 3, "max_queue": 64})
    assert load_saved_config() == {"max_concurrency": 10, "max_per_profile": 3, "max_queue": 64}
    CONFIG_FILE.unlink(missing_ok=True)
    # Protobuf 0-credit parsing is in both WORKER_SCRIPT and CREDITS_CHECK_SCRIPT; high_demand classifies as 503.
    assert "(resetAt !== null ? 0 : null)" in WORKER_SCRIPT
    assert "(resetAt !== null ? 0 : null)" in CHECK_CREDITS_SCRIPT
    assert classify("high_demand", "Experiencing high demand", "Flow is under high demand")[0] == 503
    assert classify("declined", "Bạn đang hỏi quá nhanh. Vui lòng hỏi chậm chút rồi thử lại.")[0] == 503
    hd_seen: list[str] = []
    def hd_failover(_p, _r, _t, _k, _d, _res, prof, **_kw):
        hd_seen.append(prof)
        if prof == "a":
            return 503, {"error": "Flow is under high demand"}, "high_demand"
        return 200, {"b64": "aGVsbG8=", "mime": "image/png"}, "ok"
    st_hdf, bd_hdf = run_job("img", "16:9", 30, "image", None, None, None,
                             attempt=hd_failover, pool=FlowPool(2, 1, 8), allowed=["a", "b"],
                             high_demand_retries=1, high_demand_delay=0.01)
    assert (st_hdf, bd_hdf.get("profile"), hd_seen) == (200, "b", ["a", "b"]), (st_hdf, bd_hdf, hd_seen)
    # "Something went wrong" puts the profile on a strict rest (default 3600s = 1h); skips it and refuses when alone.
    sww_pool = FlowPool(2, 1, 8)
    upload_pool = FlowPool(1, 1, 8)
    def upload_attempt(*args, **kwargs):
        if args[6] == "a":
            return 503, {"error": "Flow is experiencing high demand during upload"}, "upload_high_demand"
        return 200, {}, "ok"

    def upload_job(profile):
        return run_job("v", "16:9", 30, "image", None, None, profile,
                       attempt=upload_attempt, pool=upload_pool, allowed=["a", "b"])

    assert upload_job("a")[0] == 503 and 899 < upload_pool.rest_remaining("a") <= 900
    assert "resting for 15m" in upload_job("a")[1]["error"]
    assert upload_job(None)[1]["profile"] == "b"
    sww_calls: list[str] = []
    def sww_attempt(_p, _r, _t, _k, _d, _res, prof, **_kw):
        sww_calls.append(prof)
        if prof == "a" and len(sww_calls) == 1:
            return 502, {"error": "Flow reported that the generation failed: Something went wrong. Please try again."}, "failed"
        return 200, {"b64": "aGVsbG8=", "mime": "image/png"}, "ok"
    st_sww1, bd_sww1 = run_job("v", "16:9", 30, "video", 5, "360p", "a",
                               attempt=sww_attempt, pool=sww_pool, allowed=["a", "b"], sww_cooldown=0.15)
    assert st_sww1 == 502 and sww_pool.rest_remaining("a") > 0 and "a" in sww_pool.snapshot()["resting_by_profile"]
    # While resting: pinned "a" is rejected immediately with 503 (never invokes attempt); Auto skips "a" -> picks "b".
    st_sww2, bd_sww2 = run_job("v", "16:9", 30, "video", 5, "360p", "a",
                               attempt=sww_attempt, pool=sww_pool, allowed=["a", "b"], sww_cooldown=0.15)
    assert st_sww2 == 503 and "resting" in bd_sww2["error"] and sww_calls == ["a"], (st_sww2, bd_sww2, sww_calls)
    st_sww3, bd_sww3 = run_job("v", "16:9", 30, "video", 5, "360p", None,
                               attempt=sww_attempt, pool=sww_pool, allowed=["a", "b"], sww_cooldown=0.15)
    assert st_sww3 == 200 and bd_sww3["profile"] == "b" and sww_calls == ["a", "b"], (st_sww3, bd_sww3, sww_calls)
    # After rest expires, "a" is eligible again.
    time.sleep(0.18)
    st_sww4, bd_sww4 = run_job("v", "16:9", 30, "video", 5, "360p", "a",
                               attempt=sww_attempt, pool=sww_pool, allowed=["a", "b"], sww_cooldown=0.15)
    assert st_sww4 == 200 and bd_sww4["profile"] == "a" and sww_calls == ["a", "b", "a"], (st_sww4, bd_sww4, sww_calls)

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
    # Background credit check on startup so ego load immediately populates Flow credit balances.
    def _startup_credits() -> None:
        try:
            res = check_profiles_credits()
            summary = ", ".join(f"{k}={v.get('remaining', v.get('error', '?'))}" for k, v in res.items())
            if summary:
                print(f"flow startup credits: {summary}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"flow startup credits skipped: {exc}", flush=True)

    threading.Thread(target=_startup_credits, name="flow-startup-credits", daemon=True).start()
    print(f"flow bridge listening on http://{HOST}:{PORT} "
          f"(concurrency={POOL.max_concurrency}, per_profile={POOL.max_per_profile}, "
          f"queue={POOL.max_queue}, idle_ttl={int(SPACES.idle_ttl)}s)", flush=True)
    BridgeServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
