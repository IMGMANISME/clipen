"""A new film's designed effects get an independent review, and the fixed ones a second check, before delivery."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from production_fixture import ProductionFixture

from clipen.editing.agent_models import ToolResult
from clipen.editing.effect_review import review_notes
from clipen.projects import ProjectError


def effect(item_id, start):
    return SimpleNamespace(
        item_id=item_id, start_frame=start, duration_frames=30, text=item_id, style_id="agent.component." + item_id
    )


class EffectReviewTest(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        self.run, self.tools = self.fixture.create_tools(calls=40)
        self.repository = self.fixture.repository
        self.ids = (self.fixture.project.project_id, self.run.run_id)
        self.effects = [effect("arch", 0), effect("train", 60), effect("title", 90)]
        patcher = patch.object(type(self.tools), "_reviewable_effects", lambda tools: self.effects)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.fixture.tearDown()

    def event(self, name):
        return self.repository.run_event(*self.ids, name)

    def test_only_a_new_film_made_in_turns_is_reviewed_and_only_once(self):
        self.assertIsNone(self.tools._review_before_delivery())
        self.repository.record_cut_turn_started(*self.ids)
        self.assertEqual(self.tools._review_before_delivery(), "review")
        passed = [{"element_id": e.item_id, "verdict": "pass", "observation": "成立"} for e in self.effects]
        self.repository.record_run_event(*self.ids, "effect_review_recorded", {"verdicts": passed})
        # Nothing was sent back, so there is nothing to check again.
        self.assertIsNone(self.tools._review_before_delivery())

    def test_fixed_effects_and_their_replacements_are_checked_once_more(self):
        self.repository.record_cut_turn_started(*self.ids)
        verdicts = [
            {"element_id": "arch", "verdict": "pass", "observation": "邊緣貼著拱門"},
            {"element_id": "train", "verdict": "revise", "observation": "車窗殘影"},
            {"element_id": "title", "verdict": "revise", "observation": "字被裁掉"},
        ]
        self.repository.record_run_event(*self.ids, "effect_review_recorded", {"verdicts": verdicts})
        # The final turn removed the title and made a new effect in place of it.
        self.effects[:] = [effect("arch", 0), effect("train", 60), effect("wave", 90)]
        self.assertEqual(self.tools._review_before_delivery(), "recheck")
        handed = self.tools._hand_to_review({"summary": "修好了"}, "recheck")
        self.assertTrue(handed.payload["handed_to_review"])
        self.assertEqual(self.event("recheck_requested")["arguments"], {"summary": "修好了"})
        # Asked once: the final turn's next finish_edit delivers.
        self.assertIsNone(self.tools._review_before_delivery())

        self.repository.record_run_event(*self.ids, "recheck_turn_started")
        self.assertTrue(self.repository.in_review_turn(*self.ids))
        with self.assertRaises(ProjectError) as editing:
            self.tools.call("search_media", {})
        self.assertEqual(editing.exception.code, "review_turn_read_only")
        sheet = (Path("still.jpg"), Path("motion.jpg")), {"crossed_cut_frame": None}
        with patch.object(type(self.tools), "_custom_still", lambda tools, revision, item: sheet):
            sheets = self.tools._production_review_effect_sheets({})
        self.assertEqual([e["element_id"] for e in sheets.payload["effects"]], ["train", "wave"])
        with self.assertRaises(ProjectError) as incomplete:
            self.tools._production_record_effect_review(
                {"verdicts": [{"element_id": "train", "verdict": "pass", "observation": "殘影消失"}]}
            )
        self.assertEqual(incomplete.exception.code, "effect_review_incomplete")
        rechecked = [
            {"element_id": "train", "verdict": "pass", "observation": "殘影消失"},
            {"element_id": "wave", "verdict": "revise", "frames_seconds": [3.2], "observation": "浪花浮在半空"},
        ]
        self.tools._production_record_effect_review({"verdicts": rechecked})
        self.assertEqual(self.event("effect_recheck_recorded"), {"verdicts": rechecked})
        # The first review stays as it was.
        self.assertEqual(self.event("effect_review_recorded"), {"verdicts": verdicts})
        self.assertFalse(self.repository.in_review_turn(*self.ids))
        notes = review_notes(rechecked, recheck=True)
        self.assertIn("second and last check", notes)
        self.assertTrue(notes.endswith("- wave (frames 3.20s): 浪花浮在半空"))

    def test_nothing_is_checked_again_when_every_sent_back_effect_was_removed(self):
        self.repository.record_cut_turn_started(*self.ids)
        verdicts = [{"element_id": e.item_id, "verdict": "pass", "observation": "成立"} for e in self.effects]
        verdicts.append({"element_id": "spark", "verdict": "revise", "observation": "看不出來"})
        self.repository.record_run_event(*self.ids, "effect_review_recorded", {"verdicts": verdicts})
        self.assertIsNone(self.tools._review_before_delivery())

    def test_asking_to_finish_hands_the_film_over_and_keeps_the_report(self):
        handed = self.tools._hand_to_review({"summary": "完成", "changes": []})
        self.assertTrue(handed.payload["handed_to_review"])
        self.assertEqual(self.event("finish_requested")["arguments"], {"summary": "完成", "changes": []})

    def test_the_designer_hands_over_without_rendering_the_film(self):
        self.repository.record_cut_turn_started(*self.ids)
        # The mix can only be checked on a render, which the final turn makes.
        clean = ToolResult({"issues": [{"code": "mix_review_required"}]})
        with patch.object(type(self.tools), "_production_validate_sequence", lambda tools, args: clean):
            handed = self.tools._finish_edit({"summary": "完成"})
        self.assertTrue(handed.payload["handed_to_review"])

    def test_the_review_turn_cannot_change_the_film(self):
        with self.assertRaises(ProjectError) as outside:
            self.tools.call("record_effect_review", {"verdicts": []})
        self.assertEqual(outside.exception.code, "review_turn_only")
        self.repository.record_run_event(*self.ids, "review_turn_started")
        with self.assertRaises(ProjectError) as editing:
            self.tools.call("search_media", {})
        self.assertEqual(editing.exception.code, "review_turn_read_only")
        self.tools.call("get_edit_status", {})

    def test_sheets_page_through_every_effect(self):
        self.repository.record_run_event(*self.ids, "review_turn_started")
        sheet = (Path("still.jpg"), Path("motion.jpg")), {"crossed_cut_frame": None}
        with patch.object(type(self.tools), "_custom_still", lambda tools, revision, item: sheet):
            first = self.tools._production_review_effect_sheets({})
            rest = self.tools._production_review_effect_sheets({"offset": first.payload["next_offset"] or 4})
        self.assertEqual(first.payload["total"], 3)
        self.assertEqual([e["element_id"] for e in first.payload["effects"]], ["arch", "train", "title"])
        self.assertEqual(first.images, (Path("motion.jpg"),) * 3)
        self.assertIsNone(first.payload["next_offset"])
        self.assertEqual(rest.payload["effects"], [])

    def test_every_effect_needs_one_verdict(self):
        self.repository.record_run_event(*self.ids, "review_turn_started")
        with self.assertRaises(ProjectError) as incomplete:
            self.tools._production_record_effect_review(
                {"verdicts": [{"element_id": "arch", "verdict": "pass", "observation": "邊緣貼著拱門"}]}
            )
        self.assertEqual(incomplete.exception.code, "effect_review_incomplete")
        self.assertIsNone(self.event("effect_review_recorded"))

    def test_revise_is_listed_for_the_final_turn(self):
        verdicts = [
            {"element_id": "arch", "verdict": "pass", "observation": "邊緣貼著拱門"},
            {"element_id": "train", "verdict": "revise", "frames_seconds": [2.1], "observation": "車窗殘影"},
            {"element_id": "title", "verdict": "pass", "observation": "字在電線後面"},
        ]
        self.repository.record_run_event(*self.ids, "review_turn_started")
        with patch.object(type(self.tools), "_finish_edit") as finish:
            sent_back = self.tools._production_record_effect_review({"verdicts": verdicts})
        finish.assert_not_called()
        self.assertEqual(sent_back.payload["revise"], ["train"])
        self.assertEqual(review_notes(verdicts), "- train (frames 2.10s): 車窗殘影")
        self.assertFalse(self.repository.in_review_turn(*self.ids))

    def test_all_pass_still_leaves_delivery_to_the_final_turn(self):
        self.repository.record_run_event(*self.ids, "finish_requested", {"arguments": {"summary": "完成"}})
        self.repository.record_run_event(*self.ids, "review_turn_started")
        verdicts = [{"element_id": e.item_id, "verdict": "pass", "observation": "成立"} for e in self.effects]
        with patch.object(type(self.tools), "_finish_edit") as finish:
            recorded = self.tools._production_record_effect_review({"verdicts": verdicts})
        finish.assert_not_called()
        self.assertEqual(recorded.payload["revise"], [])
        self.assertEqual(review_notes(verdicts), "None: every effect passed; change no graphics.")


if __name__ == "__main__":
    unittest.main()
