import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from clipen.providers.codex_editing import _PROMPT, CodexEditingAgent


class FakeRepository:
    pass


class CodexEditingAgentTests(unittest.TestCase):
    def test_image_bearing_success_over_two_megabytes_keeps_actual_usage(self):
        # Actual MCP runs include image events and exceed the text-only adapter
        # limit. Both terminal validation and usage recovery must use 32 MiB.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            outcomes = []
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            repository = SimpleNamespace(
                production_session=lambda *args: None,
                get=lambda *args: finished,
                record_provider_outcome=lambda *args, **kwargs: outcomes.append(kwargs) or finished,
            )
            agent = CodexEditingAgent(
                projects,
                attempts,
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )

            def success(command, workspace, events, diagnostics, timeout, cancel):
                events.write_text(
                    json.dumps({"type": "item.completed", "image": "x" * 2_100_000})
                    + "\n"
                    + json.dumps(
                        {
                            "type": "turn.completed",
                            "usage": {"input_tokens": 2443115, "cached_input_tokens": 2342528, "output_tokens": 8546},
                        }
                    )
                    + "\n"
                )
                diagnostics.write_text("")
                return 0

            with patch.object(agent, "_run", side_effect=success):
                result = agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
            self.assertEqual(result.run.state, "succeeded")
            self.assertEqual(outcomes[0]["usage"]["input_tokens"], 2443115)
            self.assertNotIn("error_code", outcomes[0])

    def test_every_film_gets_the_same_backstop_and_explicit_timeout_wins(self):
        from clipen.providers.codex_editing import _PRODUCTION_PROMPT

        self.assertIn("intent.target_duration_seconds", _PRODUCTION_PROMPT)
        # The instructions are English, so the reply language is stated in both prompts.
        for prompt in (_PRODUCTION_PROMPT, _PROMPT):
            self.assertIn("in Traditional Chinese, whatever language these instructions use", prompt)
        self.assertNotIn("Make a 30-75 second", _PRODUCTION_PROMPT)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            session = {"intent": {"target_duration_seconds": 300}}
            repository = SimpleNamespace(
                production_session=lambda *args: session,
                first_cut_turn_completed=lambda *args: False,
                record_cut_turn_started=lambda *args: None,
                get=lambda *args: finished,
                record_provider_outcome=lambda *args, **kwargs: finished,
            )
            agent = CodexEditingAgent(
                projects,
                attempts,
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )
            timeouts = []

            def success(command, workspace, events, diagnostics, timeout, cancel):
                timeouts.append(timeout)
                events.write_text('{"type":"turn.completed"}\n')
                diagnostics.write_text("")
                return 0

            with patch.object(agent, "_run", side_effect=success):
                for target in (60, 300, 600, 1200):
                    session["intent"]["target_duration_seconds"] = target
                    agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32, timeout_seconds=42)
            # A short quick-cut film is no longer held to 20 minutes.
            self.assertEqual(timeouts, [14400, 14400, 14400, 14400, 42])
            with self.assertRaises(ValueError):
                agent.execute("p", "r", timeout_seconds=14401)

    def test_a_new_film_is_cut_then_designed_in_a_fresh_turn(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            running = SimpleNamespace(provider="codex", state="running", final_revision_id=None)
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            session = {"intent": {"target_duration_seconds": 60}}
            states, outcomes, prompts, checkpoints = [], [], [], []
            repository = SimpleNamespace(
                production_session=lambda *args: session,
                first_cut_turn_completed=lambda *args: bool(checkpoints),
                record_cut_turn_started=lambda *args: None,
                record_first_cut_turn=lambda *args: checkpoints.append(args),
                get=lambda *args: states.pop(0) if states else finished,
                record_provider_outcome=lambda *args, **kwargs: outcomes.append(kwargs) or finished,
            )
            agent = CodexEditingAgent(
                projects,
                attempts,
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )

            def turn(command, workspace, events, diagnostics, timeout, cancel):
                prompts.append(agent._prompt)
                usage = {"input_tokens": 100, "cached_input_tokens": 50, "output_tokens": 10}
                events.write_text(json.dumps({"type": "turn.completed", "usage": usage}) + "\n")
                diagnostics.write_text("")
                return 0

            shown = []
            with (
                patch.object(agent, "_run", side_effect=turn),
                patch(
                    "clipen.editing.production_preview.first_cut_preview",
                    side_effect=lambda *args: shown.append((len(prompts), args[1:])),
                ),
            ):
                # get() is read once for the provider check, then after each turn.
                states[:] = [running, running]
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(len(prompts), 2)
                # The finished cut is rendered for the person right after the cut turn, before design.
                self.assertEqual(shown, [(1, ("prj_" + "a" * 32, "editrun_" + "b" * 32))])
                self.assertIn("This first turn makes the cut", prompts[0])
                self.assertIn("record_story_plan.cut_comparison", prompts[0])
                self.assertIn("Use it as a starting point for visual design", prompts[1])
                self.assertIn("revise the cut or sound where the shots show a problem", prompts[1])
                self.assertIn("do not render the full film", prompts[1])
                self.assertIn("Do not render a preview", prompts[0])
                self.assertEqual(
                    outcomes[-1]["usage"], {"input_tokens": 200, "cached_input_tokens": 100, "output_tokens": 20}
                )
                # An interrupted design turn resumes directly from the saved rough cut.
                prompts.clear()
                states[:] = [running]
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(len(prompts), 1)
                self.assertIn("Use it as a starting point for visual design", prompts[0])
                self.assertEqual(len(checkpoints), 1)
                # A revision changes the existing cut in one turn.
                prompts.clear()
                session["intent"]["latest_revision_request"] = {"request": "短一點"}
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(len(prompts), 1)
                self.assertNotIn("This run has two turns", prompts[0])

    def test_a_new_film_is_reviewed_by_a_fresh_turn_then_finished_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "projects").mkdir()
            (root / "attempts").mkdir()
            running = SimpleNamespace(provider="codex", state="running", final_revision_id=None)
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            events, prompts, cuts = {}, [], []
            verdicts = [
                {"element_id": "train", "verdict": "revise", "frames_seconds": [2.1], "observation": "車窗殘影"}
            ]
            repository = SimpleNamespace(
                production_session=lambda *args: {"intent": {"target_duration_seconds": 60}},
                first_cut_turn_completed=lambda *args: bool(cuts),
                record_cut_turn_started=lambda *args: None,
                record_first_cut_turn=lambda *args: cuts.append(args),
                record_run_event=lambda project, run, name, payload=None: events.__setitem__(name, payload or {}),
                run_event=lambda project, run, name: events.get(name),
                get=lambda *args: finished if "fixed" in events else running,
                record_provider_outcome=lambda *args, **kwargs: finished,
            )
            agent = CodexEditingAgent(
                root / "projects",
                root / "attempts",
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )
            # Each turn does what its phase hands over: design asks to finish, review records verdicts.
            rechecked = [
                {"element_id": "train", "verdict": "revise", "frames_seconds": [1.5], "observation": "窗框仍在滑"}
            ]
            handover = iter(
                [
                    None,
                    ("finish_requested", {"arguments": {"summary": "完成"}}),
                    ("effect_review_recorded", {"verdicts": verdicts}),
                    ("recheck_requested", {"arguments": {"summary": "修好了"}}),
                    ("effect_recheck_recorded", {"verdicts": rechecked}),
                    ("fixed", {}),
                ]
            )

            def turn(command, workspace, events_path, diagnostics, timeout, cancel):
                prompts.append(agent._prompt)
                step = next(handover)
                if step:
                    events[step[0]] = step[1]
                events_path.write_text('{"type":"turn.completed"}\n')
                diagnostics.write_text("")
                return 0

            with patch.object(agent, "_run", side_effect=turn):
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
            self.assertEqual(len(prompts), 6)
            self.assertIn("independent reviewer, not the designer", prompts[2])
            self.assertIn("review_turn_started", events)
            self.assertIn("Reviewer findings:", prompts[3])
            self.assertIn("- train (frames 2.10s): 車窗殘影", prompts[3])
            # The fixes go back to a fresh reviewer before anything is rendered.
            self.assertIn("end your turn without rendering", prompts[3])
            self.assertIn("lists only those", prompts[4])
            self.assertIn("recheck_turn_started", events)
            self.assertIn("coverage_page 0", prompts[5])
            self.assertIn("second and last check", prompts[5])
            self.assertIn("- train (frames 1.50s): 窗框仍在滑", prompts[5])
            self.assertNotIn("車窗殘影", prompts[5])

    def test_a_turn_that_loses_its_tools_starts_again_by_itself(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "projects").mkdir()
            (root / "attempts").mkdir()
            running = SimpleNamespace(provider="codex", state="running", final_revision_id=None)
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            events, prompts, cuts = {}, [], []
            verdicts = [
                {"element_id": "train", "verdict": "revise", "frames_seconds": [2.1], "observation": "車窗殘影"}
            ]
            repository = SimpleNamespace(
                production_session=lambda *args: {"intent": {"target_duration_seconds": 60}},
                first_cut_turn_completed=lambda *args: bool(cuts),
                record_cut_turn_started=lambda *args: None,
                record_first_cut_turn=lambda *args: cuts.append(args),
                record_run_event=lambda project, run, name, payload=None: events.__setitem__(name, payload or {}),
                run_event=lambda project, run, name: events.get(name),
                get=lambda *args: finished if "fixed" in events else running,
                record_provider_outcome=lambda *args, **kwargs: finished,
            )
            agent = CodexEditingAgent(
                root / "projects",
                root / "attempts",
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )
            # Each turn does what its phase hands over: design asks to finish, review records verdicts.
            handover = iter(
                [
                    None,
                    "lost",
                    ("finish_requested", {"arguments": {"summary": "完成"}}),
                    ("effect_review_recorded", {"verdicts": verdicts}),
                    ("fixed", {}),
                ]
            )

            def turn(command, workspace, events_path, diagnostics, timeout, cancel):
                prompts.append(agent._prompt)
                step = next(handover)
                lost = step == "lost"
                if step and not lost:
                    events[step[0]] = step[1]
                # The MCP server died mid-turn: every later tool call failed this way.
                failed = '{"type":"item.completed","item":{"type":"mcp_tool_call","error":"Transport closed"}}\n'
                events_path.write_text((failed if lost else "") + '{"type":"turn.completed"}\n')
                diagnostics.write_text("")
                return 0

            with patch.object(agent, "_run", side_effect=turn):
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
            self.assertEqual(len(prompts), 5)
            self.assertEqual(prompts[1], prompts[2])
            self.assertEqual(events["turn_restarted"], {"phase": "design", "restart": 1})
            self.assertIn("independent reviewer, not the designer", prompts[3])

    def test_silent_attempt_stops_and_one_that_keeps_writing_runs_on(self):
        from clipen.providers import ProviderTimedOut, editing_agent

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            agent = CodexEditingAgent(
                root,
                root,
                SimpleNamespace(),
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin:/bin", "HOME": str(root)},
            )
            agent._slept = []
            silent = ("/bin/sh", "-c", "sleep 5")
            # Writes every 0.2 s for 1.5 s: longer than the stall window, but never quiet that long.
            busy = ("/bin/sh", "-c", "for i in 1 2 3 4 5 6 7; do echo .; sleep 0.2; done")
            with patch.object(editing_agent, "_STALL_SECONDS", 0.8):
                with self.assertRaisesRegex(ProviderTimedOut, "stopped responding"):
                    agent._run(silent, root, root / "silent.jsonl", root / "silent.log", 30, None)
                self.assertEqual(agent._run(busy, root, root / "busy.jsonl", root / "busy.log", 30, None), 0)

    def test_jsonl_usage_limit_is_saved_as_quota_failure_without_tool_replay(self):
        from clipen.providers import ProviderUsageLimitError

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            outcomes = []
            repository = SimpleNamespace(
                production_session=lambda *args: None,
                get=lambda *args: SimpleNamespace(provider="codex"),
                record_provider_outcome=lambda *args, **kwargs: outcomes.append(kwargs),
            )
            agent = CodexEditingAgent(
                projects,
                attempts,
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )

            def failed(command, workspace, events, diagnostics, timeout, cancel):
                events.write_text(
                    json.dumps({"type": "turn.failed", "error": {"message": "You've hit your usage limit."}}) + "\n"
                )
                diagnostics.write_text("")
                return 1

            with patch.object(agent, "_run", side_effect=failed) as run:
                with self.assertRaises(ProviderUsageLimitError):
                    agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(outcomes[0]["error_code"], "provider_usage_limit")
            self.assertIsNone(outcomes[0]["usage"])

    def test_unfinished_turns_say_whether_delivery_checks_held_the_draft_back(self):
        from clipen.providers.errors import ProviderDeliveryBlocked, ProviderStoppedEarly

        for blockers, error, code in (
            (("subtitle_source_range_unresolved",), ProviderDeliveryBlocked, "delivery_blocked"),
            ((), ProviderStoppedEarly, "provider_stopped_early"),
            (None, ProviderStoppedEarly, "provider_stopped_early"),
        ):
            with self.subTest(code=code, blockers=blockers), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                projects = root / "projects"
                projects.mkdir()
                attempts = root / "attempts"
                attempts.mkdir()
                outcomes = []
                unfinished = SimpleNamespace(provider="codex", state="running", final_revision_id=None)
                repository = SimpleNamespace(
                    production_session=lambda *args: None,
                    get=lambda *args: unfinished,
                    delivery_blockers=lambda *args: blockers,
                    record_provider_outcome=lambda *args, **kwargs: outcomes.append(kwargs),
                )
                agent = CodexEditingAgent(
                    projects,
                    attempts,
                    repository,
                    binary="/bin/echo",
                    python="/usr/bin/python3",
                    environment={"PATH": "/usr/bin", "HOME": str(root)},
                )

                def ended(command, workspace, events, diagnostics, timeout, cancel):
                    events.write_text('{"type":"turn.completed"}\n')
                    diagnostics.write_text("")
                    return 0

                with patch.object(agent, "_run", side_effect=ended), self.assertRaises(error) as raised:
                    agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(outcomes[0]["error_code"], code)
                if blockers:
                    self.assertIn("subtitle_source_range_unresolved", str(raised.exception))

    def test_the_mac_stays_awake_only_while_an_attempt_runs(self):
        import sys

        from clipen.providers import editing_agent

        with patch.object(editing_agent.sys, "platform", "linux"):
            self.assertIsNone(editing_agent.keep_awake(1))
        with (
            patch.object(editing_agent.sys, "platform", "darwin"),
            patch.object(editing_agent.os, "access", return_value=True),
            patch.object(editing_agent.subprocess, "Popen") as popen,
        ):
            editing_agent.keep_awake(4321)
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/caffeinate", "-i", "-s", "-w", "4321"])
        # The assertion is released when the attempt ends, whatever the outcome.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            repository = SimpleNamespace(production_session=lambda *args: None)
            agent = CodexEditingAgent(
                projects,
                attempts,
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )
            awake = SimpleNamespace(terminated=False)
            awake.terminate = lambda: setattr(awake, "terminated", True)
            awake.wait = lambda timeout=None: 0
            with patch("clipen.providers.editing_agent.keep_awake", return_value=awake) as keep:
                code = agent._run(
                    (sys.executable, "-c", "print(1)"), root, root / "events.jsonl", root / "diagnostics.log", 30, None
                )
            self.assertEqual(code, 0)
            keep.assert_called_once()
            self.assertTrue(awake.terminated)

    def test_a_sleeping_mac_is_recorded_instead_of_blamed_on_the_ai(self):
        import itertools
        import sys

        from clipen.providers import editing_agent

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            slept = []
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            repository = SimpleNamespace(
                production_session=lambda *args: None,
                get=lambda *args: finished,
                record_provider_outcome=lambda *args, **kwargs: finished,
                record_machine_sleep=lambda project, run, periods: slept.extend(periods),
            )
            agent = CodexEditingAgent(
                projects,
                attempts,
                repository,
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin", "HOME": str(root)},
            )
            # Wall-clock time jumps by two hours between two 50 ms checks: the Mac was asleep.
            clock = itertools.chain([1000.0, 1000.05, 8200.0], (8200.0 + n * 0.05 for n in itertools.count(1)))
            command = (
                sys.executable,
                "-c",
                'import time,json;time.sleep(.4);print(json.dumps({"type":"turn.completed"}))',
            )
            with (
                patch.object(editing_agent, "_wall", side_effect=lambda: next(clock)),
                patch.object(agent, "command", return_value=command),
            ):
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
        self.assertEqual(slept, [(1000.05, 8200.0)])

    def test_prompt_gives_model_tool_choice_and_requires_observed_final_output(self):
        self.assertIn("list_editing_tools", _PROMPT)
        self.assertIn("Do not add decoration to satisfy a quota", _PROMPT)
        self.assertIn("sample_source", _PROMPT)
        self.assertIn("preview of the exact final revision", _PROMPT)
        self.assertIn("Never claim to have heard a track", _PROMPT)
        self.assertNotIn("Add one to three", _PROMPT)

    def test_command_is_ephemeral_and_registers_only_project_scoped_mcp(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            attempts = root / "attempts"
            workspace = attempts / "agent-test"
            projects.mkdir()
            attempts.mkdir()
            workspace.mkdir()
            agent = CodexEditingAgent(
                projects,
                attempts,
                FakeRepository(),
                binary="/bin/echo",
                python="/usr/bin/python3",
                environment={"PATH": "/usr/bin:/bin", "HOME": str(root)},
            )

            command = agent.command(
                "prj_" + "a" * 32,
                "editrun_" + "b" * 32,
                workspace,
                workspace / "final.txt",
            )
            joined = " ".join(command)

        self.assertIn("--ephemeral", command)
        self.assertIn("--ignore-user-config", command)
        self.assertIn("--ignore-rules", command)
        self.assertIn("--ask-for-approval", command)
        self.assertIn("mcp_servers.clipen.command", joined)
        self.assertIn("clipen.mcp_editing", joined)
        self.assertIn("mcp_servers.clipen.required=true", command)
        self.assertIn(
            'mcp_servers.clipen.default_tools_approval_mode="approve"',
            command,
        )
        self.assertIn("mcp_servers.clipen.enabled_tools", joined)
        self.assertIn("editrun_" + "b" * 32, joined)
        self.assertNotIn("dangerously-bypass", joined)

    def test_command_preserves_virtual_environment_python_entrypoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            attempts = root / "attempts"
            workspace = attempts / "agent-test"
            projects.mkdir()
            attempts.mkdir()
            workspace.mkdir()
            venv = root / "venv"
            (venv / "bin").mkdir(parents=True)
            python = venv / "bin" / "python"
            python.symlink_to("/usr/bin/python3")
            agent = CodexEditingAgent(
                projects,
                attempts,
                FakeRepository(),
                binary="/bin/echo",
                python=python,
                environment={"PATH": "/usr/bin:/bin", "HOME": str(root)},
            )

            command = agent.command(
                "prj_" + "a" * 32,
                "editrun_" + "b" * 32,
                workspace,
                workspace / "final.txt",
            )

        self.assertIn(f'mcp_servers.clipen.command="{python}"', command)
        self.assertNotIn('mcp_servers.clipen.command="/usr/bin/python3"', command)


if __name__ == "__main__":
    unittest.main()
