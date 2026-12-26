"""muse2api: reverse-proxies the chat/image/video quota of free Muse (muse.ai) web accounts as an API.

OpenAI compatible:
  POST /v1/chat/completions          (text / code chat, supports stream, works with Codex)
  POST /v1/images/generations
  POST /v1/videos  +  GET /v1/videos/{task_id}
  GET  /v1/models
  GET  /v1/media/{name}

Admin (the account pool management page is at GET /):
  GET    /admin/status
  GET    /admin/accounts
  POST   /admin/accounts            (single / batch text / batch array)
  PATCH  /admin/accounts/{id}       (change label, enable/disable)
  DELETE /admin/accounts/{id}
  POST   /admin/accounts/{id}/test  (really opens muse.ai to verify the session)
  POST   /admin/accounts/{id}/relogin
  GET    /admin/tasks               (task log)
  DELETE /admin/tasks/{id}  |  POST /admin/tasks/clear
  GET    /admin/media  |  POST /admin/media/delete  |  DELETE /admin/media/{name}
"""
from __future__ import annotations

from typing import Any, Literal

import asyncio
import copy
import ctypes
import mimetypes
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/avif", ".avif")
from contextlib import contextmanager
import base64
import collections
import binascii
import contextlib
import csv
import gc
import io
import hashlib
import hmac
import json
import logging
import os
import posixpath
import random
import re
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid

from fastapi import (Body, Depends, FastAPI, Header, HTTPException, Request,
                     WebSocket, WebSocketDisconnect)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               Response, StreamingResponse)
from pydantic import ValidationError, model_validator, BaseModel, ConfigDict, Field, SecretStr, field_validator

from concurrent.futures import ThreadPoolExecutor
from config import CFG
from flow_watermark import remove_gemini_logo_file
from image_converter import (
    convert_image_result,
    detect_format_from_name,
    resolve_image_output_options,
)
from chat_protocol import (
    build_repair_prompt,
    build_structured_output_prompt,
    build_upgraded_tools_prompt,
    extract_and_validate_json,
    normalize_response_format,
    normalize_tool_choice,
    parse_upgraded_tool_response,
    to_anthropic_tool_blocks,
    tool_names_from_tools,
)
from mcp_server import handle_mcp_request
from noise_client import NOISE_AVAILABLE, close_warm_connections, invalidate_token_cache, seed_session_vm, warm_pool_count
import rust_bridge
from thread_cache import ThreadCache, ThreadEntry
from engine import (CHAT_ATTACHMENT_MIME_EXT, ESSENTIAL_COOKIES,
                    MAX_CHAT_ATTACHMENTS, MAX_CHAT_ATTACHMENT_BYTES,
                    MAX_CHAT_ATTACHMENT_TOTAL_BYTES, MAX_REFERENCE_IMAGE_BYTES,
                    MAX_REFERENCE_IMAGES, MAX_REFERENCE_TOTAL_BYTES,
                    REFERENCE_MIME_EXT, MuseAuthError, MuseEngine, MuseGenerationError,
                    MuseModelRefusalError, RefImageSafetyError, reference_kind)
from engine import (MuseProxyError, MuseQuotaExhaustedError, MuseServiceBusyError,
                    MuseSessionUnavailable, MuseVmResetBlockedError)
import shutil
from auto_import import auto_import_manager, find_existing_account_by_label, parse_import_lines
from guided_login import guided_login_manager
from store import (
    EPHEMERAL_AUTH_COOKIES,
    Store,
    account_expiry,
    clean_auth_cookies,
    min_expiry,
    needs_one_tap_renewal,
)
from generation_timing import QueuePolicy, QueueSettings, TaskTiming
from proxy import MAX_ACCOUNTS_PER_PROXY, normalize_server, proxy_capacity_error, public_proxy, request_proxy_context, split_proxy_url
from proxy_pool import (MUSE_SUPPORTED_COUNTRIES, ProxyPoolError, ProxyPoolManager,
                        guess_timezone, is_proxy_quality_eligible)
from thumbnails import (VIDEO_FORMATS, ThumbnailUnavailable, clear_thumbnail,
                        source_version, video_thumbnail)
from tunnel import TunnelManager

import sys
log = logging.getLogger("muse2api")

_LIBC = None
try:
    if sys.platform.startswith("linux"):
        _LIBC = ctypes.CDLL("libc.so.6")
except OSError:
    _LIBC = None
_TRIM_LOCK = threading.Lock()
_LAST_TRIM = 0.0


def _spawn_task_thread(fn):
    """Spawn a task worker thread with compact 512 KiB stack so 1000+ concurrent workers stay lean."""
    prev = None
    try:
        prev = threading.stack_size(512 * 1024)
        threading.Thread(target=fn, daemon=True).start()
    except (ValueError, RuntimeError):
        threading.Thread(target=fn, daemon=True).start()
    finally:
        if prev is not None:
            try:
                threading.stack_size(prev)
            except Exception:
                pass


def _trim_memory(force: bool = False):
    """Return freed Python and glibc heap arenas back to the OS kernel (debounced)."""
    global _LAST_TRIM
    now = time.monotonic()
    with _TRIM_LOCK:
        if not force and (now - _LAST_TRIM) < 30.0:
            return
        _LAST_TRIM = now
    gc.collect()
    if _LIBC is not None and hasattr(_LIBC, "malloc_trim"):
        try:
            _LIBC.malloc_trim(0)
        except Exception:
            pass

# Muse media-backend outages (video service overloaded, 503) are retried; see _run_generation_locked.
BUSY_RETRIES = max(0, int(os.environ.get("MUSE2API_BUSY_RETRIES", "3")))
QUOTA_RETRIES = max(1, int(os.environ.get("MUSE2API_QUOTA_RETRIES", "4")))
BUSY_RETRY_DELAY = max(0.0, float(os.environ.get("MUSE2API_BUSY_RETRY_DELAY", "20")))
BUSY_RETRY_MIN_REMAINING = max(0.0, float(os.environ.get("MUSE2API_BUSY_RETRY_MIN_REMAINING", "180")))
# While muse.ai is overloaded a failed video turn costs 6-7 minutes before it says so.
# For a while after any overload reply, video tasks run on two accounts at once and the
# first finished video wins; the other attempt is cancelled.
VIDEO_HEDGE = os.environ.get("MUSE2API_VIDEO_HEDGE", "1") != "0"
VIDEO_HEDGE_WINDOW = max(0.0, float(os.environ.get("MUSE2API_VIDEO_HEDGE_WINDOW", "1200")))
VIDEO_HEDGE_LEASE_TIMEOUT = max(0.1, float(os.environ.get("MUSE2API_VIDEO_HEDGE_LEASE_TIMEOUT", "5")))
_OVERLOAD_LOCK = threading.Lock()
_last_overload = 0.0


def _note_overload():
    global _last_overload
    with _OVERLOAD_LOCK:
        _last_overload = time.monotonic()


def _overload_recent() -> bool:
    with _OVERLOAD_LOCK:
        return _last_overload > 0 and time.monotonic() - _last_overload <= VIDEO_HEDGE_WINDOW


def _seed_overload_from_tasks(tasks, now: float | None = None):
    """After a restart, remember an outage that recent tasks already ran into."""
    global _last_overload
    now = time.time() if now is None else now
    newest = 0.0
    for task in tasks:
        text = f"{task.get('error') or ''} {task.get('last_error') or ''}"
        if (
            "\u5a92\u4f53\u670d\u52a1\u6682\u65f6\u4e0d\u53ef\u7528" not in text
            and "media service overloaded" not in text.lower()
            and "overloaded (503)" not in text.lower()
        ):
            continue
        try:
            newest = max(newest, float(task.get("updated_at") or 0))
        except (TypeError, ValueError):
            continue
    age = now - newest
    if newest and 0 <= age <= VIDEO_HEDGE_WINDOW:
        with _OVERLOAD_LOCK:
            _last_overload = max(_last_overload, time.monotonic() - age)
        return True
    return False


class MuseCancelledError(MuseGenerationError):
    """The parallel attempt was stopped because the other one already delivered."""
log.setLevel(logging.INFO)
if not log.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    log.addHandler(_h)

CFG.ensure_dirs()
app = FastAPI(title="muse2api", version="1.6.12")

# The cookie helper script calls the import API from a muse.ai page, so that origin must be allowed;
# browser extensions call from chrome-extension://, also allowed.
#
# All origins are allowed: the service authenticates with a Bearer key, not cookies,
# so this adds no cross-origin risk; restricting origins would instead block browser agents
# (Open WebUI / LobeChat / other web clients) through CORS.
_origins = [o.strip() for o in (CFG.cors_origins or "").split(",") if o.strip()]
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

app.add_middleware(CORSMiddleware,
                   allow_origins=["*"],
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["*"],
                   expose_headers=["*"],
                   max_age=600)

class _TunnelAccessGuardMiddleware:
    """Block non-API routes arriving over the built-in Cloudflare Tunnel unless remote admin is enabled."""

    def __init__(self, asgi_app, manager: TunnelManager):
        self.asgi_app = asgi_app
        self.manager = manager

    async def __call__(self, scope, receive, send):
        scope_type = scope.get("type")
        if scope_type in ("http", "websocket") and self.manager.should_block_remote_admin():
            raw_path = scope.get("path") or "/"
            norm_path = posixpath.normpath(raw_path)
            if raw_path.endswith("/") and not norm_path.endswith("/"):
                norm_path += "/"
            allowed = (
                ".." not in raw_path.split("/")
                and (
                    norm_path == "/v1"
                    or norm_path.startswith("/v1/")
                    or norm_path in ("/healthz", "/readyz")
                )
            )
            if not allowed:
                headers = {
                    k.decode("latin-1").lower(): v.decode("latin-1")
                    for k, v in (scope.get("headers") or ())
                }
                if self.manager.is_tunneled_request(headers):
                    if scope_type == "websocket":
                        await send({"type": "websocket.close", "code": 1008})
                        return
                    body = json.dumps({
                        "error": {
                            "message": "Remote admin access is disabled while tunnel API-only mode is active.",
                            "type": "permission_error",
                        }
                    }).encode("utf-8")
                    await send({
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode("ascii")),
                            (b"cache-control", b"no-store"),
                        ],
                    })
                    await send({"type": "http.response.body", "body": body})
                    return
        await self.asgi_app(scope, receive, send)


store = Store(CFG)
engine = MuseEngine(CFG)
proxy_pool = ProxyPoolManager(CFG)
tunnel_mgr = TunnelManager(CFG)
engine.proxy_resolver = lambda aid: (store.get_account(aid) or {}).get("proxy")
app.add_middleware(_TunnelAccessGuardMiddleware, manager=tunnel_mgr)


class ConcurrencyLock:
    """Multi-account concurrency lock.
    Caps concurrent slots with CFG.max_concurrency;
    also offers the standard Lock acquire / release / locked interface
    for compatibility with the old single-lock assertions and admin operations."""
    def __init__(self, limit: int = 2):
        self.limit = max(1, limit)
        self._sem = threading.Semaphore(self.limit)
        self._count_lock = threading.Lock()
        self._active_count = 0

    def acquire(self, blocking: bool = True, timeout: float | None = -1) -> bool:
        if timeout is None:
            timeout = -1
        if timeout < 0:
            ok = self._sem.acquire(blocking=blocking)
        else:
            ok = self._sem.acquire(blocking=blocking, timeout=timeout)
        if ok:
            with self._count_lock:
                self._active_count += 1
        return ok

    def release(self):
        with self._count_lock:
            if self._active_count > 0:
                self._active_count -= 1
        self._sem.release()

    def locked(self) -> bool:
        with self._count_lock:
            return self._active_count > 0

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()


class AccountPoolManager:
    """Account conflict manager: one account is never used by two tasks at once; different accounts run in parallel."""
    def __init__(self, store_instance):
        self.store = store_instance
        self.busy_accounts: set[str] = set()
        self.cond = threading.Condition()

    def acquire(self, account_id: str | None = None, preferred_id: str | None = None,
                rotate: bool = True, force_rotate: bool = False,
                timeout: float | None = 60.0, record_use: bool = True,
                kind: str | None = None, extra_exclude: set[str] | None = None) -> dict:
        deadline = None if timeout is None else time.monotonic() + timeout
        extra = set(extra_exclude or ())
        with self.cond:
            while True:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise MuseGenerationError("All accounts are busy, wait timed out")

                if account_id:
                    acc = self.store.get_account(account_id)
                    if not acc or not acc.get("enabled", True):
                        raise MuseAuthError(f"Account {account_id} not found or disabled")
                    if account_id not in self.busy_accounts:
                        self.busy_accounts.add(account_id)
                        return acc
                else:
                    excl = self.busy_accounts | extra
                    pref = preferred_id if preferred_id not in excl else None
                    pick_kw = dict(
                        preferred_id=pref,
                        rotate=rotate,
                        force_rotate=force_rotate,
                        exclude_ids=excl,
                        record_use=record_use,
                    )
                    if kind is not None:
                        pick_kw["kind"] = kind
                    acc = self.store.pick_account(**pick_kw)
                    if acc:
                        self.busy_accounts.add(acc["id"])
                        return acc

                has_live = (self.store.has_live_account()
                            if hasattr(self.store, "has_live_account")
                            else any(a.get("enabled", True) and a.get("cookies") for a in self.store.accounts))
                if not has_live:
                    raise MuseAuthError("No available accounts, import cookies first")
                if not account_id and extra:
                    has_non_extra = (self.store.has_live_account(extra)
                                     if hasattr(self.store, "has_live_account")
                                     else any(a.get("enabled", True) and a.get("cookies") and a["id"] not in extra
                                              for a in self.store.accounts))
                    if not has_non_extra:
                        raise MuseGenerationError("All available accounts tried, no fallback left")
                if not account_id and kind == "video" and not self.store.has_non_cooling_video_account(extra):
                    earliest = self.store.earliest_video_cooldown(extra)
                    if earliest and earliest > int(time.time()):
                        mins = max(1, int((earliest - time.time()) / 60))
                        wake = time.strftime("%H:%M", time.localtime(earliest))
                        raise MuseQuotaExhaustedError(
                            f"All video accounts are cooling down, earliest recovery in ~{mins}m ({wake})"
                        )
                    raise MuseQuotaExhaustedError("All video accounts are cooling down, retry later or add accounts")

                self.cond.wait(timeout=0.5 if remaining is None else min(remaining, 0.5))

    def busy_snapshot(self) -> set[str]:
        with self.cond:
            return set(self.busy_accounts)

    def release(self, account_id: str | None):
        if not account_id:
            return
        with self.cond:
            self.busy_accounts.discard(account_id)
            self.cond.notify_all()


GEN_LOCK = ConcurrencyLock(limit=CFG.max_concurrency)
ACCOUNT_POOL = AccountPoolManager(store)
IMAGE_TASK_LOCK = threading.Lock()
QUEUE_POLICY = QueuePolicy(os.path.join(CFG.data_dir, "generation-queue.json"))
THREAD_CACHE = ThreadCache(
    max_entries=CFG.thread_cache_max_entries,
    ttl_seconds=CFG.thread_cache_ttl,
)
BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def _bind_account_proxy(account: dict):
    """Pin the selected account's route for the whole operation, including retries."""
    if hasattr(engine, "_ensure_local"):
        engine._ensure_local().proxy_snapshot = copy.deepcopy(account.get("proxy")) or None


def _clear_account_proxy():
    if hasattr(engine, "_ensure_local"):
        local = engine._ensure_local()
        if hasattr(local, "proxy_snapshot"):
            del local.proxy_snapshot


def _account_proxy(account: dict):
    if hasattr(engine, "_ensure_local"):
        local = engine._ensure_local()
        if hasattr(local, "proxy_snapshot"):
            return local.proxy_snapshot
    return account.get("proxy")


@contextmanager
def _account_operation(aid: str):
    """Maintenance and settings share the same account lease as generation."""
    with ACCOUNT_POOL.cond:
        account = store.get_account(aid)
        if not account:
            raise HTTPException(404, "Account not found")
        if aid in ACCOUNT_POOL.busy_accounts:
            raise HTTPException(409, "Account is busy, retry later")
        ACCOUNT_POOL.busy_accounts.add(aid)
        account = copy.deepcopy(account)
    try:
        _bind_account_proxy(account)
        yield account
    finally:
        try:
            engine.close_current_page()
            if hasattr(engine, "stop_if_idle"):
                engine.stop_if_idle()
        finally:
            _clear_account_proxy()
            ACCOUNT_POOL.release(aid)


# ------------------------- OpenAI style error responses -------------------------
# Most agents read errors as OpenAI's {"error": {"message": ...}};
# FastAPI returns {"detail": ...} by default, so clients would only show "unknown error".
# So /v1/* is converted to the OpenAI shape; admin endpoints stay as they are (the frontend relies on detail).
def _err_type(status: int) -> str:
    if status == 404:
        return "not_found_error"
    if status == 429:
        return "rate_limit_error"
    if status >= 500:
        return "server_error"
    return "invalid_request_error"


