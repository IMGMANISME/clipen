"""Cutout on Windows: the ONNX build of SAM 2.1 tiny, installed and run the way the Mac's Core ML one is."""

import hashlib
import io
import json
import sys
import tempfile
import threading
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from clipen import cutout_release, places
from clipen.editing import cutout, cutout_setup
from clipen.local_models.catalog import newest, using


class WindowsCutoutSetupTests(unittest.TestCase):
    def test_every_onnx_file_is_pinned_by_size_and_digest(self) -> None:
        files = newest("cutout", "windows").files
        self.assertEqual(len(files), 4)
        self.assertTrue(all(size > 0 and len(digest) == 64 for _, size, digest in files))

    def test_windows_installs_the_onnx_build_in_its_own_folder(self) -> None:
        with patch.object(places, "WINDOWS", True):
            self.assertTrue(cutout_setup.supported())
            self.assertEqual(cutout.backend(), "onnx")
            self.assertEqual(cutout_setup.root_for(Path("data")).name, "sam2.1-tiny-onnx-v1")
            release = cutout_release.release_for()
        self.assertEqual(release.repository, "onnx-community/sam2.1-hiera-tiny-ONNX")
        self.assertIn("onnxruntime-directml==1.24.4", release.packages)
        self.assertEqual(
            release.url("vision_encoder.onnx"),
            f"https://huggingface.co/onnx-community/sam2.1-hiera-tiny-ONNX/resolve/{release.revision}"
            "/onnx/vision_encoder.onnx",
        )

    def test_a_mac_keeps_the_core_ml_build(self) -> None:
        with patch.object(places, "WINDOWS", False), patch.object(sys, "platform", "darwin"):
            self.assertTrue(cutout_setup.supported())
            self.assertEqual(cutout.backend(), "coreml")
            self.assertEqual(cutout_setup.root_for(Path("data")).name, "sam2.1-tiny-coreml-v1")
            # As installs made before this list existed wrote it, so they are still taken for ready.
            self.assertEqual(
                cutout_release.release_for().receipt,
                {
                    "model": "apple/coreml-sam2.1-tiny",
                    "revision": "39ae0a8a83e5e6cd196e804bf7cccc5f8171f306",
                    "runtime": ["coremltools==9.0", "numpy==2.2.6", "pillow==12.3.0"],
                },
            )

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
        files = tuple((name, len(data), hashlib.sha256(data).hexdigest()) for name, data in contents.items())
        asked = []

        def download(request, timeout):
            asked.append(request.full_url)
            return io.BytesIO(contents[request.full_url.rsplit("/", 1)[1]])

        def build_runtime(destination, cancel, packages):
            # A runtime made on the Python running now, as venv makes one.
            python = places.venv_python(destination)
            python.parent.mkdir(parents=True)
            python.write_text("")
            base = Path(getattr(sys, "_base_executable", sys.executable)).parent
            (destination / "pyvenv.cfg").write_text(f"home = {base}\n", encoding="utf-8")

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(places, "WINDOWS", True),
            using(replace(newest("cutout", "windows"), files=files)),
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
            using(replace(newest("cutout", "windows"), files=(("vision_encoder.onnx", 3, "0" * 64),))),
            patch.object(cutout_setup, "_build_runtime", lambda destination, cancel, packages: None),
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


