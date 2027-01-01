"""Making room when the person asks: what is told is what the disk gets back, only what can be made again goes, and it is made again
the same when somebody wants to see it."""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_film_in_4k as large
import test_one_film as whole

from clipen.editing import earlier_film, one_film, other_language
from clipen.projects import ProjectError, disk
from clipen.projects.tidying import ProjectTidier

BOX = '<layer name="card"><div style="position:absolute;left:{x}px;top:100px;width:300px;height:121px;background:#fff"></div></layer>'
TWO = '<film size="1920x1080" fps="30"><shot name="a" clip="c1" seconds=".4">{box}</shot><shot name="b" clip="c2" from="1" seconds=".4" sound="1"/></film>'


def used(folder):
    """What the disk holds of it: a file under two names once. Not by du, which a Mac has another one of."""
    there = {(i.st_dev, i.st_ino): i.st_blocks * 512 for path in (folder, *Path(folder).rglob("*")) for i in [path.lstat()]}
    return sum(there.values())


class DiskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def file(self, name, size=100_000):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(size))
        return path

    def test_a_file_under_two_names_is_there_once_and_goes_with_its_last_name(self):
        one = self.file("a/one")
        two = self.root / "two"
        os.link(one, two)
        single = disk.taken(self.root / "a")
        self.assertGreaterEqual(single, 100_000)
        self.assertEqual(disk.taken(self.root), single)
        self.assertEqual(disk.freed_by([one]), {})
        self.assertEqual(sum(disk.freed_by([one, two]).values()), single)

    def test_no_link_is_followed(self):
        outside = self.file("footage/clip.mp4")
        inside = self.root / "project"
        inside.mkdir()
        (inside / "away").symlink_to(outside.parent, target_is_directory=True)
        (inside / "clip.mp4").symlink_to(outside)
        self.assertEqual(list(disk.files(inside)), [])
        self.assertEqual(disk.freed_by([inside / "clip.mp4"]), {})

    def test_what_a_copy_shares_is_not_told_to_come_back(self):
        path = self.file("copy")
        with mock.patch.object(disk, "_own", return_value=4096):
            self.assertEqual(disk.freed_by([path]), {path: 4096})
        with mock.patch.object(disk, "_own", return_value=10**9):
            self.assertLess(disk.freed_by([path])[path], 200_000)


