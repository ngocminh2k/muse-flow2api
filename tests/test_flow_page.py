"""Which media on the Flow page is the result: flowScan of tools/flow_bridge.py against HTML fixtures.

Needs playwright and the headless Chromium shell; skips without them. Never the real site.
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
CHROME = next(iter(sorted(Path(os.environ.get("LOCALAPPDATA", ""), "ms-playwright").glob(
    "chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe"), reverse=True)), None)
if not sync_playwright or not CHROME:
    print("SKIP: playwright or its Chromium is missing")
    sys.exit(0)

import flow_bridge  # noqa: E402

ASB = "https://flow.google.com/asb/"
SIZES = {"wide": (1280, 640), "tallres": (288, 512), "tallsrc": (286, 512), "tallold": (288, 512)}


def img(asset, size="s1600-rw", cls=""):
    return f'<img class="{cls}" src="{ASB}{asset}={size}">'


def chip(asset, kind="image"):
    return (f'<flow-chat-ingredient-row><flow-{kind}-ingredient-chip>{img(asset, "s64")}'
            f"</flow-{kind}-ingredient-chip></flow-chat-ingredient-row>")


def image_tile(asset):
    return f"<flow-image-tile>{img(asset)}</flow-image-tile>"


def video_tile(asset, playing=""):
    video = f'<video src="{ASB}{playing}=m18"></video>' if playing else ""
    return f"<flow-video-tile>{img(asset, cls='thumbnail')}{video}</flow-video-tile>"


# A: chat with a result gallery. B: a project grid where the upload is itself a tile.
def layout_a(chips, tiles):
    return (f"<flow-chat-feed>{chips}<flow-a2ui-message-renderer>{''.join(tiles)}"
            "</flow-a2ui-message-renderer></flow-chat-feed>")


def layout_b(chips, tiles):
    return f"<main>{''.join(tiles)}</main><aside>{chips}</aside>"


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=str(CHROME))
    page = browser.new_page()
    html = {"body": ""}

    def serve(route):
        if "/asb/" not in route.request.url:
            return route.fulfill(content_type="text/html", body=html["body"])
        width, height = next((size for name, size in SIZES.items() if name in route.request.url), (640, 640))
        route.fulfill(content_type="image/svg+xml",
                      body=f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"/>')

    page.route("**/*", serve)

    def scan(body, path="project/x", **args):
        html["body"] = "<!doctype html>" + body
        page.goto("https://flow.google.com/" + path)
        page.wait_for_function("[...document.images].every((i) => i.complete)"
                               " && [...document.querySelectorAll('video')].every((v) => v.currentSrc)")
        return page.evaluate("(a) => {" + flow_bridge.PAGE_JS + "return flowScan(a); }",
                             {"files": 1, "approved": True, "before": [], "want": 1, "loose": False,
                              "scroll": False, **args})

    for layout in (layout_a, layout_b):
        name = layout.__name__
        source, result = image_tile("src1"), image_tile("res1")
        for loose in (False, True):
            assert scan(layout(chip("src1"), [source]), loose=loose)["image"] is None, name
            assert scan(layout("", [source]), loose=loose)["image"] is None, name + " before the chip shows"
            got = scan(layout(chip("src1"), [source, result]), loose=loose)
            assert got["image"] == ASB + "res1=s1600-rw", (name, got)
        # On the page before Start, in another size and without a chip for it.
        got = scan(layout(chip("src1"), [image_tile("old")]), before=[ASB + "old=s300"])
        assert got["image"] is None, (name, got)
        wide = layout(chip("src1"), [source, image_tile("wide")])
        assert scan(wide)["image"] is None and scan(wide, loose=True)["image"] == ASB + "wide=s1600-rw", name

        # Video: the chip shares its asset with the source tile, which may show up late.
        source, result = video_tile("vsrc"), video_tile("vres")
        got = scan(layout(chip("vsrc", "video"), [source]), scroll=True)
        assert got["tiles"] == 0 and not got["thumbnail"] and got["at"] is None, (name, got)
        # Even without a matching chip, whatever shows before the approval is a source.
        other = chip("other", "video")
        waiting = scan(layout(other, [video_tile("vsrc", "play-source")]), approved=False, scroll=True)
        assert waiting["tiles"] == 0 and waiting["at"] is None and waiting["player"] is None, (name, waiting)
        known = waiting["tileUrls"]
        assert ASB + "vsrc=s1600-rw" in known and ASB + "play-source=m18" in known, (name, known)
        got = scan(layout(other, [source]), before=known, scroll=True)
        assert got["tiles"] == 0 and not got["thumbnail"] and got["at"] is None, (name, got)
        for tiles in ([source, result], [result, source]):
            got = scan(layout(other, tiles), before=known, scroll=True)
            assert got["tiles"] == 1 and got["thumbnail"] and got["at"] and not got["player"], (name, got)
        playing = [video_tile("vres", "play-result"), video_tile("vsrc", "play-source")]
        got = scan(layout(other, playing), before=known, scroll=True)
        # Playing: no click target, a click would pause it.
        assert got["player"] == ASB + "play-result=m18" and got["at"] is None, (name, got)

    # New Flow opens the result in a video editor: plain <video> outside flow-video-tile.
    editor = f'<div class="video-editor"><video src="{ASB}edit-result=m18"></video></div>'
    got = scan(layout_b("", [editor]), files=0, approved=False)
    assert got["player"] == ASB + "edit-result=m18" and got["thumbnail"], got
    got = scan(layout_b("", [editor]), files=0, before=[ASB + "edit-result=m18"])
    assert got["player"] is None and not got["thumbnail"], got

    # Which chat chips are identified: a loaded image or a video source; a video chip with no media at all.
    def row(kind, media):
        return (f"<flow-chat-ingredient-row><flow-{kind}-ingredient-chip>{media}"
                f"</flow-{kind}-ingredient-chip></flow-chat-ingredient-row>")

    for body, count in ((chip("src1"), 1), (chip("vsrc", "video"), 1), (row("image", "<img>"), 0),
                        (row("image", ""), 0), (row("video", "<img>"), 0), (row("video", "<video></video>"), 0),
                        (row("video", f'<video src="{ASB}play-source=m18"></video>'), 1),
                        (row("video", ""), 1), ("", 0)):
        html_body = f"<flow-chat-feed>{body}</flow-chat-feed>"
        if "<video></video>" in body:  # no source: scan() would wait for one
            html["body"] = "<!doctype html>" + html_body
            page.goto("https://flow.google.com/project/x")
            got = page.evaluate("(a) => {" + flow_bridge.PAGE_JS + "return flowScan(a); }",
                                {"files": 1, "approved": False, "before": [], "want": 1, "loose": False,
                                 "scroll": False})
        else:
            got = scan(html_body)
        assert got["chips"] == count, (body, got["chips"])

    # Measured on the real page: portrait tiles in layout B are 512 px on the longer side, under 300 px wide.
    def grid(*assets):
        return "<flow-grid-tile-container>" + "".join(
            f"<flow-tile-container><flow-image-tile>{img(a, 's512-rw')}</flow-image-tile></flow-tile-container>"
            for a in assets) + "</flow-grid-tile-container>"

    def side(asset):
        return f"<flow-agent-session-thumbnail>{img(asset, 's512-rw')}</flow-agent-session-thumbnail>"

    portrait = {"want": 9 / 16}
    for tiles in (("tallsrc", "tallres"), ("tallres", "tallsrc")):
        got = scan(side("tallres") + grid(*tiles) + chip("tallsrc"), **portrait)
        assert got["image"] == ASB + "tallres=s512-rw", got
    for loose in (False, True):
        assert scan(side("tallsrc") + grid("tallsrc") + chip("tallsrc"), loose=loose, **portrait)["image"] is None
    # A session of an earlier job in the side bar is not the result, also without references.
    assert scan(side("tallold"), files=0, **portrait)["image"] is None
    assert scan(side("tallold") + grid("tallres"), files=0, **portrait)["image"] == ASB + "tallres=s512-rw"

    # Without files nothing but the earlier page content is filtered.
    assert scan(layout_b("", [image_tile("res1")]), files=0)["image"] == ASB + "res1=s1600-rw"
    assert scan(layout_b("", [image_tile("res1")]), files=0, before=[ASB + "res1=s64"])["image"] is None
    assert scan(layout_b("", [video_tile("vres")]), files=0, approved=False)["tiles"] == 1
    assert scan(layout_b("", [image_tile("res1")]), files=0, path="") is None
    browser.close()

print("OK")
