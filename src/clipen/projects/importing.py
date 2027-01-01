"""Bring projects made with a Clipen installed from npm into the desktop app.

A project is a folder Clipen manages beside the footage; the footage itself stays where it is and the project
only points at it. Importing copies that folder and nothing else. The original is only ever read: its database
is not even opened, but copied together with its log and opened there, because opening one can already tidy it.

Nearly all of a project's size is what the AI looked at along the way and never opens again: stills of the
footage and of the film, previews of every earlier version and the cuts kept to make the next one quicker. None of
that comes. What does come shares its space with the original where the disk can do that.
"""

from __future__ import annotations

import filecmp
import json
import os
import secrets
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from clipen import places
from clipen.workspace import _PROJECT_DIRECTORY, other_workspaces

from .cloning import duplicate, shares
from .models import ProjectError
from .storage import PROJECT_SCHEMA_VERSION, ProjectRepository

_DATABASE = "project.sqlite3"
_LOG = "project.sqlite3-wal"
# Rebuilt by SQLite, or half-written films of an export that ended with the Clipen that made them.
_LEFT_BEHIND = {"project.sqlite3-shm", "exports"}
# How far below a chosen folder projects are looked for, and how many folders that may take.
_DEPTH, _FOLDERS = 3, 3000
# Left free after an import that takes real space: Clipen and the system need room to work in. One that takes next to
# nothing only needs a little.
SPARE_BYTES = 5_000_000_000
_LITTLE_BYTES, LITTLE_SPARE_BYTES = 200_000_000, 500_000_000
# Below this, space an earlier import took twice is not worth a word.
_WORTH_FREEING_BYTES = 50_000_000
_FOUND_SECONDS = 60 * 60


@dataclass(frozen=True)
class Found:
    """One project that can be imported, or that says why it cannot."""

    token: str
    path: Path
    project_id: str
    name: str
    updated_at: str | None
    footage: str | None
    footage_here: bool
    # What importing it takes on this disk; 0 where the copy shares its files with the original.
    size_bytes: int
    # What an import by an earlier version of the app took twice and can be given back.
    reclaimable_bytes: int
    # None, "imported" (already in the app), "newer" (made by a newer Clipen) or "damaged".
    problem: str | None

    def to_public(self) -> dict[str, object]:
        return {
            "token": self.token,
            "name": self.name,
            "folder": str(self.path.parents[2]),
            "updated_at": self.updated_at,
            "footage": self.footage,
            "footage_here": self.footage_here,
            "size_bytes": self.size_bytes,
            "reclaimable_bytes": self.reclaimable_bytes,
            "problem": self.problem,
        }


def _shown(path: str) -> str:
    try:
        return f"~/{Path(path).relative_to(Path.home())}"
    except ValueError:
        return path


def project_folders(projects: Path) -> list[Path]:
    try:
        return [
            entry
            for entry in projects.iterdir()
            if _PROJECT_DIRECTORY.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink()
        ]
    except OSError:
        return []


def _below(chosen: Path) -> list[Path]:
    """Every project in or below a folder the person chose: the one Clipen was started in, its .clipen, or one
    that holds several such folders."""
    if _PROJECT_DIRECTORY.fullmatch(chosen.name):
        return [chosen] if chosen.parent.name == "projects" else []
    if chosen.name == "projects" and chosen.parent.name == ".clipen":
        return project_folders(chosen)
    if chosen.name == ".clipen":
        return project_folders(chosen / "projects")
    found, level, seen = [], [chosen], 0
    for _ in range(_DEPTH + 1):
        below = []
        for folder in level:
            seen += 1
            if seen > _FOLDERS:
                return found
            found += project_folders(folder / ".clipen" / "projects")
            try:
                below += [
                    entry
                    for entry in folder.iterdir()
                    if not entry.name.startswith(".") and not entry.is_symlink() and entry.is_dir()
                ]
            except OSError:
                continue
        level = below
    return found


def _copy_database(project: Path, target: Path) -> None:
    """The database and the log of what was not yet written into it; together they are what the project holds."""
    for name in (_DATABASE, _LOG):
        source = project / name
        if source.is_symlink():
            raise OSError("project database is a link")
        if name == _DATABASE or source.is_file():
            shutil.copyfile(source, target / name)


