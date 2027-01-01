import asyncio
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch

from clipen import cli
from clipen.provider_registry import PROVIDERS, get_provider
from clipen.providers.claude import REQUIRED_FLAGS, ClaudeCliAdapter


class ProviderRegistryTests(unittest.TestCase):
    def test_codex_and_claude_are_the_providers(self):
        self.assertEqual(tuple(PROVIDERS), ("codex", "claude", "antigravity"))
        with self.assertRaises(ValueError):
            get_provider("local")
        from clipen.provider_registry import exec_adapter_factory
        from clipen.providers.claude import ClaudeExecAdapter
        from clipen.providers.codex import CodexExecAdapter

        self.assertIs(exec_adapter_factory("codex"), CodexExecAdapter)
        self.assertIs(exec_adapter_factory("claude"), ClaudeExecAdapter)

    def test_cli_routes_each_provider_to_its_own_probe(self):
        calls = []
        workspace = SimpleNamespace(
            root=Path("/w"), projects_root=Path("/w/.clipen/projects"), workspace_id="wsp_" + "1" * 32
        )
        with (
            mock.patch("clipen.cli._repo_root", return_value=Path("/repo")),
            mock.patch("clipen.cli._data_root", return_value=Path(tempfile.mkdtemp())),
            mock.patch("clipen.cli.prepare_workspace", return_value=workspace),
            mock.patch("clipen.cli.inspect_workspace_projects", return_value=SimpleNamespace(project_count=0, left_alone=())),
            mock.patch("clipen.cli.probe_codex", side_effect=lambda path: calls.append("codex")),
            mock.patch("clipen.cli.probe_claude", side_effect=lambda path: calls.append("claude")),
            mock.patch("clipen.cli.run_server", return_value=0),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(["claude"]), 0)
            self.assertEqual(cli.main(["codex"]), 0)
            self.assertEqual(cli.main(["local"]), 2)
            self.assertEqual(cli.main(["gemini"]), 2)
            self.assertEqual(cli.main([]), 2)
        self.assertEqual(calls, ["claude", "codex"])


class ClaudeProbeTests(unittest.TestCase):
    def fake_cli(self, root, *, logged_in=True, flags=REQUIRED_FLAGS):
        script = root / "claude"
        help_text = " ".join(flags)
        script.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            "  --version) echo '9.9.9 (Claude Code)';;\n"
            f"  --help) echo '{help_text}';;\n"
            f"  auth) echo '{{\"loggedIn\": {str(logged_in).lower()}}}';;\n"
            "esac\n"
        )
        script.chmod(0o700)
        return script

    def test_probe_reads_version_flags_and_login_without_a_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = {"PATH": "/usr/bin:/bin", "HOME": str(root)}
            ready = ClaudeCliAdapter(self.fake_cli(root), env).probe()
            self.assertEqual(ready.version, "9.9.9 (Claude Code)")
            self.assertTrue(ready.authenticated and ready.supports_bounded_attempts)
            logged_out = ClaudeCliAdapter(self.fake_cli(root, logged_in=False), env).probe()
            self.assertFalse(logged_out.authenticated)
            old = ClaudeCliAdapter(self.fake_cli(root, flags=REQUIRED_FLAGS[:-1]), env).probe()
            self.assertEqual(old.missing_flags, ("--setting-sources",))

    def test_controller_status_maps_probe_states(self):
        from clipen.controller.app import ProviderState
        from clipen.controller.server import probe_claude
        from clipen.providers.claude import ClaudeProbeResult

        with patch("clipen.controller.server.ClaudeCliAdapter") as adapter:
            adapter.return_value.probe.return_value = ClaudeProbeResult("1", True, ())
            ready = probe_claude(Path("."))
            adapter.return_value.probe.return_value = ClaudeProbeResult("1", False, ())
            login = probe_claude(Path("."))
        self.assertEqual((ready.state, ready.provider_id), (ProviderState.READY, "claude"))
        self.assertIs(login.state, ProviderState.LOGIN_REQUIRED)


class ProviderSelectionTests(unittest.TestCase):
    def test_coordinator_records_selected_provider_and_never_runs_another_providers_job(self):
        import test_skill_production as fixtures

        from clipen.editing import EditAgentCoordinator

        f = fixtures.SkillProductionTests()
        f.setUp()
        try:
            launched = []

            class Fake:
                def __init__(self, *args, **kwargs):
                    pass

                def execute(self, *args, **kwargs):
                    launched.append(args)

            coordinator = EditAgentCoordinator(
                f.repository, f.root, films=lambda provider: Fake(), provider_id="claude"
            )
            self.assertIn("Claude", str(coordinator.provider.display_name))
            key = (f.project.project_id, f.run.run_id)  # created by the fixture for Codex
            coordinator._cancel[key] = threading.Event()
            coordinator._queue.put(key)
            coordinator._queue.put(None)
            coordinator._loop()
            self.assertEqual(launched, [])
            run = f.repository.get(*key)
            self.assertEqual((run.state, run.error_code), ("failed", "provider_mismatch"))
            # Nothing ran, so the draft still continues with the AI that began it.
            self.assertEqual(f.repository.resume_stopped(*key).state, "queued")
            with self.assertRaises(ValueError):
                EditAgentCoordinator(f.repository, f.root, provider_id="gemini")
        finally:
            f.tearDown()

    def test_status_names_the_selected_provider(self):
        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app

        with tempfile.TemporaryDirectory() as temporary:
            static = Path(temporary)
            (static / "index.html").write_text("Clipen")
            app = create_app(
                ControllerConfig(static),
                ProviderStatus("Claude", ProviderState.READY, "ready", "claude"),
                LocalSessionAuthority(),
            )

            def request(method, path, headers=None):
                return asyncio.run(request_app(app, method, path, headers=headers, body=b""))

            _, headers, _ = request(
                "POST",
                "/api/session/connect",
                headers={"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"},
            )
            cookie = headers["set-cookie"].split(";", 1)[0]
            _, _, body = request("GET", "/api/status", headers={"cookie": cookie})
            self.assertEqual(json.loads(body)["provider"]["id"], "claude")
            self.assertEqual(json.loads(body)["provider"]["name"], "Claude")


if __name__ == "__main__":
    unittest.main()
