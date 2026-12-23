"""Graphics an Agent designs as a web page, drawn frame by frame in a sealed headless Chrome."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_skill_production as fixtures
from PIL import Image, ImageDraw

from clipen.domain import TrackKind
from clipen.rendering import custom_components, program_components
from clipen.rendering.stage import current_stage, read_stage, stage_path
from clipen.rendering.titles import TitleRenderError, compose_dense_titles


def _chrome_available():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as playwright:
            # The same order Clipen draws in: Playwright's headless Chromium, then Google Chrome.
            try:
                playwright.chromium.launch().close()
            except Exception:
                playwright.chromium.launch(channel="chrome").close()
        return True
    except Exception:
        return False


CHROME = _chrome_available()
TIMELINE = SimpleNamespace(width=320, height=180, frame_rate=SimpleNamespace(numerator=30, denominator=1))
SLIDE = """<style>
.card { position: absolute; left: 40px; top: 30px; width: 100px; height: 40px; background: rgb(255, 0, 0);
        animation: in 1s linear both; }
@keyframes in { from { transform: translateX(120px); } to { transform: none; } }
</style><div class="card"></div>"""


def item(duration=30, start=0):
    return SimpleNamespace(start_frame=start, duration_frames=duration, text="x")


class CancelTests(unittest.TestCase):
    """Drawing every frame of many free designs takes minutes; a cancel must not wait for it."""

    def test_a_cancelled_render_stops_the_chrome_run(self):
        with tempfile.TemporaryDirectory() as folder:
            slow = Path(folder) / "slow"
            slow.write_text("#!/bin/sh\nsleep 30\n")
            slow.chmod(0o755)
            cancel = threading.Event()
            threading.Timer(0.3, cancel.set).start()
            started = time.monotonic()
            with (
                patch.object(sys, "executable", str(slow)),
                self.assertRaises(custom_components.CustomRenderError) as caught,
            ):
                custom_components._run({"frames": []}, timeout=60, cancel=cancel)
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertLess(time.monotonic() - started, 5)

    def test_drawing_free_designs_reports_progress_and_stops_when_cancelled(self):
        styles = {"look": {"kind": "program_component", "component_id": "custom", "html": "<div></div>"}}
        items = [SimpleNamespace(style_id="look", start_frame=n * 30, duration_frames=30) for n in range(4)]
        timeline = SimpleNamespace(
            tracks=[SimpleNamespace(kind=TrackKind.TITLE, items=items)],
            production_session_id="session",
            duration_frames=120,
            width=320,
            height=180,
            frame_rate=SimpleNamespace(numerator=30, denominator=1),
        )
        cancel, reports, drawn = threading.Event(), [], []

        def draw(item, profile, timeline=None, cancel_=None):
            drawn.append(current_stage())
            if len(drawn) == 2:
                cancel.set()
            return {item.start_frame}

        with tempfile.TemporaryDirectory() as folder, patch.object(program_components, "animation_boundaries", draw):
            with self.assertRaises(TitleRenderError) as caught:
                compose_dense_titles(
                    "ffmpeg",
                    Path(folder) / "in.mp4",
                    timeline,
                    Path(folder),
                    Path(folder) / "out.mp4",
                    cancel,
                    styles,
                    progress=reports.append,
                )
        self.assertEqual(caught.exception.code, "cancelled")
        # The status names the graphic being drawn, out of how many.
        self.assertEqual(drawn, ["製作畫面效果 1/4", "製作畫面效果 2/4"])
        self.assertEqual(reports, [0.1, 0.125])

    def test_the_step_file_sits_beside_the_film_and_reads_back(self):
        with tempfile.TemporaryDirectory() as folder:
            film = Path(folder) / "render_1.mp4"
            self.assertIsNone(read_stage(film))
            stage_path(film).write_text("製作畫面效果 3/9", encoding="utf-8")
            self.assertEqual(stage_path(film).name, ".render_1.stage")
            self.assertEqual(read_stage(film), "製作畫面效果 3/9")


@unittest.skipUnless(CHROME, "needs Chrome and Playwright")
class CustomRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": self.temp.name})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temp.cleanup()

    def picture(self, html, frame, duration=30, x=0, y=0):
        image = Image.new("RGBA", (TIMELINE.width, TIMELINE.height), (0, 0, 0, 255))
        program_components.draw_program_component(
            ImageDraw.Draw(image),
            None,
            TIMELINE,
            item(duration),
            {"component_id": "custom", "html": html, "x": x, "y": y},
            frame,
        )
        return image

    def test_a_word_a_face_cannot_fully_draw_moves_to_one_face(self):
        # Dela Gothic One has 藍瓶咖 but not 啡: the word moves to the face of its feel that has all four,
        # rather than 啡 alone falling to another face.
        page = '<p style="margin:0;font-size:60px;font-family:{}">藍瓶咖啡</p>'
        named = self.picture(page.format("'Dela Gothic One', 'PingFang TC'"), 0)
        whole = self.picture(page.format("'Heiti TC'"), 0)
        self.assertEqual(named.tobytes(), whole.tobytes())
        rules = custom_components.face_rules({"html": "<p>藍瓶咖啡</p>"})
        self.assertEqual(rules["missing"]["Dela Gothic One"], "啡")
        self.assertEqual(rules["fallbacks"]["Dela Gothic One"], ["Heiti TC"])

    def test_clipen_sets_the_time_of_css_animations(self):
        start, end = self.picture(SLIDE, 0), self.picture(SLIDE, 29)
        self.assertEqual(start.getpixel((170, 50))[:3], (255, 0, 0))
        self.assertEqual(start.getpixel((60, 50))[:3], (0, 0, 0))
        self.assertEqual(end.getpixel((60, 50))[:3], (255, 0, 0))
        # Transparent everywhere it draws nothing, so the footage shows through.
        self.assertEqual(end.getpixel((300, 170))[:3], (0, 0, 0))
        # The same frame always gives the same picture, and a person's move shifts the whole page.
        self.assertEqual(self.picture(SLIDE, 29).tobytes(), end.tobytes())
        moved = self.picture(SLIDE, 29, x=0.25)
        self.assertEqual(moved.getpixel((60 + 80, 50))[:3], (255, 0, 0))

    def test_moving_a_design_leaves_the_films_pieces_where_they_are(self):
        # A cutout laid over the text (a building in front of the words) must not move with the words,
        # or the picture shows the building twice.
        with tempfile.TemporaryDirectory() as stills, patch.dict(os.environ, {"CLIPEN_STILL_CACHE": stills}):
            plate = Image.new("RGBA", (TIMELINE.width, TIMELINE.height), (0, 0, 0, 0))
            ImageDraw.Draw(plate).rectangle((200, 100, 259, 139), fill=(0, 255, 0, 255))
            plate.save(Path(stills) / "plate.png")
            html = """<div style="position:absolute;left:40px;top:30px;width:100px;height:40px;background:rgb(255,0,0)"></div>
            <div><img src="https://clipen.local/stills/plate.png" style="position:absolute;left:0;top:0"></div>"""

            def picture(x):
                image = Image.new("RGBA", (TIMELINE.width, TIMELINE.height), (0, 0, 0, 255))
                profile = {
                    "component_id": "custom",
                    "html": html,
                    "x": x,
                    "y": 0,
                    "stills": {"plate": {"file": "plate.png"}},
                }
                program_components.draw_program_component(ImageDraw.Draw(image), None, TIMELINE, item(), profile, 0)
                return image

            still, moved = picture(0), picture(0.25)
            self.assertEqual(still.getpixel((60, 50))[:3], (255, 0, 0))
            # The design's own shape moves a quarter of the width; the film's piece stays.
            self.assertEqual(moved.getpixel((60 + 80, 50))[:3], (255, 0, 0))
            self.assertEqual(moved.getpixel((60, 50))[:3], (0, 0, 0))
            self.assertEqual(moved.getpixel((230, 120))[:3], (0, 255, 0))
            self.assertEqual(moved.getpixel((230 + 80, 120))[:3], (0, 0, 0))

    def test_script_driven_pages_draw_the_frame_they_are_asked_for(self):
        html = """<canvas id="c" width="320" height="180"></canvas><script>
        window.clipenFrame = (frame) => { const g = document.getElementById('c').getContext('2d');
          g.clearRect(0, 0, 320, 180); g.fillStyle = '#00f'; g.fillRect(frame * 10, 0, 10, 10); };
        </script>"""
        self.assertEqual(self.picture(html, 5).getpixel((55, 5))[:3], (0, 0, 255))
        self.assertEqual(self.picture(html, 5).getpixel((5, 5))[:3], (0, 0, 0))
        marks = program_components.animation_boundaries(
            item(12, start=100), {"component_id": "custom", "html": html}, TIMELINE
        )
        self.assertEqual(marks, set(range(100, 113)))

    def test_still_stretches_cost_one_image(self):
        marks = program_components.animation_boundaries(
            item(30, start=10),
            {"component_id": "custom", "html": '<div style="width:9px;height:9px;background:red"></div>'},
            TIMELINE,
        )
        self.assertEqual(marks, {10, 40})

    def test_the_page_has_no_network_and_no_real_clock(self):
        html = """<div id="d" style="width:50px;height:50px;background:rgb(0,255,0)"></div>
        <img src="https://example.com/a.png"><script>
        fetch('https://example.com/x').then(() => { document.getElementById('d').style.background = 'rgb(255,0,0)'; }).catch(() => {});
        if (Date.now() !== 1767225600000) document.getElementById('d').style.background = 'rgb(255,0,0)';
        </script>"""
        picture = self.picture(html, 0)
        self.assertEqual(picture.getpixel((20, 20))[:3], (0, 255, 0))
        # A picture the page could not fetch is hidden, not drawn as a broken icon.
        self.assertEqual(picture.getpixel((70, 10))[:3], (0, 0, 0))

    def test_an_export_larger_than_the_design_keeps_its_layout_and_draws_sharper(self):
        large = SimpleNamespace(width=640, height=360, frame_rate=TIMELINE.frame_rate)
        profile = {"component_id": "custom", "html": SLIDE}
        with custom_components.designed_at(TIMELINE.width, TIMELINE.height):
            self.assertEqual(custom_components._page(large), (320, 180, 2.0))
            path = custom_components.frames(large, item(), profile, [29])[29]
        self.assertEqual(custom_components._page(large), (640, 360, 1))
        with Image.open(path) as picture:
            self.assertEqual(picture.size, (640, 360))
            # The card the page puts at 40,30 (100x40) on its 320x180 picture covers twice the pixels.
            self.assertEqual(picture.getpixel((200, 90))[:3], (255, 0, 0))
            self.assertEqual(picture.getpixel((70, 50))[3], 0)
        # Drawn at the size it was designed for, the same page keeps its own frames.
        self.assertNotEqual(custom_components.frames(large, item(), profile, [29])[29], path)

    def test_only_technical_problems_are_refused(self):
        def code(html):
            with self.assertRaises(custom_components.CustomRenderError) as caught:
                custom_components.check(TIMELINE, item(), {"component_id": "custom", "html": html})
            return caught.exception.code

        self.assertEqual(code("<script>throw new Error('boom')</script><div>x</div>"), "custom_component_script_error")
        self.assertEqual(code("<div></div>"), "custom_component_empty")
        self.assertEqual(
            code("<b>" + "x" * custom_components.MAX_HTML_BYTES + "</b>"), "custom_component_html_too_large"
        )
        with patch.object(custom_components, "FRAME_TIMEOUT_SECONDS", 2):
            self.assertEqual(code("<div>x</div><script>while (true) {}</script>"), "custom_component_load_timeout")


@unittest.skipUnless(CHROME, "needs Chrome and Playwright")
class CaptionTests(unittest.TestCase):
    """Captions are one page the AI designs, filled with each caption; it moves only while entering and leaving."""

    DESIGN = {"html": "<p data-clipen-caption></p>", "look": None, "entry_frames": 4, "exit_frames": 3}

    def test_words_are_escaped_and_emphasis_is_marked(self):
        self.assertEqual(custom_components.caption_html("吹冷氣<b>最棒", ["吹冷氣"]), "<em>吹冷氣</em>&lt;b&gt;最棒")
        self.assertEqual(custom_components.caption_html("好好好", ["好"]), "<em>好好好</em>")
        page = custom_components.caption_profile(self.DESIGN, "今天", [], "punchline")
        self.assertEqual(page["edits"]["caption"], {"html": "今天", "delivery": "punchline"})

    def test_a_design_may_move_throughout_or_enter_and_leave_slowly(self):
        throughout = {**self.DESIGN, "throughout": True}
        self.assertEqual([custom_components.caption_frame(throughout, 30, n) for n in range(30)], list(range(30)))
        slow = {**self.DESIGN, "entry_frames": 40, "exit_frames": 40}
        self.assertEqual(custom_components.caption_frame(slow, 200, 39), 39)
        self.assertEqual(custom_components.caption_frame(slow, 200, 100), 40)

    def test_only_entering_and_leaving_frames_are_drawn(self):
        frames = [custom_components.caption_frame(self.DESIGN, 30, n) for n in range(30)]
        self.assertEqual(frames[:5], [0, 1, 2, 3, 4])
        self.assertEqual(set(frames[4:27]), {4})
        self.assertEqual(frames[27:], [27, 28, 29])
        self.assertEqual(custom_components.caption_moments(self.DESIGN, 30), [0, 1, 2, 3, 4, 27, 28, 29])
        # Too short to hold still: every frame is its own.
        self.assertEqual([custom_components.caption_frame(self.DESIGN, 6, n) for n in range(6)], list(range(6)))

    @unittest.skipUnless(CHROME, "needs Chrome and Playwright")
    def test_many_captions_are_drawn_in_one_run_with_their_words_and_delivery(self):
        design = {
            "html": "<style>p { margin: 0; font: 40px sans-serif; color: rgb(255, 255, 255); }"
            " em { color: rgb(255, 0, 0); } [data-delivery=punchline] p { font-size: 80px; }</style>"
            "<p data-clipen-caption></p>",
            "look": None,
            "entry_frames": 0,
            "exit_frames": 0,
        }
        captions = [
            (item(20, 0), design, {"emphasis": ["重點"], "delivery": "dialogue"}),
            (
                SimpleNamespace(start_frame=20, duration_frames=20, text="一句很大聲的話"),
                design,
                {"delivery": "punchline"},
            ),
        ]
        captions[0][0].text = "這是重點"
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": folder}):
            runs = []
            original = custom_components._run
            with patch.object(
                custom_components, "_run", side_effect=lambda *a, **k: runs.append(1) or original(*a, **k)
            ):
                custom_components.draw_captions(TIMELINE, captions)
            self.assertEqual(len(runs), 1)
            pictures = []
            for caption, _, profile in captions:
                image = Image.new("RGBA", (TIMELINE.width, TIMELINE.height), (0, 0, 0, 0))
                custom_components.draw_caption(ImageDraw.Draw(image), TIMELINE, caption, design, profile, 10)
                pictures.append(image)
        red = sum(1 for r, g, b, a in pictures[0].getdata() if a > 200 and r > 200 and g < 80)
        self.assertGreater(red, 20)
        # A punchline is styled by the design itself: larger here.
        self.assertGreater(pictures[1].getbbox()[3], pictures[0].getbbox()[3])


class CaptionShownTests(unittest.TestCase):
    @unittest.skipUnless(CHROME, "needs Chrome and Playwright")
    def test_a_caption_page_records_the_line_a_viewer_reads_even_when_it_swaps_the_words(self):
        plain = {"html": "<p data-clipen-caption></p>", "look": None, "entry_frames": 0, "exit_frames": 0}
        # Hides the words Clipen gives it and shows a line of its own, as a translation table does.
        swapping = {
            "html": "<style>[data-clipen-caption]{display:none}</style><p data-clipen-caption></p>"
            "<p id=shown></p><script>document.getElementById('shown').textContent='為了趕這班飛機 我很早就起床'</script>",
            "look": None,
            "entry_frames": 0,
            "exit_frames": 0,
        }
        first = SimpleNamespace(start_frame=0, duration_frames=20, text="I woke up very")
        second = SimpleNamespace(start_frame=20, duration_frames=20, text="early to catch")
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": folder}):
            self.assertIsNone(custom_components.caption_shown(TIMELINE, first, plain, {}))
            custom_components.draw_captions(TIMELINE, [(first, plain, {}), (second, swapping, {})])
            self.assertEqual(custom_components.caption_shown(TIMELINE, first, plain, {}), "I woke up very")
            self.assertEqual(
                custom_components.caption_shown(TIMELINE, second, swapping, {}), "為了趕這班飛機 我很早就起床"
            )
            # A page drawn before Clipen read what it shows is opened once to read it; after that it is not.
            for shown in Path(folder).glob("*/shown.json"):
                shown.unlink()
            runs = []
            original = custom_components._run
            with patch.object(
                custom_components, "_run", side_effect=lambda *a, **k: runs.append(1) or original(*a, **k)
            ):
                custom_components.draw_captions(TIMELINE, [(first, plain, {})])
                custom_components.draw_captions(TIMELINE, [(first, plain, {})])
            self.assertEqual(len(runs), 1)
            self.assertEqual(custom_components.caption_shown(TIMELINE, first, plain, {}), "I woke up very")


class LivePageTests(unittest.TestCase):
    """A free design also plays in the person's own browser while they edit it."""

    def test_the_page_carries_the_clock_the_edits_and_clipens_fonts(self):
        profile = {
            "html": "<!DOCTYPE html><style>@font-face { src: url(https://clipen.local/fonts/anton.ttf) }</style>"
            '<p data-clipen-text="title">原標題</p>',
            "edits": {"texts": {"title": "</script><b>新標題"}},
        }
        page = custom_components.live_page(TIMELINE, item(), profile)
        # The clock and the page's own words come before the page's scripts, after its doctype.
        self.assertTrue(page.startswith("<!DOCTYPE html><style>html,body{overflow:hidden!important}</style><script>"))
        self.assertLess(page.index("__clipenTime"), page.index('<p data-clipen-text="title">'))
        self.assertIn("clipenFrame", page)
        # Nothing typed can close the script it sits in.
        self.assertNotIn("</script><b>", page)
        self.assertIn("<\\/script><b>新標題", page)
        self.assertNotIn("https://clipen.local/", page)
        self.assertIn("url(/component-fonts/anton.ttf)", page)
        self.assertTrue(
            custom_components.live_page(TIMELINE, item(), {"html": "<p>x</p>"}).startswith("<!doctype html>")
        )
        # A design that spills past the frame's edge gets no scroll bar (Windows draws it over the picture).
        self.assertLess(page.index("overflow:hidden!important"), page.index('<p data-clipen-text="title">'))


    def test_stills_a_design_builds_the_address_of_in_code_still_load(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.jpg").write_bytes(b"jpeg-0")
            Path(folder, "b.jpg").write_bytes(b"jpeg-16")
            stills = {"street0": {"file": "a.jpg"}, "street16": {"file": "b.jpg"}}
            built = {
                "html": "<img id=lamp><script>for (const n of [0, 16]) "
                "document.getElementById('lamp').src = 'https://clipen.local/stills/street' + n + '.jpg';</script>",
                "stills": stills,
            }
            written = {"html": "<img src='https://clipen.local/stills/street0.jpg'>", "stills": stills}
            with patch.dict(os.environ, {"CLIPEN_STILL_CACHE": folder}):
                page = custom_components.live_page(TIMELINE, item(), built)
                plain = custom_components.live_page(TIMELINE, item(), written)
        # A design that writes every address out gets the pictures in place and nothing more.
        self.assertNotIn("https://clipen.local/", plain)
        self.assertEqual(plain.count("data:image/jpeg;base64,"), 1)
        # One that builds them carries every picture, and its code is given them before it runs.
        marker = page.index("const empty =")
        self.assertLess(marker, page.index("<img id=lamp>"))
        if shutil.which("node") is None:
            self.skipTest("node is not installed")
        script = page[page.rindex("<script>", 0, marker) + len("<script>") : page.index("</script>", marker)]
        check = """
        const values = new WeakMap();
        class Base {}
        const accessor = (proto, name) => Object.defineProperty(proto, name, {
          configurable: true, get() { return (values.get(this) || {})[name]; },
          set(v) { values.set(this, { ...(values.get(this) || {}), [name]: v }); } });
        class HTMLImageElement extends Base {}; class HTMLSourceElement extends Base {}
        class Element extends Base { setAttribute(n, v) { this[n] = v; } setAttributeNS() {} insertAdjacentHTML() {} }
        class Node {}; class CSSStyleDeclaration { setProperty(n, v) { this[n] = v; } }
        class CSSStyleSheet {}; class Document {}
        accessor(HTMLImageElement.prototype, 'src'); accessor(HTMLImageElement.prototype, 'srcset');
        accessor(Element.prototype, 'innerHTML'); accessor(CSSStyleDeclaration.prototype, 'backgroundImage');
        Object.assign(globalThis, { HTMLImageElement, HTMLSourceElement, Element, Node, CSSStyleDeclaration, CSSStyleSheet, Document });
        globalThis.window = globalThis;
        globalThis.fetch = async () => { throw new Error('network'); };
        """ + script + """
        const img = new HTMLImageElement();
        img.src = 'https://clipen.local/stills/street' + 16 + '.jpg';
        const lost = new HTMLImageElement();
        lost.src = 'https://clipen.local/stills/hero/3.png';
        const style = new CSSStyleDeclaration();
        style.backgroundImage = "url('https://clipen.local/stills/street0.jpg')";
        const el = new Element();
        el.setAttribute('href', 'https://clipen.local/stills/street0.jpg');
        fetch('https://clipen.local/stills/street16.jpg').then((r) => r.text()).then((body) =>
          console.log(JSON.stringify([img.src, lost.src, style.backgroundImage, el.href, body])));
        """
        out = subprocess.run(["node", "-e", check], capture_output=True, text=True, check=True).stdout
        src, lost, background, href, fetched = json.loads(out)
        self.assertEqual(base64.b64decode(src.split(",", 1)[1]), b"jpeg-16")
        self.assertTrue(lost.startswith("data:image/gif;base64,"))
        self.assertTrue(background.startswith("url('data:image/jpeg;base64,") and background.endswith("')"))
        self.assertEqual(base64.b64decode(href.split(",", 1)[1]), b"jpeg-0")
        self.assertEqual(fetched, "jpeg-16")


class CustomComponentToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": self.temp.name})
        self.environment.start()
        self.f = fixtures.SkillProductionTests()
        self.f.chrome = True
        self.f.setUp()
        self.f.cut()
        self.f.call(
            "set_component_look",
            look_id="base",
            name="基本",
            fonts=[{"key": "main", "family": "PingFang TC"}],
            colors=[{"key": "accent", "value": "#ff2e63"}],
            summary="外觀",
        )

    def tearDown(self):
        self.f.tearDown()
        self.environment.stop()
        self.temp.cleanup()

    def styles(self):
        from clipen.editing.production_media import load_text_styles

        return load_text_styles(self.f.projects, self.f.project.project_id)

    def element(self, element_id="free"):
        return next(i for t in self.f.tools._timeline().tracks for i in t.items if i.item_id == element_id)

    def test_a_graphic_the_ai_saw_on_its_own_sheet_is_not_marked_unseen_in_a_revision(self):
        from clipen.editing.review_coverage import ai_review_coverage

        project, run = self.f.project.project_id, self.f.run.run_id
        self.f.repository.record_run_event(project, run, "refinement_requested", {"base_revision_id": None})
        self.f.call(
            "add_custom_component",
            look_id="base",
            **{"name": "手繪標題"},
            element_id="free",
            item_id="agent-video-0001",
            start_offset_frames=6,
            duration_frames=30,
            html=SLIDE,
            summary="自由設計標題",
        )
        revision = self.f.repository.current_revision(project, run)
        with self.f.projects.connect(project) as db:
            marked = ai_review_coverage(db, run, revision.timeline, revision.revision_id)
        self.assertNotIn("free", marked["unreviewed_item_ids"])

    def test_a_live_page_shows_unsaved_changes_without_starting_chrome(self):
        from clipen.editing.visual_preview import live_page
        from clipen.projects import ProjectError

        self.f.call(
            "add_custom_component",
            look_id="base",
            **{"name": "手繪標題"},
            element_id="free",
            item_id="agent-video-0001",
            start_offset_frames=6,
            duration_frames=30,
            html=SLIDE,
            summary="自由設計標題",
        )
        revision = self.f.repository.current_revision(self.f.project.project_id, self.f.run.run_id)
        with patch.object(custom_components, "_run", side_effect=AssertionError("Chrome started")):
            page = live_page(
                self.f.repository,
                self.f.project.project_id,
                self.f.run.run_id,
                revision.revision_id,
                {"element_id": "free", "x": 0.2},
            )
            self.assertIn('class="card"', page)
            with self.assertRaises(ProjectError) as raised:
                live_page(
                    self.f.repository, self.f.project.project_id, self.f.run.run_id, "stale", {"element_id": "free"}
                )
            self.assertEqual(raised.exception.code, "revision_conflict")
        self.assertEqual(self.f.repository.current_revision(self.f.project.project_id, self.f.run.run_id), revision)

    def test_a_graphic_is_drawn_as_far_as_the_ai_has_written_it(self):
        from clipen.editing.visual_preview import drafting_page, drafting_state
        from clipen.providers import drafting

        project, run = self.f.project.project_id, self.f.run.run_id
        self.f.call(
            "add_custom_component",
            look_id="base",
            **{"name": "手繪標題"},
            element_id="free",
            item_id="agent-video-0001",
            start_offset_frames=6,
            duration_frames=30,
            html=SLIDE,
            summary="自由設計標題",
        )
        revision = self.f.repository.current_revision(project, run).revision_id
        with patch.object(custom_components, "_run", side_effect=AssertionError("Chrome started")):
            # A step's saved page, replayed when the AI's writing could not be watched.
            saved = drafting_state(self.f.repository, project, run, revision, "free")
            self.assertEqual((saved["source"], saved["length"]), ("saved", len(SLIDE)))
            self.assertEqual((saved["start_frame"], saved["duration_frames"]), (6, 30))
            # Each cut draws one more thing: the first element (styles and all), then letter by letter.
            self.assertTrue(SLIDE[: saved["stops"][0]].rstrip().endswith(">"))
            self.assertLess(SLIDE.index("</style>"), saved["stops"][0])
            cut = drafting_page(self.f.repository, project, run, revision, "free", 20)
            self.assertIn(SLIDE[:20], cut)
            self.assertNotIn(SLIDE[:21], cut)
            # Nothing is being written: no page, and the review page waits.
            self.assertEqual(drafting_state(self.f.repository, project, run)["source"], None)
            # A redesign the AI is writing right now: the page so far, where the graphic sits and the look it keeps.
            call = {
                "tool": "update_custom_component",
                "call_id": "t1",
                "done": False,
                "arguments": {"element_id": "free", "html": "<style>.card{color:red}</style><div class=card>晴"},
            }
            with patch.object(drafting, "current", return_value=call):
                live = drafting_state(self.f.repository, project, run)
                self.assertEqual((live["source"], live["element_id"], live["revision_id"]), ("live", "free", revision))
                self.assertEqual((live["start_frame"], live["duration_frames"], live["name"]), (6, 30, "手繪標題"))
                self.assertEqual(live["length"], len(call["arguments"]["html"]))
                self.assertEqual(live["stops"], [len(call["arguments"]["html"]) - 1, len(call["arguments"]["html"])])
                page = drafting_page(self.f.repository, project, run)
                self.assertIn("<div class=card>晴", page)
                self.assertIn("--look-accent", page)

    def test_a_saved_graphic_with_a_followed_cutout_plays_as_it_is_written(self):
        """The review page replays a saved step's page while the AI works; one that follows an object
        places the object's frames from where the graphic starts in the film."""
        import json

        from clipen.editing import visual_preview

        project, run = self.f.project.project_id, self.f.run.run_id
        timeline = self.f.repository.current_revision(project, run).timeline
        shot = next(i for t in timeline.tracks for i in t.items if i.item_id == "agent-video-0001")
        bboxes = [[0.1, 0.2, 0.5, 0.9]] * 2
        profile = {
            "component_id": "custom",
            "html": SLIDE,
            "stills": {
                "subject": {
                    "file": "subject.png",
                    "item_id": "agent-video-0001",
                    "offset_frames": 9,
                    "follow": {"files": ["subject-0.webp", "subject-1.webp"], "bboxes": bboxes},
                }
            },
        }
        # The graphic starts 6 frames into the shot and the object's first frame is 9 frames in: 3 frames later.
        saved = {"source": "saved", "element_id": "free", "start_frame": shot.start_frame + 6, "duration_frames": 30}
        with (
            patch.object(visual_preview, "_drafted", return_value=(saved, timeline, profile)),
            patch.object(custom_components, "_run", side_effect=AssertionError("Chrome started")),
        ):
            page = visual_preview.drafting_page(self.f.repository, project, run, "rev", "free", 40)
        self.assertIn(json.dumps({"subject": {"first": 3, "count": 2, "bboxes": bboxes}}), page)
        # A graphic the AI is writing before it names its shot has no place in the film yet, and no followed cutout.
        live = {"source": "live", "start_frame": None, "duration_frames": 30}
        with patch.object(visual_preview, "_drafted", return_value=(live, timeline, {**profile, "stills": {}})):
            self.assertIn('"follow": {}', visual_preview.drafting_page(self.f.repository, project, run))

    def test_agent_designs_updates_and_people_move_a_free_graphic(self):
        from clipen.projects import ProjectError

        result = self.f.call(
            "add_custom_component",
            look_id="base",
            **{"name": "手繪標題"},
            element_id="free",
            item_id="agent-video-0001",
            start_offset_frames=6,
            duration_frames=30,
            html=SLIDE,
            summary="自由設計標題",
        )
        profile = self.styles()[self.element().style_id]
        self.assertEqual((profile["component_id"], profile["html"], self.element().text), ("custom", SLIDE, "手繪標題"))
        # The Agent gets a still of its design over the actual footage to look at.
        self.assertEqual(len(result.images), 2)
        self.assertTrue(all(Path(image).is_file() for image in result.images))
        # The second image is a sheet of frames from entry to exit: the slide-in is visible as it moves.
        from PIL import Image

        with Image.open(result.images[1]) as sheet:
            self.assertGreater(sheet.width, sheet.height)
        # Updating replaces only what is given.
        self.f.call("update_custom_component", element_id="free", duration_frames=20, summary="縮短")
        self.assertEqual((self.element().duration_frames, self.styles()[self.element().style_id]["html"]), (20, SLIDE))
        with self.assertRaises(ProjectError) as caught:
            self.f.call("update_custom_component", element_id="free", html="<div></div>", summary="空白")
        self.assertEqual(caught.exception.code, "custom_component_empty")
        # A person drags it: the whole page shifts, the design itself is untouched.
        self.f.tools._user_edit = True
        draft, moved, _ = self.f.tools._component_draft({"element_id": "free", "x": 0.1, "y": -0.05})
        self.assertEqual((moved["x"], moved["y"], moved["html"]), (0.1, -0.05, SLIDE))
        editing = self.f.tools._component_editing()["components"]["free"]
        self.assertEqual(editing["name"], "手繪標題")

    def test_one_graphic_is_one_appearance(self):
        from clipen.projects import ProjectError

        fps = self.f.tools._timeline().frame_rate
        long = round(21 * fps.numerator / fps.denominator)
        # A page that would hold the whole film's titles is refused; each appearance is its own graphic.
        with self.assertRaises(ProjectError) as caught:
            self.f.call(
                "add_custom_component",
                look_id="base",
                name="全部字卡",
                element_id="all",
                item_id="agent-video-0001",
                start_offset_frames=0,
                duration_frames=long,
                html=SLIDE,
                summary="整片字卡",
            )
        self.assertEqual(caught.exception.code, "component_too_long")


if __name__ == "__main__":
    unittest.main()


class FrameCacheSweepTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        environment = patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": self.temp.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.now = time.time()

    def folder(self, key, size, unused_for):
        folder = self.root / key
        folder.mkdir()
        (folder / "f00000.png").write_bytes(b"x" * size)
        used = self.now - unused_for
        os.utime(folder, (used, used))
        return folder

    def test_least_recently_used_frames_go_until_the_cache_fits(self):
        old = self.folder("old", 600, unused_for=3 * 3600)
        older = self.folder("older", 600, unused_for=5 * 3600)
        recent = self.folder("recent", 600, unused_for=2 * 3600)
        with patch.object(custom_components, "CACHE_LIMIT_BYTES", 1300):
            freed = custom_components.sweep_cache(self.now)
        self.assertEqual(freed, 600)
        self.assertFalse(older.exists())
        self.assertTrue(old.exists())
        self.assertTrue(recent.exists())

    def test_frames_used_within_the_hour_are_kept_even_over_the_limit(self):
        busy = self.folder("busy", 600, unused_for=60)
        with patch.object(custom_components, "CACHE_LIMIT_BYTES", 100):
            self.assertEqual(custom_components.sweep_cache(self.now), 0)
        self.assertTrue(busy.exists())

    def test_frames_being_drawn_are_kept(self):
        drawing = self.folder("drawing", 600, unused_for=5 * 3600)
        with patch.object(custom_components, "CACHE_LIMIT_BYTES", 100), custom_components._lock("drawing"):
            custom_components.sweep_cache(self.now)
        self.assertTrue(drawing.exists())

    def test_long_unused_frames_go_even_under_the_limit(self):
        stale = self.folder("stale", 10, unused_for=custom_components.CACHE_UNUSED_SECONDS + 60)
        fresh = self.folder("fresh", 10, unused_for=2 * 3600)
        custom_components.sweep_cache(self.now)
        self.assertFalse(stale.exists())
        self.assertTrue(fresh.exists())

    def test_using_frames_marks_them_recently_used(self):
        folder = self.folder("used", 10, unused_for=5 * 3600)
        custom_components._use(folder)
        self.assertLess(time.time() - folder.stat().st_mtime, 60)
