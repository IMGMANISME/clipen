"""Clipen's Python stays apart from the Python setup of the person whose Mac it is on."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen.own_python import built_here, sealed_environment


class OwnPythonTests(unittest.TestCase):
    def test_the_persons_python_and_pip_settings_never_reach_clipen(self):
        sealed = sealed_environment(
            {
                "PATH": "/usr/bin",
                "HOME": "/Users/someone",
                "PYTHONPATH": "/Users/someone/lib",
                "PYTHONHOME": "/opt/python",
                "PIP_INDEX_URL": "https://mirror.example",
                "VIRTUAL_ENV": "/Users/someone/.venv",
                "CONDA_PREFIX": "/opt/conda",
                "PYENV_VERSION": "3.10.0",
            }
        )
        self.assertEqual(
            sealed,
            {
                "PATH": "/usr/bin",
                "HOME": "/Users/someone",
                "PYTHONNOUSERSITE": "1",
                "PYTHONSAFEPATH": "1",
                "PIP_CONFIG_FILE": os.devnull,
                "PIP_NO_CACHE_DIR": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            },
        )

    def test_clipens_python_always_speaks_utf8_whatever_the_person_set(self):
        sealed = sealed_environment({"PYTHONUTF8": "0", "PYTHONIOENCODING": "cp950"})
        self.assertEqual(sealed["PYTHONUTF8"], "1")
        self.assertEqual(sealed["PYTHONIOENCODING"], "utf-8")

    def test_an_environment_is_known_by_the_python_it_was_built_on(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertFalse(built_here(root))
            home = Path(getattr(sys, "_base_executable", sys.executable)).parent
            (root / "pyvenv.cfg").write_text(f"home = {home}\nversion = 3.12\n", encoding="utf-8")
            self.assertTrue(built_here(root))
            (root / "pyvenv.cfg").write_text("home = /Users/someone/.pyenv/versions/3.10.0/bin\n", encoding="utf-8")
            self.assertFalse(built_here(root))


class AlignmentRuntimeTests(unittest.TestCase):
    def test_an_alignment_runtime_on_another_python_is_rebuilt_and_the_model_kept(self):
        from clipen.editing import alignment_setup

        with tempfile.TemporaryDirectory() as folder:
            root = alignment_setup.root_for(folder)
            (root / "runtime").mkdir(parents=True)
            (root / "model").mkdir()
            (root / "model" / "weights").write_bytes(b"kept")
            (root / "runtime" / "pyvenv.cfg").write_text("home = /Users/someone/.pyenv/bin\n", encoding="utf-8")
            home = Path(getattr(sys, "_base_executable", sys.executable)).parent

            def build(destination, _cancel, _packages):
                destination.mkdir()
                (destination / "pyvenv.cfg").write_text(f"home = {home}\n", encoding="utf-8")

            intact = (root / "runtime/bin/python", root / "model")
            with (
                mock.patch.object(alignment_setup, "_verified", return_value=intact),
                mock.patch.object(alignment_setup, "_build_runtime", side_effect=build) as rebuilt,
                mock.patch.object(alignment_setup.sys, "platform", "darwin"),
                mock.patch.object(alignment_setup.platform, "machine", return_value="arm64"),
            ):
                self.assertIsNone(alignment_setup.verified_runtime(root))
                result = alignment_setup.install_runtime(folder, mock.Mock(is_set=lambda: False))
                self.assertEqual(alignment_setup.verified_runtime(root), intact)
            self.assertEqual((result["ready"], rebuilt.call_count), (True, 1))
            self.assertEqual((root / "model" / "weights").read_bytes(), b"kept")
            self.assertEqual(sorted(p.name for p in root.parent.iterdir() if p.name.startswith(".setup-")), [])


if __name__ == "__main__":
    unittest.main()
