"""A new film is measured against its Skill's standards, planned before it is cut, and fixed in a few named places."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen.editing.film_checks import standards
from clipen.projects import ProjectError


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class LoudnessTests(unittest.TestCase):
    """A film quieter than the core floor is raised when it is rendered; one still too quiet is named."""

    def film(self, folder, volume):
        path = Path(folder) / f"film{volume}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=64x64:d=6:r=10",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=330:sample_rate=48000:duration=6",
                "-af",
                f"volume={volume}dB",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(path),
            ],
            check=True,
        )
        return path

    def test_a_quiet_film_is_named_and_lifted_to_the_target_without_clipping(self):
        import threading

        from clipen.editing.program_audio import integrated_loudness, lift_loudness

        standard = standards(compose_core())
        self.assertEqual(standard["loudness"]["min_lufs"], -16)
        with tempfile.TemporaryDirectory() as folder:
            # About -25 LUFS, as quiet as the first-cut films measured before the floor.
            quiet = self.film(folder, -3)
            self.assertLess(integrated_loudness(quiet), -16)
            done = lift_loudness(quiet, standard["loudness"], threading.Event(), ["-c:a", "aac", "-b:a", "256k"])
            self.assertGreater(done["gain_db"], 0)
            self.assertGreaterEqual(integrated_loudness(quiet), -16)
            peak = subprocess.run(
                ["ffmpeg", "-hide_banner", "-nostats", "-i", str(quiet), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True,
                text=True,
                check=True,
            ).stderr
            self.assertLessEqual(float(peak.split("max_volume: ")[1].split(" dB")[0]), -1.0)
            # A raise is capped so the limiter does not flatten the sound; what it cannot reach stays quiet.
            whisper = self.film(folder, -12)
            self.assertEqual(
                lift_loudness(whisper, standard["loudness"], threading.Event(), ["-c:a", "aac"])["gain_db"], 12
            )
            self.assertLess(integrated_loudness(whisper), -16)
            # A film already loud enough is left as it is.
            loud = self.film(folder, 6)
            before = integrated_loudness(loud)
            self.assertEqual(
                lift_loudness(loud, standard["loudness"], threading.Event(), ["-c:a", "aac"])["gain_db"], 0
            )
            self.assertAlmostEqual(integrated_loudness(loud), before, delta=0.05)

    def test_a_quiet_film_with_a_timecode_and_chapters_is_lifted_too(self):
        import threading

        from clipen.editing.program_audio import integrated_loudness, lift_loudness

        standard = standards(compose_core())["loudness"]
        with tempfile.TemporaryDirectory() as folder:
            quiet = self.film(folder, -3)
            tagged = Path(folder) / "tagged.mp4"
            chapters = Path(folder) / "chapters.txt"
            chapters.write_text(
                ";FFMETADATA1\ntimecode=01:00:00:00\n"
                "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=A\n"
                "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=B\n",
                encoding="utf-8",
            )
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-i", str(quiet), "-i", str(chapters), "-map", "0", "-c", "copy"]
                + ["-map_metadata", "1", "-map_chapters", "1", str(tagged)],
                check=True,
            )
            self.assertGreater(lift_loudness(tagged, standard, threading.Event(), ["-c:a", "aac"])["gain_db"], 0)
            self.assertGreaterEqual(integrated_loudness(tagged), -16)

    def test_a_film_that_cannot_be_raised_is_kept_as_it_was_mixed(self):
        import threading

        from clipen.editing.program_audio import integrated_loudness, lift_loudness
        from clipen.finishing import audio

        standard = standards(compose_core())["loudness"]
        with tempfile.TemporaryDirectory() as folder:
            quiet = self.film(folder, -3)
            before = integrated_loudness(quiet)
            failed = ProjectError("finishing_render_failed", "failed", status_code=409)
            real = audio.run_process

            def only_measuring(command, *rest, **named):
                if "ebur128=framelog=quiet" in command:
                    return real(command, *rest, **named)
                raise failed

            with patch("clipen.finishing.audio.run_process", only_measuring):
                done = lift_loudness(quiet, standard, threading.Event(), ["-c:a", "aac"])
            self.assertEqual((done["gain_db"], done["lufs"]), (0.0, before))
            self.assertAlmostEqual(integrated_loudness(quiet), before, delta=0.05)


def compose_core():
    from clipen.skills.catalog import BUILTIN_SKILL, _builtin_skills, _core, compose

    core = _core()
    return compose([_builtin_skills(core)[BUILTIN_SKILL]], core=core)


if __name__ == "__main__":
    unittest.main()
