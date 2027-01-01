"""The status bar names the running model and remaining quota without calling a model."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen.providers.account import _rpc, claude_account, claude_name, codex_account, record_claude_account

CLAUDE_LIST = [
    {"value": "default", "resolvedModel": "claude-opus-5-5", "displayName": "Default (recommended)", "supportedEffortLevels": ["low", "high"]},
    {"value": "opus", "resolvedModel": "claude-opus-5-5", "displayName": "Opus", "supportedEffortLevels": ["low", "medium", "high", "xhigh", "max"]},
    {"value": "sonnet[1m]", "resolvedModel": "claude-sonnet-5-5[1m]", "displayName": "Sonnet (1M context)", "supportedEffortLevels": ["low", "high"]},
    {"value": "claude-opus-4-6", "displayName": "Opus 4.6", "supportedEffortLevels": ["low", "medium", "high", "max"]},
    {"value": "haiku", "resolvedModel": "claude-haiku-4-5", "displayName": "Haiku", "supportedEffortLevels": []},
]


@unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
class ClaudeModelsTests(unittest.TestCase):
    """The versions to choose from are what the Claude Code that is there says, and nothing is made up beside it."""

    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)
        self.binary = self.root / "claude"

    def stand_in(self, models, question="list_models"):
        self.binary.write_text(
            f"""#!{sys.executable}
import json, sys
if "--help" in sys.argv:
    print("  --model <model>  such as 'fable' or 'opus', or a full name"); sys.exit()
for line in sys.stdin:
    asked = json.loads(line)
    open({str(self.root / "asked")!r}, "a").write(asked["request"]["subtype"] + "\\n")
    fine = asked["request"]["subtype"] == {question!r}
    print(json.dumps({{"type": "control_response", "response": {{"subtype": "success" if fine else "error", "request_id": asked["request_id"], "response": {{"models": {models!r}}} if fine else None}}}}), flush=True)
