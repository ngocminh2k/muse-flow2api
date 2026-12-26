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
let started = false, approved = false, url = "about:blank", scans = 0;
const note = (what) => console.log("EVENT " + what);
const profiles = async () => [{ id: "1", name: "p", isDefault: false }];
const fakePage = {
  url: async () => url,
  goto: async (u) => { url = u; started = approved = false; scans = 0; },
  waitForSelector: async (s) => { if (s.includes("Skip")) throw new Error("none"); },
  waitForFileChooser: async () => ({ setFiles: async () => note("upload") }),
  click: async (s) => {
    if (s.includes("Start generation")) { started = true; note("start"); }
    if (s.includes("Reject")) note("reject");
    if (s.includes("Approve")) { approved = true; note("approve"); }
  },
  keyboard: { insertText: async () => {} },
  mouse: { click: async () => note("tile click") },
  evaluate: async (fn, arg) => {
    const src = String(fn);
    if (fn === flowScan) {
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
    if (src.includes("radiogroup")) return { idle: false, hasStop: true, reply: "", limitHint: false, vi: false,
      question: approved ? null : `1 video, ${scenario().price} credits. Approve Reject` };
    if (src.includes("a2uiCount")) { note("snapshot"); return { path: "/", a2uiCount: 0, media: [], tail: "" }; }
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

print("OK")
