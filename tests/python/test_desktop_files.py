"""The desktop app's own downloads: what there is, what is damaged, and that only that is replaced or removed."""

import hashlib
import io
import json
import re
import sys
import tempfile
import types
import unittest
import venv
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from test_intact import install

from clipen import desktop_files, own_ffmpeg, places
from clipen.desktop_files import Files

MODEL = {"config.json": b"{}", "weights.bin": b"weights"}


class DesktopFilesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name).resolve() / "ClipenApp"
        self.projects = Path(temporary.name).resolve() / "Clipen App"
        self.projects.mkdir()
        (self.projects / "film.mp4").write_bytes(b"film")
        self.repo = Path(temporary.name) / "program"
        (self.repo / "requirements").mkdir(parents=True)
        (self.repo / "requirements/runtime.txt").write_text("alpha==1.0\nold==1.0; python_version < '3'\n")
        (self.repo / "requirements/asr-runtime.txt").write_text("beta==1.0\n")
        release = types.SimpleNamespace(
            pinned=True,
            release_id="speech-v1",
            download_bytes=9,
            files=tuple((name, len(body), hashlib.sha256(body).hexdigest()) for name, body in MODEL.items()),
            requirements_path=lambda anchor: anchor,
        )
        self.data.mkdir()
        for patch in (
            mock.patch.object(places, "browser_cache", lambda home: self.data / "browsers"),
            mock.patch("clipen.bootstrap.runtime_fingerprint", return_value="a" * 16),
            mock.patch.object(desktop_files, "choose_release", return_value=release),
            mock.patch.object(own_ffmpeg, "needed", return_value=False),
            mock.patch.object(own_ffmpeg, "installed", return_value=None),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.files = Files(self.data, self.repo)
        for environment, name in ((self.files.runtime, "alpha"), (self.files.speech / "runtime", "beta")):
            venv.EnvBuilder(symlinks=not places.WINDOWS).create(environment)
            install(environment, name, {f"{name}/core.py": name.encode()})
            install(environment, "pip", {"pip/__init__.py": b""})
        install(self.files.runtime, "clipen", {"clipen.pth": b"x"})
        (self.files.speech / "model").mkdir()
        for name, body in MODEL.items():
            (self.files.speech / "model" / name).write_bytes(body)
        (self.files.speech / "receipt.json").write_text("{}")
        (self.files.runtime / "clipen-runtime.json").write_text("{}")
        self.shell = self.data / "browsers" / "chromium_headless_shell-1"
        self.shell.mkdir(parents=True)
        (self.shell / "INSTALLATION_COMPLETE").write_text("")
        (self.shell / "headless_shell").write_bytes(b"chromium")
        desktop_files.note_browser(self.shell)

    def check(self):
        return self.files.check(lambda part, done, total: self.assertLessEqual(done, total))

    def broken(self):
        return {part: found["broken"] for part, found in self.check().items() if found["broken"]}

    def package(self, environment, name):
        return next(iter(places.venv_site_packages(environment))) / name

    def test_what_there_is_and_what_can_be_removed(self):
        (self.data / "asr" / ".partial-speech-v1").mkdir()
        (self.data / "asr" / ".partial-speech-v1" / "weights.bin.part").write_bytes(b"12345")
        parts = {part["id"]: part for part in self.files.parts()}
        self.assertEqual(list(parts), ["app", "runtime", "speech", "browser", "unfinished"])
        self.assertEqual(
            {name for name, part in parts.items() if part["removable"]}, {"speech", "browser", "unfinished"}
        )
        self.assertEqual(parts["unfinished"]["bytes"], 5)
        self.files.remove("unfinished")
        self.assertTrue(self.files.speech.is_dir())
        self.files.remove("speech")
        self.assertEqual(self.files.folders("speech"), [])
        with self.assertRaises(ValueError):
            self.files.remove("runtime")
        self.assertEqual((self.projects / "film.mp4").read_bytes(), b"film")

    def test_whole_files_pass_and_each_kind_of_damage_is_named(self):
        self.assertEqual(self.broken(), {})
        self.package(self.files.runtime, "alpha/core.py").write_bytes(b"alphA")
        self.package(self.files.speech / "runtime", "beta/core.py").unlink()
        (self.files.speech / "model" / "weights.bin").write_bytes(b"weightS")
        (self.shell / "headless_shell").write_bytes(b"chromiuM")
        self.assertEqual(
            self.broken(),
            {
                "runtime": ["alpha: alpha/core.py"],
                "speech": ["beta: beta/core.py", "model/weights.bin"],
                "browser": ["headless_shell"],
            },
        )

    def test_only_what_is_damaged_is_put_right(self):
        self.package(self.files.runtime, "alpha/core.py").unlink()
        (self.files.speech / "model" / "weights.bin").write_bytes(b"weightS")
        (self.shell / "headless_shell").unlink()
        found, ran, steps = self.check(), [], []
        with mock.patch.object(desktop_files, "_run", lambda command, folder: ran.append(command)):
            self.files.repair(found, lambda part, waits: steps.append((part, waits)))
        self.assertEqual(len(ran), 1)
        self.assertIn("--force-reinstall", ran[0])
        self.assertEqual([part for part, _ in steps], ["runtime", "speech", "browser"])
        # Setup fetches these again; the rest of them stays as it was.
        self.assertEqual([path.name for path in (self.files.speech / "model").iterdir()], ["config.json"])
        self.assertTrue((self.files.speech / "receipt.json").exists())
        self.assertFalse(self.shell.exists())
        self.assertTrue((self.files.runtime / "clipen-runtime.json").exists())

    def test_an_environment_without_its_python_is_built_anew(self):
        places.venv_python(self.files.runtime).unlink()
        found = self.check()
        self.assertTrue(found["runtime"]["rebuild"])
        self.files.repair(found, lambda part, waits: None)
        self.assertFalse((self.files.runtime / "clipen-runtime.json").exists())
        self.assertTrue((self.files.speech / "receipt.json").exists())

    def aligner(self):
        """Caption timing as it is after its first use, with its own packages."""
        body = b"times"
        release = types.SimpleNamespace(
            release_id="times-v1",
            files=(("weights.bin", len(body), hashlib.sha256(body).hexdigest()),),
            packages=("gamma==1.0",),
            shared_with="",
            model_bytes=len(body),
            downloads=(("weights.bin", "https://example.test/weights.bin", len(body), hashlib.sha256(body).hexdigest()),),
        )
        root = self.data / "alignment" / "times-v1"
        self.files.aligner_release, self.files.aligner = release, root
        venv.EnvBuilder(symlinks=not places.WINDOWS).create(root / "runtime")
        install(root / "runtime", "gamma", {"gamma/core.py": b"gamma"})
        (root / "model").mkdir()
        (root / "model" / "weights.bin").write_bytes(body)
        return root, body

    def test_caption_timing_is_checked_and_put_right_like_the_others(self):
        self.assertNotIn("alignment", self.check())
        root, body = self.aligner()
        self.assertEqual(self.broken(), {})
        self.assertIn("alignment", [part["id"] for part in self.files.parts()])
        (root / "model" / "weights.bin").unlink()
        self.package(root / "runtime", "gamma/core.py").write_bytes(b"x")
        found = self.check()
        self.assertEqual(found["alignment"]["broken"], ["gamma: gamma/core.py", "model/weights.bin"])
        ran = []
        with (
            mock.patch.object(desktop_files, "_run", lambda command, folder: ran.append(command)),
            mock.patch.object(desktop_files, "fetch", lambda url, path, *more, **said: path.write_bytes(body)),
        ):
            self.files.repair(found, lambda part, waits: None)
        self.assertEqual(len(ran), 1)
        self.package(root / "runtime", "gamma/core.py").write_bytes(b"gamma")  # What pip would have put back.
        self.assertEqual(self.broken(), {})

    def test_packages_on_the_python_of_the_version_before_are_not_called_damaged(self):
        root, _ = self.aligner()
        settings = root / "runtime" / "pyvenv.cfg"
        elsewhere = Path(places.venv_python(root / "runtime")).parent
        settings.write_text(settings.read_text().replace(f"home = {Path(sys._base_executable).parent}", f"home = {elsewhere}"))
        with mock.patch.object(desktop_files, "_starts", return_value=True):
            self.assertEqual(self.broken(), {})

    def test_what_a_version_before_left_is_shown_apart_and_can_go(self):
        python = self.data / "python"
        for tag in ("now", "before"):
            (python / tag / "bin").mkdir(parents=True)
            (python / tag / "bin" / "python3").write_bytes(b"1234")
        old = self.data / "runtimes" / ("b" * 16)
        old.mkdir(parents=True)
        (old / "pyvenv.cfg").write_text(f"home = {python / 'before' / 'bin'}\n")
        now = mock.patch.object(desktop_files.sys, "base_prefix", str(python / "now"))
        with now:
            self.assertEqual(self.files.folders("older"), [old, python / "before"])
            self.assertEqual(self.files.folders("app"), [self.data / "app", python / "now"])
            # While this version has not set itself up it goes on from what is there.
            (self.files.runtime / "clipen-runtime.json").rename(self.files.runtime / "aside")
            self.assertEqual(self.files.folders("older"), [])
            (self.files.runtime / "aside").rename(self.files.runtime / "clipen-runtime.json")
            self.files.remove("older")
        self.assertEqual([path.name for path in python.iterdir()], ["now"])
        self.assertTrue(self.files.runtime.is_dir())
        self.assertEqual((self.projects / "film.mp4").read_bytes(), b"film")

    def test_the_app_reads_plain_lines(self):
        self.package(self.files.runtime, "alpha/core.py").unlink()
        output = io.StringIO()
        with mock.patch.object(places, "data_root", return_value=self.data), redirect_stdout(output):
            self.assertEqual(desktop_files.main(["check"], self.repo), 0)
        lines = output.getvalue().splitlines()
        told = [json.loads(line.removeprefix("CLIPEN_FILES ")) for line in lines if line.startswith("CLIPEN_FILES ")]
        self.assertEqual(told[0]["percent"], 0)
        self.assertEqual(told[-1]["result"]["runtime"]["broken"], 1)
        self.assertIn("not whole: runtime: alpha: alpha/core.py", lines)
        with (
            mock.patch.object(places, "data_root", return_value=self.data),
            mock.patch.object(desktop_files, "_run", side_effect=desktop_files.FetchError("offline")),
            mock.patch.object(desktop_files, "patiently", lambda work, waiting: work()),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(desktop_files.main(["repair"], self.repo), 1)
        self.assertIn('{"problem": "offline"}', output.getvalue())


PROGRAM = Path(desktop_files.__file__).resolve().parent
# What reaches the internet, and the part of the check that looks after what it keeps in Clipen's data; None when it
# keeps nothing there.
REACHES_OUT = {
    "analysis/setup.py": "speech",
    "bootstrap.py": "runtime",
    "editing/alignment_setup.py": "alignment",
    "editing/cutout_setup.py": "cutout",
    "own_ffmpeg.py": "ffmpeg",
    "rendering/fetched_fonts.py": "fonts",
    "onefilm/faces.py": "fonts",
    "desktop_files.py": None,
    "fetch.py": None,
    "controller/server.py": None,
    "running.py": None,
    "usage_data.py": None,
    "editing/skill_tools.py": None,
    "finishing/catalog.py": None,
}
# Folders of Clipen's data that hold nothing downloaded: made on this computer, or of much earlier versions.
MADE_HERE = {"runtime", "models", "cache", "logs", "provider-attempts"}


class NothingIsForgottenTests(unittest.TestCase):
    """Fails, and with it the packing of the app, when Clipen comes to download something the check does not know."""

    def test_whatever_downloads_belongs_to_a_part_that_is_checked(self):
        reach = re.compile(r"urlopen|urlretrieve|http\.client|requests\.get|\bfetch\(|\"install\"")
        found = {path.relative_to(PROGRAM).as_posix() for path in PROGRAM.rglob("*.py") if reach.search(path.read_text(encoding="utf-8"))}
        self.assertEqual(found - set(REACHES_OUT), set(), "say in REACHES_OUT which part looks after what this downloads")
        self.assertLessEqual({part for part in REACHES_OUT.values() if part}, set(desktop_files.KEPT_IN))

    def test_every_folder_of_clipens_data_is_accounted_for(self):
        from clipen.bootstrap import _REMOVABLE_DIRECTORIES
        from clipen.local_models.catalog import JOBS

        kept = {folder for folders in desktop_files.KEPT_IN.values() for folder in folders}
        self.assertEqual(set(_REMOVABLE_DIRECTORIES) - kept, MADE_HERE)
        self.assertLessEqual({job.folder for job in JOBS.values()}, kept)

    def test_every_part_is_checked_put_right_and_named(self):
        page = (PROGRAM.parents[1] / "desktop/app/start.js").read_text(encoding="utf-8")
        window = (PROGRAM.parents[1] / "desktop/app/window.cjs").read_text(encoding="utf-8")
        names = page[page.index("const PARTS") : page.index("const JOBS")]
        for part in (*desktop_files.KEPT_IN, "older", "unfinished"):
            self.assertIn(f"  {part}: () =>", names)
            self.assertRegex(window[window.index("const partNames") :], rf"\b{part}: t\(")
        for part in set(desktop_files.KEPT_IN) - {"app"}:  # The app compares its own files itself.
            for step in ("_check_", "_repair_"):
                self.assertTrue(callable(getattr(Files, step + part)))


if __name__ == "__main__":
    unittest.main()
