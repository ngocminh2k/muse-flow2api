"""Offline: Flow prompts over 15,000 characters are refused before a task exists; Muse prompts are not.

Also: PUT /admin/flow/profiles accepts a profile ego-browser marks isDefault (the one used last).
"""
import asyncio
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class Reached(Exception):
    pass


def reached(*_args, **_kwargs):
    raise Reached


class JsonRequest:
    headers = {"content-type": "application/json"}

    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body


with tempfile.TemporaryDirectory() as home:
    os.environ.update(MUSE2API_HOME=home, MUSE2API_PROFILE_ROOT=home, MUSE2API_KEY="test-only")
    spec = importlib.util.spec_from_file_location("flow_prompt_candidate", ROOT / "src" / "muse2api" / "app.py")
    app = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = app
    spec.loader.exec_module(app)

    app._flow_profile = reached  # first bridge call after the length check
    app._queue_image = reached  # Muse async path: getting here means the prompt was accepted
    app.store.create_task = reached

    def routes(model, prompt):
        video = model.replace("image", "video")
        return (
            app.images_generations(app.ImageRequest(prompt=prompt, model=model, **{"async": model == "muse-image"})),
            app.images_edits(JsonRequest({"prompt": prompt, "model": model, "async": model == "muse-image"})),
            app.create_video(app.VideoRequest(prompt=prompt, model=video)),
        )

    for call in routes("flow-image", "p" * 15001):
        try:
            asyncio.run(call)
        except HTTPException as exc:
            assert exc.status_code == 400 and "15000" in exc.detail, exc.detail
        else:
            raise AssertionError("15001 characters must be refused")
    for model, prompt in (("flow-image", "p" * 15000), ("muse-image", "p" * 15001)):
        for call in routes(model, prompt):
            try:
                asyncio.run(call)
            except Reached:
                continue
            raise AssertionError(f"{model} prompt of {len(prompt)} characters was not accepted")

    app._flow_profiles = lambda: [{"id": "0", "name": "lake", "isDefault": True, "selected": False, "missing": False}]
    app.admin_set_flow_profiles(app.FlowProfilesRequest(selected=["0"]))
    assert '"id": "0"' in Path(app.FLOW_PROFILES_FILE).read_text(encoding="utf-8")

print("OK")
