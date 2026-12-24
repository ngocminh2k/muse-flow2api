"""muse2api configuration."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field

_DEFAULT_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv():
    """Load the .env file in the project root (existing environment variables are not overridden)."""
    base = os.environ.get("MUSE2API_HOME") or _DEFAULT_BASE_DIR
    env_path = os.path.join(base, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'\"")
                if k and k not in os.environ:
                    os.environ[k] = v
    except OSError:
        pass


_load_dotenv()


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


def _detect_chromium() -> str:
    """Prefer MUSE2API_CHROMIUM; if unset or missing, auto-detect an installed Chromium/Chrome."""
    configured = os.environ.get("MUSE2API_CHROMIUM", "").strip()
    if configured and (os.path.isfile(configured) or shutil.which(configured)):
        return configured
    candidates = [
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/snap/bin/chromium",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "chromium",
        "chromium-browser",
        "google-chrome",
        "chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe") if os.environ.get("LOCALAPPDATA") else "",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for c in candidates:
        if c and (os.path.isfile(c) or shutil.which(c)):
            return c
    return configured or "chromium"


@dataclass
class Config:
    base_dir: str = field(default_factory=lambda: _env("MUSE2API_HOME", _DEFAULT_BASE_DIR))
    host: str = field(default_factory=lambda: _env("MUSE2API_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(_env("MUSE2API_PORT", "18610")))

    # Browser
    chromium: str = field(default_factory=_detect_chromium)
    cdp_port: int = field(default_factory=lambda: int(_env("MUSE2API_CDP_PORT", "19210")))
    home_dir: str = field(default_factory=lambda: _env("MUSE2API_HOME_DIR", os.path.expanduser("~")))
    extra_path: str = field(default_factory=lambda: _env("MUSE2API_EXTRA_PATH", "/snap/bin"))
    site_url: str = field(default_factory=lambda: _env("MUSE2API_SITE", "https://muse.ai/"))
    login_wait: int = field(default_factory=lambda: int(_env("MUSE2API_LOGIN_WAIT", "60")))

    # Root directory for browser profiles.
    # Lesson learned: snap chromium is confined by AppArmor and can only read/write under $HOME.
    # --user-data-dir=/opt/... or /tmp/... raises no error but is silently ignored,
    # and the browser falls back to ~/snap/chromium/common/chromium.
    # So it must live under $HOME (no dot-prefixed hidden directories: the snap home interface excludes hidden files).
    profile_root: str = field(
        default_factory=lambda: _env("MUSE2API_PROFILE_ROOT",
                                     os.path.join(os.path.expanduser("~"),
                                                  "muse2api-profiles")))

    # Authentication
    api_key: str = field(default_factory=lambda: _env("MUSE2API_KEY", ""))
    admin_password: str = field(default_factory=lambda: _env("MUSE2API_ADMIN_PASSWORD", ""))

    # Public base URL (shown as the "access URL" in the admin page; empty = page uses the current domain)
    public_base: str = field(
        default_factory=lambda: _env("MUSE2API_PUBLIC_BASE", ""))

    # Origins allowed to call the import API cross-origin (used when the cookie helper script submits from muse.ai)
    cors_origins: str = field(
        default_factory=lambda: _env("MUSE2API_CORS_ORIGINS",
                                     "https://muse.ai,https://www.muse.ai"))

    # Generation
    image_timeout: int = field(default_factory=lambda: int(_env("MUSE2API_IMAGE_TIMEOUT", "240")))
    video_timeout: int = field(default_factory=lambda: int(_env("MUSE2API_VIDEO_TIMEOUT", "600")))
    chat_timeout: int = field(default_factory=lambda: int(_env("MUSE2API_CHAT_TIMEOUT", "300")))
    max_concurrency: int = field(default_factory=lambda: max(1, int(_env("MUSE2API_CONCURRENCY", "8"))))
    # Transport: auto (zero-Chromium Noise protocol first, browser fallback on errors), noise (Noise only), browser (legacy browser mode)
    transport: str = field(default_factory=lambda: (_env("MUSE2API_TRANSPORT", "auto").strip().lower() or "auto"))
    max_tasks: int = field(default_factory=lambda: max(50, int(_env("MUSE2API_MAX_TASKS", "500"))))
    rust_worker_port: int = field(default_factory=lambda: int(_env("MUSE2API_RUST_WORKER_PORT", "18619")))
    rust_worker_bin: str = field(
        default_factory=lambda: _env(
            "MUSE2API_RUST_WORKER_BIN",
            "muse-noise-worker.exe" if os.name == "nt" else "/usr/local/bin/muse-noise-worker",
        )
    )

    # Reference image inputs only accept caller-supplied data and public URLs by default.
    # Only trusted single-user deployments should set 1 to re-enable server local files or private network fetches.
    ref_image_local_files: bool = field(
        default_factory=lambda: _env("MUSE2API_REF_IMAGE_LOCAL_FILES", "0").strip() == "1")
    ref_image_private_fetch: bool = field(
        default_factory=lambda: _env("MUSE2API_REF_IMAGE_PRIVATE_FETCH", "0").strip() == "1")

    # Tool-call (function calling) protocol adapter switch, **off by default**.
    # In testing, the muse.ai assistant explicitly refuses to emit "fake tool calls" (it says it will not output
    # such JSON 'fake tool calls'), and forcing the protocol only pollutes normal answers.
    # So by default only parameter compatibility is kept (clients sending tools get no 422); nothing is injected or parsed.
    # If the target model changes behaviour, set MUSE2API_TOOL_PROTOCOL=1 to try the adapter again.
    tool_protocol: bool = field(
        default_factory=lambda: _env("MUSE2API_TOOL_PROTOCOL", "0").strip() != "0")

    # Surface Muse commentary & agent.status narration as reasoning_content / thinking blocks
    # instead of mixing internal status narration into assistant answer text.
    stream_reasoning: bool = field(
        default_factory=lambda: _env("MUSE2API_STREAM_REASONING", "1").strip() != "0")

    # Multi-turn Muse side-chat thread prefix cache & ephemeral chat cleanup
    thread_cache_enabled: bool = field(
        default_factory=lambda: _env("MUSE2API_THREAD_CACHE", "1").strip() != "0")
    thread_cache_ttl: int = field(
        default_factory=lambda: max(30, int(_env("MUSE2API_THREAD_CACHE_TTL", "600"))))
    thread_cache_max_entries: int = field(
        default_factory=lambda: max(1, int(_env("MUSE2API_THREAD_CACHE_MAX", "32"))))
    auto_delete_threads: bool = field(
        default_factory=lambda: _env("MUSE2API_AUTO_DELETE_THREADS", "1").strip() != "0")
    keep_threads: bool = field(
        default_factory=lambda: _env("MUSE2API_KEEP_THREADS", "0").strip() == "1")

    # Built-in zero-dependency MCP server (POST /mcp + mcp_server.py stdio CLI)
    mcp_enabled: bool = field(
        default_factory=lambda: _env("MUSE2API_MCP_ENABLED", "1").strip() != "0")

    # Usage estimation (off by default). The muse.ai web app returns no token counts, so usage is all 0 by default.
    # With MUSE2API_ESTIMATE_USAGE=1 the chat endpoints (/v1/chat/completions, /v1/responses, /v1/messages)
    # estimate tokens by characters: each CJK character counts 1, other characters 4 per token; the response carries
    # X-Muse2api-Usage: estimated so downstream knows it is an estimate, not upstream metering.
    estimate_usage: bool = field(
        default_factory=lambda: _env("MUSE2API_ESTIMATE_USAGE", "0").strip() == "1")

    # Keep-alive: whether to auto keep-alive disabled accounts, **off by default**.
    # When on, accounts manually disabled by the admin are still kept alive and their VM woken by the daemon,
    # but they never take part in image, video or chat rotation.
    keepalive_disabled_accounts: bool = field(
        default_factory=lambda: _env("MUSE2API_KEEPALIVE_DISABLED_ACCOUNTS", "0").strip() != "0")

    # Concurrency and proxy pool port range
    wg_port_start: int = field(default_factory=lambda: int(_env("MUSE2API_WG_PORT_START", "18801")))
    wg_port_end: int = field(default_factory=lambda: int(_env("MUSE2API_WG_PORT_END", "18820")))
    wireproxy_bin: str = field(
        default_factory=lambda: _env("MUSE2API_WIREPROXY_BIN", "")
        or shutil.which("wireproxy")
        or ("wireproxy.exe" if os.name == "nt" else "/usr/local/bin/wireproxy")
    )
    cloudflared_bin: str = field(
        default_factory=lambda: _env("MUSE2API_CLOUDFLARED_BIN", "").strip()
    )

    # Storage cleanup: temp download dirs are kept 2 hours; media history defaults to 0 (kept forever; set days to auto-clean)
    download_temp_ttl: int = field(
        default_factory=lambda: max(600, int(_env("MUSE2API_DOWNLOAD_TEMP_TTL", "7200"))))
    media_retention_days: int = field(
        default_factory=lambda: max(0, int(_env("MUSE2API_MEDIA_RETENTION_DAYS", "0"))))

    # Keep proxy pool and WireGuard config persistent
    db_path: str = field(default_factory=lambda: _env("MUSE2API_DB_PATH", "").strip())

    @property
    def data_dir(self) -> str:
        return os.path.join(self.base_dir, "data")

    @property
    def sqlite_path(self) -> str:
        return self.db_path or os.path.join(self.data_dir, "muse2api.db")

    @property
    def media_dir(self) -> str:
        return os.path.join(self.data_dir, "media")

    @property
    def download_dir(self) -> str:
        return os.path.join(self.data_dir, "downloads")

    @property
    def profile_dir(self) -> str:
        """Browser profile used for generation."""
        return os.path.join(self.profile_root, "generate")

    @property
    def accounts_file(self) -> str:
        return os.path.join(self.data_dir, "accounts.json")

    @property
    def tasks_file(self) -> str:
        return os.path.join(self.data_dir, "tasks.json")

    @property
    def proxies_file(self) -> str:
        return os.path.join(self.data_dir, "proxies.json")

    @property
    def admin_auth_file(self) -> str:
        return os.path.join(self.data_dir, "admin_auth.json")

    @property
    def wireguard_dir(self) -> str:
        return os.path.join(self.data_dir, "wireguard")

    def ensure_dirs(self):
        for d in (self.base_dir, self.data_dir, self.media_dir, self.download_dir,
                  self.profile_dir, self.wireguard_dir):
            os.makedirs(d, exist_ok=True)
        try:
            os.chmod(self.wireguard_dir, 0o700)
        except OSError:
            pass


CFG = Config()
