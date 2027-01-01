"""What an editor does to the footage itself: name a shot by its place, move the camera over it, change its speed,
dissolve into the next, follow a place in it, and lay a page on the film the way ink, light or paint would lie."""

import shutil
import subprocess
import unittest

import numpy as np
from production_fixture import ProductionFixture

from clipen.editing import tracking
from clipen.rendering import blending, pace


class ShotToolTests(ProductionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        _, self.tools = self.create_tools(calls=200)
        self.call(
            self.tools,
            "replace_sequence",
            {
                "clips": [
                    {"candidate_id": self.candidate, "start_offset_seconds": at, "duration_seconds": 2}
                    for at in (0, 3, 6)
                ],
                "summary": "剪",
            },
        )

    def shot(self, n):
        return self.tools._video().items[n - 1]

    def seconds(self, shot):
        span = shot.source.span
        return (int(span.end_pts) - int(span.start_pts)) / 90000

    def test_no_picture_goes_through_opencvs_own_files(self):
        # On Windows they cannot open a path with Chinese in it, and say nothing when they fail.
        import re
        from pathlib import Path

        import clipen

        for path in Path(clipen.__file__).parent.rglob("*.py"):
            self.assertIsNone(re.search(r"cv2\.(imread|imwrite)\(", path.read_text(encoding="utf-8")), path)

    @staticmethod
    def folder():
        import tempfile

        return tempfile.TemporaryDirectory()


class PaceTests(unittest.TestCase):
    def test_the_footage_used_grows_with_the_speed(self):
        curve = [(0.0, 2.0), (0.5, 0.5), (1.0, 0.5)]
        self.assertAlmostEqual(float(pace.mean(curve)), 0.875)
        self.assertAlmostEqual(pace.footage_seconds(curve, 4, 4), 3.5, places=5)
        used = [pace.footage_seconds(curve, 4, at / 10) for at in range(41)]
        self.assertEqual(used, sorted(used))


def textured(width=640, height=360):
    import cv2

    noise = np.random.default_rng(7).integers(0, 255, (height // 4, width // 4), np.uint8)
    return cv2.GaussianBlur(cv2.resize(noise, (width, height), interpolation=cv2.INTER_CUBIC), (0, 0), 1.5)


class CameraTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_fast_move_blurs_one_picture_of_the_footage_at_a_time(self):
        from types import SimpleNamespace

        from clipen.rendering.camera import moving

        wide, high, count = 640, 360, 20
        timeline = SimpleNamespace(width=wide, height=high, frame_rate=SimpleNamespace(numerator=30, denominator=1))
        # Every frame of the footage has its bar in a place of its own.
        footage = np.zeros((count, high, wide), np.uint8)
        for n in range(count):
            footage[n, :, 30 * n + 10 : 30 * n + 22] = 255
        points = [
            {"at": 0, "zoom": 1, "x": 0.5, "y": 0.5, "rotate": 0},
            {"at": 1, "zoom": 2.2, "x": 0.5, "y": 0.5, "rotate": 0},
        ]
        chain = moving({"points": points}, count, timeline)
        self.assertIn("tmix", chain)
        made = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-s",
                f"{wide}x{high}",
                "-r",
                "30",
                "-i",
                "-",
            ]
            + ["-vf", f"null{chain},format=gray", "-f", "rawvideo", "-"],
            input=footage.tobytes(),
            capture_output=True,
            check=True,
        ).stdout
        made = np.frombuffer(made, np.uint8).reshape(-1, high, wide)
        self.assertEqual(len(made), count)
        for n in range(1, 15):
            lit = made[n, high // 2] > 12
            self.assertEqual(int((np.diff(lit.astype(int)) == 1).sum()) + int(lit[0]), 1, n)


class TrackingTests(unittest.TestCase):
    def test_a_wall_is_followed_to_within_a_pixel_and_does_not_tremble(self):
        import cv2

        wall, size = textured(), (640, 360)
        truth = [
            np.array([[1 + n * 0.002, 0.0006 * n, -1.7 * n], [0, 1 + n * 0.002, 0.9 * n], [1e-6 * n, 0, 1]])
            for n in range(24)
        ]
        frames = [cv2.warpPerspective(wall, m, size, borderMode=cv2.BORDER_REFLECT) for m in truth]
        marked = [(0.3, 0.3), (0.7, 0.3), (0.7, 0.7), (0.3, 0.7)]
        found = tracking.follow(frames, 0, "surface", marked)
        corners = np.array([(x * 640, y * 360) for x, y in marked])
        seen = np.array([tracking._moved(m, corners) for m in found])
        meant = np.array([tracking._moved(m, corners) for m in truth])
        self.assertLess(np.abs(seen - meant).max(), 1.0)
        self.assertLess(np.abs(np.diff(seen - meant, axis=0)).max(), 0.5)

    def test_a_place_with_nothing_to_hold_on_to_says_so(self):
        blank = [np.full((360, 640), 128, np.uint8)] * 3
        with self.assertRaises(tracking.Lost):
            tracking.follow(blank, 0, "surface", [(0.2, 0.2), (0.6, 0.2), (0.6, 0.6), (0.2, 0.6)])

    def test_what_passes_in_front_of_the_wall_is_told_from_the_wall(self):
        import cv2

        wall = cv2.cvtColor(textured() // 3 + 120, cv2.COLOR_GRAY2BGR)
        pictures = []
        for n in range(8):
            picture = wall.copy()
            cv2.rectangle(picture, (n * 60 - 80, 60), (n * 60, 320), (20, 30, 160), -1)
            pictures.append(picture)
        front = tracking.in_front(pictures, 0, [np.eye(3)] * 8, [(0.1, 0.1), (0.95, 0.1), (0.95, 0.95), (0.1, 0.95)])
        self.assertGreater(front[6][100:280, 290:350].mean(), 0.9)
        self.assertLess(front[6][100:280, 420:600].mean(), 0.05)


class BlendTests(unittest.TestCase):
    def test_paint_keeps_the_light_of_what_it_is_on_and_light_never_darkens(self):
        from PIL import Image

        under = np.full((90, 160, 3), 150, np.uint8)
        under[:, 80:] = 70  # the edge of a shadow runs down the wall
        film = Image.fromarray(under)
        page = Image.new("RGBA", (160, 90), (220, 40, 40, 255))
        painted = np.asarray(blending.over(film, page, "paint")).astype(int)
        self.assertGreater(painted[45, 78, 0], painted[45, 82, 0] + 15)
        shown = np.asarray(blending.over(film, Image.new("RGBA", (160, 90), (90, 80, 60, 255)), "screen")).astype(int)
        self.assertTrue((shown >= under.astype(int) - 1).all())
        shaded = np.asarray(blending.over(film, Image.new("RGBA", (160, 90), (90, 80, 60, 255)), "multiply"))
        self.assertTrue((shaded.astype(int) <= under.astype(int) + 1).all())

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_the_film_and_the_still_shown_while_designing_agree(self):
        import tempfile
        from pathlib import Path

        from PIL import Image

        rows = np.linspace(40, 210, 90).astype(np.uint8)
        film = Image.fromarray(np.repeat(np.repeat(rows[:, None, None], 160, 1), 3, 2))
        page = Image.new("RGBA", (160, 90), (0, 0, 0, 0))
        page.paste((200, 120, 60, 255), (40, 20, 120, 70))
        with tempfile.TemporaryDirectory() as folder:
            film.save(Path(folder) / "film.png"), page.save(Path(folder) / "page.png")
            for blend in ("multiply", "screen", "overlay", "soft_light", "paint", "blur"):
                with self.subTest(blend=blend):
                    chain = blending.filters(
                        "0:v", "1:v", 0, blend, 160, 90, "10", "trim=duration=0.1", (0, 0), "enable=1"
                    )
                    raw = subprocess.run(
                        ["ffmpeg", "-v", "error", "-loop", "1", "-t", "0.1", "-r", "10", "-i", f"{folder}/film.png"]
                        + ["-loop", "1", "-t", "0.1", "-r", "10", "-i", f"{folder}/page.png"]
                        + ["-filter_complex", ";".join(chain), "-map", "[film0]", "-frames:v", "1"]
                        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                        capture_output=True,
                        check=True,
                    ).stdout
                    drawn = np.frombuffer(raw, np.uint8).reshape(90, 160, 3).astype(int)
                    meant = np.asarray(blending.over(film, page, blend)).astype(int)
                    self.assertLess(np.abs(drawn - meant)[22:68, 42:118].mean(), 6)


if __name__ == "__main__":
    unittest.main()
