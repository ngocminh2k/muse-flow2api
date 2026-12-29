"""Run: python tests/test_flow_async_images.py; the Flow bridge is stubbed."""
import asyncio
import base64
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_async_images import Client  # noqa: E402

PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")
REF = "data:image/png;base64," + PNG


async def check(source, home):
    os.environ.update(MUSE2API_HOME=home, MUSE2API_PROFILE_ROOT=home,
                      MUSE2API_KEY="test-only", MUSE2API_PUBLIC_BASE="")
    sys.path.insert(0, str(source.parents[1]))
    spec = importlib.util.spec_from_file_location("flow_api_test_target", source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    calls = []
    release = threading.Event()
    jobs = {}

    def generate(prompt, ratio, timeout, kind="image", profile=None, images=None,
                 background=None, task_id=None, queue_timeout=None):
        calls.append(dict(prompt=prompt, ratio=ratio, profile=profile, images=images,
                          background=background, task_id=task_id, queue_timeout=queue_timeout))
        assert release.wait(5), "test worker not released"
        time.sleep(0.2)  # elapsed is rounded to 0.1 s
        if "storm" in prompt:
            error = HTTPException(400, "Flow bridge: prompt refused")
            error.profile = "flow_02"
            raise error
        path = Path(module.CFG.media_dir) / f"{task_id}.png"
        path.write_bytes(base64.b64decode(PNG))
        return {"path": str(path), "filename": path.name, "size": path.stat().st_size,
                "kind": kind, "profile": profile or "flow_02"}

    real_generate = module._flow_generate
    module._flow_generate = generate
    module._flow_profiles = lambda: [{"name": n, "selected": True, "missing": False}
                                     for n in ("flow_01", "flow_02")]
    polls = []
    module._flow_bridge_status = lambda: polls.append(1) or {"jobs_by_task_id": jobs}

    async with Client(module.app, {"Authorization": "Bearer test-only"}) as client:
        async def finish(tid):
            for _ in range(300):
                data = (await client.get("/v1/images/tasks/" + tid)).json()
                if data["status"] in ("completed", "failed"):
                    return data
                await asyncio.sleep(0.01)
            raise AssertionError("task never finished")

        body = {"model": "flow-image", "prompt": "a paper boat", "background": "transparent"}
        key = {"Idempotency-Key": "boat"}
        first, second = await asyncio.gather(*(client.post("/v1/images/tasks", json=body, headers=key)
                                               for _ in range(2)))
        assert first.status_code == second.status_code == 202, (first.body, second.body)
        tid = first.json()["id"]
        assert second.json()["id"] == tid and first.json()["object"] == "image.task"
        assert (await client.get("/v1/images/tasks/" + tid)).json()["status"] == "queued"
        jobs[tid] = {"state": "running", "profile": "flow_01", "started_at": 1.0}
        live = (await client.get("/v1/images/tasks/" + tid)).json()
        assert live["status"] == "processing" and live["profile"] == "flow_01", live
        jobs[tid] = {"state": "queued", "profile": "flow_01", "started_at": None}  # failover wait
        assert (await client.get("/v1/images/tasks/" + tid)).json()["status"] == "processing"
        jobs.clear()
        assert (await client.get("/v1/images/tasks/" + tid)).json()["status"] == "processing"
        module._flow_status_cache = (float("-inf"), {})
        polls.clear()
        await asyncio.gather(*(client.get("/v1/images/tasks/" + tid) for _ in range(20)))
        assert len(polls) == 1, len(polls)
        other = await client.post("/v1/images/tasks", json={**body, "profile": "flow_01"}, headers=key)
        assert other.status_code == 409, other.body
        release.set()
        done = await finish(tid)
        assert done["status"] == "completed" and done["profile"] == "flow_02", done
        assert done["url"] == done["data"][0]["url"] and done["data"][0]["profile"] == "flow_02"
        assert done["elapsed"] > 0, done
        assert len(calls) == 1 and calls[0]["prompt"] == "a paper boat"
        assert calls[0]["background"] == "transparent" and calls[0]["task_id"] == tid
        assert calls[0]["queue_timeout"] == 3600
        content = await client.get(f"/v1/images/tasks/{tid}/content")
        assert content.status_code == 200 and content.body == base64.b64decode(PNG)
        print("flow_task_lifecycle=PASS idempotency=PASS")

        for path, kwargs in (
            ("/v1/images/generations", {"json": {"model": "flow-image", "prompt": "a lake", "async": True,
                                                 "output_format": "jpeg", "images": [REF]}}),
            ("/v1/images/edits", {"json": {"model": "flow-image", "prompt": "a lake", "async": True,
                                           "output_format": "jpeg", "images": [REF]}}),
            ("/v1/images/edits", {"data": {"model": "flow-image", "prompt": "a lake", "async": "true",
                                           "output_format": "jpeg"},
                                  "files": {"image": ("lake.png", base64.b64decode(PNG), "image/png")}}),
        ):
            response = await client.post(path, **kwargs)
            assert response.status_code == 202, (path, response.body)
            done = await finish(response.json()["task_id"])
            assert done["status"] == "completed", done
            assert done["data"][0]["output_format"] == "jpeg" and calls[-1]["images"] == [REF]
        print("async_true_routes=PASS")

        response = await client.post("/v1/images/tasks", json={"model": "flow-image", "prompt": "a storm"})
        done = await finish(response.json()["id"])
        assert done["status"] == "failed" and done["profile"] == "flow_02", done
        assert done["error"] == "Flow bridge: prompt refused"

        sync = await client.post("/v1/images/generations", json={"model": "flow-image", "prompt": "a lake"})
        assert sync.status_code == 200 and sync.json()["data"][0]["profile"] == "flow_02", sync.body
        assert calls[-1]["queue_timeout"] is None
        synced = [t for t in module.store.snapshot_tasks() if t.get("url") == sync.json()["data"][0]["url"]]
        assert synced and synced[0]["elapsed"] > 0, synced
        print("flow_failure=PASS sync_path=PASS")

        sent = []

        class Opener:
            def open(self, request, timeout):
                sent.append((json.loads(request.data), timeout))
                raise OSError("stub")

        original = module.urllib.request.build_opener
        module.urllib.request.build_opener = lambda *a: Opener()
        os.environ["FLOW_BRIDGE_TOKEN"] = "test-only"
        try:
            for extra in ({"queue_timeout": 3600}, {}):
                try:
                    real_generate("a lake", "1:1", 240, **extra)
                except HTTPException:
                    pass
        finally:
            module.urllib.request.build_opener = original
            del os.environ["FLOW_BRIDGE_TOKEN"]
        assert sent[0][0]["queue_timeout"] == 3600 and sent[0][1] == 3600 + 240 + 60, sent
        assert "queue_timeout" not in sent[1][0] and sent[1][1] == 900 + 240 + 60, sent
        print("queue_budget=PASS")

        before = len(module.store.snapshot_tasks())
        for bad in ({"profile": "nobody"}, {"images": [REF] * 5}, {"images": [None]},
                    {"output_format": "bmp"},
                    {"images": ["data:application/pdf;base64,JVBERi0xLjQ="]}):
            for path, extra in (("/v1/images/tasks", {}), ("/v1/images/generations", {"async": True}),
                                ("/v1/images/edits", {"async": True})):
                response = await client.post(path, json={"model": "flow-image", "prompt": "a lake",
                                                         **bad, **extra})
                assert response.status_code == 400, (path, bad, response.status_code, response.body)
        assert len(module.store.snapshot_tasks()) == before
        print("early_validation=PASS")

        muse = [module.store.create_task("image", "muse filler") for _ in range(module.CFG.max_concurrency)]
        response = await client.post("/v1/images/tasks", json=body)
        assert response.status_code == 202, "Muse tasks must not fill the Flow queue"
        await finish(response.json()["id"])
        for task in muse:
            module.store.delete_task(task["id"])
        fillers = []
        for _ in range(module.FLOW_MAX_UNFINISHED_TASKS):
            fillers.append(module.store.create_task("image", "flow filler"))
            module.store.update_task(fillers[-1]["id"], source="flow")
        before = len(module.store.snapshot_tasks())
        response = await client.post("/v1/images/tasks", json=body)
        assert response.status_code == 429 and len(module.store.snapshot_tasks()) == before, response.body
        module._run_generation = lambda *a, **k: (_ for _ in ()).throw(module.MuseGenerationError("stub"))
        response = await client.post("/v1/images/tasks", json={"prompt": "a lake"})
        assert response.status_code == 202, "Flow tasks must not fill the Muse queue"
        await finish(response.json()["id"])
        print("separate_caps=PASS")

        await module._startup()
        assert all(module.store.get_task(t["id"])["status"] == "failed" for t in fillers)
        print("restart_fails_flow_tasks=PASS")
    print("PASS flow async image tasks")


if __name__ == "__main__":
    source = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "src" / "muse2api" / "app.py"
    with tempfile.TemporaryDirectory(prefix="flow-image-api-test-") as home:
        asyncio.run(check(source, home))
