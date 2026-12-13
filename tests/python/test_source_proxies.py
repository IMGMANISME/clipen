"""Small stand-ins of the footage: made once, used for looking, never for the film."""

import os
import subprocess
import unittest
from pathlib import Path

from production_fixture import ProductionFixture

from clipen.editing.source_proxies import SourceProxies, _codecs, proxy_for
from clipen.media import MediaPreview


def _make(path, source, *, seconds=10):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{source}:duration={seconds}"]
        + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


def _gray(path, seconds):
    """One frame as 64x36 grey bytes."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(path), "-frames:v", "1"]
        + ["-vf", "scale=64:36", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True,
        capture_output=True,
    ).stdout


def _distance(first, second):
    return sum(abs(a - b) for a, b in zip(first, second, strict=True)) / len(first)


class SourceProxyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        self.run, self.tools = self.fixture.create_tools(calls=20)
        self.source = Path(self.fixture.temporary.name) / "source.mp4"
        _make(self.source, "testsrc2=size=1280x720:rate=30")
        source, projects = self.source, self.fixture.projects

        class Media:
            def __init__(self):
                self.projects = projects

            def open(self, *args):
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (), (0,))

        self.tools.media = Media()
        self.proxies = SourceProxies(projects, self.tools.media)
        self.project_id = self.fixture.project.project_id

    def tearDown(self):
        self.proxies.close()
        self.tools.close_production()
        self.fixture.tearDown()

    def proxy(self):
        return proxy_for(self.fixture.projects, self.project_id, self.fixture.version_id, 0)

    def test_a_stand_in_shows_the_same_moment_as_the_original(self):
        folder = Path(self.fixture.projects.root) / self.project_id / "proxies"
        folder.mkdir()
        (folder / "ver_gone-0.mp4").write_bytes(b"left over")
        (folder / f"{self.fixture.version_id}-0.part.mp4").write_bytes(b"cut short")
        self.proxies.prepare(self.project_id)
        # Footage no longer in the project and copies cut short are cleared away.
        self.assertEqual(
            sorted(p.name for p in folder.iterdir()), [f"{self.fixture.version_id}-0.{e}" for e in ("json", "mp4")]
        )
        video, width, start = self.proxy()
        self.assertEqual((width, start), (960, 0.0))
        for seconds in (0.5, 4, 8.5):
            same = _distance(_gray(video, seconds), _gray(self.source, seconds))
            later = _distance(_gray(video, seconds), _gray(self.source, seconds + 0.2))
            self.assertLess(same, later / 2, seconds)
        # A second pass keeps the finished copy.
        stamp = video.stat().st_mtime_ns
        self.proxies.prepare(self.project_id)
        self.assertEqual(video.stat().st_mtime_ns, stamp)

    def test_looking_at_footage_reads_the_stand_in_or_else_the_original(self):
        self.proxies.prepare(self.project_id)
        video = self.proxy()[0]
        # Swap the copy for plain red, so what the AI sees says which file was read.
        _make(video.with_name("red.mp4"), "color=c=red:size=960x540:rate=30")
        os.replace(video.with_name("red.mp4"), video)

        def first_colour(**extra):
            sampled = self.fixture.call(
                self.tools,
                "sample_source",
                {"samples": [{"candidate_id": self.fixture.candidate, "offsets_seconds": [2]}], **extra},
            )
            return sampled.payload["samples"][0]["frames"][0]["scene"]["colors"][0]

        red = first_colour()
        self.assertGreater(int(red[1:3], 16), 200)
        self.assertLess(int(red[3:5], 16), 60)
        # Without a copy the original is read as before.
        video.unlink()
        self.assertNotEqual(first_colour(), red)

    def test_only_the_encoder_differs_between_systems(self):
        mac, everywhere = _codecs("darwin"), _codecs("win32")
        self.assertEqual(mac[-1], everywhere[0])
        self.assertIn("h264_videotoolbox", mac[0][1])
        self.assertEqual(len(everywhere), 1)


if __name__ == "__main__":
    unittest.main()
