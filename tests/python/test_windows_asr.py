"""Speech recognition on Windows: which release a computer gets, how it is installed, and the PyTorch worker."""

import io
import json
import math
import struct
import sys
import tempfile
import types
import unittest
import wave
from dataclasses import replace
from pathlib import Path
from unittest import mock

import test_analysis_setup as mac_setup

from clipen.analysis import qwen_worker
from clipen.analysis.setup import ASRSetupError, ASRSetupManager, ASRSetupState
from clipen.analysis.transcription import LocalModelSnapshot, LocalSpeechAdapter
from clipen.asr_release import (
    MAC_RELEASE,
    NOTICE_VERSION,
    WINDOWS_CPU_RELEASE,
    WINDOWS_GPU_RELEASE,
    GpuCheck,
    check_nvidia_gpu,
    choose_release,
    device_choice,
    gpu_trial_failed,
    quick_release_is_ready,
    this_release,
)


class ReleaseChoiceTests(unittest.TestCase):
    def test_each_computer_gets_the_speech_recognition_it_can_run(self) -> None:
        self.assertIs(this_release("Darwin", "arm64"), MAC_RELEASE)
        self.assertIs(this_release("Windows", "AMD64", gpu=True), WINDOWS_GPU_RELEASE)
        self.assertIs(this_release("Windows", "AMD64", gpu=False), WINDOWS_CPU_RELEASE)
        self.assertIsNone(this_release("Linux", "x86_64"))
        self.assertEqual((WINDOWS_GPU_RELEASE.device, WINDOWS_GPU_RELEASE.model_name), ("cuda", "Qwen3-ASR 1.7B"))
        self.assertEqual((WINDOWS_CPU_RELEASE.device, WINDOWS_CPU_RELEASE.model_name), ("cpu", "Qwen3-ASR 0.6B"))

    def test_the_mac_keeps_its_own_requirements_and_windows_reads_its_beside_them(self) -> None:
        anchor = Path("/repo/requirements/asr-runtime.txt")
        self.assertEqual(MAC_RELEASE.requirements_path(anchor), anchor)
        self.assertEqual(WINDOWS_GPU_RELEASE.requirements_path(anchor).name, "asr-runtime-windows-cuda.txt")
        self.assertEqual(WINDOWS_CPU_RELEASE.requirements_path(anchor).name, "asr-runtime-windows-cpu.txt")
        repository = Path(__file__).resolve().parents[2] / "requirements"
        for release in (WINDOWS_GPU_RELEASE, WINDOWS_CPU_RELEASE):
            lines = release.requirements_path(repository / "asr-runtime.txt").read_text(encoding="utf-8").splitlines()
            pinned = [line for line in lines if line and not line.startswith(("#", "-"))]
            self.assertTrue(all("==" in line for line in pinned))
            self.assertIn("qwen-asr==0.0.6", pinned)

    def test_an_unpinned_release_is_never_installed_or_reported_ready(self) -> None:
        unpinned = replace(WINDOWS_CPU_RELEASE, revision="", files=())
        self.assertFalse(unpinned.pinned)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "asr-runtime.txt").write_text("x==1\n", encoding="utf-8")
            (root / "asr-runtime-windows-cpu.txt").write_text("y==1\n", encoding="utf-8")
            self.assertFalse(quick_release_is_ready(root / "data", root / "asr-runtime.txt", unpinned))
            manager = ASRSetupManager(
                root / "data", root / "asr-runtime.txt", system="Windows", machine="AMD64", release=unpinned
            )
            self.assertEqual(manager.status().state, ASRSetupState.SETUP_REQUIRED)
            with self.assertRaisesRegex(ASRSetupError, "asr_release_unpinned"):
                manager.start_install(NOTICE_VERSION)


def _smi(*answers):
    """A stand-in for nvidia-smi: each call answers with the next (returncode, stdout)."""
    replies = iter(answers)

    def run(*_args, **_kwargs):
        code, out = next(replies)
        return types.SimpleNamespace(returncode=code, stdout=out)

    return run


