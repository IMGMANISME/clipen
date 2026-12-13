"""A new film's effects are planned once, then built by several designers at the same time."""

import os
import tempfile
import time
import unittest
from unittest.mock import patch

import test_skill_production as fixtures
from test_custom_components import SLIDE

from clipen.editing import EditAgentTools
from clipen.projects import ProjectError


class EffectPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"CLIPEN_CUSTOM_COMPONENT_CACHE": self.temp.name})
        self.environment.start()
        self.f = fixtures.SkillProductionTests()
        self.f.chrome = True
        self.f.setUp()
        self.f.cut()
        self.ids = (self.f.project.project_id, self.f.run.run_id)
        self.shots = [i.item_id for i in self.f.tools._video().items]

    def tearDown(self):
        self.f.tearDown()
        self.environment.stop()
        self.temp.cleanup()

    def entry(self, element_id, shot):
        return {"element_id": element_id, "item_id": shot, "moment": "開頭", "technique": "字卡", "idea": "片名"}

    def designer(self, *effects):
        """A designer's tools, as the Clipen server started for one designer turn makes them."""
        tools = EditAgentTools(self.f.repository, *self.ids)
        tools.assigned_effects = frozenset(effects)
        self.addCleanup(tools.close_production)
        return tools

    def add(self, tools, element_id, revision_id):
        return tools.call(
            "add_custom_component",
            {
                "element_id": element_id,
                "item_id": self.shots[0],
                "start_offset_frames": 0,
                "duration_frames": 20,
                "name": element_id,
                "html": SLIDE,
                "summary": "做效果",
                "expected_revision_id": revision_id,
                "mutation_id": "m-" + element_id + str(time.monotonic_ns()),
            },
        )

    def test_the_plan_keeps_film_order_and_refuses_shots_outside_the_cut(self):
        plan = self.f.call(
            "record_effect_plan",
            direction="暖白細字",
            effects=[self.entry("late", self.shots[-1]), self.entry("early", self.shots[0])],
        )
        self.assertEqual(plan.payload["recorded"], 2)
        read = self.f.call("read_effect_plan").payload
        self.assertEqual([e["element_id"] for e in read["effects"]], ["early", "late"])
        self.assertFalse(read["effects"][0]["made"])
        for wrong, code in (
            ([self.entry("x", "no-such-shot")], "effect_plan_shot_missing"),
            ([self.entry("x", self.shots[0]), self.entry("x", self.shots[0])], "effect_plan_duplicate"),
            ([self.entry(self.shots[0], self.shots[0])], "component_identity_conflict"),
        ):
            with self.assertRaises(ProjectError) as refused:
                self.f.call("record_effect_plan", effects=wrong)
            self.assertEqual(refused.exception.code, code)

    def test_a_designer_touches_only_its_own_effects(self):
        tools = self.designer("mine")
        revision = self.f.repository.current_revision(*self.ids).revision_id
        with self.assertRaises(ProjectError) as cut:
            tools.call(
                "set_canvas",
                {
                    "width": 320,
                    "height": 180,
                    "summary": "改畫布",
                    "expected_revision_id": revision,
                    "mutation_id": "canvas",
                },
            )
        self.assertEqual(cut.exception.code, "designer_tool_not_allowed")
        with self.assertRaises(ProjectError) as other:
            self.add(tools, "theirs", revision)
        self.assertEqual(other.exception.code, "designer_effect_not_assigned")

    def test_designers_saving_at_the_same_time_keep_each_others_effects(self):
        first, second = self.designer("one"), self.designer("two")
        # Both started from the same revision; the second saves after the first without re-reading.
        started = self.f.repository.current_revision(*self.ids).revision_id
        self.add(first, "one", started)
        self.add(second, "two", started)
        graphics = {i.item_id for i in self.f.tools._graphic_elements()}
        self.assertEqual(graphics, {"one", "two"})
        from clipen.editing.production_media import load_text_styles

        styles = load_text_styles(self.f.projects, self.f.project.project_id)
        made = {i.item_id: i.style_id for i in self.f.tools._graphic_elements()}
        self.assertTrue(all(made[e] in styles for e in ("one", "two")))
        # Outside a designer turn the revision guard still refuses a stale change.
        with self.assertRaises(ProjectError) as stale:
            self.add(self.f.tools, "three", started)
        self.assertEqual(stale.exception.code, "revision_conflict")


if __name__ == "__main__":
    unittest.main()
