import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from clipen.projects import ProjectError, ProjectRepository
from clipen.projects.storage import LEFT_ALONE
from clipen.workspace import (
    WorkspaceError,
    inspect_workspace_projects,
    other_workspaces,
    prepare_workspace,
    remember_workspace,
)


class WorkspaceTests(unittest.TestCase):
    def test_prepare_workspace_is_scoped_to_current_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = prepare_workspace(root)
            second = prepare_workspace(root)

            self.assertTrue(first.created)
            self.assertFalse(second.created)
            resolved = root.resolve()
            self.assertEqual(first.projects_root, resolved / ".clipen" / "projects")
            self.assertRegex(first.workspace_id, r"wsp_[0-9a-f]{32}")
            self.assertEqual(first.workspace_id, second.workspace_id)
            self.assertTrue(first.manifest_path.is_file())

    def test_remember_workspace_records_where_the_workspace_lives(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "work"
            root.mkdir()
            workspace = prepare_workspace(root)
            instance = Path(temporary) / "data" / "workspace-instances" / workspace.workspace_id

            remember_workspace(instance, workspace)

            record = json.loads((instance / "workspace.json").read_text(encoding="utf-8"))
            self.assertEqual(record["workspace_id"], workspace.workspace_id)
            self.assertEqual(record["path"], str(root.resolve()))
            self.assertIn("last_opened_at", record)

    def test_starting_elsewhere_points_to_the_folders_that_hold_projects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary) / "data"
            here, there, empty = (Path(temporary) / name for name in ("here", "there", "empty"))
            for folder in (here, there, empty):
                folder.mkdir()
                workspace = prepare_workspace(folder)
                remember_workspace(data / "workspace-instances" / workspace.workspace_id, workspace)
            (there.resolve() / ".clipen" / "projects" / ("prj_" + "a" * 32)).mkdir()
            gone = prepare_workspace(Path(temporary) / "empty")
            remember_workspace(data / "workspace-instances" / ("wsp_" + "b" * 32), gone)

            others = other_workspaces(data, here.resolve())

            # Only the folder with projects is named, with how many; nothing in it is touched.
            self.assertEqual([(item["path"], item["project_count"]) for item in others], [(str(there.resolve()), 1)])
            self.assertTrue((there.resolve() / ".clipen" / "projects" / ("prj_" + "a" * 32)).is_dir())

    def test_remember_workspace_never_stops_clipen(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = prepare_workspace(Path(temporary))
            blocked = Path(temporary) / "blocked"
            blocked.write_text("not a folder", encoding="utf-8")

            remember_workspace(blocked / workspace.workspace_id, workspace)

    def test_prepare_workspace_accepts_volume_without_posix_chmod(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch(
                "clipen.filesystem.os.chmod",
                side_effect=OSError("operation not supported"),
            ):
                workspace = prepare_workspace(root)
                project = ProjectRepository(workspace.projects_root).create_project(
                    "request-non-posix-volume",
                    "外接硬碟作品",
                )

            self.assertTrue(workspace.projects_root.is_dir())
            self.assertTrue((workspace.projects_root / project.project_id / "project.sqlite3").is_file())

    def test_inspection_accepts_empty_workspace_and_valid_projects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = prepare_workspace(Path(temporary))

            self.assertEqual(inspect_workspace_projects(workspace).project_count, 0)
            ProjectRepository(workspace.projects_root).create_project(
                "request-inspect-project",
                "合法作品",
            )

            self.assertEqual(inspect_workspace_projects(workspace).project_count, 1)

    def test_a_project_a_read_only_connection_cannot_read_is_checked_without_changing_it(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as temporary:
            workspace = prepare_workspace(Path(temporary))
            project = ProjectRepository(workspace.projects_root).create_project("request-exfat", "外接硬碟作品")
            database = workspace.projects_root / project.project_id / "project.sqlite3"
            before = database.read_bytes()
            connect, modes = sqlite3.connect, []

            # On exFAT a project closed normally leaves a WAL index a read-only connection cannot rebuild.
            class Unreadable:
                def __init__(self, inner):
                    self.inner = inner

                def execute(self, sql):
                    if sql.startswith("PRAGMA quick_check"):
                        raise sqlite3.OperationalError("disk I/O error")
                    return self.inner.execute(sql)

                def close(self):
                    self.inner.close()

            def opened(address, **options):
                modes.append(address.rsplit("mode=", 1)[1])
                inner = connect(address, **options)
                return Unreadable(inner) if modes[-1] == "ro" else inner

            with mock.patch("clipen.workspace.sqlite3.connect", side_effect=opened):
                self.assertEqual(inspect_workspace_projects(workspace).project_count, 1)

            self.assertEqual(modes, ["ro", "rw"])
            self.assertEqual(database.read_bytes(), before)

    def test_a_damaged_project_keeps_nobody_from_the_others_and_is_left_as_it_is(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = prepare_workspace(Path(temporary))
            self.addCleanup(LEFT_ALONE.clear)
            whole = ProjectRepository(workspace.projects_root).create_project(str(uuid.uuid4()), "好的").project_id
            project_id = "prj_" + "a" * 32
            project = workspace.projects_root / project_id
            project.mkdir()
            database = project / "project.sqlite3"
            database.write_bytes(b"not sqlite")

            found = inspect_workspace_projects(workspace)
            self.assertEqual((found.project_count, found.left_alone), (1, (project_id,)))
            projects = ProjectRepository(workspace.projects_root)
            there, unreadable = projects.read_projects()
            self.assertEqual([one.project_id for one in there], [whole])
            self.assertEqual([(one["project_id"], one["code"]) for one in unreadable], [(project_id, "storage_corrupt")])

            self.assertEqual(database.read_bytes(), b"not sqlite")
            self.assertEqual(sorted(p.name for p in project.iterdir()), ["project.sqlite3"])

    def test_a_project_is_not_taken_for_damaged_because_the_disk_is_full_or_it_is_in_use(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = prepare_workspace(Path(temporary))
            self.addCleanup(LEFT_ALONE.clear)
            one = ProjectRepository(workspace.projects_root).create_project(str(uuid.uuid4()), "好的").project_id
            with mock.patch("clipen.workspace._read_project", side_effect=sqlite3.OperationalError("disk I/O error")):
                with mock.patch("clipen.trouble.of_the_disk", return_value="disk_full"):
                    self.assertEqual(inspect_workspace_projects(workspace).left_alone, ())
                self.assertEqual(inspect_workspace_projects(workspace).left_alone, (one,))
            held = sqlite3.connect(workspace.projects_root / one / "project.sqlite3", isolation_level=None)
            held.execute("BEGIN EXCLUSIVE")
            with mock.patch("clipen.workspace.sqlite3.connect", lambda *a, **k: sqlite3.dbapi2.connect(*a, **{**k, "timeout": 0.05})):
                self.assertEqual(inspect_workspace_projects(workspace).left_alone, ())
            held.close()

    def test_a_project_only_partly_damaged_or_of_a_newer_version_is_never_opened(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = prepare_workspace(Path(temporary))
            self.addCleanup(LEFT_ALONE.clear)
            newer = ProjectRepository(workspace.projects_root).create_project(str(uuid.uuid4()), "新版做的").project_id
            database = workspace.projects_root / newer / "project.sqlite3"
            connection = sqlite3.connect(database)
            connection.execute("PRAGMA user_version = 999")
            connection.close()
            before = database.read_bytes()

            self.assertEqual(inspect_workspace_projects(workspace).left_alone, (newer,))
            projects = ProjectRepository(workspace.projects_root)
            with self.assertRaises(ProjectError) as said:
                projects.get_project(newer)
            self.assertEqual(said.exception.code, "migration_required")
            self.assertEqual(projects.list_projects(), ())
            self.assertEqual(database.read_bytes(), before)

    def test_existing_unrecognized_clipen_directory_is_not_adopted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            managed = root / ".clipen"
            managed.mkdir()
            marker = managed / "unknown.txt"
            marker.write_text("keep", encoding="utf-8")

            with self.assertRaisesRegex(WorkspaceError, "無法識別"):
                prepare_workspace(root)

            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
