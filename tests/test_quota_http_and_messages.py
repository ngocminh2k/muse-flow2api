"""Offline regression tests for HTTP quota resetsAt fetcher and clean account notes."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FLIGHT_OK = (
    '0:{"a":"$@1","q":"","i":false}\n'
    '1:{"success":true,"subscription":{"subscriptionType":"FREE",'
    '"tier":{"tierId":"hatch_free","name":"Muse Free","isPaid":false},'
    '"usage":{"state":"METERED","percentUsed":0,"resetsAt":1798566242,"quotaStatus":"SUFFICIENT"},'
    '"statusSubtitle":"Weekly limit resets on Dec 29",'
    '"usageRowLabel":"Free plan","usageRowValueLabel":"0% used",'
    '"topupBalance":27416446,"topupTotal":40000000,'
    '"topupRowLabel":"Additional tokens","topupRowValueLabel":"31% used (685M tokens left)"}}\n'
)

with tempfile.TemporaryDirectory() as home:
    os.environ.update(MUSE2API_HOME=home, MUSE2API_PROFILE_ROOT=home, MUSE2API_KEY="test-only")
    spec = importlib.util.spec_from_file_location("quota_http_candidate", ROOT / "app.py")
    app = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = app
    spec.loader.exec_module(app)

    # 1. Flight response parsing (including 0% used integer preservation and exact resetsAt)
    parsed = app.MuseEngine._parse_subscription_quota(FLIGHT_OK)
    assert parsed and parsed["found"] is True, parsed
    assert parsed["plan"] == "Free plan"
    assert parsed["weekly_used_pct"] == 0 and type(parsed["weekly_used_pct"]) is int
    assert parsed["weekly_reset"] == "Dec 29"
    assert parsed["weekly_reset_at"] == 1798566242
    assert parsed["quota_status"] == "SUFFICIENT"
    assert parsed["extra_used_pct"] == 31
    assert parsed["extra_left"] == "685M tokens left"
    assert parsed["extra_expires"] == "never"
    assert parsed["source"] == "http"
    print("PASS: _parse_subscription_quota parses exact resetsAt and 0% used")

    # 2. HTTP quota fetch + automatic action ID rediscovery on stale hash
    calls = []
    def fake_http(method, url, headers=None, **kw):
        calls.append((method, url, (headers or {}).get("Next-Action")))
        if method == "POST":
            if (headers or {}).get("Next-Action") == "deadbeef":
                return SimpleNamespace(status_code=404, text="not found", cookies={}, raw=None)
            return SimpleNamespace(status_code=200, text=FLIGHT_OK, cookies={}, raw=None)
        if url == "https://muse.ai/":
            return SimpleNamespace(status_code=200, text='<script src="/_next/static/immutable/chunks/sub.js"></script>')
        return SimpleNamespace(
            status_code=200,
            text='(0,t.createServerReference)("11223344556677889900aabbccddeeff00112233",t.callServer,void 0,t.findSourceMapURL,"fetchSubscriptionAction")',
        )

    app.MuseEngine._SUBSCRIPTION_ACTION_ID = "deadbeef"
    app.MuseEngine._SUBSCRIPTION_ACTION_DISCOVERED_AT = None
    with patch.object(app.engine_mod if hasattr(app, "engine_mod") else sys.modules["engine"],
                      "_muse_http_request", side_effect=fake_http):
        res = app.MuseEngine.fetch_quota_http({"hatch_sess": "fixture"})
    assert res["ok"] is True and res["quota"]["weekly_reset_at"] == 1798566242
    assert app.MuseEngine._SUBSCRIPTION_ACTION_ID == "11223344556677889900aabbccddeeff00112233"
    print("PASS: fetch_quota_http auto-discovers rotated Next-Action ID and succeeds")

    # 3. Clean English keepalive notes (no raw VM: UNKNOWN, no middot, no CJK)
    n_run = app._format_keepalive_note("RUNNING", one_tap_renewed=False, auto=True)
    n_unk = app._format_keepalive_note("UNKNOWN", one_tap_renewed=False, auto=True)
    n_ot = app._format_keepalive_note("UNKNOWN", one_tap_renewed=True, auto=True)
    assert "UNKNOWN" not in n_unk and "\u00b7" not in n_unk and "VM standby" in n_unk, n_unk
    assert "VM" not in n_run and "\u00b7" not in n_run, n_run
    assert "One-Tap 30d renewed" in n_ot and "VM standby" in n_ot and "\u00b7" not in n_ot, n_ot
    print("PASS: keepalive notes hide noisy VM: UNKNOWN and middots")

    # 4. Cooldown reason summarization & widget tag stripping (clean English, zero CJK)
    acc = app.store.add_account({"hatch_sess": "s1"}, "acc-1")
    noisy = (
        "\u8d26\u53f7\u89c6\u9891/\u5a92\u4f53\u989d\u5ea6\u5df2\u8017\u5c3d: \u8fd9\u6b21\u751f\u6210\u5931\u8d25\uff0c\u6ca1\u6709\u4ea7\u51fa\u89c6\u9891\u6587\u4ef6\uff1a\u8fd1 7 \u5929\u7684\u89c6\u9891\u751f\u6210\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650\u3002"
        "\u6211\u6ca1\u6709\u6539\u52a8\u89c4\u683c\u6216\u7ed5\u8fc7\u9650\u5236\u91cd\u8bd5 [[hatch_widget:foo_bar]]"
    )
    app.store.mark_video_cooldown(acc["id"], noisy, mode="quota")
    saved = app.store.get_account(acc["id"])
    assert saved["video_cooldown_reason"] == "7-day video limit reached", saved["video_cooldown_reason"]
    assert "hatch_widget" not in saved["note"] and len(saved["note"]) < 80, saved["note"]
    assert app.store.clear_video_cooldown(acc["id"]) is True
    assert app.store.get_account(acc["id"])["note"] == "Video cooldown cleared"

    cleaned = app.MuseEngine._clean_model_text("abc [[hatch_widget:123]] def [[hatch_widge")
    assert cleaned == "abc def", cleaned
    print("PASS: cooldown notes and model text strip verbose prose and widget tags")

print("ALL HTTP QUOTA AND MESSAGE TESTS PASSED!")
