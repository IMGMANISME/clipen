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
from clipen.analysis.transcription import LocalModelSnapshot, Qwen3ASRAdapter
from clipen.asr_release import (
    MAC_RELEASE,
    NOTICE_VERSION,
    WINDOWS_CPU_RELEASE,
    WINDOWS_GPU_RELEASE,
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
        with mock.patch("clipen.analysis.setup.Qwen3ASRAdapter") as adapter:
            manager.adapter_factory()()
        self.assertEqual(adapter.call_args.kwargs["backend"], "torch")
        self.assertEqual(adapter.call_args.kwargs["device"], "cuda")

    # Moving the setup's own contract is covered by the Mac tests; these do not depend on the system.
    test_successful_upgrade_removes_only_known_superseded_releases = None
    test_runtime_environment_copies_python_and_installs_only_pinned_binaries = None


class TorchAdapterTests(unittest.TestCase):
    def test_the_worker_is_told_how_to_run_only_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / "model"
            model.mkdir()
            snapshot = LocalModelSnapshot("qwen3-asr-1.7b", "rev", model, "0" * 64)
            mac = Qwen3ASRAdapter(Path(sys.executable), snapshot)
            windows = Qwen3ASRAdapter(Path(sys.executable), snapshot, backend="torch", device="cpu")
        self.assertEqual(mac._worker_command("--serve", model)[3:], ("--model", str(model)))
        self.assertEqual(windows._worker_command("--serve", model)[-4:], ("--backend", "torch", "--device", "cpu"))
        with self.assertRaises(ValueError):
            Qwen3ASRAdapter(Path(sys.executable), snapshot, backend="onnx")


class TorchWorkerTests(unittest.TestCase):
    def test_the_worker_serves_a_request_with_pytorch_and_writes_traditional_text(self) -> None:
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy lives in the separately installed speech runtime")
        calls: list[object] = []
        backend = types.ModuleType("qwen_torch")
        backend.load = lambda model, device: calls.append(("load", device)) or "runtime"

        def transcribe(runtime, audio, language, max_new_tokens):
            calls.append(("transcribe", runtime, language))
            return "今天天氣很好", [0.95] * 6, True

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
        self.assertEqual(responses[0]["qwen3_asr_runtime"], "qwen-asr-0.0.6-cuda")
        self.assertEqual(responses[-1], {"type": "result", "ok": True})
        self.assertEqual(result["segments"][0]["text"], "今天天氣很好")

    def test_a_pytorch_model_folder_must_hold_only_regular_files_with_a_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory)
            (model / "model.safetensors").write_bytes(b"weights")
            with self.assertRaises(ValueError):
                qwen_worker._torch_model_files(model)
            (model / "config.json").write_text("{}", encoding="utf-8")
            qwen_worker._torch_model_files(model)
            (model / "linked").symlink_to(model / "config.json")
            with self.assertRaises(ValueError):
                qwen_worker._torch_model_files(model)


if __name__ == "__main__":
    unittest.main()
