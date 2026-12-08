"""Tests for the Antigravity CLI (`agy`) provider adapter, editing runner, and live quota."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen.controller.app import ProviderState
from clipen.controller.server import probe_antigravity
from clipen.editing import EditAgentRepository
from clipen.projects import ProjectRepository
from clipen.provider_registry import PROVIDERS, editing_agent_factory, exec_adapter_factory, get_provider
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
from clipen.providers.antigravity_editing import AntigravityEditingAgent
from clipen.providers.codex import CodexAttempt
from clipen.providers.drafting import AntigravityReader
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
        self.assertIs(editing_agent_factory("antigravity"), AntigravityEditingAgent)
        self.assertIs(exec_adapter_factory("antigravity"), AntigravityExecAdapter)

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

        claude = quota_for_model(parsed, "claude-sonnet-5-5-high")
        self.assertTrue(claude["limited"])
        self.assertEqual(claude["windows"][0]["used_percent"], 100)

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

    def test_editing_agent_writes_isolated_mcp_config_and_denies_shell_tools(self) -> None:
        binary = _fake_agy(self.root)
        projects_root = self.root / "projects"
        attempts = self.root / "attempts"
        projects_root.mkdir()
        attempts.mkdir()
        projects = ProjectRepository(projects_root)
        repo = EditAgentRepository(projects)
        agent = AntigravityEditingAgent(
            projects_root, attempts, repo, binary=binary, environment={**os.environ, "HOME": str(self.root)}
        )
        workspace = attempts / "agent-123"
        workspace.mkdir()
        cmd = agent.command("prj_test", "editrun_test", workspace, workspace / "final.txt")
        self.assertEqual(cmd[0], str(binary.resolve()))
        self.assertTrue(any(part.startswith("--print=") for part in cmd))
        mcp_file = workspace / ".agents" / "mcp_config.json"
        self.assertTrue(mcp_file.is_file())
        mcp_data = json.loads(mcp_file.read_text(encoding="utf-8"))
        self.assertIn("clipen", mcp_data["mcpServers"])
        settings = json.loads(cmd[cmd.index("--settings") + 1])
        self.assertIn("mcp(clipen/*)", settings["permissions"]["allow"])
        self.assertIn("run_command(*)", settings["permissions"]["deny"])
        self.assertIn("write_to_file(*)", settings["permissions"]["deny"])

    def test_drafting_reader_and_error_classification(self) -> None:
        reader = AntigravityReader("clipen")
        reader.feed(
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 4,
                    "state": "ACTIVE",
                    "step_type": "tool",
                    "tool_name": "call_mcp_tool",
                    "tool_info": {
                        "parameters": {
                            "ServerName": "clipen",
                            "ToolName": "add_custom_component",
                            "Arguments": {"element_id": "title-1", "html": "<h1>Hi</h1>"},
                        }
                    },
                },
            }
        )
        current = reader.current()
        self.assertEqual(current["tool"], "add_custom_component")
        self.assertFalse(current["done"])
        self.assertIn("<h1>Hi</h1>", current["arguments"])

        usage = stream_usage(
            [{"event": "result", "result": {"status": "SUCCESS", "usage": {"input_tokens": 10, "cache_read_tokens": 40, "output_tokens": 7, "thinking_tokens": 3}}}]
        )
        self.assertEqual((usage.input_tokens, usage.cached_input_tokens, usage.output_tokens), (50, 40, 10))
        with self.assertRaises(ProviderUsageLimitError):
            raise_for_failed_result([{"event": "result", "result": {"status": "ERROR", "error": "quota limit reached"}}])
        with self.assertRaises(ProviderAuthenticationError):
            raise_for_failed_result([{"event": "result", "result": {"status": "ERROR", "error": "not logged in"}}])
