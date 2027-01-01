"""A film that has been cut reaches the person: whatever the camera wrote beside the picture, however long the film
is, and whether or not the AI is still there when its preview is done.

The footage is made here with what real cameras leave in a file: a timecode track of its own, chapters, a place,
HDR colours, no sound, a song with a cover."""

import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Bag
from unittest.mock import patch

from old_films import OldFilmTools

from clipen.editing import EditAgentRepository, program_audio
from clipen.editing.coordinator import EditAgentCoordinator
from clipen.media import InventoryRepository, MediaPreviewRepository
from clipen.media.probe import _parse_probe
from clipen.media.service import InventoryCoordinator
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError, ProjectRepository
from clipen.rendering import PreviewRenderRepository

SECONDS = 4
NEEDS = unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")


def ffmpeg(*command):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, command)], check=True)


def picture(rate="30"):
    return ["-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d={SECONDS}"]


def tone(pitch):
    return ["-f", "lavfi", "-i", f"sine={pitch}:r=48000:d={SECONDS},volume=0.3"]


QUICK = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"]


def film_like_a_camera(folder):
    """What cameras write, one file each."""
    about = folder / "about.txt"
    about.write_text(
        ";FFMETADATA1\nlocation=+35.3000+139.4800/\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=2000\ntitle=A\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=2000\nEND=4000\ntitle=B\n",
        encoding="utf-8",
    )
    ffmpeg(*picture("30000/1001"), *tone(440), "-timecode", "01:00:00:00", *QUICK, folder / "1-timecode.mov")
    # Some cameras' picture track does not say that the timecode is its own; FFmpeg then says it of the whole file.
    made = (folder / "1-timecode.mov").read_bytes()
    assert b"tref" in made
    (folder / "1-timecode.mov").write_bytes(made.replace(b"tref", b"free"))
    ffmpeg(
        *picture(), *tone(500), "-i", about, "-map", "0", "-map", "1", "-map_metadata", "2", *QUICK, folder / "2.mp4"
    )
    ffmpeg(*picture(), *QUICK, "-an", folder / "3-silent.mp4")
    ffmpeg(
        *picture(), *tone(600), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-c:a", "aac",
        "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", folder / "4-hdr.mov",
    )  # fmt: skip
    about.unlink()


def streams(path):
    said = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json", str(path)],
        capture_output=True,
        check=True,
    )
    return json.loads(said.stdout)


class RealFilm:
    """A project on real files with a cut of all of them under a song, as an AI leaves it."""

    def __init__(self, folder, shots=4):
        source = folder / "source"
        source.mkdir()
        film_like_a_camera(source)
        self.projects = ProjectRepository(folder / "projects")
        project = self.projects.create_project("request-project", "旅行")
        info = source.stat()
        project = self.projects.set_directory(
            project.project_id,
            "grant-source",
            "a" * 64,
            project.revision,
            DirectoryReference(
                DirectoryRole.SOURCE,
                str(source),
                str(source),
                "原片",
                info.st_dev,
                info.st_ino,
                "2026-10-20T00:00:00+00:00",
            ),
        )
        self.id = project.project_id
        footage = InventoryCoordinator(InventoryRepository(self.projects))
        looked = footage.start(self.id, "source-inventory", project.revision)
        while footage.repository.get_run(self.id, looked.run_id).state.value in {"queued", "running"}:
            time.sleep(0.05)
        self.repository = EditAgentRepository(self.projects)
        run, _ = self.repository.create_run(
            self.id,
            "request-edit-run",
            production={"skill_id": "travel-program", "intent": "剪成旅行影片"},
            max_tool_calls=200,
            max_preview_renders=20,
        )
        self.key = (self.id, run.run_id)
        self.tools = OldFilmTools(self.repository, *self.key)
        self.repository.activate(*self.key)
        rows = [s for s in self.tools._source_rows() if s["kind"] == "video"]
        self.footage = [r["display_name"] for r in rows]
        ranges = [
            {
                "version_id": r["version_id"],
                "stream_index": r["stream_index"],
                "start_offset_seconds": 0,
                "duration_seconds": 3.9,
                "description": r["display_name"],
            }
            for r in rows
        ]
        found = self.tools.call("register_source_range", {"ranges": ranges}).payload["candidates"]
        clips = [
            {
                "candidate_id": found[n % len(found)]["candidate"]["candidate_id"],
                "start_offset_seconds": n % 3,
                "duration_seconds": 1,
            }
            for n in range(shots)
        ]
        self.call("replace_sequence", clips=clips, summary="剪")
        self.lay_a_song(folder)

    def lay_a_song(self, folder):
        from clipen.editing.workbench import import_music

        cover, song = folder / "cover.jpg", self.tools._asset_store().directory / "upload-song" / "music.m4a"
        song.parent.mkdir(parents=True, mode=0o700)
        ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64", "-frames:v", "1", cover)
        ffmpeg(
            "-f", "lavfi", "-i", "sine=220:r=44100:d=20,volume=0.2", "-i", cover, "-map", "0", "-map", "1",
            "-c:v", "copy", "-disposition:v", "attached_pic", song,
        )  # fmt: skip
        asset = import_music(self.repository, self.id, song, "Song.m4a")["asset_id"]
        timeline = self.repository.current_revision(*self.key).timeline
        self.call(
            "place_audio",
            item_id=self.tools._video().items[0].item_id,
            layer_id="song",
            asset_id=asset,
            start_frame=0,
            duration_frames=timeline.duration_frames,
            source_offset_seconds=0,
            gain_db=0,
            duck=True,
            fade_seconds=1,
            summary="配樂",
        )

    def call(self, name, **arguments):
        arguments["expected_revision_id"] = self.repository.current_revision(*self.key).revision_id
        arguments["mutation_id"] = f"test-{time.monotonic_ns()}"
        return self.tools.call(name, arguments).payload

    @property
    def timeline(self):
        return self.repository.current_revision(*self.key).timeline


