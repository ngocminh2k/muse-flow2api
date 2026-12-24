"""A temporary Muse media outage (overload / 503) is retried; a refusal still is not."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

with tempfile.TemporaryDirectory() as home:
    os.environ.update(MUSE2API_HOME=home, MUSE2API_PROFILE_ROOT=home,
                      MUSE2API_KEY="test-only")
    spec = importlib.util.spec_from_file_location("busy_retry_candidate", ROOT / "app.py")
    app = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = app
    spec.loader.exec_module(app)
    busy = app.MuseEngine._media_service_busy

    # Replies observed from muse.ai on 2026-11-24 while its video backend was overloaded.
    for text in (
        "\u6ca1\u80fd\u751f\u6210\u51fa\u6765\uff0c\u89c6\u9891\u670d\u52a1\u73b0\u5728\u8fc7\u8f7d\u4e86\uff0c\u62a5\u4e86 503\uff0c\u4e0d\u662f\u89c4\u683c\u7684\u95ee\u9898\u3002",
        "\u8fd9\u6b21\u6ca1\u751f\u6210\u6210\u529f — \u89c6\u9891\u751f\u6210\u670d\u52a1\u6682\u65f6\u8fc7\u8f7d\uff08503\uff09\uff0c\u6ca1\u6709\u4ea7\u51fa\u89c6\u9891\u6587\u4ef6\u3002",
        "\u89c6\u9891\u751f\u6210\u670d\u52a1\u6682\u65f6\u4e0d\u53ef\u7528\uff0c\u8fd9\u6b21\u6ca1\u80fd\u751f\u6210\u51fa\u6765\u3002",
        "\u8fd9\u6b21\u6ca1\u80fd\u751f\u6210\u51fa\u6765\uff1a\u89c6\u9891\u751f\u6210\u670d\u52a1\u90a3\u8fb9\u8fd4\u56de\u4e86\u9519\u8bef\uff0c\u91cd\u8bd5 3 \u6b21\u540e\u4ecd\u4e0d\u53ef\u7528\uff0c\u6240\u4ee5\u6ca1\u6709\u4ea7\u51fa\u89c6\u9891\u3002",
        "\u62b1\u6b49\uff0c\u8fd9\u6b21\u6ca1\u80fd\u751f\u6210\u51fa\u6765\u3002 \u521a\u624d\u5c1d\u8bd5\u751f\u6210\u65f6\uff0c\u89c6\u9891\u670d\u52a1\u90a3\u8fb9\u6682\u65f6\u4e0d\u53ef\u7528\uff0c\u8bd5\u4e86\u51e0\u6b21\u90fd\u8fd4\u56de\u4e86\u9519\u8bef\u3002",
        "Sorry, the video service is overloaded right now (503). Please try again later.",
    ):
        assert busy(text), text
    for text in (
        "\u6ca1\u751f\u6210\u6210\u529f\uff1a\u4f60\u6240\u5728\u7684\u56fd\u5bb6\u6216\u5730\u533a\u6682\u4e0d\u652f\u6301\u89c6\u9891\u751f\u6210\u3002",
        "\u8fd9\u4e2a\u5185\u5bb9\u8fdd\u53cd\u4e86\u4f7f\u7528\u653f\u7b56\uff0c\u6211\u4e0d\u80fd\u751f\u6210\u3002",
        "\u8d26\u53f7\u989d\u5ea6\u5df2\u7528\u5b8c\uff0c\u6682\u65f6\u65e0\u6cd5\u751f\u6210\u89c6\u9891\u3002",
        "\u6211\u5efa\u8bae\u7684 reconciled \u7248\u672c\uff1a \u683c\u5f0f\uff1a9:16 \u7ad6\u5c4f\uff0c720x1280",
        "",
    ):
        assert not busy(text), text
    print("PASS: overload/503 replies are classified as a temporary outage")


    first = app.store.add_account({"hatch_sess": "one", "hatch_vml": "one",
                                   "hatch_native_auth_device": "one"}, "one")
    app.store.add_account({"hatch_sess": "two", "hatch_vml": "two",
                           "hatch_native_auth_device": "two"}, "two")
    common = [
        patch.object(app, "_renew_and_persist", side_effect=lambda ident, **_: app.store.get_account(ident)),
        patch.object(app.engine, "start"), patch.object(app.engine, "reset_thread"),
        patch.object(app.engine, "close_current_page"),
        patch.object(app, "BUSY_RETRY_DELAY", 0.0), patch.object(app, "BUSY_RETRY_MIN_REMAINING", 0.0),
    ]

    def run(side_effect, account_id=None):
        calls = []

        def generate(cookies, prompt, **kwargs):
            calls.append(cookies["hatch_sess"])
            return side_effect(len(calls))

        for p in common:
            p.start()
        try:
            with patch.object(app.engine, "generate", side_effect=generate):
                try:
                    result = app._run_generation_locked("video", "video", 60, account_id=account_id,
                                                        deadline=app.time.monotonic() + 60)
                except Exception as exc:  # noqa: BLE001
                    return calls, exc
                return calls, result
        finally:
            for p in reversed(common):
                p.stop()

    outage = app.MuseServiceBusyError("Muse \u5a92\u4f53\u670d\u52a1\u6682\u65f6\u4e0d\u53ef\u7528\uff08\u4e0a\u6e38\u8fc7\u8f7d/503\uff09")

    def recover(n):
        if n == 1:
            raise outage
        return {"filename": "ok.mp4", "size": 1, "kind": "video"}

    calls, result = run(recover, account_id=first["id"])
    assert isinstance(result, tuple) and result[0]["filename"] == "ok.mp4", result
    assert len(calls) == 2, calls
    print("PASS: a request succeeds when the outage clears on the retry")

    def always_busy(n):
        raise outage

    calls, exc = run(always_busy, account_id=first["id"])
    assert isinstance(exc, app.MuseServiceBusyError), exc
    assert len(calls) == 2 + app.BUSY_RETRIES, calls
    print("PASS: a persistent outage stops after the bounded number of retries")

    def busy_then_timeout(n):
        if n == 1:
            raise outage
        raise app.MuseGenerationError("\u7b49\u5f85\u751f\u6210\u8d85\u65f6\uff0c\u672a\u51fa\u73b0\u65b0\u7684\u751f\u6210\u7ed3\u679c")

    calls, exc = run(busy_then_timeout, account_id=first["id"])
    assert exc is outage, exc
    print("PASS: a retry that times out still reports the outage")

    def refuse(n):
        raise app.MuseModelRefusalError("\u6a21\u578b\u672a\u751f\u6210\u5a92\u4f53\uff0c\u4ec5\u8fd4\u56de\u6587\u672c: \u5730\u533a\u4e0d\u53ef\u7528")

    calls, exc = run(refuse, account_id=first["id"])
    assert isinstance(exc, app.MuseModelRefusalError) and calls == ["one"], (exc, calls)
    print("PASS: a model refusal is still terminal")

    app.store.delete_account([a for a in app.store.list_accounts() if a["label"] == "two"][0]["id"])
    calls, result = run(recover)
    assert isinstance(result, tuple) and calls == ["one", "one"], (result, calls)
    print("PASS: with one account the outage is retried on the same account")
