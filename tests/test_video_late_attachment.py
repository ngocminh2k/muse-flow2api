"""Deterministic regression for successful media text preceding a late video.

Run directly. --probe PATH prints the same fixture outcomes for any engine source.
No account, network, browser, sleeps, or third-party test framework is required.
"""
import ast
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def load_waiter(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    engine = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MuseEngine")
    names = {"_wait_attachment", "_clean_model_text", "_media_refusal_text", "_media_status_pending",
             "_media_service_busy", "_media_quota_exhausted", "_summarize_model_error",
             "_click_builtin_option", "_open_video_viewer"}
    methods = [n for n in engine.body if (isinstance(n, ast.FunctionDef) and n.name in names) or (
        isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and (
            t.id.startswith("_SERVICE_BUSY") or t.id.startswith("_QUOTA_EXHAUSTED"))
                                          for t in n.targets))]
    module = ast.Module(body=[
        ast.ClassDef(name="MuseGenerationError", bases=[ast.Name(id="RuntimeError", ctx=ast.Load())],
                     keywords=[], body=[ast.Pass()], decorator_list=[]),
        ast.ClassDef(name="MuseModelRefusalError", bases=[ast.Name(id="MuseGenerationError", ctx=ast.Load())],
                     keywords=[], body=[ast.Pass()], decorator_list=[]),
        ast.ClassDef(name="MuseServiceBusyError", bases=[ast.Name(id="MuseGenerationError", ctx=ast.Load())],
                     keywords=[], body=[ast.Pass()], decorator_list=[]),
        ast.ClassDef(name="MuseQuotaExhaustedError", bases=[ast.Name(id="MuseGenerationError", ctx=ast.Load())],
                     keywords=[], body=[ast.Pass()], decorator_list=[]),
        ast.ClassDef(name="Waiter", bases=[], keywords=[], body=methods, decorator_list=[]),
    ], type_ignores=[])
    scope = {"re": re, "json": json,
             "log": SimpleNamespace(info=lambda *a, **k: None, warning=lambda *a, **k: None,
                                    debug=lambda *a, **k: None)}
    exec(compile(ast.fix_missing_locations(module), str(path), "exec"), scope)
    return scope


def scenario(source, text, ready_at=25, timeout=90, later_text=None, stop_until=0, cover=False,
             viewer=None, option_click="", wrapper=False):
    scope = load_waiter(source)
    clock = SimpleNamespace(now=0.0)
    def sleep(seconds):
        clock.now += seconds
    scope["time"] = SimpleNamespace(time=lambda: clock.now, sleep=sleep)
    waiter = scope["Waiter"]()
    def state(_script):
        current = later_text[1] if later_text and clock.now >= later_text[0] else text
        return json.dumps({"cnt": 1, "txt": current, "tail": current,
                           "stop": clock.now < stop_until, "path": "/thread/fixture"})
    waiter.page = SimpleNamespace(js=state)
    waiter._scroll_bottom = lambda: None
    def attachments():
        if ready_at is not None and clock.now >= ready_at:
            return [{"tid": "hatch-chat-attachment-presentation-video", "src": "blob:result",
                     "vSrc": "blob:result", "hasVideo": True, "w": 720, "h": 1280}]
        if cover:
            return [{"tid": "hatch-chat-attachment-presentation-video", "src": "blob:cover",
                     "vSrc": "", "hasVideo": False, "w": 720, "h": 1280,
                     "videoWrapper": wrapper}]
        return []
    waiter.attachments = attachments
    # Since 2026-12-13 chat videos only draw a cover: a hit needs the real source from the viewer; when the assistant only
    # replies with text and channel options, _click_builtin_option is the fallback (the stub records the call count here).
    option_calls = []
    waiter._open_video_viewer = lambda poster: viewer
    def click_option():
        option_calls.append(clock.now)
        return option_click
    waiter._click_builtin_option = click_option
    try:
        result = waiter._wait_attachment("", timeout, "video")
        outcome = "video" if result and result.get("vSrc") else "timeout"
        return {"outcome": outcome, "elapsed": round(clock.now, 1),
                "vSrc": (result or {}).get("vSrc"), "option_calls": len(option_calls)}
    except scope["MuseGenerationError"] as exc:
        return {"outcome": type(exc).__name__, "elapsed": round(clock.now, 1), "error": str(exc),
                "option_calls": len(option_calls)}


