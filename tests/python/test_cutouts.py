"""Pictures that can be seen through and pictures that move: clear where they are clear, played as long as they last, over and over
where that is said, and never written to."""

import hashlib
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import test_one_film
from PIL import Image, ImageDraw

from clipen.editing import one_film
from clipen.media import stills
from clipen.media.discovery import kind_for_name
from clipen.media.models import AssetKind
from clipen.onefilm import cutouts, drawing, footage, paper
from clipen.onefilm.job import Job
from clipen.onefilm.making import Maker

SVG = (
    '<?xml version="1.0"?><!-- <svg width="1"> --><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><script>document.documentElement.innerHTML=""</script>'
    '<image href="https://example.com/x.png" width="9" height="9"/><circle cx="100" cy="100" r="80" fill="#e33"/></svg>'
)


def ball(n, size=240, behind=(0, 0, 0, 0)):
    """A red ball at the n-th of twelve places of a round, before nothing."""
    image, at = Image.new("RGBA", (size, size), behind), n / 6 * math.pi
    x, y = size / 2 + 70 * math.cos(at), size / 2 + 70 * math.sin(at)
    ImageDraw.Draw(image).ellipse((x - 40, y - 40, x + 40, y + 40), fill=(230, 60, 40, 255))
    return image


def moving(path, frames=12, long=80, **more):
    pictures = [ball(n, **more) for n in range(frames)]
    pictures[0].save(path, save_all=True, append_images=pictures[1:], duration=long, loop=0, disposal=2, **({"lossless": True} if path.suffix == ".webp" else {}))
    return path


