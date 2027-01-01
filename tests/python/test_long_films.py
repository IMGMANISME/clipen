"""Films past a minute: many shots end to end keep the film's exact length, a file short of frames is never kept,
and a file that does not pass Clipen's check is never something for the AI to mend by changing the edit."""

import shutil
import subprocess
import tempfile
import threading
import unittest
import wave
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace as Bag
from unittest.mock import patch

from production_fixture import ProductionFixture

from clipen.finishing.renderer import joined_durations, render_checked, verify_output
from clipen.projects import ProjectError
from clipen.rendering import shots

# The shots of a 118 s film whose previews 0.6.0 refused seven times, before its lengths were changed to get past.
LENGTHS = [77, 85, 67, 113, 37, 76, 55, 75, 76, 94, 94, 112, 94, 94, 76, 75, 88, 100, 73, 76, 112, 76, 55, 112, 58]
LENGTHS += [76, 55, 58, 112, 55, 76, 73, 37, 76, 55, 37, 76, 37, 37, 38, 37, 109, 76, 220, 190]


def shot_film(folder, lengths, **renderer):
    film = shots.ShotFilm.__new__(shots.ShotFilm)
    film.renderer = Bag(**{"executable": "ffmpeg", "quality": None, "hardware_acceleration": False, **renderer})
    film.timeline = Bag(
        width=320, height=180, duration_frames=sum(lengths), frame_rate=Bag(numerator=30, denominator=1)
    )
    film.work, film.cancel = Path(folder), threading.Event()
    film.items = [Bag(duration_frames=n) for n in lengths]
    return film


def draw(path, frames):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-frames:v", str(frames)]
        + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-video_track_timescale", "90000", path],
        check=True,
    )


class JoinedLengthTests(unittest.TestCase):
    def test_lengths_add_up_to_the_film_however_many_shots(self):
        for rate in (Bag(numerator=30, denominator=1), Bag(numerator=30000, denominator=1001)):
            for frames in (LENGTHS, [1] * 5000, [7, 11, 13] * 900):
                exact = Fraction(sum(frames) * rate.denominator, rate.numerator)
                self.assertLess(abs(Fraction(sum(joined_durations(frames, rate))) - exact), Fraction(1, 1_000_000))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_a_two_minute_film_of_forty_five_shots_passes_the_check(self):
        with tempfile.TemporaryDirectory() as folder:
            film = shot_film(folder, LENGTHS)
            for n in set(LENGTHS):
                draw(f"{folder}/{n}.mp4", n)
            sound, output = Path(folder) / "sound.wav", Path(folder) / "film.mp4"
            with wave.open(str(sound), "wb") as out:
                out.setnchannels(2), out.setsampwidth(2), out.setframerate(48000)
                out.writeframes(b"\0" * 4 * 1600 * sum(LENGTHS))
            film.join([Path(folder) / f"{n}.mp4" for n in LENGTHS], sound, output)
            verify_output(output, film.timeline, film.cancel)