def _litter(name: str) -> bool:
    """What macOS writes beside files on a disk that cannot hold its extra details (exFAT), and Finder's notes."""
    return name.startswith("._") or name == ".DS_Store"


def project_files(project: Path):
    """(path, size) of every file that belongs to a project's copy."""
    for folder, names, files in os.walk(project):
        top = Path(folder) == project
        names[:] = [name for name in names if not (top and name in _LEFT_BEHIND)]
        for name in files:
            path = Path(folder) / name
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and not _litter(name) and not (top and name in _LEFT_BEHIND):
                yield path, info.st_size


def _shown_films(connection: sqlite3.Connection) -> set[str]:
    """The renders the page still plays, chosen as EditAgentCoordinator.status() chooses them."""
    from clipen.editing.versions import versions

    connection.row_factory = sqlite3.Row
    shown = set()
    for where in ("", "WHERE state='succeeded'"):
        run = connection.execute(
            f"SELECT run_id,provider FROM edit_agent_runs {where} ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if run is None:
            continue
        rows = connection.execute(
            "SELECT e.payload_json FROM edit_agent_events e JOIN preview_renders p "
            "ON p.render_id=json_extract(e.payload_json,'$.render_id') "
            "WHERE e.run_id=? AND e.event_type='production_preview' AND p.state='succeeded' ORDER BY e.sequence DESC",
            (run["run_id"],),
        ).fetchall()
        films = [json.loads(row["payload_json"]) for row in rows]
        complete = {
            version["revision_id"]
            for version in versions(connection, run["run_id"], run["provider"])
            if version["kind"] != "ai_partial"
        }
        finished = [film for film in films if film["revision_id"] in complete]
        shown.update(film["render_id"] for film in films[:1] + finished[:1])
    return shown


def _unneeded(project: Path, database: Path, *, sharing: bool) -> set[Path]:
    """Files a copy does without. `database` is a copy that may be opened; when it cannot be told which films are
    shown, all of them count as shown.

    A film of an earlier version is rendered again when that version is gone back to, and a kept cut with the next
    preview. The stills are written once, for the AI to look at in that moment. The small stand-ins for the footage
    speed up the AI's looking and are made again the next time it edits; they only stay out where they would take
    space of their own."""
    connection = sqlite3.connect(database, timeout=5)
    try:
        shown = _shown_films(connection)
    except (sqlite3.Error, LookupError, TypeError, ValueError):
        shown = None
    finally:
        connection.close()
    found = set()
    for path, _ in project_files(project):
        parts = path.relative_to(project).parts
        if parts[0] == "previews" and len(parts) > 1:
            film = parts[1].split(".", 1)[0]
            # Half-made films, the kept cuts, and sound tracks written beside a film that nothing reads back.
            if parts[1].startswith(".") or parts[1] == "media-cache" or path.suffix == ".wav":
                found.add(path)
            elif shown is not None and film.startswith("render_") and film not in shown:
                found.add(path)
        elif parts[0] == "agent-production" and len(parts) > 3 and parts[2] in {"reviews", "samples"}:
            found.add(path)
        elif parts[0] == "agent-production" and len(parts) > 4 and parts[3] == "in-4k":
            found.add(path)  # Shots kept so that the next 4K export goes on from them.
        elif parts[0] == "proxies" and not sharing:
            found.add(path)
    return found


def _forget_films(
    connection: sqlite3.Connection, project: Path, left: set[Path] | frozenset[Path] = frozenset()
) -> None:
    """A film that did not come over, or is about to go, reads as never finished, so going back to its version makes
    it again."""
    for row in connection.execute(
        "SELECT render_id,output_relative_path FROM preview_renders WHERE state='succeeded'"
    ).fetchall():
        film = project / row[1] if row[1] else None
        if film is None or film in left or not film.is_file():
            connection.execute(
                "UPDATE preview_renders SET state='interrupted',error_code='left_out_of_import',"
                "output_relative_path=NULL,output_size_bytes=NULL WHERE render_id=?",
                (row[0],),
            )


def left_out(project: Path, sharing: bool) -> set[Path]:
    with tempfile.TemporaryDirectory(prefix="clipen-import-") as temporary:
        _copy_database(project, Path(temporary))
        return _unneeded(project, Path(temporary) / _DATABASE, sharing=sharing)


def copy_project(project: Path, copy: Path, left: set[Path], copy_function=duplicate) -> None:
    def skipped(folder: str, names: list[str]) -> set[str]:
        top = Path(folder) == project
        return {
            name
            for name in names
            if (top and name in _LEFT_BEHIND)
            or _litter(name)
            or Path(folder) / name in left
            or os.path.islink(os.path.join(folder, name))
        }

    shutil.copytree(project, copy, ignore=skipped, copy_function=copy_function)


def settle_copy(staging: Path, project_id: str, *, imported: bool = False) -> None:
    """Open the copy once where nothing else sees it: an older database is brought up to date, and work that
    ended with the other Clipen is marked as ended. A copy that cannot be opened never reaches the list."""
    from clipen.analysis import PreparationRepository
    from clipen.editing import EditAgentRepository
    from clipen.media import InventoryRepository
    from clipen.rendering import PreviewRenderRepository

    copies = ProjectRepository(staging)
    copies.with_standing(copies.get_project(project_id))
    runs = EditAgentRepository(copies)
    runs.interrupt_incomplete(project_id)
    for repository in (InventoryRepository, PreparationRepository, PreviewRenderRepository):
        repository(copies).interrupt_incomplete(project_id)
    latest = runs.latest(project_id)
    if (
        imported
        and latest is not None
        and (runs.run_event(project_id, latest.run_id, "auto_resume") or {}).get("enabled")
    ):
        # The original may still be set to carry on by itself when the AI plan's usage is back. Both doing so
        # would spend it twice, so in the copy that starts off again.
        runs.record_run_event(project_id, latest.run_id, "auto_resume", {"enabled": False})
    with copies.connect(project_id) as connection:
        _forget_films(connection, staging / project_id)
        # Everything into the one file, so the folder can be moved as it stands.
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


class ProjectImporter:
    """Finds npm Clipen's projects and copies them into this app's own. The page names a project only by the
    token it was given for it, never by a path."""

    def __init__(self, repository: ProjectRepository, data_root: Path, npm_root: Path | None = None) -> None:
        self.repository = repository
        self.data_root = data_root
        self.npm_root = npm_root or places.npm_data_root()
        self._found: dict[str, tuple[float, Found]] = {}
        self._lock = threading.Lock()

    def known(self) -> list[Found]:
        """Projects in the folders npm's Clipen was started from, as it noted them."""
        nowhere = self.repository.root
        folders = [Path(entry["path"]) for entry in other_workspaces(self.npm_root, nowhere)]
        return self._look(
            [project for folder in folders for project in project_folders(folder / ".clipen" / "projects")]
        )

    def below(self, chosen: Path) -> list[Found]:
        return self._look(_below(chosen))

    def _look(self, projects: list[Path]) -> list[Found]:
        found = {}
        for project in projects:
            if project.parent.resolve() == self.repository.root or project.resolve() in found:
                continue
            found[project.resolve()] = self._describe(project)
        result = sorted(found.values(), key=lambda item: item.updated_at or "", reverse=True)
        with self._lock:
            now = time.monotonic()
            self._found = {token: kept for token, kept in self._found.items() if kept[0] > now}
            self._found.update({item.token: (now + _FOUND_SECONDS, item) for item in result})
        return result

    def _describe(self, project: Path) -> Found:
        name, updated, footage, problem = project.name, None, None, None
        size = reclaimable = 0
        try:
            with tempfile.TemporaryDirectory(prefix="clipen-import-") as temporary:
                copy = Path(temporary)
                _copy_database(project, copy)
                connection = sqlite3.connect(copy / _DATABASE, timeout=5)
                try:
                    version = connection.execute("PRAGMA user_version").fetchone()[0]
                    project_id, name, updated = connection.execute(
                        "SELECT project_id,name,updated_at FROM project LIMIT 1"
                    ).fetchone()
                    row = connection.execute(
                        "SELECT canonical_path FROM project_directories WHERE role='source'"
                    ).fetchone()
                finally:
                    connection.close()
                if not shares(project, self.repository.root):
                    left = _unneeded(project, copy / _DATABASE, sharing=False)
                    size = sum(taken for path, taken in project_files(project) if path not in left)
            footage = row[0] if row else None
            if project_id != project.name:
                problem = "damaged"
            elif not isinstance(version, int) or version > PROJECT_SCHEMA_VERSION:
                problem = "newer"
        except (OSError, sqlite3.Error, TypeError, ValueError):
            problem = "damaged"
        if problem is None and (self.repository.root / project.name).exists():
            problem = "imported"
            unneeded, twice = self._taken_twice(project)
            reclaimable = sum(unneeded.values()) + sum(twice.values())
            if reclaimable < _WORTH_FREEING_BYTES:
                reclaimable = 0
        return Found(
            secrets.token_urlsafe(24),
            project,
            project.name,
            name,
            updated,
            _shown(footage) if footage else None,
            bool(footage) and os.path.isdir(footage),
            size,
            reclaimable,
            problem,
        )

    def _open_elsewhere(self, project: Path) -> bool:
        """Whether npm's Clipen is running in the folder this project belongs to, and may be writing to it."""
        from clipen.bootstrap import BootstrapError, _lock_is_held

        try:
            workspace = json.loads((project.parents[1] / "workspace.json").read_text(encoding="utf-8"))
            instance = self.npm_root / "workspace-instances" / Path(workspace["workspace_id"]).name
            return _lock_is_held(instance / ".controller.lock")
        except BootstrapError:
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def bring(self, token: object) -> str:
        """Copy one found project into the app and return its id. The original is left as it is."""
        with self._lock:
            kept = self._found.get(token) if isinstance(token, str) else None
            if kept is None or kept[0] <= time.monotonic():
                raise ProjectError("import_expired", "這份清單已過期，請重新找一次。", status_code=409)
            found = kept[1]
            target = self.repository.root / found.project_id
            if target.exists():
                raise ProjectError("import_exists", "這個作品已經匯入過了。", status_code=409)
            if found.problem is not None:
                raise ProjectError("import_unusable", "這個作品無法匯入。", status_code=409)
            if self._open_elsewhere(found.path):
                raise ProjectError("import_open", "原本的 Clipen 還開著這個作品，請先把它關掉再匯入。", status_code=409)
            sharing = shares(found.path, self.repository.root)
            # The project may have been worked on since it was listed.
            left = left_out(found.path, sharing)
            needed = 0 if sharing else sum(taken for path, taken in project_files(found.path) if path not in left)
            spare = SPARE_BYTES if needed > _LITTLE_BYTES else LITTLE_SPARE_BYTES
            if self.free_bytes() < needed + spare:
                raise ProjectError("import_no_space", "硬碟空間不夠，請先清出空間再匯入。", status_code=507)
            staging = self.repository.root / f".import-{secrets.token_hex(8)}"
            try:
                staging.mkdir(mode=0o700)
                copy_project(found.path, staging / found.project_id, left)
                settle_copy(staging, found.project_id, imported=True)
                os.replace(staging / found.project_id, target)
            except ProjectError:
                raise
            except (OSError, shutil.Error, sqlite3.Error) as error:
                raise ProjectError(
                    "import_failed", "無法完整複製這個作品，原本的作品沒有變動。", status_code=500
                ) from error
            finally:
                shutil.rmtree(staging, ignore_errors=True)
            if (target / self.repository.ADDED_FOOTAGE).is_dir():
                # Footage added later lives inside the project, so it is found in the copy from now on.
                self.repository.added_footage_folder(found.project_id)
            self._bring_shared(target)
            self._note(found.project_id)
            return found.project_id

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.repository.root).free

    def place(self) -> str:
        """The folder the app keeps its projects in, as the window shows it."""
        return _shown(str(self.repository.root.parents[1]))

    # The first version of the app copied every file in full. A project imported since has a note saying it was not.
    def _note_path(self, project_id: str) -> Path:
        return self.data_root / "imports" / f"{project_id}.json"

    def _note(self, project_id: str) -> None:
        path = self._note_path(project_id)
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text(json.dumps({"schema": 1}), encoding="utf-8")
        except OSError:
            pass  # It would only be offered to be tidied once more.

    def _taken_twice(self, original: Path) -> tuple[dict[Path, int], dict[Path, int]]:
        """What the app's copy of a project takes and need not, with sizes: files a copy does without, and files that
        look the same as the original's on a disk where both could share them."""
        copy = self.repository.root / original.name
        if copy.is_symlink() or self._note_path(original.name).exists():
            return {}, {}
        sharing = shares(original, self.repository.root)
        try:
            left = left_out(copy, sharing)
        except (OSError, sqlite3.Error):
            return {}, {}
        unneeded, twice = {}, {}
        for path in [*copy.rglob("._*"), *copy.rglob(".DS_Store")]:
            if path.is_file() and not path.is_symlink():
                unneeded[path] = path.stat().st_size
        for path, taken in project_files(copy):
            if path in left:
                unneeded[path] = taken
            elif sharing and taken and path.name not in (_DATABASE, _LOG):
                try:
                    twin = os.lstat(original / path.relative_to(copy))
                except OSError:
                    continue
                if stat.S_ISREG(twin.st_mode) and twin.st_size == taken:
                    twice[path] = taken
        return unneeded, twice

    def tidy(self, token: object) -> int:
        """Give back what an earlier import took for nothing, and return how many bytes that was. The original is
        only read. In the copy, only files that no copy needs go, and the rest stay word for word as they are."""
        with self._lock:
            kept = self._found.get(token) if isinstance(token, str) else None
            if kept is None or kept[0] <= time.monotonic():
                raise ProjectError("import_expired", "這份清單已過期，請重新找一次。", status_code=409)
            original = kept[1].path
            copy = self.repository.root / original.name
            if kept[1].problem != "imported" or not copy.is_dir():
                raise ProjectError("import_unusable", "這個作品無法匯入。", status_code=409)
            freed = 0
            unneeded, twice = self._taken_twice(original)
            try:
                with self.repository.connect(original.name) as connection:
                    if connection.execute(
                        "SELECT 1 FROM edit_agent_runs WHERE state IN ('queued','running') UNION ALL "
                        "SELECT 1 FROM preview_renders WHERE state IN ('queued','running','cancelling')"
                    ).fetchone():
                        raise ProjectError("import_busy", "AI 正在剪這個作品，剪完才能清出空間。", status_code=409)
                    _forget_films(connection, copy, set(unneeded))
                for path, taken in unneeded.items():
                    path.unlink(missing_ok=True)
                    freed += taken
                for path, taken in twice.items():
                    twin = original / path.relative_to(copy)
                    staging = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
                    try:
                        if filecmp.cmp(twin, path, shallow=False):
                            duplicate(twin, staging)
                            os.replace(staging, path)
                            freed += taken
                    finally:
                        staging.unlink(missing_ok=True)
            except (OSError, sqlite3.Error) as error:
                raise ProjectError(
                    "import_tidy_failed", "沒有清完，作品沒有受影響，可以再試一次。", status_code=500
                ) from error
            self._note(original.name)
            return freed

    def _bring_shared(self, target: Path) -> None:
        """What projects use from npm Clipen's own folder: pictures cut out for graphics, fetched fonts and the
        person's own templates. Only what is missing here is added, and a missing one is no reason to fail."""
        from clipen.editing.production_media import _style_still_files

        try:
            styles = json.loads((target / "agent-text-styles.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            styles = {}
        stills = {
            name for style in (styles.values() if isinstance(styles, dict) else ()) if isinstance(style, dict)
            for name in _style_still_files(style)
        }  # fmt: skip
        for name in stills:
            if not Path(name).is_absolute() and ".." not in Path(name).parts:
                self._add(Path("component-stills") / name)
        for folder in ("fonts", "skills"):
            try:
                entries = [entry.name for entry in (self.npm_root / folder).iterdir()]
            except OSError:
                continue
            for name in entries:
                if not name.startswith("."):
                    self._add(Path(folder) / name)

    def _add(self, relative: Path) -> None:
        source, target = self.npm_root / relative, self.data_root / relative
        if target.exists() or source.is_symlink() or not source.exists():
            return
        staging = target.with_name(f".{target.name}.{secrets.token_hex(4)}")
        try:
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, staging, symlinks=True, copy_function=duplicate)
            else:
                duplicate(source, staging)
            os.replace(staging, target)
        except (OSError, shutil.Error):
            if staging.is_dir():
                shutil.rmtree(staging, ignore_errors=True)
            else:
                staging.unlink(missing_ok=True)