class CudaRequirementsTests(unittest.TestCase):
    def test_the_card_s_packages_bring_every_cuda_library_torch_loads_each_pinned(self) -> None:
        root = Path(__file__).resolve().parents[2] / "requirements"
        cuda = (root / "asr-runtime-windows-cuda.txt").read_text(encoding="utf-8").splitlines()
        cpu = (root / "asr-runtime-windows-cpu.txt").read_text(encoding="utf-8").splitlines()
        pins = {line.split("==")[0]: line.split("==")[1] for line in cuda if line and not line.startswith(("#", "-"))}
        self.assertTrue(pins["torch"].endswith("+cu132"))
        for library in (
            "nvidia-cublas",
            "nvidia-cudnn-cu13",
            "nvidia-cuda-runtime",
            "nvidia-nvjitlink",
            "cuda-toolkit",
        ):
            self.assertIn(library, pins)
        # Everything the processor's list installs is there too, at the same version, except torch's own build.
        for line in cpu:
            if line and not line.startswith(("#", "-")) and not line.startswith("torch=="):
                name, version = line.split("==")
                self.assertEqual(pins.get(name), version, name)


class GraphicsCardCheckTests(unittest.TestCase):
    def check(self, *answers) -> GpuCheck:
        with (
            mock.patch("shutil.which", return_value="nvidia-smi"),
            mock.patch("subprocess.run", side_effect=_smi(*answers)),
        ):
            return check_nvidia_gpu()

    def test_a_recent_card_with_enough_memory_passes(self) -> None:
        check = self.check((0, "NVIDIA GeForce RTX 3070 Ti, 591.44, 8192, 8.6\n"))
        self.assertEqual((check.usable, check.reason), (True, "ok"))
        self.assertIn("RTX 3070 Ti", check.detail)

    def test_an_old_driver_an_old_card_or_too_little_memory_each_say_why(self) -> None:
        self.assertEqual(self.check((0, "NVIDIA GeForce RTX 3070 Ti, 546.33, 8192, 8.6\n")).reason, "driver_too_old")
        self.assertEqual(self.check((0, "NVIDIA GeForce GTX 1080, 591.44, 8192, 6.1\n")).reason, "gpu_too_old")
        self.assertEqual(self.check((0, "NVIDIA GeForce GTX 1650, 591.44, 4096, 7.5\n")).reason, "not_enough_memory")

    def test_a_driver_that_does_not_know_compute_cap_is_asked_again_without_it(self) -> None:
        check = self.check((6, ""), (0, "NVIDIA GeForce RTX 4060, 590.10, 8188\n"))
        self.assertTrue(check.usable)

    def test_any_good_card_among_several_is_enough(self) -> None:
        listed = "NVIDIA GeForce GT 1030, 591.44, 2048, 6.1\nNVIDIA GeForce RTX 4070, 591.44, 12282, 8.9\n"
        self.assertTrue(self.check((0, listed)).usable)

    def test_no_nvidia_smi_means_no_card(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(check_nvidia_gpu().reason, "no_gpu")


class DeviceChoiceTests(unittest.TestCase):
    def test_the_person_s_choice_wins_and_auto_follows_the_card(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            good, poor = GpuCheck(True, "ok"), GpuCheck(False, "driver_too_old")
            self.assertEqual(device_choice(data), "auto")
            self.assertIs(choose_release(data, "Windows", "AMD64", gpu=good), WINDOWS_GPU_RELEASE)
            self.assertIs(choose_release(data, "Windows", "AMD64", gpu=poor), WINDOWS_CPU_RELEASE)
            (data / "settings.json").write_text(
                json.dumps({"speech_device": "cpu", "language": "en"}), encoding="utf-8"
            )
            self.assertIs(choose_release(data, "Windows", "AMD64", gpu=good), WINDOWS_CPU_RELEASE)
            (data / "settings.json").write_text(json.dumps({"speech_device": "gpu"}), encoding="utf-8")
            self.assertIs(choose_release(data, "Windows", "AMD64", gpu=poor), WINDOWS_GPU_RELEASE)
            (data / "settings.json").write_text(json.dumps({"speech_device": "fast"}), encoding="utf-8")
            self.assertEqual(device_choice(data), "auto")
            # A Mac has one recognizer, whatever was chosen.
            self.assertIs(choose_release(data, "Darwin", "arm64"), MAC_RELEASE)


class WindowsSetupTests(mac_setup.ASRSetupManagerTests):
    """The Mac's setup checks, run again as a Windows computer with a graphics card would install."""

    def manager(self, **overrides) -> ASRSetupManager:
        release = replace(WINDOWS_GPU_RELEASE, revision="fixed-test-revision", files=self.model_files)
        arguments = {
            "data_root": self.root / "data",
            "requirements": self.root / "asr-runtime.txt",
            "system": "Windows",
            "machine": "AMD64",
            "release": release,
            "runtime_installer": self._install_runtime,
            "downloader": self._download,
            # The graphics card's trial runs the real worker; here the card always works unless a test says not.
            "trial": lambda _python, _model, _cancel: None,
        }
        arguments.update(overrides)
        return ASRSetupManager(**arguments)

    def setUp(self) -> None:
        super().setUp()
        # The Windows release names its own requirements beside the Mac file it is handed.
        self.requirements = self.root / "asr-runtime-windows-cuda.txt"
        (self.root / "asr-runtime.txt").write_text("mlx==1\n", encoding="utf-8")
        self.requirements.write_text("example==1.0\n", encoding="utf-8")

    def test_install_requires_exact_notice_and_supported_platform(self) -> None:
        manager = self.manager()
        with self.assertRaisesRegex(ASRSetupError, "asr_notice_required"):
            manager.start_install(None)
        unsupported = self.manager(data_root=self.root / "other", machine="ARM64")
        with self.assertRaisesRegex(ASRSetupError, "asr_platform_unsupported"):
            unsupported.start_install(NOTICE_VERSION)

    def test_windows_installs_its_own_packages_and_its_worker_runs_pytorch_on_the_card(self) -> None:
        manager = self.manager()
        self.assertEqual(manager.requirements.name, "asr-runtime-windows-cuda.txt")
        self.assertEqual(manager.release.name, "qwen3-asr-1.7b-torch-cuda-v1")
        self.assertEqual(manager.public_status()["notice"]["model"]["name"], "Qwen3-ASR 1.7B")
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.READY)
        with mock.patch("clipen.analysis.setup.LocalSpeechAdapter") as adapter:
            manager.adapter_factory()()
        self.assertEqual(adapter.call_args.kwargs["backend"], "torch")
        self.assertEqual(adapter.call_args.kwargs["device"], "cuda")

    def _failing_trial(self, _python, _model, _cancel) -> None:
        raise ASRSetupError("asr_device_trial_failed")

    def _processor_release(self):
        (self.root / "asr-runtime-windows-cpu.txt").write_text("example==1.0\n", encoding="utf-8")
        return replace(WINDOWS_CPU_RELEASE, revision="fixed-test-revision", files=self.model_files)

    def test_a_card_that_fails_its_trial_gives_way_to_the_processor(self) -> None:
        data = self.root / "data"
        manager = self.manager(trial=self._failing_trial, fallback=self._processor_release())
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.READY)
        self.assertEqual(manager.release.name, "qwen3-asr-0.6b-torch-cpu-v1")
        self.assertFalse((data / "asr" / "qwen3-asr-1.7b-torch-cuda-v1").exists())
        self.assertEqual(gpu_trial_failed(data), "asr_device_trial_failed")
        self.assertEqual(manager.gpu_fallback_reason, "asr_device_trial_failed")
        # From then on "auto" sets up the processor's recognizer without trying the card again.
        self.assertIs(choose_release(data, "Windows", "AMD64", gpu=GpuCheck(True, "ok")), WINDOWS_CPU_RELEASE)
        with mock.patch("clipen.analysis.setup.LocalSpeechAdapter") as adapter:
            manager.adapter_factory()()
        self.assertEqual(adapter.call_args.kwargs["device"], "cpu")

    def test_a_person_who_chose_the_card_hears_that_it_failed(self) -> None:
        data = self.root / "data"
        data.mkdir(parents=True, exist_ok=True)
        (data / "settings.json").write_text(json.dumps({"speech_device": "gpu"}), encoding="utf-8")
        manager = self.manager(trial=self._failing_trial, fallback=self._processor_release())
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.FAILED)
        self.assertEqual(manager.status().error_code, "asr_gpu_unusable")
        self.assertIsNone(gpu_trial_failed(data))
        # Nothing of the failed install is left to be taken for a working one.
        self.assertFalse((data / "asr" / "qwen3-asr-1.7b-torch-cuda-v1").exists())
        again = self.manager(trial=self._failing_trial, fallback=self._processor_release())
        self.assertEqual(again.status().state, ASRSetupState.SETUP_REQUIRED)

    def test_without_a_pinned_processor_release_the_card_failure_is_said(self) -> None:
        manager = self.manager(trial=self._failing_trial, fallback=replace(WINDOWS_CPU_RELEASE, files=()))
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.FAILED)
        self.assertEqual(manager.status().error_code, "asr_gpu_unusable")

    def test_the_worker_s_last_error_says_why_the_card_failed(self) -> None:
        holder = {}

        def trial(_python, _model, _cancel):
            manager = holder["manager"]
            with manager._lock:
                manager._diagnostic_lines = (
                    "Traceback (most recent call last):",
                    "OSError: [WinError 126] cudnn missing",
                )
            raise ASRSetupError("asr_device_trial_failed")

        manager = holder["manager"] = self.manager(trial=trial, fallback=self._processor_release())
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.READY)
        self.assertIn("WinError 126", manager.gpu_fallback_reason)
        self.assertIn("WinError 126", gpu_trial_failed(self.root / "data"))

    def test_the_card_is_tried_before_the_install_is_put_in_place(self) -> None:
        seen = []
        manager = self.manager(
            trial=lambda python, model, _cancel: seen.append(
                (model.parent.name.startswith(".partial-"), model.is_dir())
            )
        )
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.READY)
        self.assertEqual(seen, [(True, True)])

    def test_the_card_is_tried_once_it_is_installed(self) -> None:
        tried = []
        manager = self.manager(trial=lambda python, model, _cancel: tried.append(model.name))
        manager.start_install(NOTICE_VERSION)
        self._wait(manager, ASRSetupState.READY)
        self.assertEqual(tried, ["model"])

    # Moving the setup's own contract is covered by the Mac tests; these do not depend on the system.
    test_successful_upgrade_removes_only_known_superseded_releases = None
    test_runtime_environment_copies_python_and_installs_only_pinned_binaries = None


