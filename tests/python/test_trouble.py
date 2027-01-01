"""What stood in the way is told from the computer itself: a disk that is full or gone, footage that is not where it was."""

import errno
import tempfile
import threading
import unittest
import uuid
from collections import namedtuple
from pathlib import Path
from unittest import mock

from clipen import trouble
from clipen.projects import ProjectError, ProjectRepository

Usage = namedtuple("Usage", "total used free")


class TroubleTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.projects = ProjectRepository(self.root / "projects")
        self.one = self.projects.create_project(str(uuid.uuid4()), "一")

    def test_a_full_disk_is_said_and_not_taken_for_a_damaged_project(self):
        with mock.patch("clipen.trouble.shutil.disk_usage", return_value=Usage(10, 10, 0)):
            with mock.patch("clipen.projects.storage.sqlite3.connect", side_effect=__import__("sqlite3").OperationalError("disk I/O error")):
                with self.assertRaises(ProjectError) as said:
                    self.projects.get_project(self.one.project_id)
                self.assertEqual((said.exception.code, said.exception.status_code), ("disk_full", 507))
                with self.assertRaises(ProjectError) as said:  # Nor are all of them told as damaged.
                    self.projects.list_projects()
                self.assertEqual(said.exception.code, "disk_full")

    def test_the_error_itself_tells_it_too(self):
        try:
            try:
                raise OSError(errno.ENOSPC, "No space left on device")
            except OSError as inner:
                raise RuntimeError("a film could not be written") from inner
        except RuntimeError as error:
            self.assertEqual(trouble.of_the_disk(self.projects.root, error), "disk_full")
        self.assertEqual(trouble.of_the_disk(self.projects.root, OSError(errno.EROFS, "ro")), "disk_readonly")
        self.assertIsNone(trouble.of_the_disk(self.projects.root, OSError(errno.ENOENT, "no")))

    def test_a_disk_that_is_away_is_not_a_project_that_is_lost_and_comes_back_by_itself(self):
        self.projects.root.rename(self.root / "away")
        for ask in (lambda: self.projects.get_project(self.one.project_id), self.projects.list_projects):
            with self.assertRaises(ProjectError) as said:
                ask()
            self.assertEqual(said.exception.code, "workspace_moved")  # Moved on the computer's own disk: there is none to connect.
            with mock.patch("clipen.projects.mounts.is_away", return_value=True), self.assertRaises(ProjectError) as said:
                ask()
            self.assertEqual(said.exception.code, "workspace_gone")
        self.assertFalse(self.projects.root.exists())  # Nothing is made where the disk would be.
        (self.root / "away").rename(self.projects.root)
        self.assertEqual([p.project_id for p in self.projects.list_projects()], [self.one.project_id])

    def test_how_something_ended_is_written_down_once_there_is_room_again(self):
        tries, closing = [], threading.Event()

        def write():
            tries.append(1)
            if len(tries) < 3:
                raise ProjectError("disk_full", "滿了", status_code=507)
            return "written"

        self.assertEqual(trouble.written(write, closing, 0.01), "written")
        closing.set()
        tries.clear()
        with self.assertRaises(ProjectError):  # Clipen is closing: nobody waits for that.
            trouble.written(write, closing, 0.01)
        self.assertEqual(len(tries), 1)


if __name__ == "__main__":
    unittest.main()
