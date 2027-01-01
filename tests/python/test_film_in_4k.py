"""A film made whole, exported in 4K: made anew from its footage, with the film that was watched and the footage left as they are."""

import hashlib
import json
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_one_film as whole

from clipen.domain import EffectRequest
from clipen.editing import film_export, film_in_4k
from clipen.projects import ProjectError
from clipen.rendering.scratch import sweep_4k

BOX = '<layer name="card"><div style="position:absolute;left:200px;top:100px;width:300px;height:121px;background:#fff"></div></layer>'
FILM = f'<film size="1920x1080" fps="30"><shot name="a" clip="c1" seconds=".4">{BOX}</shot><shot name="b" clip="c2" from="1" seconds=".4" sound="1"/><shot name="c" clip="c1" from="2" seconds=".4" camera="zoom: 1.6"/></film>'


class FilmIn4kTests(whole.OneFilmTests):
    """The same project with footage in 4K."""

    def setUp(self):
        run = subprocess.run

        def sharp(command, *args, **more):
            return run([c.replace("color=red:s=1280x720", "testsrc2=s=3840x2160").replace("color=blue:s=1280x720", "testsrc=s=3840x2160") for c in command], *args, **more)

        with mock.patch.object(whole.subprocess, "run", sharp):
            super().setUp()
        self.addCleanup(film_export._jobs.clear)
        shown = mock.patch("clipen.editing.resolve_export.reveal")
        shown.start()
        self.addCleanup(shown.stop)

    def made(self, film=FILM):
        run = self.start(("write_film", {"film": film}), whole.DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.key = (self.repository, self.project, run.run_id)
        self.folder = self.projects.root / self.project / "agent-production" / run.run_id / "onefilm"
        return run

    def offered(self, **more):
        said = film_export.options(*self.key, **{"quality": "high", **more})
        return said, {r["short_side"]: r["off"] for r in said["resolutions"]}

    def exported(self, side=2160, quality="high"):
        film_export.start(*self.key, side, quality)
        return self.over()

    def over(self):
        until = time.monotonic() + 400  # Some 100 s where other tests run beside it.
        while (job := film_export.status(*self.key[1:]))["state"] == "running":
            self.assertLess(time.monotonic(), until, job)
            time.sleep(0.05)
        film_export._jobs[self.key[1:]]["_thread"].join(10)
        return job

    def standing(self):
        """The footage and the finished film, to the byte."""
        films = self.projects.root / self.project / "added-footage" / ".films"
        files = [*films.iterdir(), *(self.projects.root.parent / "footage").glob("*.mp4")]
        return {f.name: (hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns) for f in files}

    # What a film made whole does by itself is tried in test_one_film.
    for _name in [name for name in vars(whole.OneFilmTests) if name.startswith("test_")]:
        locals()[_name] = None
    del _name

    def test_it_is_made_from_the_footage_and_nothing_that_was_there_becomes_different(self):
        self.made()
        said, off = self.offered()
        self.assertEqual(off, {720: None, 1080: None, 2160: None})
        # The third is shown 1.6 times closer: fewer than nine of ten points come from the footage.
        self.assertEqual((said["in_4k"]["shots"], said["in_4k"]["real"], said["in_4k"]["there"]), (3, [1, 2], 0))
        self.assertNotIn("measuring", said["in_4k"])
        before = self.standing()
        job = self.exported()
        self.assertEqual((job["state"], job["error"]), ("succeeded", None))
        self.assertEqual((job["in_4k"]["real"], job["in_4k"]["taken"]), ([1, 2], []))
        probe = lambda path, what: json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", what, "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout)
        video = next(s for s in probe(job["path"], "stream=codec_type,width,height,nb_frames")["streams"] if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"], video["nb_frames"]), (3840, 2160, "36"))
        sound = lambda path: subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", "md5", "-"], capture_output=True, text=True, check=True).stdout
        film = next((self.projects.root / self.project / "added-footage" / ".films").glob("film-*.mp4"))
        self.assertEqual(sound(job["path"]), sound(film))
        self.assertEqual(self.standing(), before)
        # What it was drawn from is gone; the shots stay for the next one, which takes them as they are.
        self.assertEqual({p.name for p in (self.folder / "in-4k").iterdir()}, {"pieces", "shots.json"})
        self.assertEqual(self.offered()[0]["in_4k"]["there"], 3)
        with mock.patch.object(film_in_4k._Maker, "one_by_one", side_effect=AssertionError("made again")):
            again = self.exported()
        self.assertEqual(again["state"], "succeeded")
        self.assertEqual(Path(again["path"]).read_bytes(), Path(job["path"]).read_bytes())
        film_export.clear_4k(*self.key)
        self.assertEqual((self.offered()[0]["in_4k"]["there"], self.standing()), (0, before))

    def test_one_that_was_stopped_goes_on_from_the_shots_that_are_there(self):
        self.made()
        before, made = self.standing(), []
        plain = film_in_4k._Maker.made_one

        def stops(maker, n):
            plain(maker, n)
            made.append(n)
            if len(made) == 1:
                film_export.cancel(*self.key[1:])

        with mock.patch.object(film_in_4k._Maker, "made_one", stops):
            self.assertEqual(self.exported()["state"], "cancelled")
        there = self.offered()[0]["in_4k"]["there"]
        self.assertGreaterEqual(there, 1)
        self.assertLess(there, 3)
        self.assertEqual(self.standing(), before)
        self.assertEqual(list((self.projects.root / self.project / "exports").glob("export_*")), [])
        first = len(made)
        with mock.patch.object(film_in_4k._Maker, "made_one", lambda maker, n: (plain(maker, n), made.append(n))):
            self.assertEqual(self.exported()["state"], "succeeded")
        self.assertEqual((sorted(made), len(made) - first), ([0, 1, 2], 3 - there))

    def test_closing_clipen_keeps_the_shots_and_says_so(self):
        self.made()
        plain, there = film_in_4k._Maker.made_one, threading.Event()
        with mock.patch.object(film_in_4k._Maker, "made_one", lambda maker, n: (plain(maker, n), there.set(), time.sleep(0.3))):
            film_export.start(*self.key, 2160, "high")
            self.assertTrue(there.wait(90))
            time.sleep(0.1)
            film_export.close(20)
        self.addCleanup(setattr, film_export, "_closing", False)
        film_export._closing = False
        film_export._jobs.clear()
        said, _ = self.offered()
        self.assertEqual((said["job"]["state"], said["job"]["short_side"]), ("interrupted", 2160))
        self.assertGreaterEqual(said["in_4k"]["there"], 1)

    def deleted(self):
        project = self.projects.get_project(self.project)
        return self.projects.delete_project(self.project, str(uuid.uuid4()), project.revision, project.name)

    def test_a_project_is_not_deleted_under_its_export_and_nothing_of_it_comes_back_after(self):
        self.made()
        footage = {f.name: f.read_bytes() for f in (self.projects.root.parent / "footage").glob("*.mp4")}
        plain, there, go = film_in_4k._Maker.made_one, threading.Event(), threading.Event()
        with mock.patch.object(film_in_4k._Maker, "made_one", lambda maker, n: (plain(maker, n), there.set(), go.wait(60))):
            film_export.start(*self.key, 2160, "high")
            self.assertTrue(there.wait(90))
            with self.assertRaises(ProjectError) as busy:
                self.deleted()
            self.assertEqual(busy.exception.code, "project_busy")
            go.set()
            self.assertEqual(self.over()["state"], "succeeded")
        self.offered(side=2160)  # How long it takes and how large it comes out are being found out.
        self.deleted()
        self.assertFalse([t.name for t in threading.enumerate() if t.name in ("clipen-4k-time", "clipen-export-size")])
        self.assertEqual((self.projects.list_projects(), (self.projects.root / self.project).exists()), ((), False))
        self.assertEqual({name: (self.projects.root.parent / "footage" / name).read_bytes() for name in footage}, footage)

    def test_a_shot_that_fails_or_comes_out_otherwise_is_taken_from_the_film_and_told(self):
        self.made()
        plain = film_in_4k._Maker.prepare

        def fails(maker, film, draft, only=None):
            if only == 1:
                raise RuntimeError("no")
            return plain(maker, film, draft, only)

        looks = film_in_4k.alike
        with mock.patch.object(film_in_4k._Maker, "prepare", fails), mock.patch.object(film_in_4k, "alike", lambda *a: 0.2 if a[1] == 0 else looks(*a)), mock.patch("clipen.errorlog.note") as noted:
            job = self.exported()
        self.assertEqual((job["state"], job["in_4k"]["taken"], job["in_4k"]["real"]), ("succeeded", [1, 2], []))
        self.assertTrue(noted.called)

    def test_another_picture_is_told_from_the_same_one(self):
        run = self.made(FILM.replace(BOX, ""))
        plain = next((self.projects.root / self.project / "added-footage" / ".films").glob("film-*.mp4"))
        self.assertGreater(film_in_4k.alike(plain, 0, plain, 12, 30), 0.99)
        boxed = plain.with_name("boxed.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(plain), "-vf", "drawbox=200:100:400:240:white:fill", str(boxed)], check=True)
        self.assertLess(film_in_4k.alike(plain, 0, boxed, 12, 30), film_in_4k.SAME)
        self.assertEqual(run.state, "succeeded")

    def test_without_its_footage_only_the_smaller_sizes_are_left(self):
        self.made()
        footage = self.projects.root.parent / "footage"
        (footage / "1.mp4").rename(footage / "elsewhere")
        _, off = self.offered()
        self.assertEqual((off[720], off[1080]), (None, None))
        self.assertIn("1.mp4", off[2160])
        with self.assertRaises(ProjectError) as refused:
            film_export.start(*self.key, 2160, "best")
        self.assertEqual(refused.exception.code, "export_not_in_4k")
        self.assertEqual(self.exported(1080)["state"], "succeeded")

    def test_too_little_room_is_said_before_anything_is_made(self):
        self.made()
        with mock.patch.object(film_export.shutil, "disk_usage", return_value=SimpleNamespace(free=300_000_000)), self.assertRaises(ProjectError) as refused:
            film_export.start(*self.key, 2160, "best")
        self.assertEqual(refused.exception.code, "export_no_space")
        self.assertFalse((self.folder / "in-4k").exists())

    def test_how_long_it_takes_is_tried_out_while_4k_is_chosen(self):
        self.made()
        before = self.standing()
        self.assertTrue(self.offered(side=2160)[0]["in_4k"]["measuring"])
        until = time.monotonic() + 90
        while (said := self.offered(side=2160)[0]["in_4k"]).get("measuring"):
            self.assertLess(time.monotonic(), until)
            time.sleep(0.1)
        least, most = said["seconds"]
        self.assertTrue(0 < least < most, said)
        self.assertEqual(self.standing(), before)

    def test_nothing_is_offered_where_no_shot_would_be_real(self):
        self.made(FILM.replace('from="1"', 'from="1" camera="zoom: 1.5"').replace('seconds=".4">', 'seconds=".4" camera="zoom: 1.5">', 1))
        _, off = self.offered()
        self.assertIn("點數", off[2160])

    def test_shots_nobody_came_back_for_go_after_a_week(self):
        with tempfile.TemporaryDirectory() as home:
            place = Path(home) / "agent-production" / "run" / "onefilm" / "in-4k"
            (place / "pieces").mkdir(parents=True)
            self.assertEqual((sweep_4k(Path(home)), place.exists()), (0, True))
            self.assertEqual((sweep_4k(Path(home), time.time() + 8 * 86400), place.exists()), (1, False))


for name in [n for n in dir(whole.OneFilmTests) if n.startswith("test_")]:
    setattr(FilmIn4kTests, name, None)  # Those are run where they stand.


class ShareTests(unittest.TestCase):
    def test_how_much_of_a_picture_comes_from_the_footage(self):
        share = film_in_4k.share
        self.assertEqual(share((3840, 2160), (3840, 2160), [1.0]), 1.0)
        self.assertEqual(share((3840, 2160), (3840, 2160), [2.0]), 0.5)
        self.assertEqual(share((1920, 1080), (3840, 2160), [1.0]), 0.5)
        # Landscape in 4K, cropped to an upright picture.
        self.assertEqual(share((3840, 2160), (2160, 3840), [1.0]), 0.562)
        self.assertEqual(share((7680, 4320), (3840, 2160), [1.0, 2.0]), 1.0)
        self.assertEqual(film_in_4k.real([1.0, 0.89, None, None], [4]), [1, 3])

    def test_a_film_cut_on_the_timeline_is_looked_at_shot_by_shot(self):
        import test_skill_production as fixtures

        f = fixtures.SkillProductionTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        f.cut()
        key = (f.repository, f.project.project_id, f.run.run_id)
        timeline = f.repository.current_revision(*key[1:]).timeline
        with f.repository.projects.connect(key[1]) as db:
            rows = db.execute("SELECT rowid, details_json FROM media_streams WHERE kind='video'").fetchall()
            upright = timeline.height > timeline.width
            for row in rows:
                size = {"width": 2160, "height": 3840} if upright else {"width": 3840, "height": 2160}
                db.execute("UPDATE media_streams SET details_json=? WHERE rowid=?", (json.dumps({**json.loads(row["details_json"]), **size, "rotation": 0}), row["rowid"]))
            db.commit()
        shares, sharp = film_export._shares(f.repository, key[1], timeline)
        self.assertTrue(all(sharp) and all(s == 1.0 for s in shares), shares)
        from dataclasses import replace

        track = next(t for t in timeline.tracks if t.kind.value == "video")
        closer = replace(track.items[0], effects=(EffectRequest("video.punch_in", {"scale": 1.5}),))
        moved = replace(timeline, tracks=tuple(replace(t, items=(closer, *t.items[1:])) if t is track else t for t in timeline.tracks))
        self.assertAlmostEqual(film_export._shares(f.repository, key[1], moved)[0][0], 0.667, 2)


if __name__ == "__main__":
    unittest.main()