@NEEDS
class ReachingDeliveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        (self.folder / "attempts").mkdir()

    def test_sound_that_cannot_be_mixed_does_not_draw_the_picture_again(self):
        from clipen.finishing.renderer import render_checked
        from clipen.rendering import FfmpegPreviewRenderer, PreviewRenderError

        film = RealFilm(self.folder, shots=1)
        renderer = FfmpegPreviewRenderer(MediaPreviewRepository(film.projects))
        drawn, mixed = [], []
        base = renderer._render_base
        failed = ProjectError("finishing_render_failed", "本機混音失敗。", status_code=409)

        def mix(*_):
            mixed.append(1)
            raise failed

        with (
            patch.object(renderer, "_render_base", lambda *a: drawn.append(1) or base(*a)),
            patch("clipen.editing.production_media.mix_audio_layers", mix),
            self.assertRaises(PreviewRenderError) as raised,
        ):
            render_checked(renderer, film.id, film.timeline, self.folder / "out.mp4", threading.Event(), lambda _: None)
        self.assertEqual((raised.exception.code, len(drawn), len(mixed)), ("sound_mix_failed", 1, 2))

    def test_a_film_whose_levels_cannot_be_measured_is_still_made(self):
        film = RealFilm(self.folder, shots=1)
        output = self.folder / "film.mp4"
        broken = ProjectError("finishing_timeout", "x", status_code=409)

        def no_measuring(path, window_seconds=0.5):
            raise OSError("cannot be read")

        from clipen.finishing import audio
        from clipen.rendering import FfmpegPreviewRenderer

        real = audio.run_process

        def measuring_fails(command, *rest, **named):
            if "ebur128" in " ".join(map(str, command)):
                raise broken
            return real(command, *rest, **named)

        with (
            patch.object(program_audio, "measure_stem", no_measuring),
            patch.object(audio, "run_process", measuring_fails),
        ):
            FfmpegPreviewRenderer(MediaPreviewRepository(film.projects)).render(
                film.id, film.timeline, output, threading.Event(), lambda _: None
            )
        self.assertEqual([s["codec_type"] for s in streams(output)["streams"]], ["video", "audio"])

    def test_a_preview_closed_with_clipen_is_not_a_failed_one(self):
        film = RealFilm(self.folder, shots=2)
        begun, held = threading.Event(), threading.Event()

        class Slow:
            hardware_acceleration = False

            def render(self, project, timeline, output, cancel, progress):
                begun.set()
                held.wait(20)
                from clipen.rendering import PreviewRenderError

                raise PreviewRenderError("user_cancelled")

        film.tools.preview_renderer = Slow()
        render = film.tools.render_preview().payload["render"]["render_id"]
        self.assertTrue(begun.wait(20))
        jobs = list(film.tools._preview_jobs.values())
        threading.Timer(0.2, held.set).start()
        film.tools.close_production()
        for _, thread in jobs:
            thread.join(20)
        self.assertEqual(PreviewRenderRepository(film.projects).get(film.id, render)["state"], "interrupted")

    def test_the_person_can_stop_the_preview_under_way(self):
        film = RealFilm(self.folder, shots=1)
        coordinator = EditAgentCoordinator(film.repository, self.folder / "attempts", provider_id="antigravity")
        self.assertIsNone(coordinator.cancel_workbench_render(*film.key)["render"])
        stopped = threading.Event()

        def render(renderer, project, timeline, output, cancel, progress):
            stopped.set() if cancel.wait(20) else None
            from clipen.rendering import PreviewRenderError

            raise PreviewRenderError("user_cancelled")

        film.repository.record_provider_outcome(*film.key, "agent-x", usage=None, error_code="delivery_blocked")
        with patch("clipen.rendering.FfmpegPreviewRenderer.render", render):
            revision = film.repository.get(*film.key).current_revision_id
            coordinator.workbench_render(*film.key, revision)
            coordinator.cancel_workbench_render(*film.key)
            for _, thread in coordinator._user_previews[film.key]._preview_jobs.values():
                thread.join(20)
        self.assertTrue(stopped.is_set())
        self.assertEqual(PreviewRenderRepository(film.projects).current(film.id)["state"], "cancelled")


