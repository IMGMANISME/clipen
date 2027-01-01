"""Projects made by the first versions of Clipen are brought up to date without losing what they hold."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from clipen.media import (
    AssetCandidate,
    AssetKind,
    InventoryRepository,
    InventoryState,
    ItemStatus,
    MediaStream,
    ProbeStatus,
)
from clipen.projects import DirectoryReference, DirectoryRole, ProjectRepository


class ProjectUpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.clip = self.source / "clip.mov"
        self.clip.write_bytes(b"source")
        self.silent = self.source / "silent.mov"
        self.silent.write_bytes(b"silent")
        self.projects = ProjectRepository(self.root / "projects")
        created = self.projects.create_project("request-analysis-project", "分析測試")
        identity = self.source.stat()
        self.project = self.projects.set_directory(
            created.project_id,
            "request-analysis-directory",
            "a" * 64,
            created.revision,
            DirectoryReference(
                DirectoryRole.SOURCE,
                str(self.source.resolve()),
                str(self.source),
                "source",
                identity.st_dev,
                identity.st_ino,
                "2026-09-02T00:00:00+00:00",
            ),
        )
        inventories = InventoryRepository(self.projects)
        inventory = inventories.create_run(
            self.project.project_id,
            "request-analysis-inventory",
            self.project.revision,
        )
        inventory = inventories.transition(
            self.project.project_id,
            inventory.run_id,
            InventoryState.RUNNING,
            phase="inspecting",
        )
        clip_stat = self.clip.stat()
        silent_stat = self.silent.stat()
        inventories.stage_items(
            self.project.project_id,
            inventory.run_id,
            (
                AssetCandidate(
                    DirectoryRole.SOURCE,
                    "clip.mov",
                    AssetKind.VIDEO,
                    ItemStatus.USABLE,
                    None,
                    clip_stat.st_size,
                    clip_stat.st_mtime_ns,
                    "b" * 64,
                    ProbeStatus.READY,
                    {"duration_seconds": "5"},
                    (
                        MediaStream(
                            0,
                            "video",
                            "h264",
                            {
                                "time_base": "1/90000",
                                "start_pts": "0",
                                "duration_ts": "450000",
                                "width": 1920,
                                "height": 1080,
                            },
                        ),
                        MediaStream(
                            1,
                            "audio",
                            "aac",
                            {
                                "time_base": "1/48000",
                                "start_pts": "48000",
                                "duration_ts": "240000",
                                "sample_rate": 48000,
                                "channels": 2,
                            },
                        ),
                    ),
                ),
                AssetCandidate(
                    DirectoryRole.SOURCE,
                    "silent.mov",
                    AssetKind.VIDEO,
                    ItemStatus.USABLE,
                    None,
                    silent_stat.st_size,
                    silent_stat.st_mtime_ns,
                    "c" * 64,
                    ProbeStatus.READY,
                    {"duration_seconds": "2"},
                    (
                        MediaStream(
                            0,
                            "video",
                            "h264",
                            {
                                "time_base": "1/90000",
                                "start_pts": "0",
                                "duration_ts": "180000",
                                "width": 1280,
                                "height": 720,
                            },
                        ),
                    ),
                ),
            ),
        )
        self.inventory = inventories.publish(self.project.project_id, inventory.run_id)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_v3_analysis_skeleton_migrates_to_checkpoint_schema(self) -> None:
        database = self.root / "projects" / self.project.project_id / "project.sqlite3"
        run_id = "prep_" + "7" * 32
        with sqlite3.connect(database) as connection:
            version_id = connection.execute(
                "SELECT version_id FROM inventory_items WHERE run_id = ? AND display_name = 'clip.mov'",
                (self.inventory.run_id,),
            ).fetchone()[0]
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.executescript(
                """
                DROP TABLE evidence_observations;
                DROP TABLE evidence_results;
                DROP TABLE evidence_images;
                DROP TABLE evidence_cache;
                DROP TABLE evidence_runs;
                DROP TABLE preparation_chunks;
                DROP INDEX preparation_runs_operation;
                DROP INDEX preparation_runs_attempt;
                DROP TABLE preparation_items;
                CREATE TABLE preparation_items (
                    run_id TEXT NOT NULL REFERENCES preparation_runs(run_id)
                        ON DELETE CASCADE,
                    version_id TEXT NOT NULL REFERENCES asset_versions(version_id),
                    stream_index INTEGER,
                    status TEXT NOT NULL,
                    error_code TEXT,
                    checkpoint_json TEXT,
                    PRIMARY KEY(run_id, version_id)
                );
                CREATE INDEX preparation_items_run_status
                    ON preparation_items(run_id, status, version_id);
                ALTER TABLE preparation_runs DROP COLUMN attempt_number;
                ALTER TABLE preparation_runs DROP COLUMN attempt_id;
                ALTER TABLE preparation_runs DROP COLUMN operation_id;
                ALTER TABLE preparation_runs DROP COLUMN scope_id;
                ALTER TABLE preparation_runs DROP COLUMN project_revision;
                PRAGMA user_version = 3;
                """
            )
            connection.execute(
                "INSERT INTO preparation_runs "
                "(run_id, project_id, request_id, inventory_run_id, input_fingerprint, "
                "recipe_json, model_json, state, phase, created_at) "
                "VALUES (?, ?, 'legacy-request', ?, ?, '{}', '{}', 'queued', "
                "'preparing', '2026-09-02T00:00:00+00:00')",
                (run_id, self.project.project_id, self.inventory.run_id, "d" * 64),
            )
            connection.execute(
                "INSERT INTO preparation_items (run_id, version_id, stream_index, status) VALUES (?, ?, 1, 'pending')",
                (run_id, version_id),
            )

        migrated = ProjectRepository(self.root / "projects")
        with migrated.connect(self.project.project_id) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 20)
            run = connection.execute(
                "SELECT project_revision, scope_id, operation_id, attempt_id, "
                "attempt_number FROM preparation_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            item = connection.execute(
                "SELECT stream_index, audio_artifact_id FROM preparation_items WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            chunks_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'preparation_chunks'"
            ).fetchone()
        self.assertEqual(run["project_revision"], self.project.revision)
        self.assertTrue(run["scope_id"].startswith("scope_"))
        self.assertTrue(run["operation_id"].startswith("op_"))
        self.assertTrue(run["attempt_id"].startswith("att_"))
        self.assertEqual(run["attempt_number"], 1)
        self.assertEqual(item["stream_index"], 1)
        self.assertIsNone(item["audio_artifact_id"])
        self.assertIsNotNone(chunks_exists)

    def test_v4_upgrade_preserves_project_and_preparation_tables(self):
        database = self.projects.root / self.project.project_id / "project.sqlite3"
        before = self.projects.get_project(self.project.project_id)
        with sqlite3.connect(database) as db:
            for table in (
                "evidence_observations",
                "evidence_images",
                "evidence_results",
                "evidence_cache",
                "evidence_runs",
            ):
                db.execute("DROP TABLE " + table)
            db.execute("PRAGMA user_version=4")
        self.assertEqual(self.projects.get_project(self.project.project_id), before)
        with self.projects.connect(self.project.project_id) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 20)
            self.assertEqual(db.execute("SELECT count(*) FROM evidence_runs").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM preparation_runs").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
