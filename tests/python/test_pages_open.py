"""The three pages of a project, opened in a browser as large as a 14-inch screen and a large one: what they are for is there to be seen,
in the editor also while something is changed by hand and while an AI is at work.

Wants the pages built (apps/web/dist) and a browser for Playwright; without them it is left out."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np
import test_by_hand_film as by_hand
from test_sealed_browser import ENGINE, engine

ROOT = Path(__file__).resolve().parents[2]
BUILT = ROOT / "apps" / "web" / "dist"
SCREENS = ((1512, 850), (2560, 1340))
PROGRAM = """import sys
from pathlib import Path
work, built = Path(sys.argv[1]), Path(sys.argv[2])
from clipen.controller import LocalSessionAuthority, ProviderState, ProviderStatus
from clipen.controller.server import ServerPaths, run_server
data = work / "data"
(data / "provider-attempts").mkdir(parents=True)
run_server(ServerPaths(static_root=built, attempt_root=data / "provider-attempts", projects_root=work / "projects", instance_root=data),
  ProviderStatus("Codex", ProviderState.READY, "ok", "codex"), LocalSessionAuthority(), browser_open=lambda url: (work / "url").write_text(url) or True)
"""
# The AI sets down the film of `film.html` and then goes on thinking until it is stopped.
THINKS = """import time
from pathlib import Path as _Path
from clipen.editing import coordinator, one_film
from clipen.onefilm.table import Table
class Speaks:
    display_name = "Stand-in"
    def __init__(self, root):
        self._attempt_root = root
    def execute(self, attempt, cancel=None):
        table = Table(_Path(attempt.server[attempt.server.index("--folder") + 1]))
        table.call("write_film", {"film": (work / "film.html").read_text(encoding="utf-8")})
        while cancel is None or not cancel.is_set():
            time.sleep(0.1)
coordinator.EditAgentCoordinator._one_film = lambda self, provider: one_film.OneFilm(self.repository, self.attempt_root, provider, self.local_runtime, adapter_factory=Speaks)
"""
# The AI gives the first shot other footage and hands the film over.
CHANGES = THINKS.replace("""        table.call("write_film", {"film": (work / "film.html").read_text(encoding="utf-8")})
        while cancel is None or not cancel.is_set():
            time.sleep(0.1)
""", """        table.call("change_film", {"changes": [{"find": 'clip="c1" from="0" seconds="1"', "replace": 'clip="c2" from="0" seconds="1.5"'}]})
        table.call("hand_over", {"says": "The blue one comes first.", "missing": []})
        table.close()
        return SimpleNamespace(payload={}, usage=None)
