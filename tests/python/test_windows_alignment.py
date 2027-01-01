"""Word alignment on Windows: the pinned aligner model beside the speech recognizer, run by its PyTorch runtime.

The model itself runs only on Windows; these check setup, the binding and the command on any system.
"""

import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import threading
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from clipen import asr_release
from clipen.editing import alignment, alignment_setup
from clipen.local_models.catalog import _shipped, newest, using
from clipen.projects import ProjectError

WEIGHTS = b"aligner weights"
CONFIG = b'{"model_type": "qwen3_asr"}'
FILES = (
    ("config.json", len(CONFIG), hashlib.sha256(CONFIG).hexdigest()),
    ("model.safetensors", len(WEIGHTS), hashlib.sha256(WEIGHTS).hexdigest()),
)
CONTENT = {"config.json": CONFIG, "model.safetensors": WEIGHTS}


class WindowsAlignmentTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        windows = mock.patch.object(alignment_setup, "WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)
        self.aligner = replace(newest("alignment", "windows"), revision="abc123", files=FILES)
        self.speech = (asr_release.WINDOWS_GPU_RELEASE, asr_release.WINDOWS_CPU_RELEASE)
        listed = using(*self.speech, self.aligner)
        listed.__enter__()
        self.addCleanup(listed.__exit__, None, None, None)
        self.cancel = threading.Event()
        # pip, as the speech runtime runs it: puts nagisa in the --target folder.
        self.pip_runs = []
        pip = mock.patch("clipen.finishing.audio.run_process", side_effect=self.pip)
        pip.start()
        self.addCleanup(pip.stop)

    def pip(self, command, cancel, timeout=300, **_):
        self.pip_runs.append(command)
        target = Path(command[command.index("--target") + 1])
        (target / "nagisa").mkdir(parents=True)
        (target / "nagisa" / "__init__.py").write_text("")
        return b""

    def speech_runtime(self, release=asr_release.WINDOWS_GPU_RELEASE) -> Path:
        root = asr_release.release_root(self.data, release)
        python = root / asr_release.runtime_python_path(release)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
        (root / "receipt.json").write_text("{}", encoding="utf-8")
        return python

    def downloads(self, request, timeout):
        name = request.full_url.rsplit("/", 1)[1]
        self.assertIn("/Qwen/Qwen3-ForcedAligner-0.6B/resolve/abc123/", request.full_url)
        return io.BytesIO(CONTENT[name])

    def test_setup_waits_for_speech_recognition_and_a_pinned_model(self) -> None:
        with self.assertRaises(ProjectError) as raised:
            alignment_setup.install_runtime(self.data, self.cancel)
        self.assertEqual(raised.exception.code, "alignment_needs_speech")
        self.speech_runtime()
        with using(*self.speech):
            with self.assertRaises(ProjectError) as raised:
                alignment_setup.install_runtime(self.data, self.cancel)
            self.assertEqual(raised.exception.code, "alignment_unpinned")
            self.assertFalse(alignment_setup.alignment_supported())

    def test_setup_adds_only_the_model_and_the_speech_runtime_runs_it(self) -> None:
        python = self.speech_runtime()
        self.assertIsNone(alignment_setup.alignment_binding(self.data))
        with mock.patch.object(alignment_setup.urllib.request, "urlopen", side_effect=self.downloads):
            result = alignment_setup.install_runtime(self.data, self.cancel)
        self.assertEqual((result["ready"], result["reused"]), (True, False))
        root = alignment_setup.root_for(self.data)
        self.assertEqual(root.name, "qwen3-forcedaligner-0.6b-torch-v1")
        self.assertEqual(alignment_setup.alignment_binding(self.data), (python, root / "model", "cuda"))
        self.assertTrue(alignment_setup.alignment_supported())
        # A second setup finds it ready; a changed file is no longer trusted.
        self.assertTrue(alignment_setup.install_runtime(self.data, self.cancel)["reused"])
        (root / "model" / "model.safetensors").write_bytes(b"aligner weightz")
        self.assertIsNone(alignment_setup.alignment_binding(self.data))

    def test_setup_also_installs_japanese_word_splitting_apart_from_the_runtime(self) -> None:
        python = self.speech_runtime()
        with mock.patch.object(alignment_setup.urllib.request, "urlopen", side_effect=self.downloads):
            alignment_setup.install_runtime(self.data, self.cancel)
        (command,) = self.pip_runs
        self.assertEqual(command[:4], [str(python), "-m", "pip", "install"])
        self.assertIn("--only-binary=:all:", command)
        self.assertIn("--no-deps", command)
        self.assertEqual(command[-3:], ["nagisa==0.2.11", "DyNet38==2.2", "six==1.17.0"])
        packages = alignment_setup.japanese_words(self.data)
        self.assertEqual(packages, self.data / "alignment" / "japanese-words-v1" / "packages")
        # Ready once: a second setup installs nothing more.
        alignment_setup.install_runtime(self.data, self.cancel)
        self.assertEqual(len(self.pip_runs), 1)

    def test_an_aligner_set_up_before_japanese_gets_it_without_downloading_the_model_again(self) -> None:
        self.speech_runtime()
        with (
            mock.patch.object(alignment_setup.urllib.request, "urlopen", side_effect=self.downloads),
            mock.patch.object(alignment_setup, "_install_japanese"),
        ):
            alignment_setup.install_runtime(self.data, self.cancel)
        self.assertIsNone(alignment_setup.japanese_words(self.data))
        with mock.patch.object(alignment_setup.urllib.request, "urlopen", side_effect=AssertionError("downloaded")):
            result = alignment_setup.install_runtime(self.data, self.cancel)
        self.assertTrue(result["reused"])
        self.assertIsNotNone(alignment_setup.japanese_words(self.data))

    def test_japanese_alignment_names_the_word_splitter_and_asks_for_setup_without_it(self) -> None:
        python = self.speech_runtime()
        model = alignment_setup.root_for(self.data) / "model"
        output = self.data / "words.json"
        seen = []

        def run(command, cancel, timeout, diagnostics=None):
            if "--target" in command:
                return self.pip(command, cancel, timeout)
            seen.append(json.loads(Path(command[-1]).read_text(encoding="utf-8")))
            output.write_text(json.dumps([{"text": "今日", "start": 0.0, "end": 0.3}]), encoding="utf-8")

        with (
            mock.patch.object(alignment_setup, "alignment_binding", return_value=(python, model, "cuda")),
            mock.patch("clipen.finishing.audio.run_process", side_effect=run),
        ):
            with self.assertRaises(ProjectError) as raised:
                alignment.run_alignment(self.data, self.data / "a.wav", "今日は", "ja", output, self.cancel)
            self.assertEqual(raised.exception.code, "alignment_unavailable")
            alignment_setup._install_japanese(self.data, python, self.cancel)
            alignment.run_alignment(self.data, self.data / "a.wav", "今日は", "ja", output, self.cancel)
            # Chinese needs no word splitter.
            alignment.run_alignment(self.data, self.data / "a.wav", "你好", "zh", output, self.cancel)
        self.assertEqual(seen[0]["word_packages"], str(alignment_setup.japanese_words(self.data)))
        self.assertNotIn("word_packages", seen[1])

    def test_the_processor_recognizer_runs_it_on_the_processor(self) -> None:
        python = self.speech_runtime(asr_release.WINDOWS_CPU_RELEASE)
        with mock.patch.object(alignment_setup.urllib.request, "urlopen", side_effect=self.downloads):
            alignment_setup.install_runtime(self.data, self.cancel)
        self.assertEqual(alignment_setup.alignment_binding(self.data)[::2], (python, "cpu"))

    def test_a_download_that_does_not_match_its_pin_is_refused_and_nothing_is_kept(self) -> None:
        self.speech_runtime()

        def tampered(request, timeout):
            return io.BytesIO(b"x" * len(CONTENT[request.full_url.rsplit("/", 1)[1]]))

        with mock.patch.object(alignment_setup.urllib.request, "urlopen", side_effect=tampered):
            with self.assertRaises(ProjectError) as raised:
                alignment_setup.install_runtime(self.data, self.cancel)
        self.assertEqual(raised.exception.code, "alignment_download_invalid")
        self.assertFalse(alignment_setup.root_for(self.data).exists())
        self.assertEqual([p.name for p in alignment_setup.root_for(self.data).parent.glob(".setup-*")], [])

    def test_alignment_runs_the_torch_worker_with_the_device(self) -> None:
        python = self.speech_runtime()
        model = alignment_setup.root_for(self.data) / "model"
        output = self.data / "words.json"
        commands = []

        def run(command, cancel, timeout, diagnostics=None):
            commands.append(command)
            request = json.loads(Path(command[-1]).read_text(encoding="utf-8"))
            self.assertEqual((request["device"], request["model"], request["text"]), ("cuda", str(model), "你好"))
            output.write_text(json.dumps([{"text": "你", "start": 0.0, "end": 0.2}]), encoding="utf-8")

        with (
            mock.patch.object(alignment_setup, "alignment_binding", return_value=(python, model, "cuda")),
            mock.patch("clipen.finishing.audio.run_process", side_effect=run),
        ):
            words = alignment.run_alignment(self.data, self.data / "a.wav", "你好", "zh", output, self.cancel)
        self.assertEqual(words[0]["text"], "你")
        self.assertEqual(commands[0][:3], [str(python), "-X", "utf8"])
        self.assertEqual(Path(commands[0][3]).name, "qwen_align_worker.py")
        self.assertTrue(Path(commands[0][3]).is_file())

    def test_the_recorded_aligner_is_the_one_this_computer_uses(self) -> None:
        for windows, target in ((True, "windows"), (False, "mac")):
            with using(*_shipped().releases), mock.patch.object(alignment_setup, "WINDOWS", windows):
                self.assertEqual(alignment.alignment_revision(), newest("alignment", target).revision)


class AlignerFailureTests(unittest.TestCase):
    def test_the_aligners_own_error_is_kept_and_named(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            output = data / "words-0.json"
            # The real worker, run where PyTorch is missing: it fails, and says why.
            with (
                mock.patch.object(
                    alignment_setup, "alignment_binding", return_value=(Path(sys.executable), data, "cpu")
                ),
                mock.patch.dict("os.environ", {"PYTHONPATH": ""}),
            ):
                with self.assertRaises(ProjectError) as raised:
                    alignment.run_alignment(data, data / "a.wav", "你好", "zh", output, threading.Event())
            self.assertEqual(raised.exception.code, "alignment_worker_failed")
            log = output.with_suffix(".log").read_text(encoding="utf-8")
            self.assertIn("Error", log)


class AlignerImportOrderTests(unittest.TestCase):
    def test_transformers_loads_before_any_stand_in_module(self) -> None:
        worker_path = Path(alignment.__file__).parents[1] / "analysis" / "qwen_align_worker.py"
        spec = importlib.util.spec_from_file_location("clipen_test_align_worker", worker_path)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        seen = {}

        def transformers_backend(model_type):
            seen["model_type"] = model_type
            # Transformers looks the packages up as it loads; a stand-in without a spec would break it.
            seen["librosa"] = sys.modules.get("librosa")

        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(
                sys.modules, {"qwen_torch": types.SimpleNamespace(_transformers_backend=transformers_backend)}
            ),
            mock.patch.object(sys, "path", [str(worker_path.parent), folder, *sys.path]),
        ):
            # qwen-asr as it is laid out, with a second generation beside the first.
            inference = Path(folder) / "qwen_asr" / "inference"
            inference.mkdir(parents=True)
            for number in (3, 4):
                (inference / f"qwen{number}_forced_aligner.py").write_text(
                    f"class Qwen{number}ForceAlignProcessor:\n    number = {number}\n", encoding="utf-8"
                )

            def text_processor(model_type):
                for name in ("librosa", "nagisa"):
                    sys.modules.pop(name, None)
                return worker._text_processor(model_type)

            self.assertEqual([text_processor(f"qwen{n}_asr").number for n in (3, 4)], [3, 4])
            self.assertEqual(seen["model_type"], "qwen4_asr")
            with self.assertRaisesRegex(ValueError, "qwen9_asr"):
                text_processor("qwen9_asr")
            self.assertIsNone(seen["librosa"])
            self.assertIn("librosa", sys.modules)


class MacAlignmentTests(unittest.TestCase):
    def test_the_mac_keeps_its_mlx_worker(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            python, model = data / "python", data / "model"
            commands = []

            def run(command, cancel, timeout, diagnostics=None):
                commands.append(command)
                Path(json.loads(Path(command[-1]).read_text())["output"]).write_text("[]")

            with (
                mock.patch.object(alignment_setup, "WINDOWS", False),
                mock.patch.object(alignment_setup, "verified_runtime", return_value=(python, model)),
                mock.patch("clipen.finishing.audio.run_process", side_effect=run),
            ):
                alignment.run_alignment(data, data / "a.wav", "hi", "en", data / "words.json", threading.Event())
            self.assertEqual(commands[0][0], str(python))
            self.assertEqual(Path(commands[0][1]).name, "alignment_worker.py")


if __name__ == "__main__":
    unittest.main()
