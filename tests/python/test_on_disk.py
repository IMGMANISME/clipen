"""What is written to be read again is there whole or not at all, and a project that is away is not made anew in its place."""

import errno
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from clipen import on_disk

PROJECT = "prj_" + "0" * 32


class OnDiskTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()

    def test_what_was_there_stays_when_there_is_no_room(self):
        file = self.root / "中文.json"
        on_disk.write(file, "一")
        self.assertEqual(file.read_text(encoding="utf-8"), "一")
        with mock.patch("clipen.on_disk.os.replace", side_effect=OSError(errno.ENOSPC, "full")), self.assertRaises(OSError):
            on_disk.write(file, b"two")
        self.assertEqual(file.read_text(encoding="utf-8"), "一")
        self.assertEqual([one.name for one in self.root.iterdir()], ["中文.json"])

    def test_an_empty_file_is_not_there(self):
        (empty := self.root / "00001.jpg").touch()
        self.assertFalse(on_disk.there(empty))
        self.assertFalse(on_disk.there(self.root / "none"))
        on_disk.write(empty, b"x")
        self.assertTrue(on_disk.there(empty))

    def test_pictures_for_which_there_was_no_room_are_not_taken(self):
        (good := self.root / "1.jpg").write_bytes(b"x")
        self.assertEqual(on_disk.taken_out([good], b"some warning"), [good])
        with self.assertRaises(OSError) as said:
            on_disk.taken_out([good], b"av_interleaved_write_frame(): No space left on device")
        self.assertEqual(said.exception.errno, errno.ENOSPC)
        (self.root / "2.jpg").touch()
        with self.assertRaises(OSError):
            on_disk.taken_out(sorted(self.root.glob("*.jpg")))

    def test_a_project_that_is_away_is_not_made_anew(self):
        inside = self.root / "projects" / PROJECT / "agent-production" / "run" / "onefilm" / "frames"
        with self.assertRaises(FileNotFoundError):
            on_disk.folder(inside)
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(FileNotFoundError):
            on_disk.folder(self.root / "projects" / PROJECT)
        (self.root / "projects" / PROJECT).mkdir(parents=True)
        self.assertTrue(on_disk.folder(inside).is_dir())
        on_disk.folder(inside)
        if os.name != "nt":
            self.assertEqual(on_disk.folder(inside / "own", mode=0o700).stat().st_mode & 0o777, 0o700)
        self.assertTrue(on_disk.folder(self.root / "elsewhere" / "deep").is_dir())

    def test_pictures_left_empty_by_a_full_disk_are_taken_out_again(self):
        """A film was stopped by a full disk; once there was room its cut never came, because the empty pictures passed for real ones."""
        from clipen.onefilm import footage

        (clips := self.root / "clips").mkdir()
        subprocess.run([footage.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=2", "-pix_fmt", "yuv420p", str(clips / "a.mp4")], check=True)
        [source] = footage.of([clips / "a.mp4"]).values()
        shelf = footage.Shelf(self.root / "film", {source.name: source}, (320, 180))
        clip, run = shelf.whole(source, width=320), subprocess.run

        def full(command, **options):
            done = run(command, **options)
            if "-start_number" in command:
                for one in sorted(Path(command[-1]).parent.glob("*.jpg"))[5:]:
                    one.write_bytes(b"")
            return done

        with mock.patch.object(footage.subprocess, "run", full), self.assertRaises(OSError) as said:
            shelf.need(clip, [0, 20])
        self.assertEqual(said.exception.errno, errno.ENOSPC)
        self.assertEqual(list(clip.folder.glob("*.jpg")), [])
        clip.path(20).write_bytes(b"")  # As an earlier Clipen left it.
        shelf.need(clip, [0, 20])
        self.assertTrue(all(on_disk.there(clip.path(n)) for n in (0, 20)))

    def test_a_film_the_full_disk_stopped_says_so_though_there_is_room_again(self):
        from clipen.editing.one_film import _Round

        film = SimpleNamespace(projects=SimpleNamespace(root=self.root), full_at=time.monotonic(), session={"sources": []}, project_id=PROJECT)
        with mock.patch("clipen.trouble.of_the_disk", return_value=None), mock.patch("clipen.trouble.of_the_footage", return_value=None):
            self.assertEqual(_Round._stood_in_the_way(film, RuntimeError("the AI stopped")), ("disk_full", None))
            film.full_at = None
            self.assertIsNone(_Round._stood_in_the_way(film, RuntimeError("the AI stopped")))


if __name__ == "__main__":
    unittest.main()
