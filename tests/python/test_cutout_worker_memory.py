import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch


class CutoutWorkerMemoryTests(unittest.TestCase):
    def test_follow_keeps_only_a_few_frames_waiting_to_be_written(self) -> None:
        """Frames are found faster than they are encoded; the frames waiting to be written stay bounded."""
        try:
            import numpy as np
            from PIL import Image
        except ImportError:
            self.skipTest("numpy lives in the separately installed cutout runtime")
        from clipen.editing import cutout_worker

        class FakeSam:
            def __init__(self, _folder) -> None:
                pass

            def masks(self, picture, box, points, labels):
                logits = np.full((1, 1, 1, 32, 32), -1.0, np.float32)
                logits[0, 0, 0, 8:24, 8:24] = 1.0
                return np.array([[[0.9]]], np.float32), logits

        waiting = 0
        most = 0
        lock = threading.Lock()

        def slow_save(picture, output, single):
            nonlocal waiting
            time.sleep(0.05)
            picture.save(output, "PNG")
            with lock:
                waiting -= 1

        real_submit = None

        def counted_submit(self, fn, *args, **kwargs):
            nonlocal waiting, most
            with lock:
                waiting += 1
                most = max(most, waiting)
            return real_submit(self, fn, *args, **kwargs)

        from concurrent.futures import ThreadPoolExecutor

        real_submit = ThreadPoolExecutor.submit
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frames = 60
            pictures, outputs = [], []
            for n in range(frames):
                source = root / f"frame-{n:03d}.png"
                Image.new("RGB", (64, 64), (n, 80, 120)).save(source)
                pictures.append(str(source))
                outputs.append(str(root / f"out-{n:03d}.png"))
            request = root / "request.json"
            report = root / "report.json"
            request.write_text(
                json.dumps(
                    {
                        "model": str(root),
                        "pictures": pictures,
                        "outputs": outputs,
                        "box": [0.1, 0.1, 0.9, 0.9],
                        "report": str(report),
                    }
                )
            )
            with (
                patch.object(cutout_worker, "Sam", FakeSam),
                patch.object(cutout_worker, "save", slow_save),
                patch.object(ThreadPoolExecutor, "submit", counted_submit),
                patch.object(sys, "argv", ["cutout_worker", str(request)]),
            ):
                cutout_worker.main()

            self.assertEqual(len(json.loads(report.read_text())), frames)
            self.assertTrue(all(Path(output).is_file() for output in outputs))
        self.assertLessEqual(most, 13)


if __name__ == "__main__":
    unittest.main()