def cases(source):
    cn = "\u89c6\u9891\u5df2\u751f\u6210\uff0c\u89c4\u683c\u6b63\u597d\uff1a720x1280 \u7ad6\u5c4f\u3001\u65f6\u957f 6 \u79d2\u3002 Video not found"
    first_frame = "\u5df2\u6309\u4f60\u672c\u8f6e\u4e0a\u4f20\u7684\u90a3\u5f20\u56fe\u4f5c\u4e3a\u7b2c\u4e00\u5e27\u751f\u6210\uff0c\u672a\u505a\u4efb\u4f55\u540e\u671f\u5904\u7406\u3002 \u5df2\u6838\u5bf9\uff1a720x1280\uff0c9:16 \u7ad6\u5c4f\uff0c\u65f6\u957f 10.00 \u79d2\u3002"
    en = "The video has been generated successfully. Video not found"
    result = {}
    for label, text in (("cn_claim", cn), ("cn_claim_first_frame", first_frame),
                        ("cn_ready", "\u89c6\u9891\u751f\u6210\u597d\u4e86\uff0c\u65f6\u957f6\u79d2\u3002"),
                        ("cn_short", "\u5df2\u751f\u6210\uff0c\u7b49\u5f85\u9644\u4ef6\u52a0\u8f7d\u3002"),
                        ("en_claim", en), ("en_ready", "Your video is ready."),
                        ("verified_report", "verified generated artifact")):
        for delay in (15, 30, 60):
            result[f"{label}_{delay}"] = scenario(source, text, ready_at=delay)
    result["claim_no_attachment"] = scenario(source, cn, ready_at=None, timeout=45)
    result["first_frame_no_attachment"] = scenario(source, first_frame, ready_at=None, timeout=45)
    result["claim_only_cover"] = scenario(source, cn, ready_at=None, timeout=45, cover=True)
    # New cover attachment (data-hatch-video-wrapper): delivered only when the viewer yields the real source, else wait until timeout
    result["cover_viewer_resolved"] = scenario(source, cn, ready_at=None, timeout=45, cover=True,
                                               wrapper=True,
                                               viewer={"src": "blob:viewer", "w": 1280, "h": 720})
    result["cover_viewer_unavailable"] = scenario(source, cn, ready_at=None, timeout=45, cover=True,
                                                  wrapper=True, viewer=None)
    # Assistant replied with text and a "use the built-in channel" option only: click it once instead of waiting
    option_text = ("\u4f60\u9009\u4e00\u79cd\u5904\u7406\u65b9\u5f0f\u5373\u53ef\uff1a\u7b49 Muse \u901a\u9053\u53ef\u7528\u518d\u751f\u6210\u8fd9\u6761\u5c0f\u732b\u89c6\u9891 "
                   "\u4ec5\u8fd9\u6761\u5c0f\u732b\u89c6\u9891\u5141\u8bb8\u6539\u7528\u5185\u7f6e\u901a\u9053\u751f\u6210")
    result["builtin_option_clicked"] = scenario(source, option_text, ready_at=None, timeout=45,
                                                option_click="\u4ec5\u8fd9\u6761\u5c0f\u732b\u89c6\u9891\u5141\u8bb8\u6539\u7528\u5185\u7f6e\u901a\u9053\u751f\u6210")
    result["builtin_option_absent"] = scenario(source, option_text, ready_at=None, timeout=45)
    result["stop_lifecycle"] = scenario(source, cn, ready_at=30, stop_until=20)
    quota_reply = "\u8fd9\u6761\u73b0\u5728\u8fd8\u662f\u751f\u6210\u4e0d\u4e86\uff1a\u5185\u7f6e\u89c6\u9891\u901a\u9053\u7684\u6eda\u52a8 24 \u5c0f\u65f6\u989d\u5ea6\u4ecd\u5728\u8017\u5c3d\u5468\u671f\u5185\uff0c\u989d\u5ea6\u6062\u590d\u540e\u81ea\u52a8\u751f\u6210\u5e76\u4ea4\u4ed8\u8fd9\u4e00\u7248\u3002"
    result["quota_exhausted_fast_fail"] = scenario(source, quota_reply, ready_at=None, timeout=45,
                                                   option_click="\u989d\u5ea6\u6062\u590d\u540e\u81ea\u52a8\u751f\u6210\u5e76\u4ea4\u4ed8\u8fd9\u4e00\u7248")
    result["quota_recovered_not_false_positive"] = scenario(
        source, "\u6eda\u52a8 24 \u5c0f\u65f6\u89c6\u9891\u989d\u5ea6\u5df2\u6062\u590d\uff0c\u89c6\u9891\u5df2\u751f\u6210\uff0c\u7b49\u5f85\u9644\u4ef6\u52a0\u8f7d\u3002", ready_at=20)
    refusal = "\u89c6\u9891\u6ca1\u751f\u6210\u6210\u529f\uff1a\u4f60\u8fd9\u4e2a\u8d26\u53f7\u6240\u5728\u7684\u56fd\u5bb6/\u5730\u533a\u76ee\u524d\u4e0d\u652f\u6301\u89c6\u9891\u751f\u6210\u3002"
    result["explicit_refusal"] = scenario(source, refusal)
    result["claim_then_refusal"] = scenario(source, cn, later_text=(12, refusal))
    for label, text in (
        ("negated_cn", "\u89c6\u9891\u6ca1\u6709\u751f\u6210\u6210\u529f\uff0c\u8bf7\u91cd\u65b0\u5c1d\u8bd5\u3002"),
        ("first_frame_prompt_only", "\u5df2\u6309\u4f60\u4e0a\u4f20\u7684\u90a3\u5f20\u56fe\u4f5c\u4e3a\u7b2c\u4e00\u5e27\u751f\u6210\u63d0\u793a\u8bcd\u3002"),
        ("first_frame_question", "\u662f\u5426\u5df2\u6309\u4f60\u4e0a\u4f20\u7684\u90a3\u5f20\u56fe\u4f5c\u4e3a\u7b2c\u4e00\u5e27\u751f\u6210\uff1f"),
        ("first_frame_delivery_failed", "\u5df2\u6309\u4f60\u4e0a\u4f20\u7684\u90a3\u5f20\u56fe\u4f5c\u4e3a\u7b2c\u4e00\u5e27\u751f\u6210\uff0c\u4f46\u672a\u80fd\u63d0\u4f9b\u89c6\u9891\u3002"),
        ("negated_en", "The video has not been generated successfully. Please try again."),
        ("negated_contraction", "Your video hasn't been generated. Please try again."),
        ("negated_could_not", "The video could not be generated."),
        ("negated_couldnt", "The video couldn't be generated."),
        ("negated_none", "No video has been generated."),
        ("claim_then_upload_failed", "The video was generated, but the upload failed."),
        ("failed_after_claim", "\u89c6\u9891\u5df2\u751f\u6210\uff0c\u4f46\u968f\u540e\u5904\u7406\u5931\u8d25\uff0c\u65e0\u6cd5\u63d0\u4f9b\u89c6\u9891\u3002"),
    ):
        result[label] = scenario(source, text)
    return result


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        print(json.dumps(cases(sys.argv[2]), ensure_ascii=False, sort_keys=True))
        return
    source = ROOT / "engine.py"
    result = cases(source)
    for name, item in result.items():
        if name.startswith(("cn_claim_", "cn_ready_", "cn_short_", "en_claim_", "en_ready_", "verified_report_")):
            assert item["outcome"] == "video", (name, item)
            assert item["elapsed"] >= int(name.rsplit("_", 1)[1]), (name, item)
        elif name in ("claim_no_attachment", "claim_only_cover", "cover_viewer_unavailable", "first_frame_no_attachment"):

            assert item["outcome"] == "timeout" and 45 <= item["elapsed"] < 46, (name, item)
        elif name == "cover_viewer_resolved":
            assert item["outcome"] == "video" and item["vSrc"] == "blob:viewer", (name, item)
        elif name == "builtin_option_clicked":
            # The stub assistant never answers, so it clicks up to the limit of 3; on the real page one click makes the assistant continue
            assert item["option_calls"] == 3, (name, item)
        elif name == "builtin_option_absent":
            # Without a clickable option only a limited number of probes (every 3 seconds), not one per poll
            assert 1 <= item["option_calls"] <= 4, (name, item)
        elif name == "stop_lifecycle":
            assert item["outcome"] == "video" and item["elapsed"] >= 30, (name, item)
        elif name == "quota_exhausted_fast_fail":
            assert item["outcome"] == "MuseQuotaExhaustedError" and item["elapsed"] < 15, (name, item)
            assert item["option_calls"] == 0, (name, item)
        elif name == "quota_recovered_not_false_positive":
            assert item["outcome"] == "video" and item["elapsed"] >= 20, (name, item)
        else:
            assert item["outcome"] == "MuseModelRefusalError", (name, item)
            assert item["elapsed"] < 25, (name, item)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    print(f"PASS: {len(result)} late-video, deadline, cover and refusal cases")


if __name__ == "__main__":
    main()
