"""What a Clipen that is out does not listen to: the settings Clipen's own tests are run with."""

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen import bootstrap, errorlog, places, trial
from clipen.painting import drawing

SRC = Path(__file__).resolve().parents[2] / "src" / "clipen"


class TrialTests(unittest.TestCase):
    def setUp(self):
        """What only a test version does is tried as one, whatever number this Clipen bears; each says itself where it is one that is out."""
        self.enterContext(mock.patch.object(trial, "TRIAL", True))

    def test_every_setting_that_is_read_has_been_placed(self):
        """A new one is for tests, from the app, or Clipen's own, and that is settled before it is used."""
        own = {"REPO_ROOT", "DETACHED", "FRAME_OPEN", "ASSUME_YES", "PICKER_PROMPT", "LANG"}
        read = {
            name
            for path in SRC.rglob("*.py")
            if path.name != "trial.py"
            for name in re.findall(r"""["':]CLIPEN_([A-Z_]+)["';]""", path.read_text(encoding="utf-8"))
        }
        placed = {name.removeprefix("CLIPEN_") for name in trial.FOR_TESTS | trial.FROM_THE_APP}
        self.assertEqual(read - own - placed - {"READY"}, set())

    def test_only_a_test_version_hears_the_settings_of_a_test(self):
        """Asked of a program of its own, as Clipen's are: what counts is settled before anything has read a setting."""
        ask = "import os, sys; sys.path.insert(0, sys.argv[1]); import clipen; print(sorted(n for n in os.environ if n.startswith('CLIPEN_')))"
        app = {"CLIPEN_PAINTER": "own", "CLIPEN_APP_PORT": "1"}
        given = {**dict.fromkeys(trial.FOR_TESTS, "x"), **app, "CLIPEN_LANG": "en"}
        for version, desktop, mark, heard in (("1.2.0", False, False, ["CLIPEN_LANG"]), ("1.2.0", True, False, ["CLIPEN_LANG", *app]), ("1.2.1-rc.1", False, False, [*given]), ("1.2.1-rc.1", True, True, ["CLIPEN_LANG", *app])):
            with self.subTest(version=version, desktop=desktop, mark=mark), tempfile.TemporaryDirectory() as folder:
                program = Path(folder) / "src" / "clipen"
                program.mkdir(parents=True)
                for name in ("__init__.py", "in_use.py", "programs.py", "trial.py", "places.py"):
                    shutil.copyfile(SRC / name, program / name)
                init = (program / "__init__.py").read_text(encoding="utf-8")
                (program / "__init__.py").write_text(re.sub('__version__ = ".*"', f'__version__ = "{version}"', init), encoding="utf-8")
                if mark:  # Packed to be tried as everybody will get it.
                    (program / "as-release").touch()
                if desktop:
                    (Path(folder) / ".clipen-desktop").write_text("one", encoding="utf-8")
                rest = {k: v for k, v in os.environ.items() if not k.startswith("CLIPEN_")}
                command = [sys.executable, "-I", "-c", ask, str(Path(folder) / "src")]
                said = subprocess.run(command, env={**rest, **given}, capture_output=True, text=True, check=True).stdout
                self.assertEqual(said.strip(), str(sorted(heard)))

    def test_at_the_door_of_a_clipen_that_is_out_only_the_language_counts_and_the_launcher_says_the_rest_itself(self):
        given = {"CLIPEN_LANG": "en", "CLIPEN_ASSUME_YES": "1", "CLIPEN_DETACHED": "1", "CLIPEN_PAINTER": "x", "PATH": "/bin"}
        for out, desktop, left in ((True, False, {"CLIPEN_LANG", "PATH"}), (True, True, set(given)), (False, False, set(given))):
            environment = dict(given)
            with self.subTest(out=out, desktop=desktop), mock.patch.object(trial, "TRIAL", not out), mock.patch.object(places, "desktop_app", return_value=desktop):
                trial.at_the_door(environment)
                self.assertEqual(set(environment), left)
        for command, rest, yes, framed in ((["install", "--agreed", "--frame-open"], ["install"], True, True), (["claude", "--detach", "--agreed"], ["claude", "--detach"], True, False), (["claude", "--yes"], ["claude", "--yes"], False, False), ([], [], False, False)):
            with self.subTest(command=command), mock.patch.dict(os.environ):
                for name in (bootstrap.ASSUME_YES, bootstrap.FRAME_OPEN):
                    os.environ.pop(name, None)
                self.assertEqual(bootstrap._from_the_launcher(command), rest)
                self.assertEqual((bootstrap._assume_yes(), bootstrap.FRAME_OPEN in os.environ), (yes, framed))

    def test_what_a_test_is_run_with_is_told_to_the_tools_as_they_are_started_and_never_in_a_release(self):
        told = trial.for_the_tools({"CLIPEN_FFMPEG": "a=b", "CLIPEN_PAINTER": "x", "PATH": "/bin"})
        self.assertEqual(told, ("--set", "CLIPEN_FFMPEG=a=b"))
        for out, asked, taken in ((False, "CLIPEN_FFMPEG=a=b", {"CLIPEN_FFMPEG": "a=b"}), (False, "PATH=/x", {}), (True, "CLIPEN_FFMPEG=a=b", {})):
            environment = {}
            with self.subTest(out=out, asked=asked), mock.patch.object(trial, "TRIAL", not out):
                trial.taken_by_the_tools([asked], environment)
                self.assertEqual(environment, taken)
        with mock.patch.object(trial, "TRIAL", False):
            self.assertEqual(trial.for_the_tools({"CLIPEN_FFMPEG": "x"}), ())

    def test_a_clipen_from_npm_that_is_out_draws_with_no_app(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bootstrap, "clipen_data_root", return_value=Path(folder)), mock.patch.dict(os.environ):
            os.environ.pop("CLIPEN_PAINTER", None)
            drawing.remember_painter([sys.executable])
            self.assertEqual(drawing.painter(), [sys.executable])
            with mock.patch.object(trial, "TRIAL", False):
                self.assertIsNone(drawing.painter())
                with mock.patch.object(places, "desktop_app", return_value=True):
                    self.assertEqual(drawing.painter(), [sys.executable])

    def test_the_terminal_shows_the_program_s_own_words_only_in_a_test_version(self):
        said = io.StringIO()
        with mock.patch.object(sys, "stderr", said):
            errorlog.printed("Traceback: KeyError\n")
            with mock.patch.object(trial, "TRIAL", False):
                errorlog.printed("Traceback: ValueError\n")
        self.assertIn("KeyError", said.getvalue())
        self.assertNotIn("ValueError", said.getvalue())
        self.assertIn("clipen report", said.getvalue())


if __name__ == "__main__":
    unittest.main()
