"""A new film's turns share one tool budget: screening takes 1/4, the cut ends at 2/5, the final turn keeps 1/8."""

import unittest

from production_fixture import ProductionFixture

from clipen.projects import ProjectError


class CutBudgetTest(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        # 16 calls: screening stops at 4, the cut at 6, the effect turns at 14, leaving 2 for the final turn.
        self.run, self.tools = self.fixture.create_tools(calls=16)
        self.repository = self.fixture.repository
        self.project_id = self.fixture.project.project_id
        self.repository.record_cut_turn_started(self.project_id, self.run.run_id)

    def tearDown(self):
        self.fixture.tearDown()

    def spend(self, count):
        for _ in range(count):
            self.tools.call("get_edit_status", {})

    def test_screening_may_only_save_its_plan_after_its_share(self):
        self.assertEqual(self.tools.call("get_edit_status", {}).payload["budget"]["turn_ends_at_tool_calls"], 4)
        self.spend(3)
        with self.assertRaises(ProjectError) as stopped:
            self.tools.call("search_media", {})
        self.assertEqual(stopped.exception.code, "screen_budget_reached")
        self.tools.call("read_story_plan", {})

    def test_the_cut_turn_may_only_save_its_plan_after_its_share(self):
        self.repository.record_run_event(self.project_id, self.run.run_id, "footage_screened", {})
        status = self.tools.call("get_edit_status", {}).payload
        self.assertEqual(status["budget"]["turn_ends_at_tool_calls"], 6)
        self.spend(5)
        with self.assertRaises(ProjectError) as stopped:
            self.tools.call("search_media", {})
        self.assertEqual(stopped.exception.code, "cut_budget_reached")
        self.assertEqual(self.repository.get(self.project_id, self.run.run_id).tool_calls, 6)
        self.tools.call("get_edit_status", {})

    def test_a_single_turn_run_is_not_split(self):
        fixture = ProductionFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        _, tools = fixture.create_tools(calls=6)
        for _ in range(4):
            tools.call("search_media", {})
        self.assertNotIn("turn_ends_at_tool_calls", tools.call("get_edit_status", {}).payload["budget"])

    def test_the_effect_turns_leave_the_final_turn_its_share(self):
        self.spend(6)
        self.repository.record_first_cut_turn(self.project_id, self.run.run_id)
        self.assertEqual(self.tools.call("get_edit_status", {}).payload["budget"]["turn_ends_at_tool_calls"], 14)
        for _ in range(7):
            self.tools.call("list_program_components", {})
        with self.assertRaises(ProjectError) as stopped:
            self.tools.call("list_program_components", {})
        self.assertEqual(stopped.exception.code, "effect_budget_reached")
        with self.assertRaises(ProjectError) as wrap_up:
            self.tools.call("read_effect_plan", {})
        self.assertEqual(wrap_up.exception.code, "effect_plan_missing")  # let through, just nothing planned here
        self.repository.record_run_event(self.project_id, self.run.run_id, "design_turns_finished", {"stopped": []})
        status = self.tools.call("get_edit_status", {}).payload
        self.assertNotIn("turn_ends_at_tool_calls", status["budget"])

    def test_the_effect_plan_turn_plans_from_words_without_cutting_or_looking_again(self):
        self.repository.record_first_cut_turn(self.project_id, self.run.run_id)
        for tool, arguments in (("search_media", {}), ("inspect_pacing", {})):
            with self.assertRaises(ProjectError) as refused:
                self.tools.call(tool, arguments)
            self.assertEqual(refused.exception.code, "planner_tool_not_allowed")
        self.tools.call("read_story_plan", {})
        self.tools.call("list_program_components", {})
        # Once the plan is recorded, the designers and the final turn are not held to it.
        self.repository.record_run_event(self.project_id, self.run.run_id, "effect_plan_recorded", {"effects": []})
        self.tools.call("search_media", {})


if __name__ == "__main__":
    unittest.main()
