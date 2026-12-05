"""Graphics of one kind share a look: its typefaces are enforced, everything else stays free."""

import os
import tempfile
import unittest
from unittest.mock import patch

import test_skill_production as fixtures
from test_custom_components import CHROME

from clipen.editing.component_looks import normalize
from clipen.projects import ProjectError

PAGE = """<style>.t { position: absolute; left: 20px; top: 20px; padding: 8px; background: var(--look-accent); color: #fff;
font: 700 40px var(--look-font-main); }</style><div class="t">SHIBUYA</div>"""
LOOK = {
    "look_id": "place",
    "name": "地點",
    "fonts": [{"key": "main", "family": "PingFang TC"}],
    "colors": [{"key": "accent", "value": "#ff2e63"}],
}


class BundledFontTests(unittest.TestCase):
    def test_every_carried_font_is_pinned_licensed_and_offered(self):
        import hashlib
        from importlib.resources import files

        from clipen.rendering.custom_components import BUNDLED, FONT_CHOICES

        folder = files("clipen.rendering").joinpath("fonts")
        self.assertIn("Yusei Magic", BUNDLED)
        for family, entry in BUNDLED.items():
            self.assertEqual(
                hashlib.sha256(folder.joinpath(entry["file"]).read_bytes()).hexdigest(), entry["sha256"], family
            )
            self.assertIn("Open Font License", folder.joinpath(entry["license_file"]).read_text(encoding="utf-8"))
            self.assertIn(family, FONT_CHOICES)

    def test_a_missing_character_falls_to_a_face_of_the_same_feel(self):
        from clipen.rendering.custom_components import font_stack, page_css

        self.assertEqual(
            font_stack("Clipen Chenyu"),
            '"Clipen Chenyu", "Yomogi", "Clipen Iansui", "PingFang TC", "Microsoft JhengHei", sans-serif',
        )
        css = page_css({"fonts": [{"key": "main", "family": "Clipen Chenyu"}], "colors": []})
        # Every carried face is declared for every page; the stack reaches them by name.
        for name in ("chenyu.ttf", "yomogi.ttf", "iansui.ttf"):
            self.assertIn(name, css)

    def test_a_role_draws_its_chinese_and_japanese_in_one_face(self):
        from clipen.rendering.custom_components import covered, face_plan, one_face

        self.assertNotIn(ord("ヶ"), covered("Clipen Chenyu"))
        self.assertIn(ord("ヶ"), covered("Yomogi"))
        look = {"fonts": [{"key": "hand", "family": "Clipen Chenyu"}, {"key": "en", "family": "Caveat"}], "colors": []}
        hand, latin = face_plan({"html": "<b>七里ヶ浜</b><i>湘南海岸</i>", "look": look})
        # Chenyu lacks ヶ and 浜, so the whole name moves to Yomogi instead of mixing two hands.
        self.assertEqual(
            one_face(hand, ["七里ヶ浜"]), '"Yomogi", "Clipen Iansui", "PingFang TC", "Microsoft JhengHei", sans-serif'
        )
        self.assertIsNone(one_face(hand, ["湘南海岸"]))
        # A Latin face stays first for its letters; the Chinese and Japanese still share one face.
        self.assertEqual(
            one_face(latin, ["KAMAKURA 七里ヶ浜"]),
            '"Caveat", "Yomogi", "Clipen Iansui", "PingFang TC", "Microsoft JhengHei", sans-serif',
        )
        self.assertIsNone(one_face(latin, ["KAMAKURA"]))
        self.assertEqual(face_plan({"html": "<b>DAY 4</b>", "look": look}), [])


@unittest.skipUnless(CHROME, "needs Chrome and Playwright")
class OneFaceRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": self.temp.name})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temp.cleanup()

    def drawn(self, html, family):
        from types import SimpleNamespace

        from PIL import Image

        from clipen.rendering import custom_components

        timeline = SimpleNamespace(width=480, height=120, frame_rate=SimpleNamespace(numerator=30, denominator=1))
        item = SimpleNamespace(start_frame=0, duration_frames=10)
        look = {"fonts": [{"key": "hand", "family": family}], "colors": []}
        path = custom_components.frames(timeline, item, {"html": html, "look": look}, [5])[5]
        with Image.open(path) as image:
            return image.convert("RGBA").tobytes()

    def test_a_name_the_hand_cannot_finish_is_drawn_whole_in_the_next_hand(self):
        page = '<div style="font: 64px var(--look-font-hand); color: #fff">{}</div>'
        # Text a script writes after load counts too.
        scripted = '<div id="t" style="font: 64px var(--look-font-hand); color: #fff"></div><script>window.clipenFrame = () => { document.getElementById("t").textContent = "七里ヶ浜"; };</script>'
        whole = self.drawn(page.format("七里ヶ浜"), "Yomogi")
        self.assertEqual(self.drawn(page.format("七里ヶ浜"), "Clipen Chenyu"), whole)
        self.assertEqual(self.drawn(scripted, "Clipen Chenyu"), whole)
        # A name Chenyu draws whole keeps Chenyu.
        self.assertNotEqual(
            self.drawn(page.format("湘南海岸"), "Clipen Chenyu"), self.drawn(page.format("湘南海岸"), "Yomogi")
        )


