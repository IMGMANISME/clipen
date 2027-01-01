"""Small stand-ins of the footage: made once, used for looking, never for the film."""

import os
import sqlite3
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
from production_fixture import ProductionFixture

from clipen.analysis.transcription import TranscriptionResult, TranscriptSegment, TranscriptWord
from clipen.editing.source_cards import describe_sound, per_second, pick, read_card, read_speech, reference_level
from clipen.editing.source_proxies import SourceProxies, _codecs, proxy_for, small_copy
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

    def test_a_look_in_passing_gets_the_small_copy_and_nothing_is_made_for_it(self):
        projects, version = self.fixture.projects, "av_" + "5" * 32
        folder = Path(projects.root) / self.project_id / "proxies"
        self.assertIsNone(small_copy(projects, self.project_id, version))
        self.assertFalse(folder.exists())
        folder.mkdir()
        (folder / f"{version}-1.mp4").write_bytes(b"small")
        # Until the note beside it is written the copy is not whole.
        self.assertIsNone(small_copy(projects, self.project_id, version))
        (folder / f"{version}-1.json").write_text('{"width": 960, "start_seconds": 0}')
        self.assertEqual(small_copy(projects, self.project_id, version), folder / f"{version}-1.mp4")
        for other in ("av_" + "6" * 32, "*", "../" + version, ""):
            self.assertIsNone(small_copy(projects, self.project_id, other), other)

    def test_each_source_gets_a_card_and_its_speech_from_one_read_of_the_original(self):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=10"]
            + ["-f", "lavfi", "-i", "sine=frequency=440:duration=10", "-c:v", "libx264", "-preset", "ultrafast"]
            + ["-pix_fmt", "yuv420p", "-c:a", "aac", str(self.source)],
            check=True,
        )
        source, opened = self.source, []

        class Media:
            def open(self, *args):
                opened.append(args)
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (1,), (0,))

        heard = []

        class Recogniser:
            def transcribe(self, audio, output, *, language, cancel):
                heard.append(
                    (audio.sample_rate, audio.channels, round(audio.frame_count / audio.sample_rate), language)
                )
                return TranscriptionResult(
                    language,
                    "大家好\n應該吧",
                    (
                        TranscriptSegment(
                            16000, 48000, "大家好", None, (TranscriptWord(16000, 48000, "大家好", "0.93"),), "zh"
                        ),
                        TranscriptSegment(
                            48000, 64000, "應該吧", None, (TranscriptWord(48000, 64000, "應該吧", "0.64"),), "ja"
                        ),
                    ),
                )

            def close(self):
                heard.append("closed")

        self.tools.media = Media()
        proxies = SourceProxies(self.fixture.projects, self.tools.media, lambda: (lambda **options: Recogniser(), {}))
        try:
            proxies.prepare(self.project_id)
        finally:
            proxies.close()
        # The stand-in and the sound for the card and the speech come from a single read of the original.
        self.assertEqual(len(opened), 1)
        self.assertEqual(heard, [(16000, 1, 10, "auto"), "closed"])
        card = read_card(self.fixture.projects, self.project_id, self.fixture.version_id, 0)
        self.assertEqual(len(card[0]["times"]), 3)
        self.assertIn(len(card[0]["levels"]), (10, 11))  # the sound track may run a moment past the picture
        with Image.open(card[1]) as strip:
            self.assertEqual(strip.size, (960, 180))
        self.assertEqual(
            read_speech(self.fixture.projects, self.project_id, self.fixture.version_id, 0),
            [(1.0, 3.0, "大家好", False, "zh"), (3.0, 4.0, "應該吧", True, "ja")],
        )
        cards = Path(self.fixture.projects.root) / self.project_id / "cards"
        self.assertEqual(list(cards.glob("*.wav")), [])
        # A second pass keeps what is made.
        proxies = SourceProxies(self.fixture.projects, self.tools.media, lambda: (lambda **options: Recogniser(), {}))
        try:
            proxies.prepare(self.project_id)
        finally:
            proxies.close()
        self.assertEqual(len(opened), 1)

    def test_the_same_footage_in_another_project_is_not_prepared_again(self):
        self.proxies.prepare(self.project_id)
        other = ProductionFixture()
        other.setUp()
        try:
            root = Path(self.fixture.projects.root)
            there = root / other.project.project_id
            if there.exists():
                there = root / ("prj_" + "0" * 32)
            os.replace(Path(other.projects.root) / other.project.project_id, there)
            with mock.patch("clipen.editing.source_proxies._build", side_effect=AssertionError("made again")):
                from clipen.editing.source_sharing import borrow

                for folder in ("proxies", "cards"):
                    (there / folder).mkdir(exist_ok=True)
                self.assertEqual(borrow(self.fixture.projects, there.name), 1)
                self.assertEqual(borrow(self.fixture.projects, there.name), 0)
            name = f"{self.fixture.version_id}-0"
            self.assertEqual(
                sorted(p.name for folder in ("proxies", "cards") for p in (there / folder).iterdir()),
                sorted([f"{name}.json", f"{name}.mp4", f"{name}.jpg", f"{name}.json"]),
            )
            # Each project has files of its own, so changing or deleting one never reaches the other.
            for folder in ("proxies", "cards"):
                self.assertEqual({p.stat().st_nlink for p in (there / folder).iterdir()}, {1})
            # Footage that only has the same name is another file.
            with sqlite3.connect(there / "project.sqlite3") as database:
                database.execute("PRAGMA ignore_check_constraints=1")
                database.execute("UPDATE asset_versions SET size_bytes=size_bytes+1")
            for path in (*(there / "proxies").iterdir(), *(there / "cards").iterdir()):
                path.unlink()
            self.assertEqual(borrow(self.fixture.projects, there.name), 0)
        finally:
            other.tearDown()

    def test_cards_show_more_frames_for_longer_footage_where_the_picture_changes(self):
        self.assertEqual(pick([], 0.1), [0.0])
        self.assertEqual(len(pick([0.0] * 20, 10)), 3)
        self.assertEqual(len(pick([0.0] * 480, 240)), 12)
        # A cut at 6 s in a still 12 s shot: the frame just after it is shown.
        changes = [0.0] * 24
        changes[12] = 0.5
        self.assertIn(6.5, pick(changes, 12))
        # Only what stands out against the footage's usual level is worth words.
        self.assertEqual(per_second([-20.0, -20.0, -60.0]), [-20, -60])
        self.assertEqual(reference_level([{"levels": [-40, -30, -35]}, {"levels": None}]), -35)
        self.assertEqual(describe_sound(None, -35), "no sound track")
        self.assertEqual(describe_sound([-35] * 10, -35), "ordinary")
        # A shout 12 dB over the usual level, with a one-second dip inside, is one loud stretch;
        # three near-silent seconds are named, a single quiet second is not.
        levels = [-35, -23, -40, -22, -60, -35, -35, -70, -70, -70]
        self.assertEqual(describe_sound(levels, -35), "loud 1-4s; near silent 7-10s")

    def test_only_the_encoder_differs_between_systems(self):
        from clipen.rendering import hardware

        with mock.patch.object(hardware, "encoder", return_value=None):
            mac, everywhere = _codecs("darwin"), _codecs("linux")
            plain_windows = _codecs("win32")
        self.assertEqual(mac[-1], everywhere[0])
        self.assertIn("h264_videotoolbox", mac[0][1])
        self.assertEqual(len(everywhere), 1)
        self.assertEqual(plain_windows, everywhere)
        # Windows with a graphics card that encodes uses it first, then the same software encode.
        with mock.patch.object(hardware, "encoder", return_value="h264_qsv"):
            windows = _codecs("win32")
        self.assertEqual(windows[0], ([], ["-c:v", "h264_qsv", "-b:v", "1500k", "-pix_fmt", "yuv420p"]))
        self.assertEqual(windows[-1], everywhere[0])


if __name__ == "__main__":
    unittest.main()