class QuestionsTests(unittest.TestCase):
    def test_one_body_is_asked_about_twice_in_its_own_part_of_the_picture_looked_at_once(self) -> None:
        import numpy as np
        from PIL import Image

        from clipen.editing import cutout_worker

        looks, asked = [], []

        class Fake:
            def __init__(self, _model):
                pass

            def look(self, picture):
                looks.append(picture.size)
                return "seen"

            def masks(self, picture, box, points, labels, seen=None):
                asked.append((seen, box, len(points), labels))
                odds = np.full((1, 1, 3, 256, 256), -2.0, np.float32)
                odds[0, 0, 1, 64:192, 64:192] = 3.0
                return np.float32([[[0.2, 0.9, 0.4]]]), odds

        def run(command, cancel, timeout):
            with patch.object(cutout_worker, "Sam", Fake), patch.object(cutout_worker.sys, "argv", ["w", command[-1]]):
                cutout_worker.main()

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(places, "WINDOWS", False),
            patch.object(cutout_setup, "verified_runtime", lambda root: (Path("python"), Path("model"))),
            patch("clipen.finishing.audio.run_process", run),
        ):
            picture = Path(directory) / "a.png"
            Image.new("RGB", (640, 360)).save(picture)
            one = {"picture": str(picture), "crop": [100, 50, 300, 250], "box": [0.2, 0.2, 0.4, 0.6]}
            one |= {"include": [[0.3, 0.4]], "exclude": [[0.45, 0.5]]}
            both = [{**one, "again": True}, {**one, "again": False}]
            made = cutout.run_ask(Path(directory), both, Path(directory) / "answers.npz", threading.Event())
        self.assertEqual(looks, [(200, 200)] * 2)
        self.assertEqual([a[0] for a in asked], ["seen"] * 3)
        self.assertAlmostEqual(asked[0][1][0], (0.2 * 640 - 100) / 200)
        self.assertAlmostEqual(asked[1][1][0], 0.25 - 0.03)
        self.assertEqual([a[3][-1] for a in asked], [0, 0, 0])
        self.assertEqual((made[0]["crop"], made[0]["odds"].shape), ([100, 50, 300, 250], (3, 256, 256)))
        self.assertEqual((float(made[1]["odds"][1, 100, 100]), float(made[1]["odds"][1, 10, 10])), (3.0, -2.0))


class OnnxWorkerTests(unittest.TestCase):
    """Run with the cutout runtime's numpy and Pillow; ONNX Runtime itself is a stand-in."""

    def setUp(self) -> None:
        try:
            import numpy  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("numpy lives in the separately installed cutout runtime")

    def fake_runtime(self, failing_device=None, size=1024, maps=3):
        import numpy as np

        calls = []

        class Session:
            def __init__(self, path, options, providers):
                self.name = Path(path).name
                self.device = "dml" if providers[0] == "DmlExecutionProvider" else "cpu"
                calls.append(("open", self.name, self.device))

            def get_inputs(self):
                if "vision_encoder" in self.name:
                    return [types.SimpleNamespace(name="pixel_values", shape=["batch", 3, size, size])]
                named = [f"image_embeddings.{n}" for n in reversed(range(maps))]
                return [types.SimpleNamespace(name=name, shape=[]) for name in ("input_points", *named)]

            def run(self, _names, feeds):
                calls.append(("run", self.name, self.device, {k: getattr(v, "shape", None) for k, v in feeds.items()}))
                if self.device == failing_device:
                    raise RuntimeError("device lost")
                if "vision_encoder" in self.name:
                    return [np.zeros((1, n + 1, 1, 1)) for n in range(maps)]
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

    def run_worker(self, module, include=(), prefix=""):
        from PIL import Image

        from clipen.editing import cutout_worker

        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"onnxruntime": module}):
            root = Path(directory)
            for name in ("vision_encoder.onnx", "vision_encoder.onnx_data", "prompt_encoder_mask_decoder.onnx"):
                (root / f"{prefix}{name}").write_bytes(b"model")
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
        encoder = next(call[3] for call in runs if call[1] == "vision_encoder.onnx")
        self.assertEqual(encoder["pixel_values"], (1, 3, 1024, 1024))

    def test_the_next_version_of_the_family_is_run_as_its_own_files_describe_it(self) -> None:
        module, calls = self.fake_runtime(size=512, maps=4)
        result, _ = self.run_worker(module, include=[(0.5, 0.5)], prefix="sam9_")
        self.assertIsNotNone(result["bbox"])
        encoder = next(call[3] for call in calls if call[:2] == ("run", "sam9_vision_encoder.onnx"))
        decoder = next(call[3] for call in calls if call[:2] == ("run", "sam9_prompt_encoder_mask_decoder.onnx"))
        self.assertEqual(encoder["pixel_values"], (1, 3, 512, 512))
        self.assertEqual([decoder[f"image_embeddings.{n}"][1] for n in range(4)], [1, 2, 3, 4])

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
