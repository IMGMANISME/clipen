"""A new film's cut turn stops at half the shared tool budget so the design turn keeps the rest."""

import unittest

from production_fixture import ProductionFixture

from clipen.projects import ProjectError


class CutBudgetTest(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        self.run, self.tools = self.fixture.create_tools(calls=6)
        self.repository = self.fixture.repository
        self.repository.record_cut_turn_started(self.fixture.project.project_id, self.run.run_id)

    def tearDown(self):
        self.fixture.tearDown()

    def test_the_cut_turn_may_only_save_its_plan_after_half_the_budget(self):
        for _ in range(3):
            self.tools.call("get_edit_status", {})
        with self.assertRaises(ProjectError) as stopped:
            self.tools.call("search_media", {})
        self.assertEqual(stopped.exception.code, "cut_budget_reached")
        self.assertEqual(self.repository.get(self.fixture.project.project_id, self.run.run_id).tool_calls, 3)
        self.tools.call("get_edit_status", {})

    def test_a_single_turn_run_is_not_split(self):
        fixture = ProductionFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        _, tools = fixture.create_tools(calls=6)
        for _ in range(4):
            tools.call("search_media", {})

    def test_the_design_turn_uses_the_rest(self):
        for _ in range(3):
            self.tools.call("get_edit_status", {})
        self.repository.record_first_cut_turn(self.fixture.project.project_id, self.run.run_id)
        self.tools.call("search_media", {})


if __name__ == "__main__":
    unittest.main()
