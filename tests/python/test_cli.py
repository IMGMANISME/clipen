import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen import cli
from clipen.workspace import WorkspaceInspection, WorkspacePaths


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        # No asking npm for a newer version from tests.
        patch = mock.patch.object(cli, "start_update_check", return_value=lambda wait=2.0: None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_probes_the_provider_before_starting_the_server(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "data"
            provider = mock.sentinel.provider
            calls: list[str] = []
            workspace_root = root / "workspace"
            workspace_root.mkdir()
            managed = workspace_root / ".clipen"
            projects = managed / "projects"
            projects.mkdir(parents=True)
            workspace = WorkspacePaths(
                workspace_root,
                managed,
                projects,
                managed / "workspace.json",
                "wsp_" + "1" * 32,
                False,
            )

            def probe(path: Path):
                calls.append("probe")
                self.assertEqual(path, data / "provider-attempts")
                return provider

            def run(paths, received_provider, authority):
                calls.append("run")
                self.assertEqual(received_provider, provider)
                self.assertEqual(paths.projects_root, projects)
                self.assertEqual(
                    paths.instance_root,
                    data / "workspace-instances" / ("wsp_" + "1" * 32),
                )
                return 0

            with (
                mock.patch("clipen.cli._repo_root", return_value=root),
                mock.patch("clipen.cli._data_root", return_value=data),
                mock.patch("clipen.cli.prepare_workspace", return_value=workspace),
                mock.patch(
                    "clipen.cli.inspect_workspace_projects",
                    return_value=WorkspaceInspection(1),
                ) as inspect,
                mock.patch("clipen.cli.probe_codex", side_effect=probe),
                mock.patch("clipen.cli.run_server", side_effect=run),
            ):
                self.assertEqual(cli.main(["codex"]), 0)

            self.assertEqual(calls, ["probe", "run"])
            inspect.assert_called_once_with(workspace)

    def test_invalid_workspace_project_stops_before_provider_probe(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            managed = root / ".clipen"
            projects = managed / "projects"
            projects.mkdir(parents=True)
            workspace = WorkspacePaths(
                root,
                managed,
                projects,
                managed / "workspace.json",
                "wsp_" + "4" * 32,
                False,
            )
            with (
                mock.patch("clipen.cli._repo_root", return_value=root),
                mock.patch("clipen.cli._data_root", return_value=root / "data"),
                mock.patch("clipen.cli.prepare_workspace", return_value=workspace),
                mock.patch(
                    "clipen.cli.inspect_workspace_projects",
                    side_effect=cli.WorkspaceError("作品損壞"),
                ),
                mock.patch("clipen.cli.probe_codex") as probe,
                mock.patch("clipen.cli.run_server") as run,
            ):
                self.assertEqual(cli.main(["codex"]), 1)

            probe.assert_not_called()
            run.assert_not_called()


class DetachTests(unittest.TestCase):
    """`clipen <provider> --detach` and `clipen stop`: Clipen run for a person by their AI, with no terminal."""

    def setUp(self) -> None:
        patch = mock.patch.object(cli, "start_update_check", return_value=lambda wait=2.0: None)
        patch.start()
        self.addCleanup(patch.stop)
        language = mock.patch.dict("os.environ", {"CLIPEN_LANG": "zh-TW"})
        language.start()
        self.addCleanup(language.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data"
        folder = self.root / "footage"
        managed = folder / ".clipen"
        (managed / "projects").mkdir(parents=True)
        self.workspace = WorkspacePaths(
            folder, managed, managed / "projects", managed / "workspace.json", "wsp_" + "7" * 32, False
        )
        self.log = self.data / "logs" / f"clipen-{self.workspace.workspace_id}.log"

    def detach(self, child, provider="claude"):
        output, errors = io.StringIO(), io.StringIO()
        with (
            mock.patch("clipen.cli._repo_root", return_value=self.root),
            mock.patch("clipen.cli._data_root", return_value=self.data),
            mock.patch("clipen.cli.prepare_workspace", return_value=self.workspace),
            mock.patch("clipen.cli.subprocess.Popen", side_effect=child) as popen,
            mock.patch("clipen.cli.time.sleep"),
            mock.patch("clipen.cli.probe_claude") as probe,
            mock.patch("sys.stdout", output),
            mock.patch("sys.stderr", errors),
        ):
            status = cli.main([provider, "--detach"])
        probe.assert_not_called()  # The background Clipen connects to the AI, not this one.
        return status, output.getvalue(), errors.getvalue(), popen

    def test_detach_starts_clipen_on_its_own_and_returns_once_it_is_ready(self) -> None:
        def child(command, **options):
            os.write(
                options["stdout"],
                b"Clipen started\nCLIPEN_READY url=http://localhost:4207 provider=claude state=ready\n",
            )
            return mock.Mock(poll=mock.Mock(return_value=None))

        with mock.patch.object(cli.places, "WINDOWS", False):
            status, output, _, popen = self.detach(child)
        self.assertEqual(status, 0)
        self.assertEqual(popen.call_args.args[0], [sys.executable, "-m", "clipen.cli", "claude"])
        options = popen.call_args.kwargs
        self.assertTrue(options["start_new_session"])
        self.assertIs(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(options["env"]["CLIPEN_DETACHED"], "1")
        self.assertEqual(options["env"]["CLIPEN_REPO_ROOT"], str(self.root))
        self.assertIn("CLIPEN_READY url=http://localhost:4207 provider=claude state=ready", output)
        self.assertIn("clipen stop", output)
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)

    def test_on_windows_detach_starts_clipen_without_a_window_outside_this_terminal(self) -> None:
        calls = []

        def child(command, **options):
            calls.append(options)
            # The first try leaves the terminal's job; a job that forbids that refuses it.
            if len(calls) == 1:
                raise PermissionError("access denied")
            os.write(options["stdout"], b"CLIPEN_READY url=http://localhost:4207 provider=claude state=ready\n")
            return mock.Mock(poll=mock.Mock(return_value=None))

        with mock.patch.object(cli.places, "WINDOWS", True):
            status, output, _, popen = self.detach(child)
        self.assertEqual(status, 0)
        self.assertEqual(popen.call_args.args[0], [sys.executable, "-X", "utf8", "-m", "clipen.cli", "claude"])
        group, no_window, breakaway = 0x200, 0x08000000, 0x01000000
        self.assertEqual(calls[0]["creationflags"], group | no_window | breakaway)
        self.assertEqual(calls[1]["creationflags"], group | no_window)
        self.assertNotIn("start_new_session", calls[1])
        self.assertIn("CLIPEN_READY", output)

    def test_detach_reports_a_clipen_that_could_not_start(self) -> None:
        def child(command, **options):
            os.write(options["stdout"], b"Clipen could not start: no free port\n")
            return mock.Mock(poll=mock.Mock(return_value=1))

        status, output, errors, _ = self.detach(child)
        self.assertEqual(status, 1)
        self.assertNotIn("CLIPEN_READY", output)
        self.assertIn("no free port", errors)
        self.assertIn(str(self.log), errors)

    def test_detach_reuses_the_clipen_already_running_here(self) -> None:
        instance = self.data / "workspace-instances" / self.workspace.workspace_id
        instance.mkdir(parents=True)
        record = instance / ".controller.json"
        record.write_text(
            json.dumps(
                {"schema": 1, "port": 4208, "secret": "s" * 32, "pid": 4321, "provider": "codex", "state": "ready"}
            )
        )
        record.chmod(0o600)
        with mock.patch("clipen.cli.answers", return_value=True):
            status, output, _, popen = self.detach(lambda *a, **k: self.fail("started a second Clipen"))
        self.assertEqual(status, 0)
        popen.assert_not_called()
        self.assertIn("CLIPEN_READY url=http://localhost:4208 provider=codex state=ready", output)

    def test_detach_with_another_ai_says_so_and_keeps_the_running_one(self) -> None:
        instance = self.data / "workspace-instances" / self.workspace.workspace_id
        instance.mkdir(parents=True)
        record = instance / ".controller.json"
        record.write_text(
            json.dumps(
                {"schema": 1, "port": 4208, "secret": "s" * 32, "pid": 4321, "provider": "claude", "state": "ready"}
            )
        )
        record.chmod(0o600)
        with mock.patch("clipen.cli.answers", return_value=True):
            status, output, _, popen = self.detach(
                lambda *a, **k: self.fail("started a second Clipen"), provider="codex"
            )
        self.assertEqual(status, 0)
        popen.assert_not_called()
        self.assertIn("不是你要的 Codex", output)
        self.assertIn("CLIPEN_READY url=http://localhost:4208 provider=claude state=ready requested=codex", output)

    def test_only_detach_may_follow_the_ai(self) -> None:
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(cli.main(["claude", "--now"]), 2)
            self.assertEqual(cli.main(["claude", "--detach", "--detach"]), 2)

    def test_stop_closes_each_running_clipen(self) -> None:
        instance = {"port": 4207, "secret": "s" * 32, "pid": 4321, "folder": str(Path.home() / "footage")}
        output = io.StringIO()
        with (
            mock.patch("clipen.cli._data_root", return_value=self.data),
            mock.patch("clipen.running.running_instances", return_value=[instance]),
            mock.patch("clipen.running.stop", return_value=True) as stop,
            mock.patch("sys.stdout", output),
        ):
            self.assertEqual(cli.main(["stop"]), 0)
        stop.assert_called_once_with(instance)
        self.assertIn("已關閉 Clipen ~/footage", output.getvalue())


if __name__ == "__main__":
    unittest.main()
