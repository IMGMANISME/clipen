"""The disk the footage is on: away, back under another path, and another one of the same name in its place."""

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_media_inventory_service import FakeProbe

from clipen.media import InventoryCoordinator, InventoryRepository, MediaPreviewRepository
from clipen.projects import DirectoryRole, ProjectError, mounts
from clipen.projects.picker import inspect_directory
from clipen.projects.service import ProjectWorkspace


class MountsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.volumes = self.root / "Volumes"
        self.disk = self.volumes / "旅行"
        (self.disk / "毛片").mkdir(parents=True)
        (self.disk / "毛片" / "clip.mov").write_bytes(b"what was filmed")
        # The folders here stand for disks: what is in Volumes is connected.
        self.root_of = (
            lambda path: Path(*Path(path).parts[: len(self.volumes.parts) + 1])
            if self.volumes in Path(path).parents
            else None
        )
        for what, does in (("root_of", self.root_of), ("_AGAIN_SECONDS", 0.0)):
            patched = mock.patch.object(mounts, what, does)
            patched.start()
            self.addCleanup(patched.stop)
        connected = mock.patch(
            "os.path.ismount", lambda path: Path(path).parent == self.volumes and Path(path).exists()
        )
        connected.start()
        numbered = mock.patch.object(mounts, "disk_id", return_value="this")
        numbered.start()
        self.addCleanup(numbered.stop)
        self.addCleanup(connected.stop)
        self.work = ProjectWorkspace(self.root / "projects")
        self.projects = self.work.repository
        self.project = self.projects.create_project("request-mounts-create", "硬碟").project_id
        reference = inspect_directory(self.disk / "毛片", DirectoryRole.SOURCE, self.projects.root)
        self.projects.set_directory(self.project, "request-mounts-folder", "a" * 64, 1, reference)
        self.repository = InventoryRepository(self.projects)
        self.checks = InventoryCoordinator(self.repository, probe_factory=FakeProbe)
        self.addCleanup(self.checks.close)
        self.version = self.check("one").items[0].version_id

    def check(self, name):
        run = self.checks.start(
            self.project, f"request-mounts-{name}", self.projects.get_project(self.project).revision
        )
        for _ in range(500):
            if (now := self.repository.get_run(self.project, run.run_id)).completed_at:
                break
            time.sleep(0.01)
        self.last = now
        return self.repository.list_items(self.project, run.run_id)

    def source(self):
        one = next(d for d in self.work.get_project(self.project).directories if d.role is DirectoryRole.SOURCE)
        return one.availability.value, one.to_public()["disk"]

    def read(self):
        return Path(MediaPreviewRepository(self.projects).locate(self.project, self.version)[0])

    def test_a_disk_that_is_away_is_named_and_comes_back_by_itself(self):
        self.assertEqual(self.source(), ("available", None))
        away = self.root / "drawer"
        self.disk.rename(away)
        self.assertEqual(self.source(), ("offline", "旅行"))
        with self.assertRaises(ProjectError):
            self.read()
        away.rename(self.disk)
        self.assertEqual(self.source(), ("available", None))
        self.assertEqual(self.read(), self.disk / "毛片" / "clip.mov")
        self.assertEqual(self.repository.current_run(self.project).run_id, self.last.run_id)

    def test_the_empty_folder_a_disk_leaves_is_no_disk(self):
        self.disk.rename(self.root / "drawer")
        with mock.patch("os.path.ismount", lambda path: False):
            (self.disk / "毛片").mkdir(parents=True)
            self.assertEqual(self.source(), ("offline", "旅行"))

    def test_the_same_disk_under_another_path_is_found_and_checked_there(self):
        there = self.volumes / "旅行 1"
        self.disk.rename(there)
        self.assertEqual(self.source(), ("available", None))
        self.assertEqual(self.read(), there / "毛片" / "clip.mov")
        self.assertEqual(self.repository.latest_here(self.project).run_id, self.last.run_id)
        self.check("two")
        self.assertEqual((self.last.state.value, self.last.roots[0].canonical_path), ("succeeded", str(there / "毛片")))
        there.rename(self.disk)
        self.assertEqual(self.read(), self.disk / "毛片" / "clip.mov")

    def test_another_disk_of_the_same_name_is_not_taken_for_it(self):
        away = self.root / "drawer"
        self.disk.rename(away)
        (self.disk / "毛片").mkdir(parents=True)
        (self.disk / "毛片" / "clip.mov").write_bytes(b"something else")
        self.assertEqual(self.source()[0], "changed")
        # The first folder of any disk may have the same number too: then the disk tells, and the files in it.
        shutil.rmtree(self.disk)
        away.rename(self.disk)
        (self.disk / "毛片" / "clip.mov").write_bytes(b"something else")
        for disk, said in (("another", "changed"), ("this", "available"), (None, "changed")):
            mounts._told.clear()
            with mock.patch.object(mounts, "disk_id", return_value=disk):
                self.assertEqual(self.source()[0], said)

    def test_a_disk_pulled_out_during_the_check_says_nothing_of_the_files(self):
        disk, away = self.disk, self.root / "drawer"

        class Pulled(FakeProbe):
            def probe(self, root, asset, cancel=None):
                if disk.exists():
                    subprocess.run(["mv", str(disk), str(away)], check=True)  # Not by Clipen, which moves no footage.
                return super().probe(root, asset, cancel)

        self.checks.close()
        self.checks = InventoryCoordinator(self.repository, probe_factory=Pulled)
        before = self.repository.current_run(self.project).run_id
        self.check("pulled")
        self.assertEqual((self.last.state.value, self.last.error_code), ("failed", "root_unavailable"))
        self.assertEqual(self.repository.current_run(self.project).run_id, before)


if __name__ == "__main__":
    unittest.main()
