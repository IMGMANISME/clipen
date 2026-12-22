"""Cutout on Windows: the ONNX build of SAM 2.1 tiny, installed and run the way the Mac's Core ML one is."""

import hashlib
import io
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen import places
from clipen.editing import cutout, cutout_setup


class WindowsCutoutSetupTests(unittest.TestCase):
    def test_every_onnx_file_is_pinned_by_size_and_digest(self) -> None:
        self.assertEqual(set(cutout.ONNX_FILES), set(cutout_setup.ONNX_HASHES))
        self.assertEqual(len(cutout.ONNX_FILES), 4)
        self.assertTrue(all(len(digest) == 64 for digest in cutout_setup.ONNX_HASHES.values()))

    def test_windows_installs_the_onnx_build_in_its_own_folder(self) -> None:
        with patch.object(places, "WINDOWS", True):
            self.assertTrue(cutout_setup.supported())
            self.assertEqual(cutout.backend(), "onnx")
            self.assertEqual(cutout_setup.root_for(Path("data")).name, "sam2.1-tiny-onnx-v1")
            build = cutout_setup._build()
        self.assertEqual(build["model"], "onnx-community/sam2.1-hiera-tiny-ONNX")
        self.assertIn("onnxruntime-directml==1.24.4", build["packages"])
        self.assertEqual(
            build["url"]("vision_encoder.onnx"),
            f"https://huggingface.co/onnx-community/sam2.1-hiera-tiny-ONNX/resolve/{cutout.ONNX_REVISION}"
            "/onnx/vision_encoder.onnx",
        )

    def test_a_mac_keeps_the_core_ml_build(self) -> None:
        with patch.object(places, "WINDOWS", False), patch.object(sys, "platform", "darwin"):
            self.assertTrue(cutout_setup.supported())
            self.assertEqual(cutout.backend(), "coreml")
            self.assertEqual(cutout_setup.root_for(Path("data")).name, "sam2.1-tiny-coreml-v1")
            self.assertEqual(cutout_setup._build()["receipt"], cutout_setup.RECEIPT)

    def test_other_systems_are_told_cutout_is_not_supported(self) -> None:
        with patch.object(places, "WINDOWS", False), patch.object(sys, "platform", "linux"):
            with self.assertRaises(Exception) as raised:
                cutout_setup.install_runtime(Path("data"), threading.Event())
        self.assertEqual(raised.exception.code, "cutout_platform_unsupported")

    def test_windows_runtime_is_built_from_built_packages_with_the_scripts_python(self) -> None:
        commands = []
        with (
            patch.object(places, "WINDOWS", True),
            patch("venv.EnvBuilder.create"),
            patch("clipen.finishing.audio.run_process", lambda command, *_, **__: commands.append(command)),
        ):
            cutout_setup._build_runtime(Path("runtime"), threading.Event())
        (command,) = commands
        self.assertEqual(Path(command[0]), Path("runtime") / "Scripts/python.exe")
        self.assertIn("--only-binary=:all:", command)
        self.assertIn("onnxruntime-directml==1.24.4", command)
        self.assertNotIn("coremltools==9.0", command)

    def test_windows_install_downloads_checks_and_reuses_the_model(self) -> None:
        """The whole install with a stand-in model: downloaded from the onnx folder, checked against its
        digest, then found ready the next time."""
        contents = {"vision_encoder.onnx": b"encoder", "prompt_encoder_mask_decoder.onnx": b"decoder"}
        files = {name: len(data) for name, data in contents.items()}
        hashes = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()}
        asked = []

        def download(request, timeout):
            asked.append(request.full_url)
            return io.BytesIO(contents[request.full_url.rsplit("/", 1)[1]])

        def build_runtime(destination, cancel):
            # A runtime made on the Python running now, as venv makes one.
            python = places.venv_python(destination)
            python.parent.mkdir(parents=True)
            python.write_text("")
            base = Path(getattr(sys, "_base_executable", sys.executable)).parent
            (destination / "pyvenv.cfg").write_text(f"home = {base}\n", encoding="utf-8")

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(places, "WINDOWS", True),
            patch.object(cutout_setup, "ONNX_FILES", files),
            patch.object(cutout_setup, "ONNX_HASHES", hashes),
            patch.object(cutout_setup, "_build_runtime", build_runtime),
            patch("urllib.request.urlopen", download),
        ):
            data = Path(directory)
            first = cutout_setup.install_runtime(data, threading.Event())
            again = cutout_setup.install_runtime(data, threading.Event())
            binding = cutout_setup.verified_runtime(cutout_setup.root_for(data))
        self.assertEqual(first["model"], "onnx-community/sam2.1-hiera-tiny-ONNX")
        self.assertFalse(first["reused"])
        self.assertTrue(again["reused"])
        self.assertTrue(all("/onnx/" in url for url in asked))
        self.assertEqual(len(asked), 2)
        self.assertIsNotNone(binding)
        self.assertEqual(binding[0].name, "python.exe")

    def test_a_download_that_fails_its_digest_is_refused(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(places, "WINDOWS", True),
            patch.object(cutout_setup, "ONNX_FILES", {"vision_encoder.onnx": 3}),
            patch.object(cutout_setup, "ONNX_HASHES", {"vision_encoder.onnx": "0" * 64}),
            patch.object(cutout_setup, "_build_runtime", lambda destination, cancel: None),
            patch("urllib.request.urlopen", lambda request, timeout: io.BytesIO(b"bad")),
        ):
            with self.assertRaises(Exception) as raised:
                cutout_setup.install_runtime(Path(directory), threading.Event())
            self.assertEqual(raised.exception.code, "cutout_download_invalid")
            # Nothing half-made is left to be taken for a ready model.
            self.assertFalse(cutout_setup.root_for(Path(directory)).exists())

    def test_the_worker_is_told_which_build_to_run_in_utf_8(self) -> None:
        seen = {}

        def run(command, cancel, timeout):
            seen["command"], seen["timeout"] = command, timeout
            request = json.loads(Path(command[-1]).read_text(encoding="utf-8"))
            seen["request"] = request
            Path(request["report"]).write_text(json.dumps({"bbox": [0.1, 0.1, 0.5, 0.5]}), encoding="utf-8")
            Path(request["output"]).write_bytes(b"png")

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(places, "WINDOWS", True),
            patch.object(cutout_setup, "verified_runtime", lambda root: (Path("python.exe"), Path("model"))),
            patch("clipen.finishing.audio.run_process", run),
        ):
            output = Path(directory) / "影格.png"
            cutout.run_cutout(Path(directory), Path("frame.jpg"), (0, 0, 1, 1), output, threading.Event())
        self.assertEqual(seen["command"][1:3], ["-X", "utf8"])
        self.assertEqual(seen["request"]["backend"], "onnx")
        self.assertEqual(seen["timeout"], 180)