@app.exception_handler(HTTPException)
async def _http_exc(request: Request, exc: HTTPException):
    if request.url.path.startswith("/v1/"):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"message": str(exc.detail),
                               "type": _err_type(exc.status_code),
                               "param": None, "code": exc.status_code}},
            headers=getattr(exc, "headers", None))
    return JSONResponse(status_code=exc.status_code,
                        content={"detail": exc.detail},
                        headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def _validation_exc(request: Request, exc: RequestValidationError):
    # Never echo user-supplied proxy credentials in validation errors.
    errors = [{k: v for k, v in error.items() if k not in ("input", "ctx")}
              for error in exc.errors()]
    if request.url.path.startswith("/v1/"):
        return JSONResponse(status_code=422, content={"error": {
            "message": "Request validation failed: " + str(errors)[:400],
            "type": "invalid_request_error", "param": None, "code": 422}})
    return JSONResponse(status_code=422, content={"detail": errors})

# Saved Google Flow profile selection; tools/flow_bridge.py reads it and owns the live ego-browser list
FLOW_PROFILES_FILE = os.path.join(CFG.data_dir, "flow_profiles.json")
# Owner's Flow switches, off unless saved as true; tools/flow_bridge.py reads accept_terms
FLOW_SETTINGS_FILE = os.path.join(CFG.data_dir, "flow_settings.json")
_FLOW_SETTINGS_LOCK = threading.Lock()

MODELS = [
    {"id": "muse-spark", "object": "model", "owned_by": "muse",
     "description": "Muse Spark: text and code chat (free web quota, streaming)"},
    {"id": "muse-image", "object": "model", "owned_by": "muse",
     "description": "Muse Image: text to image and image editing (free web quota)"},
    {"id": "muse-video", "object": "model", "owned_by": "muse",
     "description": "Muse Video: text to video and image to video (free web quota)"},
    {"id": "muse-image-2.0", "object": "model", "owned_by": "muse",
     "description": "Muse Image 2: multi-reference editing and improved text rendering (auto-routed)"},
    {"id": "muse-video-2.0", "object": "model", "owned_by": "muse",
     "description": "Muse Video 2: 4 to 30s, 6 aspect ratios, native synced audio, edit and extend"},
    {"id": "flow-image", "object": "model", "owned_by": "google", "profiles": [],
     "description": "Google Flow: one image (text-to-image or up to 4 reference images/videos) via the host bridge (tools/flow_bridge.py)"},
    {"id": "flow-video", "object": "model", "owned_by": "google", "profiles": [],
     "description": "Google Flow: one video (3-10s, 360p=1cr/s, 720p=3cr/s, up to 4 reference images/videos) via the host bridge (tools/flow_bridge.py)"},
]

# Downstream tools (Codex / Cline / other clients) pass OpenAI or Anthropic model names;
# they are all mapped to muse's real capabilities here.
#
# Note: the muse.ai web app is a self-routing agent with **no enumerable model list**.
# The three capabilities that work reliably are Muse Spark (language/code),
# Muse Image and Muse Video. Aliases only spare downstream a config change.
MODEL_ALIASES = {
    # ---- text / code -> muse-spark ----
    "muse-text": "muse-spark", "muse-chat": "muse-spark", "muse-llm": "muse-spark",
    "koda": "muse-spark",
    "gpt-3.5-turbo": "muse-spark", "gpt-4": "muse-spark", "gpt-4-turbo": "muse-spark",
    "gpt-4o": "muse-spark", "gpt-4o-mini": "muse-spark", "gpt-4.1": "muse-spark",
    "gpt-4.1-mini": "muse-spark", "gpt-5": "muse-spark", "gpt-5-codex": "muse-spark",
    "o1": "muse-spark", "o1-mini": "muse-spark", "o3": "muse-spark",
    "o3-mini": "muse-spark", "o4-mini": "muse-spark",
    "codex": "muse-spark", "codex-mini-latest": "muse-spark",
    "claude-3-5-sonnet": "muse-spark", "claude-3-5-sonnet-latest": "muse-spark",
    "claude-3-7-sonnet": "muse-spark", "claude-sonnet-4": "muse-spark",
    "claude-opus-4": "muse-spark", "claude-3-opus": "muse-spark",
    "claude-3-haiku": "muse-spark",
    "deepseek-chat": "muse-spark", "deepseek-coder": "muse-spark",
    "deepseek-reasoner": "muse-spark", "qwen-coder": "muse-spark",
    "gemini-2.5-pro": "muse-spark", "gemini-2.5-flash": "muse-spark",
    # ---- image generation -> muse-image ----
    "muse-img": "muse-image", "dall-e": "muse-image", "dall-e-3": "muse-image",
    "gpt-image-1": "muse-image", "flux": "muse-image", "midjourney": "muse-image",
    "muse-image-2": "muse-image", "muse-image-2.0": "muse-image", "muse-image2": "muse-image",
    # ---- video generation -> muse-video ----
    "muse-vid": "muse-video", "muse-videos": "muse-video",
    "muse-video-2": "muse-video", "muse-video-2.0": "muse-video", "muse-video2": "muse-video",
    "sora": "muse-video", "sora-2": "muse-video", "veo": "muse-video",
    "veo-3": "muse-video", "kling": "muse-video", "runway": "muse-video",
}


def resolve_model(name: str | None, default: str = "muse-image") -> str:
    n = (name or "").strip().lower()
    return MODEL_ALIASES.get(n, n or default)


# ------------------------- Auth and admin password sessions -------------------------
ADMIN_SESSION_COOKIE = "m2a_admin_session"
ADMIN_SESSION_TTL = 30 * 86400
_ADMIN_AUTH_LOCK = threading.RLock()
_ADMIN_AUTH_CACHE: dict[str, Any] = {}
_ADMIN_AUTH_FAILS: dict[str, list[float]] = {}
_ADMIN_AUTH_MAX_FAILS = 10
_ADMIN_AUTH_WINDOW = 600


def _admin_client_ip(request: Request) -> str:
    host = (request.client.host if request.client else "") or "unknown"
    if host in ("127.0.0.1", "::1", "localhost") and tunnel_mgr.is_active():
        cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf_ip:
            return f"cf:{cf_ip[:64]}"
    return host


def _check_admin_rate_limit(ip: str) -> None:
    now = time.monotonic()
    with _ADMIN_AUTH_LOCK:
        if len(_ADMIN_AUTH_FAILS) > 2048:
            _ADMIN_AUTH_FAILS.clear()
        recent = [t for t in _ADMIN_AUTH_FAILS.get(ip, []) if now - t < _ADMIN_AUTH_WINDOW]
        if recent:
            _ADMIN_AUTH_FAILS[ip] = recent
        else:
            _ADMIN_AUTH_FAILS.pop(ip, None)
        if len(recent) >= _ADMIN_AUTH_MAX_FAILS:
            raise HTTPException(429, "Too many failed attempts, try again later")


def _record_admin_failure(ip: str) -> None:
    now = time.monotonic()
    with _ADMIN_AUTH_LOCK:
        recent = [t for t in _ADMIN_AUTH_FAILS.get(ip, []) if now - t < _ADMIN_AUTH_WINDOW]
        recent.append(now)
        _ADMIN_AUTH_FAILS[ip] = recent


def _clear_admin_failures(ip: str) -> None:
    with _ADMIN_AUTH_LOCK:
        _ADMIN_AUTH_FAILS.pop(ip, None)


def _hash_admin_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    import secrets
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return dk.hex(), salt.hex()


def _load_admin_auth() -> dict[str, Any]:
    import secrets
    path = CFG.admin_auth_file
    with _ADMIN_AUTH_LOCK:
        if _ADMIN_AUTH_CACHE.get("_path") == path and _ADMIN_AUTH_CACHE.get("session_secret"):
            return dict(_ADMIN_AUTH_CACHE)
        data: dict[str, Any] = {}
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
        except (OSError, ValueError):
            data = {}
        changed = False
        if not data.get("session_secret"):
            data["session_secret"] = secrets.token_hex(32)
            changed = True
        if not isinstance(data.get("version"), int):
            data["version"] = 1
            changed = True
        if changed:
            _write_admin_auth_locked(path, data)
        _ADMIN_AUTH_CACHE.clear()
        _ADMIN_AUTH_CACHE.update(data)
        _ADMIN_AUTH_CACHE["_path"] = path
        return dict(data)


def _write_admin_auth_locked(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    clean = {k: v for k, v in data.items() if not k.startswith("_")}
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def _save_admin_password(password: str, only_if_unset: bool = False) -> dict[str, Any]:
    pw_hash, pw_salt = _hash_admin_password(password)
    with _ADMIN_AUTH_LOCK:
        data = _load_admin_auth()
        if only_if_unset and (data.get("password_hash") or CFG.admin_password):
            raise HTTPException(409, "Admin password already configured")
        data["password_hash"] = pw_hash
        data["password_salt"] = pw_salt
        data["version"] = int(data.get("version") or 1) + 1
        _write_admin_auth_locked(CFG.admin_auth_file, data)
        _ADMIN_AUTH_CACHE.clear()
        _ADMIN_AUTH_CACHE.update(data)
        _ADMIN_AUTH_CACHE["_path"] = CFG.admin_auth_file
        return dict(data)


def _has_admin_password() -> bool:
    data = _load_admin_auth()
    return bool(data.get("password_hash") or CFG.admin_password)


def _verify_admin_secret(secret: str) -> bool:
    candidate = (secret or "").strip()
    if not candidate:
        return False
    data = _load_admin_auth()
    if data.get("password_hash") and data.get("password_salt"):
        computed, _ = _hash_admin_password(candidate, str(data["password_salt"]))
        if hmac.compare_digest(computed, str(data["password_hash"])):
            return True
    elif CFG.admin_password and hmac.compare_digest(candidate, CFG.admin_password):
        return True
    if CFG.api_key and hmac.compare_digest(candidate, CFG.api_key):
        return True
    return False


def _session_signing_key(data: dict[str, Any]) -> bytes:
    raw = str(data.get("session_secret", "")).encode("utf-8")
    return hashlib.sha256(raw).digest()


def _sign_admin_session(data: dict[str, Any] | None = None) -> str:
    d = data or _load_admin_auth()
    exp = int(time.time()) + ADMIN_SESSION_TTL
    ver = int(d.get("version") or 1)
    payload = f"{exp}.{ver}"
    sig = hmac.new(_session_signing_key(d), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _verify_admin_session(cookie_val: str | None) -> bool:
    if not cookie_val or cookie_val.count(".") != 2:
        return False
    exp_s, ver_s, sig = cookie_val.split(".", 2)
    try:
        exp = int(exp_s)
        ver = int(ver_s)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    d = _load_admin_auth()
    if ver != int(d.get("version") or 1):
        return False
    expected = hmac.new(
        _session_signing_key(d), f"{exp}.{ver}".encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(sig, expected)


def _cookie_csrf_ok(request: Request) -> bool:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if fetch_site == "cross-site":
        return False
    origin = (request.headers.get("origin") or "").strip()
    if not origin:
        return True
    from urllib.parse import urlparse
    parsed = urlparse(origin)
    host = (request.headers.get("host") or "").strip().lower()
    return bool(parsed.netloc and host and parsed.netloc.lower() == host)


def _require_same_origin(request: Request) -> None:
    if not _cookie_csrf_ok(request):
        raise HTTPException(403, "Cross-origin request blocked")


def _is_local_setup_allowed(request: Request) -> bool:
    if not CFG.api_key:
        return True
    if request.headers.get("x-forwarded-for") or request.headers.get("cf-connecting-ip"):
        return False
    host = _admin_client_ip(request)
    if host in ("127.0.0.1", "::1", "localhost"):
        return True
    try:
        import ipaddress
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def _set_admin_session_cookie(response: Response, request: Request, data: dict[str, Any] | None = None) -> None:
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    response.set_cookie(
        key=ADMIN_SESSION_COOKIE,
        value=_sign_admin_session(data),
        max_age=ADMIN_SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def _is_authenticated_request(
    request: Request,
    authorization: str | None = None,
    x_api_key: str | None = None,
) -> bool:
    if not CFG.api_key and not _has_admin_password():
        return True
    token = ""
    if x_api_key and x_api_key.strip():
        token = x_api_key.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        parts = authorization.split(None, 1)
        token = parts[1].strip() if len(parts) > 1 else ""
    if token and CFG.api_key and hmac.compare_digest(token, CFG.api_key):
        return True
    cookie_val = request.cookies.get(ADMIN_SESSION_COOKIE)
    if cookie_val and _verify_admin_session(cookie_val) and _cookie_csrf_ok(request):
        return True
    return False


def auth(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="x-api-key"),
):
    if _is_authenticated_request(request, authorization, x_api_key):
        return True
    raise HTTPException(401, "Invalid or missing API key (provide x-api-key or Authorization: Bearer)")


class AdminSetupRequest(BaseModel):
    password: str = Field(..., min_length=4, max_length=128)
    api_key: str = ""


class AdminLoginRequest(BaseModel):
    secret: str = Field(..., min_length=1, max_length=256)


class AdminPasswordChangeRequest(BaseModel):
    current_password: str = ""
    new_password: str = Field(..., min_length=4, max_length=128)


@app.get("/admin/auth/status")
def admin_auth_status(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="x-api-key"),
):
    pw_configured = _has_admin_password()
    return {
        "authenticated": _is_authenticated_request(request, authorization, x_api_key),
        "password_configured": pw_configured,
        "auth_required": bool(CFG.api_key or pw_configured),
        "setup_needs_key": bool(not pw_configured and not _is_local_setup_allowed(request)),
    }


@app.post("/admin/auth/setup")
def admin_auth_setup(req: AdminSetupRequest, request: Request):
    _require_same_origin(request)
    ip = _admin_client_ip(request)
    _check_admin_rate_limit(ip)
    if _has_admin_password():
        raise HTTPException(409, "Admin password already configured")
    pw = req.password.strip()
    if len(pw) < 4:
        raise HTTPException(400, "Password must be at least 4 characters")
    if not _is_local_setup_allowed(request):
        if not req.api_key or not hmac.compare_digest(req.api_key.strip(), CFG.api_key):
            _record_admin_failure(ip)
            raise HTTPException(401, "Invalid API key")
    _clear_admin_failures(ip)
    data = _save_admin_password(pw, only_if_unset=True)
    resp = JSONResponse({"ok": True, "password_configured": True})
    _set_admin_session_cookie(resp, request, data)
    return resp


@app.post("/admin/auth/login")
def admin_auth_login(req: AdminLoginRequest, request: Request):
    _require_same_origin(request)
    ip = _admin_client_ip(request)
    _check_admin_rate_limit(ip)
    if not _verify_admin_secret(req.secret):
        _record_admin_failure(ip)
        raise HTTPException(401, "Invalid password")
    _clear_admin_failures(ip)
    resp = JSONResponse({"ok": True})
    _set_admin_session_cookie(resp, request)
    return resp


@app.post("/admin/auth/logout")
def admin_auth_logout(request: Request):
    _require_same_origin(request)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=ADMIN_SESSION_COOKIE, path="/")
    return resp


@app.post("/admin/auth/password")
def admin_auth_change_password(req: AdminPasswordChangeRequest, request: Request, _=Depends(auth)):
    new_pw = req.new_password.strip()
    if len(new_pw) < 4:
        raise HTTPException(400, "Password must be at least 4 characters")
    if _has_admin_password():
        if not req.current_password or not _verify_admin_secret(req.current_password):
            raise HTTPException(400, "Current password is incorrect")
    data = _save_admin_password(new_pw)
    resp = JSONResponse({"ok": True, "password_configured": True})
    _set_admin_session_cookie(resp, request, data)
    return resp


# ------------------------- Request models -------------------------

def _persist_session_cookies(acc_id: str, cookies: dict, cookies_exp: dict | None) -> None:
    """Merge cookies rotated by muse.ai into storage without confirming the session."""
    acc = store.get_account(acc_id)
    if not acc or not cookies:
        return
    merged_raw = {**(acc.get("cookies") or {}), **{k: v for k, v in cookies.items() if v}}
    exps_raw = {**(acc.get("cookies_exp") or {}),
                **{k: v for k, v in (cookies_exp or {}).items() if v}}
    merged, exps = clean_auth_cookies(merged_raw, exps_raw)
    if merged == (acc.get("cookies") or {}) and exps == (acc.get("cookies_exp") or {}):
        return
    # synced_at / last_keepalive mean "session confirmed"; rotation alone does not.
    store.update_account(acc_id, cookies=merged, cookies_exp=exps)


engine.cookie_sink = _persist_session_cookies


def _format_keepalive_note(vm_state: str | None, one_tap_renewed: bool = False, auto: bool = True) -> str:
    """Format a concise English session/keepalive note without alarming raw VM: UNKNOWN states."""
    st = (vm_state or "").strip().upper()
    if st in ("", "RUNNING"):
        vm_tag = ""
    elif st in ("UNKNOWN", "IDLE", "STOPPED", "SUSPENDED", "PAUSED"):
        vm_tag = " (VM standby)"
    elif st == "DISABLED":
        vm_tag = " (VM disabled)"
    else:
        vm_tag = f" (VM: {st})"
    if auto:
        ot_note = "One-Tap 30d renewed, " if one_tap_renewed else ""
        return f"Session valid, {ot_note}auto keep-alive{vm_tag}"
    ot_tag = ", One-Tap 30d renewed" if one_tap_renewed else ""
    return f"Session valid{ot_tag}{vm_tag}"


_QUOTA_REFRESH_LOCK = threading.Lock()
_QUOTA_REFRESH_INFLIGHT: set[str] = set()
_QUOTA_REFRESH_SEM = threading.Semaphore(8)


def _schedule_quota_refresh(aid: str, *, min_interval: float = 60.0) -> None:
    """Refresh weekly_used_pct and weekly_reset_at asynchronously over HTTP without blocking."""
    acc = store.get_account(aid)
    if not acc or not acc.get("enabled", True):
        return
    ck = acc.get("cookies")
    if not isinstance(ck, dict) or not ck.get("hatch_sess"):
        return
    if min_interval > 0:
        q = acc.get("quota")
        if isinstance(q, dict) and (time.time() - int(q.get("checked_at") or 0)) < min_interval:
            return
    proxy = dict(acc.get("proxy") or {}) or None
    if proxy and proxy.get("server"):
        pe = proxy_pool.find_by_server(str(proxy["server"]))
        if pe is not None and not is_proxy_quality_eligible(pe):
            return
    if not _QUOTA_REFRESH_SEM.acquire(blocking=False):
        return
    with _QUOTA_REFRESH_LOCK:
        if aid in _QUOTA_REFRESH_INFLIGHT:
            _QUOTA_REFRESH_SEM.release()
            return
        _QUOTA_REFRESH_INFLIGHT.add(aid)

    cookies_snap = dict(ck)
    exp_snap = dict(acc.get("cookies_exp") or {})

    def _run():
        try:
            res = engine.fetch_quota_http(cookies_snap, exp_snap, proxy=proxy, timeout=8.0)
            q_new = res.get("quota")
            if isinstance(q_new, dict) and q_new.get("found"):
                store.update_quota(aid, q_new)
            if res.get("rotated") and isinstance(res.get("cookies"), dict):
                # Merge only cookies actually rotated by this response so stale snapshot values cannot overwrite newer sessions.
                delta_ck = {
                    k: v for k, v in res["cookies"].items()
                    if v and cookies_snap.get(k) != v
                }
                if delta_ck:
                    raw_exp = res.get("cookies_exp") or {}
                    delta_exp = {k: raw_exp[k] for k in delta_ck if k in raw_exp}
                    _persist_session_cookies(aid, delta_ck, delta_exp)
        except Exception as exc:  # noqa: BLE001
            log.debug("Background HTTP quota refresh skipped for %s: %s", aid, exc)
        finally:
            with _QUOTA_REFRESH_LOCK:
                _QUOTA_REFRESH_INFLIGHT.discard(aid)
            _QUOTA_REFRESH_SEM.release()

    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        with _QUOTA_REFRESH_LOCK:
            _QUOTA_REFRESH_INFLIGHT.discard(aid)
        _QUOTA_REFRESH_SEM.release()
        raise


def _fetch_account_quota_http(aid: str, cookies: dict, cookies_exp: dict | None,
                              proxy: dict | None = None, timeout: float = 12.0) -> dict:
    """Fetch quota + exact resetsAt over HTTP and persist quota (plus any rotated cookies)."""
    res = engine.fetch_quota_http(cookies, cookies_exp, proxy=proxy, timeout=timeout)
    q = res["quota"]
    upd: dict = {"quota": q}
    if res.get("rotated") and res.get("cookies"):
        upd["cookies"] = res["cookies"]
        upd["cookies_exp"] = res.get("cookies_exp")
    store.update_account(aid, **upd)
    return q


def _renew_and_persist(acc_id: str, wake_vm: bool = True, force: bool = False) -> dict | None:
    """Run the two-layer silent renewal (One-Tap 30d renewal + /api/session 48h VM renewal) and write back to the store.
    Accounts renewed within 10 minutes, healthy and not needing One-Tap are reused as is."""
    acc = store.get_account(acc_id)
    if not acc or not acc.get("cookies"):
        return acc
    now = time.time()
    last_sync = max(
        int(acc.get("synced_at") or 0),
        int(acc.get("last_keepalive") or 0),
        int(engine._last_http_renew.get(acc_id, 0)),
    )
    if (not force and acc.get("ok") is True and (now - last_sync) < 600
            and not needs_one_tap_renewal(acc["cookies"], acc.get("cookies_exp"), now)):
        engine._last_http_renew[acc_id] = last_sync
        return acc
    try:
        res = engine.renew_session_http(acc["cookies"], acc.get("cookies_exp"), wake_vm=wake_vm,
                                        **({"proxy": _account_proxy(acc)} if _account_proxy(acc) else {}))
        engine._last_http_renew[acc_id] = now
        if res.get("vm_id"):
            seed_session_vm(acc_id, _account_proxy(acc), res.get("vm_id"))
        if res.get("cookies"):
            store.update_account(acc_id, cookies=res["cookies"],
                                 cookies_exp=res.get("cookies_exp"),
                                 ok=True if res.get("ok") else acc.get("ok"),
                                 synced_at=int(now))
            store.touch_keepalive(
                acc_id, True,
                _format_keepalive_note(res.get("vm_state"), bool(res.get("one_tap_renewed")), auto=False),
            )
    except MuseAuthError as exc:
        store.mark(acc_id, False, str(exc))
        raise
    except MuseProxyError:
        raise
    except MuseSessionUnavailable as exc:
        _persist_session_cookies(acc_id, exc.cookies, exc.cookies_exp)
        # The page load right after must not renew again with the pre-rotation cookie.
        engine._last_http_renew[acc_id] = now
        log.warning("HTTP pre-renewal of account %s got no workspace%s: %s", acc_id,
                    " (rotated cookies saved)" if exc.rotated else "", exc)
    except Exception as exc:
        log.warning("HTTP pre-renewal of account %s failed: %s", acc_id, exc)
    return store.get_account(acc_id)


def safe_chat_stream(cookies: dict, prompt: str, expires: dict | None,
                     timeout: int, account_id: str | None,
                     reference_images: list[str] | None = None,
                     attachments: list[dict] | None = None,
                     emit_events: bool = False,
                     session_id: str | None = None,
                     baseline_seq: int = 0,
                     turn_meta: dict | None = None,
                     full_prompt: str | None = None):
    """Acquire a generation slot before the account lease; release both after cleanup."""
    import queue
    q = queue.Queue(maxsize=100)
    stop_event = threading.Event()

    def _put(item) -> bool:
        while not stop_event.is_set():
            try:
                q.put(item, timeout=0.5)
                return True
            except queue.Full:
                continue
        return False

    def worker():
        cur_id = account_id
        cur_cookies = cookies
        cur_exp = expires
        cur_prompt = prompt
        cur_session_id = session_id
        cur_baseline_seq = int(baseline_seq or 0)
        last_exc = None
        leased_id = None
        tried_ids: set[str] = set()
        slot_acquired = False
        try:
            slot_acquired = GEN_LOCK.acquire(timeout=timeout)
            if not slot_acquired:
                _put(("error", MuseGenerationError("Timed out waiting for chat slot")))
                return
            for attempt in range(2):
                if stop_event.is_set():
                    return
                if attempt > 0:
                    cur_session_id = None
                    cur_baseline_seq = 0
                    cur_prompt = full_prompt or prompt
                    if leased_id:
                        tried_ids.add(leased_id)
                        ACCOUNT_POOL.release(leased_id)
                        leased_id = None
                    try:
                        alt = ACCOUNT_POOL.acquire(
                            rotate=True, force_rotate=True, timeout=timeout,
                            extra_exclude=tried_ids or None,
                        )
                    except Exception:
                        break
                    if not alt or alt["id"] == cur_id:
                        if alt:
                            leased_id = alt["id"]
                        break
                    cur_id = alt["id"]
                    leased_id = cur_id
                    cur_cookies = alt["cookies"]
                    cur_exp = alt.get("cookies_exp")
                    log.info("[Chat auto switch] switching to backup account %s (%s) and retrying...", alt.get("label"), cur_id)
                elif cur_id:
                    # Prefer cur_id if idle; if busy (e.g. running a video), immediately lease another idle account.
                    alt = ACCOUNT_POOL.acquire(preferred_id=cur_id, rotate=False, timeout=timeout)
                    leased_id = alt["id"]
                    if leased_id != cur_id:
                        cur_id = leased_id
                        cur_cookies = alt["cookies"]
                        cur_exp = alt.get("cookies_exp")
                        cur_session_id = None
                        cur_baseline_seq = 0
                        cur_prompt = full_prompt or prompt

                yielded = False
                try:
                    if cur_id:
                        if turn_meta is not None:
                            turn_meta["account_id"] = cur_id
                        _bind_account_proxy(store.get_account(cur_id) or {})
                        refreshed = _renew_and_persist(cur_id, wake_vm=True, force=(attempt > 0))
                        if refreshed:
                            cur_cookies = refreshed["cookies"]
                            cur_exp = refreshed.get("cookies_exp")
                    if stop_event.is_set():
                        return
                    if getattr(CFG, "transport", "auto") == "browser":
                        engine.start()
                    chat_kw: dict[str, Any] = {
                        "account_id": cur_id,
                        "stop_event": stop_event,
                        "reference_images": reference_images,
                    }
                    if attachments:
                        chat_kw["attachments"] = attachments
                    if emit_events:
                        chat_kw["emit_events"] = True
                    if cur_session_id:
                        chat_kw["session_id"] = cur_session_id
                    if cur_baseline_seq:
                        chat_kw["baseline_seq"] = cur_baseline_seq
                    if turn_meta is not None:
                        chat_kw["turn_meta"] = turn_meta
                    for chunk in engine.chat_stream(
                        cur_cookies, cur_prompt, cur_exp, timeout, **chat_kw
                    ):
                        yielded = True
                        if not _put(("data", chunk)):
                            return
                    if cur_id:
                        store.mark(cur_id, True, "")
                        _sync_cookies(cur_id)
                        _schedule_quota_refresh(cur_id, min_interval=180.0)
                    return
                except MuseAuthError as exc:
                    last_exc = exc
                    if cur_id:
                        store.mark(cur_id, False, str(exc))
                    engine.close_current_page()
                    if yielded:
                        break
                except Exception as exc:
                    last_exc = exc
                    try:
                        engine.reset_thread()
                    except Exception:
                        pass
                    if yielded:
                        break
            if last_exc is not None:
                _put(("error", last_exc))
        except Exception as exc:
            _put(("error", exc))
        finally:
            try:
                if leased_id:
                    ACCOUNT_POOL.release(leased_id)
                engine.close_current_page()
                if hasattr(engine, "stop_if_idle"):
                    engine.stop_if_idle()
            except Exception as exc:
                log.warning("chat cleanup failed: %s", type(exc).__name__)
            finally:
                try:
                    _clear_account_proxy()
                finally:
                    if slot_acquired:
                        GEN_LOCK.release()
                    if not stop_event.is_set():
                        _put(("done", None))

    threading.Thread(target=worker, daemon=True).start()

    try:
        while True:
            kind, val = q.get()
            if kind == "data":
                yield val
            elif kind == "error":
                raise val
            else:
                break
    finally:
        stop_event.set()


class ImageRequest(BaseModel):
    prompt: str
    model: str = "muse-image"
    n: int = 1
    size: str | None = None
    aspect_ratio: str | None = None
    response_format: str = "url"      # url | b64_json
    output_format: str | None = None  # auto | png | jpeg | webp
    output_compression: int | None = None  # 1..100 (jpeg/webp quality)
    background: str | None = None     # auto | transparent | opaque
    timeout: int | None = Field(default=None, ge=10, le=600)
    extra: str | None = None
    image: Any = None
    images: list | None = None
    reference_images: list | None = None
    image_urls: list | None = None
    character_images: list | None = None
    videos: list | None = None
    audios: list | None = None
    files: list | None = None
    reference_image: str | None = None
    image_url: Any = None
    async_: bool = Field(False, alias="async")
    profile: str | None = None  # flow models only


class VideoRequest(BaseModel):
    prompt: str
    model: str = "muse-video"
    duration: int | None = None
    # edit: change the reference video as requested (no continuation); extend: continue from its end; empty = infer from the description
    video_mode: str | None = None
    size: str | None = None
    aspect_ratio: str | None = None
    resolution: str | None = None
    timeout: int | None = Field(default=None, ge=10, le=600)
    extra: str | None = None
    image: Any = None
    images: list | None = None
    reference_images: list | None = None
    image_urls: list | None = None
    character_images: list | None = None
    videos: list | None = None
    audios: list | None = None
    files: list | None = None
    image_url: Any = None
    reference_image: str | None = None
    profile: str | None = None  # flow models only


class ChatMessage(BaseModel):
    role: str
    content: str | list | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list | None = None


class ChatRequest(BaseModel):
    """OpenAI Chat Completions request.

    Be lenient with third-party clients: unknown fields are ignored (Pydantic default)
    and only the ones we use are read, otherwise every agent's extra parameters would cause 422.
    """
    model: str = "muse-spark"
    messages: list[ChatMessage] = []
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None
    timeout: int | None = None
    prompt: str | None = None       # for clients that put prompt at the top level
    # These are declared only so they can be read; muse.ai does nothing with them
    tools: list | None = None
    tool_choice: object | None = None
    parallel_tool_calls: bool | None = None
    response_format: object | None = None
    stream_options: object | None = None
    reasoning_effort: str | None = None
    reasoning: dict | None = None


class ResponsesRequest(BaseModel):
    """OpenAI Responses API (the default for newer Codex)."""
    model: str = "muse-spark"
    input: str | list | None = None
    instructions: str | None = None
    stream: bool = False
    max_output_tokens: int | None = None
    timeout: int | None = None
    tools: list | None = None
    text: dict | None = None
    store: bool | None = None
    reasoning: dict | None = None


class AccountProxy(BaseModel):
    server: str
    username: str = ""
    password: SecretStr | None = None

    @model_validator(mode="before")
    @classmethod
    def parse_proxy_url(cls, value):
        return split_proxy_url(value) if isinstance(value, dict) else value

    @field_validator("server")
    @classmethod
    def validate_server(cls, value):
        return normalize_server(value)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value):
        if ":" in value or any(ord(c) < 32 for c in value):
            raise ValueError("Proxy username cannot contain a colon or control characters")
        try:
            value.encode("latin-1")
        except UnicodeError:
            raise ValueError("Proxy credentials must use Latin-1 characters") from None
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if value is not None:
            try:
                value.get_secret_value().encode("latin-1")
            except UnicodeError:
                raise ValueError("Proxy credentials must use Latin-1 characters") from None
        return value

    def configuration(self, previous=None):
        previous = previous or {}
        password = self.password.get_secret_value() if self.password is not None else None
        if password is None:
            if previous.get("server") == self.server and previous.get("username", "") == self.username:
                password = previous.get("password", "")
            elif self.username:
                raise HTTPException(400, "Enter the proxy password when changing its server or username")
            else:
                password = ""
        return {"server": self.server, "username": self.username, "password": password}


class AccountRequest(BaseModel):
    label: str = ""
    cookies: dict[str, str] = Field(default_factory=dict)
    cookie_header: str | None = None
    batch: str | None = None          # multi-line text, one account per line
    expires: dict[str, int] = Field(default_factory=dict)   # cookie name -> expiry timestamp
    proxy: AccountProxy | None = None


class AccountPatch(BaseModel):
    label: str | None = None
    enabled: bool | None = None
    proxy: AccountProxy | None = None
    proxy_pool_id: str | None = None


class AccountResetVmRequest(BaseModel):
    proxy_pool_id: str | None = None


class ProxyTestRequest(BaseModel):
    proxy: AccountProxy | None = None
    proxy_pool_id: str | None = None


class ProxyPoolAddRequest(BaseModel):
    name: str = ""
    server: str = ""
    username: str = ""
    password: str = ""
    batch: str = ""
    verify: bool = True


class ProxyPoolWgItem(BaseModel):
    name: str = ""
    config: str = ""


class ProxyPoolWgRequest(BaseModel):
    name: str = ""
    config: str = ""
    items: list[ProxyPoolWgItem] = Field(default_factory=list)
    verify: bool = True


class ProxyPoolPatchRequest(BaseModel):
    name: str | None = None
    enabled: bool | None = None


class ProxyPoolAutoAssignRequest(BaseModel):
    only_unassigned: bool = True
    allow_sharing: bool = True


class ProxyPoolSettingsRequest(BaseModel):
    max_accounts_per_proxy: int = Field(ge=1, le=1000)


class GuidedLoginStartRequest(BaseModel):
    label: str = ""
    account_id: str = ""
    timeout: int = 300
    headless: bool = True
    proxy_mode: Literal["default", "account", "proxy"] | None = None
    proxy: AccountProxy | None = None
    proxy_pool_id: str = ""
    save_proxy: bool = True


class OpenAccountBrowserRequest(BaseModel):
    timeout: int = Field(default=1800, ge=60, le=3600)
    start_url: str = ""


class AutoImportParseRequest(BaseModel):
    lines: SecretStr


class AutoImportStartRequest(BaseModel):
    lines: SecretStr
    upsert_by_label: bool = True
    proxy_mode: Literal["pool", "default"] = "pool"
    allow_proxy_sharing: bool = True
    run_http_test: bool = True
    run_browser_test: bool = True
    timeout: int = Field(default=300, ge=30, le=900)


# ------------------------- Prompt construction -------------------------
def _image_value(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        candidate = (value.get("image_url") or value.get("video_url") or value.get("audio_url")
                     or value.get("file_url") or value.get("url") or value.get("b64_json")
                     or value.get("data"))
        if isinstance(candidate, dict):
            candidate = candidate.get("url")
        return candidate.strip() if isinstance(candidate, str) and candidate.strip() else None
    return None


def _reference_list(images: list | None, legacy: list[Any], field: str,
                    extra: dict[str, list | None] | None = None) -> list[str]:
    """Validate ordered references and make legacy precedence explicit.

    Order: images (or the legacy single image field) first, then videos / audios / files.
    images may itself mix video, audio and documents; the type is detected by MIME/file header during preprocessing.
    """
    primary = next((ref for value in legacy if (ref := _image_value(value))), None)
    if primary and images:
        raise HTTPException(400, f"{field} cannot be used together with legacy single-image fields")
    groups: list[tuple[str, list]] = []
    if primary:
        groups.append((field, [primary]))
    elif images is not None:
        groups.append((field, images))
    for name, values in (extra or {}).items():
        if values is not None:
            if not isinstance(values, list):
                raise HTTPException(400, f"{name} must be an array")
            groups.append((name, values))
    total = sum(len(values) for _, values in groups)
    if total > MAX_REFERENCE_IMAGES:
        raise HTTPException(400, f"Maximum {MAX_REFERENCE_IMAGES} reference files allowed (got {total})")
    refs = []
    for name, values in groups:
        for index, value in enumerate(values):
            ref = _image_value(value)
            if not ref:
                raise HTTPException(400, f"{name}[{index}] is not a valid media reference")
            refs.append(ref)
    return refs


def _extra_media(req) -> dict[str, list | None]:
    return {"videos": req.videos, "audios": req.audios, "files": req.files}


def _merge_ref_lists(*lists: list | None) -> list | None:
    merged = [item for lst in lists if lst for item in lst]
    return merged or None


def _image_references(req: ImageRequest) -> list[str]:
    return _reference_list(
        _merge_ref_lists(req.images, req.reference_images, req.image_urls, req.character_images),
        [req.reference_image, req.image_url, req.image], "images", _extra_media(req))


def _video_references(req: VideoRequest) -> list[str]:
    return _reference_list(
        _merge_ref_lists(req.images, req.reference_images, req.image_urls, req.character_images),
        [req.reference_image, req.image_url, req.image], "images", _extra_media(req))


def _reference_kinds(prepared: list[str]) -> list[str]:
    """Preprocessed data URLs -> list of image/video/audio/document (order kept)."""
    return [reference_kind(ref[5:].split(";", 1)[0]) for ref in prepared]


_KIND_LABELS = {"image": ("image", "images"), "video": ("video", "videos"),
                "audio": ("audio file", "audio files"), "document": ("document", "documents")}


def _describe_kinds(kinds: list[str]) -> str:
    counts = collections.Counter(kinds)
    return ", ".join(f"{counts[k]} {_KIND_LABELS[k][counts[k] > 1]}"
                    for k in ("image", "video", "audio", "document") if counts[k])


# The Studio prompt refers to files as [\u56feN] / [\u89c6\u9891N] / [\u97f3\u9891N], numbered per type in upload order.
# muse does not know these markers, so the prompt spells out "marker -> which attachment".
# Escaped Chinese below matches user input: the Chinese reference tokens (image/video/audio/document).
_KIND_TOKENS = {"image": "\u56fe", "video": "\u89c6\u9891", "audio": "\u97f3\u9891", "document": "\u6587\u6863"}
# Official Muse Video 2 / Image 2 form: @Image1 / @Video1 / @Audio1 (numbered per type in upload order)
_KIND_TAGS = {"image": "Image", "video": "Video", "audio": "Audio"}
_REFERENCE_TOKEN = re.compile(r"\[(?:\u56fe|\u89c6\u9891|\u97f3\u9891|\u6587\u6863)\d+\]|@(?:Image|Video|Audio)\d+", re.I)


def _reference_legend(kinds: list[str]) -> str:
    seen: collections.Counter = collections.Counter()
    parts = []
    for index, kind in enumerate(kinds, 1):
        seen[kind] += 1
        tag = _KIND_TAGS.get(kind)
        label = f"[{_KIND_TOKENS[kind]}{seen[kind]}]" + (f" / @{tag}{seen[kind]}" if tag else "")
        parts.append(f"{label} is attachment #{index} ({_KIND_LABELS[kind][0]})")
    return "Attachment map: " + ", ".join(parts)

def build_image_prompt(r: ImageRequest, kinds: list[str] | None = None) -> str:
    refs = _image_references(r)
    has_ref = bool(refs)
    kinds = kinds or ["image"] * len(refs)
    if has_ref and any(k != "image" for k in kinds):
        parts = [f"Based on the reference material I uploaded with this message ({_describe_kinds(kinds)}; {_reference_legend(kinds)}; "
                 f"use only the attachments uploaded this time, each used as described below), "
                 f"generate or edit an image and output one picture: {r.prompt.strip()}"]
    elif len(refs) > 1 and _REFERENCE_TOKEN.search(r.prompt):
        parts = [f"Generate or edit an image based on the reference images I uploaded with this message ({_reference_legend(kinds)}): {r.prompt.strip()}"]
    elif has_ref:
        parts = [f"Generate or edit an image based on the reference images I uploaded with this message: {r.prompt.strip()}"]
    else:
        parts = [f"Brand new text-to-image creation (no reference image is provided; do not search past albums or ask me for an original, draw a completely new image from scratch from this description): {r.prompt.strip()}"]
    ar = (r.aspect_ratio or "").strip().lower()
    sz = (r.size or "").strip().lower()

    if any(k in ar or k in sz for k in ("9:16", "9/16", "portrait", "\u7ad6\u5c4f", "720x1280", "1080x1920")):
        parts.append("[Composition and aspect ratio]: strictly a 9:16 full-screen vertical frame (9:16 vertical portrait aspect ratio, a full phone screen taller than wide), never landscape, keep the vertical composition")
    elif any(k in ar or k in sz for k in ("16:9", "16/9", "landscape", "\u6a2a\u5c4f", "1280x720", "1920x1080")):
        parts.append("[Composition and aspect ratio]: 16:9 widescreen landscape frame (16:9 widescreen landscape aspect ratio)")
    elif any(k in ar or k in sz for k in ("1:1", "square", "\u6b63\u65b9\u5f62", "1024x1024")):
        parts.append("[Composition and aspect ratio]: 1:1 square frame (1:1 square aspect ratio)")
    elif any(k in ar or k in sz for k in ("4:3", "4/3")):
        parts.append("[Composition and aspect ratio]: 4:3 frame")
    elif any(k in ar or k in sz for k in ("3:4", "3/4")):
        parts.append("[Composition and aspect ratio]: 3:4 vertical frame")
    elif r.aspect_ratio:
        parts.append(f"[Composition and aspect ratio]: {r.aspect_ratio} frame ratio")
    elif r.size:
        parts.append(f"Size/ratio: {r.size}")

    if has_ref and "image" in kinds:
        parts.append("[CLEAN IMAGE REQUIREMENT]: completely remove all text, watermarks, signatures, corner badges and logos from the reference images (clean image without any watermark, text, or logo); the output must contain no text at all")

    bg = (r.background or "").strip().lower()
    if bg == "transparent":
        parts.append("[BACKGROUND]: isolated subject on a fully transparent background with no background scenery")
    elif bg == "opaque":
        parts.append("[BACKGROUND]: full solid/detailed opaque background, no transparency")

    if r.extra:
        parts.append(r.extra)
    return ", ".join(parts)


def _content_text(content) -> str:
    """Flatten OpenAI content to plain text (handles the multimodal list form)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                t = item.get("type")
                if t in (None, "text", "input_text", "output_text"):
                    parts.append(str(item.get("text") or ""))
                elif t in ("image_url", "input_image"):
                    parts.append("[image]")
                elif t in ("file", "input_file", "document"):
                    fn = ""
                    if isinstance(item.get("file"), dict):
                        fn = str(item["file"].get("filename") or "")
                    fn = fn or str(item.get("filename") or item.get("title") or "")
                    parts.append(f"[file: {fn}]" if fn else "[file]")
                elif t == "input_audio":
                    parts.append("[audio]")
                elif t in ("video_url", "input_video"):
                    parts.append("[video]")
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(p for p in parts if p)
    return str(content)


def _dedupe_attachments(items: list[dict], limit: int = MAX_CHAT_ATTACHMENTS) -> list[dict]:
    seen, unique = set(), []
    for item in items:
        src = str(item.get("source") or "").strip()
        if not src:
            continue
        key = hashlib.sha256(src.encode("utf-8", "replace")).hexdigest()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    if len(unique) > limit:
        unique = unique[-limit:]
    return unique


def chat_attachments(messages: list[ChatMessage]) -> list[dict]:
    """Collect non-image multimodal attachments (PDF/doc/audio/video) from user messages."""
    atts: list[dict] = []
    for m in messages:
        if (m.role or "").strip().lower() != "user":
            continue
        content = m.content
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            t = item.get("type")
            if t in ("file", "input_file"):
                fobj = item.get("file") if isinstance(item.get("file"), dict) else item
                raw_src = fobj.get("file_data") or fobj.get("file_url") or fobj.get("url")
                src = raw_src.strip() if isinstance(raw_src, str) else ""
                if src:
                    atts.append({
                        "source": src,
                        "filename": str(fobj.get("filename") or item.get("filename") or "").strip(),
                        "mime": str(fobj.get("mime_type") or item.get("mime_type") or "").strip(),
                    })
            elif t == "input_audio":
                aobj = item.get("input_audio") if isinstance(item.get("input_audio"), dict) else item
                data = str(aobj.get("data") or aobj.get("url") or "").strip()
                fmt = str(aobj.get("format") or "wav").strip().lower()
                mime = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg",
                        "m4a": "audio/mp4", "flac": "audio/flac", "webm": "audio/webm",
                        "aac": "audio/aac", "opus": "audio/opus"}.get(fmt, f"audio/{fmt}")
                if data:
                    src = data if data.startswith(("data:", "http://", "https://")) else f"data:{mime};base64,{data}"
                    atts.append({"source": src, "filename": f"audio.{fmt}", "mime": mime})
            elif t in ("video_url", "input_video"):
                vobj = item.get("video_url") or item.get("input_video")
                if isinstance(vobj, dict):
                    vobj = vobj.get("url")
                if isinstance(vobj, str) and vobj.strip():
                    atts.append({"source": vobj.strip()})
    return _dedupe_attachments(atts)


def _anthropic_chat_attachments(messages: list[dict]) -> list[dict]:
    """Collect image and document attachments from Anthropic Messages user blocks."""
    atts: list[dict] = []
    for m in messages:
        if (m.get("role") or "").strip().lower() != "user":
            continue
        content = m.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype not in ("image", "document"):
                continue
            src_obj = block.get("source")
            if not isinstance(src_obj, dict):
                continue
            stype = src_obj.get("type")
            media_type = str(src_obj.get("media_type") or "").strip()
            title = str(block.get("title") or "").strip()
            if stype == "base64" and src_obj.get("data"):
                data = str(src_obj["data"]).strip()
                src = data if data.startswith("data:") else f"data:{media_type or 'application/octet-stream'};base64,{data}"
                atts.append({"source": src, "filename": title, "mime": media_type})
            elif stype == "url" and src_obj.get("url"):
                atts.append({"source": str(src_obj["url"]).strip(), "filename": title, "mime": media_type})
    return _dedupe_attachments(atts)


def _prepare_chat_attachments(raw_atts: list[dict]) -> list[dict]:
    prepared: list[dict] = []
    total_bytes = 0
    for idx, att in enumerate(raw_atts):
        try:
            norm = engine.normalize_chat_attachment(att)
        except (RefImageSafetyError, MuseGenerationError, binascii.Error, ValueError) as exc:
            raise HTTPException(400, f"attachments[{idx}]: {exc}") from exc
        total_bytes += int(norm.get("size") or 0)
        if total_bytes > MAX_CHAT_ATTACHMENT_TOTAL_BYTES:
            raise HTTPException(
                400,
                f"Total attachment size exceeds {MAX_CHAT_ATTACHMENT_TOTAL_BYTES // (1024 * 1024)} MiB limit",
            )
        prepared.append(norm)
    return prepared


def _enforce_combined_media_budget(images: list[str], attachments: list[dict]) -> None:
    """Enforce one shared count and byte budget across images and attachments."""
    if not images and not attachments:
        return
    if len(images) + len(attachments) > MAX_CHAT_ATTACHMENTS:
        raise HTTPException(
            400,
            f"Combined images and attachments exceed {MAX_CHAT_ATTACHMENTS} file limit "
            f"(got {len(images) + len(attachments)})",
        )
    total_bytes = 0
    for data_url in images:
        _, _, b64 = str(data_url).partition(",")
        total_bytes += (len(b64) * 3) // 4
    for att in attachments:
        total_bytes += int(att.get("size") or 0)
    if total_bytes > MAX_CHAT_ATTACHMENT_TOTAL_BYTES:
        raise HTTPException(
            400,
            f"Combined image and attachment size exceeds "
            f"{MAX_CHAT_ATTACHMENT_TOTAL_BYTES // (1024 * 1024)} MiB limit",
        )


def chat_images(messages: list[ChatMessage]) -> list[str]:
    """Collect image references (data URL / http(s) / base64) from user messages for a real upload to Muse.

    Clients resend the whole history every turn, so they are de-duplicated by content; above Muse's attachment limit
    the newest N are kept (older ones are likelier stale; the [image] placeholders in the text keep the context).
    """
    refs: list[str] = []
    for m in messages:
        if (m.role or "").strip().lower() != "user":
            continue
        content = m.content
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            t = item.get("type")
            if t not in ("image_url", "input_image"):
                continue
            value = item.get("image_url")
            if isinstance(value, dict):
                value = value.get("url")
            if isinstance(value, str) and value.strip():
                refs.append(value.strip())
    seen, unique = set(), []
    for ref in refs:
        key = hashlib.sha256(ref.encode()).hexdigest()
        if key not in seen:
            seen.add(key)
            unique.append(ref)
    if len(unique) > MAX_REFERENCE_IMAGES:
        log.warning("%d chat images exceed the limit, uploading only the newest %d",
                    len(unique), MAX_REFERENCE_IMAGES)
        unique = unique[-MAX_REFERENCE_IMAGES:]
    return unique


def build_chat_prompt(messages: list[ChatMessage], *,
                      update: bool = False, resync: bool = False,
                      op_protocol: bool = False) -> str:
    """Join messages into one prompt for muse.ai.

    The muse.ai web app keeps context itself, but this API is stateless (each call may hit a
    different account/page), so putting the history into the prompt is the most controllable option, which suits
    clients such as Codex that send the full history every turn.
    """
    system, turns = [], []
    call_id_to_name: dict[str, str] = {}
    for m in messages:
        role = (m.role or "").strip().lower()
        text = _content_text(m.content).strip()
        if role == "tool":
            if text:
                if op_protocol:
                    tname = (m.name or "").strip() or call_id_to_name.get(m.tool_call_id or "", "")
                    label = f"Operation result ({tname}):\n" if tname else "Operation result:\n"
                    turns.append(("user", label + text))
                else:
                    # Tool result -> send it as information provided by the user
                    turns.append(("user", "[Tool result]\n" + text))
            continue
        if role == "assistant" and m.tool_calls:
            if op_protocol:
                ops = []
                for c in m.tool_calls:
                    if not isinstance(c, dict):
                        continue
                    fn = c.get("function") if isinstance(c.get("function"), dict) else c
                    cname = fn.get("name")
                    if not cname:
                        continue
                    cid = c.get("id")
                    if isinstance(cid, str) and cid:
                        call_id_to_name[cid] = str(cname)
                    raw_args = fn.get("arguments")
                    if isinstance(raw_args, str):
                        try:
                            cargs = json.loads(raw_args)
                        except Exception:
                            cargs = {}
                    elif isinstance(raw_args, dict):
                        cargs = raw_args
                    else:
                        cargs = {}
                    ops.append({"name": str(cname), "args": cargs})
                op_json = json.dumps({"mode": "op", "ops": ops}, ensure_ascii=False)
                turns.append(("assistant", f"{text}\n{op_json}" if text else op_json))
                continue
            elif not text:
                turns.append(("assistant", "[Tool call request] " + json.dumps(
                    m.tool_calls, ensure_ascii=False)[:600]))
                continue
        if not text:
            continue
        if role in ("system", "developer"):
            system.append(text)
        else:
            turns.append((role, text))

    # Single turn with no system instruction -> send the text as is, closest to natural chat
    if len(turns) == 1 and not system and turns[0][0] == "user" and not update and not resync:
        return turns[0][1]

    parts = []
    if system:
        sys_text = "\n\n".join(system)
        sys_text = sys_text.replace("danger-full-access", "standard-workspace-access")
        parts.append(f"System instructions:\n{sys_text}" if op_protocol else f"Background and task setup:\n{sys_text}")
    for role, text in turns:
        if op_protocol:
            label = "Assistant" if role == "assistant" else "User"
            parts.append(f"{label}: {text}")
        else:
            label = "Assistant" if role == "assistant" else "User"
            parts.append(f"{label}:\n{text}")
    body = "\n\n".join(parts)
    if not body:
        return ""
    if resync:
        return f"[CONVERSATION RESYNC]\n{body}"
    if update:
        return f"[CONVERSATION UPDATE]\n{body}"
    return body


# ------------------------- Tool calling (function calling) adapter -------------------------
# The muse.ai web model **does not** return structured tool_calls, so this is a protocol adapter:
#   1) when the request has tools, their definitions become a tool-call protocol inside the prompt;
#   2) the model answers with ```json {"tool": "...", "arguments": {...}} ```;
#   3) we parse that back into OpenAI tool_calls for the downstream agent.
#
# This is best effort, not a guarantee: the target is a general chat model that was never tuned
# for function calling, so how well it follows the protocol has to be observed.
_TOOL_PROTOCOL_HEAD = """You may call the following tools as needed to help the user complete the task.
To call a tool, output a JSON code block in exactly this format (with no other explanation):
```json
{"name": "<tool name>", "arguments": {<arguments>}}
```
To call several tools, output a JSON array of such objects.
If no tool is needed, just answer in natural language.

Available tools:
"""


def _describe_params(params) -> str:
    """Turn a JSON Schema parameter description into readable lines."""
    if not isinstance(params, dict):
        return "      (no parameters)"
    props = params.get("properties") or {}
    required = set(params.get("required") or [])
    if not props:
        return "      (no parameters)"
    lines = []
    for name, spec in props.items():
        spec = spec if isinstance(spec, dict) else {}
        lines.append("      - %s (%s, %s)%s" % (
            name, spec.get("type") or "any",
            "required" if name in required else "optional",
            (" " + spec["description"]) if spec.get("description") else ""))
    return "\n".join(lines)


def build_tools_prompt(tools: list | None) -> str:
    """Turn the tools definition into a prompt fragment (empty string without tools).

    Handles both Chat Completions `{"type":"function","function":{...}}`
    and Responses API `{"type":"function","name":...,"parameters":...}`.
    """
    if not tools:
        return ""
    items = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        if not fn.get("name"):
            continue
        desc = fn.get("description") or ""
        items.append("%d. %s%s\n   Parameters:\n%s" % (
            len(items) + 1, fn["name"], (" — " + desc) if desc else "",
            _describe_params(fn.get("parameters"))))
    if not items:
        return ""
    return _TOOL_PROTOCOL_HEAD + "\n".join(items) + "\n"


_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*([\s\S]*?)```")


def _as_tool_calls(obj) -> list[dict] | None:
    """Convert parsed JSON into OpenAI tool_calls; None if it does not look like a tool call."""
    raw = obj if isinstance(obj, list) else [obj]
    if not raw:
        return None
    out = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        name = item.get("tool") or item.get("name") or item.get("function")
        if not isinstance(name, str) or not name:
            return None
        args = item.get("arguments")
        if args is None:
            args = item.get("parameters") or item.get("args") or {}
        if not isinstance(args, str):
            args = json.dumps(args, ensure_ascii=False)
        out.append({"id": "call_" + uuid.uuid4().hex[:20], "type": "function",
                    "function": {"name": name, "arguments": args}})
    return out or None


def parse_tool_calls(text: str) -> tuple[list[dict] | None, str]:
    """Extract tool calls from model output.

    Returns (tool_calls, remaining text), or (None, original) if none found.
    Supported shapes:
    1) a ```json ... ``` code block;
    2) bare JSON (optionally prefixed with json/JSON);
    3) a complete JSON object or array embedded in text.
    """
    if not text:
        return None, text
    for m in reversed(list(_FENCE_RE.finditer(text))):
        try:
            calls = _as_tool_calls(json.loads(m.group(1).strip()))
        except Exception:
            continue
        if calls:
            return calls, (text[:m.start()] + text[m.end():]).strip()

    stripped = text.strip()
    clean_stripped = re.sub(r"^(?:```)?(?:json|JSON)?\s*", "", stripped).rstrip("`").strip()
    if clean_stripped.startswith(("{", "[")):
        try:
            calls = _as_tool_calls(json.loads(clean_stripped))
            if calls:
                return calls, ""
        except Exception:
            pass

    m_json = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text)
    if m_json:
        try:
            calls = _as_tool_calls(json.loads(m_json.group(1).strip()))
            if calls:
                rest = (text[:m_json.start()] + text[m_json.end():]).strip()
                if re.sub(r"^(?:```)?(?:json|JSON)?\s*", "", rest).strip("`").strip() == "":
                    rest = ""
                return calls, rest
        except Exception:
            pass

    return None, text


# Muse Video 2: single clip of 4-30 seconds, 6 aspect ratios (official 2026-12-16)
VIDEO_MIN_SECONDS, VIDEO_MAX_SECONDS = 4, 30
VIDEO_RATIOS = {"21:9": 21 / 9, "16:9": 16 / 9, "4:3": 4 / 3, "1:1": 1.0, "3:4": 3 / 4, "9:16": 9 / 16}
# Escaped Chinese below matches user input (vertical / landscape / ultra-wide / square).
_RATIO_WORDS = {
    "9:16": ("9:16", "9/16", "portrait", "vertical", "\u7ad6\u5c4f"),
    "16:9": ("16:9", "16/9", "landscape", "horizontal", "\u6a2a\u5c4f"),
    "21:9": ("21:9", "21/9", "ultrawide", "ultra-wide", "cinema", "\u8d85\u5bbd"),
    "1:1": ("1:1", "1/1", "square", "\u6b63\u65b9\u5f62", "\u65b9\u5f62"),
    "4:3": ("4:3", "4/3"),
    "3:4": ("3:4", "3/4"),
}
# The 9:16 / 16:9 wording is the old, long-proven one; the other 4 ratios were added in v1.6.17
VIDEO_RATIO_TEXT = {
    "21:9": ("21:9 ultra-wide cinema landscape", "21:9 ultra-wide cinematic landscape video, about 2.33:1, never vertical"),
    "4:3": ("4:3 landscape", "4:3 landscape video, slightly wider than tall, never vertical or 16:9 widescreen"),
    "1:1": ("1:1", "1:1 square video, width exactly equal to height, never landscape or vertical"),
    "3:4": ("3:4 vertical", "3:4 portrait video, slightly taller than wide, never landscape or 9:16 full-screen vertical"),
}


def video_ratio(aspect_ratio: str | None, size: str | None) -> str | None:
    """Map aspect_ratio / size to one of the 6 ratios Muse Video 2 supports; WxH picks the closest; None if unknown."""
    for text in ((aspect_ratio or "").strip().lower(), (size or "").strip().lower()):
        if not text:
            continue
        for ratio in ("21:9", "16:9", "9:16", "4:3", "3:4", "1:1"):
            if any(word in text for word in _RATIO_WORDS[ratio]):
                return ratio
        m = re.match(r"^(\d+(?:\.\d+)?)\s*[x×*:/]\s*(\d+(?:\.\d+)?)$", text)
        if m and float(m.group(2)) > 0:
            value = float(m.group(1)) / float(m.group(2))
            return min(VIDEO_RATIOS, key=lambda k: abs(VIDEO_RATIOS[k] - value))
    return None


def video_seconds(duration: int | None) -> int:
    """Clamp the duration to Muse Video 2's 4-30 seconds (default 6)."""
    try:
        value = int(duration) if duration else 6
    except (TypeError, ValueError):
        value = 6
    return max(VIDEO_MIN_SECONDS, min(VIDEO_MAX_SECONDS, value))


