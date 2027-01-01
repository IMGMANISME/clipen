"""Captions broken into lines, and voices heard over the music."""

import math
import shutil
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from production_fixture import PRODUCTION, ProductionFixture

from clipen.domain import (
    ClipSource,
    EditTimeline,
    MediaClip,
    Rational,
    SourceSpan,
    Track,
    TrackKind,
)
from clipen.editing import caption_lines, film_checks, program_audio

SPAN = lambda start, seconds: SourceSpan(
    "av_" + "a" * 32, 0, str(round(start * 90000)), str(round((start + seconds) * 90000)), Rational(1, 90000)
)


def film(lengths, *, effects=None, graphics=()):
    """A 30 fps film of shots this many seconds long, each from its own stretch of one source."""
    clips, at = [], 0
    for n, seconds in enumerate(lengths):
        frames = round(seconds * 30)
        clips.append(
            MediaClip(
                f"shot-{n + 1}",
                at,
                frames,
                source=ClipSource(SPAN(n * 40, seconds)),
                effects=tuple((effects or {}).get(n + 1, ())),
            )
        )
        at += frames
    tracks = [Track("video-main", TrackKind.VIDEO, tuple(clips))]
    if graphics:
        tracks.append(Track("program-components", TrackKind.TITLE, tuple(graphics)))
    return EditTimeline(
        "production_" + "a" * 32,
        "prj_" + "a" * 32,
        None,
        None,
        None,
        Rational(30, 1),
        1280,
        720,
        at,
        tuple(tracks),
        production_session_id="editrun_" + "a" * 32,
    )


class CaptionLineTests(unittest.TestCase):
    def test_commas_and_full_stops_go_and_everything_that_changes_a_line_stays(self):
        for said, shown in (
            ("我很想拍照，可以嗎？", "我很想拍照 可以嗎？"),
            ("今天天氣很好。", "今天天氣很好"),
            ("他說「好，走吧！」", "他說「好 走吧！」"),
            ("等一下……真的嗎？", "等一下……真的嗎？"),
            ("一共 1,000 元，很便宜。", "一共 1,000 元 很便宜"),
            ("大概 3.5 公里。", "大概 3.5 公里"),
            ("我們去 Starbucks.", "我們去 Starbucks"),
            ("Well, that was fun.", "Well, that was fun."),
            ("すごい、きれい。", "すごい きれい"),
        ):
            with self.subTest(said):
                self.assertEqual(caption_lines.shown_line(said), shown)

    def test_a_short_question_stays_one_line(self):
        self.assertEqual(len(caption_lines.pages("我很想拍照，可以嗎？", 18)), 1)


def tone(path, spans, seconds, level):
    """A stereo PCM16 wav: a 440 Hz tone at level dBFS RMS inside each span, silence outside."""
    peak = 32767 * 10 ** (level / 20) * math.sqrt(2)
    samples = array("h")
    for n in range(round(seconds * 48000)):
        at = n / 48000
        value = round(peak * math.sin(2 * math.pi * 440 * at)) if any(a <= at < b for a, b in spans) else 0
        samples.extend((value, value))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2), out.setsampwidth(2), out.setframerate(48000)
        out.writeframes(samples.tobytes())


class VoiceAndMusicTests(ProductionFixture, unittest.TestCase):
    def test_the_music_comes_down_as_far_as_each_sentence_needs(self):
        with tempfile.TemporaryDirectory() as folder:
            camera, song = Path(folder) / "camera.wav", Path(folder) / "song.wav"
            tone(camera, [(1, 3)], 6, -30)
            tone(song, [(0, 6)], 6, -20)
            levels = program_audio.measure_stem(camera, 0.1), program_audio.measure_stem(song, 0.1)
        # The voice sits 10 dB under the song and has to end up 8 dB over it.
        self.assertEqual(program_audio.attenuations([(1.0, 3.0)], *levels), [18.0])
        # Nobody to be heard over: the song gives way by the least it ever does.
        self.assertEqual(program_audio.attenuations([(4.0, 5.0)], *levels), [7.0])

    def test_the_music_stays_down_through_a_pause_in_a_sentence(self):
        run, tools = self.create_tools(production={**PRODUCTION, "skill_id": "clipen-travel-vlog"})
        with (
            patch.object(program_audio, "dialogue_regions", return_value=[(1.0, 1.4)]),
            patch.object(film_checks, "heard_speech", return_value=[(1.0, 2.2), (2.9, 4.0), (6.0, 7.0)]),
        ):
            regions, basis = program_audio.voice_regions(
                self.projects, self.project.project_id, SimpleNamespace(production_session_id=run.run_id)
            )
        self.assertEqual((regions, basis), ([(1.0, 4.0), (6.0, 7.0)], "whole_sentences"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_each_sentence_gets_its_own_depth_in_the_mix(self):
        import subprocess

        with tempfile.TemporaryDirectory() as folder:
            song, out = Path(folder) / "song.wav", Path(folder) / "out.wav"
            tone(song, [(0, 10)], 10, -20)
            gain = program_audio.duck_expression(
                [(2.0, 4.0), (6.0, 8.0)], attenuation_db=[18.0, 9.0], attack=0.25, release=0.6
            )
            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(song), "-af", f"volume='{gain}':eval=frame", str(out)], check=True
            )
            windows = program_audio.measure_stem(out)["window_rms_dbfs"]
        self.assertAlmostEqual(windows[1], -20, delta=0.5)
        self.assertAlmostEqual(windows[5], -38, delta=0.5)
        self.assertAlmostEqual(windows[13], -29, delta=0.5)
        self.assertAlmostEqual(windows[19], -20, delta=0.5)


if __name__ == "__main__":
    unittest.main()
