"""What a film was made of is found where it was seen, whichever folder the project looks at now; another file of its name is not it."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_media_inventory_service import FakeProbe

from clipen import trouble
from clipen.media import InventoryCoordinator, InventoryRepository, MediaPreviewRepository, whence
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError, ProjectRepository, mounts


class WhenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.projects = ProjectRepository(self.root / "projects")
        self.project = self.projects.create_project("request-whence-create", "換資料夾")
        self.repository = InventoryRepository(self.projects)
        self.checks = InventoryCoordinator(self.repository, probe_factory=FakeProbe)
        self.addCleanup(self.checks.close)
        self.media = MediaPreviewRepository(self.projects)

    def look_at(self, name, words):
        folder = self.root / name
        folder.mkdir()
        (folder / "clip.mov").write_bytes(words)
        info, before = folder.stat(), self.project
        self.project = self.projects.set_directory(
            before.project_id, f"request-whence-{name}", ("a" if name == "first" else "b") * 64, before.revision,
            DirectoryReference(DirectoryRole.SOURCE, str(folder), str(folder), name, info.st_dev, info.st_ino, "2026-09-01T00:00:00+00:00"),
        )  # fmt: skip
        self.checks.leave(self.project.project_id)
        run = self.checks.start(self.project.project_id, f"request-whence-check-{name}", self.project.revision)
        for _ in range(300):
            if self.repository.get_run(self.project.project_id, run.run_id).completed_at:
                break
            time.sleep(0.01)
        return folder, self.repository.list_items(self.project.project_id, run.run_id).items[0].version_id

    def read(self, version_id):
        path, _ = self.media.locate(self.project.project_id, version_id)
        return Path(path)

    def test_the_file_of_the_folder_before_is_still_that_file(self):
        first, one = self.look_at("first", b"the first film was made of this")
        second, two = self.look_at("second", b"of the same name, and another")
        self.assertEqual(self.read(one), first / "clip.mov")
        self.assertEqual(self.read(two), second / "clip.mov")
        with self.projects.connect(self.project.project_id) as database:
            self.assertEqual([Path(root.canonical_path).name for root in whence.folders(database, one, "source")], ["second", "first"])

    def test_no_other_file_is_taken_for_it(self):
        first, one = self.look_at("first", b"the first film was made of this")
        self.look_at("second", b"of the same name, and another")
        (first / "clip.mov").unlink()
        with self.assertRaises(ProjectError):
            self.read(one)

    def test_footage_that_is_away_is_named(self):
        first, one = self.look_at("first", b"the first film was made of this")
        second, two = self.look_at("second", b"of the same name, and another")
        told = lambda: trouble.of_the_footage(self.projects, self.project.project_id, [one, two, one])
        self.assertIsNone(told())
        (second / "clip.mov").rename(second / "opening.mov")
        self.assertEqual(told(), ("footage_missing", "clip.mov"))
        (second / "opening.mov").rename(second / "clip.mov")
        first.rename(self.root / "elsewhere")
        self.assertEqual(told(), ("footage_folder_gone", "first"))
        with mock.patch.object(mounts, "name_of", return_value="旅行"):
            self.assertEqual(told(), ("footage_gone", "旅行"))


if __name__ == "__main__":
    unittest.main()