class CheckTests(unittest.TestCase):
    TIMELINE = Bag(width=1280, height=720, duration_frames=3582, frame_rate=Bag(numerator=30, denominator=1))

    def check(self, average, frames, seconds=119.4):
        import json

        said = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1280,
                    "height": 720,
                    "avg_frame_rate": average,
                    "nb_frames": str(frames),
                    "duration": str(seconds),
                },
                {"codec_type": "audio", "codec_name": "aac", "duration": "119.4"},
            ]
        }
        with patch("clipen.finishing.renderer.run_process", return_value=json.dumps(said).encode()):
            verify_output("film.mp4", self.TIMELINE, threading.Event())

    def test_every_frame_in_place_passes_even_a_tick_short(self):
        self.check("30/1", 3582)
        # What 0.6.0 refused on a real film: all 3582 frames, one 90 000th of a second short.
        self.check("322380000/10745999", 3582, 119.399989)

    def test_missing_frames_and_another_rate_are_still_refused(self):
        for average, frames, seconds in (
            ("322110000/10745999", 3579, 119.4),
            ("30000/1001", 3582, 119.5194),
            ("0/1", 3582, 119.4),
        ):
            with self.subTest(average=average), self.assertRaises(ProjectError) as refused:
                self.check(average, frames, seconds)
            self.assertEqual(refused.exception.code, "finishing_verification_failed")

    def test_a_film_that_does_not_match_is_made_another_way(self):
        from clipen.rendering import PreviewRenderError

        class Renderer:
            hardware_acceleration, rejoin = True, False

            def __init__(self):
                self.tried = []

            def render(self, *_):
                self.tried.append((self.hardware_acceleration, self.rejoin))

        every = [(True, False), (False, False), (False, True)]
        wrong = ProjectError("finishing_verification_failed", "少了三格", status_code=409)
        with tempfile.TemporaryDirectory() as folder:
            args = ("project", self.TIMELINE, Path(folder) / "film.mp4", threading.Event(), lambda _: None)
            for error in (wrong, PreviewRenderError("shot_frames_missing"), PreviewRenderError("ffmpeg_render_failed")):
                for fails in (1, 2):
                    with patch("clipen.finishing.renderer.verify_output", side_effect=[error] * fails + [None]):
                        render_checked(renderer := Renderer(), *args)
                    self.assertEqual(renderer.tried, every[: fails + 1])
                with patch("clipen.finishing.renderer.verify_output", side_effect=error):
                    with self.assertRaises(type(error)):
                        render_checked(renderer := Renderer(), *args)
                self.assertEqual(renderer.tried, every)
            # Footage that cannot be read is not mended by drawing it another way.
            gone = PreviewRenderError("media_preview_missing")
            with patch("clipen.finishing.renderer.verify_output", side_effect=gone), self.assertRaises(type(gone)):
                render_checked(renderer := Renderer(), *args)
            self.assertEqual(renderer.tried, every[:1])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class ShortShotTests(unittest.TestCase):
    def lay(self, film, folder, target):
        from PIL import Image

        picture = Path(folder) / "page.png"
        Image.new("RGBA", (320, 180), (255, 0, 0, 90)).save(picture)
        draw(f"{folder}/shot.mp4", 40)
        film._lay_over(Path(folder) / "shot.mp4", [(0, [picture] * 3, (0, 0), "normal")], 0, target, "x")

    @staticmethod
    def frames(path):
        found = subprocess.run(
            ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries"]
            + ["stream=nb_read_frames", "-of", "csv=p=0", str(path)],
            capture_output=True,
            text=True,
        )
        return int(found.stdout.strip(" ,\n"))

    def test_a_graphic_shows_in_every_frame_it_was_given_also_once_it_covers_the_film(self):
        # A page that covers the whole frame is saved without alpha, and that change of format on the way lost every
        # frame after it (a 94-frame shot came out with 85). Counting frames alone would not see a graphic go missing.
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            film, target = shot_film(folder, [94]), Path(folder) / "over.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x404040:s=320x180:r=30", "-frames:v", "94"]
                + ["-c:v", "libx264", "-video_track_timescale", "90000", f"{folder}/shot.mp4"],
                check=True,
            )
            pages = []
            for n in range(24):
                pages.append(Path(folder) / f"page{n}.png")
                size, colour = (320, 180), (250 - n, 220, 0)
                see_through = Image.new("RGBA", size, (*colour, 150))
                (see_through if n < 15 else Image.new("RGB", size, colour)).save(pages[-1])
            opaque = []
            for n in range(24):
                opaque.append(Path(folder) / f"full{n}.png")
                Image.new("RGB", (320, 180), (250 - n, 220, 0)).save(opaque[-1])
            clear, one = [*pages[:15], *pages[:9]], [*pages[:12], opaque[12], *pages[:11]]
            cases = [("normal", 70, "the whole of it", opaque), ("normal", 70, "one frame of it", one)]
            cases += [("normal", 0, "its first frame", [opaque[0], *clear[1:]]), ("screen", 30, "one", one)]
            for blend in ("normal", "screen", "multiply", "overlay", "soft_light", "paint"):
                cases += [(blend, first, "its end", pages) for first in (70, 30)]
            for blend, first, covering, pages in cases:
                with self.subTest(blend=blend, first=first, covering=covering):
                    film._lay_over(Path(folder) / "shot.mp4", [(first, pages, (0, 0), blend)], 0, target, "x")
                    pixels = subprocess.run(
                        ["ffmpeg", "-v", "error", "-i", str(target), "-vf", "scale=1:1"]
                        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                        capture_output=True,
                    ).stdout
                    changed = [n for n in range(94) if max(abs(v - 64) for v in pixels[3 * n : 3 * n + 3]) > 8]
                    self.assertEqual((len(pixels) // 3, changed), (94, list(range(first, first + 24))))

    def test_a_shot_the_hardware_leaves_a_frame_out_of_sends_the_whole_film_to_software(self):
        with tempfile.TemporaryDirectory() as folder:
            film, target = shot_film(folder, [40], hardware_acceleration=True), Path(folder) / "over.mp4"
            # An encoder that ends a frame early stands in for the hardware one.
            with patch.object(shots, "encode_flags", return_value=["-c:v", "mpeg4", "-frames:v", "39"]):
                with self.assertRaises(shots.HardwareRefused):
                    self.lay(film, folder, target)
            self.assertFalse(target.exists())
            film.renderer.hardware_acceleration = False
            self.lay(film, folder, target)
            self.assertEqual(self.frames(target), 40)

    def test_a_shot_short_in_software_too_holds_its_last_picture(self):
        with tempfile.TemporaryDirectory() as folder:
            film, target = shot_film(folder, [40]), Path(folder) / "over.mp4"
            short = ["-c:v", "libx264", "-frames:v", "37"]
            with patch.object(film, "_codec", return_value=short, create=True):
                shape = film._shape
                # Only the shot itself comes out short, not the file that mends it.
                with patch.object(film, "_shape", lambda n, codec: shape(n, codec[:2]), create=True):
                    with patch.object(
                        film, "_tail", lambda item, codec: ["-map", "[v]", *shape(40, short)], create=True
                    ):
                        self.lay(film, folder, target)
            self.assertEqual(self.frames(target), 40)
            self.assertEqual([p.name for p in Path(folder).glob("*part*")], [])

    def test_shots_drawn_once_more_into_one_film_fill_what_is_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            lengths, made = [40, 50, 45], [40, 47, 45]
            film = shot_film(folder, lengths, rejoin=True)
            for n in made:
                draw(f"{folder}/{n}.mp4", n)
            sound, output = Path(folder) / "sound.wav", Path(folder) / "film.mp4"
            with wave.open(str(sound), "wb") as out:
                out.setnchannels(2), out.setsampwidth(2), out.setframerate(48000)
                out.writeframes(b"\0" * 4 * 1600 * sum(lengths))
            film.join([Path(folder) / f"{n}.mp4" for n in made], sound, output)
            verify_output(output, film.timeline, film.cancel)
            self.assertEqual(self.frames(output), sum(lengths))

    def test_shots_of_two_encoders_still_join(self):
        # Without B-frames in either, whichever comes first.
        with tempfile.TemporaryDirectory() as folder:
            film = shot_film(folder, [40, 40])
            other = ["-c:v", "libx264", "-profile:v", "baseline", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
            files = []
            for name, codec in (("a", other), ("b", film._codec(True))):
                files.append(Path(folder) / f"{name}.mp4")
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-frames:v", "40", *codec]
                    + ["-video_track_timescale", "90000", str(files[-1])],
                    check=True,
                )
            sound = Path(folder) / "sound.wav"
            with wave.open(str(sound), "wb") as out:
                out.setnchannels(2), out.setsampwidth(2), out.setframerate(48000)
                out.writeframes(b"\0" * 4 * 1600 * 80)
            for order in (files, files[::-1]):
                film.join(order, sound, output := Path(folder) / "film.mp4")
                verify_output(output, film.timeline, film.cancel)


class NotTheEditTests(ProductionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.run_, self.tools = self.create_tools(calls=60)
        self.do(
            "replace_sequence",
            clips=[{"candidate_id": self.candidate, "start_offset_seconds": 0, "duration_seconds": 4}],
        )

        class Refused:
            hardware_acceleration = False

            def render(self, *_):
                raise ProjectError("finishing_verification_failed", "少了三格", status_code=409)

        self.tools.preview_renderer = Refused()

    def tearDown(self):
        for _, thread in getattr(self.tools, "_preview_jobs", {}).values():
            thread.join()
        super().tearDown()

    def do(self, name, **arguments):
        return self.call(self.tools, name, {**arguments, "summary": "剪"}).payload

    def test_a_changed_edit_is_rendered_again(self):
        self.tools.render_preview()
        for _, thread in self.tools._preview_jobs.values():
            thread.join()
        self.do(
            "replace_sequence",
            clips=[{"candidate_id": self.candidate, "start_offset_seconds": 1, "duration_seconds": 4}],
        )
        self.assertFalse(self.tools.render_preview().payload["reused"])


if __name__ == "__main__":
    unittest.main()