@unittest.skipIf(os.name == "nt", "measured with du")
class TidyingTests(large.FilmIn4kTests):
    for _name in [name for name in vars(large.FilmIn4kTests) if name.startswith("test_")]:
        locals()[_name] = None
    del _name

    def setUp(self):
        super().setUp()
        beside = tempfile.TemporaryDirectory()
        self.addCleanup(beside.cleanup)
        self.data = Path(beside.name)
        caches = mock.patch.dict(os.environ, {"CLIPEN_PAINT_CACHE": str(self.data / "cache" / "paintings")})
        caches.start()
        self.addCleanup(caches.stop)
        self.addCleanup(earlier_film.close)
        self.addCleanup(other_language.close)
        self.tidier = ProjectTidier(self.projects, self.data)
        self.home = self.projects.root / self.project
        self.films = self.home / "added-footage" / ".films"

    def two_versions(self):
        """(the film of the first, the film there is now)"""
        self.made(TWO.format(box=BOX.format(x=200)))
        first = self.repository.current_revision(self.project, self.key[2])
        now = self.refine(self.repository.get(self.project, self.key[2]), "白色方塊放右邊", ("write_film", {"film": TWO.format(box=BOX.format(x=900))}), whole.DONE)
        self.assertEqual((now.state, now.error_code), ("succeeded", None))
        return first, self.repository.current_revision(self.project, self.key[2])

    def previews(self):
        with self.projects.connect(self.project) as db:
            return {r["timeline_id"] for r in db.execute("SELECT timeline_id FROM preview_renders WHERE state='succeeded'")}

    def shots_of(self, revision):
        known = one_film.known_of(self.projects, self.project, revision.timeline)
        return known["shots"][0]["item_id"].rsplit("-", 1)[0]

    def kept(self):
        """What must be the same to the byte whatever is let go of."""
        places = [*(self.projects.root.parent / "footage").glob("*.mp4"), *(p for p in self.home.rglob("*") if p.is_file() and (p.suffix == ".html" or p.parent == self.films and p.suffix == ".json" or p.parent.name in {"agent-audio", "added-footage", "covers"}))]
        return {str(p): p.read_bytes() for p in places}

    def test_what_is_told_is_what_the_disk_gets_back_and_the_film_there_is_now_stays(self):
        first, now = self.two_versions()
        old, new = self.films / f"{self.shots_of(first)}.mp4", self.films / f"{self.shots_of(now)}.mp4"
        self.assertTrue(old.is_file() and new.is_file())
        self.assertGreater(old.stat().st_nlink, 1)
        left_behind = self.folder / ".whole-gone"
        left_behind.mkdir()
        (left_behind / "sound.wav").write_bytes(os.urandom(300_000))
        kept, picture, pieces = self.kept(), new.read_bytes(), {p.name for p in (self.folder / "pieces").glob("*.mp4")}
        (listed,) = self.tidier.sizes()["projects"]
        before = used(self.home)
        self.assertAlmostEqual(listed["size_bytes"], before, delta=300_000)  # du counts the folders too.
        freed = self.tidier.tidy(self.project)
        self.assertEqual(freed, listed["reclaimable_bytes"])
        self.assertAlmostEqual(before - used(self.home), freed, delta=300_000)
        self.assertEqual(self.kept(), kept)
        self.assertFalse(old.exists() or left_behind.exists() or (self.folder / "bare").exists() or list(self.films.glob("rough-*")))
        self.assertEqual(new.read_bytes(), picture)
        self.assertEqual(self.previews(), {now.revision_id})
        # The shots of the film there is now stay: a small change makes only the shot that became another.
        stay = {p.name for p in (self.folder / "pieces").glob("*.mp4")}
        self.assertEqual(len(stay), 2)
        self.assertLess(stay, pieces)
        self.assertEqual(self.tidier.sizes()["projects"][0]["reclaimable_bytes"], 0)
        self.assertEqual(self.played().read_bytes(), picture)

    def test_an_earlier_version_is_made_again_the_same_and_the_film_there_is_now_is_not_touched(self):
        first, now = self.two_versions()
        old = self.films / f"{self.shots_of(first)}.mp4"
        was = old.read_bytes()
        self.tidier.tidy(self.project)
        self.assertEqual(earlier_film.state(*self.key, first.revision_id)["state"], "gone")
        self.assertEqual(earlier_film.make(*self.key, first.revision_id)["state"], "making")
        self.assertRaises(ProjectError, self.tidier.tidy, self.project)  # Not while something is made in it.
        until = time.monotonic() + 90
        while (told := earlier_film.state(*self.key, first.revision_id))["state"] == "making":
            self.assertLess(time.monotonic(), until)
            time.sleep(0.05)
        self.assertEqual(told["state"], "ready", told)
        there = self.home / "previews" / (told["preview_url"].split("/")[-2] + ".mp4")
        self.assertEqual(there.stat().st_ino, old.stat().st_ino)
        self.assertEqual(len(there.read_bytes()), len(was))
        self.assertEqual(self.repository.current_revision(self.project, self.key[2]).revision_id, now.revision_id)
        self.assertEqual(self.coordinator.status(self.project)["production"]["preview"]["revision_id"], now.revision_id)
        self.assertEqual(self.previews(), {first.revision_id, now.revision_id})

    def test_going_back_to_a_version_that_was_let_go_of_plays_it(self):
        from clipen.editing import workbench

        first, now = self.two_versions()
        size = (self.films / f"{self.shots_of(first)}.mp4").stat().st_size
        self.tidier.tidy(self.project)
        workbench.edit(*self.key, "restore_revision", {"revision_id": first.revision_id, "summary": "還原"}, now.revision_id, "back")
        back = self.repository.current_revision(self.project, self.key[2])
        self.coordinator.workbench_render(self.project, self.key[2], back.revision_id)
        until = time.monotonic() + 90
        while self.coordinator.status(self.project)["production"]["preview"]["state"] != "succeeded":
            self.assertLess(time.monotonic(), until)
            time.sleep(0.1)
        self.assertEqual(self.played().stat().st_size, size)

    def test_a_film_that_could_not_be_made_again_stays(self):
        first, _ = self.two_versions()
        old = self.films / f"{self.shots_of(first)}.mp4"
        footage = self.projects.root.parent / "footage"
        shutil.move(footage, footage.with_name("elsewhere"))
        self.tidier.tidy(self.project)
        self.assertTrue(old.is_file())
        self.assertIn(first.revision_id, self.previews())
        shutil.move(footage.with_name("elsewhere"), footage)
        self.tidier.tidy(self.project)
        self.assertFalse(old.exists())

    def test_nothing_goes_while_something_is_made(self):
        self.two_versions()
        there = {p for p in self.home.rglob("*") if p.is_file()}
        for busy in (mock.patch("clipen.editing.film_export.exporting", return_value=True), mock.patch.dict(one_film.OWN_WORK, {"run": {}}), mock.patch("clipen.editing.film_elements.anything_under_way", return_value=True)):
            with busy, self.assertRaises(ProjectError) as raised:
                self.tidier.tidy(self.project)
            self.assertEqual(raised.exception.code, "tidy_busy")
            with busy:
                self.assertRaises(ProjectError, self.tidier.tidy_beside)
        self.assertEqual({p for p in self.home.rglob("*") if p.is_file()}, there)

    def test_what_is_kept_for_all_projects_goes_and_models_and_settings_stay(self):
        goes = [self.data / "cache" / "paintings" / "footage" / "k" / "1.jpg", self.data / "cache" / "custom-components" / "a" / "1.png", self.data / "provider-attempts" / ("agent-" + "0" * 32) / "log"]
        stays = [self.data / "models" / "asr.bin", self.data / "component-stills" / "s.png", self.data / "provider-attempts" / "account.json", self.data / "provider-attempts" / ("agent-" + "1" * 32) / "log"]
        for path in goes + stays:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(os.urandom(50_000))
        long_ago = time.time() - 3 * 86400
        os.utime(goes[2], (long_ago, long_ago))
        os.utime(goes[2].parent, (long_ago, long_ago))
        with mock.patch("clipen.projects.tidying._TEMPORARY", mock.Mock(match=lambda name: None)):
            told = self.tidier.sizes()["beside_bytes"]
            self.assertGreaterEqual(told, 150_000)
            before = used(self.data)
            self.assertEqual(self.tidier.tidy_beside(), told)
            self.assertAlmostEqual(before - used(self.data), told, delta=40_000)
            self.assertEqual([p.exists() for p in goes + stays], [False] * 3 + [True] * 4)
            self.assertEqual(self.tidier.sizes()["beside_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
