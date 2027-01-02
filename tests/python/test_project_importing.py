"""Importing npm Clipen's projects into the desktop app: the copy works on its own, the original stays as it was."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from production_fixture import ProductionFixture

from clipen import file_lock
from clipen.editing import EditAgentRepository
from clipen.projects import ProjectError, ProjectRepository, cloning, importing
from clipen.projects.importing import ProjectImporter
from clipen.projects.tidying import ProjectTidier
from clipen.rendering import PreviewRenderRepository


def contents(folder: Path) -> dict[str, tuple[str, int]]:
    return {
        str(path.relative_to(folder)): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


class ImportingFixture(ProductionFixture):
    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        # A workspace as npm's Clipen leaves it, with its note of where it was started.
        self.old = base / "Movies" / "trip"
        self.npm = base / "npm"
        self.app_data = base / "ClipenApp"
        managed = self.old / ".clipen"
        managed.mkdir(parents=True)
        self.workspace_id = "wsp_" + "1" * 32
        (managed / "workspace.json").write_text(
            json.dumps({"schema": 1, "workspace_id": self.workspace_id}), encoding="utf-8"
        )
        self.project_id = self.project.project_id
        added = self.projects.added_footage_folder(self.project_id)
        (added / "later.mp4").write_bytes(b"later")
        run, _ = EditAgentRepository(self.projects).create_run(
            self.project_id, "first-run", provider="codex", max_tool_calls=9, max_preview_renders=2,
            production={"skill_id": "travel-program", "intent": "剪成旅行影片"},
        )  # fmt: skip
        self.run_id = run.run_id
        shutil.copytree(self.projects.root, managed / "projects")
        self.source = managed / "projects" / self.project_id
        self.note = self.npm / "workspace-instances" / self.workspace_id
        self.note.mkdir(parents=True)
        (self.note / "workspace.json").write_text(json.dumps({"path": str(self.old)}), encoding="utf-8")
        self.repository = ProjectRepository(base / "app-projects")
        self.importer = ProjectImporter(self.repository, self.app_data, self.npm)

    def film(self, revision_id: str, size: int = 300_000) -> str:
        """A preview the AI rendered in the old project, as production_preview leaves one."""
        old = ProjectRepository(self.source.parent)
        renders = PreviewRenderRepository(old)
        render_id = renders.create(self.project_id, f"req-{revision_id}-{size}", revision_id)["render_id"]
        renders.mark_running(self.project_id, render_id)
        path = renders.output_path(self.project_id, render_id)
        path.write_bytes(render_id.encode() * (size // len(render_id)))
        path.with_suffix(".mix.wav").write_bytes(b"w" * size)
        path.with_suffix(".mix.json").write_text("{}", encoding="utf-8")
        for folder, name in (("samples", "frame-1.png"), ("reviews", render_id + "-1.png"), ("analysis", "plan.json")):
            still = self.source / "agent-production" / self.run_id / folder / name
            still.parent.mkdir(parents=True, exist_ok=True)
            still.write_bytes(b"s" * size)
        (self.source / "proxies").mkdir(exist_ok=True)
        (self.source / "proxies" / "asset-0.mp4").write_bytes(b"p" * size)
        renders.complete(self.project_id, render_id, "previews/" + path.name, path.stat().st_size)
        runs = EditAgentRepository(old)
        runs.record_run_event(self.project_id, self.run_id, "production_preview",
                              {"render_id": render_id, "revision_id": revision_id})  # fmt: skip
        cache = path.parent / "media-cache"
        cache.mkdir(exist_ok=True)
        (path.parent / f"._{path.name}").write_bytes(b"mac")
        (cache / f"{render_id[7:]}.mp4").write_bytes(b"c" * size)
        return render_id


class ImportingTests(ImportingFixture, unittest.TestCase):
    def test_a_known_project_comes_over_whole_and_the_original_is_untouched(self) -> None:
        (self.source / "exports").mkdir()
        (self.source / "exports" / "half.mp4").write_bytes(b"half")
        before = contents(self.old)
        (found,) = self.importer.known()
        self.assertEqual((found.name, found.problem, found.footage_here), ("AI 剪輯", None, True))
        self.assertEqual(self.importer.bring(found.token), self.project_id)
        self.assertEqual(contents(self.old), before)

        copy = self.repository.get_project(self.project_id)
        roles = {item.role.value: item.canonical_path for item in copy.directories}
        # The footage is where it was; footage added later is the copy's own.
        self.assertEqual(roles["source"], str(Path(self.temporary.name) / "source"))
        with self.repository.connect(self.project_id) as db:
            added = db.execute("SELECT canonical_path FROM project_directories WHERE role='added'").fetchone()[0]
        self.assertEqual(added, str(self.repository.root / self.project_id / "added-footage"))
        self.assertTrue((Path(added) / "later.mp4").is_file())
        self.assertFalse((self.repository.root / self.project_id / "exports").exists())
        self.assertEqual([entry.name for entry in self.repository.root.glob(".import-*")], [])
        with self.assertRaises(ProjectError) as raised:
            self.importer.bring(found.token)
        self.assertEqual(raised.exception.code, "import_exists")
        self.assertEqual([item.problem for item in self.importer.known()], ["imported"])

    def test_changes_not_yet_written_into_the_database_come_too(self) -> None:
        # Clipen ended without closing: the newest name is only in the log beside the database.
        connection = sqlite3.connect(self.source / "project.sqlite3", isolation_level=None)
        self.addCleanup(connection.close)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("UPDATE project SET name='新名字'")
        (found,) = self.importer.known()
        self.assertEqual(found.name, "新名字")
        self.importer.bring(found.token)
        self.assertEqual(self.repository.get_project(self.project_id).name, "新名字")

    def test_projects_are_found_wherever_the_person_points(self) -> None:
        for chosen in (self.old, self.old.parent, self.old.parent.parent, self.old / ".clipen", self.source):
            with self.subTest(chosen=chosen.name):
                self.assertEqual([item.project_id for item in self.importer.below(chosen)], [self.project_id])
        empty = self.old / "nothing"
        empty.mkdir()
        self.assertEqual(self.importer.below(empty), [])

    def test_a_running_clipen_is_closed_first(self) -> None:
        (found,) = self.importer.known()
        with (self.note / ".controller.lock").open("w+b") as lock:
            self.assertTrue(file_lock.lock(lock.fileno(), blocking=False))
            with self.assertRaises(ProjectError) as raised:
                self.importer.bring(found.token)
            self.assertEqual(raised.exception.code, "import_open")
            file_lock.unlock(lock.fileno())
        self.importer.bring(found.token)

    def test_newer_and_damaged_projects_say_so_and_leave_nothing_behind(self) -> None:
        connection = sqlite3.connect(self.source / "project.sqlite3")
        connection.execute("PRAGMA user_version=99")
        connection.close()
        (found,) = self.importer.known()
        self.assertEqual(found.problem, "newer")
        with self.assertRaises(ProjectError):
            self.importer.bring(found.token)
        (self.source / "project.sqlite3").write_bytes(b"not a database")
        (found,) = self.importer.known()
        self.assertEqual(found.problem, "damaged")
        with self.assertRaises(ProjectError):
            self.importer.bring("made-up")
        self.assertEqual(self.repository.list_projects(), ())

    def test_unfinished_work_is_ended_and_does_not_carry_on_by_itself(self) -> None:
        runs = EditAgentRepository(self.projects)
        runs.record_run_event(self.project_id, self.run_id, "auto_resume", {"enabled": True})
        shutil.rmtree(self.source)
        shutil.copytree(self.projects.root / self.project_id, self.source)
        (found,) = self.importer.known()
        self.importer.bring(found.token)
        copied = EditAgentRepository(self.repository)
        self.assertEqual(copied.latest(self.project_id).state, "interrupted")
        self.assertEqual(copied.run_event(self.project_id, self.run_id, "auto_resume"), {"enabled": False})
        self.assertEqual(runs.latest(self.project_id).state, "queued")

    def test_what_graphics_need_from_the_other_clipen_comes_too(self) -> None:
        styles = {"s1": {"stills": {"a": {"file": "aa.png", "follow": {"files": ["f/1.webp", "../../out"]}}}}}
        (self.source / "agent-text-styles.json").write_text(json.dumps(styles), encoding="utf-8")
        for relative in ("component-stills/aa.png", "component-stills/f/1.webp", "component-stills/other.png",
                         "fonts/lora/font.json", "skills/mine/current.json"):  # fmt: skip
            (self.npm / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.npm / relative).write_text(relative, encoding="utf-8")
        (self.app_data / "fonts" / "lora").mkdir(parents=True)
        (found,) = self.importer.known()
        self.importer.bring(found.token)
        self.assertEqual(
            sorted(
                path.relative_to(self.app_data).as_posix()
                for path in self.app_data.rglob("*")
                if path.is_file() and path.parent.name != "imports"
            ),
            ["component-stills/aa.png", "component-stills/f/1.webp", "skills/mine/current.json"],
        )

    def kept(self) -> set[str]:
        """The kinds of file, apart from films, that are in the app's copy."""
        copy = self.repository.root / self.project_id
        found = {path.parent.name for path in copy.glob("agent-production/*/*/*")}
        return found | {path.parent.name for path in copy.glob("proxies/*")}

    def previews(self) -> list[str]:
        folder = self.repository.root / self.project_id / "previews"
        return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())

    def test_what_the_ai_only_looked_at_and_films_no_longer_shown_stay_behind(self) -> None:
        earlier, latest = self.film("rev-1"), self.film("rev-2", 400_000)
        before = contents(self.old)
        # A Mac's disk would share the contents, and the copy take nothing: that has a test of its own.
        self.enterContext(mock.patch.object(cloning, "_clone", return_value=False))
        (found,) = self.importer.known()
        # The database, the film still shown and the AI's notes; about 4 MB more stays out.
        database = (self.source / "project.sqlite3").stat().st_size
        self.assertAlmostEqual(found.size_bytes - database, 800_000, delta=1_000)
        self.importer.bring(found.token)
        self.assertEqual(self.previews(), [f"{latest}.mix.json", f"{latest}.mp4"])
        self.assertEqual(self.kept(), {"analysis"})
        renders = PreviewRenderRepository(self.repository)
        self.assertTrue(renders.media_path(self.project_id, latest).is_file())
        # Going back to the earlier version renders it again instead of playing a film that is not there.
        self.assertEqual(renders.get(self.project_id, earlier)["state"], "interrupted")
        self.assertEqual(contents(self.old), before)
        self.assertEqual(self.importer.known()[0].reclaimable_bytes, 0)

    def test_the_copy_takes_nothing_where_files_can_be_shared(self) -> None:
        latest = self.film("rev-1")
        with mock.patch.object(cloning, "_clone", side_effect=lambda a, b: bool(shutil.copy2(a, b))) as clone:
            (found,) = self.importer.known()
            self.assertEqual(found.size_bytes, 0)
            clone.reset_mock()
            with mock.patch.object(importing.shutil, "disk_usage", return_value=mock.Mock(free=600_000_000)):
                self.importer.bring(found.token)
        self.assertGreater(clone.call_count, 5)
        self.assertEqual(self.previews(), [f"{latest}.mix.json", f"{latest}.mp4"])
        self.assertEqual(self.kept(), {"analysis", "proxies"})

    def test_an_import_that_would_fill_the_disk_is_refused(self) -> None:
        self.film("rev-1", 400_000)
        self.enterContext(mock.patch.object(cloning, "_clone", return_value=False))  # Where nothing is shared, space is needed.
        (found,) = self.importer.known()
        with (
            mock.patch.object(importing, "_LITTLE_BYTES", 100_000),
            mock.patch.object(importing.shutil, "disk_usage", return_value=mock.Mock(free=4_000_000_000)),
            self.assertRaises(ProjectError) as raised,
        ):
            self.importer.bring(found.token)
        self.assertEqual(raised.exception.code, "import_no_space")
        self.assertEqual(self.repository.list_projects(), ())

    def old_import(self) -> None:
        """What version 0.2.0 of the app left: every file in full, and no note of it."""
        shutil.copytree(self.source, self.repository.root / self.project_id)

    def test_an_earlier_import_gives_back_what_it_took_for_nothing(self) -> None:
        for sharing in (True, False):
            with self.subTest(sharing=sharing):
                shutil.rmtree(self.repository.root / self.project_id, ignore_errors=True)
                shutil.rmtree(self.app_data, ignore_errors=True)
                earlier, latest = self.film(f"rev-1{sharing}"), self.film(f"rev-2{sharing}")
                self.old_import()
                own = self.repository.root / self.project_id / "added-footage" / "later.mp4"
                own.write_bytes(b"LATER")  # changed in the app since
                before, mine = contents(self.old), contents(self.repository.root)
                clone = (lambda a, b: bool(shutil.copy2(a, b))) if sharing else (lambda a, b: False)
                with (
                    mock.patch.object(importing, "_WORTH_FREEING_BYTES", 1),
                    mock.patch.object(cloning, "_clone", side_effect=clone),
                ):
                    (found,) = self.importer.known()
                    self.assertEqual(found.problem, "imported")
                    with self.assertRaises(ProjectError) as raised:
                        self.importer.tidy(found.token)  # the fixture's AI run is still waiting to start
                    self.assertEqual(raised.exception.code, "import_busy")
                    self.assertEqual(contents(self.repository.root).keys(), mine.keys())
                    EditAgentRepository(self.repository).interrupt_incomplete(self.project_id)
                    self.assertGreater(self.importer.tidy(found.token), 2_000_000)
                    self.assertEqual(self.importer.known()[0].reclaimable_bytes, 0)
                self.assertEqual(contents(self.old), before)
                self.assertEqual(self.previews(), [f"{latest}.mix.json", f"{latest}.mp4"])
                self.assertEqual(self.kept(), {"analysis", "proxies"} if sharing else {"analysis"})
                for name, (digest, _) in contents(self.repository.root).items():
                    if "project.sqlite3" not in name:
                        self.assertEqual(digest, mine[name][0], name)
                renders = PreviewRenderRepository(self.repository)
                self.assertTrue(renders.media_path(self.project_id, latest).is_file())
                self.assertEqual(renders.get(self.project_id, earlier)["state"], "interrupted")

    def test_a_project_shows_its_size_and_gives_back_what_it_no_longer_needs(self) -> None:
        earlier, latest = self.film("rev-1"), self.film("rev-2")
        self.old_import()
        tidier = ProjectTidier(self.repository)
        (listed,) = tidier.sizes()["projects"]
        self.assertGreater(listed["reclaimable_bytes"], 2_000_000)
        self.assertGreater(listed["size_bytes"], listed["reclaimable_bytes"])
        before = contents(self.repository.root)
        with self.assertRaises(ProjectError) as raised:
            tidier.tidy(self.project_id)  # the fixture's AI run is still waiting to start
        self.assertEqual(raised.exception.code, "tidy_busy")
        EditAgentRepository(self.repository).interrupt_incomplete(self.project_id)
        with mock.patch("clipen.editing.film_export.exporting", return_value=True):
            self.assertRaises(ProjectError, tidier.tidy, self.project_id)
        self.assertEqual(contents(self.repository.root).keys(), before.keys())
        self.assertEqual(tidier.tidy(self.project_id), listed["reclaimable_bytes"])
        self.assertEqual(self.previews(), [f"{latest}.mix.json", f"{latest}.mp4"])
        self.assertEqual(self.kept(), {"analysis", "proxies"})
        renders = PreviewRenderRepository(self.repository)
        self.assertTrue(renders.media_path(self.project_id, latest).is_file())
        self.assertEqual(renders.get(self.project_id, earlier)["state"], "interrupted")
        (listed,) = tidier.sizes()["projects"]
        self.assertEqual(listed["reclaimable_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
