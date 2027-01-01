"""The browser that draws what an AI wrote reaches nobody, WebRTC included, and runs in its own sandbox.

The receiver is a socket of this computer. Where Playwright's own browser cannot be had, CLIPEN_TRY_ENGINE names an Electron that
stands in for it: it gets the very switches the browser would have got and is driven by the same code."""

import json
import os
import re
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from clipen.onefilm import browser as film_browser
from clipen.onefilm import drawing
from clipen.painting import browser

ENGINE = os.environ.get("CLIPEN_TRY_ENGINE")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

# What a script of a layer can try: the page's own, its old name, and what an empty frame has of its own.
LEAK = """
frame(async () => {
  const f = document.createElement('iframe'); if (%s) document.body.append(f);
  for (const C of [window.RTCPeerConnection, window.webkitRTCPeerConnection, f.contentWindow?.RTCPeerConnection]) {
    if (!C) continue;
    const pc = new C({ iceServers: [{ urls: 'stun:%s' }] }); pc.createDataChannel('x');
    await pc.setLocalDescription(await pc.createOffer()); await new Promise((r) => setTimeout(r, 1200)); pc.close();
  }
})
"""


@contextmanager
def receiver():
    host = "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        try:  # WebRTC does not go out by the loopback everywhere.
            line.connect(("192.0.2.1", 9))
            host = line.getsockname()[0]
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.bind((host, 0))
        line.settimeout(0.1)
        heard, over = [], threading.Event()

        def listen():
            while not over.is_set():
                try:
                    heard.append(line.recvfrom(4096)[0])
                except OSError:
                    pass

        thread = threading.Thread(target=listen, daemon=True)
        thread.start()
        yield f"{host}:{line.getsockname()[1]}", heard
        over.set()
        thread.join()


def switches(playwright):
    """What Playwright starts the browser with when Clipen asks it to: noted by a program in its place."""
    with tempfile.TemporaryDirectory() as folder:
        said, stands_in = Path(folder) / "said", Path(folder) / "browser"
        stands_in.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{said}"\nexit 1\n')
        stands_in.chmod(0o755)
        launch = playwright.chromium.launch

        class Chromium:
            def launch(self, **options):
                options.pop("channel", None)
                return launch(executable_path=str(stands_in), **options)

        try:
            browser._browser(type("P", (), {"chromium": Chromium()}), None)
        except RuntimeError:
            pass
        return said.read_text().splitlines()


