"""Flow switches (logo removal, upload terms): off by default, admin API, saved bytes. No bridge or browser."""
import asyncio
import base64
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
            "server": ("test", 80), "client": ("test", 1)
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


DELIVERED = b"\x89PNG\r\n\x1a\nflow delivered this"


class Bridge:
    def open(self, request, timeout):
        return io.BytesIO(json.dumps({"b64": base64.b64encode(DELIVERED).decode(), "mime": "image/png",
                                      "profile": "flow_01"}).encode())


async def main():
    with tempfile.TemporaryDirectory(prefix="muse-flow-settings-test-", ignore_cleanup_errors=True) as tmp:
        os.environ.update(MUSE2API_HOME=tmp, MUSE2API_KEY="test-secret", FLOW_BRIDGE_TOKEN="stub")
        spec = importlib.util.spec_from_file_location("app_candidate", SOURCE)
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        os.makedirs(app.CFG.media_dir, exist_ok=True)
        saved = Path(app.FLOW_SETTINGS_FILE)
        assert saved.name == "flow_settings.json" and Path(tmp) in saved.parents
        off = {"remove_logo": False, "accept_terms": False}

        async def put(client, body):
            return await client.request("PUT", "/admin/flow/settings", json.dumps(body).encode(),
                                        {"content-type": "application/json"})

        anonymous = Client(app.app, {})
        assert (await anonymous.get("/admin/flow/settings")).status_code == 401
        assert (await put(anonymous, {"accept_terms": True})).status_code == 401 and not saved.exists()

        client = Client(app.app, {"Authorization": "Bearer test-secret"})
        res = await client.get("/admin/flow/settings")
        assert res.status_code == 200 and res.json() == off, res.body
        for text in ("junk", "[]", '{"remove_logo": "true", "accept_terms": 1}'):
            saved.write_text(text, encoding="utf-8")
            assert (await client.get("/admin/flow/settings")).json() == off, text
        saved.unlink()
        for bad in ({}, [], {"remove_logo": "true"}, {"accept_terms": 1}, {"remove_logo": None},
                    {"accept_terms": True, "other": True}):
            assert (await put(client, bad)).status_code in (400, 422), bad
        assert not saved.exists()

        # A logo remover that always changes the file shows whether it ran.
        def remove(path, kind):
            Path(path).write_bytes(b"cleaned")
            return True

        app.remove_gemini_logo_file = remove
        urllib.request.build_opener = lambda *_a: Bridge()

        def generated():
            res = app._flow_generate("a paper boat on a lake", "1:1", 60)
            data = Path(res["path"]).read_bytes()
            assert res["size"] == len(data)
            return data

        assert generated() == DELIVERED

        res = await put(client, {"remove_logo": True})
        assert res.status_code == 200 and res.json() == {**off, "remove_logo": True}, res.body
        assert generated() == b"cleaned"
        res = await put(client, {"accept_terms": True})
        assert res.json() == {"remove_logo": True, "accept_terms": True}
        assert json.loads(saved.read_text(encoding="utf-8")) == res.json()
        res = await put(client, {"remove_logo": False, "accept_terms": False})
        assert res.json() == off and generated() == DELIVERED
        assert not Path(f"{saved}.tmp").exists()

    print("PASS: flow settings tests passed!")


if __name__ == "__main__":
    asyncio.run(main())
