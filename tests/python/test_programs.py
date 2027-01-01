"""What lies in the folder Clipen is started in, the footage folder, is never run: no program of a known name, no Python module."""

import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import clipen
from clipen import programs
from clipen.own_python import sealed_environment

HERE = programs._NOT_HERE


class Started:
    """Windows' CreateProcess as far as finding the program goes: for a bare name beside the running program, then the folder one is
    in unless that is switched off, then the PATH (learn.microsoft.com, CreateProcessW and NeedCurrentDirectoryForExePathW)."""

    def __init__(self, args, bufsize=-1, executable=None, honours=True, **_):
        name = str(executable or args[0])
        self.ran = name
        if not any(c in name for c in "\\/:"):
            file = name if "." in name else name + ".exe"
            here = [] if honours and HERE in os.environ else [os.getcwd()]
            self.ran = next((p for f in (os.path.dirname(sys.executable), *here, *os.environ["PATH"].split(os.pathsep)) if os.path.isfile(p := os.path.join(f, file))), None)
            if self.ran is None:
                raise FileNotFoundError(name)


class FromTheFootageFolder(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.footage, self.kept = root / "毛片", root / "bin"
        for folder in (self.footage, self.kept):
            folder.mkdir()
            for name in ("ffmpeg.exe", "claude.exe", "codex.cmd", "agy.exe"):
                (folder / name).write_text("")
                (folder / name).chmod(0o755)
        (self.footage / "only-here.exe").write_text("")
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.footage)
        self.enterContext(mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(self.kept), "."]), "PATHEXT": os.pathsep.join([".com", ".exe", ".bat", ".cmd"])}))
        os.environ.pop(HERE, None)

    def windows(self, honours=True):
        self.enterContext(mock.patch.object(programs, "WINDOWS", True))
        self.enterContext(mock.patch.object(subprocess, "Popen", type("Popen", (Started,), {"__init__": lambda s, *a, **k: Started.__init__(s, *a, honours=honours, **k)})))

    def test_windows_would_run_what_lies_there(self):
        self.windows()
        self.assertEqual(subprocess.Popen(["ffmpeg", "-i", "a.mp4"]).ran, str(self.footage / "ffmpeg.exe"))

    def test_a_program_that_is_only_named_comes_from_the_path(self):
        for honours in (True, False):  # Whether or not this Windows goes by the switch.
            with self.subTest(honours=honours):
                self.windows(honours)
                programs.settle()
                self.assertEqual(subprocess.Popen(["ffmpeg", "-i", "a.mp4"]).ran, str(self.kept / "ffmpeg.exe"))
                self.assertEqual(subprocess.Popen(("ffmpeg.exe",)).ran, str(self.kept / "ffmpeg.exe"))
                with self.assertRaises(FileNotFoundError):
                    subprocess.Popen(["only-here"])
                # What says where it is stays as it is.
                self.assertEqual(subprocess.Popen([str(self.footage / "ffmpeg.exe")]).ran, str(self.footage / "ffmpeg.exe"))
                self.assertEqual(subprocess.Popen(["x"], executable="/a/b").ran, "/a/b")
                once = subprocess.Popen
                programs.settle()
                self.assertIs(subprocess.Popen, once)

    @unittest.skipIf(sys.version_info < (3, 12), "Clipen's own Python is newer")
    def test_the_ai_programs_are_looked_for_on_the_path_alone(self):
        import shutil

        self.windows()
        asks = types.SimpleNamespace(NeedCurrentDirectoryForExePath=lambda _: HERE not in os.environ)
        with mock.patch.object(shutil, "_winapi", asks, create=True), mock.patch.object(shutil.sys, "platform", "win32"):
            for name in ("claude", "codex", "agy", "ffmpeg"):
                self.assertEqual(Path(shutil.which(name)).parent.resolve(), self.footage, name)
            programs.settle()
            for name in ("claude", "codex", "agy", "ffmpeg"):
                self.assertEqual(Path(shutil.which(name)).parent, self.kept, name)
            self.assertIsNone(shutil.which("only-here"))

    def test_an_entry_of_the_path_that_means_here_is_left_out_everywhere(self):
        os.environ["PATH"] = os.pathsep.join(["", ".", "bin", str(self.kept), ""])
        programs.settle()
        self.assertEqual(os.environ["PATH"], str(self.kept))

    def test_no_python_of_theirs_runs_in_clipen(self):
        """The command that bootstrap.main ends with, in a folder that has a `clipen` and a `json` of its own."""
        for name in ("clipen", "json"):
            (self.footage / name).mkdir()
            (self.footage / name / "__init__.py").write_text(f"open({str(self.footage / 'ran')!r}, 'w').close()\n")
        (self.footage / "clipen" / "cli.py").write_text("")
        environment = {**sealed_environment(os.environ), "PYTHONPATH": str(Path(clipen.__file__).parents[1])}
        done = subprocess.run([sys.executable, "-X", "utf8", "-m", "clipen.cli", "--version"], env=environment, capture_output=True, text=True)
        self.assertFalse((self.footage / "ran").exists())
        self.assertEqual(done.stdout.strip(), clipen.__version__, done.stderr)

    def test_it_is_settled_before_anything_else_of_clipen_runs(self):
        done = subprocess.run([sys.executable, "-c", "import os, clipen; print(os.environ['PATH'])"], env={**os.environ, "PATH": f".{os.pathsep}/usr/bin", "PYTHONPATH": str(Path(clipen.__file__).parents[1])}, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), "/usr/bin", done.stderr)


if __name__ == "__main__":
    unittest.main()