class NormalizeTests(unittest.TestCase):
    def test_a_look_names_any_typeface_and_real_colours(self):
        self.assertEqual(normalize(LOOK)["fonts"], [{"key": "main", "label": "main", "family": "PingFang TC"}])
        # Any font by name: installed on the Mac, carried, or fetched with get_font.
        self.assertEqual(
            normalize({**LOOK, "fonts": [{"key": "main", "family": "Noto Serif TC"}]})["fonts"][0]["family"],
            "Noto Serif TC",
        )
        for bad in (
            {**LOOK, "fonts": [{"key": "main", "family": " "}]},
            {**LOOK, "fonts": []},
            {**LOOK, "colors": [{"key": "a", "value": "red"}]},
            {**LOOK, "look_id": "a b"},
        ):
            with self.assertRaises(ProjectError):
                normalize(bad)


@unittest.skipUnless(CHROME, "needs Chrome and Playwright")
class ComponentLookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": self.temp.name})
        self.environment.start()
        self.f = fixtures.SkillProductionTests()
        self.f.chrome = True
        self.f.setUp()
        self.f.cut()

    def tearDown(self):
        self.f.tearDown()
        self.environment.stop()
        self.temp.cleanup()

    def add(self, html=PAGE, **extra):
        return self.f.call(
            "add_custom_component",
            name="澀谷",
            element_id="free",
            item_id="agent-video-0001",
            start_offset_frames=6,
            duration_frames=30,
            html=html,
            summary="設計",
            **extra,
        )

    def refused(self, call):
        with self.assertRaises(ProjectError) as caught:
            call()
        return caught.exception.code

    def profile(self):
        from clipen.editing.production_media import load_text_styles

        item = next(i for t in self.f.tools._timeline().tracks for i in t.items if i.item_id == "free")
        return load_text_styles(self.f.projects, self.f.project.project_id)[item.style_id]

    def test_a_graphic_may_share_a_look_or_set_its_own_type(self):
        self.assertEqual(self.refused(lambda: self.add(look_id="place")), "component_look_not_found")
        # Without a look, a page uses any typeface it names.
        self.add(PAGE.replace("var(--look-font-main)", "Georgia"))
        self.assertNotIn("look", self.profile())
        self.f.call("remove_program_component", element_id="free", summary="重來")
        self.f.call("set_component_look", **LOOK, summary="地點外觀")
        self.add(look_id="place")
        self.assertEqual(self.profile()["look"]["fonts"][0]["family"], "PingFang TC")
        listed = self.f.call("list_program_components").payload
        self.assertEqual(
            (listed["looks"][0]["look_id"], listed["looks"][0]["used_by"], listed["existing_graphics"][0]["look_id"]),
            ("place", 1, "place"),
        )

    def test_changing_a_look_redraws_its_graphics_and_keeps_them_consistent(self):
        from clipen.editing.history_changes import describe
        from clipen.editing.production_media import load_text_styles

        self.f.call("set_component_look", **LOOK, summary="地點外觀")
        self.add(look_id="place")
        before = self.f.tools._timeline()
        self.f.call("set_component_look", **{**LOOK, "fonts": [{"key": "main", "family": "Songti TC"}]}, summary="換字")
        self.assertEqual(self.profile()["look"]["fonts"][0]["family"], "Songti TC")
        styles = load_text_styles(self.f.projects, self.f.project.project_id)
        self.assertEqual(
            describe(before.to_payload(), self.f.tools._timeline().to_payload(), styles), ["換了「地點」外觀的字型"]
        )
        # A look may change its typefaces freely; its graphics follow.
        self.f.call("set_component_look", **{**LOOK, "fonts": [{"key": "title", "family": "Futura"}]}, summary="換鍵")
        self.assertEqual(self.profile()["look"]["fonts"][0]["family"], "Futura")

    def test_people_change_a_look_or_move_a_graphic_to_another(self):
        from clipen.editing.workbench import edit

        self.f.call("set_component_look", **LOOK, summary="地點外觀")
        self.f.call(
            "set_component_look",
            look_id="chapter",
            name="章節",
            fonts=[{"key": "main", "family": "Clipen Iansui"}],
            summary="章節外觀",
        )
        self.f.call(
            "set_component_look",
            look_id="odd",
            name="其他",
            fonts=[{"key": "body", "family": "Futura"}],
            summary="其他",
        )
        self.add(look_id="place")
        self.f.repository.cancel(self.f.project.project_id, self.f.run.run_id)
        self.f.tools._user_edit = True

        def person(tool, **arguments):
            revision = self.f.repository.current_revision(self.f.project.project_id, self.f.run.run_id).revision_id
            edit(
                self.f.repository,
                self.f.project.project_id,
                self.f.run.run_id,
                tool,
                {"summary": "使用者", **arguments},
                revision,
                f"m-{tool}-{arguments}",
            )
            self.f.tools._expected_revision_id = None

        person("edit_component_look", look_id="place", colors={"accent": "#2255ff"})
        self.assertEqual(self.profile()["look"]["colors"][0]["value"], "#2255ff")
        self.assertEqual(
            self.refused(lambda: person("edit_component_look", look_id="place", fonts={"nope": "Futura"})),
            "component_look_invalid",
        )
        person("edit_component", element_id="free", look_id="chapter")
        self.assertEqual(self.profile()["look"]["look_id"], "chapter")
        # Any look can be taken; the page draws with whatever type it names.
        person("edit_component", element_id="free", look_id="odd")
        self.assertEqual(self.profile()["look"]["look_id"], "odd")


if __name__ == "__main__":
    unittest.main()
