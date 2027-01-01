"""An updated Clipen goes on with the packages the version before it installed."""

import io
import json
import platform
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import clipen.bootstrap as bootstrap
from clipen import places, runtime_renewal


class RenewalTests(unittest.TestCase):
    def setUp(self) -> None:
        for patch in (
            mock.patch.dict("os.environ", {"CLIPEN_LANG": "zh-TW", bootstrap.ASSUME_YES: "1"}),
            mock.patch("clipen.bootstrap.shutil.disk_usage", return_value=mock.Mock(free=50_000_000_000)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name).resolve()
        self.old, self.new = self.program("one"), self.program("two")

    def program(self, name, pins="numpy==2.0\nidna==3.1\n"):
        folder = self.data / "app" / name
        (folder / "requirements").mkdir(parents=True)
        (folder / ".clipen-desktop").touch()
        (folder / "pyproject.toml").write_text("[project]\nname='clipen'\nversion='1.0'\n")
        (folder / "requirements" / "runtime.txt").write_text(pins)
        (folder / "requirements" / "asr-runtime.txt").write_text("mlx==1\n")
        return folder

    def runtime(self, made_for, packages=("numpy-2.0", "idna-3.1"), **receipt):
        name = bootstrap.runtime_fingerprint(made_for)
        folder = self.data / "runtimes" / name
        python = places.venv_python(folder)
        library = folder / ("Lib" if places.WINDOWS else "lib/python3") / "site-packages"
        python.parent.mkdir(parents=True)
        library.mkdir(parents=True)
        python.write_text("#!/bin/sh\n")
        python.chmod(0o700)
        home = Path(getattr(sys, "_base_executable", sys.executable)).parent
        (folder / "pyvenv.cfg").write_text(f"home = {home}\n")
        for package in (*packages, *(f"{n}-{v}" for n, v in bootstrap._TOOLS.items())):
            (library / f"{package}.dist-info").mkdir()
        told = {
            "schema": 1,
            "fingerprint": name,
            "repo_root": str(made_for),
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "platform": f"{platform.system()}-{platform.machine()}",
            "created_at": "2026-12-26",
            **receipt,
        }
        (folder / "clipen-runtime.json").write_text(json.dumps(told))
        return folder

    def update(self, run=None, loads=True):
        self.commands = []

        def ran(command, *, cwd, log, each=None):
            self.commands.append(command[3:])
            if run is not None:
                run(command)

        def installed(staging, repo, fingerprint, log_path, tell):
            self.installed = True
            python = places.venv_python(staging)
            python.parent.mkdir(parents=True)
            python.write_text("#!/bin/sh\n")
            python.chmod(0o700)
            bootstrap._write_receipt(staging, repo, fingerprint)

        self.installed = False
        with (
            mock.patch("clipen.bootstrap._run_logged", side_effect=ran),
            mock.patch("clipen.bootstrap._install_runtime", side_effect=installed),
            mock.patch("clipen.runtime_renewal.loads_from", return_value=loads),
            mock.patch("clipen.fetch.time.sleep"),
        ):
            return bootstrap.ensure_runtime(self.new, data_root=self.data, stdin=io.StringIO(), stdout=io.StringIO())

    def test_the_packages_stay_and_only_clipen_is_put_in_again(self) -> None:
        before = self.runtime(self.old)
        ready = self.update()
        self.assertFalse(self.installed)
        self.assertEqual(self.commands, [("install", "--no-deps", "--no-build-isolation", "--editable", str(self.new))])
        self.assertFalse(before.exists())
        self.assertTrue(bootstrap.runtime_is_ready(ready, bootstrap.runtime_fingerprint(self.new), self.new))

    def test_only_what_changed_is_fetched_and_what_nothing_needs_goes(self) -> None:
        self.runtime(self.old, ("numpy-1.9", "idna-3.1", "old_one-1.0"))
        self.update()
        self.assertFalse(self.installed)
        self.assertEqual([command[0] for command in self.commands], ["install", "uninstall", "install"])
        self.assertIn("--requirement", self.commands[0])
        self.assertEqual(self.commands[1], ("uninstall", "--yes", "old-one"))

    def test_another_clipen_keeps_its_own(self) -> None:
        (self.old / ".clipen-desktop").unlink()
        theirs = self.runtime(self.old)
        self.update()
        self.assertTrue(self.installed)
        self.assertTrue(theirs.exists())

    def test_one_made_on_another_python_or_computer_is_not_taken(self) -> None:
        for told in ({"python": "3.1"}, {"platform": "Darwin-other"}, {"schema": 0}):
            with self.subTest(told=told):
                folder = self.runtime(self.old, **told)
                self.assertIsNone(bootstrap._kept_runtime(self.data / "runtimes", self.new))
                folder.rename(self.data / f"away-{len(list(self.data.iterdir()))}")

    def test_one_that_is_no_longer_whole_is_built_again(self) -> None:
        self.runtime(self.old)
        ready = self.update(loads=False)
        self.assertTrue(self.installed)
        self.assertEqual([one.name for one in (self.data / "runtimes").iterdir() if one.is_dir()], [ready.name])

    def test_without_the_internet_it_is_kept_and_taken_up_again(self) -> None:
        self.runtime(self.old, ("numpy-1.9", "idna-3.1"))

        def offline(command):
            raise bootstrap.BootstrapError("no", "offline")

        with mock.patch("clipen.bootstrap.patiently", side_effect=lambda work, waiting: work()):
            with self.assertRaises(bootstrap.BootstrapError) as raised:
                self.update(offline)
        self.assertEqual(raised.exception.kind, "offline")
        self.assertFalse(self.installed)
        self.assertIsNotNone(bootstrap._kept_runtime(self.data / "runtimes", self.new))
        self.update()
        self.assertFalse(self.installed)

    def test_the_wait_says_which_package_and_how_far(self) -> None:
        told = []
        with mock.patch.dict("os.environ", {"CLIPEN_LANG": "zh-TW"}):
            follow = runtime_renewal.PipProgress(told.append, 2)
            for line in (
                "Collecting numpy==2.0",
                "  Downloading numpy-2.0-cp312-cp312-macosx_14_0_arm64.whl.metadata (62 kB)",
                "Downloading idna-3.1-py3-none-any.whl (70 kB)",
                "Downloading opencv_python_headless-4.12.0.88-cp37-abi3-macosx_13_0_arm64.whl (37.9 MB)",
                "Progress 37900000 of 37900000",
                "Installing collected packages: idna, opencv-python-headless",
            ):
                follow(line)
        self.assertEqual([text.split("%")[0] for text in told], ["0", "44", "88", "88"])
        self.assertIn("opencv-python-headless 37.9 / 37.9 MB（第 2 個，共 2 個）", told[2])


if __name__ == "__main__":
    unittest.main()
