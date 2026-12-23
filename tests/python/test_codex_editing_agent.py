import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from clipen.providers.codex_editing import CodexEditingAgent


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

            def success(command, workspace, events, diagnostics, timeout, cancel, prompt=None):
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
        from clipen.skills.catalog import builtin_skills

        # The duration rule lives once, in the core Skill every turn reads.
        self.assertIn("intent.target_duration_seconds", builtin_skills()[0]["resources"]["SKILL.md"])
        self.assertIn('read_production_skill(resource="SKILL.md")', _PRODUCTION_PROMPT)
        # The instructions are English, so the reply language is stated in the prompt.
        self.assertIn("in Traditional Chinese, whatever language these instructions use", _PRODUCTION_PROMPT)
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

            def success(command, workspace, events, diagnostics, timeout, cancel, prompt=None):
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

    def test_a_new_film_is_screened_cut_then_planned_in_fresh_turns(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            projects = root / "projects"
            projects.mkdir()
            attempts = root / "attempts"
            attempts.mkdir()
            running = SimpleNamespace(provider="codex", state="running", final_revision_id=None)
            finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
            session = {"intent": {"target_duration_seconds": 60}}
            states, outcomes, prompts, checkpoints, recorded = [], [], [], [], {}
            repository = SimpleNamespace(
                production_session=lambda *args: session,
                record_run_event=lambda project, run, name, payload=None: recorded.__setitem__(name, payload or {}),
                run_event=lambda project, run, name: recorded.get(name),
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

            def turn(command, workspace, events, diagnostics, timeout, cancel, prompt=None):
                prompts.append(prompt)
                if "screens the footage" in prompt:
                    recorded["story_plan_recorded"] = {}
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
                states[:] = [running, running, running]
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(len(prompts), 3)
                # Screening plans the story; the cut starts from that plan in a fresh context.
                self.assertIn("This first turn screens the footage", prompts[0])
                self.assertIn("record_story_plan.cut_comparison", prompts[0])
                self.assertIn("survey_source_media", prompts[0])
                self.assertIn("footage_screened", recorded)
                self.assertIn("read_story_plan", prompts[1])
                self.assertIn("Do not re-screen", prompts[1])
                self.assertIn("Do not render a preview", prompts[1])
                # The finished cut is rendered for the person right after the cut turn, before design.
                self.assertEqual(shown, [(2, ("prj_" + "a" * 32, "editrun_" + "b" * 32))])
                self.assertIn("plan the film's effects", prompts[2])
                self.assertIn("The cut is settled: do not review it again", prompts[2])
                self.assertIn("Do not build effects", prompts[2])
                self.assertEqual(
                    outcomes[-1]["usage"], {"input_tokens": 300, "cached_input_tokens": 150, "output_tokens": 30}
                )
                # An interrupted planning turn resumes directly from the saved rough cut.
                prompts.clear()
                states[:] = [running]
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(len(prompts), 1)
                self.assertIn("plan the film's effects", prompts[0])
                self.assertEqual(len(checkpoints), 1)
                # Interrupted after screening, a run resumes at the cut and does not screen again.
                checkpoints.clear()
                prompts.clear()
                states[:] = [running, running]
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertIn("This turn makes the cut from that plan", prompts[0])
                self.assertEqual(len(prompts), 2)
                # A revision changes the existing cut in one turn.
                prompts.clear()
                session["intent"]["latest_revision_request"] = {"request": "短一點"}
                agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
                self.assertEqual(len(prompts), 1)
                self.assertNotIn("This run has two turns", prompts[0])

    def _film_in_turns(self, root, *, lose_plan_once=False, designer_fails=None):
        """A new film run end to end with fake provider turns that do what each turn is told."""
        running = SimpleNamespace(provider="codex", state="running", final_revision_id=None)
        finished = SimpleNamespace(provider="codex", state="succeeded", final_revision_id="editrev_" + "c" * 32)
        events, prompts, commands, cuts, lost = {}, [], [], [], []
        made = SimpleNamespace(timeline=SimpleNamespace(tracks=[SimpleNamespace(items=[SimpleNamespace(item_id="a")])]))
        repository = SimpleNamespace(
            production_session=lambda *args: {"intent": {"target_duration_seconds": 60}},
            first_cut_turn_completed=lambda *args: bool(cuts),
            record_cut_turn_started=lambda *args: None,
            record_first_cut_turn=lambda *args: cuts.append(args),
            record_run_event=lambda project, run, name, payload=None: events.__setitem__(name, payload or {}),
            run_event=lambda project, run, name: events.get(name),
            current_revision=lambda *args: made,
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
        plan = {
            "direction": "暖白字",
            "effects": [
                {"element_id": n, "item_id": "clip", "moment": "1s", "technique": "behind-the-subject", "idea": n}
                for n in ("a", "b", "c", "d", "e")
            ],
        }

        def turn(command, workspace, events_path, diagnostics, timeout, cancel, prompt=None):
            prompts.append(prompt)
            commands.append(command)
            failed = '{"type":"item.completed","item":{"type":"mcp_tool_call","error":"Transport closed"}}\n'
            text = '{"type":"turn.completed"}\n'
            if "screens the footage" in prompt:
                events["story_plan_recorded"] = {}
            elif "plan the film's effects" in prompt:
                if lose_plan_once and not lost:
                    lost.append(True)
                    text = failed + text
                else:
                    events["effect_plan_recorded"] = plan
            elif "Your effects:" in prompt and designer_fails and designer_fails in prompt:
                text = '{"type":"turn.failed","error":{"message":"boom"}}\n'
            elif "for its final turn" in prompt:
                events["fixed"] = {}
            events_path.write_text(text)
            diagnostics.write_text("")
            return 0

        with patch.object(agent, "_run", side_effect=turn):
            agent.execute("prj_" + "a" * 32, "editrun_" + "b" * 32)
        return events, prompts, commands

    def test_a_new_film_plans_its_effects_builds_them_side_by_side_then_finishes_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "projects").mkdir()
            (root / "attempts").mkdir()
            events, prompts, commands = self._film_in_turns(root)
        self.assertEqual(len(prompts), 7)
        designers = [p for p in prompts if "Your effects:" in p]
        # Effect a is already in the film; the other four are dealt out to three designers in film order.
        self.assertEqual(events["design_turns_started"], {"designers": [["b", "e"], ["c"], ["d"]]})
        self.assertEqual(len(designers), 3)
        self.assertIn("- b on shot clip at 1s: behind-the-subject. b", designers[0])
        self.assertNotIn("- c on", designers[0])
        # A designer starts from the plan's direction and its graphics guidance, not the whole production brief.
        self.assertIn("Shared direction: 暖白字", designers[0])
        self.assertNotIn("incremental revision", designers[0])
        self.assertIn("on-screen text in Traditional Chinese", designers[0])
        # Each designer's Clipen tools know which effects are its own.
        self.assertEqual(sum("--effects" in " ".join(c) and "b,e" in " ".join(c) for c in commands), 1)
        # The final turn fixes what the film checks measure instead of re-watching every shot.
        self.assertIn("fix_first", prompts[-1])
        self.assertNotIn("coverage_page", prompts[-1])
        self.assertNotIn("reviewer", prompts[-1])
        self.assertEqual(events["design_turns_finished"], {"stopped": []})

    def test_a_designer_that_breaks_off_leaves_the_rest_to_the_final_turn(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "projects").mkdir()
            (root / "attempts").mkdir()
            events, prompts, _ = self._film_in_turns(root, designer_fails="- c on")
        self.assertEqual(events["design_turns_finished"]["stopped"][0]["effects"], ["c"])
        self.assertIn("for its final turn", prompts[-1])

    def test_a_turn_that_loses_its_tools_starts_again_by_itself(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "projects").mkdir()
            (root / "attempts").mkdir()
            events, prompts, _ = self._film_in_turns(root, lose_plan_once=True)
        self.assertEqual(prompts[2], prompts[3])
        self.assertEqual(events["turn_restarted"], {"phase": "plan", "restart": 1})
        self.assertIn("Your effects:", prompts[4])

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

            def failed(command, workspace, events, diagnostics, timeout, cancel, prompt=None):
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

                def ended(command, workspace, events, diagnostics, timeout, cancel, prompt=None):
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
        from contextlib import contextmanager

        held = []

        @contextmanager
        def staying_awake():
            held.append("held")
            try:
                yield
            finally:
                held.append("released")

        # The Mac is held awake while the attempt runs, and let go when it ends, whatever the outcome.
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
            with patch("clipen.providers.editing_agent.staying_awake", staying_awake):
                code = agent._run(
                    (sys.executable, "-c", "print(1)"), root, root / "events.jsonl", root / "diagnostics.log", 30, None
                )
            self.assertEqual(code, 0)
            self.assertEqual(held, ["held", "released"])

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

    def test_each_new_film_turn_carries_only_its_own_tools_and_new_film_rules(self):
        from clipen.editing.turn_tools import PHASE_TOOLS
        from clipen.mcp_editing.server import _TOOL_NAMES
        from clipen.providers.editing_agent import _MCP_TOOLS, _NEW_FILM_PROMPT, _PRODUCTION_PROMPT, turn_tools

        for phase, names in PHASE_TOOLS.items():
            self.assertLessEqual(names, _TOOL_NAMES, phase)
            self.assertEqual(set(turn_tools(phase)), names)
        # The turns that only look or plan cannot edit or deliver; only finishing delivers.
        self.assertNotIn("replace_sequence", PHASE_TOOLS["screen"] | PHASE_TOOLS["plan"])
        self.assertEqual({p for p, names in PHASE_TOOLS.items() if "finish_edit" in names}, {"finish"})
        self.assertEqual(turn_tools(None), list(_MCP_TOOLS))
        # A new film has no review notes to answer, so its turns skip the revision rules.
        self.assertIn("If intent.latest_revision_request exists", _PRODUCTION_PROMPT)
        self.assertNotIn("If intent.latest_revision_request exists", _NEW_FILM_PROMPT)
        # How to make a film is not repeated in the prompt: it lives once in the core Skill.
        self.assertLess(len(_NEW_FILM_PROMPT), 2000)
        self.assertIn('read_production_skill(resource="SKILL.md")', _NEW_FILM_PROMPT)

    def test_the_final_turn_has_every_tool_its_instructions_name(self):
        """references/delivery.md tells a new film's final turn how to fix what film_checks find, and the
        finish turn's tools describe how they are used together: every tool either names is in that turn."""
        import re

        from clipen.editing.production_catalog import AGENT_TOOLS
        from clipen.editing.turn_tools import PHASE_TOOLS
        from clipen.mcp_editing.server import _TOOL_NAMES

        finish = PHASE_TOOLS["finish"]

        def named(text):
            return set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text)) & set(_TOOL_NAMES)

        delivery = Path(__file__).parents[2] / "src/clipen/skills/builtin/references/delivery.md"
        self.assertEqual(named(delivery.read_text(encoding="utf-8")) - finish, set())
        for tool in AGENT_TOOLS:
            if tool["name"] in finish:
                self.assertEqual(named(tool.get("description", "")) - finish, set(), tool["name"])
        # The speech fixes in particular: bring a voice back, caption it, or record why it stays muted.
        self.assertEqual(
            {"set_source_audio", "list_transcripts", "replace_subtitles", "record_story_plan"} - finish, set()
        )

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

    def test_command_lets_a_slow_tool_finish_in_one_call_only_when_codex_knows_the_setting(self):
        from clipen.providers import codex as codex_module

        def command_for(binary):
            codex_module._EXEC_YIELD.clear()
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "projects").mkdir()
                workspace = root / "attempts" / "agent-test"
                workspace.mkdir(parents=True)
                agent = CodexEditingAgent(
                    root / "projects",
                    root / "attempts",
                    FakeRepository(),
                    binary=binary,
                    python="/usr/bin/python3",
                    environment={"PATH": "/usr/bin:/bin", "HOME": str(root)},
                )
                return agent.command("prj_" + "a" * 32, "editrun_" + "b" * 32, workspace, workspace / "final.txt")

        self.addCleanup(codex_module._EXEC_YIELD.clear)
        knows = command_for("/usr/bin/true")
        self.assertIn(codex_module.EXEC_YIELD_SETTING, knows)
        self.assertEqual(knows[knows.index(codex_module.EXEC_YIELD_SETTING) - 1], "-c")
        self.assertLess(knows.index(codex_module.EXEC_YIELD_SETTING), knows.index("--cd"))
        # An older Codex refuses unknown settings under --strict-config, so it must not get one.
        self.assertNotIn(codex_module.EXEC_YIELD_SETTING, command_for("/usr/bin/false"))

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