def film(folder, path, *code):
    for n in range(30):
        ball(n * 12 / 30).save(folder / f"{n:03d}.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "30", "-i", str(folder / "%03d.png"), *code, str(path)], check=True)
    for one in folder.glob("0*.png"):
        one.unlink()
    return path


def logo(path):
    image = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((10, 10, 890, 290), 60, fill=(20, 60, 140, 255))
    image.save(path)
    return path


class CutoutTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        (self.home / "own").mkdir()
        self.made = self.home / "made"

    def shown(self, source, n=0, width=None):
        """A picture of it with its clear parts, as a layer gets it."""
        shelf = footage.Shelf(self.home / "job", {"x": source}, (1920, 1080))
        clip = shelf.whole(source, width=width or source.width, clear=True)
        shelf.need(clip, [n], few=True)
        self.assertEqual(clip.path(n).suffix, ".png")
        return np.asarray(Image.open(clip.path(n)))

    def test_whatever_it_is_kept_as_it_is_clear_where_nothing_is(self):
        own = self.home / "own"
        files = [moving(own / name) for name in ("a.gif", "b.webp", "c.png")]
        files.append(film(self.home, own / "d.mov", "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"))
        files.append(film(self.home, own / "e.webm", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "2M"))
        was = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        for path in files:
            source = footage.probe(path, "x", self.made)
            self.assertFalse(source.still, path.name)
            self.assertEqual((source.origin, source.width, source.height), (str(path), 240, 240), path.name)
            self.assertAlmostEqual(source.seconds, 0.96 if path.suffix not in (".mov", ".webm") else 1.0, delta=0.05)
            for third in (0, 1, 2):
                n = round(third / 3 * source.seconds * source.rate)
                seen, at = self.shown(source, n), n / float(source.rate) / (0.08 if path.suffix not in (".mov", ".webm") else 1 / 12) // (1 if path.suffix not in (".mov", ".webm") else 1e-9) * (1 if path.suffix not in (".mov", ".webm") else 1e-9) / 6 * math.pi
                x, y = round(120 + 70 * math.cos(at)), round(120 + 70 * math.sin(at))
                self.assertEqual(seen[2, 2, 3], 0, path.name)
                self.assertGreater(seen[y, x, 3], 250, path.name)
                self.assertLess(np.abs(seen[y, x, :3].astype(int) - (230, 60, 40)).max(), 20, path.name)
            solid = subprocess.run(["ffmpeg", "-v", "error", "-i", source.path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
            self.assertGreater(min(solid[:3]), 245, path.name)
        self.assertEqual(was, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in files})

    def test_one_that_hides_nothing_or_does_not_move_is_no_more_than_it_was(self):
        solid = footage.probe(moving(self.home / "own/solid.gif", behind=(230, 230, 250, 255)), "x", self.made)
        self.assertEqual((solid.clear, solid.still), ("", False))
        ball(0).save(self.home / "own/one.gif")
        one = footage.probe(self.home / "own/one.gif", "x", self.made)
        self.assertEqual((one.still, one.origin, bool(one.clear)), (True, "", True))
        ball(0, behind=(9, 9, 9, 255)).save(self.home / "own/full.png")
        self.assertEqual(footage.probe(self.home / "own/full.png", "x", self.made).clear, "")
        # A film that could be clear and is not is read as it always was.
        path = self.home / "own/f.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x240:d=1", "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", str(path)], check=True)
        self.assertEqual((footage.probe(path, "x", self.made).path, footage.probe(path, "x", self.made).origin), (str(path), ""))

    def test_a_drawing_is_drawn_by_itself_and_reaches_nothing(self):
        path = self.home / "own/logo.svg"
        path.write_text(SVG)
        self.assertEqual((stills.told(path).width, stills.told(path).height), (2000, 1000))
        source = footage.probe(path, "x", self.made)
        self.assertEqual((source.still, source.origin), (True, str(path)))
        seen = self.shown(source, width=400)
        self.assertEqual((seen[5, 300, 3], seen[100, 100].tolist()), (0, [238, 51, 51, 255]))
        self.assertEqual(kind_for_name("logo.svg"), AssetKind.IMAGE)
        for wrong in ("<svg", '<svg width="0" viewBox="0 0 0 0"/>', '<svg viewBox="0 0 9000 1"/>'):
            path.write_text(wrong)
            self.assertIsNone(footage.probe(path, "x", self.made))

    def test_of_one_without_end_only_the_beginning_is_used(self):
        with mock.patch.object(cutouts, "MOST_FRAMES", 5):
            source = footage.probe(moving(self.home / "own/long.gif"), "x", self.made)
        self.assertTrue(source.cut)
        self.assertAlmostEqual(source.seconds, 0.4, delta=0.03)

    def test_what_was_made_of_it_is_made_again_when_it_was_cleared_away(self):
        clips = footage.of([moving(self.home / "own/a.gif")], made=self.made)
        Job.begin(self.home / "job", clips, {}, "剪", size=(1280, 720))
        for one in self.made.iterdir():
            one.unlink()
        again = Job(self.home / "job").clips["c1"]
        self.assertTrue(Path(again.path).is_file() and Path(again.clear).is_file())
        self.assertEqual(again.file, str(self.home / "own/a.gif"))

    def test_films_drawn_before_keep_what_was_drawn(self):
        """Whatever the page learned to do for these changes nothing for the others, so their layers are not drawn again."""
        said = drawing._drawn_by()
        for new in ("f.loop", "clip.clear", "loop:"):
            self.assertNotIn(new, said)

    def test_it_stands_over_the_footage_and_begins_again(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=1280x720:r=30:d=4", "-pix_fmt", "yuv420p", str(self.home / "own/blue.mp4")], check=True)
        clips = footage.of([self.home / "own/blue.mp4", moving(self.home / "own/spin.gif"), logo(self.home / "own/logo.png")], made=self.made)
        names = {Path(s.file).name: n for n, s in clips.items()}
        text = (
            f'<film size="1280x720" fps="25"><shot name="s" clip="{names["blue.mp4"]}" seconds="3">'
            f'<layer name="sticker"><footage clip="{names["spin.gif"]}" loop="1" style="position:absolute;left:100px;top:100px;width:240px;height:240px"></footage></layer>'
            f'<layer name="logo"><footage clip="{names["logo.png"]}" style="position:absolute;right:40px;bottom:40px;width:450px;height:150px"></footage></layer></shot></film>'
        )
        maker = Maker(self.home / "film", clips)
        made = maker.prepare(maker.read(text), False)
        for frame in (0, 6, 24 + 6, 48 + 6):
            [seen] = maker.frames(made, [frame])
            blue = seen[600, 100]
            at = frame % 24 // 2 / 6 * math.pi
            x, y = round(220 + 70 * math.cos(at)), round(220 + 70 * math.sin(at))
            self.assertLess(np.abs(seen[y, x].astype(int) - (40, 60, 230)).max(), 16, frame)
            self.assertLess(np.abs(seen[104, 104].astype(int) - blue).max(), 4, frame)  # The corner of the sticker is clear.
            self.assertLess(np.abs(seen[532, 792].astype(int) - blue).max(), 6)  # And so is the logo's.
            self.assertLess(np.abs(seen[605, 1000].astype(int) - (140, 60, 20)).max(), 12)


class CutoutFilmTests(test_one_film.OneFilmTests):
    def test_a_film_with_a_logo_and_a_sticker_is_told_of_them_and_leaves_them_as_they_were(self):
        folder = self.projects.root.parent / "footage"
        moving(folder / "貼紙.gif")
        logo(folder / "標誌.png")
        (folder / "圖.svg").write_text(SVG)
        self.checked(self.projects.get_project(self.project))
        was = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}

        def write(table):
            names = {Path(s.file).suffix: n for n, s in table.job.clips.items() if Path(s.file).suffix != ".mp4"}
            clip = next(n for n, s in table.job.clips.items() if s.file.endswith(".mp4"))
            layer = lambda name, kind, more: f'<layer name="{name}"><footage clip="{names[kind]}" {more} style="position:absolute;left:{200 if kind == ".gif" else 900}px;top:300px;width:400px"></footage></layer>'
            self.answers.append(table.call("write_film", {"film": f'<film size="1920x1080" fps="30"><shot name="a" clip="{clip}" seconds="2">{layer("貼紙", ".gif", "loop=1")}{layer("標誌", ".png", "")}</shot><shot name="b" clip="{names[".gif"]}" seconds="0.9"/><shot name="c" clip="{names[".svg"]}" seconds="1"/></film>'}).payload)

        run = self.start(("see_footage", {}), write, test_one_film.DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("這次的素材裡有透明的圖", self.prompts[0])
        told = self.answers[0]["footage"]
        self.assertRegex(told, r"c\d 1.0s 240x240 .*see-through where it is empty · an animation")
        self.assertRegex(told, r"c\d photo 900x300 .*see-through")
        timeline = self.repository.current_revision(self.project, run.run_id).timeline
        self.assertEqual([(one["name"], one["file"]) for one in one_film.inside(self.projects, self.project, timeline) if one["kind"] == "footage"], [("貼紙", "貼紙"), ("標誌", "標誌")])
        self.assertTrue(self.played().is_file())
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in was}, was)

    def test_an_ai_is_told_nothing_of_them_where_there_are_none(self):
        run = self.start(("see_footage", {}), ("write_film", {"film": test_one_film.TWO}), test_one_film.DONE)
        self.assertEqual(run.state, "succeeded")
        self.assertNotIn("see-through", self.prompts[0])
        self.assertEqual(paper.footage_in('<footage clip="c1">'), [("c1", 0, 1, False)])


for name in [n for n in dir(test_one_film.OneFilmTests) if n.startswith("test_")]:
    setattr(CutoutFilmTests, name, None)  # Those are run where they stand.

if __name__ == "__main__":
    unittest.main()
