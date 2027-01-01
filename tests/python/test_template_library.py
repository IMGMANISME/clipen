"""Selectable templates freeze how a kind of film tells its story, and leave its look to the film."""

import json
import unittest
from importlib.resources import files
from unittest.mock import patch

import test_skill_production as fixtures

from clipen.projects import ProjectError
from clipen.skills import get_skill, list_skills


class TemplateLibraryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.repo = self.f.repository
        self.project = self.f.project.project_id
        self.repo.cancel(self.project, self.f.run.run_id)

    def tearDown(self):
        self.f.tearDown()

    def test_every_template_shows_the_order_of_its_story_and_brings_no_look(self):
        from clipen.i18n import speaking

        skill = get_skill()
        templates = skill["templates"]
        self.assertEqual(len({t["template_id"] for t in templates}), 11)
        for template in templates:
            with self.subTest(template=template["template_id"]):
                self.assertGreaterEqual(len(template["beats"]), 4)
                self.assertEqual((template["visual_style_id"], template["font_style_id"]), ("open", "default"))
                self.assertFalse({"sample_resource", "preview_resource", "references"} & set(template))
        self.assertEqual(len({tuple(t["beats"]) for t in templates}), len(templates))
        with speaking("en"):
            for template in list_skills()[0]["templates"]:
                for text in (*template["beats"], *template["tags"], template["design_direction"]):
                    self.assertTrue(text.isascii(), text)

    def test_an_unknown_template_is_rejected(self):
        with self.assertRaises(ProjectError):
            self.repo.create_run(
                self.project,
                "invalid-template",
                production={"skill_id": "travel-program", "intent": "測試模板", "template_id": "unknown"},
            )
        # A choice kept from an earlier Clipen may still name the look templates used to bring.
        run, _ = self.repo.create_run(
            self.project,
            "older-choice",
            production={
                "skill_id": "clipen-basic",
                "intent": "舊的選擇",
                "template_id": "travel-vlog",
                "visual_style_id": "tpl-travel-vlog",
            },
        )
        self.assertEqual(self.repo.production_session(self.project, run.run_id)["intent"]["visual_style_id"], "open")
        self.repo.cancel(self.project, run.run_id)
        run, _ = self.repo.create_run(
            self.project,
            "font-override",
            production={
                "skill_id": "travel-program",
                "intent": "模板換字體",
                "template_id": "travel-vlog",
                "font_style_id": "calligraphy",
            },
        )
        self.assertEqual(
            self.repo.production_session(self.project, run.run_id)["intent"]["font_style_id"], "calligraphy"
        )

    def test_a_template_sets_its_own_length_and_nothing_else_that_is_measured(self):
        from clipen.editing.film_checks import duration_range, standards
        from clipen.skills.catalog import builtin_skills

        core = builtin_skills()[0]["manifest"]["film_checks"]
        wide = {
            "travel-vlog": (120.0, 240.0),
            "travel-program": (120.0, 240.0),
            "product-unboxing": (90.0, 180.0),
            "product-review": (90.0, 180.0),
            "food-review": (45.0, 60.0),
            "daily-vlog": (45.0, 60.0),
        }
        for template in get_skill()["templates"]:
            with self.subTest(template=template["template_id"]):
                standard = standards(get_skill(template["skill"]["skill_id"]))
                self.assertEqual(
                    duration_range(standard, {"aspect_ratio": "16:9"}), wide.get(template["template_id"], (60.0, 120.0))
                )
                self.assertEqual(duration_range(standard, {"aspect_ratio": "9:16"}), (45.0, 60.0))
                # A length the person set still wins, and what counts as broken is the same for every film.
                self.assertEqual(
                    duration_range(standard, {"aspect_ratio": "16:9", "target_duration_seconds": 300}), (270.0, 330.0)
                )
                self.assertEqual(
                    {k: v for k, v in standard.items() if k != "duration_seconds"},
                    {k: v for k, v in core.items() if k != "duration_seconds"},
                )

    def test_every_template_offers_its_own_default_request_in_both_languages(self):
        from clipen.i18n import speaking
        from clipen.skills.catalog import list_skills

        def requests():
            listed = next(s for s in list_skills() if s["skill_id"] == "clipen-basic")["templates"]
            return {t["template_id"]: t["default_brief"] for t in listed}

        with speaking("zh-TW"):
            chinese = requests()
        with speaking("en"):
            english = requests()
        self.assertEqual(len(chinese), 11)
        self.assertEqual(len(set(chinese.values())), 11)
        self.assertTrue(chinese["food-review"].startswith("用素材剪出一支探店影片"))
        self.assertTrue(english["food-review"].startswith("Cut the footage into a food spot video"))
        self.assertEqual(set(english), set(chinese))
        # Speech needs captions at an event; information films still carry music.
        self.assertIn("加上字幕和配樂", chinese["event-recap"])
        for template in ("product-unboxing", "product-review", "product-demo"):
            self.assertTrue(chinese[template].endswith("加上字幕和配樂。"))
            self.assertTrue(english[template].endswith("with captions and music."))

    def _refinement_events(self, run_id):
        with self.repo.projects.connect(self.project) as db:
            rows = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='refinement_requested' ORDER BY sequence",
                (run_id,),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def test_refinement_event_records_core_version_before_and_after(self):
        options = {"skill_id": "travel-program", "intent": "做一集日常研究", "template_id": "food-review"}
        run, _ = self.repo.create_run(self.project, "core-trace", production=options)
        frozen = self.repo.production_session(self.project, run.run_id)["skill"]
        ref = {"version": frozen["core"]["version"], "content_hash": frozen["core"]["content_hash"]}
        self.repo.cancel(self.project, run.run_id)
        revision = self.repo.current_revision(self.project, run.run_id)

        # Nothing changed in the catalog: the current core is still recorded, flagged unchanged.
        self.repo.request_refinement(self.project, run.run_id, "core-same", revision.revision_id, "第一輪")
        first = self._refinement_events(run.run_id)[-1]["core_versions"]
        self.assertEqual(first, {"before": ref, "after": ref, "changed": False})

        # A newer installed core replaces the frozen one and the event names both.
        newer = {"version": "9.9.9", "content_hash": "newhash"}
        from clipen.skills import catalog

        real = catalog.with_current_core

        def bumped(skill):
            return {**real(skill), "core": {**skill["core"], **newer}, "editing_arsenal": ["changed"]}

        self.repo.cancel(self.project, run.run_id)
        revision = self.repo.current_revision(self.project, run.run_id)
        with patch.object(catalog, "with_current_core", bumped):
            self.repo.request_refinement(self.project, run.run_id, "core-bumped", revision.revision_id, "第二輪")
        second = self._refinement_events(run.run_id)[-1]["core_versions"]
        self.assertEqual(second, {"before": ref, "after": newer, "changed": True})
        stored = self.repo.production_session(self.project, run.run_id)["skill"]["core"]
        self.assertEqual({k: stored[k] for k in newer}, newer)

    def test_skill_instruction_changes_update_hashes_and_invalid_bindings_are_rejected(self):
        import shutil
        import tempfile
        from pathlib import Path

        original = get_skill()
        travel_vlog = next(t for t in original["templates"] if t["template_id"] == "travel-vlog")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(str(files("clipen.skills").joinpath("builtin")), root / "builtin")
            document = root / "builtin" / travel_vlog["skill_resource"]
            document.write_text(document.read_text() + "\n本次增加新的故事驗收條件。\n")
            with patch("clipen.skills.catalog.files", return_value=root):
                first, other = get_skill("clipen-travel-vlog"), get_skill("clipen-product-demo")
            self.assertNotEqual(get_skill("clipen-travel-vlog")["content_hash"], first["content_hash"])
            self.assertEqual(get_skill("clipen-product-demo")["content_hash"], other["content_hash"])
            manifest = document.parent / "manifest.json"
            value = json.loads(manifest.read_text())
            value["visual_style_id"] = "cinema"
            manifest.write_text(json.dumps(value))
            with patch("clipen.skills.catalog.files", return_value=root), self.assertRaises(ProjectError) as error:
                get_skill()
            self.assertEqual(error.exception.code, "template_skill_invalid")

    def test_a_template_never_asks_for_chinese_in_a_face_that_lacks_common_characters(self):
        from clipen.rendering.custom_components import BUNDLED, covered
        from clipen.skills.catalog import builtin_skills

        core, skills = builtin_skills()
        # Faces that draw some Chinese but not these everyday words: a line with one of them changes typeface.
        lacking = {
            family
            for family in BUNDLED
            if ord("太") in covered(family) and not {ord(c) for c in "你說嗎吧啦燙"} <= covered(family)
        }
        self.assertIn("RocknRoll One", lacking)
        for template in core["templates"]:
            skill = skills[template["skill"]["skill_id"]]
            text = skill["resources"][skill["resource"]]
            with self.subTest(template=template["template_id"]):
                self.assertEqual([family for family in sorted(lacking) if family in text], [])

    def test_template_verified_tiers_come_from_data_and_survive_english_locale(self):
        expected_verified = [
            "travel-vfx-reels",
            "travel-vlog",
            "food-review",
            "product-unboxing",
            "daily-vlog",
        ]
        expected_experimental = [
            "travel-highlight",
            "shorts-highlight",
            "event-recap",
            "product-review",
            "product-demo",
            "travel-program",
        ]
        for english_mode in (False, True):
            with patch("clipen.i18n.english", return_value=english_mode):
                gallery = next(skill for skill in list_skills() if skill["templates"])
            templates = gallery["templates"]
            self.assertEqual([t["template_id"] for t in templates], expected_verified + expected_experimental)
            self.assertEqual([t["template_id"] for t in templates if t.get("verified") is True], expected_verified)
            self.assertEqual([t["template_id"] for t in templates if t.get("verified") is False], expected_experimental)