class OnnxWorkerTests(unittest.TestCase):
    """Run with the cutout runtime's numpy and Pillow; ONNX Runtime itself is a stand-in."""

    def setUp(self) -> None:
        try:
            import numpy  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("numpy lives in the separately installed cutout runtime")

    def fake_runtime(self, failing_device=None):
        import numpy as np

        calls = []

        class Session:
            def __init__(self, path, options, providers):
                self.name = Path(path).name
                self.device = "dml" if providers[0] == "DmlExecutionProvider" else "cpu"
                calls.append(("open", self.name, self.device))

            def run(self, _names, feeds):
                calls.append(("run", self.name, self.device, {k: getattr(v, "shape", None) for k, v in feeds.items()}))
                if self.device == failing_device:
                    raise RuntimeError("device lost")
                if self.name == "vision_encoder.onnx":
                    return [np.zeros((1, 32, 256, 256)), np.zeros((1, 64, 128, 128)), np.zeros((1, 256, 64, 64))]
                masks = np.full((1, 1, 3, 256, 256), -1.0, np.float32)
                masks[0, 0, :, 64:192, 64:192] = 1.0
                return [np.array([[[0.5, 0.9, 0.7]]], np.float32), masks, None]

        module = types.SimpleNamespace(
            SessionOptions=lambda: types.SimpleNamespace(),
            ExecutionMode=types.SimpleNamespace(ORT_SEQUENTIAL="sequential"),
            InferenceSession=Session,
            get_available_providers=lambda: ["DmlExecutionProvider", "CPUExecutionProvider"],
        )
        return module, calls

    def run_worker(self, module, include=()):
        from PIL import Image

        from clipen.editing import cutout_worker

        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"onnxruntime": module}):
            root = Path(directory)
            source = root / "frame.png"
            Image.new("RGB", (64, 48), (200, 80, 40)).save(source)
            request = root / "request.json"
            report = root / "report.json"
            output = root / "out.png"
            request.write_text(
                json.dumps(
                    {
                        "model": str(root),
                        "backend": "onnx",
                        "picture": str(source),
                        "output": str(output),
                        "box": [0.1, 0.1, 0.9, 0.9],
                        "include": [list(point) for point in include],
                        "report": str(report),
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(sys, "argv", ["cutout_worker", str(request)]):
                cutout_worker.main()
            result = json.loads(report.read_text(encoding="utf-8"))
            size = Image.open(output).size
        return result, size

    def test_the_onnx_model_lifts_the_object_on_the_graphics_card(self) -> None:
        module, calls = self.fake_runtime()
        result, size = self.run_worker(module, include=[(0.5, 0.5)])
        self.assertEqual(size, (64, 48))
        self.assertEqual(result["score"], 0.9)
        self.assertIsNotNone(result["bbox"])
        runs = [call for call in calls if call[0] == "run"]
        self.assertTrue(all(call[2] == "dml" for call in runs))
        decoder = next(call[3] for call in runs if call[1] == "prompt_encoder_mask_decoder.onnx")
        self.assertEqual(decoder["input_points"], (1, 1, 1, 2))
        self.assertEqual(decoder["input_labels"], (1, 1, 1))
        self.assertEqual(decoder["input_boxes"], (1, 1, 4))

    def test_a_graphics_card_that_fails_hands_over_to_the_processor(self) -> None:
        module, calls = self.fake_runtime(failing_device="dml")
        result, _ = self.run_worker(module)
        self.assertIsNotNone(result["bbox"])
        self.assertIn(("open", "vision_encoder.onnx", "cpu"), calls)
        self.assertEqual([call[2] for call in calls if call[0] == "run"][-1], "cpu")

    def test_without_directml_it_runs_on_the_processor(self) -> None:
        module, calls = self.fake_runtime()
        module.get_available_providers = lambda: ["CPUExecutionProvider"]
        self.run_worker(module)
        self.assertTrue(all(call[2] == "cpu" for call in calls))


if __name__ == "__main__":
    unittest.main()
