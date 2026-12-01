"""Footage added later: kept in the project's own folder, checked with the footage, and handed to the AI."""

import os
import sqlite3
import unittest

import test_skill_production as fixtures

from clipen.media import (
    AssetCandidate,
    AssetKind,
    InventoryRepository,
    InventoryState,
    ItemStatus,
    MediaStream,
    ProbeStatus,
)
from clipen.projects import DirectoryRole


def clip(role, name, fingerprint):
    return AssetCandidate(
        role,
        name,
        AssetKind.VIDEO,
        ItemStatus.USABLE,
        None,
        2048,
        23456,
        fingerprint * 64,
        ProbeStatus.READY,
        {"duration_seconds": "6"},
        (MediaStream(0, "video", "h264", {"start_pts": "0", "duration_ts": "540000", "time_base": "1/90000"}),),
    )


class AddedFootageTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.projects, self.project = self.f.projects, self.f.project.project_id
        self.repository, self.run = self.f.repository, self.f.run.run_id

    def directory(self):
        with self.projects.connect(self.project) as db:
            return db.execute("SELECT canonical_path, inode FROM project_directories WHERE role='added'").fetchone()

    def check(self, *added):
        """A footage check that finds the original clip and the given added ones."""
        inventory = InventoryRepository(self.projects)
        project = self.projects.get_project(self.project)
        run = inventory.create_run(self.project, f"check-{len(added)}-{os.urandom(4).hex()}", project.revision)
        inventory.transition(self.project, run.run_id, InventoryState.RUNNING, phase="probing")
        inventory.stage_items(self.project, run.run_id, (self._first(), *added))
        inventory.publish(self.project, run.run_id)
        return run

    def _first(self):
        # The fixture's own clip, exactly as first checked, so its version (and the film) stays valid.
        return AssetCandidate(
            DirectoryRole.SOURCE,
            "source.mp4",
            AssetKind.VIDEO,
            ItemStatus.USABLE,
            None,
            1024,
            12345,
            "b" * 64,
            ProbeStatus.READY,
            {"duration_seconds": "12"},
            (
                MediaStream(
                    0,
                    "video",
                    "h264",
                    {
                        "start_pts": "90000",
                        "duration_ts": "1080000",
                        "time_base": "1/90000",
                        "width": 640,
                        "height": 360,
                    },
                ),
                MediaStream(1, "audio", "aac", {"start_pts": "48000", "duration_ts": "576000", "time_base": "1/48000"}),
            ),
        )

    def test_the_added_folder_is_the_projects_own_and_follows_it_when_moved(self):
        folder = self.projects.added_footage_folder(self.project)
        self.assertEqual(folder, self.projects.root / self.project / "added-footage")
        self.assertEqual(self.directory()["canonical_path"], str(folder))

        # Restored or moved: the same folder, a new inode.
        moved = folder.with_name("moved")
        folder.rename(moved)
        moved.rmdir()
        folder.mkdir()
        self.projects.added_footage_folder(self.project)
        self.assertEqual(self.directory()["inode"], folder.stat().st_ino)

    def test_a_footage_check_reads_the_added_folder_beside_the_footage_folder(self):
        self.projects.added_footage_folder(self.project)
        inventory = InventoryRepository(self.projects)
        run = inventory.create_run(self.project, "check-with-added", self.projects.get_project(self.project).revision)
        self.assertEqual({root.role for root in run.roots}, {DirectoryRole.SOURCE, DirectoryRole.ADDED})

    def test_a_revision_hands_the_ai_footage_added_since_the_film_began(self):
        self.repository.cancel(self.project, self.run)
        self.projects.added_footage_folder(self.project)
        self.check(clip(DirectoryRole.ADDED, "beach.mov", "c"))

        def refine(request_id):
            revision = self.repository.current_revision(self.project, self.run).revision_id
            self.repository.request_refinement(self.project, self.run, request_id, revision, "看看新素材")
            session = self.repository.production_session(self.project, self.run)
            self.repository.cancel(self.project, self.run)
            return session

        session = refine("refine-with-new-footage")
        new = session["intent"]["latest_revision_request"]["new_sources"]
        self.assertEqual([s["display_name"] for s in new], ["beach.mov"])
        self.assertIn(new[0]["version_id"], {s["version_id"] for s in session["sources"]})
        self.assertIn("source.mp4", {s["display_name"] for s in session["sources"]})

        # Nothing new the next time: the AI is not told twice.
        self.assertNotIn("new_sources", refine("refine-again")["intent"]["latest_revision_request"])

    def test_a_project_from_before_added_footage_is_migrated(self):
        database = self.projects.root / self.project / "project.sqlite3"
        old = sqlite3.connect(database, isolation_level=None)
        old.execute("PRAGMA foreign_keys = OFF")
        old.execute("BEGIN")
        for table, columns in (
            (
                "project_directories",
                "role TEXT PRIMARY KEY CHECK (role IN ('source', 'reference')), canonical_path TEXT NOT NULL, "
                "display_path TEXT NOT NULL, display_name TEXT NOT NULL, device INTEGER NOT NULL, "
                "inode INTEGER NOT NULL, saved_at TEXT NOT NULL",
            ),
            (
                "assets",
                "asset_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES project(project_id), "
                "role TEXT NOT NULL CHECK (role IN ('source', 'reference')), relative_path TEXT NOT NULL, "
                "first_seen_at TEXT NOT NULL, UNIQUE(project_id, role, relative_path)",
            ),
        ):
            old.execute(f"CREATE TABLE {table}_old ({columns})")
            old.execute(f"INSERT INTO {table}_old SELECT * FROM {table}")
            old.execute(f"DROP TABLE {table}")
            old.execute(f"ALTER TABLE {table}_old RENAME TO {table}")
        old.execute("PRAGMA user_version = 19")
        old.execute("COMMIT")
        old.close()

        self.projects.added_footage_folder(self.project)
        with self.projects.connect(self.project) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 20)
            self.assertEqual(db.execute("SELECT count(*) FROM assets").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