"""
        )
        self.binary.chmod(0o755)

    def choices(self):
        from clipen.providers.claude import model_choices

        return {m["id"]: m for m in model_choices(self.binary, {"HOME": str(self.root), "PATH": os.environ["PATH"]})}

    def test_each_model_is_there_once_and_says_its_version(self):
        from clipen.providers.claude import own_model

        self.stand_in(CLAUDE_LIST)
        found = self.choices()
        self.assertEqual(
            [(k, v["name"], bool(v.get("latest"))) for k, v in found.items()],
            [
                ("opus", "Opus 5.5", True),
                ("sonnet[1m]", "Sonnet 5.5 1M", True),
                ("haiku", "Haiku 4.5", True),
                ("claude-opus-4-6", "Opus 4.6", False),
            ],
        )
        self.assertEqual(found["claude-opus-4-6"]["efforts"], ["low", "medium", "high", "max"])
        self.assertEqual(found["haiku"]["efforts"], [])
        self.assertEqual(own_model(self.binary, {"HOME": str(self.root), "PATH": os.environ["PATH"]}), "Opus 5.5")
        self.assertEqual((self.root / "asked").read_text().split(), ["list_models"])  # Asked once, then known.

    def looked_up(self, model=None, effort=None):
        """What the page is told, with this Claude Code and a model chosen before."""
        from clipen.controller import server
        from clipen.providers import model_selection

        model_selection.save_model(self.root, "claude", model)
        model_selection.save_effort(self.root, "claude", effort)
        from clipen.providers.claude import ClaudeCliAdapter

        environment = {"HOME": str(self.root), "PATH": os.environ["PATH"]}
        this = lambda *_, **__: ClaudeCliAdapter(self.binary, environment)
        for name, value in (("claude.claude_environment", lambda *_: environment), ("claude.ClaudeCliAdapter", this), ("account.claude_quota", lambda *_, **__: None)):
            patcher = patch("clipen.providers." + name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(server, "ClaudeCliAdapter", this)
        patcher.start()
        self.addCleanup(patcher.stop)
        return server.provider_account("claude", self.root, ttl=0.0)()

    def test_a_model_that_is_not_listed_becomes_the_newest_of_its_family_and_that_is_said(self):
        from clipen.providers.model_selection import selected_effort, selected_model

        self.stand_in(CLAUDE_LIST)
        told = self.looked_up("claude-opus-5-1", "max")
        self.assertEqual((told["selected_model"], told["replaced"]), ("opus", {"from": "claude-opus-5-1", "to": "Opus 5.5"}))
        self.assertEqual(selected_model(self.root, "claude"), "opus")
        # Its levels: the closest one that asks no more.
        self.assertIn(selected_effort(self.root, "claude"), told["efforts"])
        self.assertEqual(self.looked_up("opus")["selected_model"], "opus")

    def test_a_family_that_is_not_listed_goes_back_to_claude_codes_own_setting(self):
        self.stand_in(CLAUDE_LIST)
        told = self.looked_up("claude-epic-6")
        self.assertEqual((told["selected_model"], "replaced" in told), (None, False))

    def test_a_list_that_cannot_be_read_changes_nothing_that_was_chosen(self):
        self.stand_in(CLAUDE_LIST, question="none")
        self.assertEqual(self.looked_up("claude-opus-5-1")["selected_model"], "claude-opus-5-1")

    def test_the_closest_level_asks_no_more_where_there_is_one(self):
        from clipen.providers.model_selection import nearest

        self.assertEqual([nearest("max", ["low", "high"]), nearest("low", ["medium", "high"]), nearest("xhigh", ["low", "medium", "max"]), nearest("low", [])], ["high", "medium", "medium", None])

    def test_an_older_claude_code_tells_them_as_it_begins(self):
        self.stand_in(CLAUDE_LIST, question="initialize")
        self.assertEqual(self.choices()["opus"]["name"], "Opus 5.5")

    def test_where_it_tells_nothing_only_the_families_are_there(self):
        self.stand_in(CLAUDE_LIST, question="none")
        self.assertEqual({k: v["name"] for k, v in self.choices().items()}, {"sonnet": "Sonnet", "opus": "Opus", "haiku": "Haiku", "fable": "Fable"})

    def test_a_model_the_account_cannot_have_stops_the_film_and_says_so(self):
        from clipen.providers.claude import claude_environment, raise_for_claude_failure
        from clipen.providers.errors import ProviderModelUnavailable, code_of

        said = "There's an issue with the selected model (claude-opus-5-1). It may not exist or you may not have access to it."
        with self.assertRaises(ProviderModelUnavailable) as stopped:
            raise_for_claude_failure(1, said, 404)
        self.assertEqual(code_of(stopped.exception), "provider_model_unavailable")
        self.assertEqual(claude_environment({})["CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK"], "1")

    def test_the_record_says_which_version_ran(self):
        from clipen.film_times import _model
        from clipen.providers.claude import model_that_ran

        events = [
            {"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
            {"type": "result", "modelUsage": {"claude-haiku-4-5": {"outputTokens": 40}, "claude-opus-5-5": {"outputTokens": 9000}}},
        ]
        self.assertEqual(model_that_ran(events), "claude-opus-5-5")
        self.assertEqual(model_that_ran(events[:1]), "claude-opus-5-5")
        self.assertEqual(_model({"model": "opus", "ran": "claude-opus-5-5"}), "opus，實際用的是 claude-opus-5-5")
        self.assertEqual(_model({"model": "claude-opus-5-5", "ran": "claude-opus-5-5"}), "claude-opus-5-5")


class ProviderAccountTests(unittest.TestCase):
    def test_explicit_model_wins_over_cli_settings(self):
        from clipen.providers.claude import model_arguments
        from clipen.providers.codex import model_config

        with (
            patch("clipen.providers.codex.codex_preferences", return_value=("configured", "high")),
            patch("clipen.providers.account.available_models", return_value=[]),
        ):
            self.assertEqual(model_config("/bin/codex", {}, model="selected"), ("-c", 'model="selected"'))

        with patch("clipen.providers.claude.claude_preferences", return_value=("opus", "high")):
            self.assertEqual(model_arguments({}, model="haiku"), ("--model", "haiku", "--effort", "high"))

    def test_codex_reports_the_default_model_and_live_limits(self):
        answers = {
            1: {
                "rateLimits": {
                    "primary": {"usedPercent": 17, "windowDurationMins": 300, "resetsAt": 1792856503},
                    "secondary": {"usedPercent": 7, "windowDurationMins": 10080, "resetsAt": 1793422936},
                    "planType": "plus",
                    "rateLimitReachedType": None,
                }
            },
            2: {
                "data": [
                    {"model": "gpt-6.1-sol", "displayName": "GPT-6.1-Sol", "isDefault": False},
                    {
                        "model": "gpt-5.6-sol",
                        "displayName": "GPT-5.6-Sol",
                        "defaultReasoningEffort": "low",
                        "isDefault": True,
                    },
                ]
            },
        }
        with patch("clipen.providers.account._rpc", return_value=answers) as rpc:
            account = codex_account("/bin/codex", {"HOME": "/nonexistent"})
        self.assertEqual([method for method, _ in rpc.call_args.args[2]], ["account/rateLimits/read", "model/list", "account/read"])
        self.assertEqual(
            account["model"],
            {"id": "gpt-5.6-sol", "name": "GPT-5.6-Sol", "effort": "low", "source": "default", "unavailable": None},
        )
        self.assertEqual(account["quota"]["plan"], "plus")
        self.assertEqual(
            [(w["kind"], w["used_percent"]) for w in account["quota"]["windows"]], [("five_hour", 17), ("weekly", 7)]
        )
        self.assertFalse(account["quota"]["limited"])

    def test_codex_tells_the_plans_own_limit_among_all_it_counts(self):
        window = lambda used, minutes, resets=1792856503: {"usedPercent": used, "windowDurationMins": minutes, "resetsAt": resets}
        spark = {"limitId": "codex_spark", "limitName": "GPT-6.1-Spark", "primary": window(88, 300), "secondary": None}
        codex = {"limitId": "codex", "limitName": None, "primary": window(17, 299, 1792856503.6), "secondary": window(7, 43200), "planType": "plus", "rateLimitReachedType": None}
        models = {"data": [{"model": "gpt-6.1-spark", "displayName": "GPT-6.1-Spark", "isDefault": True}, {"model": "gpt-6.1-sol", "displayName": "GPT-6.1-Sol"}]}
        told = lambda limits, model: [(w["kind"], w["minutes"], w["used_percent"], w.get("model")) for w in self.codex({1: limits, 2: models}, model)["quota"]["windows"]]
        own = [("five_hour", 299, 17, None), ("other", 43200, 7, None)]
        # The one told by itself may be of another limit than the plan's.
        both = {"rateLimits": spark, "rateLimitsByLimitId": {"codex_spark": spark, "codex": codex}}
        self.assertEqual(told(both, "gpt-6.1-sol"), own)
        self.assertEqual(told(both, "gpt-6.1-spark"), [*own, ("five_hour", 300, 88, "GPT-6.1-Spark")])
        self.assertEqual(told({"rateLimits": codex, "rateLimitsByLimitId": None}, "gpt-6.1-sol"), own)
        self.assertEqual(self.codex({1: both, 2: models}, "gpt-6.1-sol")["quota"]["windows"][0]["resets_at"], 1792856504)

    def codex(self, answers, model):
        with patch("clipen.providers.account._rpc", return_value=answers):
            return codex_account("/bin/codex", {"HOME": "/nonexistent"}, model_override=model)

    def test_codex_without_answers_shows_nothing_rather_than_guessing(self):
        with patch("clipen.providers.account._rpc", return_value={}):
            self.assertEqual(codex_account("/bin/codex", {"HOME": "/nonexistent"}), {"model": None, "quota": None})

    def test_codex_preferences_read_only_the_model_and_effort_honouring_the_profile(self):
        from clipen.providers.codex import codex_preferences

        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "config.toml"
            self.assertEqual(codex_preferences({"CODEX_HOME": temporary}), (None, None))
            config.write_text(
                'profile = "fast"\nmodel = "gpt-a"\nmodel_reasoning_effort = "high" # note\n'
                '[profiles.fast]\nmodel = \'gpt-b\'\n[projects."/x"]\nmodel = "nope"\n'
            )
            self.assertEqual(codex_preferences({"CODEX_HOME": temporary}), ("gpt-b", "high"))
            config.write_text('model = "bad model; rm"\nmodel_reasoning_effort = "turbo"\n')
            self.assertEqual(codex_preferences({"CODEX_HOME": temporary}), (None, None))

    def test_the_users_choice_applies_only_when_the_account_supports_it(self):
        from clipen.providers.account import resolve_codex_model
        from clipen.providers.codex import model_config

        models = [
            {
                "model": "gpt-5.6-sol",
                "name": "GPT-5.6-Sol",
                "default": True,
                "default_effort": "low",
                "efforts": ["low", "medium", "high"],
            },
            {
                "model": "gpt-5.6-luna",
                "name": "GPT-5.6-Luna",
                "default": False,
                "default_effort": "low",
                "efforts": ["low", "medium"],
            },
        ]
        # A model this account cannot run falls back to the default; a supported effort still applies.
        fallback = resolve_codex_model(("gpt-6.1-sol", "high"), models)
        self.assertEqual(
            (fallback["id"], fallback["effort"], fallback["apply_model"], fallback["unavailable"]),
            ("gpt-5.6-sol", "high", False, "gpt-6.1-sol"),
        )
        luna = resolve_codex_model(("gpt-5.6-luna", "high"), models)
        self.assertEqual(
            (luna["id"], luna["apply_model"], luna["apply_effort"], luna["effort"]),
            ("gpt-5.6-luna", True, False, "low"),
        )
        self.assertIsNone(resolve_codex_model(("gpt-5.6-luna", "high"), []))
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "config.toml").write_text('model = "gpt-6.1-sol"\nmodel_reasoning_effort = "high"\n')
            with patch("clipen.providers.account.available_models", return_value=models):
                self.assertEqual(
                    model_config("/bin/codex", {"CODEX_HOME": temporary}), ("-c", 'model_reasoning_effort="high"')
                )
            with patch("clipen.providers.account.available_models", return_value=[]):
                self.assertEqual(model_config("/bin/codex", {"CODEX_HOME": temporary}), ())
            # Without a config there is nothing to carry over, and no account lookup.
            with patch("clipen.providers.account.available_models") as lookup:
                self.assertEqual(model_config("/bin/codex", {"HOME": "/nonexistent"}), ())
            lookup.assert_not_called()

    def test_claude_runs_with_the_model_and_effort_from_claude_code_settings(self):
        from clipen.providers.claude import claude_preferences, model_arguments

        with tempfile.TemporaryDirectory() as temporary:
            settings = Path(temporary) / "settings.json"
            self.assertEqual(model_arguments({"CLAUDE_CONFIG_DIR": temporary}), ())
            settings.write_text(json.dumps({"model": "opus", "effortLevel": "high", "hooks": {"Stop": []}}))
            self.assertEqual(model_arguments({"CLAUDE_CONFIG_DIR": temporary}), ("--model", "opus", "--effort", "high"))
            settings.write_text(json.dumps({"model": "opus; rm -rf", "effortLevel": "turbo"}))
            self.assertEqual(claude_preferences({"CLAUDE_CONFIG_DIR": temporary}), (None, None))
            # The status bar names the chosen model before the first run, then the model that ran.
            settings.write_text(json.dumps({"model": "opus", "effortLevel": "high"}))
            root = Path(temporary) / "attempts"
            root.mkdir()
            before = claude_account(root, {"CLAUDE_CONFIG_DIR": temporary})["model"]
            self.assertEqual((before["name"], before["effort"], before["source"]), ("Opus", "high", "claude_config"))
            record_claude_account(root, [{"type": "system", "subtype": "init", "model": "claude-opus-5"}], "opus")
            self.assertEqual(claude_account(root, {"CLAUDE_CONFIG_DIR": temporary})["model"]["name"], "Opus 5")
            settings.write_text(json.dumps({"model": "sonnet"}))
            self.assertEqual(claude_account(root, {"CLAUDE_CONFIG_DIR": temporary})["model"]["name"], "Sonnet")

    def test_a_new_claude_family_is_offered_once_claude_code_names_it(self):
        from clipen.providers.claude import model_choices

        with tempfile.TemporaryDirectory() as temporary:
            claude = Path(temporary) / "claude"
            claude.write_text(
                "#!/bin/sh\ncat <<'HELP'\n"
                "  --effort <level>      Effort level (low, 'turbo')\n"
                "  --model <model>       Model for the session. Use an alias for the latest\n"
                "                        model (e.g. 'saga', 'opus') or a full name\n"
                "                        (e.g. 'claude-opus-9-1').\n"
                "  -n, --name <name>     A name such as 'mine'\nHELP\n",
                encoding="utf-8",
            )
            claude.chmod(0o700)
            names = [one["id"] for one in model_choices(claude, {})]
            self.assertEqual(names, ["sonnet", "opus", "haiku", "saga"])
            # Without Claude Code to ask, the families it has long had are there.
            self.assertEqual(len(model_choices(Path(temporary) / "gone", {})), 3)

    def test_claude_keeps_what_the_last_attempt_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(claude_account(root, {"HOME": "/nonexistent"}), {"model": None, "quota": None})
            record_claude_account(
                root,
                [
                    {"type": "system", "subtype": "init", "model": "claude-sonnet-5-20261001"},
                    {
                        "type": "rate_limit_event",
                        "rate_limit_info": {"status": "allowed", "resetsAt": 1792767600, "rateLimitType": "five_hour"},
                    },
                    {
                        "type": "rate_limit_event",
                        "rate_limit_info": {"status": "rejected", "resetsAt": 1792771200, "rateLimitType": "five_hour"},
                    },
                ],
            )
            with patch("clipen.providers.account.time.time", return_value=1792771199):
                account = claude_account(root, {"HOME": "/nonexistent"})
            self.assertEqual(
                (account["model"]["id"], account["model"]["name"]), ("claude-sonnet-5-20261001", "Sonnet 5")
            )
            self.assertEqual((account["model"]["source"], account["model"]["effort"]), ("default", None))
            self.assertEqual(account["quota"]["source"], "last_run")
            self.assertTrue(account["quota"]["limited"])
            self.assertEqual(account["quota"]["resets_at"], 1792771200)
            self.assertEqual(account["quota"]["windows"], [])
            with patch("clipen.providers.account.time.time", return_value=1792771200):
                expired = claude_account(root, {"HOME": "/nonexistent"})
            self.assertIsNone(expired["quota"])
            self.assertEqual(expired["model"], account["model"])
            (root / "claude-account.json").write_text("{not json")
            self.assertEqual(claude_account(root, {"HOME": "/nonexistent"}), {"model": None, "quota": None})


class PowerStatusTests(unittest.TestCase):
    def test_battery_and_ac_power_are_read_from_pmset(self):
        import subprocess

        from clipen import power

        with patch.object(power.sys, "platform", "darwin"), patch.object(power.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 0, "Now drawing from 'Battery Power'\n -InternalBattery-0\t77%; discharging\n"
            )
            self.assertEqual(power.power_status(), {"on_battery": True, "percent": 77})
            run.return_value = subprocess.CompletedProcess(
                [], 0, "Now drawing from 'AC Power'\n -InternalBattery-0\t100%; charged\n"
            )
            self.assertEqual(power.power_status()["on_battery"], False)
        # Neither a Mac nor Windows: the power source cannot be told.
        with patch.object(power.sys, "platform", "linux"), patch.object(power.os, "name", "posix"):
            self.assertEqual(power.power_status(), {"on_battery": None, "percent": None})


class ModelNameTests(unittest.TestCase):
    def test_version_parts_read_as_one_number_and_dates_drop(self):
        for model, name in [
            ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
            ("claude-sonnet-5-20261001", "Claude Sonnet 5"),
            ("claude-opus-4-1-20250805", "Claude Opus 4.1"),
            ("claude-3-5-sonnet-20241022", "Claude 3.5 Sonnet"),
        ]:
            self.assertEqual(claude_name(model), name)

    @unittest.skipUnless(os.name == "posix", "process groups")
    def test_asking_codex_leaves_nothing_running_when_it_is_a_script_that_starts_the_program(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "server.py").write_text(
                "import json, os, sys\n"
                "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
                "for line in sys.stdin:\n"
                "    message = json.loads(line)\n"
                "    if 'id' in message:\n"
                "        print(json.dumps({'id': message['id'], 'result': {'ok': 1}}), flush=True)\n"
            )
            wrapper = folder / "codex"
            wrapper.write_text(
                f'#!/bin/sh\nexec 3<&0\n"{sys.executable}" "{folder}/server.py" "{folder}/pid" <&3 &\nwait\n'
            )
            wrapper.chmod(0o755)
            self.assertEqual(_rpc(str(wrapper), os.environ, [("model/list", {})], 10), {1: {"ok": 1}})
            pid = int((folder / "pid").read_text())
            for _ in range(50):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return
                time.sleep(0.1)
            os.kill(pid, 9)
            self.fail("the program the script started was left running")


FAKE_CLAUDE = """#!{python}
import json, os, sys
asked = [json.loads(line) for line in [sys.stdin.readline()]]
open(os.environ["SEEN"], "a").write(json.dumps([sys.argv[1:], asked, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" in os.environ]) + chr(10))
limits = json.loads(os.environ["LIMITS"])
if os.environ.get("ONLY_WITHOUT") and "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" in os.environ:
    limits = None
print("not json", flush=True)
print(json.dumps({{"type": "control_response", "response": {{"subtype": "success", "request_id": asked[0]["request_id"], "response": {{
    "subscription_type": "max", "rate_limits_available": True, "rate_limits": limits}}}}}}), flush=True)
"""
LIMITS = {"extra_usage": None, "five_hour": {"utilization": 41.6, "resets_at": "2099-01-01T05:00:00+00:00"}, "seven_day": {"utilization": 100, "resets_at": None}, "seven_day_opus": {"utilization": 3}}


@unittest.skipIf(os.name == "nt", "the stand-in is a script")
class WhatIsLeftTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # A look taken beside may still be writing.
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.claude = self.root / "claude"
        self.claude.write_text(FAKE_CLAUDE.format(python=sys.executable))
        self.claude.chmod(0o755)
        self.environment = {"PATH": os.environ["PATH"], "SEEN": str(self.root / "seen"), "LIMITS": json.dumps(LIMITS), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}

    def seen(self):
        return [json.loads(line) for line in (self.root / "seen").read_text().splitlines()]

    def test_claude_tells_what_is_left_without_being_given_a_message(self):
        from clipen.providers.account import claude_quota

        quota = claude_quota(self.claude, self.environment)
        self.assertEqual((quota["plan"], quota["limited"], quota["source"]), ("max", True, "live"))
        self.assertEqual([(w["kind"], w["used_percent"]) for w in quota["windows"]], [("five_hour", 42), ("weekly", 100), ("weekly", 3)])
        # A week of its own that one model has is told as that model's.
        self.assertEqual([w.get("model") for w in quota["windows"]], [None, None, "opus"])
        self.assertEqual((quota["windows"][0]["resets_at"], quota["windows"][1]["resets_at"]), (4070926800, None))
        [(arguments, asked, _)] = self.seen()
        self.assertEqual([one["type"] for one in asked], ["control_request"])
        self.assertIn("--no-session-persistence", arguments)

    def test_a_figure_keeps_what_it_is_told_and_a_reset_is_not_told_a_minute_early(self):
        from clipen.providers.account import claude_quota, claude_windows

        [one] = claude_windows({"five_hour": {"utilization": 41.6, "resets_at": "2099-01-01T04:59:59.943648+00:00"}})
        self.assertEqual((one["used_percent"], one["exact"], one["resets_at"]), (42, 41.6, 4070926800))
        # Nothing here notes when it was read: that is said, not taken for now.
        self.assertTrue(claude_quota(self.claude, self.environment)["unsure"])
        home = self.root / "home"
        home.mkdir()
        (home / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {"fetchedAtMs": time.time() * 1000}}))
        self.assertNotIn("unsure", claude_quota(self.claude, {**self.environment, "HOME": str(home)}))

    def test_it_is_asked_so_that_it_asks_itself(self):
        """With its other traffic off Claude Code asks nobody and gives what it had, of whatever age."""
        from clipen.providers.account import claude_quota

        self.assertEqual(claude_quota(self.claude, {**self.environment, "ONLY_WITHOUT": "1"})["windows"][0]["used_percent"], 42)
        self.assertEqual([quiet for *_, quiet in self.seen()], [False])

    def test_figures_it_had_from_before_are_said_to_be_from_then(self):
        from clipen.providers.account import claude_quota, claude_why

        def had(minutes):
            (self.root / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {"fetchedAtMs": (time.time() - 60 * minutes) * 1000}}))
            return claude_quota(self.claude, {**self.environment, "HOME": str(self.root)})

        self.assertEqual(had(0)["source"], "live")
        old = had(50)
        self.assertEqual(old["source"], "earlier")
        self.assertAlmostEqual(time.time() - old["observed_at"], 3000, delta=20)
        self.assertIn("50 minutes ago", claude_why())

    def test_figures_of_a_window_that_began_after_its_note_are_new(self):
        """Its note of 17 hours ago cannot be of a window of five hours that is still open."""
        from clipen.providers.account import claude_quota

        (self.root / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {"fetchedAtMs": (time.time() - 17 * 3600) * 1000}}))
        soon = {"five_hour": {"utilization": 65, "resets_at": int(time.time()) + 3600}, "seven_day": {"utilization": 62, "resets_at": None}}
        quota = claude_quota(self.claude, {**self.environment, "HOME": str(self.root), "LIMITS": json.dumps(soon)})
        self.assertEqual((quota["source"], "observed_at" in quota), ("live", False))

    def test_claude_code_is_let_end_by_itself(self):
        """It notes when it read the figures as it ends."""
        from clipen.providers.account import claude_quota

        (self.root / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {"fetchedAtMs": (time.time() - 17 * 3600) * 1000}}))
        noting = f"""
import atexit, json, time
def note():
    time.sleep(0.2)
    open({str(self.root / ".claude.json")!r}, "w").write(json.dumps({{"cachedUsageUtilization": {{"fetchedAtMs": time.time() * 1000}}}}))
atexit.register(note)
"""
        lines = self.claude.read_text().split("\n", 1)
        self.claude.write_text(lines[0] + "\n" + noting + lines[1])
        quota = claude_quota(self.claude, {**self.environment, "HOME": str(self.root)})
        self.assertEqual(quota["source"], "live")
        self.assertAlmostEqual(quota["observed_at"], time.time(), delta=5)

    def test_what_claude_says_while_it_works_is_kept(self):
        from clipen.providers.account import claude_account, claude_told, record_claude_account

        then = int(time.time()) + 3600
        self.assertEqual(claude_told({"rateLimitType": "five_hour", "utilization": 0.65, "resetsAt": then}), [{"kind": "five_hour", "minutes": 300, "used_percent": 65, "resets_at": then}])
        said = {"status": "allowed", "rateLimitType": "five_hour", "resetsAt": then, "unifiedWindows": {"five_hour": {"utilization": 0.65, "resetsAt": then}, "seven_day": {"utilization": 0.62, "resetsAt": then}}}
        record_claude_account(self.root, [{"type": "rate_limit_event", "rate_limit_info": said}])
        quota = claude_account(self.root, self.environment, binary=None)["quota"]
        self.assertEqual((quota["source"], [w["used_percent"] for w in quota["windows"]]), ("live", [65, 62]))
        # Its program tells it itself: that counts.
        self.assertEqual(claude_account(self.root, self.environment, binary=self.claude)["quota"]["windows"][0]["used_percent"], 42)

    def test_no_plan_or_no_program_is_nothing_known(self):
        from clipen.providers.account import claude_quota

        self.assertIsNone(claude_quota(self.claude, {**self.environment, "LIMITS": "null"}))
        self.assertIsNone(claude_quota(self.root / "gone", self.environment))
        from clipen.providers.account import claude_why

        self.assertEqual(claude_why(), "it gave no answer")

    def account(self, answers, ttl=0.0):
        from clipen.controller import server

        asked = []

        def lookup(*_, **__):
            asked.append(1)
            answer = answers[min(len(asked), len(answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return {"model": {"id": "a"}, "quota": answer}

        # Only the figures: the program of whoever runs these tests is not asked anything.
        for name, value in (("account.claude_account", lookup), ("account.claude_models", lambda *_, **__: []), ("claude.effort_choices", lambda *_, **__: []), ("whose.of_claude", lambda _: self.signed_in)):
            patcher = patch("clipen.providers." + name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return server.provider_account("claude", self.root, ttl=ttl), asked

    signed_in = None

    def test_another_account_is_not_told_what_was_read_of_the_one_before(self):
        from clipen.editing.auto_resume import AutoResume
        from clipen.providers.account import record_claude_account

        now = int(time.time())
        live = lambda used: {"source": "live", "plan": "max", "limited": used >= 100, "windows": [{"kind": "five_hour", "used_percent": used, "resets_at": now + 9000}]}
        # Used up; then nothing can be read of the second account; then it can.
        account, asked = self.account([live(100), None, None, live(4), live(100)], ttl=0.0)
        (self.root / "claude").write_text("#!/bin/sh\n")
        (self.root / "claude").chmod(0o755)
        with patch.dict(os.environ, {"PATH": f"{self.root}:{os.environ['PATH']}"}):
            self.signed_in = "one@example.com"
            self.assertTrue(account()["quota"]["limited"])
            first = account.whose()
            record_claude_account(self.root, [{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": now + 9000}}])
            self.signed_in = "two@example.com"
            told = account()
            # Neither the figures that were seen nor what Claude said while it worked for the other one.
            self.assertIsNone(told["quota"])
            self.assertFalse((self.root / "claude-account.json").exists())
            self.assertNotIn("whose", told)
            self.assertNotEqual(account.whose(), first)
            self.assertEqual(account()["quota"]["windows"][0]["used_percent"], 4)
            kept = "".join(p.read_text() for p in self.root.glob("*.json"))
            self.assertNotIn("example.com", kept)
            # Signed in to the first again, it is known as the same.
            self.signed_in = "one@example.com"
            self.assertTrue(account()["quota"]["limited"])
            self.assertEqual(account.whose(), first)
            # A program that does not tell who it is changes nothing.
            self.signed_in = None
            account()
            self.assertEqual(account.whose(), first)

    def test_the_page_has_the_last_figure_at_once_and_the_new_one_after_it(self):
        window = lambda used: {"source": "live", "plan": "max", "limited": False, "windows": [{"kind": "five_hour", "minutes": 300, "used_percent": used, "resets_at": int(time.time()) + 900}]}
        account, asked = self.account([window(10), window(20)])
        self.assertEqual(account.now()["quota"]["windows"][0]["used_percent"], 10)  # Nothing was ever seen: it waits this once.
        first = account.now()
        self.assertEqual((first["quota"]["windows"][0]["used_percent"], first["refreshing"]), (10, True))
        until = time.monotonic() + 5
        while len(asked) < 2 and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(account()["quota"]["windows"][0]["used_percent"], 20)

    def test_a_figure_that_cannot_be_read_again_is_said_to_be_an_earlier_one(self):
        now = int(time.time())
        live = {"source": "live", "plan": "max", "limited": False, "windows": [{"kind": "five_hour", "used_percent": 10, "resets_at": now - 5}, {"kind": "weekly", "used_percent": 7, "resets_at": now + 900}]}
        account, _ = self.account([live, None])
        account()
        quota = account()["quota"]
        self.assertEqual((quota["source"], [w["kind"] for w in quota["windows"]]), ("earlier", ["weekly"]))
        self.assertGreaterEqual(quota["observed_at"], now)
        from clipen.controller import server

        again = server.provider_account("claude", self.root, ttl=60.0).now()  # Clipen was started again.
        self.assertEqual((again["quota"]["windows"][0]["used_percent"], again["refreshing"]), (7, True))

    def test_a_window_that_is_over_is_read_again_at_once_and_its_figure_is_not_told_for_the_new_one(self):
        now = time.time()
        window = lambda used, resets: {"source": "live", "plan": "max", "limited": False, "windows": [{"kind": "five_hour", "used_percent": used, "resets_at": int(resets)}, {"kind": "weekly", "used_percent": 7, "resets_at": int(now) + 9000}]}
        account, asked = self.account([window(90, now + 60), window(90, now + 60), window(2, now + 18000)], ttl=60.0)
        kinds = lambda: [(w["kind"], w["used_percent"]) for w in account()["quota"]["windows"]]
        self.assertEqual(kinds(), [("five_hour", 90), ("weekly", 7)])
        account()
        self.assertEqual(len(asked), 1)
        with patch("clipen.controller.server.time.time", lambda: now + 61):
            # Its program still tells the window that is over.
            self.assertEqual(kinds(), [("weekly", 7)])
        with patch("clipen.controller.server.time.monotonic", lambda: time.perf_counter() + 1e6):
            self.assertEqual(kinds(), [("five_hour", 2), ("weekly", 7)])

    def test_the_figures_of_somebody_who_signed_out_are_forgotten(self):
        from clipen.controller import server

        live = lambda used: {"source": "live", "plan": "max", "limited": False, "windows": [{"kind": "five_hour", "used_percent": used, "resets_at": None}]}
        account, asked = self.account([live(90), live(3)], ttl=60.0)
        account()
        self.assertTrue((self.root / "account-claude.json").is_file())
        self.addCleanup(server._SIGNED_OUT.clear)
        with patch.object(server, "probe_claude", lambda _: server.ProviderStatus("Claude", server.ProviderState.LOGIN_REQUIRED, "x", "claude")):
            server._probe("claude", self.root)
        self.assertFalse((self.root / "account-claude.json").exists())
        self.assertEqual(account.now()["quota"]["windows"][0]["used_percent"], 3)


if __name__ == "__main__":
    unittest.main()