@NEEDS
class LongFilmSoundTests(unittest.TestCase):
    """What a ten-minute film has more of: songs and sounds, and sentences the music gives way for."""

    def mixed(self, layers, regions, basis="whole_sentences"):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder = Path(folder.name)
        film = RealFilm(folder)
        item = film.tools._video().items[0]
        rate = film.timeline.frame_rate.numerator / film.timeline.frame_rate.denominator
        long = film.timeline.duration_frames
        asset = next(e for i in film.tools._video().items for e in i.effects if e.effect_id == "audio.layers")
        asset = asset.parameters["layers"][0]["asset_id"]
        for n in range(1, layers):
            film.call(
                "place_audio",
                item_id=item.item_id,
                layer_id=f"more-{n}",
                asset_id=asset,
                start_frame=n % 20,
                duration_frames=min(20, int(rate)),
                source_offset_seconds=0,
                gain_db=-20,
                duck=True,
                fade_seconds=0,
                summary="音效",
            )
        gap = long / rate / max(1, regions)
        spoken = [(n * gap, n * gap + gap / 2) for n in range(regions)]
        output = folder / "film.mp4"
        from clipen.rendering import FfmpegPreviewRenderer

        with patch.object(program_audio, "voice_regions", lambda *_: (spoken, basis)):
            FfmpegPreviewRenderer(MediaPreviewRepository(film.projects)).render(
                film.id, film.timeline, output, threading.Event(), lambda _: None
            )
        self.assertAlmostEqual(float(streams(output)["format"]["duration"]), long / rate, delta=0.1)
        return output

    def test_more_sounds_than_one_ffmpeg_is_given_at_once(self):
        self.mixed(program_audio._TOGETHER + 6, 0)

    def test_more_sentences_than_fit_on_a_command_line(self):
        for basis in ("whole_sentences", "aligned_source_words"):
            with self.subTest(basis):
                self.mixed(1, 1100, basis)

    def test_the_gain_kept_as_a_track_is_the_one_written_out(self):
        regions = [(1.0, 1.8), (3.0, 3.4), (3.5, 4.2)]
        for depths in (7, [9.0, 12.0, 7.0]):
            with self.subTest(depths=depths), tempfile.TemporaryDirectory() as folder:
                spread = regions if depths == 7 else [(1.0, 1.8), (3.0, 3.4), (5.5, 6.0)]
                times = {} if depths == 7 else {"attack": 0.25, "release": 0.6}
                program_audio.gain_track(spread, depths, 7, Path(folder) / "gain.f32")
                import numpy

                track = numpy.fromfile(Path(folder) / "gain.f32", "<f4")
                expression = program_audio.duck_expression(spread, attenuation_db=depths, **times)
                known = {"min": min, "max": max, "pow": pow}
                for at in range(0, 7000, 37):
                    self.assertAlmostEqual(float(track[at]), eval(expression, known, {"t": at / 1000}), places=4)


