"""Tests for the Antigravity CLI (`agy`) provider adapter and live quota."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from clipen.controller.app import ProviderState
from clipen.controller.server import probe_antigravity
from clipen.provider_registry import PROVIDERS, exec_adapter_factory, get_provider
from clipen.providers.account import antigravity_account
from clipen.providers.antigravity import (
    REQUIRED_FLAGS,
    AntigravityCliAdapter,
    AntigravityExecAdapter,
    parse_models_output,
    parse_usage_json,
    quota_for_model,
    raise_for_failed_result,
    stream_usage,
)
from clipen.providers.codex import CodexAttempt
from clipen.providers.errors import ProviderAuthenticationError, ProviderUsageLimitError

_SAMPLE_USAGE = {
    "conversation_id": "",
    "status": "SUCCESS",
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {
                            "id": "gemini-weekly",
                            "window": "weekly",
                            "remaining_fraction": 0.89,
                            "reset_time": "2026-12-14T17:55:40Z",
                        },
                        {
                            "id": "gemini-5h",
                            "window": "5h",
                            "remaining_fraction": 0.70,
                            "reset_time": "2026-12-08T05:48:46Z",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "buckets": [
                        {
                            "id": "3p-weekly",
                            "window": "weekly",
                            "remaining_fraction": 1.0,
                            "reset_time": "1970-01-01T00:00:00Z",
                        },
                        {
                            "id": "3p-5h",
                            "window": "5h",
                            "remaining_fraction": 0.0,
                            "reset_time": "2026-12-08T08:00:00Z",
                        },
                    ],
                },
            ]
        },
    },
}


def _fake_agy(directory: Path, *, logged_in: bool = True, missing_flag: str | None = None) -> Path:
    script = directory / "agy"
    flags = " ".join(flag for flag in REQUIRED_FLAGS if flag != missing_flag)
    usage_out = json.dumps(_SAMPLE_USAGE) if logged_in else '{"status":"ERROR","error":"not logged in"}'
    usage_rc = 0 if logged_in else 1
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('1.5.25')\n"
        "elif args == ['--help']:\n"
        f"    print({flags!r})\n"
        "elif args == ['models']:\n"
        "    print('\\r⠋ Fetching available models...\\rgemini-4-neon-high  Gemini 4 Neon (High)')\n"
        "    print('claude-sonnet-5-5-high  Claude Sonnet 5.5 (High)')\n"
        "elif args == ['usage', '--json']:\n"
        f"    print({usage_out!r})\n"
        f"    sys.exit({usage_rc})\n"
        "else:\n"
        "    print(json.dumps({'event':'init','init':{'model':'gemini-4-neon-high'}}))\n"
        "    print(json.dumps({'event':'result','result':{'status':'SUCCESS','structured_output':{'ok':True},"
        "'response':'{\"ok\":true}','usage':{'input_tokens':100,'cache_read_tokens':200,'output_tokens':20,'thinking_tokens':5}}}))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


class AntigravityProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_registry_resolves_antigravity_factories(self) -> None:
        self.assertIn("antigravity", PROVIDERS)
        descriptor = get_provider("antigravity")
        self.assertEqual(descriptor.display_name, "Antigravity")
        self.assertIs(exec_adapter_factory("antigravity"), AntigravityExecAdapter)

    def test_a_small_question_goes_to_the_same_model_thinking_less(self) -> None:
        agy = _fake_agy(self.root)
        text = agy.read_text(encoding="utf-8").replace(
            "Gemini 4 Neon (High)')", "Gemini 4 Neon (High)\\ngemini-4-neon-medium  Gemini 4 Neon (Medium)')"
        )
        agy.write_text(text, encoding="utf-8")
        attempts = self.root / "attempts"
        attempts.mkdir(mode=0o700)
        adapter = AntigravityExecAdapter(attempts, agy, {"HOME": str(self.root), "PATH": os.environ.get("PATH", "")})
        asked = lambda **kind: SimpleNamespace(**{"web_search": False, "light": False, **kind})  # noqa: E731
        with patch("clipen.providers.antigravity.selected_model", return_value="gemini-4-neon-high"):
            self.assertEqual(adapter._model(asked()), ("--model", "gemini-4-neon-high"))
            self.assertEqual(adapter._model(asked(light=True)), ("--model", "gemini-4-neon-medium"))
        # Where there is no such one, it stays with what the person chose.
        with patch("clipen.providers.antigravity.selected_model", return_value="claude-sonnet-5-5-high"):
            self.assertEqual(adapter._model(asked(light=True)), ("--model", "claude-sonnet-5-5-high"))

    def test_parse_models_and_usage_quota_per_model_group(self) -> None:
        models = parse_models_output(
            "\r⠋ Fetching available models...\rgemini-4-neon-high\tGemini 4 Neon (High)\n"
            "claude-sonnet-5-5-high  Claude Sonnet 5.5 (High)\n"
        )
        self.assertEqual(
            models,
            [
                {"id": "gemini-4-neon-high", "name": "Gemini 4 Neon (High)"},
                {"id": "claude-sonnet-5-5-high", "name": "Claude Sonnet 5.5 (High)"},
            ],
        )
        parsed = parse_usage_json(json.dumps(_SAMPLE_USAGE))
        gemini = quota_for_model(parsed, "gemini-4-neon-high")
        self.assertEqual(gemini["source"], "live")
        self.assertFalse(gemini["limited"])
        self.assertEqual([w["kind"] for w in gemini["windows"]], ["five_hour", "weekly"])
        self.assertEqual([w["used_percent"] for w in gemini["windows"]], [30, 11])

        # A maker that came later is found by the group that names it; until then it counts as not Google's own.
        later = {
            "groups": [
                *parsed["groups"],
                {"name": "Saga Models", "buckets": [{"window": "5h", "remaining_fraction": 0.4}]},
            ]
        }
        self.assertEqual(quota_for_model(later, "saga-7-high")["windows"][0]["used_percent"], 60)
        self.assertTrue(quota_for_model(parsed, "saga-7-high")["limited"])
        # Which one an unknown model draws on is not guessed, unless there is but one.
        self.assertIsNone(quota_for_model(parsed, None))
        self.assertEqual(quota_for_model({"groups": parsed["groups"][:1]}, None), gemini)
        self.assertEqual([w["resets_at"] for w in quota_for_model(parsed, "claude-sonnet-5-5-high")["windows"]], [1796716800, None])

        claude = quota_for_model(parsed, "claude-sonnet-5-5-high")
        self.assertTrue(claude["limited"])
        self.assertEqual(claude["windows"][0]["used_percent"], 100)

    def test_the_limit_a_group_shares_counts_where_one_model_has_its_own_beside_it(self) -> None:
        bucket = lambda id_, left, window="5h": {"id": id_, "window": window, "remaining_fraction": left, "reset_time": "2026-12-08T05:48:46Z"}
        told = lambda *buckets: quota_for_model({"groups": [{"name": "Gemini Models", "buckets": list(buckets)}]}, "gemini-4-neon-high")
        for order in ((0, 1, 2), (1, 0, 2), (2, 1, 0)):
            buckets = [bucket("gemini-5h", 0.7015), bucket("gemini-4-pro-image-5h", 0.0), bucket("gemini-weekly", 0.9, "weekly")]
            quota = told(*(buckets[n] for n in order))
            self.assertEqual([(w["kind"], w["used_percent"], w.get("exact")) for w in quota["windows"]], [("five_hour", 30, 29.85), ("weekly", 10, None)])
            self.assertFalse(quota["limited"])
        self.assertEqual(told(bucket("a", 0.8), bucket("b", 0.2))["windows"][0]["used_percent"], 80)
        # One that is not told is not taken for used up.
        self.assertIsNone(told({"id": "gemini-5h", "window": "5h", "reset_time": "2026-12-08T05:48:46Z"}))

    def test_probe_and_account_with_fake_binary(self) -> None:
        binary = _fake_agy(self.root)
        env = {**os.environ, "HOME": str(self.root)}
        cli = AntigravityCliAdapter(binary, env)
        probe = cli.probe()
        self.assertEqual(probe.version, "1.5.25")
        self.assertTrue(probe.available)

        account = antigravity_account(binary, env, model_override="claude-sonnet-5-5-high", include_models=True)
        self.assertEqual(account["model"]["id"], "claude-sonnet-5-5-high")
        self.assertEqual(account["model"]["name"], "Claude Sonnet 5.5 (High)")
        self.assertTrue(account["quota"]["limited"])
        self.assertEqual(len(account["models"]), 2)

        unauthed = _fake_agy(self.root / "u" if (self.root / "u").mkdir() or True else self.root, logged_in=False)
        with patch("clipen.controller.server.AntigravityCliAdapter", return_value=AntigravityCliAdapter(unauthed, env)):
            status = probe_antigravity(self.root)
        self.assertEqual(status.state, ProviderState.LOGIN_REQUIRED)

        old = _fake_agy(self.root / "o" if (self.root / "o").mkdir() or True else self.root, missing_flag="--settings")
        with patch("clipen.controller.server.AntigravityCliAdapter", return_value=AntigravityCliAdapter(old, env)):
            status = probe_antigravity(self.root)
        self.assertEqual(status.state, ProviderState.UNSUPPORTED)

    def test_exec_adapter_validates_structured_output_and_usage(self) -> None:
        binary = _fake_agy(self.root)
        attempts = self.root / "attempts"
        attempts.mkdir()
        workspace = attempts / "a1"
        workspace.mkdir()
        schema = workspace / "schema.json"
        schema.write_text(json.dumps({"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}))
        adapter = AntigravityExecAdapter(attempts, binary=binary, environment={**os.environ, "HOME": str(self.root)})
        attempt = CodexAttempt(
            attempt_id="a1",
            workspace=workspace,
            prompt="Say ok",
            output_schema=schema,
        )
        result = adapter.execute(attempt)
        self.assertEqual(result.payload, {"ok": True})
        self.assertEqual(result.usage.input_tokens, 300)
        self.assertEqual(result.usage.cached_input_tokens, 200)
        self.assertEqual(result.usage.output_tokens, 25)

    def test_it_reads_in_the_folder_it_works_in_and_nowhere_else(self) -> None:
        """Its mode `auto`, which it goes by unless told, opens any file without asking (antigravity.google/docs/cli/modes)."""
        from clipen.providers import CodexAttempt

        attempts = self.root / "attempts"
        workspace = attempts / "one"
        workspace.mkdir(parents=True)
        (workspace / "schema.json").write_text('{"type":"object"}')
        environment = {**os.environ, "HOME": str(self.root)}
        adapter = AntigravityExecAdapter(attempts, binary=_fake_agy(self.root), environment=environment)
        for more in ({}, {"web_search": True}, {"server": ("python", "-m", "x")}):
            command = adapter.command(CodexAttempt("a", workspace, workspace / "schema.json", "x", **more), workspace / "out.json")
            settings = json.loads(command[command.index("--settings") + 1])
            self.assertEqual((settings["agentMode"], settings["allowNonWorkspaceAccess"], settings["toolPermission"]), ("", False, "request-review"))
            self.assertEqual([r for r in settings["permissions"]["allow"] if r.startswith("read_file")], [f"read_file({workspace.resolve()})"])
            self.assertNotIn("--dangerously-skip-permissions", command)
            self.assertFalse(any(part.startswith("--mode") or part == "--add-dir" for part in command))

    def test_a_search_run_may_search_and_nothing_else(self) -> None:
        from clipen.providers import CodexAttempt

        attempts = self.root / "attempts"
        workspace = attempts / "music"
        workspace.mkdir(parents=True)
        (workspace / "schema.json").write_text('{"type":"object"}')
        adapter = AntigravityExecAdapter(
            attempts, binary=_fake_agy(self.root), environment={**os.environ, "HOME": str(self.root)}
        )
        for searching in (True, False):
            attempt = CodexAttempt("a", workspace, workspace / "schema.json", "找歌", web_search=searching)
            command = adapter.command(attempt, workspace / "out.json")
            denied = json.loads(command[command.index("--settings") + 1])["permissions"]["deny"]
            self.assertEqual("search_web(*)" in denied, not searching)
            for tool in ("read_url_content(*)", "run_command(*)", "write_to_file(*)", "browser_subagent(*)"):
                self.assertIn(tool, denied)

    def test_usage_and_error_classification(self) -> None:
        usage = stream_usage(
            [
                {
                    "event": "result",
                    "result": {
                        "status": "SUCCESS",
                        "usage": {
                            "input_tokens": 10,
                            "cache_read_tokens": 40,
                            "output_tokens": 7,
                            "thinking_tokens": 3,
                        },
                    },
                }
            ]
        )
        self.assertEqual((usage.input_tokens, usage.cached_input_tokens, usage.output_tokens), (50, 40, 10))
        with self.assertRaises(ProviderUsageLimitError):
            raise_for_failed_result(
                [{"event": "result", "result": {"status": "ERROR", "error": "quota limit reached"}}]
            )
        with self.assertRaises(ProviderAuthenticationError):
            raise_for_failed_result([{"event": "result", "result": {"status": "ERROR", "error": "not logged in"}}])