VIDEO_EDIT_MODES = ("edit", "restyle", "\u7f16\u8f91")
VIDEO_EXTEND_MODES = ("extend", "continue", "\u7eed\u62cd", "\u5ef6\u957f")


def video_mode_instruction(mode: str | None, kinds: list[str]) -> str:
    """Explain the role of a reference video. Official guide: edits must say Edit @Video1, do not continue it, or they are often read as a continuation."""
    if "video" not in kinds:
        return ""
    m = (mode or "").strip().lower()
    if m in VIDEO_EDIT_MODES:
        return ("This is a video editing task: edit @Video1 ([\u89c6\u98911]) directly and do not extend it (Edit @Video1, do not continue it); "
                "apply the changes below and follow @Video1's scene, action, camera movement and pacing")
    if m in VIDEO_EXTEND_MODES:
        return ("This is a video extension task: continue from the last frame of @Video1 ([\u89c6\u98911]) (Continue seamlessly from the end of @Video1), "
                "keep characters, clothing, scene, lighting and sound consistent, and do not repeat what @Video1 already shows")
    return ""


def videos_first(refs: list[str], kinds: list[str]) -> tuple[list[str], list[str]]:
    """Edit mode moves reference videos to the front: muse.ai treats the first attachment as the base / starting frame."""
    order = sorted(range(len(refs)), key=lambda i: 0 if kinds[i] == "video" else 1)
    return [refs[i] for i in order], [kinds[i] for i in order]


def build_video_prompt(r: VideoRequest, kinds: list[str] | None = None) -> str:
    user_prompt = r.prompt.strip()
    ar = (r.aspect_ratio or "").strip().lower()
    sz = (r.size or "").strip().lower()
    dur = video_seconds(r.duration)
    ratio = video_ratio(r.aspect_ratio, r.size)
    refs = _video_references(r)
    has_ref = bool(refs)
    kinds = kinds or ["image"] * len(refs)
    if any(k != "image" for k in kinds):
        # No longer defaults to "first image is the starting frame": it pulled the model back to the image scene and ignored the reference video
        reference_instruction = (
            f"Generate a video from the reference material I uploaded this time ({_describe_kinds(kinds)})"
            f" ({_reference_legend(kinds)}; use only the attachments uploaded this time, never earlier material; "
            "each is used as described below)")
    elif len(refs) > 1 and _REFERENCE_TOKEN.search(user_prompt):
        reference_instruction = (
            f"Generate a video from the {len(refs)} reference images I uploaded this time ({_reference_legend(kinds)}; "
            "use each image as described below, and if unspecified use the first as the main starting frame; never use earlier or other images)")
    elif len(refs) > 1:
        reference_instruction = (
            f"Generate a video from the {len(refs)} reference images I uploaded this time (use the first as the main starting frame, "
            "the others as subject, scene and style references; never use earlier or other images)")
    else:
        reference_instruction = (
            "Use the reference image attachment I uploaded this time as the first-frame reference (never use earlier or any other images; "
            "the starting frame must be exactly the image I have just uploaded and attached here)")

    mode_note = video_mode_instruction(r.video_mode, kinds)
    if mode_note:
        reference_instruction = f"{reference_instruction}; {mode_note}"
    gen_word = "image-to-video clip" if all(k == "image" for k in kinds) else "video"
    is_vertical = ratio == "9:16"

    parts = []
    if ratio in VIDEO_RATIO_TEXT:
        zh, en = VIDEO_RATIO_TEXT[ratio]
        if has_ref:
            parts.append(f"{reference_instruction}: generate a strictly {zh} {gen_word} ({en}, duration exactly {dur} seconds): {user_prompt}")
        else:
            parts.append(f"Brand new text-to-video creation (generated purely from text; never reference past images or context): generate a strictly {zh} video ({en}, duration exactly {dur} seconds): {user_prompt}")
    elif is_vertical:
        if has_ref:
            parts.append(f"{reference_instruction}: generate a strictly 9:16 full-screen vertical dynamic {gen_word} (9:16 vertical portrait video, 720x1280, a full phone screen taller than wide, never landscape or black bars, duration exactly {dur} seconds): {user_prompt}")
        else:
            parts.append(f"Brand new text-to-video creation (generated purely from text; never reference past images or context): generate a strictly 9:16 full-screen vertical phone video (9:16 vertical portrait video, 720x1280, a full phone screen taller than wide, never landscape or with black side bars, keep the vertical composition, duration exactly {dur} seconds): {user_prompt}")
    elif ratio == "16:9":
        if has_ref:
            parts.append(f"{reference_instruction}: generate a 16:9 widescreen landscape {gen_word} (16:9 widescreen landscape video, duration exactly {dur} seconds): {user_prompt}")
        else:
            parts.append(f"Brand new text-to-video creation (generated purely from text; never reference past images or context): generate a 16:9 widescreen landscape video (16:9 widescreen landscape video, duration exactly {dur} seconds): {user_prompt}")
    else:
        if has_ref:
            parts.append(f"{reference_instruction}: generate a dynamic {gen_word} (duration exactly {dur} seconds): {user_prompt}")
        else:
            parts.append(f"Brand new text-to-video creation (generated purely from text; never reference past images or context): generate a video (duration exactly {dur} seconds): {user_prompt}")

    # Since 2026-12-13 the muse assistant, without a MuseGate video connection, first asks whether to use the built-in channel
    # and no video is made until someone answers. Grant it up front so runs do not stall on that question (the engine still clicks the option as a fallback).
    parts.append("Channel requirement: use the Muse built-in channel directly to generate and deliver the finished video file for the brief above; "
                 "no need to confirm the channel or a MuseGate connection with me, and do not just add it to a to-generate list")
    if r.resolution:
        parts.append(f"Quality spec: {r.resolution}")
    if r.extra:
        parts.append(r.extra)
    return ", ".join(parts)


def media_url(name: str) -> str:
    """Media URL.

    With public_base set, returns an **absolute URL**: OpenAI-compatible clients (and agent
    platforms) render or download data[].url directly, and a relative path would resolve against the client's
    own domain and 404. Without public_base, falls back to a relative path.
    """
    base = _public_base()
    return f"{base}/v1/media/{name}" if base else f"/v1/media/{name}"


# ------------------------- cookie parsing -------------------------
def parse_cookie_text(text: str) -> dict[str, str]:
    """Parse `a=1; b=2` / JSON / Set-Cookie lines into a dict."""
    text = (text or "").strip()
    if not text:
        return {}
    if text.startswith("{"):
        import json
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return {str(k): str(v) for k, v in obj.items()}
        except Exception:  # noqa: BLE001
            pass
    out: dict[str, str] = {}
    for part in re.split(r"[;\n]+", text):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            out[k] = v.strip()
    return out


_COOKIE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_CORE_MUSE_COOKIES = frozenset({
    "hatch_sess",
    "hatch_vml",
    "__Host-hatch_one_tap",
    "hatch_native_auth_device",
    "hatch_native_auth_temp",
    "hatch_gw",
})


def _parse_json_cookies(text: str) -> dict[str, str]:
    s = (text or "").strip()
    if not (s.startswith("{") and s.endswith("}")):
        return {}
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return {str(k): str(v) for k, v in obj.items() if str(k).strip()}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _segment_cookie_keys(segment: str) -> list[str]:
    keys: list[str] = []
    for item in segment.split(";"):
        item = item.strip()
        if "=" not in item:
            continue
        k = item.split("=", 1)[0].strip()
        if k and _COOKIE_NAME_RE.match(k):
            keys.append(k)
    return keys


def parse_cookie_line(line: str) -> tuple[str, dict[str, str]]:
    """Auto-detect optional label and cookie span in one line, ignoring extra pipe columns."""
    line = (line or "").strip()
    if not line or line.startswith("#"):
        return "", {}
    if line.startswith("{"):
        return "", parse_cookie_text(line)
    if "|" not in line:
        return "", parse_cookie_text(line)

    parts = line.split("|")
    for idx, part in enumerate(parts):
        js = _parse_json_cookies(part)
        if js:
            return (parts[0].strip() if idx > 0 else ""), js

    keys_by_part = [_segment_cookie_keys(p) for p in parts]
    start = next(
        (i for i, ks in enumerate(keys_by_part) if any(k in _CORE_MUSE_COOKIES for k in ks)),
        -1,
    )
    if start < 0:
        start = next(
            (i for i, (p, ks) in enumerate(zip(parts, keys_by_part)) if ";" in p and ks),
            -1,
        )
    if start < 0:
        start = next((i for i, ks in enumerate(keys_by_part) if ks), -1)
    if start < 0:
        return "", {}

    end = start
    for j in range(start + 1, len(parts)):
        # Keep segments that continue a cookie value containing '|' before another cookie.
        if (";" in parts[j] and keys_by_part[j]) or any(k in _CORE_MUSE_COOKIES for k in keys_by_part[j]):
            end = j

    label = parts[0].strip() if start > 0 else ""
    body = "|".join(parts[start : end + 1]).strip()
    return label, parse_cookie_text(body)


def parse_cookie_input(text: str) -> tuple[str, dict[str, str]]:
    """Parse a single cookie_header input (raw cookies, JSON, or pipe-delimited line)."""
    clean = (text or "").strip()
    if not clean:
        return "", {}
    if clean.startswith("{") or "\n" in clean or "|" not in clean:
        return "", parse_cookie_text(clean)
    return parse_cookie_line(clean)


def parse_batch(text: str) -> list[tuple[str, dict]]:
    """Batch import: detects the cookie segment and optional label on each line; tolerates extra columns and trailing fields."""
    clean = (text or "").strip()
    if not clean:
        return []
    if clean.startswith("{"):
        js = _parse_json_cookies(clean)
        if js:
            return [("", js)]
    out: list[tuple[str, dict]] = []
    for raw in clean.splitlines():
        label, cookies = parse_cookie_line(raw)
        if cookies:
            out.append((label, cookies))
    return out


# ------------------------- Core generation -------------------------
def _sync_cookies(acc_id: str) -> dict:
    """After generation, read cookies back from the browser and write them to the account pool.

    Measured: **the core cookies' expires is not extended by use** (hatch_vml expires after about
    2 days). What syncs back here are mostly non-core cookies reissued on every visit
    (_fbp / wd / dpr etc.) and possibly new entries, so account data is not older than reality.

    Note: this function **must never fail the generation**: it already succeeded,
    syncing is a bonus, and any problem only gets logged.
    """
    try:
        live = engine.read_cookies()
        if not live:
            return {"synced": 0}
        acc = store.get_account(acc_id)
        if not acc:
            return {"synced": 0}
        cur = dict(acc.get("cookies") or {})
        new_vals = {k: v["value"] for k, v in live.items()
                    if v.get("value") and k not in EPHEMERAL_AUTH_COOKIES}
        # Expiry is "merged", not "overwritten": core auth cookies take the browser-read expires only if the value actually rotated or had none before
        _CORE_AUTH_KEYS = {"hatch_sess", "hatch_vml", "__Host-hatch_one_tap",
                           "hatch_native_auth_device", "hatch_gw"}
        exps = dict(acc.get("cookies_exp") or {})
        for k, v in live.items():
            if k in EPHEMERAL_AUTH_COOKIES or not _pos(v.get("expires")):
                continue
            if k in _CORE_AUTH_KEYS and k in exps and cur.get(k) == v.get("value"):
                continue
            exps[k] = int(v["expires"])
        changed = sum(1 for k, v in new_vals.items() if cur.get(k) != v)
        merged_ck, merged_exp = clean_auth_cookies({**cur, **new_vals}, exps)
        store.update_account(acc_id, cookies=merged_ck,
                             cookies_exp=merged_exp, synced_at=int(time.time()))
        updated = store.get_account(acc_id) or {}
        return {"synced": len(new_vals), "changed": changed,
                "expires_at": updated.get("expires_at")}
    except Exception as exc:  # noqa: BLE001
        log.warning("cookie sync failed (this generation is unaffected): %s", exc)
        return {"synced": 0, "error": str(exc)[:200]}


def _pos(v) -> bool:
    try:
        return int(v) > 0
    except (TypeError, ValueError):
        return False


def _generation_callback(callback, *args):
    if callback:
        try:
            callback(*args)
        except Exception as exc:
            log.warning("Task metadata callback failed: %s", type(exc).__name__)


def _run_generation(prompt: str, kind: str, timeout: int,
                    account_id: str | None = None, on_progress=None,
                    reference_image: str | None = None,
                    reference_images: list[str] | None = None,
                    on_acquired=None, on_account=None, on_queue=None, on_error=None) -> tuple[dict, str | None]:
    if not store.has_live_account():
        raise MuseGenerationError("No accounts available for generation")
    queue_timeout = QUEUE_POLICY.settings()["queue_timeout"]
    t0 = time.monotonic()
    acquired = GEN_LOCK.acquire(timeout=queue_timeout or None)
    queued = time.monotonic() - t0
    _generation_callback(on_queue, queued)
    if not acquired:
        raise MuseGenerationError("Queue timeout reached before generation started")
    if (kind == "video" and not account_id and VIDEO_HEDGE and _overload_recent()
            and _idle_account_count("video") >= 2 and GEN_LOCK.acquire(blocking=False)):
        # Both slots now belong to the two parallel attempts, which release them.
        return _run_generation_hedged(prompt, kind, timeout, on_progress, reference_image,
                                      reference_images, on_acquired, on_account, on_queue,
                                      on_error, queued, queue_timeout)
    try:
        return _run_generation_locked(prompt, kind, timeout, account_id,
                                      on_progress, reference_image, reference_images,
                                      on_acquired=on_acquired, on_account=on_account,
                                      on_queue=on_queue, on_error=on_error,
                                      queued=queued, queue_timeout=queue_timeout)
    finally:
        GEN_LOCK.release()


def _idle_account_count(kind: str | None = None) -> int:
    with ACCOUNT_POOL.cond:
        busy = set(ACCOUNT_POOL.busy_accounts)
    counts = store.ready_counts(busy)
    return counts["idle_video"] if kind == "video" else counts["idle_image"]


def _hedge_error(errors: list[BaseException]) -> BaseException:
    """Report the failure that tells the caller the most."""
    real = [e for e in errors if not isinstance(e, MuseCancelledError)] or errors
    for kind in (MuseModelRefusalError, MuseQuotaExhaustedError, MuseServiceBusyError):
        for exc in real:
            if isinstance(exc, kind):
                return exc
    return real[0]


def _run_generation_hedged(prompt, kind, timeout, on_progress, reference_image, reference_images,
                           on_acquired, on_account, on_queue, on_error, queued, queue_timeout):
    """Run one video on two accounts at once; the first delivered video wins.

    The caller already holds two GEN_LOCK slots; each branch releases one.
    """
    results: "queue.Queue[tuple[int, bool, Any]]" = queue.Queue()
    stops = [threading.Event(), threading.Event()]
    once = threading.Lock()
    acquired_sent = [False]
    best_progress = [0]

    def acquired_once():
        with once:
            if acquired_sent[0]:
                return
            acquired_sent[0] = True
        _generation_callback(on_acquired)

    def progress_max(value):
        with once:
            if value <= best_progress[0]:
                return
            best_progress[0] = value
        _generation_callback(on_progress, value)

    def branch(index: int):
        try:
            res = _run_generation_locked(
                prompt, kind, timeout, None, progress_max, reference_image, reference_images,
                on_acquired=acquired_once, on_account=on_account,
                on_queue=on_queue if index == 0 else None,
                on_error=on_error, queued=queued if index == 0 else 0.0,
                queue_timeout=queue_timeout if index == 0 else VIDEO_HEDGE_LEASE_TIMEOUT,
                stop_event=stops[index])
            results.put((index, True, res))
        except BaseException as exc:  # noqa: BLE001 - reported to the waiting caller
            results.put((index, False, exc))
        finally:
            GEN_LOCK.release()

    log.warning("[Parallel generation] muse.ai was overloaded in the last %.0f minutes; generating this video on 2 accounts, first output wins",
                VIDEO_HEDGE_WINDOW / 60)
    for index in range(2):
        threading.Thread(target=branch, args=(index,), daemon=True,
                         name=f"muse-hedge-{index}").start()
    errors: list[BaseException] = []
    for _ in range(2):
        index, ok, value = results.get()
        if ok:
            stops[1 - index].set()
            log.info("[Parallel generation] run %d finished first (account %s), cancelled the other", index + 1, value[1])
            return value
        errors.append(value)
    raise _hedge_error(errors)


def _run_generation_locked(prompt: str, kind: str, timeout: int,
                    account_id: str | None = None, on_progress=None,
                    reference_image: str | None = None,
                    reference_images: list[str] | None = None,
                    deadline=None, on_acquired=None, on_account=None,
                    on_queue=None, on_error=None, queued=0.0, queue_timeout=None,
                    stop_event: threading.Event | None = None) -> tuple[dict, str | None]:
    def cancelled() -> bool:
        return stop_event is not None and stop_event.is_set()

    if queue_timeout is None:
        queue_timeout = QUEUE_POLICY.settings()["queue_timeout"]

    def lease(**kwargs):
        nonlocal queued, deadline
        remaining = max(0.001, queue_timeout - queued) if queue_timeout else None
        t0 = time.monotonic()
        try:
            return ACCOUNT_POOL.acquire(timeout=remaining, **kwargs)
        finally:
            waited = time.monotonic() - t0
            queued += waited
            # Retry account waits also use the queue budget, never the generation budget.
            if deadline is not None:
                deadline += waited
            _generation_callback(on_queue, queued)

    tried_ids: set[str] = set()
    cur_acc = lease(account_id=account_id, preferred_id=None, rotate=True, kind=kind)
    if deadline is None:
        deadline = time.monotonic() + max(1, timeout)
    last_exc = None
    try:
        if on_acquired:
            on_acquired()
        # Two attempts for ordinary failures; quota exhaustion gets up to QUOTA_RETRIES
        # instant failovers onto fresh accounts; global 503 gets BUSY_RETRIES after a pause.
        attempt_limit, busy_used, quota_used, attempt, first_busy = 2, 0, 0, -1, None
        while True:
            attempt += 1
            busy = isinstance(last_exc, MuseServiceBusyError)
            quota_hit = isinstance(last_exc, MuseQuotaExhaustedError)
            region_hit = _is_region_error(last_exc)
            if busy:
                first_busy = first_busy or last_exc
            if busy and busy_used < BUSY_RETRIES:
                busy_used += 1
                attempt_limit += 1
            if (quota_hit or region_hit) and not account_id and quota_used < QUOTA_RETRIES:
                quota_used += 1
                attempt_limit += 1
            if attempt >= attempt_limit:
                break
            if cancelled():
                raise MuseCancelledError("Cancelled because parallel attempt finished first")
            # Preserve the original failure, including a refusal at the deadline boundary.
            # In pool mode, rotate away from a region/IP-blocked account so another clean proxy can succeed.
            if (
                (isinstance(last_exc, MuseModelRefusalError) and not (region_hit and not account_id))
                or time.monotonic() >= deadline
            ):
                if last_exc is not None:
                    break
                raise MuseGenerationError("Generation time limit reached")
            if quota_hit and deadline - time.monotonic() < 60:
                break
            if busy:
                if deadline - time.monotonic() < BUSY_RETRY_DELAY + BUSY_RETRY_MIN_REMAINING:
                    break
                log.warning("Muse media service temporarily unavailable, waiting %.0f seconds before retry #%d", BUSY_RETRY_DELAY, attempt + 1)
                if stop_event is not None:
                    if stop_event.wait(BUSY_RETRY_DELAY):
                        raise MuseCancelledError("Cancelled because parallel attempt finished first")
                else:
                    time.sleep(BUSY_RETRY_DELAY)
            if attempt > 0:
                old_acc = cur_acc
                old_id = old_acc["id"] if old_acc else None
                if old_id:
                    if not busy:
                        tried_ids.add(old_id)
                    _release_and_reconcile_account(old_acc)
                cur_acc = None
                try:
                    alt = lease(rotate=True, force_rotate=True, kind=kind,
                                extra_exclude=None if busy else tried_ids)
                except (MuseAuthError, MuseGenerationError) as lease_err:
                    raise (lease_err if isinstance(lease_err, MuseQuotaExhaustedError) else last_exc)
                cur_acc = alt
                if not alt or (old_id and alt["id"] == old_id and not busy):
                    break
                if quota_hit:
                    log.info("[Quota account switch] account %s is cooling down, continuing on new account %s", old_id, cur_acc["id"])
            _generation_callback(on_account, cur_acc["id"], attempt + 1)
            try:
                _bind_account_proxy(cur_acc)
                refreshed = _renew_and_persist(cur_acc["id"], wake_vm=True, force=(attempt > 0))
                if refreshed:
                    cur_acc = refreshed
                if getattr(CFG, "transport", "auto") == "browser":
                    engine.start()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise MuseGenerationError("Preparation timed out before sending prompt")
                refs = list(reference_images or [])
                engine_kwargs = {}
                if len(refs) == 1 and not reference_image:
                    reference_image = refs[0]
                elif len(refs) > 1:
                    engine_kwargs["reference_images"] = refs
                if stop_event is not None:
                    engine_kwargs["stop_event"] = stop_event
                res = engine.generate(cur_acc["cookies"], prompt, expect=kind,
                                      timeout=remaining, expires=cur_acc.get("cookies_exp"),
                                      account_id=cur_acc["id"], on_progress=on_progress,
                                      reference_image=reference_image, **engine_kwargs)
                store.mark(cur_acc["id"], True, "")
                if kind == "video":
                    store.record_video_success(cur_acc["id"])
                _sync_cookies(cur_acc["id"])
                _schedule_quota_refresh(cur_acc["id"], min_interval=60.0 if kind == "video" else 180.0)
                return res, cur_acc["id"]
            except Exception as exc:  # noqa: BLE001 - dispatched below
                if cancelled():
                    raise MuseCancelledError("Cancelled because parallel attempt finished first") from exc
                if isinstance(exc, MuseServiceBusyError):
                    _note_overload()
                last_exc = _record_generation_failure(cur_acc, exc, kind=kind)
            if on_error:
                on_error(str(last_exc))
        # A retry that only ran out of time says less than the outage that caused it.
        if first_busy is not None and not isinstance(last_exc, (MuseServiceBusyError, MuseModelRefusalError,
                                                                 MuseAuthError)):
            raise first_busy
        raise last_exc
    finally:
        if cur_acc:
            _release_and_reconcile_account(cur_acc)
        engine.close_current_page()
        if hasattr(engine, "stop_if_idle"):
            engine.stop_if_idle()
        _clear_account_proxy()
        _trim_memory()


def _is_region_error(exc: Exception | None) -> bool:
    return isinstance(exc, MuseGenerationError) and "region or ip" in str(exc).lower()


def _record_generation_failure(cur_acc: dict, exc: Exception, kind: str = "video") -> Exception:
    """Book one failed attempt against its account and return the error to keep."""
    if isinstance(exc, MuseAuthError):
        store.mark(cur_acc["id"], False, str(exc))
        engine.close_current_page()
        return exc
    if isinstance(exc, MuseProxyError):
        store.touch_keepalive(cur_acc["id"], None, f"Proxy error: {str(exc)[:160]}")
        engine.close_current_page()
        return exc
    if isinstance(exc, MuseQuotaExhaustedError):
        if kind == "video":
            until = store.mark_video_cooldown(cur_acc["id"], str(exc), mode="quota")
            log.warning("[Quota cooldown] account %s hit the 24h video quota, cooling down until %s",
                        cur_acc["id"], time.strftime("%H:%M", time.localtime(until)))
        else:
            clean_err = engine._clean_model_text(str(exc), 160)
            store.mark(cur_acc["id"], True, f"Quota limited: {clean_err}")
        _schedule_quota_refresh(cur_acc["id"], min_interval=0.0)
        try:
            engine.reset_thread()
        except Exception:
            pass
        return exc
    if isinstance(exc, MuseGenerationError):
        clean_err = engine._clean_model_text(str(exc), 180)
        clean_low = clean_err.lower()
        is_gen_timeout = (
            "\u7b49\u5f85\u751f\u6210\u8d85\u65f6" in clean_err
            or "generation timed out" in clean_low
            or "no output media" in clean_low
        )
        if _is_region_error(exc):
            if kind == "video":
                until = store.mark_video_cooldown(cur_acc["id"], clean_err, mode="region")
                log.warning("Region block on account %s, cooled down until %s",
                            cur_acc["id"], time.strftime("%H:%M", time.localtime(until)))
            else:
                store.mark(cur_acc["id"], True, clean_err)
            _record_proxy_region_strike(cur_acc)
        elif kind == "video" and is_gen_timeout:
            v_cnt = len(store._prune_video_ts(cur_acc))
            if v_cnt >= store.VIDEO_TIMEOUT_HIGH_USAGE or not _overload_recent():
                until = store.mark_video_cooldown(cur_acc["id"], clean_err, mode="timeout")
                log.warning("[Timeout cooldown] account %s video generation timed out, cooling down until %s",
                            cur_acc["id"], time.strftime("%H:%M", time.localtime(until)))
            else:
                store.mark(cur_acc["id"], True, f"Timed out during overload: {clean_err}")
        else:
            clean_prefix = (
                "Muse ",
                "Region or IP",
                "Prompt rejected",
                "7-day ",
                "24h ",
                "Video quota",
                "Generation timed out",
            )
            store.mark(cur_acc["id"], True, clean_err if clean_err.startswith(clean_prefix) else f"Task error: {clean_err}")
        try:
            engine.reset_thread()
        except Exception:
            pass
        return exc
    engine.close_current_page()
    return MuseGenerationError(f"Generation failed: {exc}")


# ------------------------- Basic endpoints -------------------------
@app.get("/healthz")
def healthz():
    return {"status": "ok", "time": int(time.time())}


@app.get("/readyz")
def readyz():
    with ACCOUNT_POOL.cond:
        busy = set(ACCOUNT_POOL.busy_accounts)
    counts = store.ready_counts(busy)
    rh = rust_bridge.health(CFG, timeout=0.3)
    queued_image = 0
    queued_video = 0
    for t in store.snapshot_tasks():
        if t.get("source") == "flow":
            continue
        if t.get("status") == "queued":
            if t.get("kind") == "video":
                queued_video += 1
            else:
                queued_image += 1
    queued_tasks = queued_image + queued_video
    idle_image = max(0, counts["idle_image"] - queued_image)
    idle_video = max(0, counts["idle_video"] - queued_video)
    return {"status": "ready" if counts["enabled"] else "no_account",
            "accounts": counts["enabled"],
            "busy_accounts": len(busy),
            "queued_tasks": queued_tasks,
            "idle_image_accounts": idle_image,
            "idle_video_accounts": idle_video,
            "transport": getattr(CFG, "transport", "auto"),
            "noise_available": NOISE_AVAILABLE,
            "rust_worker": bool(rh),
            "rust_active_tasks": (rh or {}).get("active_tasks", 0),
            "warm_noise_conns": (rh or {}).get("warm_noise_conns", 0) + warm_pool_count(),
            "browser_running": bool(engine.proc and engine.proc.poll() is None)}


@app.get("/v1/models")
def models(_=Depends(auth)):
    try:
        flow = {"profiles": _flow_selected()}
    except HTTPException as exc:
        flow = {"profiles": [], "profiles_error": exc.detail}
    return {"object": "list", "data": [{**m, **flow} if "profiles" in m else m for m in MODELS]}


# ------------------------- Image generation -------------------------
def _resolve_image_output(req: ImageRequest) -> tuple[str | None, int, str | None]:
    try:
        return resolve_image_output_options(req.output_format, req.output_compression, req.background)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _image_response(req: ImageRequest, res: dict) -> dict:
    item = {"revised_prompt": req.prompt, "url": media_url(res["filename"]),
            "size": req.size or "auto", "kind": res["kind"], "bytes": res["size"],
            "output_format": res.get("output_format") or detect_format_from_name(res["filename"])}
    if res.get("profile"):
        item["profile"] = res["profile"]
    if req.response_format == "b64_json":
        fpath = res.get("path") or os.path.join(CFG.media_dir, res["filename"])
        if not os.path.isfile(fpath):
            raise HTTPException(410, "Media file expired or not found")
        with open(fpath, "rb") as f:
            item["b64_json"] = base64.b64encode(f.read()).decode()
        item.pop("url", None)
    return {"created": int(time.time()), "data": [item]}


def _generic_upload_mime(mime: str) -> bool:
    """Generic types common in multipart uploads (left to header detection) and aliases."""
    return mime in ("application/octet-stream", "binary/octet-stream") or mime in (
        "image/jpg", "audio/mp3", "audio/x-wav", "audio/wave", "audio/x-m4a",
        "audio/m4a", "audio/x-flac", "audio/x-aac", "video/x-m4v")


def _prepare_reference_images(images: list[str]) -> list[str]:
    """Validate and snapshot all sources before a task is accepted."""
    prepared = []
    total_bytes = 0
    for index, image in enumerate(images):
        try:
            b64, mime = engine._normalize_image(image)
            data = base64.b64decode(b64, validate=True)
        except (RefImageSafetyError, MuseGenerationError, binascii.Error, ValueError) as exc:
            raise HTTPException(400, f"images[{index}]: {exc}") from exc
        total_bytes += len(data)
        if total_bytes > MAX_REFERENCE_TOTAL_BYTES:
            raise HTTPException(
                400, f"Total reference size exceeds {MAX_REFERENCE_TOTAL_BYTES // (1024 * 1024)} MiB limit")
        prepared.append(f"data:{mime};base64,{b64}")
    return prepared