class LongFilmLimitTests(unittest.TestCase):
    def test_a_pass_over_a_long_film_is_given_time_by_its_length(self):
        from clipen.finishing.audio import patience

        self.assertEqual(patience(20), 300)
        self.assertGreaterEqual(patience(1200), 3600)

    def test_time_asleep_is_not_time_spent(self):
        import sys

        from clipen.finishing import audio

        looks = iter([0.0, 0.1, 5000.0, 5000.1])
        last = [5000.1]

        def clock():
            last[0] = next(looks, last[0] + 0.01)
            return last[0]

        with patch.object(audio, "time", Bag(monotonic=clock, sleep=time.sleep)):
            done = audio.run_process(
                [sys.executable, "-c", "import time; time.sleep(0.4); print('done')"], threading.Event(), timeout=60
            )
        self.assertEqual(done.strip(), b"done")

    @NEEDS
    def test_reading_a_long_film_back_is_given_its_length(self):
        from clipen.domain import Rational
        from clipen.finishing import renderer

        seen = []

        def run(command, cancel, **named):
            if command[0] == "ffprobe":
                video = {"codec_type": "video", "codec_name": "h264", "width": 320, "height": 180, "nb_frames": "36000"}
                video |= {"avg_frame_rate": "30/1", "duration": "1200", "pix_fmt": "yuv420p"}
                sound = {"codec_type": "audio", "codec_name": "aac", "duration": "1200", "sample_rate": "48000"}
                return json.dumps({"streams": [video, sound], "format": {"duration": "1200"}}).encode()
            seen.append(named["timeout"])
            return b""

        film = Bag(width=320, height=180, duration_frames=36000, frame_rate=Rational(30, 1))
        with patch.object(renderer, "run_process", run):
            renderer.verify_output(Path("film.mp4"), film, threading.Event())
        self.assertGreaterEqual(seen[-1], 3600)

    def test_a_long_films_own_shots_are_not_cleared_away_before_it_is_joined(self):
        from clipen.rendering import shots

        with tempfile.TemporaryDirectory() as folder:
            film = shots.ShotFilm.__new__(shots.ShotFilm)
            film.folder, film.used = Path(folder) / "media-cache" / "shots", set()
            film.folder.mkdir(parents=True)
            for n in range(6):
                (film.folder / f"{n}.mp4").write_bytes(b"x" * 100)
                os.utime(film.folder / f"{n}.mp4", (n, n))
            film.used = {film.folder / "0.mp4", film.folder / "1.mp4", film.folder / "2.mp4"}
            with patch.object(shots, "KEEP_BYTES", 150):
                film.keep_within_limit()
            left = {p.name for p in film.folder.iterdir()}
            self.assertTrue({"0.mp4", "1.mp4", "2.mp4"} <= left)
            self.assertNotIn("3.mp4", left)

    def test_a_full_disk_is_said_by_its_name(self):
        from clipen.editing.production_preview import check_room, failure_code
        from clipen.rendering import PreviewRenderError

        with tempfile.TemporaryDirectory() as folder:
            failed = PreviewRenderError("ffmpeg_render_failed", "av_interleaved_write_frame(): No space left on device")
            self.assertEqual(failure_code(failed, Path(folder)), "disk_full")
            self.assertEqual(failure_code(OSError(28, "No space left on device"), Path(folder)), "disk_full")
            self.assertEqual(
                failure_code(PreviewRenderError("preview_audio_stream_missing"), Path(folder)),
                "preview_audio_stream_missing",
            )
            with patch("shutil.disk_usage", return_value=Bag(total=10**12, used=0, free=10**8)):
                with self.assertRaises(ProjectError) as raised:
                    check_room(Path(folder), 600)
            self.assertEqual(raised.exception.code, "disk_full")
            check_room(Path(folder), 1)


class LeftoverTests(unittest.TestCase):
    def test_only_what_an_ended_render_left_is_cleared(self):
        from clipen.rendering import scratch

        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            previews = project / "previews"
            shots = previews / "media-cache" / "shots"
            shots.mkdir(parents=True)
            gone = subprocess.Popen(["true"] if os.name != "nt" else ["cmd", "/c", "exit"])
            gone.wait()
            dead = previews / f".agent-mix-{gone.pid}-abc"
            mine = previews / f".clipen-shots-{os.getpid()}-abc"
            old = previews / ".agent-mix-k2jd8"
            for each in (dead, mine, old):
                each.mkdir()
                (each / "camera.mp4").write_bytes(b"x")
            film, kept = previews / "render_1.mp4", shots / "abc.mp4"
            partial = previews / ".render_2.partial.mp4"
            for each in (film, kept, partial):
                each.write_bytes(b"x")
            scratch.sweep(project)
            self.assertEqual([p.exists() for p in (dead, mine, old, partial)], [False, True, True, True])
            scratch.sweep(project, nothing_renders=True)
            self.assertEqual([p.exists() for p in (mine, old, partial)], [True, False, False])
            self.assertTrue(film.exists() and kept.exists())


