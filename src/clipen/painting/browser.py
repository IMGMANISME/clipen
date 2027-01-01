"""Draws a painting without the app: the same sealed page, in the browser Clipen draws its other graphics with.

Runs as its own process (``python -m clipen.painting.browser <job folder>``), so a page that hangs can be stopped. It
draws on the graphics card when the browser can reach it, and on the processor otherwise."""

import base64
import ctypes
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote

from clipen.i18n import tr

ORIGIN = "https://clipen.local/paint/"
KINDS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".jpg": "image/jpeg",
    ".png": "image/png",
}
# What Chromium says where the system lets it have no sandbox.
_NO_SANDBOX = re.compile(r"no usable sandbox|without --no-sandbox|setuid sandbox|sandbox initialization failed|sandbox cannot access", re.I)
# Said with the page itself: a browser that knows it (152 and later) lets the page, and every frame in it, connect to nobody else.
ALONE = {"connection-allowlist": "(response-origin);webrtc=block"}
# The three things the page can ask for, as the app's own page has them (desktop/app/paint-preload.cjs).
_BRIDGE = """
window.clipenPaint = {
  save: async (index, name, bytes) => {
    let text = ''; const all = new Uint8Array(bytes);
    for (let i = 0; i < all.length; i += 32768) text += String.fromCharCode(...all.subarray(i, i + 32768));
    return window.__paintSave(index, name, btoa(text));
  },
  need: (wanted) => window.__paintNeed(JSON.stringify(wanted)),
  say: (text) => window.__paintSay(String(text)),
  done: (answer) => window.__paintDone(JSON.stringify(answer)),
};
"""


def _answer(route, job):
    url = route.request.url
    if not url.startswith(ORIGIN):
        return route.abort()
    name = unquote(re.split(r"[?#]", url[len(ORIGIN) :])[0])
    path = job["files"].get(name)
    if path is None:
        place, _, last = name.rpartition("/")
        folder = job["folders"].get(place + "/")
        path = str(Path(folder) / last) if folder and re.fullmatch(r"[\w-]+\.[A-Za-z0-9]+", last) else None
    if path is None or not Path(path).is_file():
        return route.fulfill(status=404, body="")
    body = b"" if route.request.method == "HEAD" else Path(path).read_bytes()
    kind = KINDS.get(Path(path).suffix.lower(), "application/octet-stream")
    return route.fulfill(status=200, body=body, headers={"content-type": kind, **ALONE})


def _confined():
    """Whether macOS runs this process under rules already (footage_guard.py): it lets no program in there make a sandbox of its own."""
    if sys.platform != "darwin":
        return False
    try:
        return bool(ctypes.CDLL(None).sandbox_check(os.getpid(), None, 0))
    except (AttributeError, OSError):
        return False


def launched(playwright, args):
    """The browser Clipen draws with, whatever it is to draw: in its own sandbox, and with no way out to the network. What an AI
    wrote runs in it, and what a page takes away from itself a frame of that page has again, so the browser is told."""
    options = {
        "headless": True,
        # Playwright leaves it off unless it is asked for. One that cannot be had is said, never left off quietly.
        "chromium_sandbox": not _confined(),
        "proxy": {"server": "http://127.0.0.1:9"},
        "args": ["--host-resolver-rules=MAP * ~NOTFOUND", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", *args],
    }
    problems = []
    for one in ({}, {"channel": "chrome"}):
        try:
            return playwright.chromium.launch(**options, **one)
        except Exception as error:  # Not downloaded yet; try Google Chrome next.
            problems.append(str(error))
    if any(_NO_SANDBOX.search(said) for said in problems):
        raise RuntimeError(
            tr(
                "這台電腦不讓畫圖的瀏覽器在保護（沙盒）裡執行，所以沒有畫。請不要用系統管理員（root）身分執行 Clipen；在 Linux 上還要允許一般使用者建立 user namespace。",
                "This computer does not let the browser that draws run in its sandbox, so nothing was drawn. Do not run Clipen as root; on Linux, also allow unprivileged user namespaces.",
            )
        )
    raise RuntimeError(" / ".join(said.splitlines()[0] for said in problems))


def sealed(browser, **options):
    """A fresh profile in it whose pages are offline, WebRTC and all: they get what Clipen hands them (route) and nothing else."""
    context = browser.new_context(service_workers="block", **options)
    context.set_offline(True)
    return context


def _browser(playwright, software):
    card = ["--use-angle=metal"] if sys.platform == "darwin" else ["--use-angle=d3d11"] if os.name == "nt" else []
    drawn = ["--use-angle=swiftshader"] if software or not card else [*card, "--enable-gpu"]
    return launched(playwright, ["--no-first-run", "--ignore-gpu-blocklist", "--enable-unsafe-swiftshader", *drawn])


def main(folder):
    from playwright.sync_api import sync_playwright

    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    answered = []

    def save(index, name, text):
        if not isinstance(index, int) or not re.fullmatch(r"[0-9a-f]{40}", str(name)):
            raise ValueError("refused")
        if text:
            target = Path(job["kept"]) / f"{name}.{'png' if job.get('layer') else 'jpg'}"
            partial = target.with_suffix(f".{os.getpid()}.part")
            partial.write_bytes(base64.b64decode(text))
            os.replace(partial, target)
        with (folder / "frames.txt").open("a", encoding="utf-8") as stream:
            stream.write(f"{index}\t{name}\n")

    def need(wanted):
        partial = folder / "need.part"
        partial.write_text(wanted, encoding="utf-8")
        os.replace(partial, folder / "need.json")
        while not (folder / "ready.json").is_file():
            time.sleep(0.02)
        text = (folder / "ready.json").read_text(encoding="utf-8")
        (folder / "ready.json").unlink()
        return json.loads(text)

    def said(text):
        with (folder / "said.txt").open("a", encoding="utf-8") as stream:
            stream.write(str(text)[:500].replace("\n", " ") + "\n")

    with sync_playwright() as playwright:
        browser = _browser(playwright, job.get("software"))
        try:
            context = sealed(browser, viewport={"width": 640, "height": 360})
            context.route("**/*", lambda route: _answer(route, job))
            page = context.new_page()
            for name, function in (("Save", save), ("Need", need), ("Say", said)):
                page.expose_function(f"__paint{name}", function)
            page.expose_function("__paintDone", lambda text: answered.append(json.loads(text)))
            page.add_init_script(_BRIDGE)
            page.on("crash", lambda _: answered.append({"error": "the drawing process stopped", "broke": True}))
            page.goto(f"{ORIGIN}index.html")
            while not answered:
                page.wait_for_timeout(50)
        finally:
            browser.close()
    return answered[0]


if __name__ == "__main__":
    here = Path(sys.argv[1])
    try:
        result = main(here)
    except Exception as error:  # noqa: BLE001 - told to the process that asked for the drawing
        result = {"error": f"{type(error).__name__}: {error}", "broke": True}
    (here / "result.part").write_text(json.dumps(result), encoding="utf-8")
    os.replace(here / "result.part", here / "result.json")
