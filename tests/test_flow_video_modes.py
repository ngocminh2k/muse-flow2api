"""video_mode on /v1/videos for flow-video: what reaches the bridge, and the 400s before a task exists. Offline."""
import asyncio
import base64
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def import_app(home):
    os.environ.update(MUSE2API_HOME=home, MUSE2API_PROFILE_ROOT=home, MUSE2API_KEY="test-only")
    spec = importlib.util.spec_from_file_location("flow_modes_candidate", ROOT / "src" / "muse2api" / "app.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def data_url(mime, data):
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def box(kind, body):
    return (8 + len(body)).to_bytes(4, "big") + kind + body


MVHD = box(b"mvhd", b"\0" * 12 + (1000).to_bytes(4, "big") + (3000).to_bytes(4, "big") + b"\0" * 80)
CLIP = data_url("video/mp4", box(b"ftyp", b"isom\0\0\2\0isommp41") + box(b"moov", MVHD) + box(b"mdat", b"x" * 16))
STILL = data_url("image/png", b"\x89PNG\r\n\x1a\n" + b"a" * 16)


def main():
    with tempfile.TemporaryDirectory() as home:
        app = import_app(home)
        sent = []

        def fake_generate(prompt, **options):
            sent.append(options)
            return {"filename": "x.mp4", "size": 1, "kind": "video", "profile": "flow_01"}

        app._flow_generate = fake_generate
        app._flow_selected = lambda: ["flow_01"]
        app._spawn_task_thread = lambda worker: worker()

        def post(**fields):
            return asyncio.run(app.create_video(app.VideoRequest(prompt="paper boat", model="flow-video", **fields)))

        for given, want in (("edit", "edit"), ("Restyle", "edit"), ("\u7f16\u8f91", "edit"),
                            ("extend", "extend"), ("continue", "extend"),
                            ("\u7eed\u62cd", "extend"), ("\u5ef6\u957f", "extend"),
                            ("", None), ("auto", None), (None, None)):
            post(video_mode=given, videos=[CLIP], images=[STILL])
            assert sent[-1].get("mode") == want and len(sent[-1]["images"]) == 2, (given, sent[-1])
        post(video_mode="auto")
        assert "mode" not in sent[-1]
        print("PASS: video_mode reaches the bridge as edit or extend")

        tasks, jobs = len(app.store.tasks), len(sent)
        for fields in ({"video_mode": "edit"}, {"video_mode": "extend", "images": [STILL]},
                       {"video_mode": "edit", "videos": [CLIP, CLIP]}, {"video_mode": "remix", "videos": [CLIP]},
                       {"video_mode": "remix"}):
            try:
                post(**fields)
            except HTTPException as exc:
                assert exc.status_code == 400, (fields.keys(), exc.detail)
            else:
                raise AssertionError(f"accepted: {fields.keys()}")
        assert len(app.store.tasks) == tasks and len(sent) == jobs
        print("PASS: 400 before a task is created")


if __name__ == "__main__":
    main()