""").replace("import time\n", "import time\nfrom types import SimpleNamespace\n")
WORDS = '<layer name="{}"><p style="position:absolute;left:200px;top:{}px;font:900 120px sans-serif;color:#fff">{}</p></layer>'
# Two cards at once, what the camera does and a look over all of it: five tracks with the main picture, the lowest.
FIVE = f"""<film size="1920x1080" look="contrast: .1"><shot name="a" clip="c1" seconds="1.5" camera="zoom: 1 -> 1.1">{WORDS.format("title", 300, "Seaside Walk")}{WORDS.format("under", 600, "A calm day")}</shot></film>"""


@unittest.skipUnless((BUILT / "index.html").is_file(), "the pages are not built")
class PagesOpenTests(unittest.TestCase):
    for _name in ("checked", "opened", "ended", "start", "events", "played", "begin", "seen"):
        locals()[_name] = getattr(by_hand.ByHandFilmTests, _name)

    def setUp(self):
        by_hand.whole.OneFilmTests.setUp(self)
        try:
            from playwright.sync_api import sync_playwright

            playwright = sync_playwright().start()
            self.addCleanup(playwright.stop)
            if ENGINE:
                there = engine(playwright, sealed=False)
                self.page = there.__enter__().new_context().new_page()
                self.addCleanup(there.__exit__, None, None, None)
            else:
                browser = playwright.chromium.launch(
                    args=["--no-sandbox"] if getattr(os, "geteuid", lambda: 1)() == 0 else []
                )
                self.addCleanup(browser.close)
                self.page = browser.new_context().new_page()
        except Exception as error:  # noqa: BLE001 - whatever keeps it from starting
            self.skipTest(f"no browser: {str(error)[:200]}")

    def opened_page(self, more=""):
        """The page of a program of its own that has a copy of the project. more: what that program does differently."""
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.work = work = Path(place.name)
        shutil.copytree(self.projects.root, work / "projects")
        (work / "film.html").write_text(FIVE, encoding="utf-8")
        program = PROGRAM.replace("data = work", f"{more}data = work", 1)
        with open(work / "log", "w") as log:
            server = subprocess.Popen(
                [sys.executable, "-c", program, str(work), str(BUILT)],
                stdin=subprocess.PIPE,  # The app's own Clipen ends when nobody holds this any more.
                stdout=log,
                stderr=log,
                env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOME": str(work)},
            )
        self.addCleanup(server.communicate)
        self.addCleanup(server.terminate)
        until = time.monotonic() + 60
        while not (work / "url").is_file() or not (work / "url").read_text():
            self.assertTrue(server.poll() is None and time.monotonic() < until, (work / "log").read_text()[-600:])
            time.sleep(0.1)
        self.page.goto((work / "url").read_text())
        return self.page, self.page.url.split("?")[0].split("#")[0]

    def test_each_page_shows_what_it_is_for(self):
        self.begin()
        self.seen(5)
        page, here = self.opened_page()
        for wide, high in SCREENS:
            with self.subTest(screen=f"{wide}x{high}"):
                page.set_viewport_size({"width": wide, "height": high})
                page.goto(f"{here}?project={self.project}")
                self.look(page, wide, high)

    def editor(self, film=FIVE):
        """The editor in a 13-inch window, in the language with the longer words, with a film of five tracks."""
        self.begin(film)
        self.seen(5)
        page, here = self.opened_page()
        page.set_viewport_size({"width": 1456, "height": 819})
        page.evaluate("localStorage.setItem('clipen:locale', 'en')")
        page.goto(f"{here}?project={self.project}")
        page.click("[data-stage=edit]")
        page.wait_for_selector(".nle-clip")
        page.wait_for_timeout(600)
        return page

    def test_what_is_changed_by_hand_keeps_its_row_and_its_colours(self):
        page = self.editor()
        for n, clip in enumerate(("Seaside Walk", "A calm day")):
            page.locator(".nle-track.is-component .nle-clip", has_text=clip).first.click(position={"x": 12, "y": 8})
            page.wait_for_selector(".rv-element-own")
            words = page.locator(".rv-letters input[type=text]").first
            words.fill(f"{clip}!")
            page.wait_for_selector(".rv-element-foot button:has-text('Undo')")
            row = page.evaluate(
                "[...document.querySelectorAll('.rv-element-foot button')].map((b) => { const r = b.getBoundingClientRect(); return [b.innerText, Math.round(r.top + r.height / 2), r.right] })"
            )
            self.assertEqual(len(row), 4, row)
            self.assertLessEqual(max(r[1] for r in row) - min(r[1] for r in row), 1, row)
            self.assertLessEqual(
                max(r[2] for r in row),
                page.evaluate("document.querySelector('.rv-element-foot').getBoundingClientRect().right") + 1,
                row,
            )
            self.assertIn("Undo all" if n else "Undo", [r[0] for r in row])
        # All of the page selected: the picture keeps its colours. In a field the words are selected as ever.
        page.wait_for_timeout(1500)
        plain = page.locator(".rv-element-frame").screenshot()
        page.evaluate("getSelection().selectAllChildren(document.body)")
        page.wait_for_timeout(200)
        self.assertEqual(self.mean(page.locator(".rv-element-frame").screenshot()), self.mean(plain))
        words = page.locator(".rv-letters input[type=text]").first
        words.click()
        words.press("ControlOrMeta+a")
        self.assertEqual(words.evaluate("(one) => [one.selectionStart, one.selectionEnd]"), [0, len("A calm day!")])

    def test_a_shot_keeps_its_still_in_the_next_version(self):
        shot = '<shot name="{0}" clip="{1}" from="{2}" seconds="1">{3}</shot>'
        page = self.editor('<film size="1920x1080">' + "".join(shot.format(n, c, at, WORDS.format(f"t{n}", 300, f"Card {n}")) for n, c, at in (("a", "c1", 0), ("b", "c1", 1), ("c", "c2", 0), ("d", "c2", 1))) + "</film>")
        stills = """() => [...document.querySelectorAll('.is-shot .nle-clip')].map((one) => [one.dataset.id, one.style.backgroundImage.length > 9])"""
        page.wait_for_function(f"() => {{ const all = ({stills})(); return all.length === 4 && all.every((one) => one[1]) }}")
        page.evaluate(f"() => {{ window.seen = []; setInterval(() => window.seen.push(({stills})()), 10) }}")
        page.locator(".nle-track.is-component .nle-clip", has_text="Card b").first.click(position={"x": 12, "y": 8})
        page.wait_for_selector(".rv-element-own")
        page.click(".rv-element-gone")
        page.wait_for_function("() => window.seen.at(-1)[0][0] !== window.seen[0][0][0]", timeout=60_000)
        page.wait_for_timeout(1500)
        seen = page.evaluate("window.seen")
        self.assertEqual([one for one in seen if len(one) != 4 or not all(there for _, there in one)][:3], [])

    def test_the_film_goes_on_until_the_next_version_is_all_there(self):
        """That there is a new version is known before what is in it: nothing goes from the page in between."""
        self.begin('<film size="1920x1080"><shot name="a" clip="c1" from="0" seconds="1">' + WORDS.format("t", 300, "Seaside Walk") + "</shot></film>")
        self.seen(5)
        page, here = self.opened_page(CHANGES)
        page.set_viewport_size({"width": 1456, "height": 819})
        page.goto(f"{here}?project={self.project}")
        page.click("[data-stage=edit]")
        page.wait_for_selector(".rv-stage video")
        # What the AI says of the film stands beside the notes, or behind a tab.
        page.wait_for_selector(".rv-report, .rv-panel [role=tab]", state="attached")

        def later(route):
            page.wait_for_timeout(700)
            route.continue_()

        page.route("**/workbench", later)
        page.evaluate("""() => { window.seen = []; setInterval(() => { const q = (what) => document.querySelector(what)
            window.seen.push([q('.is-shot .nle-clip')?.dataset.id, Boolean(q('.rv-stage video')), Boolean(q('.rv-still-wait')), Boolean(q('.rv-report, .rv-panel [role=tab]'))]) }, 10) }""")
        page.fill(".rv-composer textarea", "another first shot")
        page.click(".rv-composer .ask-foot button:last-child")
        page.locator("dialog[open] button.primary").last.click()
        page.wait_for_function("() => window.seen.at(-1)[0] && window.seen.at(-1)[0] !== window.seen[0][0]", timeout=90_000)
        page.wait_for_timeout(2500)
        self.assertEqual([one for one in page.evaluate("window.seen") if one[1:] != [True, False, True]][:3], [])

    def test_a_change_of_letters_is_drawn_at_once_and_goes_in_once_it_is_seen(self):
        page = self.editor()
        page.locator(".nle-track.is-component .nle-clip", has_text="Seaside Walk").first.click(position={"x": 12, "y": 8})
        page.wait_for_selector(".rv-element-own")
        size, apply = page.locator(".rv-letters-row input[type=number]").first, page.locator(".rv-element-foot .primary")
        page.evaluate(
            """() => { window.asked = []; window.go = null; const was = window.fetch
            window.fetch = async (...one) => { if (!String(one[0]).endsWith('/element')) return was(...one)
              window.asked.push([performance.now() - window.at, one[1].body]); await new Promise((done) => { window.go = done }); return was(...one) } }"""
        )
        shown = "document.querySelector('.rv-element-own').src"
        for px in ("90", "150", "70"):
            before = page.evaluate(shown)
            size.evaluate("(one) => one.addEventListener('blur', () => { window.at = performance.now() }, { once: true, capture: true })")
            size.fill(px)
            size.blur()
            page.wait_for_function("() => window.go")
            # It is being drawn: what is seen is the one before, so it cannot be put into the film yet.
            self.assertTrue(apply.is_disabled())
            self.assertEqual(page.evaluate(shown), before)
            page.evaluate("() => { window.go(); window.go = null }")
            page.wait_for_function(f"(before) => {shown} !== before", arg=before)
            page.wait_for_function("() => !document.querySelector('.rv-element-foot .primary').disabled")
            page.wait_for_timeout(300)
        asked = page.evaluate("window.asked")
        self.assertEqual(len(asked), 3, asked)
        waits = sorted(one[0] for one in asked)
        self.assertLess(waits[0], 200, waits)

    def test_the_timeline_stands_still(self):
        page = self.editor()
        # Where scrollbars take room, the timeline stands still all the same.
        widths = page.evaluate(
            """() => new Promise((done) => { const seen = new Set(), one = document.querySelector('.nle-scroll'); let n = 0
            const next = () => { seen.add(`${one.clientWidth} ${one.clientHeight} ${one.scrollWidth}`); if (++n < 40) requestAnimationFrame(next); else done([...seen]) }; next() })"""
        )
        self.assertEqual(len(widths), 1, widths)

    def mean(self, png):
        return [round(v) for v in cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR).reshape(-1, 3).mean(0)]

    def test_every_track_is_there_while_an_ai_makes_a_film(self):
        self.begin('<film size="1920x1080"><shot name="a" clip="c1" seconds="1"/></film>')
        self.seen(5)
        page, here = self.opened_page(THINKS)
        page.set_viewport_size({"width": 1456, "height": 819})
        page.goto(f"{here}?project={self.project}")
        page.click("[data-stage=new]")
        page.locator(".setup-foot button.primary").last.click()
        page.wait_for_selector(".is-ai-live .nle-track.is-component", timeout=60_000)
        for wide, high in ((1456, 819), *SCREENS):
            with self.subTest(screen=f"{wide}x{high}"):
                page.set_viewport_size({"width": wide, "height": high})
                page.wait_for_timeout(900)
                tracks, below, end = page.evaluate(
                    """() => { const all = [...document.querySelectorAll('.nle-track')]
                    return [all.length, all.at(-1).getBoundingClientRect().bottom, document.querySelector('.nle-scroll').getBoundingClientRect().bottom] }"""
                )
                self.assertGreaterEqual(tracks, 5)
                self.assertLessEqual(below, end + 1)
                self.assertGreater(page.locator(".rv-stage").first.bounding_box()["height"], high * 0.4)

    def look(self, page, wide, high):
        size = lambda where: page.locator(where).first.bounding_box() or {"width": 0, "height": 0}
        page.click("[data-stage=materials]")
        page.wait_for_selector(".foot-tile")
        self.assertGreater(size(".foot-tile .foot-thumb")["height"], 60)
        page.click("[data-stage=new]")
        page.wait_for_selector(".setup-foot")
        self.assertGreater(size(".production-workspace")["height"], high / 3)
        page.click("[data-stage=edit]")
        page.wait_for_selector(".nle-clip")
        page.wait_for_timeout(600)
        self.assertGreater(size(".rv-stage")["height"], high * 0.35)
        self.assertGreater(size(".rv-stage video")["height"], high * 0.3)
        self.assertGreater(size(".nle")["height"], 120)
        self.assertGreater(size(".rv-panel")["width"], 200)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollHeight"), high + 1)


if __name__ == "__main__":
    unittest.main()
