"""Edit runs, their tool surface and the coordinator; every run is an AI production session."""

import time
import unittest
from pathlib import Path

from production_fixture import PRODUCTION, ProductionFixture

from clipen.editing import EditAgentCoordinator
from clipen.projects import ProjectError
from clipen.providers import ProviderCancelled


class SuccessfulAgent:
    def __init__(self, repository):
        self.repository = repository

    def execute(self, project_id, run_id, *, cancel):
        self.repository.activate(project_id, run_id)
        self.repository.finish(project_id, run_id, "fake provider finished")
        self.repository.record_provider_outcome(
            project_id,
            run_id,
            "agent-fake-success",
            usage={"input_tokens": 100, "cached_input_tokens": 20, "output_tokens": 30},
        )


class BlockingAgent:
    def __init__(self, repository):
        self.repository = repository

    def execute(self, project_id, run_id, *, cancel):
        self.repository.activate(project_id, run_id)
        cancel.wait(2)
        raise ProviderCancelled("controller stopped")


class AgentRunTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        self.projects = self.fixture.projects
        self.project = self.fixture.project
        self.repository = self.fixture.repository

    def tearDown(self):
        self.fixture.tearDown()

    def coordinator(self, agent):
        self.asked_of = []
        films = lambda provider: self.asked_of.append(provider) or agent(self.repository)  # noqa: E731
        return EditAgentCoordinator(self.repository, Path(self.fixture.temporary.name), films=films)

    def test_run_is_idempotent_and_starts_with_an_empty_draft(self):
        def start():
            return self.repository.create_run(
                self.project.project_id,
                "request-edit-run",
                production=PRODUCTION,
                max_tool_calls=12,
                max_preview_renders=2,
            )

        run, created = start()
        replay, replay_created = start()
        self.assertTrue(created)
        self.assertFalse(replay_created)
        self.assertEqual(replay, run)
        revision = self.repository.current_revision(self.project.project_id, run.run_id)
        self.assertEqual(revision.ordinal, 0)
        self.assertEqual(revision.timeline.duration_frames, 0)
        self.assertIsNone(revision.timeline.plan_id)
        with self.projects.connect(self.project.project_id) as database:
            self.assertEqual(database.execute("PRAGMA user_version").fetchone()[0], 20)

    def test_runs_require_a_production_session(self):
        with self.assertRaises(TypeError):
            self.repository.create_run(self.project.project_id, "request-no-session")
        with self.assertRaises(ProjectError) as invalid:
            self.repository.create_run(self.project.project_id, "request-no-session", production=None)
        self.assertEqual(invalid.exception.code, "production_input_invalid")

    def test_mutations_need_the_revision_guard(self):
        _, tools = self.fixture.create_tools()
        with self.assertRaises(ProjectError) as unguarded:
            tools.call(
                "slip_clip",
                {"item_id": "agent-video-0001", "frames": 3},
            )
        self.assertEqual(unguarded.exception.code, "mutation_guard_required")

    def finished(self, coordinator, request):
        """The run a press of the button ends in, with this coordinator doing the work."""
        try:
            run = coordinator.start(self.project.project_id, request, True, production=PRODUCTION)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                latest = self.repository.get(self.project.project_id, run.run_id)
                if latest.state not in {"queued", "running"}:
                    return latest
                time.sleep(0.01)
            self.fail("the run never ended")
        finally:
            coordinator.close()

    def test_a_run_reaches_the_ai(self):
        latest = self.finished(self.coordinator(SuccessfulAgent), "request-agent-footage")
        self.assertEqual((latest.state, latest.error_code, self.asked_of), ("succeeded", None, ["codex"]))

    def test_controller_shutdown_marks_active_agent_interrupted(self):
        coordinator = self.coordinator(BlockingAgent)
        run = coordinator.start(self.project.project_id, "request-agent-shutdown", True, production=PRODUCTION)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.repository.get(self.project.project_id, run.run_id).state == "running":
                break
            time.sleep(0.01)
        coordinator.close()
        stopped = self.repository.get(self.project.project_id, run.run_id)
        self.assertEqual(stopped.state, "interrupted")
        self.assertEqual(stopped.error_code, "controller_stopped")

    def test_another_ai_edits_from_now_on_but_never_in_the_middle_of_an_edit(self):
        coordinator = self.coordinator(BlockingAgent)
        try:
            coordinator.use("claude")
            self.assertEqual(coordinator.provider.provider_id, "claude")
            coordinator.use("codex")
            coordinator.start(self.project.project_id, "request-agent-switch", True, production=PRODUCTION)
            with self.assertRaises(BlockingIOError):
                coordinator.use("claude")
            self.assertEqual(coordinator.provider.provider_id, "codex")
        finally:
            coordinator.close()

    def test_recovery_seals_successful_run_missing_provider_usage(self):
        run, _ = self.repository.create_run(
            self.project.project_id, "request-agent-finished-before-usage", production=PRODUCTION
        )
        self.repository.activate(self.project.project_id, run.run_id)
        self.repository.finish(self.project.project_id, run.run_id, "已完成剪輯")
        coordinator = self.coordinator(SuccessfulAgent)
        self.assertEqual(coordinator.recover(), 1)
        recovered = self.repository.get(self.project.project_id, run.run_id)
        self.assertEqual(recovered.state, "succeeded")
        self.assertIsNone(recovered.usage)
        self.assertEqual(recovered.provider_attempt_id, "recovered-" + run.run_id.removeprefix("editrun_"))


if __name__ == "__main__":
    unittest.main()
