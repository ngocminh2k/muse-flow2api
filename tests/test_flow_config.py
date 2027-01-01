"""Flow concurrency hot-swap API (/admin/flow/config): auth, validation, bridge proxy, persistence."""
import asyncio
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
SOURCE = ROOT / "src" / "muse2api" / "app.py"


class Response:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        return json.loads(self.body) if self.body else {}


class Client:
    def __init__(self, app, headers):
        self.app, self.headers = app, headers

    async def request(self, method, path, body=b"", headers=None):
        hdr = {**self.headers, **(headers or {})}
        hdr["content-length"] = str(len(body))
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path,
            "raw_path": path.encode(), "query_string": b"", "root_path": "",
            "headers": [(k.lower().encode(), v.encode()) for k, v in hdr.items()],
            "server": ("test", 80), "client": ("test", 1),
        }
        messages = []
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.Event().wait()

        async def send(message):
            messages.append(message)

        await self.app(scope, receive, send)
        status = next(m["status"] for m in messages if m["type"] == "http.response.start")
        return Response(status, b"".join(m.get("body", b"") for m in messages))

    async def get(self, path, **kwargs):
        return await self.request("GET", path, **kwargs)


class FakeBridge:
    def __init__(self):
        self.online = True
        self.pool = {"max_concurrency": 4, "max_per_profile": 2, "max_queue": 128, "active_total": 1, "waiting": 0}
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request.full_url, request.data))
        if not self.online:
            raise OSError("connection refused")
        if request.full_url.endswith("/status"):
            return io.BytesIO(json.dumps({"pool": dict(self.pool)}).encode())
        if request.full_url.endswith("/config"):
            body = json.loads(request.data.decode("utf-8"))
            self.pool = {**self.pool, **body}
            return io.BytesIO(json.dumps({"pool": dict(self.pool)}).encode())
        raise AssertionError(f"unexpected url {request.full_url}")


async def main():
    with tempfile.TemporaryDirectory(prefix="muse-flow-config-test-", ignore_cleanup_errors=True) as tmp:
        os.environ.update(MUSE2API_HOME=tmp, MUSE2API_KEY="test-secret", FLOW_BRIDGE_TOKEN="stub")
        spec = importlib.util.spec_from_file_location("app_cfg_candidate", SOURCE)
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        saved = Path(app.FLOW_CONFIG_FILE)
        bridge = FakeBridge()
        urllib.request.build_opener = lambda *_a: bridge

        async def put(client, body):
            return await client.request("PUT", "/admin/flow/config", json.dumps(body).encode(),
                                        {"content-type": "application/json"})

        anon = Client(app.app, {})
        assert (await anon.get("/admin/flow/config")).status_code == 401
        assert (await put(anon, {"max_concurrency": 10})).status_code == 401

        client = Client(app.app, {"Authorization": "Bearer test-secret"})
        res = await client.get("/admin/flow/config")
        assert res.status_code == 200 and res.json()["max_concurrency"] == 4 and res.json()["bridge_online"] is True

        for bad in ({}, {"max_concurrency": 0}, {"max_concurrency": 33}, {"max_concurrency": "10"},
                    {"max_concurrency": True}, {"max_concurrency": None}, {"max_per_profile": 17},
                    {"extra_key": 5}):
            assert (await put(client, bad)).status_code in (400, 422), bad

        res = await put(client, {"max_concurrency": 10, "max_per_profile": 3})
        data = res.json()
        assert res.status_code == 200 and data["max_concurrency"] == 10 and data["max_per_profile"] == 3, data
        assert data["applied_live"] is True and data["bridge_online"] is True, data
        assert json.loads(saved.read_text(encoding="utf-8"))["max_concurrency"] == 10

        # Bridge offline: still persists and falls back cleanly on GET.
        bridge.online = False
        res_off = await put(client, {"max_concurrency": 12})
        assert res_off.status_code == 200 and res_off.json()["applied_live"] is False
        assert res_off.json()["max_concurrency"] == 12
        res_get = await client.get("/admin/flow/config")
        assert res_get.status_code == 200 and res_get.json()["bridge_online"] is False
        assert res_get.json()["max_concurrency"] == 12

    print("OK")


if __name__ == "__main__":
    asyncio.run(main())
