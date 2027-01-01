"""The clipen command on Windows: clipen.exe built from pip's launcher, and Clipen's bin folder on the user PATH."""

import io
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path, PureWindowsPath
from unittest import mock

from clipen import bootstrap, places, windows_command

LAUNCHER = b"MZ-launcher-stand-in"


class FakeRegistry:
    """HKEY_CURRENT_USER\\Environment, as winreg sees it."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    REG_SZ = 1
    REG_EXPAND_SZ = 2

    def __init__(self, path=None, kind=2):
        self.values = {} if path is None else {"Path": (path, kind)}

    def OpenKey(self, root, name, *_):
        registry = self

        class Key:
            def __enter__(self):
                return registry

            def __exit__(self, *_):
                return False

        return Key()

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name]

    def SetValueEx(self, key, name, _reserved, kind, value):
        self.values[name] = (value, kind)


def registry(path=None, kind=2):
    fake = FakeRegistry(path, kind)
    return fake, mock.patch.dict(sys.modules, {"winreg": fake})


class CommandFileTests(unittest.TestCase):
    def test_the_command_is_the_launcher_a_python_line_and_a_zip_that_starts_clipen(self) -> None:
        python = Path("C:/Users/Ann Lee/AppData/Local/Clipen/python/python.exe")
        launcher = Path("C:/clipen/app/1.1.12/clipen")
        with mock.patch.object(windows_command, "launcher", return_value=LAUNCHER):
            contents = windows_command.command_bytes(python, launcher)
        self.assertTrue(contents.startswith(LAUNCHER))
        # A path with a space is quoted; the Python starts as the npm launcher starts it.
        self.assertIn(f'#!"{python}" -I -X utf8\n'.encode(), contents)
        with zipfile.ZipFile(io.BytesIO(contents)) as bundle:
            script = bundle.read("__main__.py").decode()
        self.assertIn(windows_command.MARKER, script)
        self.assertIn(repr(str(launcher)), script)

    def test_python_runs_the_command_and_it_starts_clipens_launcher_with_the_arguments(self) -> None:
        """The zip at the end of clipen.exe is what Python runs; here Python runs the file directly."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            launcher = root / "clipen"
            launcher.write_text("import sys\nprint('started', sys.argv[0].endswith('clipen'), sys.argv[1:])\n")
            with mock.patch.object(windows_command, "launcher", return_value=LAUNCHER):
                command = root / "clipen.exe"
                command.write_bytes(windows_command.command_bytes(Path(sys.executable), launcher))
            run = subprocess.run([sys.executable, str(command), "codex", "--detach"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "started True ['codex', '--detach']")

    def test_without_pips_launcher_there_is_no_command(self) -> None:
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertIsNone(windows_command.launcher())
            self.assertFalse(windows_command.available())


class UpdateTests(unittest.TestCase):
    def test_clipen_update_on_windows_runs_npx_cmd(self) -> None:
        """A bare "npx" can find Node's shell script on Windows, which Windows cannot start."""
        seen = []
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / ".clipen-npm").write_text("1.0.0\n")
            with (
                mock.patch.object(places, "WINDOWS", True),
                mock.patch("clipen.bootstrap._latest_version", return_value="99.0.0"),
                mock.patch(
                    "clipen.bootstrap.shutil.which", side_effect=lambda name: seen.append(name) or f"C:/nodejs/{name}"
                ),
                mock.patch("clipen.bootstrap.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
                mock.patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(bootstrap._update(repo), 0)
        self.assertEqual(seen, ["npx.cmd"])
        self.assertEqual(run.call_args.args[0][0], "C:/nodejs/npx.cmd")

    def test_clipen_update_from_a_test_version_installs_the_release(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / ".clipen-npm").write_text("1.1.12-rc.3\n")
            with (
                mock.patch.object(bootstrap, "__version__", "1.1.12-rc.3"),
                mock.patch("clipen.bootstrap._latest_version", return_value="1.1.12"),
                mock.patch("clipen.bootstrap.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"),
                mock.patch("clipen.bootstrap.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
                mock.patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(bootstrap._update(repo), 0)
        self.assertIn("@clipen/clipen-cli@1.1.12", run.call_args.args[0])


class UserPathTests(unittest.TestCase):
    def test_the_bin_folder_joins_the_user_path_once_and_leaves_with_uninstall(self) -> None:
        fake, patch = registry(r"C:\Tools;%USERPROFILE%\bin", kind=2)
        folder = Path(r"C:\Users\ann\AppData\Local\Clipen\bin")
        with patch, mock.patch.object(windows_command, "_announce") as announce:
            self.assertFalse(windows_command.on_user_path(folder))
            windows_command.add_to_user_path(folder)
            windows_command.add_to_user_path(folder)
            self.assertTrue(windows_command.on_user_path(folder))
            self.assertEqual(fake.values["Path"], (rf"C:\Tools;%USERPROFILE%\bin;{folder}", 2))
            windows_command.remove_from_user_path(folder)
            self.assertEqual(fake.values["Path"], (r"C:\Tools;%USERPROFILE%\bin", 2))
        # Terminals opened afterwards are told each time the PATH changed, and only then.
        self.assertEqual(announce.call_count, 2)

    def test_a_person_with_no_user_path_gets_one(self) -> None:
        fake, patch = registry()
        with patch, mock.patch.object(windows_command, "_announce"):
            windows_command.add_to_user_path(Path(r"C:\Clipen\bin"))
        self.assertEqual(fake.values["Path"], (r"C:\Clipen\bin", 2))


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "app"
        self.repo.mkdir()
        (self.repo / "clipen").write_text("print('clipen')\n")
        self.data = self.root / "data"
        self.fake, patch = registry(r"C:\Tools")
        for each in (
            patch,
            mock.patch.object(places, "WINDOWS", True),
            mock.patch.object(windows_command, "launcher", return_value=LAUNCHER),
            mock.patch.object(windows_command, "_announce"),
        ):
            each.start()
            self.addCleanup(each.stop)

    def test_install_makes_clipen_exe_puts_it_on_path_and_then_reads_as_ready(self) -> None:
        self.assertTrue(bootstrap._command_supported())
        self.assertFalse(bootstrap._command_is_ready(self.repo, self.data, self.root, {}))
        command, profile = bootstrap._install_command(self.repo, self.data, self.root, {})
        self.assertEqual(command, self.data / "bin" / "clipen.exe")
        self.assertIsNone(profile)
        self.assertTrue(windows_command.is_managed(command))
        self.assertIn(str(self.data / "bin"), self.fake.values["Path"][0])
        self.assertTrue(bootstrap._command_is_ready(self.repo, self.data, self.root, {}))
        # A new version of Clipen lives elsewhere, so its command is made again.
        newer = self.root / "app-next"
        newer.mkdir()
        (newer / "clipen").write_text("print('clipen')\n")
        self.assertFalse(bootstrap._command_is_ready(newer, self.data, self.root, {}))

    def test_another_programs_clipen_exe_is_left_alone(self) -> None:
        (self.data / "bin").mkdir(parents=True)
        (self.data / "bin" / "clipen.exe").write_bytes(b"MZ someone else's")
        with self.assertRaises(bootstrap.BootstrapError):
            bootstrap._install_command(self.repo, self.data, self.root, {})
        self.assertEqual((self.data / "bin" / "clipen.exe").read_bytes(), b"MZ someone else's")

    def test_clipen_speech_saves_the_choice_and_tries_the_card_again(self) -> None:
        marker = self.data / "asr" / "gpu-unusable.json"
        marker.parent.mkdir(parents=True)
        marker.write_text("{}")
        with (
            mock.patch.object(bootstrap, "clipen_data_root", return_value=self.data),
            mock.patch("sys.stdout", io.StringIO()),
        ):
            self.assertEqual(bootstrap._speech(["speech", "cpu"]), 0)
            self.assertEqual(bootstrap.device_choice(self.data), "cpu")
            self.assertFalse(marker.exists())
            self.assertEqual(bootstrap._speech(["speech", "auto"]), 0)
            self.assertEqual(bootstrap.device_choice(self.data), "auto")
        with (
            mock.patch.object(bootstrap, "clipen_data_root", return_value=self.data),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(bootstrap._speech(["speech", "fast"]), 2)

    def test_uninstall_leaves_what_it_runs_from_to_a_helper_that_waits_for_it(self) -> None:
        class Answer(io.StringIO):
            def isatty(self) -> bool:
                return True

        command, _ = bootstrap._install_command(self.repo, self.data, self.root, {})
        for name in bootstrap._REMOVABLE_DIRECTORIES:
            (self.data / name).mkdir(parents=True, exist_ok=True)
            (self.data / name / "managed.txt").write_text("remove")
        project = self.data / "projects" / "film" / "state.sqlite3"
        project.parent.mkdir(parents=True)
        project.write_text("keep")
        output = io.StringIO()
        with mock.patch.object(bootstrap.subprocess, "Popen") as popen:
            self.assertTrue(
                bootstrap.uninstall_installation(
                    data_root=self.data, home=self.root, environment={}, stdin=Answer("y\n"), stdout=output
                )
            )
        # Everything else goes now, the cutout model and the AI's working copies included.
        for name in (
            "runtimes",
            "asr",
            "alignment",
            "cutout",
            "provider-attempts",
            "workspace-instances",
            "ffmpeg",
            "logs",
        ):
            self.assertFalse((self.data / name).exists(), name)
        self.assertEqual(project.read_text(), "keep")
        self.assertNotIn(str(self.data / "bin"), self.fake.values["Path"][0])
        # What this process runs from is left for the helper, which waits for this process first.
        for path in (self.data / "app", self.data / "python", command):
            self.assertTrue(path.exists(), path)
        popen.assert_called_once()
        arguments = popen.call_args.args[0]
        self.assertTrue(arguments[0].endswith("powershell.exe"))
        script = arguments[-1]
        self.assertIn(f"Wait-Process -Id {bootstrap.os.getpid()}", script)
        resolved = self.data.resolve()
        for path in (resolved / "app", resolved / "python", resolved / "bin" / "clipen.exe", resolved / "bin"):
            self.assertIn(f"'{path}'", script)
        self.assertIn("幾秒內刪掉", output.getvalue())

    def test_the_helper_quotes_paths_with_an_apostrophe(self) -> None:
        folder = PureWindowsPath(r"C:\Users\o'brien\AppData\Local\Clipen")
        with mock.patch.object(bootstrap.subprocess, "Popen") as popen:
            bootstrap._remove_after_exit([folder / "python"], folder / "bin")
        script = popen.call_args.args[0][-1]
        self.assertIn("'C:\\Users\\o''brien\\AppData\\Local\\Clipen\\python'", script)
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)


@unittest.skipUnless(sys.platform == "win32", "runs Windows PowerShell")
class RemoveAfterExitOnWindowsTests(unittest.TestCase):
    def test_the_helper_waits_for_the_process_then_removes_everything_and_the_empty_bin(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        program = root / "python"
        (program / "Lib").mkdir(parents=True)
        (program / "Lib" / "os.py").write_text("x")
        bin_root = root / "bin"
        bin_root.mkdir()
        (bin_root / "clipen.exe").write_bytes(b"MZ")
        waiting = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
        self.addCleanup(waiting.wait)
        bootstrap._remove_after_exit([program, bin_root / "clipen.exe"], bin_root, wait_for=waiting.pid)
        # Nothing goes while the process it waits for is still running.
        import time

        time.sleep(0.5)
        self.assertTrue(program.exists())
        waiting.wait()
        deadline = time.monotonic() + 30
        while (program.exists() or bin_root.exists()) and time.monotonic() < deadline:
            time.sleep(0.5)
        self.assertFalse(program.exists())
        self.assertFalse(bin_root.exists())


if __name__ == "__main__":
    unittest.main()