@NEEDS
class HdrTests(unittest.TestCase):
    """HDR footage comes into the film with the colours it was filmed in, not grey or burnt out."""

    COLOURS = ((200, 60, 50), (60, 150, 70), (60, 80, 190), (128, 128, 128), (25, 25, 25), (215, 170, 140))
    NARROW = ((1.6605, -0.5876, -0.0728), (-0.1246, 1.1329, -0.0083), (-0.0182, -0.1006, 1.1187))

    def filmed(self, colour, transfer):
        """The colour as an HDR camera writes it, white at 203 nits."""
        import numpy

        shown = numpy.array(colour) / 255
        light = numpy.where(shown <= 0.04045, shown / 12.92, ((shown + 0.055) / 1.055) ** 2.4)
        nits = numpy.maximum(numpy.linalg.inv(numpy.array(self.NARROW)) @ light * 203, 0)
        if transfer == "smpte2084":
            y = (nits / 10000) ** 0.1593017578125
            return ((0.8359375 + 18.8515625 * y) / (1 + 18.6875 * y)) ** 78.84375
        scene = (nits / 1000) ** (1 / 1.2)
        return [
            math.sqrt(3 * s) if s <= 1 / 12 else 0.17883277 * math.log(12 * s - 0.28466892) + 0.55991073 for s in scene
        ]

    def test_colours_come_through(self):
        import numpy

        from clipen.rendering.hdr import to_sdr

        size = 32
        for transfer in ("smpte2084", "arib-std-b67"):
            filmed = numpy.zeros((size, size * len(self.COLOURS), 3), "<u2")
            for n, colour in enumerate(self.COLOURS):
                filmed[:, n * size : (n + 1) * size] = numpy.array(self.filmed(colour, transfer)) * 65535
            chain = (
                "scale=out_color_matrix=bt2020:out_range=limited,format=yuv420p10le"
                + to_sdr(transfer)
                + ",scale=in_color_matrix=bt709:in_range=limited:out_range=full,format=rgb24"
            )
            shown = subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb48le"]
                + ["-s", f"{size * len(self.COLOURS)}x{size}", "-i", "-", "-vf", chain, "-f", "rawvideo", "-"],
                input=filmed.tobytes(),
                capture_output=True,
                check=True,
            ).stdout
            shown = numpy.frombuffer(shown, "u1").reshape(size, -1, 3)
            for n, colour in enumerate(self.COLOURS):
                found = shown[size // 2, n * size + size // 2].astype(int)
                with self.subTest(transfer=transfer, colour=colour, found=tuple(found)):
                    # HLG's curve is of each colour by itself here, so a strong one comes out a little stronger.
                    self.assertLessEqual(abs(found - colour).max(), 14 if transfer == "smpte2084" else 45)

    def test_ordinary_footage_is_left_exactly_as_it_was(self):
        from clipen.rendering import hdr

        for colours in ({}, {"color_transfer": "bt709"}, {"color_transfer": "iec61966-2-1", "color_range": "pc"}):
            self.assertEqual(hdr.of(Bag(colors={0: colours}), 0), "")
        self.assertEqual(hdr.of(Bag(), 0), "")
        self.assertIn("in_range=limited", hdr.of(Bag(colors={1: {"color_transfer": "arib-std-b67"}}), 1))


class ProbeTests(unittest.TestCase):
    def test_a_track_ffmpeg_cannot_read_does_not_refuse_the_footage(self):
        from clipen.media import AssetKind

        # An iPhone writes its spatial sound beside the ordinary one.
        value = {
            "streams": [
                {"index": 0, "codec_type": "video", "codec_name": "hevc", "width": 1920, "height": 1080},
                {"index": 1, "codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2},
                {"index": 2, "codec_type": "audio", "codec_tag_string": "apac", "sample_rate": "48000", "channels": 4},
                {"index": 3, "codec_type": "data", "codec_tag_string": "tmcd"},
            ],
            "format": {"format_name": "mov,mp4", "duration": "10"},
        }
        _, found = _parse_probe(json.dumps(value).encode(), AssetKind.VIDEO)
        self.assertEqual([(s.stream_index, s.kind) for s in found], [(0, "video"), (1, "audio")])


if __name__ == "__main__":
    unittest.main()