@contextmanager
def engine(playwright, sealed=True):
    """Electron with those switches, unless it is to reach a page of this computer, and a browser object as Playwright's own would be."""
    kept = [s for s in switches(playwright) if s.startswith(("--host-resolver", "--proxy", "--force-webrtc", "--use-angle", "--ignore-gpu", "--enable-unsafe"))] if sealed else []
    with tempfile.TemporaryDirectory() as folder, socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        (Path(folder) / "package.json").write_text('{"main":"m.cjs"}')
        (Path(folder) / "m.cjs").write_text("const{app,BrowserWindow}=require('electron');app.whenReady().then(()=>new BrowserWindow({transparent:true,frame:false,webPreferences:{backgroundThrottling:false}}).loadURL('about:blank'))")
        root = ["--no-sandbox"] if getattr(os, "geteuid", lambda: 1)() == 0 else []
        process = subprocess.Popen([ENGINE, *root, *kept, f"--remote-debugging-port={port}", f"--user-data-dir={folder}/p", folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            for wait in range(100):
                try:
                    there = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                    break
                except Exception:
                    time.sleep(0.2)

            class Context:
                """The one place it has, as a new one."""

                def __init__(self, **_):
                    self.of = there.contexts[0]

                def __getattr__(self, name):
                    return getattr(self.of, name)

                def new_page(self):
                    return self.of.pages[0]

            yield type("Browser", (), {"new_context": staticmethod(Context), "close": staticmethod(lambda: None), "version": there.version})
        finally:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def _can_draw():
    if sync_playwright is None or ENGINE:
        return bool(ENGINE)
    try:
        with sync_playwright() as playwright:
            browser._browser(playwright, None).close()
        return True
    except Exception:
        return False


@unittest.skipUnless(_can_draw(), "needs the browser that draws")
class NobodyIsReached(unittest.TestCase):
    def draw(self, layers, folder):
        """Several layers through the program that draws them without the app (python -m clipen.onefilm.browser)."""
        page = drawing.PAGE
        job = {
            "layers": [{"name": f"l{n}", "html": html, "width": 320, "height": 180, "seconds": 1.0, "own": None, "move": None} for n, html in enumerate(layers)],
            "wanted": [{"layer": n, "second": 0.5, "file": str(folder / f"{n}.png")} for n in range(len(layers))],
            "style": "", "script": "", "clips": {}, "fonts": {}, "scale": 1, "rate": 30, "folders": {},
            "files": {**{n: str(page / n) for n in ("index.html", "page.js")}, "job.json": str(folder / "job.json"), "a.svg": str(folder / "a.svg")},
        }  # fmt: skip
        (folder / "a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><rect width="9" height="9" fill="lime"/></svg>')
        (folder / "job.json").write_text(json.dumps(job))
        if not ENGINE:
            return film_browser.main(film_browser.Here(folder))
        real = sync_playwright

        @contextmanager
        def one():
            with real() as playwright, engine(playwright) as there:
                yield there

        with mock.patch("playwright.sync_api.sync_playwright", one), mock.patch.object(film_browser, "_browser", lambda there, _: there):
            return film_browser.main(film_browser.Here(folder))

    def tried(self, frame):
        with receiver() as (address, heard), tempfile.TemporaryDirectory() as folder:
            try:
                self.draw([f"<script>{LEAK % (json.dumps(frame), address)}</script>"], Path(folder))
            except Exception as error:  # A browser may end a page that tries: that reaches nobody either.
                self.assertIn("crash", str(error).lower())
            time.sleep(0.3)
            return len(heard)

    def test_webrtc_reaches_nobody(self):
        for frame in (False, True):
            with self.subTest(frame=frame):
                self.assertEqual(self.tried(frame), 0)

    def test_the_receiver_hears_a_browser_that_is_not_sealed(self):
        plain = lambda there, **options: there.new_context(service_workers="block", **options)
        unsealed = {"proxy": None, "args": []}
        launched = browser.launched

        def open_(playwright, args):
            class Chromium:
                launch = staticmethod(lambda **o: playwright.chromium.launch(**{**o, **unsealed, "args": args}))

            return launched(type("P", (), {"chromium": Chromium}), args)

        with mock.patch.object(film_browser, "sealed", plain), mock.patch.dict(film_browser.ALONE, clear=True), mock.patch.object(browser, "launched", open_):
            self.assertGreater(self.tried(True), 0)

    def test_either_lock_holds_alone(self):
        with mock.patch.dict(film_browser.ALONE, clear=True):
            self.assertEqual(self.tried(True), 0)
        with mock.patch.object(film_browser, "sealed", lambda there, **options: there.new_context(service_workers="block", **options)):
            self.assertEqual(self.tried(True), 0)

    def test_what_a_job_has_is_drawn_all_the_same(self):
        import cv2

        with tempfile.TemporaryDirectory() as folder:
            data = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='9' height='9'%3E%3Crect width='9' height='9' fill='red'/%3E%3C/svg%3E"
            told = self.draw([f'<img src="a.svg" style="position:absolute;left:0;top:0;width:60px;height:60px"><img src="{data}" style="position:absolute;left:100px;top:0;width:60px;height:60px"><b style="position:absolute;top:100px;color:#00f">字</b>'], Path(folder))
            picture = cv2.imread(f"{folder}/0.png", cv2.IMREAD_UNCHANGED)
        self.assertEqual(told["trouble"], [])
        self.assertEqual([picture[30, 30].tolist(), picture[30, 130].tolist(), picture[90, 300].tolist()], [[0, 255, 0, 255], [0, 0, 255, 255], [0, 0, 0, 0]])


@unittest.skipIf(sync_playwright is None or os.name == "nt", "needs Playwright")
class HowItIsStarted(unittest.TestCase):
    def said(self, confined=False):
        with sync_playwright() as playwright, mock.patch.object(browser, "_confined", lambda: confined):
            return switches(playwright)

    def test_it_has_its_sandbox_and_every_connection_goes_to_a_closed_door(self):
        said = self.said()
        self.assertNotIn("--no-sandbox", said)
        self.assertIn("--host-resolver-rules=MAP * ~NOTFOUND", said)
        self.assertIn("--force-webrtc-ip-handling-policy=disable_non_proxied_udp", said)
        self.assertIn("--proxy-server=http://127.0.0.1:9", said)
        self.assertIn("<-loopback>", next(s for s in said if s.startswith("--proxy-bypass-list")))

    def test_only_where_macos_confines_clipen_already_it_goes_without_one(self):
        self.assertIn("--no-sandbox", self.said(confined=True))
        self.assertFalse(browser._confined())

    def test_a_computer_that_lets_it_have_none_is_said_and_nothing_is_drawn(self):
        asked = []

        class Chromium:
            def launch(self, **options):
                asked.append(options["chromium_sandbox"])
                raise RuntimeError("BrowserType.launch: Target closed\n[pid=1][err] FATAL: No usable sandbox! Update your kernel")

        with self.assertRaisesRegex(RuntimeError, "沙盒|sandbox"):
            browser._browser(type("P", (), {"chromium": Chromium()}), None)
        self.assertEqual(asked, [True, True])

    def test_every_page_is_drawn_in_the_sealed_browser(self):
        source = Path(browser.__file__).parents[1]
        found = {str(p.relative_to(source)) for p in source.rglob("*.py") if re.search(r"chromium\.launch\(|\.new_context\(", p.read_text(encoding="utf-8"))}
        self.assertEqual(found, {str(Path("painting") / "browser.py")})


if __name__ == "__main__":
    unittest.main()
