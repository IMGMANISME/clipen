"""Photos are footage like any other: read as they are looked at, a shot or part of a layer, and never written to."""

import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from made_heic import make as heic
from PIL import Image, ImageCms, ImageDraw

from clipen.media import stills


def scene(wide=1200, high=800):
    """Something with a colour of its own in every corner, so that it is seen when it is turned or mirrored."""
    image = Image.new("RGB", (wide, high), (90, 120, 150))
    draw = ImageDraw.Draw(image)
    for n, colour in enumerate(((220, 40, 40), (40, 200, 60), (40, 60, 220), (230, 210, 40))):
        x, y = n % 2 * wide * 3 // 4, n // 2 * high * 3 // 4
        draw.rectangle((x, y, x + wide // 4, y + high // 4), fill=colour)
    return image


def held(turned, when=None):
    exif = Image.Exif()
    exif[0x0112] = turned
    if when:
        exif.get_ifd(0x8769)[0x9003] = when
        exif.get_ifd(0x8769)[0x9011] = "+08:00"
    return exif


def off(one, two):
    return float(np.abs(np.asarray(one, int) - np.asarray(two, int)).mean())


class ReadTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)

    def test_every_way_a_phone_was_held_comes_out_upright(self):
        back = {
            2: "FLIP_LEFT_RIGHT",
            3: "ROTATE_180",
            4: "FLIP_TOP_BOTTOM",
            5: "TRANSPOSE",
            6: "ROTATE_90",
            7: "TRANSVERSE",
            8: "ROTATE_270",
        }
        upright = scene(600, 800)
        for turned, how in back.items():
            path = self.home / f"{turned}.jpg"
            upright.transpose(Image.Transpose[how]).save(path, quality=95, exif=held(turned, "2026:12:01 10:20:30"))
            told = stills.told(path)
            self.assertEqual((told.width, told.height, told.taken), (600, 800, "2026-12-01T10:20:30+08:00"))
            self.assertLess(off(stills.read(path), upright), 2, turned)
            small = stills.read(path, 150)
            self.assertEqual(small.size, (150, 200))
            self.assertLess(off(small, upright.resize((150, 200), Image.Resampling.LANCZOS)), 3, turned)

    def test_a_phones_heic_is_put_together_from_its_tiles_and_turned(self):
        upright = scene(600, 800)
        for turn, how in ((0, None), (1, "ROTATE_270"), (3, "ROTATE_90")):
            lies = upright.transpose(Image.Transpose[how]) if how else upright
            path = heic(self.home / f"{turn}.heic", lies, turn=turn, exif=held(1, "2026:12:01 10:20:30").tobytes())
            told = stills.told(path)
            self.assertEqual((told.width, told.height, told.taken), (600, 800, "2026-12-01T10:20:30+08:00"))
            self.assertLess(off(stills.read(path), upright), 4, turn)
        cut = self.home / "cut.heic"
        cut.write_bytes(path.read_bytes()[:600])
        # One that only calls itself a picture is not handed to whatever program could read it, and one too large to be is left alone.
        (self.home / "no.jpg").write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 9 9\n")
        vast = self.home / "vast.heic"
        vast.write_bytes(
            path.read_bytes().replace((800).to_bytes(2, "big") + (600).to_bytes(2, "big"), b"\xff\xff\xff\xff")
        )
        for broken in (cut, vast, self.home / "no.jpg"):
            with self.assertRaises(stills.NotRead):
                stills.told(broken)

    def test_what_is_clear_stands_before_something_it_is_seen_on(self):
        for ink, behind in (((20, 20, 20), 255), ((250, 250, 250), 0)):
            image = Image.new("RGBA", (200, 100), (255, 0, 255, 0))
            ImageDraw.Draw(image).rectangle((50, 25, 150, 75), fill=(*ink, 255))
            image.save(self.home / "clear.png")
            read = stills.read(self.home / "clear.png")
            self.assertEqual((read.mode, read.getpixel((2, 2)), read.getpixel((100, 50))), ("RGB", (behind,) * 3, ink))

    def test_colours_that_are_told_otherwise_are_brought_to_the_films(self):
        # In Lab the same numbers mean something else than on a screen: read as they stand the picture would be another.
        image = scene(200, 100)
        lab = ImageCms.createProfile("LAB")
        ImageCms.profileToProfile(image, ImageCms.createProfile("sRGB"), lab, outputMode="LAB").save(
            self.home / "lab.tif", icc_profile=ImageCms.ImageCmsProfile(lab).tobytes()
        )
        self.assertLess(off(stills.read(self.home / "lab.tif"), image), 3)
        deep = (np.linspace(0, 65535, 256, dtype=np.uint16)[None].repeat(4, 0)).copy()
        Image.fromarray(deep).save(self.home / "deep.png")
        self.assertLess(
            np.abs(np.asarray(stills.read(self.home / "deep.png"))[0, :, 0].astype(int) - np.arange(256)).max(), 2
        )

    def test_a_very_large_one_is_read_small_and_whole(self):
        path = self.home / "large.jpg"
        scene(12000, 9000).save(path, quality=80)
        self.assertEqual((stills.told(path).width, stills.told(path).height), (12000, 9000))
        self.assertEqual(stills.read(path, 640).size, (640, 480))


# In place of the browser that draws: what it is given of the clips is noted, and with an engine at hand it is drawn.
PROGRAM = """import json, os, sys
sys.path[:0] = {paths!r}
from clipen.onefilm import browser
from clipen.onefilm.given import Given
place = Given(*sys.argv[1:4], *map(int, sys.argv[4:]))
job = json.loads(place.text)
json.dump([len(place.read(at + "00001.jpg", folder + "/00001.jpg") or b"") for at, folder in job["folders"].items()], open({note!r}, "w"))
if os.environ.get("CLIPEN_TRY_ENGINE"):
    import contextlib
    from playwright import sync_api
    from test_sealed_browser import engine
    try:
        with sync_api.sync_playwright() as own, engine(own) as there:
            sync_api.sync_playwright = lambda: contextlib.nullcontext(None)
            browser._browser = lambda *_: there
            answer = browser.main(place)
    except Exception as error:
        answer = {{"error": repr(error)}}
    place.answer(answer)
else:
    for one in place.job()["wanted"]: place.keep(one["file"], b"PNG"); place.done()
    place.answer({{"said": {{}}, "trouble": []}})
"""

import test_one_film  # noqa: E402 - what is above needs none of what a film is made with

ONLY = (
    '<film size="1920x1080" fps="30">\n<shot name="up" clip="c1" seconds="1.2" camera="zoom: 1 -> 1.2; steady: 1"/>\n'
    '<shot name="two" clip="c2" seconds="1"/>\n</film>'
)
DONE = ("hand_over", {"says": "照片剪好了。", "missing": []})


class PhotoFilmTests(test_one_film.OneFilmTests):
    """The project of the films' own tests with photos in its folder."""

    def setUp(self):
        super().setUp()
        self.footage = next(self.projects.root.parent.glob("footage"))

    def photos(self, videos=False):
        if not videos:
            for one in self.footage.glob("*.mp4"):
                one.unlink()
        scene(1500, 2000).transpose(Image.Transpose.ROTATE_90).save(
            self.footage / "a.jpg", quality=92, exif=held(6, "2026:12:01 10:00:00")
        )
        heic(self.footage / "b.heic", scene(1024, 768), exif=held(1, "2026:12:01 11:00:00").tobytes())
        image = Image.new("RGBA", (800, 600), (0, 0, 0, 0))
        ImageDraw.Draw(image).ellipse((200, 100, 600, 500), fill=(20, 90, 200, 255))
        image.save(self.footage / "c.png")
        self.checked(self.projects.get_project(self.project))
        self.was = self.now()

    def now(self):
        return {
            p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.footage.iterdir()
        }

    def picture(self, path, second):
        import cv2

        film = cv2.VideoCapture(str(path))
        film.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
        return film.read()[1][:, :, ::-1]

    def test_a_film_of_photos_alone_plays_is_changed_and_leaves_them_as_they_were(self):
        self.photos()
        run = self.start(
            ("see_footage", {}),
            ("look_closer", {"places": [{"clip": "c2", "from": 0, "to": 3}]}),
            ("write_film", {"film": ONLY}),
            DONE,
        )
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        told = self.answers[0]["footage"]
        self.assertIn("c1 photo 1500x2000 · 12-01 10:00", told)
        self.assertIn("c2 photo 1024x768", told)
        self.assertIn("素材裡有照片", self.prompts[0])
        shown = self.picture(self.played(), 0.1)
        # Upright and filling the picture: its middle is what stands in the middle of the photo.
        self.assertLess(np.abs(shown[540, 960].astype(int) - [90, 120, 150]).max(), 12)
        timeline = self.repository.current_revision(self.project, run.run_id).timeline
        self.assertEqual([(i.start_frame, i.duration_frames) for i in timeline.tracks[0].items], [(0, 36), (36, 30)])
        layer = '<layer name="in"><div style="position:absolute;left:300px;top:200px;width:600px;height:450px"><footage clip="c3" style="width:100%;height:100%"></footage></div></layer>'
        for n, change in enumerate(
            (
                ('<shot name="two" clip="c2" seconds="1"/>', f'<shot name="two" clip="c2" seconds="1">{layer}</shot>'),
                ("zoom: 1 -> 1.2", "zoom: 1.2 -> 1"),
            )
        ):
            run = self.refine(
                run, f"改 {n}", ("change_film", {"changes": [{"find": change[0], "replace": change[1]}]}), DONE
            )
            self.assertEqual((run.state, run.error_code), ("succeeded", None))
            self.assertEqual(
                len(self.repository.current_revision(self.project, run.run_id).timeline.tracks[0].items), 2
            )
        from clipen.editing import one_film

        drawn = one_film.inside(
            self.projects, self.project, self.repository.current_revision(self.project, run.run_id).timeline
        )
        self.assertIn("in", [one["name"] for one in drawn])
        # Nothing trembles in a photo: that it was steadied is said nowhere.
        [up] = [one for one in drawn if one["kind"] == "shot" and one["shot"] == "up"]
        self.assertEqual([fact["is"] for fact in up["facts"]], ["zoom"])
        self.assertEqual(self.now(), self.was)

    @unittest.skipUnless(hasattr(socket, "AF_UNIX") and os.name == "posix", "needs a socket in a folder")
    def test_a_photo_in_a_layer_is_there_when_the_clipen_that_is_open_draws_for_the_tools(self):
        """onefilm/outside.py gives whoever draws only what is of this film: a photo is that too. With CLIPEN_TRY_ENGINE it is drawn."""
        from clipen.onefilm import drawing, elements, footage, outside

        self.photos()
        home = self.projects.root.parent / "film"
        home.mkdir()
        clips = footage.of(sorted(self.footage.iterdir()))
        name = next(k for k, one in clips.items() if one.path.endswith("b.heic"))
        shelf = footage.Shelf(home, clips, (640, 480))
        clip = shelf.whole(clips[name], width=640)
        shelf.need(clip, [0])
        note, program = home.parent / "note.json", home.parent / "program.py"
        program.write_text(PROGRAM.format(paths=[p for p in sys.path if p], note=str(note)))
        started = subprocess.Popen
        start = lambda command, **options: started([command[0], str(program), *command[3:]], **options)
        own = f'<div style="position:absolute;inset:0"><footage clip="{name}" style="width:100%;height:100%"></footage></div>'
        film = elements.read(f'<film size="640x480" fps="30"><shot name="s" clip="{name}" seconds="1"><layer name="in">{own}</layer></shot></film>')
        inside = {name: {"key": clip.key, "folder": str(clip.folder), "rate": 30.0, "frames": 1, "clip": clip}}
        with (
            mock.patch.dict(os.environ, {"CLIPEN_PAINTER": "", "CLIPEN_FILM_PAINTER": ""}),
            mock.patch.object(drawing, "painter", lambda: None),
            mock.patch.object(outside, "subprocess", types.SimpleNamespace(Popen=start, DEVNULL=subprocess.DEVNULL)),
            outside.Room(home) as room,
            mock.patch.object(drawing, "ROOM", room.where),
        ):
            sheets = drawing.Sheets(home / "sheets", film, inside, 30, 1)
            where = sheets.add(film.shots[0].layers[0], (640, 480), 1.0)
            sheets.draw({0: [0]})
        self.assertEqual(json.loads(note.read_text()), [clip.path(0).stat().st_size])
        if os.environ.get("CLIPEN_TRY_ENGINE"):
            drawn = np.asarray(Image.open(where / "00000.png").convert("RGB")).astype(int)
            self.assertLess(np.abs(drawn - np.asarray(Image.open(clip.path(0)).convert("RGB")).astype(int)).mean(), 3)

    def test_photos_and_clips_are_cut_together_and_what_is_marked_in_a_photo_is_found(self):
        self.photos(videos=True)
        film = (
            '<film size="1920x1080" fps="30">\n<shot name="clip" clip="{video}" from="1" seconds="1" sound="1"/>\n<join seconds=".4" x="1"/>\n'
            '<shot name="photo" clip="{photo}" seconds="1.5" speed="0: 1, end: 3"><mark name="m" kind="surface" points=".1 .1 .9 .1 .9 .9 .1 .9"/></shot>\n</film>'
        )

        def write(table):
            names = {source.still: name for name, source in table.job.clips.items()}
            self.answers.append(
                table.call("write_film", {"film": film.format(video=names[False], photo=names[True])}).payload
            )

        run = self.start(("see_footage", {}), write, DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertEqual(self.answers[-2]["shots"], ["clip 0.00-1.00", "photo 1.00-2.50"])
        self.assertEqual(self.now(), self.was)

    def test_an_ai_is_told_nothing_of_photos_where_there_are_none(self):
        run = self.start(("see_footage", {}), ("write_film", {"film": test_one_film.TWO}), test_one_film.DONE)
        self.assertEqual(run.state, "succeeded")
        self.assertFalse("素材裡有照片" in self.prompts[0])
        self.assertNotIn("photo", json.dumps(self.answers, ensure_ascii=False))

    def test_a_photo_needs_to_be_told_how_long_it_stays(self):
        from clipen.onefilm import paper

        with self.assertRaisesRegex(paper.Unclear, "give seconds"):
            paper.parse('<film><shot clip="c1"/></film>', {"c1": math.inf})


for name in [n for n in dir(test_one_film.OneFilmTests) if n.startswith("test_")]:
    setattr(PhotoFilmTests, name, None)  # Those are run where they stand.

if __name__ == "__main__":
    unittest.main()