class TorchAdapterTests(unittest.TestCase):
    def test_the_worker_is_told_how_to_run_only_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / "model"
            model.mkdir()
            snapshot = LocalModelSnapshot("qwen3-asr-1.7b", "rev", model, "0" * 64)
            mac = LocalSpeechAdapter(Path(sys.executable), snapshot)
            windows = LocalSpeechAdapter(Path(sys.executable), snapshot, backend="torch", device="cpu")
            other = LocalSpeechAdapter(Path(sys.executable), snapshot, worker=Path(__file__))
        # The worker is the one of the model's family, whichever that is.
        self.assertEqual((mac.worker.name, other.worker), ("qwen_worker.py", Path(__file__).resolve()))
        self.assertEqual(mac._worker_command("--serve", model)[3:], ("--model", str(model)))
        self.assertEqual(windows._worker_command("--serve", model)[-4:], ("--backend", "torch", "--device", "cpu"))
        with self.assertRaises(ValueError):
            LocalSpeechAdapter(Path(sys.executable), snapshot, backend="onnx")


class TorchWorkerTests(unittest.TestCase):
    def test_the_worker_serves_a_request_with_pytorch_and_writes_traditional_text(self) -> None:
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy lives in the separately installed speech runtime")
        calls: list[object] = []
        backend = types.ModuleType("qwen_torch")
        backend.load = lambda model, device, model_type: calls.append(("load", device)) or "runtime"

        def transcribe(runtime, audio, language, max_new_tokens, context=""):
            calls.append(("transcribe", runtime, language))
            return "今天天氣很好", [0.95] * 6, True, None, 1.0, []

        backend.transcribe = transcribe
        opencc = types.ModuleType("opencc")
        opencc.OpenCC = lambda _config: types.SimpleNamespace(convert=lambda text: text.replace("氣", "氣"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audio = root / "speech.wav"
            with wave.open(str(audio), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(16_000)
                samples = (int(9000 * math.sin(2 * math.pi * 220 * n / 16_000)) for n in range(3 * 16_000))
                out.writeframes(b"".join(struct.pack("<h", value) for value in samples))
            output = root / "result.json"
            output.touch()
            request = {"audio": str(audio), "output": str(output), "language": "zh", "initial_prompt": None}
            stdin = types.SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode() + b"\n"))
            responses: list[dict] = []
            with (
                mock.patch.dict(sys.modules, {"qwen_torch": backend, "opencc": opencc}),
                mock.patch.object(qwen_worker, "_backend", "torch"),
                mock.patch.object(qwen_worker, "_device", "cuda"),
                mock.patch.object(qwen_worker, "_response", responses.append),
                mock.patch.object(sys, "stdin", stdin),
            ):
                self.assertEqual(qwen_worker._serve(root), 0)
            result = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(calls[0], ("load", "cuda"))
        self.assertIn(("transcribe", "runtime", "Chinese"), calls)
        self.assertEqual(responses[0]["speech_runtime"], "qwen-asr")
        self.assertEqual(responses[-1], {"type": "result", "ok": True})
        self.assertEqual(result["segments"][0]["text"], "今天天氣很好")

    def test_the_trial_loads_the_model_on_its_device_and_recognises_one_second(self) -> None:
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy lives in the separately installed speech runtime")
        calls: list[object] = []
        backend = types.ModuleType("qwen_torch")
        backend.load = lambda model, device, model_type: calls.append(("load", device)) or "runtime"
        backend.transcribe = lambda runtime, audio, language, tokens: (
            calls.append(("heard", len(audio))) or ("", [], True, None, 1.0)
        )
        backend.version = lambda device: f"torch-{device}"
        responses: list[dict] = []
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(sys.modules, {"qwen_torch": backend}),
            mock.patch.object(qwen_worker, "_backend", "torch"),
            mock.patch.object(qwen_worker, "_device", "cuda"),
            mock.patch.object(qwen_worker, "_response", responses.append),
        ):
            self.assertEqual(qwen_worker._trial(Path(directory)), 0)
        self.assertEqual(calls, [("load", "cuda"), ("heard", 16_000)])
        self.assertEqual(responses, [{"speech_trial": "torch-cuda"}])

    def test_a_pytorch_model_folder_must_hold_only_regular_files_with_a_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory)
            (model / "model.safetensors").write_bytes(b"weights")
            with self.assertRaises(ValueError):
                qwen_worker._model_files(model)
            (model / "config.json").write_text("{}", encoding="utf-8")
            qwen_worker._model_files(model)
            mac_setup.symlink_or_skip(self, model / "linked", model / "config.json")
            with self.assertRaises(ValueError):
                qwen_worker._model_files(model)


if __name__ == "__main__":
    unittest.main()
