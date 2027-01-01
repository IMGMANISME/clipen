"""Moving the desktop app's projects to another folder: all of them arrive or none do, and only then do the old go."""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from test_project_importing import ImportingFixture, contents

from clipen.projects import ProjectRepository, moving
from clipen.rendering import PreviewRenderRepository
from clipen.workspace import WorkspaceError


class MovingTests(ImportingFixture, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.disk = self.old.parent / "disk" / "Clipen App"
        self.disk.mkdir(parents=True)
        self.there = self.disk / ".clipen" / "projects"

    def test_projects_arrive_checked_before_the_old_ones_go(self) -> None:
        latest = self.film("rev-1")
        before = contents(self.old)
        steps = []
        self.assertEqual(moving.move_projects(self.old, self.disk, lambda percent, _: steps.append(percent)), 1)
        self.assertEqual((steps == sorted(steps), steps[-1]), (True, 100))
        self.assertEqual(contents(self.old), before)
        moved = ProjectRepository(self.there)
        self.assertEqual([project.name for project in moved.list_projects()], ["AI 剪輯"])
        self.assertTrue(PreviewRenderRepository(moved).media_path(self.project_id, latest).is_file())
        self.assertEqual((self.there / self.project_id / "added-footage" / "later.mp4").read_bytes(), b"later")
        self.assertFalse(list(self.there.rglob("samples/*")))
        self.assertEqual(moving.forget_moved(self.old, self.disk), 1)
        self.assertEqual(list((self.old / ".clipen" / "projects").iterdir()), [])
        # Back again, into a folder that held them before.
        self.assertEqual(moving.move_projects(self.disk, self.old), 1)

    def test_a_move_that_fails_leaves_everything_where_it_was(self) -> None:
        self.film("rev-1")
        before = contents(self.old)
        with mock.patch.object(moving.filecmp, "cmp", return_value=False), self.assertRaises(WorkspaceError):
            moving.move_projects(self.old, self.disk)
        self.assertEqual(list(self.there.iterdir()), [])
        with (
            mock.patch.object(moving.shutil, "disk_usage", return_value=mock.Mock(free=1_000_000)),
            self.assertRaises(WorkspaceError),
        ):
            moving.move_projects(self.old, self.disk)
        self.assertEqual(contents(self.old), before)
        # Nothing is removed for a project that is not there to open.
        self.assertEqual(moving.forget_moved(self.old, self.disk), 0)
        (self.there / self.project_id).mkdir()
        self.assertEqual(moving.forget_moved(self.old, self.disk), 0)
        with self.assertRaises(WorkspaceError):
            moving.move_projects(self.old, self.disk)
        self.assertEqual(contents(self.old), before)

    def test_a_disk_pulled_out_halfway_is_said_in_one_line(self) -> None:
        self.film("rev-1")
        before = contents(self.old)
        with (
            mock.patch.object(moving, "duplicate", side_effect=OSError(5, "Input/output error")),
            self.assertRaises(WorkspaceError) as caught,
        ):
            moving.move_projects(self.old, self.disk)
        self.assertLess(len(str(caught.exception)), 80)
        self.assertEqual(contents(self.old), before)

    def test_what_the_window_is_told(self) -> None:
        said = []
        with mock.patch("builtins.print", side_effect=lambda line, **_: said.append(line)):
            self.assertEqual(moving.main(["desktop-move", str(self.old), str(self.disk)]), 0)
            self.assertEqual(moving.main(["desktop-move", str(self.old), str(self.disk)]), 1)
            shutil.rmtree(self.disk)
            self.assertEqual(moving.main(["desktop-forget", str(self.old), str(self.disk)]), 0)
        values = [json.loads(line.removeprefix("CLIPEN_MOVE ")) for line in said]
        self.assertIn({"moved": 1}, values)
        self.assertIn("error", values[-2])
        self.assertEqual(values[-1], {"removed": 0})
        self.assertTrue(Path(self.source).is_dir())


if __name__ == "__main__":
    unittest.main()
