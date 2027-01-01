"""Lips and voice: whatever way a phone or a camera wrote its file, what is heard belongs to what is seen, shot by shot.

Every clip flashes white and beeps at the same moments, at another pitch every second, so that a sound that is whole seconds off is
not taken for the next one. How long the film is says nothing of this: a sound that comes early all the way through and is filled up at
its end is as long as it should be."""

import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from clipen.onefilm import footage
from clipen.onefilm.making import Maker
from clipen.onefilm.rough import rough

SIZE, LONG = (180, 320), 8
# A picture stands for a thirtieth of a second, of the clip and once more of the film.
ALLOWED = 0.045


def ffmpeg(*said, raw=False):
    done = subprocess.run([footage.ffmpeg(), "-v", "error", "-nostdin", *([] if raw else ["-y"]), *map(str, said)], capture_output=True)
    if done.returncode:
        raise RuntimeError(done.stderr.decode()[-600:])
    return done.stdout


def clips(folder):
    """The same eight seconds as several devices write them."""
    plain = folder / "plain.mov"
    ffmpeg(
        "-f", "lavfi", "-i", f"color=black:s={SIZE[0]}x{SIZE[1]}:r=30:d={LONG},geq=lum='if(lt(mod(T+0.5,1),0.1),235,16)':cb=128:cr=128",
        "-f", "lavfi", "-i", f"aevalsrc='if(lt(mod(t+0.5,1),0.1),sin(2*PI*(1000+200*floor(t+0.5))*t),0)':s=48000:d={LONG}",
        *("-c:v", "libx264", "-preset", "ultrafast", "-bf", "2", "-g", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", plain),
    )  # fmt: skip
    # A packet of the sound left out every quarter of a second, and every second: nothing of it shows in how long it is.
    for name, every in (("dropped", 12), ("dropped-seldom", 47)):
        ffmpeg("-i", plain, "-c", "copy", "-bsf:a", f"noise=drop='not(mod(n\\,{every}))*gt(n\\,3)'", folder / f"{name}.mov")
    ffmpeg("-ss", 0.42, "-i", plain, "-vn", "-c:a", "aac", folder / "part.m4a")
    ffmpeg("-i", plain, "-itsoffset", 0.42, "-i", folder / "part.m4a", "-map", "0:v", "-map", "1:a", "-c", "copy", folder / "late-sound.mov")
    ffmpeg("-ss", 0.4, "-i", plain, "-an", "-c:v", "libx264", "-preset", "ultrafast", folder / "part.mp4")
    ffmpeg("-itsoffset", 0.4, "-i", folder / "part.mp4", "-i", plain, "-map", "0:v", "-map", "1:a", "-c", "copy", folder / "late-picture.mov")
    ffmpeg("-i", plain, "-vf", "select='not(mod(n,3))+gt(mod(n,60),40)'", "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy", folder / "uneven.mov")
    ffmpeg("-ss", 1.3, "-i", plain, "-c", "copy", folder / "trimmed.mov")
    ffmpeg("-i", plain, "-c", "copy", folder / "camera.mts")
    for part in ("part.m4a", "part.mp4"):
        (folder / part).unlink()


def told(path):
    """([when it flashes], [(when it beeps, the second of the clip that beep is of)])"""
    seen = np.frombuffer(ffmpeg("-i", path, "-map", "0:v", "-vf", "scale=8:8,format=gray", "-r", "30", "-f", "rawvideo", "-", raw=True), np.uint8).reshape(-1, 64).mean(1) > 125
    wave = np.frombuffer(ffmpeg("-i", path, "-map", "0:a", "-af", "highpass=f=600:p=2", "-ac", "1", "-ar", "48000", "-f", "f32le", "-", raw=True), np.float32)
    heard = np.abs(wave[: len(wave) // 48 * 48]).reshape(-1, 48).max(1) > 0.12
    beeps = []
    for n in np.flatnonzero(heard):
        if n and not heard[max(0, n - 60) : n].any() and len(some := wave[n * 48 + 240 : n * 48 + 2160]) == 1920:
            beeps.append((n / 1000, round((np.abs(np.fft.rfft(some * np.hanning(1920), 48000)).argmax() - 1000) / 200)))
    return [n / 30 for n in range(1, len(seen)) if seen[n] and not seen[n - 1]], beeps


class SoundInTimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        kept = tempfile.TemporaryDirectory()
        cls.addClassCleanup(kept.cleanup)
        cls.root = Path(kept.name)
        (cls.root / "footage").mkdir()
        clips(cls.root / "footage")
        cls.song = cls.root / "song.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=f=110:d=90", "-af", "volume=0.5", cls.song)
        cls.clips = footage.sources(cls.root / "footage")
        cls.names = {Path(c.path).stem: name for name, c in cls.clips.items()}

    def film(self, shots, more=""):
        return f'<film size="{SIZE[0]}x{SIZE[1]}" fps="30">{more}{"".join(shots)}</film>'

    def held(self, path, film, shots):
        (flashes, beeps), wrong = told(path), []
        for shot, name in zip(film.shots, shots):
            inside = [at for at in flashes if shot.at + 0.05 < at < shot.at + shot.seconds - 0.12]
            self.assertTrue(inside, f"{name}: no flash in it")
            if not float(shot.said.get("sound", 0)):
                self.assertEqual([b for b in beeps if shot.at + 0.02 < b[0] < shot.at + shot.seconds - 0.02], [], f"{name} is silent")
                continue
            for at in inside:
                # The one that is cut begins that much further into the eight seconds.
                which = round((1.3 if name.startswith("trimmed") else 0) + (at - shot.at) * float(shot.said.get("speed", 1)) + float(shot.said.get("from", 0)) - 0.5)
                by = min((b - at for b, one in beeps if one == which + 1), key=abs, default=None)
                if by is None or abs(by) > ALLOWED:
                    wrong.append((name, round(at, 2), by))
        self.assertEqual(wrong, [])

    def test_shots_that_say_nothing_keep_their_time(self):
        """The first shots without their sound, a hole in the middle, only one that is heard; with a song, without, and one that comes late."""
        clip = self.names["plain"]
        for heard in ("0011", "1001", "0001", "0100"):
            for song in ("", '<music song="song" at="0"/>', '<music song="song" at="2.5"/>'):
                with self.subTest(heard, song=song):
                    shots = [f'<shot name="s{n}" clip="{clip}" from="{1.27 * n + 0.1:.2f}" seconds="{1.9 + 0.27 * n:.2f}" sound="{one}"/>' for n, one in enumerate(heard)]
                    (self.root / "quiet").mkdir(exist_ok=True)
                    maker = Maker(self.root / "quiet", self.clips, {"song": self.song})
                    film = maker.read(self.film(shots, song))
                    maker.film(maker.prepare(film, False), target := self.root / "quiet.mp4")
                    self.assertFalse(maker.quiet)
                    self.held(target, film, heard)

    def test_every_shot_of_every_kind_of_clip(self):
        shots, names = [], []
        for stem, clip in self.names.items():
            for begins, seconds, speed in ((0, 1.7, ""), (2.217, 3.3, ""), (1.9, 1.5, ' speed="1.25"')):
                names.append(f"{stem} from {begins}{speed}")
                shots.append(f'<shot name="s{len(names)}" clip="{clip}" from="{begins}" seconds="{seconds}" sound="1"{speed}/>')
        for what, more in (("alone", ""), ("with a song that goes down while somebody speaks", '<music song="song" at="0" under-speech=".35"/>')):
            with self.subTest(what):
                (self.root / "film").mkdir(exist_ok=True)
                maker = Maker(self.root / "film", self.clips, {"song": self.song})
                film = maker.read(self.film(shots, more))
                target = self.root / f"{len(more)}.mp4"
                maker.film(maker.prepare(film, False), target)
                self.held(target, film, names)

    def test_joins_and_the_first_cut(self):
        plain, dropped = self.names["plain"], self.names["dropped"]
        shots = [
            f'<shot name="a" clip="{plain}" from="1" seconds="2" sound="1"/><join seconds=".5" x="1"/>',
            f'<shot name="b" clip="{dropped}" from="2" seconds="3" sound="1"/><join seconds=".4" open="fade"/>',
            f'<shot name="c" clip="{plain}" from="3" seconds="2" sound="1"/>',
        ]
        (self.root / "joined").mkdir()
        maker = Maker(self.root / "joined", self.clips, {"song": self.song})
        film = maker.read(self.film(shots))
        for name, make in (("film", lambda to: maker.film(maker.prepare(film, False), to)), ("rough", lambda to: rough(maker, film, to))):
            with self.subTest(name):
                make(target := self.root / f"{name}.mp4")
                self.held(target, film, "abc")


if __name__ == "__main__":
    unittest.main()