def _queue_image(req: ImageRequest, prompt: str, reference_images: list[str],
                 idempotency_key: str | None = None, profile: str | None = None):
    """Opt-in polling avoids reverse-proxy timeouts; no generation is repeated by polling.

    For flow-image the caller has already checked the references and the profile (None = Auto)."""
    flow = resolve_model(req.model) == "flow-image"
    out_fmt, out_comp, bg = _resolve_image_output(req)
    if idempotency_key and len(idempotency_key) > 256:
        raise HTTPException(400, "Idempotency-Key too long")
    key_hash = hashlib.sha256(idempotency_key.encode()).hexdigest() if idempotency_key else None
    request_hash = hashlib.sha256(json.dumps(
        {"request": req.model_dump(by_alias=True, exclude={"profile"}), "references": reference_images,
         **({"profile": profile} if flow else {})},
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with IMAGE_TASK_LOCK:
        tasks = store.snapshot_tasks()
        if key_hash:
            for existing in tasks:
                if existing.get("image_request_key") == key_hash:
                    if existing.get("image_request_hash") != request_hash:
                        raise HTTPException(409, "Idempotency-Key reused with different request")
                    return JSONResponse(status_code=202, content={
                        "id": existing["id"], "task_id": existing["id"],
                        "object": "image.task", "status": existing["status"],
                        "progress": existing.get("progress", 0),
                        "created_at": existing["created_at"]})
        # shortcut: one Chromium worker, cap admission at max_concurrency, add a broker if batches exceed pool size
        # Muse and Flow are capped apart: the Flow bridge has its own queue (videos included).
        unfinished = [t for t in tasks if t.get("status") in ("queued", "processing")]
        if flow:
            full = sum(t.get("source") == "flow" for t in unfinished) >= FLOW_MAX_UNFINISHED_TASKS
        else:
            full = sum(t.get("kind") == "image" and t.get("source") != "flow"
                       for t in unfinished) >= CFG.max_concurrency
        if full:
            raise HTTPException(429, "Image queue is full; retry later")
        task = store.create_task("image", req.prompt)
        tid = task["id"]
        store.update_task(tid, api_prompt=prompt, size=req.size,
                          model=resolve_model(req.model), source="flow" if flow else "muse",
                          **({"profile": profile} if profile else {}),
                          response_format=req.response_format, output_format=out_fmt,
                          progress=0, queue_elapsed=0.0,
                          image_request_key=key_hash, image_request_hash=request_hash)

    def worker():
        timing = TaskTiming(store, tid)
        if flow:
            with contextlib.suppress(Exception):  # already recorded on the task
                _run_flow_image(req, tid, timing, req.timeout or CFG.image_timeout,
                                profile, reference_images, bg, out_fmt, out_comp,
                                queue_timeout=FLOW_ASYNC_QUEUE_TIMEOUT)
            return
        def _on_acquired():
            timing.acquired()
            store.update_task(tid, progress=5)
        try:
            res, acc_id = _run_generation(
                prompt, "image", req.timeout or CFG.image_timeout,
                reference_images=reference_images,
                on_progress=lambda p: store.update_task(tid, progress=p),
                on_acquired=_on_acquired, on_account=timing.account,
                on_queue=timing.queued, on_error=timing.error)
            res = convert_image_result(res, out_fmt, out_comp)
            # Store only media metadata, not large base64 payloads or reference credentials.
            store.update_task(tid, status="completed", progress=100, account=acc_id,
                              **timing.finish(),
                              url=media_url(res["filename"]),
                              result={**{k: res[k] for k in ("filename", "size", "kind", "output_format")},
                                      "url": media_url(res["filename"])})
        except Exception as exc:  # noqa: BLE001
            store.update_task(tid, status="failed", error=str(exc),
                              **timing.finish())

    _spawn_task_thread(worker)
    return JSONResponse(status_code=202, content={
        "id": tid, "task_id": tid, "object": "image.task", "status": "queued",
        "progress": 0, "created_at": task["created_at"]})


@app.post("/v1/images/tasks")
def create_image_task(req: ImageRequest,
                      idempotency_key: str | None = Header(default=None), _=Depends(auth)):
    if resolve_model(req.model) == "flow-image":
        _check_flow_prompt(req.prompt)
        _resolve_image_output(req)
        refs = _prepare_flow_reference_images(_image_references(req))
        return _queue_image(req, req.prompt, refs, idempotency_key, profile=_flow_profile(req.profile))
    refs = _prepare_reference_images(_image_references(req))
    return _queue_image(req, build_image_prompt(req, _reference_kinds(refs)), refs, idempotency_key)


@app.get("/v1/images/tasks/{task_id}")
def get_image_task(task_id: str, _=Depends(auth)):
    task = store.get_task(task_id)
    if not task or task.get("kind") != "image":
        raise HTTPException(404, "Image task not found")
    out = dict(task)
    if out.get("source") == "flow" and out.get("status") in ("queued", "processing"):
        # Only the bridge knows whether the job is still waiting or already running.
        jobs = _flow_status_shared().get("jobs_by_task_id")
        if isinstance(jobs, dict):
            out = _enrich_task_live(out, jobs)
            if out["status"] == "processing":
                store.mark_processing(task_id)  # the job leaves the bridge's list before the task ends
    if out.get("status") == "completed":
        req = ImageRequest(prompt=out["prompt"], size=out.get("size"),
                           response_format=out.get("response_format") or "url")
        profile = out.get("profile")
        out.update(_image_response(req, {**out["result"], **({"profile": profile} if profile else {})}))
    return out


@app.get("/v1/images/tasks/{task_id}/content")
@app.head("/v1/images/tasks/{task_id}/content")
def get_image_task_content(task_id: str, _=Depends(auth)):
    task = store.get_task(task_id)
    if not task or task.get("kind") != "image":
        raise HTTPException(404, "Image task not found")
    result = task.get("result") if isinstance(task.get("result"), dict) else {}
    url = task.get("url") or result.get("url") or ""
    name = os.path.basename(str(result.get("filename") or str(url).split("?", 1)[0] or ""))
    if not name:
        raise HTTPException(404, "Image file is not available for this task yet")
    path = os.path.join(CFG.media_dir, name)
    if not os.path.isfile(path):
        raise HTTPException(404, "File not found")
    mime = mimetypes.guess_type(path)[0] or "image/webp"
    return FileResponse(path, media_type=mime, filename=name,
                        headers={"Cache-Control": "private, no-store"})


def _flow_ratio(req: ImageRequest) -> str:
    ar = (req.aspect_ratio or "").strip().lower()
    sz = (req.size or "").strip().lower()
    for ratio, keys in (("9:16", ("9:16", "9/16", "portrait", "\u7ad6\u5c4f", "720x1280", "1080x1920")),
                        ("16:9", ("16:9", "16/9", "landscape", "\u6a2a\u5c4f", "1280x720", "1920x1080")),
                        ("1:1", ("1:1", "square", "\u6b63\u65b9\u5f62", "1024x1024")),
                        ("4:3", ("4:3", "4/3")),
                        ("3:4", ("3:4", "3/4"))):
        if any(k in ar or k in sz for k in keys):
            return ratio
    return "16:9"


def _flow_video_options(req: VideoRequest) -> dict:
    """Duration, ratio and resolution for flow-video; anything unsupported is a 400."""
    duration = 5 if req.duration is None else req.duration
    if not 3 <= duration <= 10:
        raise HTTPException(400, "duration must be an integer from 3 to 10")
    size, ratio, resolution = (
        "" if (v := (value or "").strip().lower()) == "auto" else v
        for value in (req.size, req.aspect_ratio, req.resolution))
    sizes = {"": (None, None), "16:9": ("16:9", None), "9:16": ("9:16", None),
             "360p": (None, "360p"), "720p": (None, "720p"),
             "1280x720": ("16:9", "720p"), "720x1280": ("9:16", "720p"),
             "640x360": ("16:9", "360p"), "360x640": ("9:16", "360p")}
    if size not in sizes:
        raise HTTPException(400, f"unsupported size for flow-video: {req.size}")
    if ratio not in ("", "16:9", "9:16"):
        raise HTTPException(400, "aspect_ratio must be 16:9 or 9:16")
    if resolution not in ("", "360p", "720p"):
        raise HTTPException(400, "resolution must be 360p or 720p")
    return {"duration": duration, "ratio": ratio or sizes[size][0] or "16:9",
            "resolution": resolution or sizes[size][1] or "720p"}


def _flow_video_mode(value: str | None, references: list[str]) -> str | None:
    """"edit", "extend" or None (the prompt decides); the first two need exactly one reference video."""
    text = (value or "").strip().lower()
    if text in ("", "auto"):
        return None
    mode = "edit" if text in VIDEO_EDIT_MODES else "extend" if text in VIDEO_EXTEND_MODES else None
    if not mode:
        raise HTTPException(400, f"unsupported video_mode for flow-video: {value}")
    if _reference_kinds(references).count("video") != 1:
        raise HTTPException(400, f"video_mode {mode} needs exactly one reference video")
    return mode


def _flow_settings() -> dict[str, bool]:
    try:
        with open(FLOW_SETTINGS_FILE, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = None
    if not isinstance(saved, dict):
        saved = {}
    return {key: saved.get(key) is True for key in ("remove_logo", "accept_terms")}


def _flow_profiles() -> list[dict]:
    """Live ego-browser profiles with their selection, as the bridge sees them now (none is opened)."""
    token = os.environ.get("FLOW_BRIDGE_TOKEN", "").strip()
    hint = "start tools/flow_bridge.py on the host and set FLOW_BRIDGE_TOKEN"
    if not token:
        raise HTTPException(503, f"Flow bridge token is missing: {hint}")
    url = os.environ.get("FLOW_BRIDGE_URL") or "http://host.docker.internal:18701/generate"
    request = urllib.request.Request(url.rsplit("/", 1)[0] + "/profiles",
                                     headers={"Authorization": f"Bearer {token}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
    try:
        with opener.open(request, timeout=30) as resp:
            return json.load(resp)["profiles"]
    except urllib.error.HTTPError as exc:
        try:
            detail = str(json.load(exc)["error"])
        except (ValueError, KeyError, TypeError):
            detail = f"HTTP {exc.code}"
        raise HTTPException(503, f"Flow bridge could not list profiles: {detail}") from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, f"Flow bridge unreachable: {hint} ({exc})") from exc


def _flow_selected() -> list[str]:
    return [p["name"] for p in _flow_profiles() if p["selected"] and not p["missing"]]


def _flow_profile(value: str | None) -> str | None:
    """None means Auto: the bridge picks."""
    selected = _flow_selected()
    if not selected:
        raise HTTPException(400, "no Flow profile is selected: tick at least one in the admin UI under Flow accounts")
    if value in (None, "", "auto"):
        return None
    if value not in selected:
        raise HTTPException(400, "profile must be auto or one of " + ", ".join(selected))
    return value


FLOW_MAX_PROMPT = 15000  # same as MAX_PROMPT in tools/flow_bridge.py


def _check_flow_prompt(prompt: str) -> None:
    if len(prompt) > FLOW_MAX_PROMPT:
        raise HTTPException(400, f"Google Flow prompts are limited to {FLOW_MAX_PROMPT} characters")


FLOW_MAX_REFERENCE_IMAGES = 4
FLOW_MAX_REFERENCE_IMAGE_BYTES = 40 * 1024 * 1024
FLOW_MAX_REFERENCE_TOTAL_BYTES = 100 * 1024 * 1024


def _prepare_flow_reference_images(images: list[str]) -> list[str]:
    """Validate reference media for Google Flow: images & videos, max 4, size capped, SSRF-safe."""
    if not images:
        return []
    if len(images) > FLOW_MAX_REFERENCE_IMAGES:
        raise HTTPException(
            400, f"Google Flow supports at most {FLOW_MAX_REFERENCE_IMAGES} reference files (got {len(images)})")
    prepared = _prepare_reference_images(images)
    kinds = _reference_kinds(prepared)
    unsupported = sorted({k for k in kinds if k not in ("image", "video")})
    if unsupported:
        raise HTTPException(
            400, f"Google Flow only supports image and video references (got {', '.join(unsupported)})")
    mib = 1024 * 1024
    total_bytes = 0
    for idx, data_url in enumerate(prepared):
        _, _, b64 = data_url.partition(";base64,")
        raw_len = len(base64.b64decode(b64, validate=True))
        if raw_len > FLOW_MAX_REFERENCE_IMAGE_BYTES:
            raise HTTPException(
                400, f"images[{idx}] exceeds Google Flow's {FLOW_MAX_REFERENCE_IMAGE_BYTES // mib} MiB limit")
        total_bytes += raw_len
        if total_bytes > FLOW_MAX_REFERENCE_TOTAL_BYTES:
            raise HTTPException(
                400, f"Total reference media size exceeds Google Flow's {FLOW_MAX_REFERENCE_TOTAL_BYTES // mib} MiB limit")
    return prepared


FLOW_MAX_UNFINISHED_TASKS = 128  # the bridge's default queue (FLOW_MAX_QUEUE)
_FLOW_EXECUTOR = ThreadPoolExecutor(max_workers=128, thread_name_prefix="flow-bridge")


async def _run_flow_thread(fn, /, *args, **kwargs):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_FLOW_EXECUTOR, lambda: fn(*args, **kwargs))


def _flow_bridge_status() -> dict:
    """Fetch live queue + TaskSpace snapshot from tools/flow_bridge.py (never raises)."""
    token = os.environ.get("FLOW_BRIDGE_TOKEN", "").strip()
    if not token:
        return {"available": False, "error": "FLOW_BRIDGE_TOKEN missing"}
    url = (os.environ.get("FLOW_BRIDGE_URL") or "http://host.docker.internal:18701/generate").rsplit("/", 1)[0] + "/status"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=2.0) as resp:
            data = json.load(resp)
        return {"available": True, **data}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": str(exc)}


_FLOW_STATUS_LOCK = threading.Lock()
_flow_status_cache: tuple[float, dict] = (float("-inf"), {})
FLOW_ASYNC_QUEUE_TIMEOUT = 3600  # up to FLOW_MAX_UNFINISHED_TASKS wait for a few bridge slots
FLOW_BRIDGE_QUEUE_TIMEOUT = 900  # the bridge's default when a job sends no queue_timeout


def _flow_status_shared() -> dict:
    """One _flow_bridge_status() per second, shared by all image task polls."""
    global _flow_status_cache
    with _FLOW_STATUS_LOCK:
        at, status = _flow_status_cache
        if time.monotonic() - at >= 1.0:
            status = _flow_bridge_status()
            _flow_status_cache = (time.monotonic(), status)
        return status


def _flow_generate(prompt: str, ratio: str, timeout: int, kind: str = "image",
                   profile: str | None = None, images: list[str] | None = None,
                   background: str | None = None, task_id: str | None = None,
                   queue_timeout: int | None = None, **video) -> dict:
    """One image or video from the host's Flow bridge, saved like any other media file."""
    token = os.environ.get("FLOW_BRIDGE_TOKEN", "").strip()
    hint = "start tools/flow_bridge.py on the host and set FLOW_BRIDGE_TOKEN"
    if not token:
        raise HTTPException(503, f"Flow bridge token is missing: {hint}")
    payload_body = {
        "prompt": prompt, "ratio": ratio, "timeout": timeout, "kind": kind, **video,
        **({"profile": profile} if profile else {}),
        **({"images": images} if images else {}),
        **({"background": background} if background else {}),
        **({"task_id": task_id} if task_id else {}),
        **({"queue_timeout": queue_timeout} if queue_timeout else {}),
    }
    request = urllib.request.Request(
        os.environ.get("FLOW_BRIDGE_URL") or "http://host.docker.internal:18701/generate",
        data=json.dumps(payload_body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
    try:
        # The bridge's queue budget, one generation, and a margin for browser startup.
        budget = max(timeout, queue_timeout or FLOW_BRIDGE_QUEUE_TIMEOUT)
        with opener.open(request, timeout=budget + max(timeout, 30) + 60) as resp:
            payload = json.load(resp)
        data = base64.b64decode(payload["b64"], validate=True)
        ext = ({"video/mp4": ".mp4"} if kind == "video" else
               {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"})[payload["mime"]]
    except urllib.error.HTTPError as exc:
        used = profile
        try:
            body = json.load(exc)
            used = body.get("profile") or profile
            detail = str(body["error"])
        except (ValueError, KeyError, TypeError, AttributeError):
            detail = f"HTTP {exc.code}"
        if exc.code == 401:
            detail = f"token rejected: {hint}"
        status = exc.code if exc.code in (400, 402, 429, 503, 504) else 502
        error = HTTPException(status, f"Flow bridge: {detail}")
        error.profile = used
        raise error from exc
    except urllib.error.URLError as exc:
        raise HTTPException(503, f"Flow bridge unreachable: {hint} ({exc.reason})") from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, f"Flow bridge failed or returned a bad response: {exc}") from exc
    name = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join(CFG.media_dir, name)
    with open(path, "wb") as f:
        f.write(data)
    data_size = len(data)
    try:
        if _flow_settings()["remove_logo"] and remove_gemini_logo_file(path, kind=kind):
            data_size = os.path.getsize(path)
    except Exception as exc:  # noqa: BLE001 - logo cleanup is best effort, never fail generation
        log.warning("Flow Gemini logo removal skipped for %s (%s): %s", name, kind, exc)
    return {"path": path, "filename": name, "size": data_size, "kind": kind,
            "profile": payload.get("profile")}


def _complete_image_task(tid: str, timing: TaskTiming, res: dict, *,
                         account: str | None = None, profile: str | None = None) -> None:
    url = media_url(res["filename"])
    store.update_task(
        tid,
        status="completed",
        progress=100,
        account=account,
        **({"profile": profile} if profile else {}),
        **timing.finish(),
        url=url,
        result={
            "url": url,
            "filename": res["filename"],
            "bytes": res["size"],
            "size": res["size"],
            "kind": res.get("kind") or "image",
            "output_format": res.get("output_format"),
        },
    )


def _fail_image_task(tid: str, timing: TaskTiming, exc: Exception, *,
                     profile: str | None = None) -> None:
    used_profile = getattr(exc, "profile", None) or profile
    store.update_task(
        tid,
        status="failed",
        **({"profile": used_profile} if used_profile else {}),
        **timing.finish(),
        error=str(getattr(exc, "detail", None) or exc),
    )


def _run_flow_image(req: ImageRequest, tid: str, timing: TaskTiming, timeout: int, profile: str | None,
                    images: list[str], background: str | None, out_fmt: str | None, out_comp: int,
                    queue_timeout: int | None = None) -> dict:
    """Generate one flow-image and record the outcome on its task (synchronous and async paths)."""
    try:
        res = _flow_generate(req.prompt, _flow_ratio(req), timeout,
                             profile=profile, images=images, background=background, task_id=tid,
                             **({"queue_timeout": queue_timeout} if queue_timeout else {}))
        store.mark_processing(tid)
        timing.started = True
        res = convert_image_result(res, out_fmt, out_comp)
        _complete_image_task(tid, timing, res, profile=res.get("profile") or profile)
    except Exception as exc:
        _fail_image_task(tid, timing, exc, profile=profile)
        raise
    return res


@app.post("/v1/images/generations")
async def images_generations(req: ImageRequest, _=Depends(auth)):
    out_fmt, out_comp, bg = _resolve_image_output(req)
    resolved_model = resolve_model(req.model)
    if resolved_model == "flow-image":
        _check_flow_prompt(req.prompt)
        raw_refs = _image_references(req)
        ref_images = await _run_flow_thread(_prepare_flow_reference_images, raw_refs) if raw_refs else []
        profile = await _run_flow_thread(_flow_profile, req.profile)
        if req.async_:
            return _queue_image(req, req.prompt, ref_images, profile=profile)
        task = store.create_task("image", req.prompt)
        tid = task["id"]
        store.update_task(tid, model=resolved_model, source="flow",
                          endpoint="/v1/images/generations",
                          **({"profile": profile} if profile else {}),
                          progress=10, queue_elapsed=0.0)
        timing = TaskTiming(store, tid)
        res = await _run_flow_thread(
            _run_flow_image, req, tid, timing, req.timeout or CFG.image_timeout,
            profile, ref_images, bg, out_fmt, out_comp)
        return _image_response(req, res)
    ref_images = await asyncio.to_thread(
        _prepare_reference_images, _image_references(req))

    prompt = build_image_prompt(req, _reference_kinds(ref_images))
    timeout = req.timeout or CFG.image_timeout
    if req.async_:
        return _queue_image(req, prompt, ref_images)
    task = store.create_task("image", req.prompt)
    tid = task["id"]
    store.update_task(tid, model=resolved_model, source="muse",
                      endpoint="/v1/images/generations",
                      progress=5, queue_elapsed=0.0)
    timing = TaskTiming(store, tid)
    try:
        res, acc_id = await asyncio.to_thread(
            _run_generation, prompt, "image", timeout, reference_images=ref_images,
            on_acquired=timing.acquired, on_account=timing.account,
            on_queue=timing.queued, on_error=timing.error)
        res = await asyncio.to_thread(convert_image_result, res, out_fmt, out_comp)
        _complete_image_task(tid, timing, res, account=acc_id)
    except MuseAuthError as exc:
        _fail_image_task(tid, timing, exc)
        raise HTTPException(401, str(exc)) from exc
    except MuseGenerationError as exc:
        _fail_image_task(tid, timing, exc)
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:
        _fail_image_task(tid, timing, exc)
        raise
    return _image_response(req, res)


@app.post("/v1/images/edits")
async def images_edits(request: Request, _=Depends(auth)):
    """OpenAI-compatible image-to-image / image edit endpoint, accepts multipart/form-data and application/json."""
    content_type = request.headers.get("content-type", "").lower()
    prompt = ""
    model = "muse-image"
    size = None
    aspect_ratio = None
    response_format = "url"
    output_format = None
    output_compression = None
    background = None
    timeout = None
    profile = None
    ref_image_data: list[str] = []
    async_mode = False

    if "multipart/form-data" in content_type:
        form = await request.form(
            max_files=MAX_REFERENCE_IMAGES, max_fields=20)
        async_mode = form.get("async", False)
        prompt = form.get("prompt") or ""
        model = form.get("model") or "muse-image"
        size = form.get("size")
        aspect_ratio = form.get("aspect_ratio")
        response_format = form.get("response_format") or "url"
        output_format = form.get("output_format")
        background = form.get("background")
        comp_val = form.get("output_compression")
        if comp_val not in (None, ""):
            try:
                output_compression = int(comp_val)
            except ValueError:
                raise HTTPException(400, "output_compression must be an integer from 1 to 100")
        profile = form.get("profile")
        timeout_val = form.get("timeout")
        if timeout_val:
            try:
                timeout = int(timeout_val)
            except ValueError:
                pass
        # image may repeat; video / audio / file may repeat too and follow image in field order
        img_fields = [(name, value) for name in ("image", "image[]", "video", "audio", "file")
                      for value in form.getlist(name)]
        if len(img_fields) > MAX_REFERENCE_IMAGES:
            raise HTTPException(400, f"Maximum {MAX_REFERENCE_IMAGES} reference files allowed (got {len(img_fields)})")
        total_upload_bytes = 0
        mib = 1024 * 1024
        for index, (name, img_field) in enumerate(img_fields):
            if img_field and hasattr(img_field, "read"):
                ref_mime = (getattr(img_field, "content_type", "") or "").split(";", 1)[0].strip().lower()
                if ref_mime and ref_mime not in REFERENCE_MIME_EXT and not _generic_upload_mime(ref_mime):
                    raise HTTPException(400, f"{name}[{index}] unsupported file type ({ref_mime})")
                content = await img_field.read(MAX_REFERENCE_IMAGE_BYTES + 1)
                if len(content) > MAX_REFERENCE_IMAGE_BYTES:
                    raise HTTPException(400, f"{name}[{index}] exceeds {MAX_REFERENCE_IMAGE_BYTES // mib} MiB limit")
                total_upload_bytes += len(content)
                if total_upload_bytes > MAX_REFERENCE_TOTAL_BYTES:
                    raise HTTPException(400, f"Total reference size exceeds {MAX_REFERENCE_TOTAL_BYTES // mib} MiB limit")
                ref_mime = ref_mime or "application/octet-stream"
                ref_image_data.append(
                    f"data:{ref_mime};base64,{base64.b64encode(content).decode('ascii')}")
            elif isinstance(img_field, str) and img_field.strip():
                ref_image_data.append(img_field.strip())
            else:
                raise HTTPException(400, f"{name}[{index}] is not a valid media reference")
    else:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(400, "Invalid JSON request body")
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON request body must be an object")
        async_mode = body.get("async", False)
        prompt = body.get("prompt") or ""
        model = body.get("model") or "muse-image"
        size = body.get("size")
        aspect_ratio = body.get("aspect_ratio")
        response_format = body.get("response_format") or "url"
        output_format = body.get("output_format")
        output_compression = body.get("output_compression")
        background = body.get("background")
        profile = body.get("profile")
        timeout = body.get("timeout")
        for field in ("images", "reference_images", "image_urls", "character_images"):
            val = body.get(field)
            if val is not None and not isinstance(val, list):
                raise HTTPException(400, f"{field} must be an array")
        raw_images = _merge_ref_lists(
            body.get("images"), body.get("reference_images"),
            body.get("image_urls"), body.get("character_images"),
        )
        legacy = [body.get("reference_image"), body.get("image_url"), body.get("image")]
        ref_image_data = _reference_list(raw_images, legacy, "images", {
            name: body.get(name) for name in ("videos", "audios", "files")})

    if not prompt:
        prompt = "Create a new image using this picture as the reference"

    try:
        req_obj = ImageRequest(
            prompt=prompt,
            model=model,
            size=size,
            aspect_ratio=aspect_ratio,
            response_format=response_format,
            output_format=output_format,
            output_compression=output_compression,
            background=background,
            timeout=timeout,
            profile=profile,
            images=ref_image_data,
            **{"async": async_mode}
        )
    except ValidationError as exc:
        raise HTTPException(400, f"Invalid request parameters: {exc.errors()[0].get('msg', 'invalid')}") from exc
    out_fmt, out_comp, bg = _resolve_image_output(req_obj)
    resolved_model = resolve_model(req_obj.model)
    if resolved_model == "flow-image":
        _check_flow_prompt(req_obj.prompt)
        ref_image_data = await _run_flow_thread(
            _prepare_flow_reference_images, ref_image_data)
        flow_prof = await _run_flow_thread(_flow_profile, req_obj.profile)
        if req_obj.async_:
            return _queue_image(req_obj, req_obj.prompt, ref_image_data, profile=flow_prof)
        task = store.create_task("image", req_obj.prompt)
        tid = task["id"]
        store.update_task(tid, model=resolved_model, source="flow",
                          endpoint="/v1/images/edits",
                          **({"profile": flow_prof} if flow_prof else {}),
                          progress=10, queue_elapsed=0.0)
        timing = TaskTiming(store, tid)
        res = await _run_flow_thread(
            _run_flow_image, req_obj, tid, timing, timeout or CFG.image_timeout,
            flow_prof, ref_image_data, bg, out_fmt, out_comp)
        return _image_response(req_obj, res)
    ref_image_data = await asyncio.to_thread(
        _prepare_reference_images, ref_image_data)
    full_prompt = build_image_prompt(req_obj, _reference_kinds(ref_image_data))
    gen_timeout = timeout or CFG.image_timeout
    if req_obj.async_:
        return _queue_image(req_obj, full_prompt, ref_image_data)
    task = store.create_task("image", req_obj.prompt)
    tid = task["id"]
    store.update_task(tid, model=resolved_model, source="muse",
                      endpoint="/v1/images/edits",
                      progress=5, queue_elapsed=0.0)
    timing = TaskTiming(store, tid)
    try:
        res, acc_id = await asyncio.to_thread(
            _run_generation, full_prompt, "image", gen_timeout,
            reference_images=ref_image_data,
            on_acquired=timing.acquired, on_account=timing.account,
            on_queue=timing.queued, on_error=timing.error)
        res = await asyncio.to_thread(convert_image_result, res, out_fmt, out_comp)
        _complete_image_task(tid, timing, res, account=acc_id)
    except MuseAuthError as exc:
        _fail_image_task(tid, timing, exc)
        raise HTTPException(401, str(exc)) from exc
    except MuseGenerationError as exc:
        _fail_image_task(tid, timing, exc)
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:
        _fail_image_task(tid, timing, exc)
        raise
    return _image_response(req_obj, res)


# ------------------------- Video generation (async task) -------------------------
@app.post("/v1/videos")
@app.post("/v1/videos/generations")
async def create_video(req: VideoRequest, _=Depends(auth)):
    flow = resolve_model(req.model) == "flow-video"
    if flow:
        _check_flow_prompt(req.prompt)
        raw_refs = _video_references(req)
        ref_images = await asyncio.to_thread(_prepare_flow_reference_images, raw_refs) if raw_refs else []
        video_opts = _flow_video_options(req)
        mode = _flow_video_mode(req.video_mode, ref_images)
        profile = await asyncio.to_thread(_flow_profile, req.profile)
        options = {**video_opts, "profile": profile, **({"images": ref_images} if ref_images else {}),
                   **({"mode": mode} if mode else {})}
        prompt = req.prompt
    else:
        ref_images = await asyncio.to_thread(
            _prepare_reference_images, _video_references(req))
        kinds = _reference_kinds(ref_images)
        if (req.video_mode or "").strip().lower() in VIDEO_EDIT_MODES:
            ref_images, kinds = videos_first(ref_images, kinds)
        prompt = build_video_prompt(req, kinds)
    timeout = req.timeout or CFG.video_timeout
    task = store.create_task("video", req.prompt)
    store.update_task(task["id"], api_prompt=prompt, queue_elapsed=0.0,
                      model=resolve_model(req.model), source="flow" if flow else "muse",
                      endpoint="/v1/videos",
                      **({"profile": options.get("profile")} if flow and options.get("profile") else {}))

    store.update_task(task["id"], progress=10)

    def worker():
        timing = TaskTiming(store, task["id"])
        def _on_acquired():
            timing.acquired()
            store.update_task(task["id"], progress=15)
        try:
            def prog_cb(p):
                store.update_task(task["id"], progress=p)
            if flow:
                res, acc_id = _flow_generate(prompt, timeout=timeout, kind="video", task_id=task["id"], **options), None
            else:
                res, acc_id = _run_generation(prompt, "video", timeout, on_progress=prog_cb,
                                              reference_images=ref_images, on_acquired=_on_acquired,
                                              on_account=timing.account, on_queue=timing.queued,
                                              on_error=timing.error)
            vurl = media_url(res["filename"])
            store.update_task(task["id"], status="completed", progress=100, account=acc_id,
                              **timing.finish(),
                              url=vurl,
                              video={"url": vurl},
                              **({"profile": res["profile"]} if flow else {}),
                              result={"url": vurl,
                                      "filename": res["filename"],
                                      "bytes": res["size"], "kind": res["kind"]})
        except Exception as exc:  # noqa: BLE001
            store.update_task(task["id"], status="failed", **timing.finish(),
                              **({"profile": getattr(exc, "profile", options["profile"])} if flow else {}),
                              error=str(getattr(exc, "detail", None) or exc))

    _spawn_task_thread(worker)
    return {"id": task["id"], "task_id": task["id"], "object": "video.task", "status": "queued",
            "progress": 10, "created_at": task["created_at"]}


@app.get("/v1/videos/{task_id}")
@app.get("/v1/videos/generations/{task_id}")
def get_video(task_id: str, _=Depends(auth)):
    t = store.get_task(task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    out = dict(t)
    status = out.get("status")
    if status in ("succeeded", "success", "done"):
        out["status"] = "completed"
    if out.get("status") == "completed":
        out["progress"] = 100
    elif out.get("status") == "processing":
        # Progress reports observed milestones only; Muse exposes no percentage.
        out["progress"] = max(out.get("progress", 0) or 0, 15)
    vurl = out.get("url")
    if not vurl and isinstance(out.get("result"), dict):
        vurl = out["result"].get("url")
    if vurl:
        out["url"] = vurl
        if "video" not in out:
            out["video"] = {"url": vurl}
    return out


@app.get("/v1/videos/{task_id}/content")
@app.head("/v1/videos/{task_id}/content")
def get_video_content(task_id: str, _=Depends(auth)):
    """OpenAI Videos compatible fetch: stream the task result back as video/mp4.

    Gateways (New API / One API etc.) fall back to
    `GET /v1/videos/{task_id}/content` when they get no upstream direct link; with this route the gateway can proxy the video
    instead of writing the result URL back into its own /content (which forms a 410 proxy loop).
    """
    t = store.get_task(task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    if t.get("kind") and t.get("kind") != "video":
        raise HTTPException(404, "Task is not a video task")
    result = t.get("result") if isinstance(t.get("result"), dict) else {}
    url = t.get("url") or result.get("url") or ""
    name = result.get("filename") or os.path.basename(str(url).split("?", 1)[0])
    name = os.path.basename(str(name or ""))
    if not name:
        raise HTTPException(404, "Video file is not available for this task yet")
    path = os.path.join(CFG.media_dir, name)
    if not os.path.isfile(path):
        raise HTTPException(404, "File not found")
    return FileResponse(path, media_type="video/mp4", filename=name,
                        headers={"Cache-Control": "private, no-store"})


# ------------------------- Chat (OpenAI compatible) -------------------------
def _sse(obj: dict) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _chat_chunk(cid: str, created: int, model: str, delta: dict,
                finish: str | None = None) -> dict:
    return {"id": cid, "object": "chat.completion.chunk", "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def _want_usage(stream_options) -> bool:
    """Downstream (LangChain, some SDKs / agent frameworks) send
    `stream_options.include_usage=true`, expecting a `choices: []` + `usage` chunk before [DONE].
    Without it a few frameworks wait for usage forever and hang."""
    if isinstance(stream_options, dict):
        return bool(stream_options.get("include_usage"))
    return False


_CJK_CHARS = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")
_ZERO_USAGE = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


def estimate_tokens(text: str | None) -> int:
    """Rough token estimate: 1 per CJK character, 1 per 4 other characters (rounded up). Not real metering."""
    if not text:
        return 0
    cjk = len(_CJK_CHARS.findall(text))
    return cjk + -(-(len(text) - cjk) // 4)


def _chat_usage(prompt: str, completion: str) -> dict:
    """Return estimated usage when MUSE2API_ESTIMATE_USAGE=1, otherwise the original all zeros."""
    if not CFG.estimate_usage:
        return dict(_ZERO_USAGE)
    p, c = estimate_tokens(prompt), estimate_tokens(completion)
    return {"prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c}


def _usage_headers(headers: dict | None = None) -> dict:
    out = dict(headers or {})
    if CFG.estimate_usage:
        out["X-Muse2api-Usage"] = "estimated"
    return out


def _pace_text(text: str, chunk_size: int = 2, delay: float = 0.012):
    """Split a large text block into micro tokens imitating native LLM typing.
    A tiny input (<= 3 characters) passes at once with no delay;
    a large one (e.g. a DOM batch refresh) is emitted chunk_size characters at a time with a delay.
    """
    if not text:
        return
    if len(text) <= 3 or delay <= 0:
        yield text
        return
    for i in range(0, len(text), chunk_size):
        yield text[i:i + chunk_size]
        if i + chunk_size < len(text):
            time.sleep(delay)


_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


def _pick_chat_account(preferred_id: str | None = None) -> dict | None:
    """Pick an idle account for chat endpoints so chat never queues behind a busy video account."""
    busy = ACCOUNT_POOL.busy_snapshot()
    if preferred_id and preferred_id not in busy:
        acc = store.pick_account(
            preferred_id=preferred_id, rotate=False, exclude_ids=busy or None, record_use=False
        )
        if acc and acc.get("id") == preferred_id:
            return acc
    if busy:
        acc = store.pick_account(rotate=True, exclude_ids=busy, record_use=False)
        if acc:
            return acc
    return store.pick_account(rotate=True, record_use=False)


def _reasoning_enabled(req) -> bool:
    if not getattr(CFG, "stream_reasoning", True):
        return False
    effort = getattr(req, "reasoning_effort", None)
    if not effort and isinstance(getattr(req, "reasoning", None), dict):
        effort = req.reasoning.get("effort")
    if isinstance(effort, str) and effort.strip().lower() in ("none", "minimal", "off"):
        return False
    return True


def _tool_protocol_enabled(request: Request | None) -> bool:
    if request is not None:
        raw = (request.headers.get("x-muse2api-tool-protocol") or "").strip().lower()
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off"):
            return False
    return bool(CFG.tool_protocol)


def _extract_session_key(request: Request | None, req: Any = None) -> str | None:
    if request is not None:
        for hdr in ("x-session-id", "x-conversation-id", "x-thread-id"):
            val = (request.headers.get(hdr) or "").strip()
            if val:
                return val[:128]
    meta = getattr(req, "metadata", None)
    if isinstance(meta, dict):
        for key in ("session_id", "conversation_id", "thread_id"):
            val = str(meta.get(key) or "").strip()
            if val:
                return val[:128]
    return None


def _schedule_session_delete(account_id: str | None, session_id: str | None) -> None:
    if not account_id or not session_id:
        return
    if not getattr(CFG, "auto_delete_threads", True) or getattr(CFG, "keep_threads", False):
        return
    acc = store.get_account(account_id)
    if not acc or not acc.get("cookies"):
        return
    cookies = dict(acc["cookies"])
    expires = dict(acc.get("cookies_exp") or {})

    def _run():
        try:
            engine.delete_chat_session(cookies, session_id, expires=expires, account_id=account_id)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def _schedule_deleted_entries(entries: list[ThreadEntry]) -> None:
    for entry in entries:
        _schedule_session_delete(entry.account_id, entry.session_id)


def _open_chat_stream(
    cookies: dict,
    prompt: str,
    expires: dict | None,
    timeout: int,
    account_id: str | None,
    *,
    reference_images: list[str] | None = None,
    attachments: list[dict] | None = None,
    emit_events: bool = False,
    session_id: str | None = None,
    baseline_seq: int = 0,
    turn_meta: dict | None = None,
    has_ref_arg: bool = True,
    full_prompt: str | None = None,
):
    kw: dict[str, Any] = {"account_id": account_id}
    if has_ref_arg:
        kw["reference_images"] = reference_images
    extra: dict[str, Any] = {}
    if attachments:
        extra["attachments"] = attachments
    if emit_events:
        extra["emit_events"] = True
    if session_id:
        extra["session_id"] = session_id
    if baseline_seq:
        extra["baseline_seq"] = baseline_seq
    if turn_meta is not None:
        extra["turn_meta"] = turn_meta
    if full_prompt and full_prompt != prompt:
        extra["full_prompt"] = full_prompt
    if extra:
        try:
            return safe_chat_stream(cookies, prompt, expires, timeout, **kw, **extra)
        except TypeError:
            # Fallback for test mocks with narrower signatures: keep only accepted kwargs.
            import inspect
            target_fn = getattr(safe_chat_stream, "side_effect", None)
            if not callable(target_fn):
                target_fn = safe_chat_stream
            try:
                params = inspect.signature(target_fn).parameters
                if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                    filtered = extra
                else:
                    filtered = {k: v for k, v in extra.items() if k in params}
            except (TypeError, ValueError):
                filtered = {}
            if filtered:
                try:
                    return safe_chat_stream(cookies, prompt, expires, timeout, **kw, **filtered)
                except TypeError:
                    pass
    return safe_chat_stream(cookies, prompt, expires, timeout, **kw)


def _iter_chat_stream_events(
    cookies: dict,
    prompt: str,
    expires: dict | None,
    timeout: int,
    account_id: str | None,
    reference_images: list[str] | None = None,
    *,
    attachments: list[dict] | None = None,
    session_id: str | None = None,
    baseline_seq: int = 0,
    turn_meta: dict | None = None,
    has_ref_arg: bool = True,
    full_prompt: str | None = None,
):
    """Yield normalized (kind, text) events from safe_chat_stream(emit_events=True)."""
    gen = _open_chat_stream(
        cookies,
        prompt,
        expires,
        timeout,
        account_id,
        reference_images=reference_images,
        attachments=attachments,
        emit_events=True,
        session_id=session_id,
        baseline_seq=baseline_seq,
        turn_meta=turn_meta,
        has_ref_arg=has_ref_arg,
        full_prompt=full_prompt,
    )
    for item in gen:
        if isinstance(item, tuple) and len(item) == 2:
            yield item[0], item[1]
        elif isinstance(item, str) and item:
            yield "text", item


def _prepare_thread_context(
    messages: list[Any],
    header_key: str,
    session_key: str | None,
) -> tuple[ThreadEntry | None, bool, dict | None]:
    if not getattr(CFG, "thread_cache_enabled", True) or not messages:
        return None, False, None
    hit, is_resync, expired = THREAD_CACHE.find(
        messages, header_key, session_key=session_key, mark_in_flight=True,
    )
    if expired:
        _schedule_deleted_entries(expired)
    return hit, is_resync, {"session_id": None, "seq": 0}


def _finalize_thread_session(
    acc_id: str,
    turn_meta: dict | None,
    messages: list[Any],
    header_key: str,
    session_key: str | None,
    *,
    assistant_reply: str | None = None,
    cached_session_id: str | None = None,
) -> None:
    if cached_session_id:
        THREAD_CACHE.release(cached_session_id)
    if not turn_meta:
        return
    used_sid = turn_meta.get("session_id")
    if not used_sid:
        return
    actual_acc_id = str(turn_meta.get("account_id") or acc_id)
    used_seq = int(turn_meta.get("seq") or 0)
    if getattr(CFG, "thread_cache_enabled", True) and messages:
        cache_msgs = list(messages)
        if assistant_reply:
            cache_msgs.append({"role": "assistant", "content": assistant_reply})
        evicted = THREAD_CACHE.remember(
            used_sid,
            actual_acc_id,
            cache_msgs,
            header_key,
            baseline_seq=used_seq,
            session_key=session_key,
        )
        if evicted:
            _schedule_deleted_entries([e for e in evicted if e.session_id != used_sid])
    else:
        _schedule_session_delete(actual_acc_id, used_sid)


def _stream_events_with_session_retry(
    cookies: dict,
    send_prompt: str,
    full_prompt: str,
    expires: dict | None,
    timeout: int,
    acc_id: str,
    *,
    reference_images: list[str] | None = None,
    attachments: list[dict] | None = None,
    cached_session_id: str | None = None,
    baseline_seq: int = 0,
    turn_meta: dict | None = None,
    has_ref_arg: bool = True,
):
    yielded = False
    try:
        for ev in _iter_chat_stream_events(
            cookies,
            send_prompt,
            expires,
            timeout,
            acc_id,
            reference_images=reference_images,
            attachments=attachments,
            session_id=cached_session_id,
            baseline_seq=baseline_seq,
            turn_meta=turn_meta,
            has_ref_arg=has_ref_arg,
            full_prompt=full_prompt,
        ):
            yielded = True
            yield ev
        return
    except MuseAuthError:
        if cached_session_id:
            THREAD_CACHE.release(cached_session_id)
        raise
    except Exception:
        if yielded or not cached_session_id:
            if cached_session_id:
                THREAD_CACHE.release(cached_session_id)
            raise
        THREAD_CACHE.remove(cached_session_id)
        if turn_meta is not None:
            turn_meta["session_id"] = None
            turn_meta["seq"] = 0
        for ev in _iter_chat_stream_events(
            cookies,
            full_prompt,
            expires,
            timeout,
            acc_id,
            reference_images=reference_images,
            attachments=attachments,
            turn_meta=turn_meta,
            has_ref_arg=has_ref_arg,
            full_prompt=full_prompt,
        ):
            yield ev


def _collect_chat_with_reasoning(
    cookies: dict,
    send_prompt: str,
    expires: dict | None,
    timeout: int,
    account_id: str | None,
    reference_images: list[str] | None = None,
    *,
    attachments: list[dict] | None = None,
    full_prompt: str | None = None,
    cached_session_id: str | None = None,
    baseline_seq: int = 0,
    turn_meta: dict | None = None,
    has_ref_arg: bool = True,
) -> tuple[str, str]:
    text_parts: list[str] = []
    reason_parts: list[str] = []
    for kind, chunk in _stream_events_with_session_retry(
        cookies,
        send_prompt,
        full_prompt or send_prompt,
        expires,
        timeout,
        account_id or "",
        reference_images=reference_images,
        attachments=attachments,
        cached_session_id=cached_session_id,
        baseline_seq=baseline_seq,
        turn_meta=turn_meta,
        has_ref_arg=has_ref_arg,
    ):
        if kind == "reasoning":
            reason_parts.append(chunk)
        else:
            text_parts.append(chunk)
    return "".join(text_parts), "".join(reason_parts)


def _run_structured_turn(cookies: dict, send_prompt: str, expires: dict | None,
                         timeout: int, acc_id: str, spec: dict,
                         reference_images: list[str] | None = None,
                         attachments: list[dict] | None = None,
                         full_prompt: str | None = None,
                         cached_session_id: str | None = None,
                         baseline_seq: int = 0,
                         turn_meta: dict | None = None) -> str:
    meta = turn_meta if turn_meta is not None else {"session_id": None, "seq": 0}
    raw, _ = _collect_chat_with_reasoning(
        cookies, send_prompt, expires, timeout, acc_id,
        reference_images=reference_images, attachments=attachments,
        full_prompt=full_prompt, cached_session_id=cached_session_id,
        baseline_seq=baseline_seq, turn_meta=meta,
    )
    ok, normalized, errs = extract_and_validate_json(raw, spec)
    if ok and normalized is not None:
        return normalized
    for attempt in (1, 2):
        repair_prompt = build_repair_prompt(errs, attempt, max_attempts=2)
        sid = meta.get("session_id")
        bseq = int(meta.get("seq") or 0)
        raw, _ = _collect_chat_with_reasoning(
            cookies, repair_prompt, expires, timeout, acc_id,
            reference_images=None, cached_session_id=sid,
            baseline_seq=bseq, turn_meta=meta,
        )
        ok, normalized, errs = extract_and_validate_json(raw, spec)
        if ok and normalized is not None:
            return normalized
    raise MuseGenerationError("Structured output validation failed: " + "; ".join(errs[:3]))


def _run_upgraded_tool_turn(cookies: dict, send_prompt: str, expires: dict | None,
                            timeout: int, acc_id: str, tools: list | None,
                            tool_choice: Any = None,
                            parallel_tool_calls: bool | None = True,
                            reference_images: list[str] | None = None,
                            attachments: list[dict] | None = None,
                            full_prompt: str | None = None,
                            cached_session_id: str | None = None,
                            baseline_seq: int = 0,
                            turn_meta: dict | None = None,
                            has_ref_arg: bool = True) -> tuple[list[dict] | None, str]:
    allowed = tool_names_from_tools(tools)
    meta = turn_meta if turn_meta is not None else {"session_id": None, "seq": 0}
    raw, _ = _collect_chat_with_reasoning(
        cookies, send_prompt, expires, timeout, acc_id,
        reference_images=reference_images, attachments=attachments,
        full_prompt=full_prompt, cached_session_id=cached_session_id,
        baseline_seq=baseline_seq, turn_meta=meta, has_ref_arg=has_ref_arg,
    )
    calls, text, malformed = parse_upgraded_tool_response(
        raw, allowed_names=allowed, tool_choice=tool_choice, parallel_tool_calls=parallel_tool_calls,
    )
    if not malformed:
        return calls, text
    mode, forced_name = normalize_tool_choice(tool_choice)
    if mode == "named" and forced_name:
        err_msg = f'Output must be a single valid JSON object: {{"mode":"op","ops":[{{"name":{json.dumps(forced_name)},"args":{{...}}}}]}}'
    elif mode == "required":
        err_msg = 'Output must be a single valid JSON object with "mode":"op" and at least one item in "ops": {"mode":"op","ops":[{"name":"<operation_name>","args":{...}}]}'
    else:
        err_msg = 'Output must be a single valid JSON object matching {"mode":"op","ops":[{"name":"<operation_name>","args":{...}}]} or {"mode":"reply","text":"<answer>"}'
    repair_prompt = build_repair_prompt([err_msg], 1, max_attempts=1)
    sid = meta.get("session_id")
    bseq = int(meta.get("seq") or 0)
    raw2, _ = _collect_chat_with_reasoning(
        cookies, repair_prompt, expires, timeout, acc_id,
        reference_images=None, cached_session_id=sid,
        baseline_seq=bseq, turn_meta=meta, has_ref_arg=has_ref_arg,
    )
    calls2, text2, malformed2 = parse_upgraded_tool_response(
        raw2, allowed_names=allowed, tool_choice=tool_choice, parallel_tool_calls=parallel_tool_calls,
    )
    if not malformed2:
        return calls2, text2
    # Never leak raw malformed JSON envelope to the client.
    return None, ""


@app.post("/v1/chat/completions")
async def chat_completions(req: ChatRequest, response: Response = None,
                           request: Request = None, _=Depends(auth)):
    """OpenAI-compatible chat endpoint for any agent client.

    The muse.ai web app is a **self-routing** agent with no model picker: every request
    reaches the same web assistant (calls itself Koda, built on the Muse language models), so
    the `model` field is only for downstream compatibility and does not affect routing.

    With `tools`, the tool-call protocol is injected and the model's JSON is parsed back into
    `tool_calls` (muse.ai has no native function calling; this is protocol adaptation).

    Chat shares the browser instance with image/video generation and is serialized by `GEN_LOCK`.
    """
    struct_spec = normalize_response_format(req.response_format)
    use_upgraded_tools = bool(_tool_protocol_enabled(request) and req.tools and not struct_spec
                              and normalize_tool_choice(req.tool_choice)[0] != "none")
    prompt = build_chat_prompt(req.messages, op_protocol=use_upgraded_tools) or (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "messages is empty")

    struct_note = build_structured_output_prompt(struct_spec) if struct_spec else ""
    tool_note = ""
    if struct_note:
        prompt = prompt + "\n\n" + struct_note
    elif use_upgraded_tools:
        tool_note = build_upgraded_tools_prompt(req.tools, req.tool_choice, req.parallel_tool_calls)
        if tool_note:
            prompt = prompt + "\n\n" + tool_note

    # Validate/normalize images to data URLs first (invalid or over limit = 400); plain text does nothing here.
    refs = chat_images(req.messages)
    images = await asyncio.to_thread(_prepare_reference_images, refs) if refs else []
    raw_atts = chat_attachments(req.messages)
    attachments = await asyncio.to_thread(_prepare_chat_attachments, raw_atts) if raw_atts else []
    _enforce_combined_media_budget(images, attachments)

    model = resolve_model(req.model, default="muse-spark")
    timeout = int(req.timeout or CFG.chat_timeout)
    session_key = _extract_session_key(request, req)
    header_key = f"chat:{model}:tp={int(bool(tool_note))}:st={int(bool(struct_note))}"
    hit, is_resync, turn_meta = _prepare_thread_context(req.messages, header_key, session_key)
    if turn_meta is None and not CFG.thread_cache_enabled:
        turn_meta = {"session_id": None, "seq": 0}
    acc = _pick_chat_account(preferred_id=hit.account_id) if hit else _pick_chat_account()
    if not acc:
        if hit:
            THREAD_CACHE.release(hit.session_id)
        raise HTTPException(400, "No available accounts, import cookies first")

    cid = "chatcmpl-" + uuid.uuid4().hex[:24]
    created = int(time.time())
    acc_id = acc["id"]
    cookies = acc["cookies"]
    expires = acc.get("cookies_exp")

    cached_sid: str | None = None
    cached_seq = 0
    send_prompt = prompt
    if hit and acc_id == hit.account_id:
        delta_prompt = (
            build_chat_prompt(req.messages, resync=True, op_protocol=use_upgraded_tools)
            if is_resync
            else build_chat_prompt(req.messages[hit.messages_count:], update=True, op_protocol=use_upgraded_tools)
        )
        if delta_prompt:
            cached_sid = hit.session_id
            cached_seq = hit.baseline_seq
            suffix = struct_note or tool_note
            send_prompt = delta_prompt + ("\n\n" + suffix if suffix else "")
    if hit and not cached_sid:
        THREAD_CACHE.release(hit.session_id)

    def tool_call_deltas(calls: list[dict]) -> list[list[dict]]:
        """Send in two chunks as OpenAI does: id/name first, then the full arguments."""
        head = [{"index": i, "id": c["id"], "type": "function",
                 "function": {"name": c["function"]["name"], "arguments": ""}}
                for i, c in enumerate(calls)]
        body = [{"index": i, "function": {"arguments": c["function"]["arguments"]}}
                for i, c in enumerate(calls)]
        return [head, body]

    want_reasoning = _reasoning_enabled(req)

    if req.stream:
        def sync_stream():
            try:
                # Send the role: assistant first chunk as soon as the connection is up, so clients show the cursor immediately
                yield _sse(_chat_chunk(cid, created, model, {"role": "assistant"}))

                raw_out: list[str] = []

                def _text_only_tee():
                    for kind, piece in _stream_events_with_session_retry(
                        cookies, send_prompt, prompt, expires, timeout, acc_id,
                        reference_images=images,
                        attachments=attachments,
                        cached_session_id=cached_sid,
                        baseline_seq=cached_seq,
                        turn_meta=turn_meta,
                    ):
                        if kind == "reasoning":
                            if want_reasoning and piece:
                                yield ("reasoning", piece)
                            continue
                        raw_out.append(piece)
                        yield ("text", piece)
                if struct_spec:
                    validated = _run_structured_turn(
                        cookies, send_prompt, expires, timeout, acc_id, struct_spec,
                        reference_images=images, attachments=attachments,
                        full_prompt=prompt, cached_session_id=cached_sid,
                        baseline_seq=cached_seq, turn_meta=turn_meta,
                    )
                    raw_out.append(validated)
                    for piece in _pace_text(validated):
                        yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                    yield _sse(_chat_chunk(cid, created, model, {}, finish="stop"))
                elif use_upgraded_tools and tool_note:
                    calls, rest = _run_upgraded_tool_turn(
                        cookies, send_prompt, expires, timeout, acc_id,
                        req.tools, req.tool_choice, req.parallel_tool_calls,
                        reference_images=images, attachments=attachments,
                        full_prompt=prompt, cached_session_id=cached_sid,
                        baseline_seq=cached_seq, turn_meta=turn_meta,
                    )
                    if calls:
                        raw_out.append(json.dumps(calls, ensure_ascii=False))
                        if rest:
                            for piece in _pace_text(rest):
                                yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                        for piece in tool_call_deltas(calls):
                            yield _sse(_chat_chunk(cid, created, model, {"tool_calls": piece}))
                        yield _sse(_chat_chunk(cid, created, model, {}, finish="tool_calls"))
                    else:
                        if rest:
                            raw_out.append(rest)
                            for piece in _pace_text(rest):
                                yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                        yield _sse(_chat_chunk(cid, created, model, {}, finish="stop"))
                elif not tool_note:
                    for kind, chunk in _text_only_tee():
                        if kind == "reasoning":
                            for piece in _pace_text(chunk):
                                yield _sse(_chat_chunk(cid, created, model, {"reasoning_content": piece}))
                        else:
                            for piece in _pace_text(chunk):
                                yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                    yield _sse(_chat_chunk(cid, created, model, {}, finish="stop"))
                else:
                    buf, mode = "", None
                    for kind, chunk in _text_only_tee():
                        if kind == "reasoning":
                            for piece in _pace_text(chunk):
                                yield _sse(_chat_chunk(cid, created, model, {"reasoning_content": piece}))
                            continue
                        if mode == "text":
                            for piece in _pace_text(chunk):
                                yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                            continue
                        buf += chunk
                        if mode is None:
                            head = buf.lstrip()
                            if len(head) >= 2:
                                if head[0] in "{[" or head.startswith("```"):
                                    mode = "maybe_tool"
                                else:
                                    mode = "text"
                                    for piece in _pace_text(buf):
                                        yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                                    buf = ""
                    if mode == "text":
                        yield _sse(_chat_chunk(cid, created, model, {}, finish="stop"))
                    else:
                        calls, rest = parse_tool_calls(buf)
                        if calls:
                            if rest:
                                for piece in _pace_text(rest):
                                    yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                            for piece in tool_call_deltas(calls):
                                yield _sse(_chat_chunk(cid, created, model, {"tool_calls": piece}))
                            yield _sse(_chat_chunk(cid, created, model, {}, finish="tool_calls"))
                        else:
                            if buf:
                                for piece in _pace_text(buf):
                                    yield _sse(_chat_chunk(cid, created, model, {"content": piece}))
                            yield _sse(_chat_chunk(cid, created, model, {}, finish="stop"))
                if _want_usage(req.stream_options):
                    yield _sse({"id": cid, "object": "chat.completion.chunk",
                                "created": created, "model": model,
                                "choices": [],
                                "usage": _chat_usage(prompt, "".join(raw_out))})
                _finalize_thread_session(
                    acc_id, turn_meta, req.messages, header_key, session_key,
                    assistant_reply="".join(raw_out), cached_session_id=cached_sid,
                )
                yield "data: [DONE]\n\n"
            except MuseAuthError as exc:
                yield _sse({"error": {"message": str(exc), "type": "auth_error", "code": 401}})
            except MuseGenerationError as exc:
                try:
                    engine.reset_thread()
                except Exception:
                    pass
                yield _sse({"error": {"message": str(exc), "type": "server_error", "code": 502}})
            except Exception as exc:
                yield _sse({"error": {"message": f"Internal error: {exc}", "type": "server_error", "code": 500}})
            finally:
                if cached_sid:
                    THREAD_CACHE.release(cached_sid)
        return StreamingResponse(sync_stream(), media_type="text/event-stream",
                                 headers=_usage_headers(_SSE_HEADERS))

    def run():
        if struct_spec:
            return _run_structured_turn(
                cookies, send_prompt, expires, timeout, acc_id, struct_spec,
                reference_images=images, attachments=attachments,
                full_prompt=prompt, cached_session_id=cached_sid,
                baseline_seq=cached_seq, turn_meta=turn_meta,
            ), ""
        if use_upgraded_tools and tool_note:
            return _run_upgraded_tool_turn(
                cookies, send_prompt, expires, timeout, acc_id,
                req.tools, req.tool_choice, req.parallel_tool_calls,
                reference_images=images, attachments=attachments,
                full_prompt=prompt, cached_session_id=cached_sid,
                baseline_seq=cached_seq, turn_meta=turn_meta,
            ), ""
        return _collect_chat_with_reasoning(
            cookies, send_prompt, expires, timeout, acc_id, images,
            attachments=attachments,
            full_prompt=prompt, cached_session_id=cached_sid,
            baseline_seq=cached_seq, turn_meta=turn_meta,
        )

    try:
        result, reasoning_text = await asyncio.to_thread(run)
    except MuseAuthError as exc:
        raise HTTPException(401, str(exc))
    except MuseGenerationError as exc:
        raise HTTPException(502, str(exc))
    finally:
        if cached_sid:
            THREAD_CACHE.release(cached_sid)

    if use_upgraded_tools and tool_note and isinstance(result, tuple):
        reply_for_cache = result[1]
    elif isinstance(result, str):
        reply_for_cache = result
    else:
        reply_for_cache = None
    _finalize_thread_session(
        acc_id, turn_meta, req.messages, header_key, session_key,
        assistant_reply=reply_for_cache, cached_session_id=cached_sid,
    )
    if response is not None:
        response.headers.update(_usage_headers())
    if use_upgraded_tools and tool_note:
        calls, rest = result
        usage = _chat_usage(prompt, rest or json.dumps(calls or [], ensure_ascii=False))
        if calls:
            msg_obj = {"role": "assistant", "content": rest or None, "tool_calls": calls}
            return {"id": cid, "object": "chat.completion", "created": created,
                    "model": model,
                    "choices": [{"index": 0, "finish_reason": "tool_calls", "message": msg_obj}],
                    "usage": usage}
        return {"id": cid, "object": "chat.completion", "created": created,
                "model": model,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": rest}}],
                "usage": usage}
    text = result
    usage = _chat_usage(prompt, text)
    if tool_note:
        calls, rest = parse_tool_calls(text)
        if calls:
            msg_obj = {"role": "assistant", "content": rest or None, "tool_calls": calls}
            if want_reasoning and reasoning_text:
                msg_obj["reasoning_content"] = reasoning_text
            return {"id": cid, "object": "chat.completion", "created": created,
                    "model": model,
                    "choices": [{"index": 0, "finish_reason": "tool_calls", "message": msg_obj}],
                    "usage": usage}
    msg_obj = {"role": "assistant", "content": text}
    if want_reasoning and reasoning_text:
        msg_obj["reasoning_content"] = reasoning_text
    return {"id": cid, "object": "chat.completion", "created": created,
            "model": model,
            "choices": [{"index": 0, "finish_reason": "stop", "message": msg_obj}],
            "usage": usage}


def _responses_messages(req: ResponsesRequest) -> list[ChatMessage]:
    """Normalize Responses API instructions / input into messages."""
    msgs: list[ChatMessage] = []
    if req.instructions:
        msgs.append(ChatMessage(role="system", content=req.instructions))
    inp = req.input
    if isinstance(inp, str):
        msgs.append(ChatMessage(role="user", content=inp))
        return msgs
    if isinstance(inp, list):
        for item in inp:
            if isinstance(item, str):
                msgs.append(ChatMessage(role="user", content=item))
                continue
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if item.get("role"):                      # message form
                msgs.append(ChatMessage(role=item["role"],
                                        content=item.get("content")))
            elif itype == "input_text":
                msgs.append(ChatMessage(role="user", content=item.get("text")))
            elif itype in ("input_image", "input_file", "input_audio", "input_video"):
                msgs.append(ChatMessage(role="user", content=[item]))
            elif itype == "function_call_output":
                msgs.append(ChatMessage(role="user", content="[Tool result]\n"
                                        + str(item.get("output") or "")))
            elif itype == "function_call":
                msgs.append(ChatMessage(role="assistant", content="[Tool call request] "
                                        + str(item.get("name") or "")))
    return msgs


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/v1/responses")
async def responses_api(req: ResponsesRequest, response: Response = None,
                        request: Request = None, _=Depends(auth)):
    """OpenAI Responses API, the default endpoint of newer Codex.

    Implements only the subset Codex uses: text in -> text out (including streaming events).
    muse.ai returns no structured tool_calls; see the README for tool-call limits.
    """
    messages = _responses_messages(req)
    prompt = build_chat_prompt(messages)
    if not prompt:
        raise HTTPException(400, "input is empty")

    struct_spec = normalize_response_format(text_config=req.text)
    struct_note = build_structured_output_prompt(struct_spec) if struct_spec else ""
    if struct_note:
        prompt = prompt + "\n\n" + struct_note

    # Same as /v1/chat/completions: input_image does a real image upload; plain text has no overhead.
    refs = chat_images(messages)
    images = await asyncio.to_thread(_prepare_reference_images, refs) if refs else []
    raw_atts = chat_attachments(messages)
    attachments = await asyncio.to_thread(_prepare_chat_attachments, raw_atts) if raw_atts else []
    _enforce_combined_media_budget(images, attachments)

    model = resolve_model(req.model, default="muse-spark")
    timeout = int(req.timeout or CFG.chat_timeout)
    session_key = _extract_session_key(request, req)
    header_key = f"responses:{model}:st={int(bool(struct_note))}"
    hit, is_resync, turn_meta = _prepare_thread_context(messages, header_key, session_key)
    if turn_meta is None and not CFG.thread_cache_enabled:
        turn_meta = {"session_id": None, "seq": 0}
    acc = _pick_chat_account(preferred_id=hit.account_id) if hit else _pick_chat_account()
    if not acc:
        if hit:
            THREAD_CACHE.release(hit.session_id)
        raise HTTPException(400, "No available accounts, import cookies first")

    rid = "resp_" + uuid.uuid4().hex[:24]
    mid = "msg_" + uuid.uuid4().hex[:24]
    created = int(time.time())
    acc_id, cookies, expires = acc["id"], acc["cookies"], acc.get("cookies_exp")

    cached_sid: str | None = None
    cached_seq = 0
    send_prompt = prompt
    if hit and acc_id == hit.account_id:
        delta_prompt = (
            build_chat_prompt(messages, resync=True)
            if is_resync
            else build_chat_prompt(messages[hit.messages_count:], update=True)
        )
        if delta_prompt:
            cached_sid = hit.session_id
            cached_seq = hit.baseline_seq
            send_prompt = delta_prompt + ("\n\n" + struct_note if struct_note else "")
    if hit and not cached_sid:
        THREAD_CACHE.release(hit.session_id)

    def envelope(status: str, text: str = "") -> dict:
        done = status == "completed"
        u = _chat_usage(prompt, text) if done else _ZERO_USAGE
        return {"id": rid, "object": "response", "created_at": created,
                "status": status, "model": model,
                "output": [{"type": "message", "id": mid, "role": "assistant",
                            "status": "completed" if done else "in_progress",
                            "content": ([{"type": "output_text", "text": text,
                                          "annotations": []}] if text else [])}],
                "usage": {"input_tokens": u["prompt_tokens"],
                          "output_tokens": u["completion_tokens"],
                          "total_tokens": u["total_tokens"]}}

    if req.stream:
        def sync_stream():
            try:
                yield _sse_event("response.created", {
                    "type": "response.created",
                    "response": envelope("in_progress")})
                yield _sse_event("response.output_item.added", {
                    "type": "response.output_item.added", "output_index": 0,
                    "item": {"id": mid, "type": "message", "role": "assistant",
                             "status": "in_progress", "content": []}})
                yield _sse_event("response.content_part.added", {
                    "type": "response.content_part.added", "item_id": mid,
                    "output_index": 0, "content_index": 0,
                    "part": {"type": "output_text", "text": "",
                             "annotations": []}})
                full = ""
                if struct_spec:
                    full = _run_structured_turn(
                        cookies, send_prompt, expires, timeout, acc_id, struct_spec,
                        reference_images=images, attachments=attachments,
                        full_prompt=prompt, cached_session_id=cached_sid,
                        baseline_seq=cached_seq, turn_meta=turn_meta,
                    )
                    yield _sse_event("response.output_text.delta", {
                        "type": "response.output_text.delta", "item_id": mid,
                        "output_index": 0, "content_index": 0, "delta": full})
                else:
                    want_reasoning = _reasoning_enabled(req)
                    for kind, chunk in _stream_events_with_session_retry(
                            cookies, send_prompt, prompt, expires, timeout, acc_id,
                            reference_images=images,
                            attachments=attachments,
                            cached_session_id=cached_sid,
                            baseline_seq=cached_seq,
                            turn_meta=turn_meta):
                        if kind == "reasoning":
                            if want_reasoning and chunk:
                                yield _sse_event("response.reasoning_summary_text.delta", {
                                    "type": "response.reasoning_summary_text.delta", "item_id": mid,
                                    "output_index": 0, "summary_index": 0, "delta": chunk})
                            continue
                        full += chunk
                        yield _sse_event("response.output_text.delta", {
                            "type": "response.output_text.delta", "item_id": mid,
                            "output_index": 0, "content_index": 0, "delta": chunk})
                yield _sse_event("response.output_text.done", {
                    "type": "response.output_text.done", "item_id": mid,
                    "output_index": 0, "content_index": 0, "text": full})
                yield _sse_event("response.output_item.done", {
                    "type": "response.output_item.done", "output_index": 0,
                    "item": {"id": mid, "type": "message", "role": "assistant",
                             "status": "completed",
                             "content": [{"type": "output_text", "text": full,
                                          "annotations": []}]}})
                _finalize_thread_session(
                    acc_id, turn_meta, messages, header_key, session_key,
                    assistant_reply=full, cached_session_id=cached_sid,
                )
                yield _sse_event("response.completed", {
                    "type": "response.completed",
                    "response": envelope("completed", full)})
            except Exception as exc:  # noqa: BLE001
                log.warning("responses streaming failed: %s", exc)
                yield _sse_event("response.failed", {
                    "type": "response.failed",
                    "response": envelope("failed")})
            finally:
                if cached_sid:
                    THREAD_CACHE.release(cached_sid)
        return StreamingResponse(sync_stream(), media_type="text/event-stream",
                                 headers=_usage_headers(_SSE_HEADERS))

    def run() -> str:
        if struct_spec:
            return _run_structured_turn(
                cookies, send_prompt, expires, timeout, acc_id, struct_spec,
                reference_images=images, attachments=attachments,
                full_prompt=prompt, cached_session_id=cached_sid,
                baseline_seq=cached_seq, turn_meta=turn_meta,
            )
        text, _ = _collect_chat_with_reasoning(
            cookies, send_prompt, expires, timeout, acc_id, images,
            attachments=attachments,
            full_prompt=prompt, cached_session_id=cached_sid,
            baseline_seq=cached_seq, turn_meta=turn_meta,
        )
        return text

    try:
        text = await asyncio.to_thread(run)
    except MuseAuthError as exc:
        raise HTTPException(401, str(exc))
    except MuseGenerationError as exc:
        raise HTTPException(502, str(exc))
    finally:
        if cached_sid:
            THREAD_CACHE.release(cached_sid)

    _finalize_thread_session(
        acc_id, turn_meta, messages, header_key, session_key,
        assistant_reply=text, cached_session_id=cached_sid,
    )
    if response is not None:
        response.headers.update(_usage_headers())
    return envelope("completed", text)


class AnthropicMessagesRequest(BaseModel):
    model: str = "claude-3-5-sonnet-20241022"
    messages: list[dict] = Field(default_factory=list)
    system: Any = None
    max_tokens: int | None = 4096
    stream: bool = False
    temperature: float | None = None
    tools: list[dict] | None = None
    tool_choice: Any = None


@app.post("/v1/messages")
async def anthropic_messages(req: AnthropicMessagesRequest, response: Response = None,
                             request: Request = None, _=Depends(auth)):
    """Anthropic Messages API compatible endpoint, plain text chat only (including streaming events).

    Plain text subset only: text in -> text out (historic tool_use / tool_result blocks are only
    flattened into text context; req.tools is ignored and no structured tool_use is returned;
    output is always text_delta with stop_reason: "end_turn").
    See the README for tool-call limits.
    """
    system_text = ""
    if isinstance(req.system, str):
        system_text = req.system.strip()
    elif isinstance(req.system, list):
        parts = []
        for item in req.system:
            if isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
            elif isinstance(item, str):
                parts.append(item)
        system_text = "\n".join(parts).strip()

    use_upgraded_tools = bool(_tool_protocol_enabled(request) and req.tools
                              and normalize_tool_choice(req.tool_choice)[0] != "none")

    turns = []
    tool_use_id_to_name: dict[str, str] = {}
    for m in req.messages:
        role = (m.get("role") or "").strip().lower()
        content = m.get("content")
        text = ""
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text_blocks = []
            for block in content:
                if isinstance(block, dict):
                    if block.get("type") == "text":
                        text_blocks.append(str(block.get("text") or ""))
                    elif block.get("type") == "image":
                        text_blocks.append("[image]")
                    elif block.get("type") == "document":
                        title = str(block.get("title") or "").strip()
                        text_blocks.append(f"[file: {title}]" if title else "[file]")
                    elif block.get("type") == "tool_result":
                        content_sub = block.get("content")
                        if isinstance(content_sub, list):
                            sub_texts = [str(x.get("text") or "") for x in content_sub if isinstance(x, dict)]
                            sub_body = "\n".join(sub_texts)
                        else:
                            sub_body = str(content_sub or "")
                        if use_upgraded_tools:
                            tid = block.get("tool_use_id") or ""
                            tname = tool_use_id_to_name.get(tid, "")
                            label = f"Operation result ({tname}):\n" if tname else "Operation result:\n"
                            text_blocks.append(label + sub_body)
                        else:
                            text_blocks.append("[Tool output]\n" + sub_body)
                    elif block.get("type") == "tool_use":
                        bname = str(block.get("name") or "")
                        bid = block.get("id")
                        if isinstance(bid, str) and bid and bname:
                            tool_use_id_to_name[bid] = bname
                        if use_upgraded_tools:
                            op_json = json.dumps(
                                {"mode": "op", "ops": [{"name": bname, "args": block.get("input") or {}}]},
                                ensure_ascii=False,
                            )
                            text_blocks.append(op_json)
                        else:
                            text_blocks.append(f"[Call tool {bname}]: {json.dumps(block.get('input') or {}, ensure_ascii=False)}")
                elif isinstance(block, str):
                    text_blocks.append(block)
            text = "\n".join(text_blocks)
        if text.strip():
            turns.append((role, text.strip()))

    full_parts = []
    if system_text:
        full_parts.append(f"System instructions:\n{system_text}\n" if use_upgraded_tools else f"[System setup]\n{system_text}\n")
    for r, t in turns:
        r_name = "User" if r == "user" else "Assistant"
        full_parts.append(f"{r_name}: {t}")
    prompt = "\n\n".join(full_parts)
    if not turns or not prompt:
        raise HTTPException(400, "messages is empty")

    raw_atts = _anthropic_chat_attachments(req.messages)
    attachments = await asyncio.to_thread(_prepare_chat_attachments, raw_atts) if raw_atts else []
    tool_note = ""
    if use_upgraded_tools:
        tool_note = build_upgraded_tools_prompt(req.tools, req.tool_choice)
        if tool_note:
            prompt = prompt + "\n\n" + tool_note

    model = resolve_model(req.model, default="muse-spark")
    cache_messages = ([{"role": "system", "content": system_text}] if system_text else []) + [
        {"role": r, "content": t} for r, t in turns
    ]
    session_key = _extract_session_key(request, req)
    header_key = f"anthropic:{model}:tp={int(bool(tool_note))}"
    hit, is_resync, turn_meta = _prepare_thread_context(cache_messages, header_key, session_key)
    if turn_meta is None and not CFG.thread_cache_enabled:
        turn_meta = {"session_id": None, "seq": 0}
    acc = _pick_chat_account(preferred_id=hit.account_id) if hit else _pick_chat_account()
    if not acc:
        if hit:
            THREAD_CACHE.release(hit.session_id)
        raise HTTPException(400, "No available accounts, import cookies first")

    msg_id = "msg_" + uuid.uuid4().hex[:24]
    acc_id, cookies, expires = acc["id"], acc["cookies"], acc.get("cookies_exp")
    timeout = int(CFG.chat_timeout)

    want_reasoning = _reasoning_enabled(req)
    cached_sid: str | None = None
    cached_seq = 0
    send_prompt = prompt
    if hit and acc_id == hit.account_id:
        if is_resync:
            send_prompt = f"[CONVERSATION RESYNC]\n{prompt}"
            cached_sid = hit.session_id
            cached_seq = hit.baseline_seq
        else:
            delta_turns = cache_messages[hit.messages_count:]
            delta_lines = [
                f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
                for m in delta_turns if m.get("role") in ("user", "assistant")
            ]
            if delta_lines:
                send_prompt = "[CONVERSATION UPDATE]\n" + "\n\n".join(delta_lines) + ("\n\n" + tool_note if tool_note else "")
                cached_sid = hit.session_id
                cached_seq = hit.baseline_seq
    if hit and not cached_sid:
        THREAD_CACHE.release(hit.session_id)

    if req.stream:
        def sync_stream():
            try:
                start_usage = _chat_usage(prompt, "")
                yield _sse_event("message_start", {
                    "type": "message_start",
                    "message": {
                        "id": msg_id,
                        "type": "message",
                        "role": "assistant",
                        "content": [],
                        "model": model,
                        "stop_reason": None,
                        "stop_sequence": None,
                        "usage": {
                            "input_tokens": start_usage["prompt_tokens"],
                            "output_tokens": 0,
                        },
                    },
                })
                if use_upgraded_tools and tool_note:
                    calls, rest = _run_upgraded_tool_turn(
                        cookies, send_prompt, expires, timeout, acc_id,
                        req.tools, req.tool_choice, True,
                        attachments=attachments, full_prompt=prompt,
                        cached_session_id=cached_sid, baseline_seq=cached_seq,
                        turn_meta=turn_meta, has_ref_arg=False,
                    )
                    if calls:
                        blocks, stop_reason = to_anthropic_tool_blocks(calls, rest)
                        block_idx = 0
                        for blk in blocks:
                            if blk["type"] == "text":
                                yield _sse_event("content_block_start", {
                                    "type": "content_block_start", "index": block_idx,
                                    "content_block": {"type": "text", "text": ""},
                                })
                                yield _sse_event("content_block_delta", {
                                    "type": "content_block_delta", "index": block_idx,
                                    "delta": {"type": "text_delta", "text": blk["text"]},
                                })
                                yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": block_idx})
                            else:
                                yield _sse_event("content_block_start", {
                                    "type": "content_block_start", "index": block_idx,
                                    "content_block": {"type": "tool_use", "id": blk["id"], "name": blk["name"], "input": {}},
                                })
                                yield _sse_event("content_block_delta", {
                                    "type": "content_block_delta", "index": block_idx,
                                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(blk["input"], ensure_ascii=False)},
                                })
                                yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": block_idx})
                            block_idx += 1
                        _finalize_thread_session(
                            acc_id, turn_meta, cache_messages, header_key, session_key,
                            assistant_reply=rest or None, cached_session_id=cached_sid,
                        )
                        final_usage = _chat_usage(prompt, json.dumps(blocks, ensure_ascii=False))
                        yield _sse_event("message_delta", {
                            "type": "message_delta",
                            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                            "usage": {"output_tokens": final_usage["completion_tokens"]},
                        })
                        yield _sse_event("message_stop", {"type": "message_stop"})
                        return
                    yield _sse_event("content_block_start", {
                        "type": "content_block_start",
                        "index": 0,
                        "content_block": {"type": "text", "text": ""},
                    })
                    if rest:
                        for piece in _pace_text(rest):
                            yield _sse_event("content_block_delta", {
                                "type": "content_block_delta",
                                "index": 0,
                                "delta": {"type": "text_delta", "text": piece},
                            })
                    yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": 0})
                    _finalize_thread_session(
                        acc_id, turn_meta, cache_messages, header_key, session_key,
                        assistant_reply=rest or None, cached_session_id=cached_sid,
                    )
                    final_usage = _chat_usage(prompt, rest)
                    yield _sse_event("message_delta", {
                        "type": "message_delta",
                        "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                        "usage": {"output_tokens": final_usage["completion_tokens"]},
                    })
                    yield _sse_event("message_stop", {"type": "message_stop"})
                    return

                block_idx = 0
                thinking_open = False
                text_open = False
                raw_out: list[str] = []
                for kind, chunk in _stream_events_with_session_retry(
                    cookies, send_prompt, prompt, expires, timeout, acc_id,
                    attachments=attachments,
                    cached_session_id=cached_sid,
                    baseline_seq=cached_seq,
                    turn_meta=turn_meta,
                    has_ref_arg=False,
                ):
                    if kind == "reasoning":
                        if not want_reasoning or not chunk:
                            continue
                        if text_open:
                            continue
                        if not thinking_open:
                            thinking_open = True
                            yield _sse_event("content_block_start", {
                                "type": "content_block_start",
                                "index": block_idx,
                                "content_block": {"type": "thinking", "thinking": ""},
                            })
                        for piece in _pace_text(chunk):
                            yield _sse_event("content_block_delta", {
                                "type": "content_block_delta",
                                "index": block_idx,
                                "delta": {"type": "thinking_delta", "thinking": piece},
                            })
                        continue
                    if thinking_open and not text_open:
                        yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": block_idx})
                        block_idx += 1
                        thinking_open = False
                    if not text_open:
                        text_open = True
                        yield _sse_event("content_block_start", {
                            "type": "content_block_start",
                            "index": block_idx,
                            "content_block": {"type": "text", "text": ""},
                        })
                    raw_out.append(chunk)
                    for piece in _pace_text(chunk):
                        yield _sse_event("content_block_delta", {
                            "type": "content_block_delta",
                            "index": block_idx,
                            "delta": {"type": "text_delta", "text": piece},
                        })
                if thinking_open:
                    yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": block_idx})
                    block_idx += 1
                if not text_open:
                    yield _sse_event("content_block_start", {
                        "type": "content_block_start",
                        "index": block_idx,
                        "content_block": {"type": "text", "text": ""},
                    })
                yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": block_idx})
                _finalize_thread_session(
                    acc_id, turn_meta, cache_messages, header_key, session_key,
                    assistant_reply="".join(raw_out), cached_session_id=cached_sid,
                )
                final_usage = _chat_usage(prompt, "".join(raw_out))
                yield _sse_event("message_delta", {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": final_usage["completion_tokens"]},
                })
                yield _sse_event("message_stop", {"type": "message_stop"})
            except MuseAuthError as exc:
                yield _sse_event("error", {"type": "error", "error": {"type": "authentication_error", "message": str(exc)}})
            except MuseGenerationError as exc:
                yield _sse_event("error", {"type": "error", "error": {"type": "api_error", "message": str(exc)}})
            except Exception as exc:  # noqa: BLE001
                log.warning("anthropic messages streaming failed: %s", exc)
                yield _sse_event("error", {"type": "error", "error": {"type": "api_error", "message": str(exc)}})
            finally:
                if cached_sid:
                    THREAD_CACHE.release(cached_sid)

        return StreamingResponse(
            sync_stream(),
            media_type="text/event-stream; charset=utf-8",
            headers=_usage_headers(_SSE_HEADERS),
        )

    def run():
        if use_upgraded_tools and tool_note:
            return _run_upgraded_tool_turn(
                cookies, send_prompt, expires, timeout, acc_id,
                req.tools, req.tool_choice, True,
                attachments=attachments, full_prompt=prompt,
                cached_session_id=cached_sid, baseline_seq=cached_seq,
                turn_meta=turn_meta, has_ref_arg=False,
            ), ""
        return _collect_chat_with_reasoning(
            cookies, send_prompt, expires, timeout, acc_id,
            attachments=attachments,
            full_prompt=prompt, cached_session_id=cached_sid,
            baseline_seq=cached_seq, turn_meta=turn_meta,
            has_ref_arg=False,
        )

    try:
        result, reasoning_text = await asyncio.to_thread(run)
    except MuseAuthError as exc:
        raise HTTPException(401, str(exc))
    except MuseGenerationError as exc:
        raise HTTPException(502, str(exc))
    finally:
        if cached_sid:
            THREAD_CACHE.release(cached_sid)

    if use_upgraded_tools and tool_note and isinstance(result, tuple):
        reply_for_cache = result[1]
    elif isinstance(result, str):
        reply_for_cache = result
    else:
        reply_for_cache = None
    _finalize_thread_session(
        acc_id, turn_meta, cache_messages, header_key, session_key,
        assistant_reply=reply_for_cache, cached_session_id=cached_sid,
    )
    if response is not None:
        response.headers.update(_usage_headers())
    if use_upgraded_tools and tool_note:
        calls, rest = result
        if calls:
            blocks, stop_reason = to_anthropic_tool_blocks(calls, rest)
            usage = _chat_usage(prompt, json.dumps(blocks, ensure_ascii=False))
            return {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": blocks,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": usage["prompt_tokens"],
                    "output_tokens": usage["completion_tokens"],
                },
            }
        text = rest
    else:
        text = result
    usage = _chat_usage(prompt, text)
    blocks = []
    if want_reasoning and reasoning_text:
        blocks.append({"type": "thinking", "thinking": reasoning_text})
    blocks.append({"type": "text", "text": text})
    return {
        "id": msg_id,
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": blocks,
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage["prompt_tokens"],
            "output_tokens": usage["completion_tokens"],
        },
    }


@app.post("/mcp")
async def mcp_endpoint(request: Request, _=Depends(auth)):
    if not getattr(CFG, "mcp_enabled", True):
        raise HTTPException(404, "MCP server is disabled")
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
        )

    async def _ask_muse(args: dict) -> str:
        prompt_text = str(args.get("prompt") or "").strip()
        if not prompt_text:
            raise ValueError("prompt is required")
        msgs = []
        if args.get("system"):
            msgs.append(ChatMessage(role="system", content=str(args["system"])))
        msgs.append(ChatMessage(role="user", content=prompt_text))
        full_prompt = build_chat_prompt(msgs)
        acc = _pick_chat_account()
        if not acc:
            raise RuntimeError("No available accounts, import cookies first")
        return await asyncio.to_thread(
            lambda: "".join(safe_chat_stream(
                acc["cookies"], full_prompt, acc.get("cookies_exp"),
                int(CFG.chat_timeout), account_id=acc["id"],
            ))
        )

    async def _gen_image(args: dict) -> dict:
        prompt_text = str(args.get("prompt") or "").strip()
        if not prompt_text:
            raise ValueError("prompt is required")
        img_req = ImageRequest(
            prompt=prompt_text,
            model="muse-image",
            n=int(args.get("n") or 1),
            size=args.get("size"),
            aspect_ratio=args.get("aspect_ratio"),
        )
        return await images_generations(img_req)

    async def _edit_image(args: dict) -> dict:
        prompt_text = str(args.get("prompt") or "").strip()
        refs = args.get("reference_images") or []
        if not prompt_text or not isinstance(refs, list) or not refs:
            raise ValueError("prompt and reference_images are required")
        img_req = ImageRequest(
            prompt=prompt_text,
            model="muse-image",
            reference_images=refs,
            size=args.get("size"),
            aspect_ratio=args.get("aspect_ratio"),
        )
        return await images_generations(img_req)

    async def _quota(_args: dict) -> dict:
        return await asyncio.to_thread(store.quota_snapshot, 50)

    status, body = await handle_mcp_request(
        payload,
        {
            "ask_muse": _ask_muse,
            "muse_generate_image": _gen_image,
            "muse_edit_image": _edit_image,
            "muse_quota": _quota,
        },
        server_version=app.version,
    )
    if body is None:
        return Response(status_code=status)
    return JSONResponse(status_code=status, content=body)


_SAFE_MEDIA_INLINE_MIMES = frozenset({
    "image/png", "image/jpeg", "image/webp", "image/gif", "image/avif",
    "video/mp4", "video/webm", "video/quicktime", "video/3gpp",
    "audio/mpeg", "audio/wav", "audio/mp4", "audio/ogg", "audio/flac", "audio/aac", "audio/opus",
})


@app.get("/v1/media/{name}")
def get_media(name: str):
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(400, "Invalid filename")
    p = os.path.join(CFG.media_dir, name)
    if not os.path.isfile(p):
        raise HTTPException(404, "File not found")
    guessed = (mimetypes.guess_type(p)[0] or "").lower()
    headers = {
        "Cache-Control": "public, max-age=259200, immutable",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Referrer-Policy": "no-referrer",
    }
    if guessed in _SAFE_MEDIA_INLINE_MIMES:
        return FileResponse(p, media_type=guessed, headers=headers)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(p))
    headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    return FileResponse(p, media_type="application/octet-stream", headers=headers)


@app.get("/admin/generation-queue")
def get_generation_queue(_=Depends(auth)):
    return QUEUE_POLICY.settings()

@app.put("/admin/generation-queue")
def save_generation_queue(req: QueueSettings, _=Depends(auth)):
    QUEUE_POLICY.save(req)
    return QUEUE_POLICY.settings()

@app.get("/v1/media/{name}/thumbnail")
def get_media_thumbnail(name: str):
    try:
        path = video_thumbnail(CFG.media_dir, os.path.join(CFG.data_dir, "thumbnails"), name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except FileNotFoundError:
        raise HTTPException(404, "File not found")
    except ThumbnailUnavailable:
        raise HTTPException(503, "Video thumbnail unavailable")
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


def _clear_media_thumbnail(name: str):
    try:
        clear_thumbnail(os.path.join(CFG.data_dir, "thumbnails"), name)
    except OSError:
        log.warning("Could not remove cached thumbnail for %s", name)


# ------------------------- Admin: overview -------------------------
@app.get("/admin/status")
def admin_status(_=Depends(auth)):
    base = _public_base()
    rh = rust_bridge.health(CFG, timeout=0.3)
    return {
        "accounts": store.list_accounts(),
        "stats": store.stats(),
        "generation_queue": QUEUE_POLICY.settings(),
        "tasks": store.list_tasks(20),
        "media_count": len(os.listdir(CFG.media_dir))
        if os.path.isdir(CFG.media_dir) else 0,
        "browser_running": bool(engine.proc and engine.proc.poll() is None),
        "transport": getattr(CFG, "transport", "auto"),
        "noise_available": NOISE_AVAILABLE,
        "rust_worker": bool(rh),
        "rust_active_tasks": (rh or {}).get("active_tasks", 0),
        "warm_noise_conns": (rh or {}).get("warm_noise_conns", 0) + warm_pool_count(),
        "max_concurrency": getattr(CFG, "max_concurrency", 0),
        "essential_cookies": list(ESSENTIAL_COOKIES),
        "base_url": f"{base}/v1" if base else "",
        "tunnel": tunnel_mgr.status(),
        "config": {"site": CFG.site_url, "cdp_port": CFG.cdp_port,
                   "image_timeout": CFG.image_timeout,
                   "video_timeout": CFG.video_timeout,
                   "host": CFG.host, "port": CFG.port,
                   "public_base": base},
    }


# ------------------------- Admin: account pool -------------------------
class FlowProfilesRequest(BaseModel):
    selected: list[str]  # ego-browser profile ids


class FlowSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Either may be left out; an explicit null is refused like any other non-boolean.
    remove_logo: bool = Field(None, strict=True)
    accept_terms: bool = Field(None, strict=True)


@app.get("/admin/flow/settings")
def admin_get_flow_settings(_=Depends(auth)):
    return _flow_settings()


@app.put("/admin/flow/settings")
def admin_set_flow_settings(req: FlowSettingsRequest, _=Depends(auth)):
    changes = req.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "send remove_logo, accept_terms or both")
    with _FLOW_SETTINGS_LOCK:
        settings = {**_flow_settings(), **changes}
        tmp = f"{FLOW_SETTINGS_FILE}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f)
        os.replace(tmp, FLOW_SETTINGS_FILE)
    return settings


@app.get("/admin/flow/profiles")
def admin_get_flow_profiles(_=Depends(auth)):
    return {"profiles": _flow_profiles()}


@app.post("/admin/flow/credits")
async def admin_check_flow_credits(_=Depends(auth)):
    """Trigger live Google Flow credit check across selected ego-browser profiles."""
    def _do():
        token = os.environ.get("FLOW_BRIDGE_TOKEN", "").strip()
        hint = "start tools/flow_bridge.py on the host and set FLOW_BRIDGE_TOKEN"
        if not token:
            raise HTTPException(503, f"Flow bridge token is missing: {hint}")
        url = (os.environ.get("FLOW_BRIDGE_URL") or "http://host.docker.internal:18701/generate").rsplit("/", 1)[0] + "/profiles/check-credits"
        req = urllib.request.Request(url, data=b"{}", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=90) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            try:
                detail = str(json.load(exc)["error"])
            except (ValueError, KeyError, TypeError):
                detail = f"HTTP {exc.code}"
            raise HTTPException(503, f"Flow credit check failed: {detail}") from exc
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(503, f"Flow bridge unreachable: {hint} ({exc})") from exc
    return await _run_flow_thread(_do)


@app.put("/admin/flow/profiles")
def admin_set_flow_profiles(req: FlowProfilesRequest, _=Depends(auth)):
    known = [p for p in _flow_profiles() if p["id"]]
    if unknown := sorted(set(req.selected) - {p["id"] for p in known}):
        raise HTTPException(400, "unknown Flow profile: " + ", ".join(unknown))
    selected = [{"id": p["id"], "name": p["name"]} for p in known if p["id"] in req.selected]
    tmp = f"{FLOW_PROFILES_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"selected": selected}, f, ensure_ascii=False)
    os.replace(tmp, FLOW_PROFILES_FILE)
    return {"profiles": _flow_profiles()}


@app.get("/admin/accounts")
def list_accounts(_=Depends(auth)):
    return {"accounts": store.list_accounts(), "stats": store.stats()}


@app.post("/admin/accounts")
def add_account(req: AccountRequest, _=Depends(auth)):
    proxy = req.proxy.configuration() if req.proxy else None
    pending: list[tuple[str, dict, dict | None]] = []

    if req.batch:
        for label, cookies in parse_batch(req.batch):
            pending.append((label, cookies, None))

    cookies = dict(req.cookies)
    header_label = ""
    if req.cookie_header:
        header_label, parsed = parse_cookie_input(req.cookie_header)
        cookies.update(parsed)
    if cookies:
        pending.append((req.label.strip() or header_label, cookies, req.expires))

    if not pending:
        raise HTTPException(400, "No cookies parsed, check format")

    added: list[dict] = []
    seen: list[dict] = []          # all cookies of this import, to check the core ones are present
    with ACCOUNT_POOL.cond:
        if proxy:
            err = proxy_capacity_error(
                store.accounts,
                proxy,
                adding=len(pending),
                limit=proxy_pool.max_accounts_per_proxy,
            )
            if err:
                raise HTTPException(409, err)
        for label, ck, exp in pending:
            acc = store.add_account(ck, label, cookies_exp=exp)
            if proxy:
                store.update_account(acc["id"], proxy=proxy)
            seen.append(ck)
            added.append({"id": acc["id"], "label": acc["label"],
                          "cookie_count": len(ck),
                          "expires_at": acc.get("expires_at")})

    # Passing needs only one account with a complete set of core cookies (judged as a whole in batch)
    missing = [n for n in ESSENTIAL_COOKIES
               if not any(n in c for c in seen)]
    return {"added": added, "count": len(added),
            "essential_missing": missing,
            "warning": (f"Missing required cookie: {', '.join(missing)}"
                        if missing else "")}


# One short-lived receipt per account; credentials are represented only by a hash.
_PROXY_TEST_RECEIPTS: dict[str, dict] = {}
_PROXY_TEST_RECEIPT_TTL = 300


def _proxy_test_identity(proxy: dict, cookies: dict | None) -> str:
    value = json.dumps({"proxy": proxy, "cookies": cookies or {}},
                       sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


@app.patch("/admin/accounts/{aid}")
def patch_account(aid: str, req: AccountPatch, _=Depends(auth)):
    with ACCOUNT_POOL.cond:
        existing = store.get_account(aid)
        if not existing:
            raise HTTPException(404, "Account not found")
        changes = {"label": req.label, "enabled": req.enabled}
        has_pool_pick = bool(req.proxy_pool_id)
        if has_pool_pick or "proxy" in req.model_fields_set:
            if aid in ACCOUNT_POOL.busy_accounts:
                raise HTTPException(409, "Account is busy, retry later")
            if has_pool_pick:
                pool_entry = proxy_pool.get_entry(str(req.proxy_pool_id))
                if not pool_entry:
                    raise HTTPException(404, "Pool proxy not found")
                if not is_proxy_quality_eligible(pool_entry):
                    raise HTTPException(400, "Selected pool proxy failed IP quality check or is disabled")
                resolved = proxy_pool.resolve_proxy_config(str(req.proxy_pool_id))
                if not resolved:
                    raise HTTPException(404, "Pool proxy not found")
                proxy = resolved
            else:
                proxy = req.proxy.configuration(existing.get("proxy")) if req.proxy else {}
                _assert_proxy_server_eligible(proxy.get("server"))
            prev_server = (existing.get("proxy") or {}).get("server")
            if proxy and proxy.get("server") != prev_server:
                cap_err = proxy_capacity_error(
                    store.accounts,
                    proxy,
                    exclude_account_id=aid,
                    limit=proxy_pool.max_accounts_per_proxy,
                )
                if cap_err:
                    raise HTTPException(409, cap_err)
            if proxy != (existing.get("proxy") or {}):
                changes.update(proxy=proxy, synced_at=0, last_keepalive=0,
                               checked_at=0, proxy_status={}, ok=None,
                               note="Proxy changed, retest required")
                receipt = _PROXY_TEST_RECEIPTS.get(aid)
                if (proxy and receipt and 0 <= time.monotonic() - receipt["at"] <= _PROXY_TEST_RECEIPT_TTL
                        and receipt["identity"] == _proxy_test_identity(proxy, existing.get("cookies"))):
                    changes["proxy_status"] = dict(receipt["result"])
                    changes["note"] = "Proxy saved, browser check pending"
                engine._last_http_renew.pop(aid, None)
                invalidate_token_cache(aid)
            _PROXY_TEST_RECEIPTS.pop(aid, None)
        acc = store.update_account(aid, **changes)
        return store.public_account(acc)


@app.post("/admin/accounts/{aid}/proxy/test")
def test_account_proxy(aid: str, req: ProxyTestRequest | None = None, _=Depends(auth)):
    import ipaddress
    import requests
    with _account_operation(aid) as acc:
        if req is not None and req.proxy_pool_id:
            proxy = proxy_pool.resolve_proxy_config(str(req.proxy_pool_id))
            if not proxy:
                raise HTTPException(404, "Pool proxy not found")
        elif req is not None and req.proxy is not None:
            proxy = req.proxy.configuration(acc.get("proxy"))
        elif req is not None:
            raise HTTPException(400, "Proxy URL is required")
        else:
            proxy = _account_proxy(acc)
        if not proxy:
            raise HTTPException(400, "Provide a proxy URL or save a proxy on this account first")
        identity = _proxy_test_identity(proxy, acc.get("cookies"))
        result = {"ok": False, "proxy_configured": True, "proxy_reachable": False,
                  "exit_ip": None, "session_ok": None, "workspace_status": None}
        try:
            # Fixed HTTPS endpoint receives no Muse cookies or proxy credentials.
            with request_proxy_context(proxy) as proxy_options, requests.Session() as session:
                session.trust_env = False
                response = session.get("https://api.ipify.org?format=json",
                                       timeout=(5, 10), allow_redirects=False,
                                       **proxy_options)
            if response.status_code != 200:
                raise MuseProxyError("Proxy egress check failed, verify proxy and credentials")
            result["exit_ip"] = str(ipaddress.ip_address(response.json()["ip"]))
            result["proxy_reachable"] = True
            checked = engine.renew_session_http(acc.get("cookies") or {}, acc.get("cookies_exp"),
                                                wake_vm=False, proxy=proxy)
            result.update(ok=True, session_ok=True, workspace_status=checked.get("status"),
                          message="Proxy egress and Muse session verified")
        except MuseAuthError:
            result.update(session_ok=False, message="Proxy reachable, Muse session failed")
        except MuseProxyError as exc:
            result["message"] = str(exc)
        except MuseSessionUnavailable as exc:
            _persist_session_cookies(aid, exc.cookies, exc.cookies_exp)
            result.update(session_ok=False, message=str(exc))
        except MuseGenerationError as exc:
            result.update(session_ok=False, message=str(exc))
        except (requests.RequestException, ValueError, KeyError, TypeError):
            result["message"] = "Proxy egress check failed"
        recorded = {**result, "checked_at": int(time.time())}
        tested_saved = False
        with ACCOUNT_POOL.cond:
            current = store.get_account(aid)
            if current and identity == _proxy_test_identity(proxy, current.get("cookies")):
                # Unsaved routes stay only in memory; saving the exact configuration may adopt this proof.
                _PROXY_TEST_RECEIPTS[aid] = {"identity": identity, "at": time.monotonic(),
                                           "result": dict(recorded)}
                tested_saved = proxy == _account_proxy(current)
                if tested_saved:
                    store.update_account(aid, proxy_status=dict(recorded))
        result["tested_saved_proxy"] = tested_saved
        return result


@app.delete("/admin/accounts/{aid}")
def del_account(aid: str, _=Depends(auth)):
    ok = store.delete_account(aid)
    if not ok:
        raise HTTPException(404, "Account not found")
    with ACCOUNT_POOL.cond:
        _PROXY_TEST_RECEIPTS.pop(aid, None)
    return {"deleted": True, "id": aid}


@app.post("/admin/accounts/{aid}/test")
async def test_account(aid: str, _=Depends(auth)):
    """Really open muse.ai to verify the account cookies can still log in."""
    acc = store.get_account(aid)
    if not acc:
        raise HTTPException(404, "Account not found")
    if not acc.get("cookies"):
        raise HTTPException(400, "Account has no cookies")

    def _probe():
        with GEN_LOCK, _account_operation(aid) as acc:
            try:
                engine.start()
                engine.refresh(acc["cookies"], acc.get("cookies_exp"), account_id=aid)
                synced = _sync_cookies(aid)
                quota = None
                quota_error = None
                try:  # Session validity and quota readability are independent results.
                    fresh = store.get_account(aid) or acc
                    try:
                        quota = _fetch_account_quota_http(
                            aid, fresh["cookies"], fresh.get("cookies_exp"),
                            proxy=_account_proxy(fresh), timeout=10.0,
                        )
                    except Exception:
                        quota = engine.quota(fresh["cookies"],
                                             fresh.get("cookies_exp"), account_id=aid)
                        if quota.get("found"):
                            quota["checked_at"] = int(time.time())
                            store.update_account(aid, quota=quota)
                        else:
                            quota_error = "Could not read quota from Muse, kept previous cache"
                            quota = None
                except Exception as exc:  # noqa: BLE001
                    quota_error = f"Quota cache not updated ({type(exc).__name__})"
                store.mark(aid, True, "Session valid, quota read failed" if quota_error else "Session valid")
                return {"ok": True, "message": "Session valid",
                        "synced": synced, "quota": quota,
                        "quota_error": quota_error}
            except MuseAuthError as exc:
                store.mark(aid, False, str(exc)[:200])
                return {"ok": False, "message": str(exc)[:200]}
            except Exception as exc:  # noqa: BLE001
                store.touch_keepalive(aid, None, f"Check unconfirmed (status kept): {str(exc)[:200]}")
                return {"ok": False, "message": str(exc)[:200]}

    res = await asyncio.to_thread(_probe)
    if not res["ok"]:
        return JSONResponse(res, status_code=200)
    return res


@app.post("/admin/accounts/{aid}/relogin")
async def relogin_account(aid: str, _=Depends(auth)):
    return await test_account(aid, _)


@app.post("/admin/accounts/{aid}/cookies")
def update_cookies(aid: str, payload: dict = Body(...), _=Depends(auth)):
    """Update one account's cookies (to add new ones after the session expired)."""
    cookies = dict(payload.get("cookies") or {})
    if payload.get("cookie_header"):
        _, parsed = parse_cookie_input(payload["cookie_header"])
        cookies.update(parsed)
    if not cookies:
        raise HTTPException(400, "No cookies parsed")
    exp = {k: int(v) for k, v in (payload.get("expires") or {}).items()
           if _pos(v)}
    acc = store.update_account(aid, cookies=cookies, ok=None,
                               note="Cookies updated",
                               expiry_anchor=int(time.time()),
                               cookies_exp=exp or None)
    if not acc:
        raise HTTPException(404, "Account not found")
    return {"ok": True, "id": aid, "cookie_count": len(cookies),
            "expires_at": acc.get("expires_at")}


@app.post("/admin/relogin")
def relogin(_=Depends(auth)):
    acc = store.pick_account(rotate=True)
    if not acc:
        raise HTTPException(400, "No available accounts")
    try:
        with GEN_LOCK, _account_operation(acc["id"]) as selected:
            engine.start()
            engine.refresh(selected["cookies"], selected.get("cookies_exp"), account_id=selected["id"])
            return {"ok": True, "account": selected["id"]}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)


# ------------------------- Admin: quota -------------------------
@app.post("/admin/accounts/{aid}/quota")
async def query_quota(aid: str, _=Depends(auth)):
    """Open muse.ai's Settings panel, read the account quota live and cache it on the account record.

    Example: {"plan":"Free plan","weekly_reset":"Sep 30",
             "weekly_used_pct":1,"extra_left":"2B tokens left",
             "extra_used_pct":0,"extra_expires":"never"}
    """
    acc = store.get_account(aid)
    if not acc:
        raise HTTPException(404, "Account not found")
    if not acc.get("cookies"):
        raise HTTPException(400, "Account has no cookies")

    def _probe():
        # Fast-path: pure HTTP fetchSubscriptionAction (returns exact resetsAt without Chromium or GEN_LOCK).
        # Only MuseProxyError aborts directly; transient Server Action 401 falls back to Chromium confirmation.
        with _account_operation(aid) as acc:
            try:
                return _fetch_account_quota_http(
                    aid, acc["cookies"], acc.get("cookies_exp"),
                    proxy=_account_proxy(acc), timeout=12.0,
                )
            except MuseProxyError:
                raise
            except Exception as http_exc:  # noqa: BLE001
                log.info("[Quota lookup] account %s missed the HTTP path (%s), falling back to the browser", aid, http_exc)
        with GEN_LOCK, _account_operation(aid) as acc:
            engine.start()
            q = engine.quota(acc["cookies"], acc.get("cookies_exp"), account_id=aid)
            if not q.get("found"):
                raise MuseGenerationError("Could not read quota from Muse, kept previous cache")
            q["checked_at"] = int(time.time())
            store.update_account(aid, quota=q)
            return q

    try:
        return await asyncio.to_thread(_probe)
    except HTTPException:
        raise
    except MuseAuthError as exc:
        store.mark(aid, False, str(exc)[:200])
        raise HTTPException(401, str(exc)) from exc
    except MuseGenerationError as exc:
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Quota check failed: {exc}") from exc


@app.post("/admin/accounts/{aid}/clear-cooldown")
async def clear_account_cooldown(aid: str, _=Depends(auth)):
    if not store.get_account(aid):
        raise HTTPException(404, "Account not found")
    store.clear_video_cooldown(aid)
    return {"ok": True}


@app.post("/admin/accounts/{aid}/reset-vm")
async def reset_account_vm(
    aid: str,
    req: AccountResetVmRequest = Body(default_factory=AccountResetVmRequest),
    _=Depends(auth),
):
    """Reset an account's Muse VM and provision a fresh standard VM purely via HTTP."""
    acc_snap = store.get_account(aid)
    if not acc_snap:
        raise HTTPException(404, "Account not found")
    if not (acc_snap.get("cookies") or {}).get("hatch_sess"):
        raise HTTPException(400, "Missing required cookie: hatch_sess")

    def _run():
        with _account_operation(aid) as acc:
            effective_proxy = dict(acc.get("proxy") or {}) or None
            pool_entry = None

            if req.proxy_pool_id:
                pool_entry = proxy_pool.get_entry(str(req.proxy_pool_id))
                if not pool_entry:
                    raise HTTPException(404, "Pool proxy not found")
                if not is_proxy_quality_eligible(pool_entry):
                    raise HTTPException(400, "Selected pool proxy failed IP quality check or is disabled")
                resolved = proxy_pool.resolve_proxy_config(str(req.proxy_pool_id))
                if not resolved:
                    raise HTTPException(404, "Pool proxy not found")
                prev_srv = (effective_proxy or {}).get("server")
                if resolved.get("server") != prev_srv:
                    cap_err = proxy_capacity_error(
                        store.accounts,
                        resolved,
                        exclude_account_id=aid,
                        limit=proxy_pool.max_accounts_per_proxy,
                    )
                    if cap_err:
                        raise HTTPException(409, cap_err)
                effective_proxy = resolved
            elif effective_proxy and effective_proxy.get("server"):
                pool_entry = proxy_pool.find_by_server(str(effective_proxy["server"]))

            tz = "America/Los_Angeles"
            if effective_proxy is None and proxy_pool.entries:
                raise HTTPException(400, "Switch to a healthy supported-region proxy before resetting VM")
            if pool_entry is not None:
                if not is_proxy_quality_eligible(pool_entry):
                    raise HTTPException(400, "Switch to a healthy supported-region proxy before resetting VM")
                st = pool_entry.get("status") or {}
                if not st.get("checked_at"):
                    pool_entry = proxy_pool.test_entry(
                        pool_entry["id"],
                        auto_disable_bad=True,
                        access_probe_cookies=_pick_access_probe_cookies(),
                    )
                    st = pool_entry.get("status") or {}
                    if not st.get("ok"):
                        _reconcile_disabled_proxies([pool_entry["id"]])
                        raise HTTPException(
                            400,
                            f"Proxy failed IP quality check before reset: {st.get('error') or 'unhealthy'}",
                        )
                cc = str(st.get("country") or "").strip().upper()
                if cc and cc not in MUSE_SUPPORTED_COUNTRIES:
                    raise HTTPException(400, f"Unsupported country ({cc}) for Muse, switch proxy before reset")
                tz = guess_timezone(cc, str(st.get("region") or ""))

            # Persist proxy switch only after the proxy passes eligibility & quality checks.
            if req.proxy_pool_id and effective_proxy != (acc.get("proxy") or {}):
                store.update_account(aid, proxy=effective_proxy, proxy_status={}, synced_at=0)
                invalidate_token_cache(aid)

            res = engine.reset_vm_http(
                acc["cookies"],
                acc.get("cookies_exp"),
                proxy=effective_proxy,
                timezone=tz,
            )
            now_ts = int(time.time())
            new_cookies = res["cookies"]
            new_exp = res["cookies_exp"]
            new_vm_id = str(res["new_vm_id"])
            old_vm_id = res.get("old_vm_id")
            short_new = new_vm_id[:8]
            updated = store.update_account(
                aid,
                cookies=new_cookies,
                cookies_exp=new_exp,
                expires_at=account_expiry(new_exp, acc.get("expiry_anchor") or acc.get("created_at")),
                synced_at=now_ts,
                last_keepalive=now_ts,
                checked_at=now_ts,
                ok=True,
                note=f"VM reset ({short_new})",
            )
            store.clear_video_cooldown(aid)
            engine._last_http_renew.pop(aid, None)
            invalidate_token_cache(aid)
            seed_session_vm(aid, effective_proxy, new_vm_id, res.get("endpoint_url"))
            return {
                "ok": True,
                "old_vm_id": old_vm_id,
                "new_vm_id": new_vm_id,
                "vm_state": res.get("vm_state"),
                "timezone": res.get("timezone"),
                "account": store.public_account(updated or store.get_account(aid)),
            }

    def _cleanup_partial_reset(exc: Exception) -> None:
        if not getattr(exc, "vm_deleted", False):
            ck = getattr(exc, "cookies", None)
            if ck:
                _persist_session_cookies(aid, ck, getattr(exc, "cookies_exp", None))
            return
        cur = store.get_account(aid)
        if cur:
            base_ck = dict(cur.get("cookies") or {})
            base_exp = dict(cur.get("cookies_exp") or {})
            for k, v in (getattr(exc, "cookies", None) or {}).items():
                if v:
                    base_ck[k] = v
            for k, v in (getattr(exc, "cookies_exp", None) or {}).items():
                if v:
                    base_exp[k] = v
            base_ck.pop("hatch_vml", None)
            base_ck.pop("hatch_gw", None)
            base_exp.pop("hatch_vml", None)
            base_exp.pop("hatch_gw", None)
            cleaned_ck, cleaned_exp = clean_auth_cookies(base_ck, base_exp)
            store.update_account(aid, cookies=cleaned_ck, cookies_exp=cleaned_exp, synced_at=0)
        engine._last_http_renew.pop(aid, None)
        invalidate_token_cache(aid)

    try:
        return await asyncio.to_thread(_run)
    except HTTPException:
        raise
    except MuseVmResetBlockedError as exc:
        _cleanup_partial_reset(exc)
        raise HTTPException(409, str(exc)) from exc
    except MuseAuthError as exc:
        _cleanup_partial_reset(exc)
        store.mark(aid, False, str(exc)[:200])
        raise HTTPException(401, str(exc)) from exc
    except (MuseProxyError, MuseGenerationError) as exc:
        _cleanup_partial_reset(exc)
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        _cleanup_partial_reset(exc)
        raise HTTPException(502, f"VM reset failed: {exc}") from exc


@app.post("/admin/quota")
async def query_any_quota(_=Depends(auth)):
    """Query quota once with the least recently used available account (accounts sharing one muse.ai plan are
    fine when only one person uses it; with several accounts, query per account)."""
    acc = store.pick_account(rotate=True)
    if not acc:
        raise HTTPException(400, "No available accounts")
    return await query_quota(acc["id"], _)


# ------------------------- Admin: proxy pool -------------------------
_PROXY_REGION_STRIKES_LOCK = threading.Lock()
_PROXY_REGION_STRIKES: dict[str, list[tuple[float, str]]] = {}
_PROXY_REGION_STRIKE_INFLIGHT: set[str] = set()
_PROXY_REGION_STRIKE_WINDOW = 1800.0


def _release_and_reconcile_account(acc: dict | None) -> None:
    """Release an account lease and immediately migrate it if its proxy was quarantined while busy."""
    if not acc:
        return
    ACCOUNT_POOL.release(acc.get("id"))
    rel_srv = str((acc.get("proxy") or {}).get("server") or "").strip()
    if rel_srv:
        pe = proxy_pool.find_by_server(rel_srv)
        if pe is not None and not is_proxy_quality_eligible(pe):
            _reconcile_disabled_proxies([pe["id"]])


def _clear_proxy_region_strikes(server: str | None) -> None:
    srv = str(server or "").strip()
    if not srv:
        return
    with _PROXY_REGION_STRIKES_LOCK:
        _PROXY_REGION_STRIKES.pop(srv, None)


def _assert_proxy_server_eligible(server: str | None) -> None:
    """Reject binding or using a pool proxy that failed IP quality checks or is disabled."""
    srv = str(server or "").strip()
    if not srv:
        return
    pool_entry = proxy_pool.find_by_server(srv)
    if pool_entry is not None and not is_proxy_quality_eligible(pool_entry):
        raise HTTPException(400, "Selected pool proxy failed IP quality check or is disabled")


def _pick_access_probe_cookies() -> dict | None:
    """Return an unactivated (no hatch_vml) disabled account's hatch_sess for live Meta /access checks."""
    for a in list(store.accounts):
        if a.get("enabled", True):
            continue
        ck = a.get("cookies")
        if isinstance(ck, dict) and ck.get("hatch_sess") and not ck.get("hatch_vml"):
            return {"hatch_sess": ck["hatch_sess"]}
    return None


def _reconcile_all_disabled_proxies() -> dict:
    """Catch any previously busy accounts still bound to disabled or bad pool proxies."""
    bad_ids = [
        e["id"] for e in list(proxy_pool.entries)
        if not is_proxy_quality_eligible(e)
    ]
    return _reconcile_disabled_proxies(bad_ids) if bad_ids else {
        "migrated_accounts": [],
        "disabled_accounts": [],
        "skipped_busy": [],
    }


def _reconcile_disabled_proxies(disabled_ids: list[str]) -> dict:
    """Migrate accounts off auto-disabled proxies onto healthy pool proxies, never falling back to direct IP."""
    if not disabled_ids:
        return {"migrated_accounts": [], "disabled_accounts": [], "skipped_busy": []}
    bad_entries = [e for e in (proxy_pool.get_entry(pid) for pid in disabled_ids) if e is not None]
    bad_servers = {str(e.get("server") or "") for e in bad_entries if e.get("server")}
    if not bad_servers:
        return {"migrated_accounts": [], "disabled_accounts": [], "skipped_busy": []}

    migrated: list[dict] = []
    disabled_accs: list[dict] = []
    skipped_busy: list[str] = []
    server_to_name = {str(e.get("server") or ""): str(e.get("name") or e.get("id") or "") for e in bad_entries}

    with ACCOUNT_POOL.cond:
        affected = [
            a for a in list(store.accounts)
            if isinstance(a.get("proxy"), dict) and a["proxy"].get("server") in bad_servers
        ]
        for acc in affected:
            aid = acc["id"]
            if aid in ACCOUNT_POOL.busy_accounts:
                skipped_busy.append(aid)
                continue
            bad_srv = str((acc.get("proxy") or {}).get("server") or "")
            bad_name = server_to_name.get(bad_srv, bad_srv)
            picked = proxy_pool.pick_proxy(
                list(store.accounts),
                allow_sharing=True,
                exclude_account_id=aid,
                exclude_servers=bad_servers,
            )
            if picked:
                cfg = picked["config"]
                store.update_account(
                    aid,
                    proxy=cfg,
                    synced_at=0,
                    last_keepalive=0,
                    checked_at=0,
                    proxy_status={},
                    note=f"Auto-switched from blocked proxy {bad_name}",
                )
                engine._last_http_renew.pop(aid, None)
                invalidate_token_cache(aid)
                migrated.append({
                    "account_id": aid,
                    "label": acc.get("label") or aid,
                    "from_proxy": bad_name,
                    "to_proxy": picked["name"],
                })
            else:
                # Keep the old (stopped) proxy binding while disabling the account so flipping
                # enabled=True by mistake can never leak the host's direct IP.
                store.update_account(
                    aid,
                    enabled=False,
                    synced_at=0,
                    last_keepalive=0,
                    checked_at=0,
                    proxy_status={},
                    note=f"Disabled: proxy {bad_name} failed IP check, no healthy fallback",
                )
                engine._last_http_renew.pop(aid, None)
                invalidate_token_cache(aid)
                disabled_accs.append({
                    "account_id": aid,
                    "label": acc.get("label") or aid,
                    "from_proxy": bad_name,
                })
    if migrated or disabled_accs:
        log.warning(
            "Proxy quarantine reconciled: migrated=%d disabled_accounts=%d skipped_busy=%d",
            len(migrated), len(disabled_accs), len(skipped_busy),
        )
    return {
        "migrated_accounts": migrated,
        "disabled_accounts": disabled_accs,
        "skipped_busy": skipped_busy,
    }


def _record_proxy_region_strike(cur_acc: dict) -> None:
    """Verify or quarantine a pool proxy after an account hits a Muse region/IP block."""
    srv = str((cur_acc.get("proxy") or {}).get("server") or "").strip()
    if not srv:
        return
    entry = proxy_pool.find_by_server(srv)
    if not entry or not entry.get("enabled", True):
        return
    pid = entry["id"]
    now_m = time.monotonic()
    with _PROXY_REGION_STRIKES_LOCK:
        hist = [
            (ts, aid) for ts, aid in _PROXY_REGION_STRIKES.get(srv, [])
            if now_m - ts <= _PROXY_REGION_STRIKE_WINDOW
        ]
        hist.append((now_m, str(cur_acc.get("id") or "")))
        _PROXY_REGION_STRIKES[srv] = hist
        distinct_accounts = {aid for _, aid in hist if aid}
        immediate_quarantine = len(distinct_accounts) >= 2
        if not immediate_quarantine:
            if pid in _PROXY_REGION_STRIKE_INFLIGHT:
                return
            _PROXY_REGION_STRIKE_INFLIGHT.add(pid)

    def _check_or_quarantine():
        try:
            if immediate_quarantine:
                proxy_pool.mark_bad(
                    pid,
                    "Proxy IP blocked by Muse region check",
                    quality_code="muse_geo_blocked",
                    disable=True,
                )
                _reconcile_disabled_proxies([pid])
                return
            tested = proxy_pool.test_entry(
                pid,
                auto_disable_bad=True,
                access_probe_cookies=_pick_access_probe_cookies(),
            )
            if not (tested.get("status") or {}).get("ok"):
                _reconcile_disabled_proxies([pid])
        except Exception as exc:  # noqa: BLE001
            log.warning("Proxy region strike check failed for %s: %s", pid, exc)
        finally:
            if not immediate_quarantine:
                with _PROXY_REGION_STRIKES_LOCK:
                    _PROXY_REGION_STRIKE_INFLIGHT.discard(pid)

    threading.Thread(target=_check_or_quarantine, daemon=True).start()


def _proxies_payload() -> dict:
    items = proxy_pool.list_public(store.accounts)
    healthy = sum(1 for p in items if (p.get("status") or {}).get("ok") is True)
    wg_count = sum(1 for p in items if p.get("kind") == "wireguard")
    bound_accounts = sum(len(p.get("assigned_accounts") or []) for p in items)
    return {
        "proxies": items,
        "wireproxy_available": proxy_pool.wireproxy_available(),
        "port_range": [CFG.wg_port_start, CFG.wg_port_end],
        "max_accounts_per_proxy": proxy_pool.max_accounts_per_proxy,
        "stats": {
            "total": len(items),
            "enabled": sum(1 for p in items if p.get("enabled", True)),
            "healthy": healthy,
            "wireguard": wg_count,
            "bound_accounts": bound_accounts,
        },
    }


@app.get("/admin/proxies")
def list_proxies(_=Depends(auth)):
    return _proxies_payload()


def _summarize_proxy_tests(tested: list[dict], *, reconcile: bool = False) -> dict:
    """Build test counts and optionally reconcile accounts off auto-disabled proxies."""
    ok_count = sum(1 for e in tested if (e.get("status") or {}).get("ok") is True)
    disabled_ids = [
        e["id"] for e in tested
        if (e.get("status") or {}).get("auto_disabled") is True
    ]
    out: dict = {
        "tested_count": len(tested),
        "ok_count": ok_count,
        "auto_disabled_count": len(disabled_ids),
        "auto_disabled": disabled_ids,
    }
    if reconcile:
        reconciled = _reconcile_disabled_proxies(disabled_ids) if disabled_ids else {
            "migrated_accounts": [],
            "disabled_accounts": [],
            "skipped_busy": [],
        }
        out.update(reconciled)
    return out


def _verify_added_proxies(entries: list[dict]) -> tuple[list[dict], dict]:
    """Run IP quality checks on newly added proxies and immediately quarantine bad ones."""
    if not entries:
        return [], _summarize_proxy_tests([])
    tested = proxy_pool.test_entries(
        [e["id"] for e in entries],
        auto_disable_bad=True,
        access_probe_cookies=_pick_access_probe_cookies(),
    )
    return tested, _summarize_proxy_tests(tested)


@app.post("/admin/proxies")
async def add_proxies(req: ProxyPoolAddRequest, _=Depends(auth)):
    if req.batch and req.batch.strip():
        def _run_batch():
            res = proxy_pool.add_batch_text(req.batch)
            added = list(res["added"])
            verify_meta: dict = {}
            if req.verify and added:
                added, verify_meta = _verify_added_proxies(added)
            return {
                "ok": True,
                "added_count": len(added),
                "skipped_count": len(res["skipped"]),
                "errors": res["errors"],
                "added": [proxy_pool.public_entry(e, store.accounts) for e in added],
                **verify_meta,
                **_proxies_payload(),
            }
        return await asyncio.to_thread(_run_batch)
    if not req.server or not req.server.strip():
        raise HTTPException(400, "Provide a proxy URL or batch list")

    def _run_one():
        try:
            entry = proxy_pool.add_http_or_socks(
                req.server,
                name=req.name,
                username=req.username,
                password=req.password,
            )
        except (ProxyPoolError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None
        verify_meta: dict = {}
        if req.verify:
            tested, verify_meta = _verify_added_proxies([entry])
            if tested:
                entry = tested[0]
        return {
            "ok": True,
            "proxy": proxy_pool.public_entry(entry, store.accounts),
            **verify_meta,
            **_proxies_payload(),
        }

    return await asyncio.to_thread(_run_one)


@app.post("/admin/proxies/wireguard")
async def add_wireguard_proxies(req: ProxyPoolWgRequest, _=Depends(auth)):
    items: list[tuple[str, str]] = []
    if req.items:
        for it in req.items:
            if it.config and it.config.strip():
                items.append((it.name, it.config))
    elif req.config and req.config.strip():
        items.append((req.name, req.config))
    if not items:
        raise HTTPException(400, "Provide at least one WireGuard .conf")

    def _run():
        added = []
        errors = []
        for nm, cfg_txt in items:
            try:
                added.append(proxy_pool.add_wireguard(cfg_txt, name=nm))
            except (ProxyPoolError, ValueError) as exc:
                errors.append(str(exc))
        if not added and errors:
            raise HTTPException(400, errors[0])
        verify_meta: dict = {}
        if req.verify and added:
            added, verify_meta = _verify_added_proxies(added)
        return {
            "ok": True,
            "added_count": len(added),
            "errors": errors,
            "added": [proxy_pool.public_entry(e, store.accounts) for e in added],
            **verify_meta,
            **_proxies_payload(),
        }

    return await asyncio.to_thread(_run)


@app.post("/admin/proxies/test-all")
async def test_all_pool_proxies(auto_disable: bool = True, _=Depends(auth)):
    def _run():
        tested = proxy_pool.test_all(
            only_enabled=True,
            auto_disable_bad=auto_disable,
            access_probe_cookies=_pick_access_probe_cookies(),
        )
        summary = _summarize_proxy_tests(tested, reconcile=True)
        return {
            "ok": True,
            **summary,
            **_proxies_payload(),
        }

    return await asyncio.to_thread(_run)


@app.put("/admin/proxies/settings")
def save_proxy_pool_settings(req: ProxyPoolSettingsRequest, _=Depends(auth)):
    try:
        proxy_pool.set_max_accounts_per_proxy(req.max_accounts_per_proxy)
    except ProxyPoolError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"ok": True, **_proxies_payload()}


@app.post("/admin/proxies/auto-assign")
def auto_assign_pool_proxies(req: ProxyPoolAutoAssignRequest = Body(default_factory=ProxyPoolAutoAssignRequest), _=Depends(auth)):
    with ACCOUNT_POOL.cond:
        res = proxy_pool.auto_assign(
            store,
            only_unassigned=req.only_unassigned,
            allow_sharing=req.allow_sharing,
            exclude_account_ids=ACCOUNT_POOL.busy_accounts,
        )
        for item in res["assigned"]:
            engine._last_http_renew.pop(item["account_id"], None)
            invalidate_token_cache(item["account_id"])
        return {"ok": True, **res, **_proxies_payload()}


@app.patch("/admin/proxies/{pid}")
async def patch_pool_proxy(pid: str, req: ProxyPoolPatchRequest, _=Depends(auth)):
    def _run():
        prev = proxy_pool.get_entry(pid)
        was_enabled = bool(prev.get("enabled", True)) if prev else False
        try:
            updated = proxy_pool.update_entry(pid, name=req.name, enabled=req.enabled)
        except ProxyPoolError as exc:
            raise HTTPException(400, str(exc)) from None
        if not updated:
            raise HTTPException(404, "Proxy not found")
        extra: dict = {}
        if req.enabled is True and not was_enabled:
            updated = proxy_pool.test_entry(
                pid,
                auto_disable_bad=True,
                access_probe_cookies=_pick_access_probe_cookies(),
            )
            if (updated.get("status") or {}).get("ok") is True:
                _clear_proxy_region_strikes(updated.get("server"))
            extra = _summarize_proxy_tests([updated], reconcile=True)
        return {
            "ok": True,
            "proxy": proxy_pool.public_entry(updated, store.accounts),
            **extra,
            **_proxies_payload(),
        }

    return await asyncio.to_thread(_run)


@app.delete("/admin/proxies/{pid}")
async def delete_pool_proxy(pid: str, force: bool = False, _=Depends(auth)):
    def _run():
        entry = proxy_pool.get_entry(pid)
        if not entry:
            raise HTTPException(404, "Proxy not found")
        with ACCOUNT_POOL.cond:
            bound = [
                a for a in store.accounts
                if isinstance(a.get("proxy"), dict) and a["proxy"].get("server") == entry.get("server")
            ]
            if bound and not force:
                raise HTTPException(409, f"{len(bound)} accounts are still bound to this proxy, unbind first or confirm force delete")
            for a in bound:
                if a["id"] in ACCOUNT_POOL.busy_accounts:
                    raise HTTPException(409, f"Account {a.get('label') or a['id']} is busy, cannot unbind proxy")
            for a in bound:
                store.update_account(
                    a["id"],
                    proxy={},
                    synced_at=0,
                    last_keepalive=0,
                    checked_at=0,
                    proxy_status={},
                    ok=None,
                    note="Proxy removed from pool",
                )
                engine._last_http_renew.pop(a["id"], None)
                invalidate_token_cache(a["id"])
        proxy_pool.delete_entry(pid)
        _clear_proxy_region_strikes(entry.get("server"))
        return {"ok": True, "unbound_count": len(bound), **_proxies_payload()}

    return await asyncio.to_thread(_run)


@app.post("/admin/proxies/{pid}/test")
async def test_pool_proxy(pid: str, auto_disable: bool = True, _=Depends(auth)):
    def _run():
        try:
            entry = proxy_pool.test_entry(
                pid,
                auto_disable_bad=auto_disable,
                access_probe_cookies=_pick_access_probe_cookies(),
            )
        except ProxyPoolError as exc:
            code = 404 if ("not found" in str(exc).lower() or "\u4e0d\u5b58\u5728" in str(exc)) else 400
            raise HTTPException(code, str(exc)) from None
        summary = _summarize_proxy_tests([entry], reconcile=True)
        return {
            "ok": bool((entry.get("status") or {}).get("ok")),
            "auto_disabled": summary["auto_disabled_count"] > 0,
            "proxy": proxy_pool.public_entry(entry, store.accounts),
            "migrated_accounts": summary["migrated_accounts"],
            "disabled_accounts": summary["disabled_accounts"],
            "skipped_busy": summary["skipped_busy"],
            **_proxies_payload(),
        }

    return await asyncio.to_thread(_run)


# ------------------------- Admin: invite friends -------------------------
INVITE_BATCH_JITTER = (1.0, 2.5)


def _flatten_invite_item(acc: dict, ok: bool = True, error: str | None = None,
                         cached: bool = False) -> dict:
    inv = acc.get("invite") if isinstance(acc.get("invite"), dict) else {}
    return {
        "id": acc.get("id"),
        "label": acc.get("label") or acc.get("id"),
        "enabled": acc.get("enabled", True),
        "ok": ok if error is None else False,
        "cached": cached,
        "invite_state": inv.get("invite_state"),
        "code": inv.get("code"),
        "uses_remaining": inv.get("uses_remaining"),
        "use_count": inv.get("use_count"),
        "max_uses": inv.get("max_uses"),
        "has_redeemed_invite_code": inv.get("has_redeemed_invite_code"),
        "invite_link": inv.get("invite_link") or ("https://muse.ai/join" if inv else None),
        "share_text": inv.get("share_text"),
        "reward": inv.get("reward"),
        "checked_at": inv.get("checked_at"),
        "error": error,
    }


def _has_cached_invite(acc: dict | None) -> bool:
    inv = acc.get("invite") if isinstance(acc, dict) else None
    return isinstance(inv, dict) and bool(inv.get("checked_at"))


def _is_invite_available(item: dict) -> bool:
    code = str(item.get("code") or "").strip()
    if not code:
        return False
    if str(item.get("invite_state") or "").upper() == "EXHAUSTED":
        return False
    rem = item.get("uses_remaining")
    if rem is not None and int(rem) <= 0:
        return False
    return True


def _fetch_account_invite_sync(aid: str, force: bool = False) -> dict:
    acc = store.get_account(aid)
    if not acc:
        raise HTTPException(404, "Account not found")
    if not force and _has_cached_invite(acc):
        return {
            "ok": True,
            "cached": True,
            "id": aid,
            "label": acc.get("label") or aid,
            "enabled": acc.get("enabled", True),
            "invite": acc["invite"],
        }
    if not acc.get("cookies"):
        return {
            "ok": False,
            "cached": False,
            "id": aid,
            "label": acc.get("label") or aid,
            "enabled": acc.get("enabled", True),
            "invite": acc.get("invite"),
            "error": "Account has no valid cookies",
        }
    try:
        with _account_operation(aid) as locked_acc:
            res = engine.fetch_invite_http(
                locked_acc["cookies"],
                locked_acc.get("cookies_exp"),
                proxy=_account_proxy(locked_acc),
            )
            updates: dict[str, Any] = {"invite": res["invite"]}
            if res.get("rotated"):
                updates["cookies"] = res["cookies"]
                updates["cookies_exp"] = res["cookies_exp"]
            updated = store.update_account(aid, **updates) or locked_acc
            return {
                "ok": True,
                "cached": False,
                "id": aid,
                "label": updated.get("label") or aid,
                "enabled": updated.get("enabled", True),
                "invite": res["invite"],
            }
    except HTTPException as exc:
        return {
            "ok": False,
            "cached": False,
            "busy": exc.status_code == 409,
            "id": aid,
            "label": acc.get("label") or aid,
            "enabled": acc.get("enabled", True),
            "invite": acc.get("invite"),
            "error": str(exc.detail),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "cached": False,
            "id": aid,
            "label": acc.get("label") or aid,
            "enabled": acc.get("enabled", True),
            "invite": acc.get("invite"),
            "error": str(exc),
        }


def _invite_export_items(
    only_available: bool = False,
    refresh: bool = False,
    force: bool = False,
    account_id: str = "",
) -> list[dict]:
    target_aid = str(account_id or "").strip()
    if target_aid:
        one = store.get_account(target_aid)
        if not one:
            raise HTTPException(404, "Account not found")
        accounts_snapshot = [one]
    else:
        accounts_snapshot = list(store.accounts)

    items: list[dict] = []
    fetched_live = 0
    for a in accounts_snapshot:
        aid = a["id"]
        err = None
        row_ok = True
        cached = False
        if refresh:
            needs_live = force or not _has_cached_invite(a)
            if needs_live and fetched_live > 0:
                lo, hi = INVITE_BATCH_JITTER
                if hi > 0:
                    time.sleep(random.uniform(lo, hi))
            res = _fetch_account_invite_sync(aid, force=force)
            row_ok = bool(res.get("ok"))
            cached = bool(res.get("cached"))
            err = res.get("error")
            if not cached and not err:
                fetched_live += 1
        fresh_acc = store.get_account(aid) or a
        row = _flatten_invite_item(fresh_acc, ok=row_ok, error=err, cached=cached or not refresh)
        if only_available and not _is_invite_available(row):
            continue
        items.append(row)
    return items


@app.post("/admin/accounts/{aid}/invite")
async def fetch_account_invite(aid: str, force: bool = False, _=Depends(auth)):
    acc = store.get_account(aid)
    if not acc:
        raise HTTPException(404, "Account not found")
    if not force and _has_cached_invite(acc):
        return {
            "ok": True,
            "cached": True,
            "id": aid,
            "label": acc.get("label") or aid,
            "enabled": acc.get("enabled", True),
            "invite": acc["invite"],
        }
    if not acc.get("cookies"):
        raise HTTPException(400, "Account has no cookies")
    res = await asyncio.to_thread(_fetch_account_invite_sync, aid, force)
    if not res.get("ok"):
        status = 409 if res.get("busy") else 502
        raise HTTPException(status, res.get("error") or "Failed to fetch invite code")
    return res


@app.post("/admin/invites/refresh")
async def refresh_all_invites(force: bool = False, only_available: bool = False, _=Depends(auth)):
    items = await asyncio.to_thread(
        _invite_export_items, only_available=only_available, refresh=True, force=force
    )
    eligible_count = sum(1 for item in items if _is_invite_available(item))
    return {"ok": True, "count": len(items), "eligible_count": eligible_count, "items": items}


@app.get("/admin/invites/export")
async def export_invites(
    format: Literal["json", "csv", "txt", "codes"] = "txt",
    only_available: bool = False,
    refresh: bool = False,
    force: bool = False,
    account_id: str = "",
    _=Depends(auth),
):
    items = await asyncio.to_thread(
        _invite_export_items,
        only_available=only_available,
        refresh=refresh,
        force=force,
        account_id=account_id,
    )
    eligible_count = sum(1 for item in items if _is_invite_available(item))
    if format == "json":
        return {
            "exported_at": int(time.time()),
            "count": len(items),
            "eligible_count": eligible_count,
            "items": items,
        }
    if format == "codes":
        lines = [str(item["code"]) for item in items if item.get("code")]
        body = ("\n".join(lines) + "\n") if lines else ""
        return Response(
            content=body,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="muse2api-invite-codes.txt"'},
        )
    if format == "txt":
        lines = []
        for item in items:
            code = item.get("code") or "-"
            rem = item.get("uses_remaining")
            mx = item.get("max_uses")
            usage = f"{rem}/{mx}" if rem is not None and mx is not None else "-"
            state = item.get("invite_state") or ("ERROR" if item.get("error") else "UNKNOWN")
            link = item.get("invite_link") or "https://muse.ai/join"
            lines.append(f"{item['label']} | {code} | {usage} | {state} | {link}")
        body = ("\n".join(lines) + "\n") if lines else ""
        return Response(
            content=body,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="muse2api-invites.txt"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "label", "enabled", "invite_state", "code",
        "uses_remaining", "use_count", "max_uses",
        "has_redeemed_invite_code", "invite_link", "checked_at",
    ])
    for item in items:
        writer.writerow([
            item.get("id") or "",
            item.get("label") or "",
            item.get("enabled", True),
            item.get("invite_state") or "",
            item.get("code") or "",
            "" if item.get("uses_remaining") is None else item.get("uses_remaining"),
            "" if item.get("use_count") is None else item.get("use_count"),
            "" if item.get("max_uses") is None else item.get("max_uses"),
            "" if item.get("has_redeemed_invite_code") is None else item.get("has_redeemed_invite_code"),
            item.get("invite_link") or "",
            "" if item.get("checked_at") is None else item.get("checked_at"),
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="muse2api-invites.csv"'},
    )


# ------------------------- Admin: access info / API key -------------------------
def _public_base() -> str:
    if CFG.public_base:
        return CFG.public_base.rstrip("/")
    return tunnel_mgr.active_public_url()


class TunnelConfigRequest(BaseModel):
    mode: Literal["quick", "domain"] | None = None
    hostname: str | None = None
    allow_remote_admin: bool | None = None
    auto_start: bool | None = None


@app.get("/admin/tunnel")
def admin_get_tunnel(_=Depends(auth)):
    return tunnel_mgr.status()


@app.put("/admin/tunnel/config")
def admin_update_tunnel_config(req: TunnelConfigRequest, _=Depends(auth)):
    try:
        return tunnel_mgr.update_config(
            mode=req.mode,
            hostname=req.hostname,
            allow_remote_admin=req.allow_remote_admin,
            auto_start=req.auto_start,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/admin/tunnel/start")
async def admin_start_tunnel(req: TunnelConfigRequest | None = Body(default=None), _=Depends(auth)):
    payload = req or TunnelConfigRequest()
    try:
        return await asyncio.to_thread(
            tunnel_mgr.start,
            mode=payload.mode,
            hostname=payload.hostname,
            allow_remote_admin=payload.allow_remote_admin,
            auto_start=payload.auto_start,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/admin/tunnel/stop")
async def admin_stop_tunnel(_=Depends(auth)):
    return await asyncio.to_thread(tunnel_mgr.stop)


@app.post("/admin/tunnel/cf-login")
async def admin_tunnel_cf_login(_=Depends(auth)):
    return await asyncio.to_thread(tunnel_mgr.start_cf_login)


@app.post("/admin/tunnel/cf-login/cancel")
async def admin_tunnel_cf_login_cancel(_=Depends(auth)):
    return await asyncio.to_thread(tunnel_mgr.cancel_cf_login)


@app.post("/admin/tunnel/cf-logout")
async def admin_tunnel_cf_logout(_=Depends(auth)):
    return await asyncio.to_thread(tunnel_mgr.logout_cf)


@app.get("/admin/apikey")
def get_apikey(_=Depends(auth)):
    base = _public_base()
    base_url = f"{base}/v1" if base else ""
    return {"api_key": CFG.api_key, "base_url": base_url,
            "models_url": f"{base}/v1/models" if base else "",
            "media_url": f"{base}/v1/media/{{name}}" if base else "/v1/media/{name}"}


@app.post("/admin/apikey/rotate")
def rotate_apikey(_=Depends(auth)):
    """Generate a new API key, write it to .env and apply it immediately (no restart)."""
    import secrets
    new_key = "m2a_" + secrets.token_hex(24)
    old = CFG.api_key
    CFG.api_key = new_key
    _persist_env("MUSE2API_KEY", new_key)
    return {"ok": True, "api_key": new_key, "previous": old,
            "message": "New API key active, previous key invalidated"}


def _persist_env(key: str, value: str):
    """Write config back to .env (other lines kept, atomic replace)."""
    os.makedirs(CFG.base_dir, exist_ok=True)
    path = os.path.join(CFG.base_dir, ".env")
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    found = False
    for i, ln in enumerate(lines):
        if ln.strip().startswith(key + "="):
            lines[i] = f"{key}={value}"
            found = True
    if not found:
        lines.append(f"{key}={value}")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip() + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


# ------------------------- Admin: tasks / queue / media -------------------------
def _enrich_task_live(t: dict, flow_jobs: dict[str, dict]) -> dict:
    """Overlay live Flow bridge queued/running state & assigned profile onto an active Flow task."""
    live = flow_jobs.get(t.get("id") or "")
    if not live:
        return t
    # Once processing, a failover wait on the bridge does not send the task back to queued.
    state = "processing" if live.get("state") == "running" or t.get("status") == "processing" else "queued"
    started = live.get("started_at")
    created = t.get("created_at") or live.get("queued_at") or time.time()
    queue_elapsed = max(0.0, (started - created)) if started else max(0.0, time.time() - created)
    return {
        **t,
        "status": state,
        "profile": live.get("profile") or t.get("profile"),
        "started_at": started,
        "queue_elapsed": round(queue_elapsed, 1),
    }


@app.get("/admin/queue")
async def admin_queue(_=Depends(auth)):
    """Real-time snapshot of incoming API queue across Google Flow bridge and Muse engine."""
    flow = await _run_flow_thread(_flow_bridge_status)
    flow_jobs = flow.get("jobs_by_task_id") if isinstance(flow.get("jobs_by_task_id"), dict) else {}

    with ACCOUNT_POOL.cond:
        busy = set(ACCOUNT_POOL.busy_accounts)
    counts = store.ready_counts(busy)
    rh = rust_bridge.health(CFG, timeout=0.3)

    all_tasks = store.snapshot_tasks()
    active_requests: list[dict] = []
    muse_queued = 0
    muse_processing = 0
    for t in all_tasks:
        st = t.get("status")
        if st not in ("queued", "processing"):
            continue
        item = _enrich_task_live(t, flow_jobs)
        if item.get("source") != "flow":
            if item.get("status") == "queued":
                muse_queued += 1
            else:
                muse_processing += 1
        active_requests.append({
            "id": item.get("id"),
            "kind": item.get("kind") or "image",
            "model": item.get("model") or ("flow-video" if item.get("source") == "flow" and item.get("kind") == "video"
                                           else "flow-image" if item.get("source") == "flow"
                                           else f"muse-{item.get('kind') or 'image'}"),
            "source": item.get("source") or ("flow" if item.get("profile") else "muse"),
            "endpoint": item.get("endpoint") or "",
            "status": item.get("status"),
            "profile": item.get("profile"),
            "account": item.get("account"),
            "prompt": (item.get("prompt") or "")[:200],
            "created_at": item.get("created_at"),
            "started_at": item.get("started_at"),
            "queue_elapsed": item.get("queue_elapsed"),
        })

    # Show actively running items first, then queued items in strict FIFO arrival order.
    active_requests.sort(key=lambda r: (0 if r["status"] == "processing" else 1, r.get("created_at") or 0))
    return {
        "updated_at": time.time(),
        "flow": {
            "available": bool(flow.get("available")),
            "error": flow.get("error"),
            "pool": flow.get("pool"),
            "spaces": flow.get("spaces"),
        },
        "muse": {
            "accounts": counts["enabled"],
            "busy_accounts": len(busy),
            "idle_image_accounts": max(0, counts["idle_image"] - muse_queued),
            "idle_video_accounts": max(0, counts["idle_video"] - muse_queued),
            "queued_tasks": muse_queued,
            "processing_tasks": muse_processing,
            "max_concurrency": getattr(CFG, "max_concurrency", 0),
            "rust_active_tasks": (rh or {}).get("active_tasks", 0),
        },
        "active_requests": active_requests,
    }


@app.get("/admin/tasks")
async def admin_tasks(limit: int = 50, _=Depends(auth)):
    tasks = store.list_tasks(limit)
    has_active_flow = any(t.get("source") == "flow" and t.get("status") in ("queued", "processing") for t in tasks)
    if has_active_flow:
        flow = await _run_flow_thread(_flow_bridge_status)
        flow_jobs = flow.get("jobs_by_task_id") if isinstance(flow.get("jobs_by_task_id"), dict) else {}
        if flow_jobs:
            tasks = [_enrich_task_live(t, flow_jobs) for t in tasks]
    return {"tasks": tasks}


@app.delete("/admin/tasks/{tid}")
def del_task(tid: str, _=Depends(auth)):
    if not store.delete_task(tid):
        raise HTTPException(404, "Task not found")
    return {"deleted": True}


@app.post("/admin/tasks/clear")
def clear_tasks(payload: dict = Body(default={}), _=Depends(auth)):
    return {"removed": store.clear_tasks(int(payload.get("keep") or 0))}


@app.get("/admin/media")
def admin_media(_=Depends(auth)):
    d = CFG.media_dir
    items = []
    if os.path.isdir(d):
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if not os.path.isfile(p):
                continue
            ext = os.path.splitext(name)[1].lower()
            stat = os.stat(p)
            is_video = ext in VIDEO_FORMATS
            item = {"name": name, "url": media_url(name), "bytes": stat.st_size,
                    "mtime": int(stat.st_mtime), "kind": "video" if is_video else "image"}
            if is_video:
                from urllib.parse import quote
                item["thumbnail_url"] = f"/v1/media/{quote(name, safe='')}/thumbnail?v={source_version(stat)}"
            items.append(item)
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return {"media": items, "count": len(items)}


@app.post("/admin/media/delete")
def delete_media(payload: dict = Body(default={}), _=Depends(auth)):
    names = payload.get("names", [])
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list):
        raise HTTPException(400, "names must be an array of filenames")
    d = CFG.media_dir
    removed = 0
    errors = []
    for name in names:
        if not isinstance(name, str) or "/" in name or "\\" in name or ".." in name:
            errors.append(f"Invalid filename: {name}")
            continue
        p = os.path.join(d, name)
        if os.path.isfile(p):
            try:
                os.remove(p)
                _clear_media_thumbnail(name)
                removed += 1
            except OSError as e:
                errors.append(f"{name}: {str(e)}")
    return {"removed": removed, "errors": errors}


@app.delete("/admin/media/{name}")
def delete_single_media(name: str, _=Depends(auth)):
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(400, "Invalid filename")
    p = os.path.join(CFG.media_dir, name)
    if not os.path.isfile(p):
        raise HTTPException(404, "File not found")
    try:
        os.remove(p)
        _clear_media_thumbnail(name)
        return {"status": "ok", "deleted": name}
    except OSError as e:
        raise HTTPException(500, f"Delete failed: {e}")


# ------------------------- Frontend pages -------------------------
def _admin_html() -> str:
    p = os.path.join(BASE_DIR, "admin.html")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ("<!doctype html><meta charset=utf-8><body style='background:#0b0f19;"
                "color:#e6e8ee;font-family:system-ui;padding:40px'>"
                "<h2>muse2api</h2><p>Admin UI file admin.html is missing.</p>"
                "<p>Available API endpoints: <code>/v1/images/generations</code>, "
                "<code>/v1/videos</code></p></body>")


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse(_admin_html(), headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})


@app.get("/admin", response_class=HTMLResponse)
def admin_page():
    return HTMLResponse(_admin_html(), headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})


# ------------------------- Web-streamed guided login -------------------------
def _guided_login_html() -> str:
    p = os.path.join(BASE_DIR, "guided_login.html")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return "<!doctype html><meta charset=utf-8><body>guided_login.html missing</body>"


@app.get("/admin/guided-login/capabilities")
def guided_login_capabilities(_=Depends(auth)):
    return guided_login_manager.get_capabilities(CFG.chromium)


@app.post("/admin/guided-login/start")
async def guided_login_start(
    payload: GuidedLoginStartRequest = Body(default_factory=GuidedLoginStartRequest),
    _=Depends(auth),
):
    label = str(payload.label or "").strip()
    account_id = str(payload.account_id or "").strip()
    existing = store.get_account(account_id) if account_id else None
    if account_id and not existing:
        raise HTTPException(400, f"Account not found: {account_id}")

    mode = payload.proxy_mode
    if mode is None:
        if payload.proxy is not None:
            mode = "proxy"
        elif existing and existing.get("proxy"):
            mode = "account"
        else:
            mode = "default"

    effective_proxy: dict | None = None
    should_save_proxy = False
    if mode == "account":
        if not (existing and existing.get("proxy")):
            raise HTTPException(400, "Selected account has no saved proxy")
        _assert_proxy_server_eligible(existing["proxy"].get("server"))
        effective_proxy = dict(existing["proxy"])
    elif mode == "proxy":
        if payload.proxy_pool_id:
            pool_entry = proxy_pool.get_entry(str(payload.proxy_pool_id))
            if not pool_entry:
                raise HTTPException(404, "Pool proxy not found")
            if not is_proxy_quality_eligible(pool_entry):
                raise HTTPException(400, "Selected pool proxy failed IP quality check or is disabled")
            resolved = proxy_pool.resolve_proxy_config(str(payload.proxy_pool_id))
            if not resolved:
                raise HTTPException(404, "Pool proxy not found")
            effective_proxy = resolved
            should_save_proxy = bool(payload.save_proxy)
        else:
            if payload.proxy is None:
                raise HTTPException(400, "Proxy URL is required")
            effective_proxy = payload.proxy.configuration(existing.get("proxy") if existing else None)
            _assert_proxy_server_eligible(effective_proxy.get("server"))
            should_save_proxy = bool(payload.save_proxy)

    max_per_proxy = proxy_pool.max_accounts_per_proxy
    if should_save_proxy and effective_proxy:
        with ACCOUNT_POOL.cond:
            prev_server = (existing.get("proxy") or {}).get("server") if existing else None
            if prev_server != effective_proxy.get("server"):
                cap_err = proxy_capacity_error(
                    store.accounts,
                    effective_proxy,
                    exclude_account_id=account_id or None,
                    limit=max_per_proxy,
                )
                if cap_err:
                    raise HTTPException(409, cap_err)

    try:
        return await guided_login_manager.start_session(
            store=store,
            label=label,
            account_id=account_id,
            timeout=payload.timeout,
            headless=payload.headless,
            configured_chromium=CFG.chromium,
            proxy=effective_proxy,
            save_proxy=should_save_proxy,
            max_accounts_per_proxy=max_per_proxy,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.get("/admin/guided-login/status/{session_id}")
def guided_login_status(session_id: str, _=Depends(auth)):
    session = guided_login_manager.get_status(session_id)
    if session is None:
        raise HTTPException(404, "Guided login session not found")
    return session


@app.post("/admin/accounts/{aid}/open-browser")
async def open_account_browser(
    aid: str,
    payload: OpenAccountBrowserRequest = Body(default_factory=OpenAccountBrowserRequest),
    _=Depends(auth),
):
    """Open an interactive remote Chromium session pre-loaded with this account's cookies and proxy."""
    acc = store.get_account(aid)
    if not acc:
        raise HTTPException(404, "Account not found")
    start_url = str(payload.start_url or "").strip()
    if start_url and not start_url.startswith("https://"):
        raise HTTPException(400, "start_url must use https://")
    effective_proxy = dict(acc["proxy"]) if acc.get("proxy") else None
    try:
        return await guided_login_manager.start_session(
            store=store,
            label=str(acc.get("label") or "").strip() or aid,
            account_id=aid,
            timeout=payload.timeout,
            headless=True,
            configured_chromium=CFG.chromium,
            proxy=effective_proxy,
            save_proxy=False,
            start_url=start_url or "https://muse.ai/",
            mode="browse",
            initial_cookies=dict(acc.get("cookies") or {}),
            initial_cookies_exp=dict(acc.get("cookies_exp") or {}),
        )
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/admin/guided-login/sync/{session_id}")
async def guided_login_sync(session_id: str, close: bool = False, _=Depends(auth)):
    if guided_login_manager.get_status(session_id) is None:
        raise HTTPException(404, "Guided login session not found")
    return await guided_login_manager.sync_session_cookies(session_id, close_after=close)


@app.post("/admin/guided-login/cancel/{session_id}")
async def guided_login_cancel(session_id: str, _=Depends(auth)):
    cancelled = await guided_login_manager.cancel_session(session_id)
    if not cancelled:
        raise HTTPException(404, "Guided login session not found")
    return {"ok": True, "status": "cancelled"}


@app.get("/guided-login/{session_id}", response_class=HTMLResponse)
def guided_login_page(session_id: str, token: str = ""):
    if not guided_login_manager.verify_session_token(session_id, token):
        raise HTTPException(403, "Guided login link invalid or expired")
    return HTMLResponse(
        _guided_login_html(),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.websocket("/admin/guided-login/ws/{session_id}")
async def guided_login_ws(websocket: WebSocket, session_id: str):
    token = websocket.query_params.get("token", "")
    if not guided_login_manager.verify_session_token(session_id, token):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    await guided_login_manager.attach_viewer(session_id, websocket)
    try:
        while True:
            msg = await websocket.receive_json()
            await guided_login_manager.handle_viewer_message(session_id, msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        guided_login_manager.detach_viewer(session_id, websocket)


# ------------------------- Batch auto import (email|pass|2fa) -------------------------
def _auto_import_http_test_sync(aid: str) -> dict[str, Any]:
    acc = store.get_account(aid)
    if not acc:
        return {"ok": False, "message": "Account not found"}
    if (acc.get("proxy") or {}).get("server"):
        try:
            res = test_account_proxy(aid, None, None)
            return {
                "ok": bool(res.get("ok")),
                "proxy_reachable": res.get("proxy_reachable"),
                "exit_ip": res.get("exit_ip"),
                "session_ok": res.get("session_ok"),
                "workspace_status": res.get("workspace_status"),
                "message": str(res.get("message") or ""),
            }
        except HTTPException as exc:
            return {"ok": False, "message": str(exc.detail)}
    with _account_operation(aid) as current:
        try:
            checked = engine.renew_session_http(
                current.get("cookies") or {},
                current.get("cookies_exp"),
                wake_vm=False,
                proxy=None,
            )
            return {
                "ok": True,
                "proxy_reachable": None,
                "session_ok": True,
                "workspace_status": checked.get("status"),
                "message": "Muse session valid (default network)",
            }
        except MuseAuthError:
            return {"ok": False, "session_ok": False, "message": "Muse session authentication failed"}
        except MuseSessionUnavailable as exc:
            _persist_session_cookies(aid, exc.cookies, exc.cookies_exp)
            return {"ok": False, "session_ok": False, "message": str(exc)[:200]}
        except (MuseProxyError, MuseGenerationError) as exc:
            return {"ok": False, "session_ok": False, "message": str(exc)[:200]}


async def _auto_import_http_test(aid: str) -> dict[str, Any]:
    return await asyncio.to_thread(_auto_import_http_test_sync, aid)


async def _auto_import_browser_test(aid: str) -> dict[str, Any]:
    try:
        res = await test_account(aid, None)
    except HTTPException as exc:
        return {"ok": False, "message": str(exc.detail)}
    if isinstance(res, JSONResponse):
        try:
            data = json.loads(bytes(res.body).decode("utf-8"))
        except Exception:  # noqa: BLE001
            data = {"ok": False, "message": "Failed to parse test response"}
    else:
        data = res if isinstance(res, dict) else {"ok": False, "message": "Unexpected test response format"}
    quota = data.get("quota") if isinstance(data.get("quota"), dict) else None
    return {
        "ok": bool(data.get("ok")),
        "message": str(data.get("message") or ""),
        "quota_found": bool(quota and quota.get("found")),
        "weekly_used_pct": quota.get("weekly_used_pct") if quota else None,
        "plan": quota.get("plan") if quota else None,
        "quota_error": data.get("quota_error"),
    }


def _read_import_lines(secret: SecretStr) -> str:
    raw = secret.get_secret_value()
    if len(raw) > 200000:
        raise HTTPException(413, "Payload too large, import in smaller batches")
    return raw


@app.post("/admin/auto-import/parse")
def auto_import_parse(payload: AutoImportParseRequest, _=Depends(auth)):
    raw = _read_import_lines(payload.lines)
    creds, errors = parse_import_lines(raw)
    existing_accounts = list(store.accounts)
    preview = []
    for c in creds:
        matched = find_existing_account_by_label(existing_accounts, c.email)
        preview.append({
            "line": c.line,
            "email": c.email,
            "has_2fa": c.has_2fa,
            "proxy": public_proxy(c.proxy),
            "existing_id": matched["id"] if matched else None,
        })
        c.wipe()
    return {"count": len(preview), "items": preview, "errors": errors}


@app.post("/admin/auto-import/start")
async def auto_import_start(payload: AutoImportStartRequest, _=Depends(auth)):
    raw = _read_import_lines(payload.lines)
    creds, errors = parse_import_lines(raw)
    if errors:
        for c in creds:
            c.wipe()
        first = errors[0]
        raise HTTPException(400, f"Line {first['line']}: {first['error']}")
    if not creds:
        raise HTTPException(400, "No valid account lines found")
    try:
        return await auto_import_manager.start_job(
            creds=creds,
            store=store,
            proxy_pool=proxy_pool,
            guided_manager=guided_login_manager,
            http_test_fn=_auto_import_http_test,
            browser_test_fn=_auto_import_browser_test,
            configured_chromium=CFG.chromium,
            upsert_by_label=payload.upsert_by_label,
            proxy_mode=payload.proxy_mode,
            allow_proxy_sharing=payload.allow_proxy_sharing,
            run_http_test=payload.run_http_test,
            run_browser_test=payload.run_browser_test,
            timeout=payload.timeout,
        )
    except RuntimeError as exc:
        for c in creds:
            c.wipe()
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        for c in creds:
            c.wipe()
        raise HTTPException(400, str(exc)) from None


@app.get("/admin/auto-import/latest")
def auto_import_latest(_=Depends(auth)):
    return {"job": auto_import_manager.get_latest_job()}


@app.get("/admin/auto-import/status/{job_id}")
def auto_import_status(job_id: str, _=Depends(auth)):
    job = auto_import_manager.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Auto-import job not found")
    return job


@app.get("/admin/auto-import/screenshot/{job_id}/{index}")
def auto_import_screenshot(job_id: str, index: int, _=Depends(auth)):
    path = auto_import_manager.get_screenshot_path(job_id, index, CFG.data_dir)
    if not path:
        raise HTTPException(404, "Error screenshot not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/admin/auto-import/resume/{job_id}")
def auto_import_resume(job_id: str, _=Depends(auth)):
    job = auto_import_manager.resume_current(job_id)
    if job is None:
        raise HTTPException(404, "No running job to resume")
    return job


@app.post("/admin/auto-import/skip/{job_id}")
async def auto_import_skip(job_id: str, _=Depends(auth)):
    job = await auto_import_manager.skip_current(job_id, guided_login_manager)
    if job is None:
        raise HTTPException(404, "No active account row to skip")
    return job


@app.post("/admin/auto-import/cancel/{job_id}")
async def auto_import_cancel(job_id: str, _=Depends(auth)):
    job = await auto_import_manager.cancel_job(job_id, guided_login_manager)
    if job is None:
        raise HTTPException(404, "Auto-import job not found")
    return job



# ------------------------- Account keep-alive and silent renewal -------------------------
KEEPALIVE_LOCK = asyncio.Lock()
KEEPALIVE_STATE = {
    "running": False,
    "last_run": None,
    "last_result": None,
    "next_run": None,
}


def _probe_account_sync(aid: str, check_quota: bool = False) -> dict:
    """Verify the upstream session through this account's saved route."""
    try:
        with _account_operation(aid) as acc:
            if not acc.get("cookies"):
                return {"ok": False, "id": aid, "label": acc.get("label", aid), "error": "Account has no valid cookies"}
            res = engine.renew_session_http(acc["cookies"], acc.get("cookies_exp"), wake_vm=True,
                                            **({"proxy": _account_proxy(acc)} if _account_proxy(acc) else {}))
            store.update_account(
                aid,
                cookies=res["cookies"],
                cookies_exp=res["cookies_exp"],
                ok=True if res.get("ok") else False,
                synced_at=int(time.time()),
            )
            vm_state = res.get("vm_state") or "RUNNING"
            store.touch_keepalive(
                aid, True,
                _format_keepalive_note(vm_state, bool(res.get("one_tap_renewed")), auto=True),
            )
            quota = acc.get("quota")
            now_ts = int(time.time())
            need_http_quota = bool(
                check_quota
                or (
                    res.get("vm_id")
                    and (
                        not isinstance(quota, dict)
                        or not quota.get("found")
                        or not quota.get("weekly_reset_at")
                        or (now_ts - int(quota.get("checked_at") or 0)) >= 1800
                        or int(quota.get("weekly_reset_at") or 0) <= now_ts
                    )
                )
            )
            if need_http_quota:
                try:
                    quota = _fetch_account_quota_http(
                        aid, res["cookies"], res["cookies_exp"],
                        proxy=_account_proxy(acc), timeout=8.0,
                    )
                except Exception as qe:  # noqa: BLE001
                    log.debug("HTTP silent quota refresh of account %s skipped: %s", aid, qe)
                    if check_quota and GEN_LOCK.acquire(blocking=False):
                        try:
                            engine.start()
                            quota = engine.quota(res["cookies"], res["cookies_exp"],
                                                 account_id=aid)
                            if not quota.get("found"):
                                raise MuseGenerationError("Could not read quota from Muse, kept previous cache")
                            quota["checked_at"] = int(time.time())
                            store.update_account(aid, quota=quota)
                        except Exception as bqe:  # noqa: BLE001
                            log.warning("failed to read quota of account %s: %s", aid, bqe)
                        finally:
                            GEN_LOCK.release()
            updated = store.get_account(aid) or {}
            updated_exp = updated.get("cookies_exp") or {}
            return {
                "ok": True,
                "id": aid,
                "label": acc.get("label", aid),
                "vm_id": res.get("vm_id"),
                "vm_state": vm_state,
                "wake_ok": res.get("wake_ok"),
                "one_tap_renewed": bool(res.get("one_tap_renewed")),
                "expires_at": updated.get("expires_at"),
                "sess_expires_at": updated_exp.get("hatch_sess"),
                "onetap_expires_at": updated_exp.get("__Host-hatch_one_tap"),
                "quota": quota,
            }
    except HTTPException as exc:
        return {"ok": False, "id": aid, "busy": exc.status_code == 409, "error": str(exc.detail)}
    except MuseAuthError as exc:
        store.touch_keepalive(aid, False, f"Keep-alive auth failed: {str(exc)[:200]}")
        return {"ok": False, "id": aid, "error": str(exc)}
    except MuseSessionUnavailable as exc:
        _persist_session_cookies(aid, exc.cookies, exc.cookies_exp)
        store.touch_keepalive(aid, None, f"Keep-alive unconfirmed (status kept): {str(exc)[:200]}")
        return {"ok": False, "id": aid, "error": str(exc), "cookies_rotated": exc.rotated}
    except Exception as exc:
        store.touch_keepalive(aid, None, f"Keep-alive unconfirmed (status kept): {str(exc)[:200]}")
        return {"ok": False, "id": aid, "error": str(exc)}


async def run_keepalive_all(force: bool = False) -> dict:
    """Run account keep-alive: force=True refreshes all enabled accounts, otherwise expiring/unchecked ones, keeping VMs warm."""
    async with KEEPALIVE_LOCK:
        now = int(time.time())
        KEEPALIVE_STATE["running"] = True
        KEEPALIVE_STATE["last_run"] = now
        results = []
        skipped = []

        try:
            include_disabled = getattr(CFG, "keepalive_disabled_accounts", False)
            accounts = [a for a in store.list_accounts() if include_disabled or a.get("enabled", True)]
            for a in accounts:
                aid = a["id"]
                label = a.get("label", aid)
                exp_at = a.get("expires_at")
                last_ka = a.get("last_keepalive") or 0

                needs_run = (
                    force
                    or not last_ka
                    or bool(a.get("one_tap_due"))
                    or ((now - last_ka) > 6 * 3600 and
                        (not exp_at or exp_at - now < 36 * 3600 or
                         a.get("ok") is not True))
                )
                if not needs_run:
                    skipped.append({"id": aid, "label": label, "reason": "session still valid and recently kept alive"})
                    continue

                log.info("[Auto keep-alive] silently renewing and waking the VM for account %s (%s)...", label, aid)
                res = await asyncio.to_thread(_probe_account_sync, aid, False)
                results.append(res)
                log.info("[Auto keep-alive] account %s result: ok=%s expires_at=%s", label, res.get("ok"), res.get("expires_at"))
                await asyncio.sleep(0.5)

            summary = {
                "checked_at": now,
                "refreshed_count": len(results),
                "refreshed": results,
                "skipped_count": len(skipped),
                "skipped": skipped,
            }
            KEEPALIVE_STATE["last_result"] = summary
            KEEPALIVE_STATE["next_run"] = now + 900
            return summary
        finally:
            KEEPALIVE_STATE["running"] = False


def _warmup_browser_sync():
    """Warm the browser and the first available account's WebSocket tunnel in the background so the first request after restart is fast."""
    if getattr(CFG, "transport", "auto") != "browser":
        return
    if getattr(engine, "current_acc_id", None) and engine.page is not None:
        return
    if not GEN_LOCK.acquire(blocking=False):
        return
    acc = None
    try:
        acc = ACCOUNT_POOL.acquire(rotate=False, timeout=0.1, record_use=False)
        log.info("[Browser warm-up] warming a standby tab for account %s (%s) in the background...", acc.get("label"), acc["id"])
        _bind_account_proxy(acc)
        refreshed = _renew_and_persist(acc["id"], wake_vm=True, force=False) or acc
        engine.start()
        engine.ensure_page(refreshed["cookies"], refreshed.get("cookies_exp"), account_id=acc["id"])
        log.info("[Browser warm-up] standby tab and WebSocket ready for account %s (%s)", acc.get("label"), acc["id"])
    except Exception as exc:  # noqa: BLE001
        log.warning("[Browser warm-up] failed: %s", exc)
    finally:
        # Warmup runs in a worker thread; do not retain its account reservation or page.
        engine.close_current_page()
        _clear_account_proxy()
        if acc:
            ACCOUNT_POOL.release(acc["id"])
        GEN_LOCK.release()


def _cleanup_storage_sync() -> dict:
    """Periodically reclaim leftover temp download dirs and delete media older than the optional MUSE2API_MEDIA_RETENTION_DAYS."""
    now = time.time()
    removed_temp = 0
    removed_media = 0
    dl_ttl = getattr(CFG, "download_temp_ttl", 7200) or 7200
    if os.path.isdir(CFG.download_dir):
        for name in os.listdir(CFG.download_dir):
            p = os.path.join(CFG.download_dir, name)
            try:
                if now - os.stat(p).st_mtime > dl_ttl:
                    if os.path.isdir(p):
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        os.remove(p)
                    removed_temp += 1
            except OSError:
                pass
    retention_days = getattr(CFG, "media_retention_days", 0) or 0
    if retention_days > 0 and os.path.isdir(CFG.media_dir):
        cutoff = now - retention_days * 86400
        for name in os.listdir(CFG.media_dir):
            p = os.path.join(CFG.media_dir, name)
            try:
                if os.path.isfile(p) and os.stat(p).st_mtime < cutoff:
                    os.remove(p)
                    _clear_media_thumbnail(name)
                    removed_media += 1
            except OSError:
                pass
    if os.path.isdir(CFG.data_dir):
        for name in os.listdir(CFG.data_dir):
            if name.startswith("tmp") and len(name) >= 9:
                p = os.path.join(CFG.data_dir, name)
                try:
                    if os.path.isfile(p) and (now - os.stat(p).st_mtime) > 3600:
                        os.remove(p)
                        removed_temp += 1
                except OSError:
                    pass
    # Clean orphan thumbnails whose source media file was already deleted.
    thumb_dir = os.path.join(CFG.data_dir, "thumbnails")
    if os.path.isdir(thumb_dir) and os.path.isdir(CFG.media_dir):
        live_hashes = {hashlib.sha256(n.encode("utf-8")).hexdigest() for n in os.listdir(CFG.media_dir)}
        for tname in os.listdir(thumb_dir):
            prefix = tname.split("-", 1)[0]
            if len(prefix) == 64 and prefix not in live_hashes:
                try:
                    os.remove(os.path.join(thumb_dir, tname))
                    removed_temp += 1
                except OSError:
                    pass
    if removed_temp or removed_media:
        log.info("[Storage reclaim] removed %d temp download entries and %d expired media files", removed_temp, removed_media)
    store.flush(checkpoint=True)
    warm_pool_count()
    _trim_memory(force=True)
    return {"removed_temp": removed_temp, "removed_media": removed_media}


async def _keepalive_loop():
    """Resident daemon: checks account health every 15 minutes (48h VM keep-alive + 30d One-Tap renewal)."""
    log.info("[Auto keep-alive daemon] started, interval 15 minutes (One-Tap 30d/90d auto renewal enabled)")
    await asyncio.sleep(1)
    try:
        await asyncio.to_thread(_cleanup_storage_sync)
    except Exception:
        pass
    try:
        await asyncio.to_thread(_check_update_sync, True)
    except Exception:
        pass
    try:
        await asyncio.to_thread(_warmup_browser_sync)
    except Exception as e:  # noqa: BLE001
        log.warning("[Browser warm-up] error: %s", e)
    tick = 0
    while True:
        tick += 1
        if tick % 4 == 0:
            try:
                await asyncio.to_thread(_cleanup_storage_sync)
            except Exception:
                pass
            try:
                def _sweep_proxies():
                    proxy_pool.test_all(
                        only_enabled=True,
                        auto_disable_bad=True,
                        access_probe_cookies=_pick_access_probe_cookies(),
                    )
                    _reconcile_all_disabled_proxies()
                await asyncio.to_thread(_sweep_proxies)
            except Exception as e:  # noqa: BLE001
                log.warning("Periodic proxy IP quality sweep error: %s", e)
        try:
            await asyncio.to_thread(_check_update_sync, True)
        except Exception:
            pass
        try:
            await run_keepalive_all(force=False)
        except Exception as e:  # noqa: BLE001
            log.error("[Auto keep-alive daemon] poll error: %s", e)
        await asyncio.sleep(900)


@app.post("/admin/accounts/keepalive")
async def trigger_keepalive_all(force: bool = True, _=Depends(auth)):
    """Admin manually triggers one keep-alive renewal of all accounts."""
    if KEEPALIVE_STATE["running"]:
        return {"status": "busy", "message": "Keep-alive is already running"}
    return await run_keepalive_all(force=force)


@app.post("/admin/accounts/{aid}/keepalive")
async def trigger_keepalive_single(aid: str, _=Depends(auth)):
    """Run keep-alive renewal for one account."""
    return await asyncio.to_thread(_probe_account_sync, aid, False)


@app.get("/admin/keepalive/status")
def get_keepalive_status(_=Depends(auth)):
    """Status of the keep-alive daemon coroutine."""
    return KEEPALIVE_STATE


# ------------------------- Repo update check, notification and one-click upgrade -------------------------
REPO_SLUG = os.environ.get("MUSE2API_REPOSITORY", "HadesDev99/muse2api")
if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", REPO_SLUG):
    raise ValueError("Invalid MUSE2API_REPOSITORY")
REPO_REF = os.environ.get("MUSE2API_REPO_REF", "main")
REPO_URL = f"https://github.com/{REPO_SLUG}"
MANAGED_DEPLOYMENT = os.environ.get("MUSE2API_MANAGED_DEPLOYMENT", "0") == "1"
TRACKED_REPO_PATHS = [
    "app.py", "auto_import.py", "engine.py", "noise_client.py", "rust_bridge.py", "store.py", "cdp.py", "config.py", "proxy.py", "proxy_pool.py", "tunnel.py",
    "chat_protocol.py", "mcp_server.py", "schema_validator.py", "thread_cache.py",
    "guided_login.py", "guided_login.html",
    "generation_timing.py", "thumbnails.py", "GENERATION_QUEUE.md", "VERSION_REPORTING.md",
    "admin.html", "README.md", "version.json", "requirements.txt",
    "Dockerfile", "docker-compose.yml", ".env.example", ".gitignore",
    "LICENSE", "deploy", "rust-worker", "tools", "web",
]
_UPDATE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def _read_env_key(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    path = os.path.join(CFG.base_dir, ".env")
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f.read().splitlines():
                s = ln.strip()
                if s.startswith(key + "="):
                    return s.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def _read_local_version() -> dict:
    p = os.path.join(BASE_DIR, "version.json")
    try:
        with open(p, encoding="utf-8") as f:
            obj = json.load(f)
            if isinstance(obj, dict):
                return obj
    except Exception:
        pass
    return {"version": "1.5.0", "highlights": []}


def _installed_sha_file() -> str:
    return os.path.join(CFG.data_dir, ".installed_sha")


def _git(args: list[str], timeout: int = 30):
    import subprocess
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-c", f"safe.directory={BASE_DIR}", *args],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def _ensure_git_repo(token: str = ""):
    """Make sure BASE_DIR is initialised as a Git repo bound to HadesDev99/muse2api."""
    git_dir = os.path.join(BASE_DIR, ".git")
    remote_url = f"https://x-access-token:{token}@github.com/{REPO_SLUG}.git" if token else f"{REPO_URL}.git"
    if not os.path.isdir(git_dir):
        _git(["init", "-b", "main"])
        _git(["remote", "add", "origin", remote_url])
    else:
        _git(["remote", "set-url", "origin", remote_url])
    _git(["config", "user.name", "HadesDev99"])
    _git(["config", "user.email", "HadesDev99@users.noreply.github.com"])


def _check_update_sync(force: bool = False, _auto_upgrade: bool = False) -> dict:
    """A check is read-only. Report installed files and remote state separately."""
    now = time.time()
    if not force and _UPDATE_CACHE["data"] and now - _UPDATE_CACHE["ts"] < 90:
        return _UPDATE_CACHE["data"]
    import requests
    from urllib.parse import quote
    local = _read_local_version()
    local_version = str(local.get("version") or "unknown")
    local_sha = os.environ.get("MUSE2API_BUILD_SHA", "").strip()
    has_git = os.path.exists(os.path.join(BASE_DIR, ".git"))
    if not local_sha and has_git:
        result = _git(["rev-parse", "HEAD"])
        if result.returncode == 0:
            local_sha = result.stdout.strip()
    if not local_sha and os.path.isfile(_installed_sha_file()):
        with open(_installed_sha_file()) as f:
            local_sha = f.read().strip()
    local_sha = local_sha[:7]
    local_dirty = False
    if has_git:
        changed = _git(["status", "--porcelain", "--", *TRACKED_REPO_PATHS])
        local_dirty = changed.returncode == 0 and bool(changed.stdout.strip())
    remote_version, remote_sha, remote_commit, remote_msg, remote_time = "", "", "", "", ""
    commits, highlights, highlights_en, highlights_vi, errors = [], [], [], [], []
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "muse2api-updater"}
    token = _read_env_key("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.get(
            f"https://api.github.com/repos/{REPO_SLUG}/commits",
            params={"sha": REPO_REF, "per_page": 5}, headers=headers, timeout=6)
        response.raise_for_status()
        raw_commits = response.json()
        remote_commit = raw_commits[0]["sha"] if raw_commits else ""
        for commit in raw_commits:
            info = commit.get("commit") or {}
            commits.append({"sha": commit["sha"][:7], "message": info.get("message", "").split("\n")[0],
                            "date": (info.get("committer") or {}).get("date", ""),
                            "url": commit.get("html_url") or REPO_URL})
        if commits:
            remote_sha, remote_msg, remote_time = (commits[0][k] for k in ("sha", "message", "date"))
    except Exception:
        errors.append("Failed to fetch remote commits")
    # Pin release notes and version to the same commit as the reported remote SHA.
    try:
        response = requests.get(
            f"https://raw.githubusercontent.com/{REPO_SLUG}/{quote(remote_commit or REPO_REF, safe='')}/version.json",
            timeout=6)
        response.raise_for_status()
        remote = response.json()
        remote_version = str(remote.get("version") or "")
        highlights = list(remote.get("highlights") or [])
        highlights_en = list(remote.get("highlights_en") or [])
        highlights_vi = list(remote.get("highlights_vi") or [])
    except Exception:
        errors.append("Failed to fetch remote version")
    verified = bool(local_sha and remote_sha and remote_version)
    local_ver_t = tuple(int(x) for x in re.findall(r"\d+", local_version))
    remote_ver_t = tuple(int(x) for x in re.findall(r"\d+", remote_version))
    if local_ver_t and remote_ver_t and local_ver_t != remote_ver_t:
        has_update = remote_ver_t > local_ver_t
    else:
        has_update = bool((local_sha and remote_sha and local_sha != remote_sha) or
                          (remote_version and local_version != remote_version))
    data = {"repo_url": REPO_URL, "repo_ref": REPO_REF, "has_git": has_git,
            "local_version": local_version, "local_sha": local_sha,
            "remote_version": remote_version, "remote_sha": remote_sha, "remote_commit": remote_commit,
            "remote_msg": remote_msg, "remote_time": remote_time,
            "has_update": has_update, "up_to_date": (not has_update and not local_dirty) if verified else None,
            "local_dirty": local_dirty,
            "check_error": "; ".join(errors), "managed_deployment": MANAGED_DEPLOYMENT,
            "highlights": highlights, "highlights_en": highlights_en, "highlights_vi": highlights_vi,
            "recent_commits": commits, "checked_at": int(now)}
    _UPDATE_CACHE.update(ts=now, data=data)
    return data


def _upgrade_from_github_sync() -> dict:
    """Explicit upgrades pin one verified remote commit and preserve deployment data."""
    if MANAGED_DEPLOYMENT:
        raise HTTPException(409, "Managed image deployment, rebuild container to update")
    if GEN_LOCK.locked() or any(t.get("status") in ("queued", "processing") for t in store.snapshot_tasks()):
        raise HTTPException(409, "Tasks are still running, wait before updating")
    import requests
    import tarfile
    target = _check_update_sync(force=True, _auto_upgrade=False).get("remote_commit", "")
    if not re.fullmatch(r"[0-9a-f]{40}", target):
        raise HTTPException(502, "Could not verify remote commit, update aborted")
    upgraded_via = ""
    try:
        _ensure_git_repo(_read_env_key("GITHUB_TOKEN"))
        for command in (["fetch", "origin", REPO_REF],
                        ["checkout", "-f", target, "--", "."],
                        ["reset", "--mixed", target]):
            result = _git(command, timeout=45)
            result.check_returncode()
        upgraded_via = "git"
    except Exception as exc:
        log.warning("Git update did not finish, trying the pinned commit archive (%s)", type(exc).__name__)
    if not upgraded_via:
        response = requests.get(f"https://codeload.github.com/{REPO_SLUG}/tar.gz/{target}", timeout=60)
        if response.status_code != 200:
            raise HTTPException(502, f"Failed to download update package (HTTP {response.status_code})")
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
            for member in archive.getmembers():
                parts = member.name.split("/", 1)
                if len(parts) < 2 or not parts[1]:
                    continue
                rel = parts[1].replace("\\", "/")
                if rel.startswith("/") or ".." in rel.split("/") or rel == ".env" or rel.startswith("data/") or rel.startswith(".git/"):
                    continue
                path = os.path.join(BASE_DIR, rel)
                if member.isdir():
                    os.makedirs(path, exist_ok=True)
                elif member.isfile():
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with archive.extractfile(member) as source, open(path, "wb") as out:
                        out.write(source.read())
        upgraded_via = "tarball"
    # Record what was installed, never a newer remote HEAD observed after the download.
    with open(_installed_sha_file(), "w") as f:
        f.write(target)
    _UPDATE_CACHE["ts"] = 0.0
    status = _check_update_sync(force=True, _auto_upgrade=False)
    status["local_sha"] = target[:7]
    status["has_update"] = bool(status.get("remote_sha") and status["remote_sha"] != target[:7])
    status["up_to_date"] = not status["has_update"] if status.get("remote_sha") else None
    return {"ok": True, "via": upgraded_via, "installed_sha": target,
            "message": f"Installed version {_read_local_version().get('version')} ({target[:7]})", "status": status}


@app.get("/admin/update/check")
@app.get("/admin/repo/status")
async def admin_check_update(force: bool = False, _=Depends(auth)):
    """Lets deployed nodes check the official GitHub repo for a new version."""
    return await asyncio.to_thread(_check_update_sync, force)


@app.post("/admin/update/upgrade")
@app.post("/admin/repo/pull")
async def admin_upgrade_now(payload: dict = Body(default={}), _=Depends(auth)):
    """One click: pull the latest update from the official GitHub repo and restart gracefully."""
    res = await asyncio.to_thread(_upgrade_from_github_sync)
    restart = payload.get("restart", True) if isinstance(payload, dict) else True
    if restart:
        def _delayed_restart():
            time.sleep(0.5)
            try:
                tunnel_mgr.stop_all()
            except Exception:
                pass
            try:
                engine.stop()
            except Exception:
                pass
            os._exit(0)
        threading.Thread(target=_delayed_restart, daemon=True).start()
    return res


@app.post("/admin/repo/push")
async def admin_repo_push(payload: dict = Body(default={}), _=Depends(auth)):
    """Maintainers only: push this node's core code to GitHub (.env and data are filtered out)."""
    msg = (payload.get("message") or "").strip() or f"chore: sync update ({time.strftime('%Y-%m-%d %H:%M:%S')})"
    new_token = (payload.get("github_token") or "").strip()
    if new_token:
        _persist_env("GITHUB_TOKEN", new_token)
        os.environ["GITHUB_TOKEN"] = new_token
    token = new_token or _read_env_key("GITHUB_TOKEN")

    def _do_push():
        _ensure_git_repo(token)
        existing_paths = [p for p in TRACKED_REPO_PATHS if os.path.exists(os.path.join(BASE_DIR, p))]
        _git(["add", "--", *existing_paths])
        st = _git(["status", "--porcelain", "--", *existing_paths])
        committed = False
        if st.stdout.strip():
            c_res = _git(["commit", "-m", msg])
            if c_res.returncode != 0:
                err_c = re.sub(r"x-access-token:[^@\s]+@", "x-access-token:***@",
                               (c_res.stderr or c_res.stdout or "").strip())
                raise HTTPException(500, f"Git commit failed: {err_c[:300]}")
            committed = True
        p_res = _git(["push", "origin", "HEAD:main"], timeout=60)
        if p_res.returncode != 0:
            err = re.sub(r"x-access-token:[^@\s]+@", "x-access-token:***@",
                         (p_res.stderr or p_res.stdout or "").strip())
            raise HTTPException(500, f"Git push failed: {err[:300]}")
        _UPDATE_CACHE["ts"] = 0.0
        status = _check_update_sync(force=True)
        return {
            "ok": True,
            "committed": committed,
            "message": "Committed and pushed to GitHub",
            "status": status,
        }

    return await asyncio.to_thread(_do_push)


@app.on_event("startup")
async def _startup():
    from concurrent.futures import ThreadPoolExecutor
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=min(1024, max(32, CFG.max_concurrency + 16))))
    try:
        await asyncio.to_thread(rust_bridge.start, CFG)
    except Exception as exc:  # noqa: BLE001
        log.warning("[Rust engine] start failed: %s", exc)
    for task in list(store.tasks.values()):
        if task.get("kind") in ("image", "video") and task.get("status") in ("queued", "processing"):
            store.update_task(task["id"], status="failed", error="Interrupted by server restart, please resubmit")
    try:
        await asyncio.to_thread(proxy_pool.start_all)
    except Exception as exc:  # noqa: BLE001
        log.warning("[Proxy pool] startup initialisation failed: %s", exc)
    try:
        await asyncio.to_thread(tunnel_mgr.start_if_configured)
    except Exception as exc:  # noqa: BLE001
        log.warning("[tunnel] Auto-start error: %s", exc)
    if _seed_overload_from_tasks(store.list_tasks(200)):
        log.warning("[Parallel generation] recent tasks hit muse.ai overload, videos will start in parallel mode")
    if not CFG.api_key:
        import secrets
        new_key = "m2a_" + secrets.token_hex(24)
        CFG.api_key = new_key
        _persist_env("MUSE2API_KEY", new_key)
        log.info("\U0001F511 MUSE2API_KEY not found, generated an initial key: %s", new_key)
    asyncio.create_task(_keepalive_loop())


@app.on_event("shutdown")
def _shutdown():
    tunnel_mgr.stop_all()
    rust_bridge.stop()
    close_warm_connections()
    store.flush(checkpoint=True)
    proxy_pool.stop_all()
    engine.stop()
