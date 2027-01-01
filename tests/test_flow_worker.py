"""The Flow worker script end to end against a stub page: spend approval, source filter, snapshot order.

Runs WORKER_SCRIPT under node in place of ego-browser; skips without node. Never the real browser or site.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import flow_bridge  # noqa: E402

NODE = shutil.which("node")
if not NODE:
    print("SKIP: node is missing")
    sys.exit(0)

# SCENARIO is a file: {"start": balance, "asked": balance at the question, "price": n, "late": n}; null = unreadable.
# "late": scans before the chat chip is identified (null = never).
STUB = r"""
const ASB = "https://flow.google.com/asb/";
const { readFileSync, writeFileSync } = await import("node:fs");
const scenario = () => JSON.parse(readFileSync(SCENARIO, "utf8"));
let started = false, approved = false, retried = false, retryClicks = 0, url = "about:blank", scans = 0;
const note = (what) => console.log("EVENT " + what);
const profiles = async () => [{ id: "1", name: "p", isDefault: false }];
const fakePage = {
  url: async () => url,
  goto: async (u) => { url = u; started = approved = retried = false; retryClicks = 0; scans = 0; },
  waitForSelector: async (s) => { if (s.includes("Skip")) throw new Error("none"); },
  waitForFileChooser: async () => ({ setFiles: async () => note("upload") }),
  click: async (s) => {
    if (s.includes("Start generation")) {
      if (scenario().intercept && !started) {
        started = "intercepted";
        note("start-intercepted");
        throw new Error("<div> intercepts pointer events");
      }
      started = true;
      note("start");
    }
    if (s.includes("Reject")) note("reject");
    if (s.includes("Approve")) { approved = true; note("approve"); }
  },
  keyboard: {
    insertText: async () => {},
    press: async (k) => note("key-" + k),
  },
  mouse: { click: async () => note("tile click") },
  evaluate: async (fn, arg) => {
    const src = String(fn);
    if (scenario().uploadDemand && src.includes("const imgChips")) {
      globalThis.document = { body: { innerText: "Failed\nFlow is experiencing high demand. Please try again later" } };
      return fn(arg);
    }
    if (fn === flowScan) {
      if (scenario().stuckHome) return null;
      if (scenario().stuckProject) {
        return { chips: 0, at: null, image: null, player: null, tiles: 0, tileUrls: [], tileText: "", thumbnail: false };
      }
      if (scenario().videoPostApproveFail) {
        return { chips: 0, at: null, image: null, player: null, tiles: 0, tileUrls: [], tileText: "", thumbnail: false };
      }
      if (scenario().videoPreApproveRecover) {
        return { chips: 0, at: null, image: null, player: approved ? ASB + "v-rec=m18" : null,
          tiles: approved ? 1 : 0, tileUrls: [], tileText: "", thumbnail: approved };
      }
      if (scenario().tryAgain) {
        const done = scenario().tryAgain === "recover" && retried;
        return { chips: 0, at: null, image: done ? ASB + "retried=s1600-rw" : null,
          player: null, tiles: 0, tileUrls: [], tileText: "", thumbnail: false };
      }
      if (scenario().highDemand) {
        const done = scenario().highDemand === "recover" && retryClicks >= 1;
        return { chips: 0, at: null, image: done ? ASB + "hd-ok=s1600-rw" : null,
          player: null, tiles: 0, tileUrls: [], tileText: "", thumbnail: false };
      }
      const known = arg.before.includes(ASB + "source=s1");
      if (approved) note("scan known=" + known);
      const { late } = scenario();
      const chips = late !== null && ++scans > late ? 1 : 0;
      if (!approved) note("chips " + chips);
      return { chips, at: null, image: null, player: approved ? ASB + "result=m18" : null, tiles: approved ? 1 : 0,
        tileUrls: [ASB + "source=s1"], tileText: "", thumbnail: approved };
    }
    if (src.includes("nzlxg")) {
      const remaining = scenario()[started ? "asked" : "start"];
      return remaining === null ? null : { remaining, limit: 50, reset_at: null };
    }
    if (src.includes("radiogroup")) {
      if (scenario().projectDemand) return { uploadFailed: true, highDemandHint: true, hasStop: false };
      if (scenario().stuckHome) return null;
      if (scenario().lowCostReply) {
        const msg = "Choose a lower-cost option below. Use Omni 1.2 Flash at 360p for 5s (5 credits) Use Omni 1.2 Flash at 360p for 4s (4 credits)";
        return { idle: false, hasStop: false, reply: msg, limitHint: false, noCreditsHint: true,
          maxOfferedCredits: 5, vi: false, question: null };
      }
      if (scenario().stuckProject) {
        return { idle: true, startEnabled: true, hasStop: false, reply: "", limitHint: false,
          noCreditsHint: false, highDemandHint: false, errorHint: false, hasRetryButton: false, vi: false, question: null };
      }
      if (scenario().videoPostApproveFail) {
        if (!approved) {
          return { idle: false, hasStop: false, reply: "", limitHint: false, noCreditsHint: false,
            highDemandHint: false, errorHint: false, hasRetryButton: false, vi: false,
            question: "1 video, 6 credits. Approve Reject" };
        }
        return { idle: false, hasStop: false, reply: "Something went wrong. Please try again.",
          limitHint: false, noCreditsHint: false, highDemandHint: false, errorHint: true, hasRetryButton: true,
          vi: false, question: null };
      }
      if (scenario().videoPreApproveRecover) {
        if (retryClicks < 1) {
          return { idle: false, hasStop: false, reply: "Something went wrong. Please try again.",
            limitHint: false, noCreditsHint: false, highDemandHint: false, errorHint: true, hasRetryButton: true,
            vi: false, question: null };
        }
        return { idle: false, hasStop: false, reply: "", limitHint: false, noCreditsHint: false,
          highDemandHint: false, errorHint: false, hasRetryButton: false, vi: false,
          question: approved ? null : "1 video, 6 credits. Approve Reject" };
      }
      if (scenario().tryAgain) {
        if (scenario().tryAgain === "recover" && retried) {
          return { idle: true, hasStop: false, reply: "", limitHint: false, noCreditsHint: false,
            errorHint: false, hasRetryButton: false, vi: false, question: null };
        }
        return { idle: false, hasStop: false, reply: "Something went wrong. Please try again.",
          limitHint: false, noCreditsHint: false, errorHint: true, hasRetryButton: true, vi: false, question: null };
      }
      if (scenario().highDemand) {
        if (scenario().highDemand === "recover" && retryClicks >= 1) {
          return { idle: true, hasStop: false, reply: "", limitHint: false, noCreditsHint: false,
            errorHint: false, highDemandHint: false, hasRetryButton: false, vi: false, question: null };
        }
        return { idle: false, hasStop: false,
          reply: "We are experiencing high demand right now. Please try again shortly.",
          limitHint: false, noCreditsHint: false, errorHint: false, highDemandHint: true,
          hasRetryButton: scenario().highDemand !== "no_button", vi: false, question: null };
      }
      return { idle: false, hasStop: true, reply: "", limitHint: false, vi: false,
        question: approved ? null : `1 video, ${scenario().price} credits. Approve Reject` };
    }
    if (src.includes("a2uiCount")) { note("snapshot"); return { path: "/", a2uiCount: 0, media: [], tail: "" }; }
    if (src.includes("startBtn")) return "url=/ start=enabled dialog=yes page: home";
    if (src.includes("start=")) return "url=/ start=enabled dialog=yes page: home";
    if (src.includes("try again")) { retried = true; retryClicks += 1; note("try-again"); return true; }
    if (src.includes("Start generation")) { note("dom-click"); return true; }
    if (src.includes("credentials")) return "data:image/png;base64,aGVsbG8=";
    return src.includes("mat-dialog-container") ? false : true;
  },
};
const createTaskSpace = async () => ({
  page: () => fakePage,
  finish: async () => {},
  newPage: async () => ({
    goto: async () => {}, url: async () => "x", close: async () => {},
    fetch: async (_u, { saveAs }) => {
      writeFileSync(saveAs, "\0\0\0\x18ftypmp42");
      return { ok: true };
    },
  }),
});
"""

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    shim = Path(tmp, "ego.cmd" if os.name == "nt" else "ego.sh")
    shim.write_text(f'@"{NODE}" --input-type=module -\n' if os.name == "nt"
                    else f'#!/bin/sh\nexec "{NODE}" --input-type=module -\n', encoding="utf-8")
    shim.chmod(0o755)
    scenario = Path(tmp, "scenario.json")
    build = flow_bridge.build_script
    flow_bridge.find_ego = lambda: str(shim)
    flow_bridge.start_ego_lite = lambda: None
    flow_bridge.build_script = lambda body, **values: build(STUB, SCENARIO=scenario.as_posix()) + build(body, **values)

    def balance(start, asked, late=0):
        scenario.write_text(json.dumps({"start": start, "asked": asked, "price": 12, "late": late}),
                            encoding="utf-8")

    balance(None, None)

    worker = flow_bridge.SpaceWorker("p")
    log = Path(worker.workdir, "worker.log")
    try:
        def run(start, asked, mode="edit", late=0):
            balance(start, asked, late)
            seen = log.stat().st_size
            clip = ((b"\0\0\0\x18ftypmp42", ".mp4"),)
            status, body, code, keep = worker.run_job(
                "paper boat", "16:9", 30, "video", 3, "360p", images=clip, mode=mode)
            events = [line[6:].strip() for line in log.read_text(encoding="utf-8")[seen:].splitlines()
                      if line.startswith("EVENT ")]
            return status, body, code, keep, events

        for mode in ("edit", None):
            status, body, code, keep, events = run(50, 10, mode)
            assert (status, code, keep) == (402, "no_credits", True), (status, body, code)
            assert "10 available" in body["error"] and "asks 12" in body["error"], body
            assert "reject" in events and "approve" not in events, events
            assert events.index("upload") < events.index("snapshot") == events.index("start") - 1, events
        assert flow_bridge.PROFILE_CREDITS.known_remaining("p") == 10

        # Enough, exactly enough, and unknown: approved, and the sources seen so far are excluded from then on.
        for start, asked in ((50, 50), (50, 12), (None, None)):
            status, body, code, _, events = run(start, asked)
            assert (status, code, body.get("credits")) == (200, "ok", 12), (start, asked, status, body)
            assert events.count("approve") == 1 and "reject" not in events, events
            assert "scan known=true" in events and "scan known=false" not in events, events
            assert "tile click" not in events, "a playing tile must not be clicked"
        # The question comes before the chips are identified: answered only once they are.
        status, body, code, _, events = run(50, 50, late=2)
        assert (status, code) == (200, "ok") and events.count("approve") == 1, (status, body, events)
        assert events.count("chips 0") >= 2 and events.index("chips 1") < events.index("approve"), events
        # Balance unreadable at the question: the one read at the start of this job counts.
        status, _, code, _, events = run(10, None)
        assert (status, code) == (402, "no_credits") and "approve" not in events, (status, code, events)
        # Known to be too low before anything is sent: no upload, and no estimate stated as the price.
        status, body, code, _, events = run(0, 0)  # an edit needs only 1 before asking
        assert (status, code, events) == (402, "no_credits", []) and "need" not in body["error"], (body, events)
        # Never identified: rejected, nothing approved. Last: this error ends the worker.
        status, body, code, _, events = run(50, 50, late=None)
        assert code != "ok" and "references were not attached (0 of 1)" in body["error"], (status, body, code)
        assert "reject" in events and "approve" not in events, events
    finally:
        worker.close()

    # Overlay intercepts pointer events on Start: Escape dismisses it and real click retries.
    worker_i = flow_bridge.SpaceWorker("p")
    log_i = Path(worker_i.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 12, "late": 0, "intercept": True}),
                            encoding="utf-8")
        seen = log_i.stat().st_size
        status, body, code, keep = worker_i.run_job("paper boat", "16:9", 30, "video", 3, "360p")
        events = [line[6:].strip() for line in log_i.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code) == (200, "ok"), (status, body, code, events)
        assert events.index("start-intercepted") < events.index("key-Escape") < events.index("start"), events
    finally:
        worker_i.close()

    # Stuck on Flow home page after clicking Start: fail fast with not_started + url diagnostic (no 240s hang).
    worker_s = flow_bridge.SpaceWorker("p")
    log_s = Path(worker_s.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 12, "late": 0, "stuckHome": True}),
                            encoding="utf-8")
        seen = log_s.stat().st_size
        # Keep the worker timeout long enough (35s) that only the fast-fail guard can trip inside test time.
        orig_call = worker_s._call
        def fast_start_call(payload, timeout):
            return orig_call({**payload, "startTimeoutMs": 5000}, timeout)
        worker_s._call = fast_start_call
        status, body, code, keep = worker_s.run_job("cat", "16:9", 35, "image", None, None)
        events = [line[6:].strip() for line in log_s.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert code == "not_started" and not keep and status == 502, (status, body, code, keep, events)
        assert "url=/" in body["error"], body
        assert "key-Escape" in events, events
    finally:
        worker_s.close()

    # Flow replies directly with "Choose a lower-cost option below... (5 credits)" (start=disabled, no radio group).
    # Must fail fast with 402 no_credits and correct the stale 23-credit cache down to 5!
    flow_bridge.PROFILE_CREDITS.clear()
    worker_c = flow_bridge.SpaceWorker("p")
    try:
        scenario.write_text(json.dumps({"start": 23, "asked": 23, "price": 6, "late": 0, "lowCostReply": True}),
                            encoding="utf-8")
        status, body, code, keep = worker_c.run_job("clip", "16:9", 35, "video", 6, "360p")
        assert (status, code, keep) == (402, "no_credits", True), (status, body, code, keep)
        assert flow_bridge.PROFILE_CREDITS.known_remaining("p") == 5, flow_bridge.PROFILE_CREDITS.get("p")
        # Subsequent 6s 360p job on same profile is rejected immediately without booting a browser.
        st_next, body_next = flow_bridge.run_job(
            "clip", "16:9", 30, "video", 6, "360p", "p",
            attempt=lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not call attempt")),
            pool=flow_bridge.FlowPool(2, 1, 8), credits_store=flow_bridge.PROFILE_CREDITS)
        assert st_next == 402 and "requires 6" in body_next["error"], (st_next, body_next)
    finally:
        worker_c.close()

    # Flow shows "Something went wrong. Please try again." + Try again button (start=disabled, no Stop).
    # Image: click Try again ONCE and succeed when Flow recovers.
    worker_r = flow_bridge.SpaceWorker("p")
    log_r = Path(worker_r.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "tryAgain": "recover"}),
                            encoding="utf-8")
        seen = log_r.stat().st_size
        status, body, code, keep = worker_r.run_job("cat", "16:9", 35, "image", None, None)
        events = [line[6:].strip() for line in log_r.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code, keep) == (200, "ok", True), (status, body, code, keep, events)
        assert events.count("try-again") == 1, events
    finally:
        worker_r.close()

    # Image: if Flow keeps failing after 1 Try again, fail fast with 502 failed (never hang until 504).
    worker_f = flow_bridge.SpaceWorker("p")
    log_f = Path(worker_f.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "tryAgain": "fail"}),
                            encoding="utf-8")
        seen = log_f.stat().st_size
        status, body, code, keep = worker_f.run_job("cat", "16:9", 35, "image", None, None)
        events = [line[6:].strip() for line in log_f.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code, keep) == (502, "failed", False), (status, body, code, keep, events)
        assert events.count("try-again") == 1, events
        assert "Something went wrong" in body["error"], body
    finally:
        worker_f.close()

    # Video BEFORE approval: Try again is safe (0 credits charged yet) -> retries once, approves, succeeds.
    worker_vp = flow_bridge.SpaceWorker("p")
    log_vp = Path(worker_vp.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "videoPreApproveRecover": True}),
                            encoding="utf-8")
        orig_vp = worker_vp._call
        worker_vp._call = lambda payload, timeout: orig_vp({**payload, "retryDelayMs": 50}, timeout)
        seen = log_vp.stat().st_size
        status, body, code, keep = worker_vp.run_job("clip", "16:9", 35, "video", 6, "360p")
        events = [line[6:].strip() for line in log_vp.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code, keep) == (200, "ok", True), (status, body, code, keep, events)
        assert events.count("try-again") == 1 and events.count("approve") == 1, events
    finally:
        worker_vp.close()

    # Video AFTER approval: fail fast with 502 failed and NEVER auto-click Try again (avoid double charge).
    worker_v = flow_bridge.SpaceWorker("p")
    log_v = Path(worker_v.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "videoPostApproveFail": True}),
                            encoding="utf-8")
        seen = log_v.stat().st_size
        status, body, code, keep = worker_v.run_job("clip", "16:9", 35, "video", 6, "360p")
        events = [line[6:].strip() for line in log_v.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code, keep) == (502, "failed", False), (status, body, code, keep, events)
        assert events.count("approve") == 1 and "try-again" not in events, events
    finally:
        worker_v.close()

    # Stuck inside /project/ with start=enabled and empty reply: retries Start once, then fails fast with not_started.
    worker_sp = flow_bridge.SpaceWorker("p")
    log_sp = Path(worker_sp.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "stuckProject": True}),
                            encoding="utf-8")
        orig_sp = worker_sp._call
        worker_sp._call = lambda payload, timeout: orig_sp({**payload, "graceMs": 1500}, timeout)
        seen = log_sp.stat().st_size
        status, body, code, keep = worker_sp.run_job("clip", "16:9", 35, "video", 6, "360p")
        events = [line[6:].strip() for line in log_sp.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code, keep) == (502, "not_started", False), (status, body, code, keep, events)
        assert events.count("start") == 2, events
    finally:
        worker_sp.close()

    # High demand on image with Try again button: auto-clicks Try again and succeeds (200 ok).
    worker_hd = flow_bridge.SpaceWorker("p")
    log_hd = Path(worker_hd.workdir, "worker.log")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "highDemand": "recover"}),
                            encoding="utf-8")
        orig_hd_call = worker_hd._call
        worker_hd._call = lambda payload, timeout: orig_hd_call({**payload, "retryDelayMs": 50}, timeout)
        seen = log_hd.stat().st_size
        status, body, code, keep = worker_hd.run_job("cat", "16:9", 35, "image", None, None)
        events = [line[6:].strip() for line in log_hd.read_text(encoding="utf-8")[seen:].splitlines()
                  if line.startswith("EVENT ")]
        assert (status, code, keep) == (200, "ok", True), (status, body, code, keep, events)
        assert events.count("try-again") == 1, events
    finally:
        worker_hd.close()

    # High demand on image without Try again button: fails fast with 503 high_demand so run_job retries cleanly.
    worker_hd2 = flow_bridge.SpaceWorker("p")
    try:
        scenario.write_text(json.dumps({"start": 50, "asked": 50, "price": 6, "late": 0, "highDemand": "no_button"}),
                            encoding="utf-8")
        status, body, code, keep = worker_hd2.run_job("cat", "16:9", 35, "image", None, None)
        assert (status, code, keep) == (503, "high_demand", False), (status, body, code, keep)
        assert "high demand" in body["error"].lower(), body
    finally:
        worker_hd2.close()

    for phase in ("uploadDemand", "projectDemand"):
        worker = flow_bridge.SpaceWorker("p")
        try:
            scenario.write_text(json.dumps({"start": 50, "asked": 50, phase: True}), encoding="utf-8")
            status, body, code, keep = worker.run_job("cat", "16:9", 30, "video", 3, "360p",
                                                      images=((b"ref", ".png"),))
            assert (status, code, keep) == (503, "upload_high_demand", False), (status, body, code)
            events = Path(worker.workdir, "worker.log").read_text(encoding="utf-8")
            assert "EVENT approve" not in events and ("EVENT start" in events) == (phase == "projectDemand")
        finally:
            worker.close()

    # run_job automatically retries image on high_demand across profiles AND on a single pinned profile!
    hd_calls = []
    def hd_attempt(prompt, ratio, timeout, kind, duration, resolution, profile, **_kw):
        hd_calls.append(profile)
        if len(hd_calls) < 3:
            return 503, {"error": "Flow is under high demand"}, "high_demand"
        return 200, {"b64": "aGVsbG8=", "mime": "image/png"}, "ok"
    st_hd, bd_hd = flow_bridge.run_job(
        "cat", "16:9", 30, "image", None, None, "solo",
        attempt=hd_attempt, allowed=["solo"], pool=flow_bridge.FlowPool(2, 1, 8),
        high_demand_retries=2, high_demand_delay=0.01)
    assert (st_hd, bd_hd.get("profile"), hd_calls) == (200, "solo", ["solo", "solo", "solo"]), (st_hd, bd_hd, hd_calls)

    # not_started is eligible for Auto profile failover (nothing generated or charged).
    assert "not_started" in flow_bridge.SWITCH, flow_bridge.SWITCH
    tried = []
    def fake_attempt(prompt, ratio, timeout, kind, duration, resolution, profile, **_kw):
        tried.append(profile)
        if profile == "a":
            return 502, {"error": "Flow did not leave the home page"}, "not_started"
        return 200, {"b64": "aGVsbG8=", "mime": "image/png"}, "ok"
    st, bd = flow_bridge.run_job("cat", "16:9", 30, "image", None, None, None,
                                 attempt=fake_attempt, allowed=["a", "b"], pool=flow_bridge.FlowPool(2, 1, 8))
    assert (st, bd.get("profile"), tried) == (200, "b", ["a", "b"]), (st, bd, tried)

print("OK")
