"""Current-directory Clipen workspace creation and validation."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from clipen.i18n import tr

from .filesystem import restrict_permissions
from .projects.storage import PROJECT_SCHEMA_VERSION

_WORKSPACE_SCHEMA = 1
_PROJECT_DIRECTORY = re.compile(r"prj_[0-9a-f]{32}\Z")


class WorkspaceError(RuntimeError):
    """The selected working directory cannot safely host Clipen data."""


@dataclass(frozen=True)
class WorkspacePaths:
    root: Path
    managed_root: Path
    projects_root: Path
    manifest_path: Path
    workspace_id: str
    created: bool


@dataclass(frozen=True)
class WorkspaceInspection:
    project_count: int
    left_alone: tuple[str, ...] = ()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, value: object) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(
                value,
                output,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_workspace(current_directory: Path) -> WorkspacePaths:
    """Create or reopen only the managed `.clipen` subtree below the cwd."""

    try:
        root = current_directory.resolve(strict=True)
    except OSError as error:
        raise WorkspaceError(tr("Clipen 無法讀取目前的工作目錄。", "Clipen cannot read the current folder.")) from error
    if not root.is_dir():
        raise WorkspaceError(tr("目前路徑不是可用的資料夾。", "The current path is not a usable folder."))

    managed = root / ".clipen"
    created = not managed.exists()
    try:
        managed.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError as error:
        raise WorkspaceError(
            tr("Clipen 無法在目前目錄建立工作區。", "Clipen cannot set up a workspace in this folder.")
        ) from error
    if managed.is_symlink() or not managed.is_dir():
        raise WorkspaceError(
            tr("目前目錄中的 .clipen 不是安全的工作區資料夾。", "The .clipen here is not a safe workspace folder.")
        )
    restrict_permissions(managed, 0o700)

    manifest = managed / "workspace.json"
    if manifest.exists():
        if manifest.is_symlink() or not manifest.is_file():
            raise WorkspaceError(tr("Clipen 工作區識別檔不安全。", "The Clipen workspace ID file is not safe."))
        try:
            value = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise WorkspaceError(
                tr("Clipen 工作區識別檔已損壞。", "The Clipen workspace ID file is damaged.")
            ) from error
        if not isinstance(value, dict) or value.get("schema") != _WORKSPACE_SCHEMA:
            raise WorkspaceError(
                tr("這個工作區需要其他版本的 Clipen。", "This workspace needs a different version of Clipen.")
            )
        workspace_id = value.get("workspace_id")
        if not isinstance(workspace_id, str) or re.fullmatch(r"wsp_[0-9a-f]{32}", workspace_id) is None:
            raise WorkspaceError(tr("Clipen 工作區識別檔已損壞。", "The Clipen workspace ID file is damaged."))
        created = False
    else:
        try:
            existing_entries = tuple(managed.iterdir())
        except OSError as error:
            raise WorkspaceError(
                tr("Clipen 無法檢查目前目錄的工作區。", "Clipen cannot check the workspace in this folder.")
            ) from error
        if existing_entries:
            raise WorkspaceError(
                tr(
                    "目前目錄已有無法識別的 .clipen 資料，Clipen 沒有修改它。",
                    "This folder has .clipen data Clipen does not recognise; it was left unchanged.",
                )
            )
        created = True
        workspace_id = "wsp_" + uuid.uuid4().hex
        _atomic_json(
            manifest,
            {
                "schema": _WORKSPACE_SCHEMA,
                "workspace_id": workspace_id,
                "created_at": _utc_now(),
            },
        )

    projects = managed / "projects"
    projects.mkdir(mode=0o700, exist_ok=True)
    if projects.is_symlink() or not projects.is_dir():
        raise WorkspaceError(
            tr("Clipen 工作區中的 projects 不安全。", "The projects folder in this workspace is not safe.")
        )
    restrict_permissions(projects, 0o700)

    return WorkspacePaths(
        root,
        managed,
        projects,
        manifest,
        workspace_id,
        created,
    )


def remember_workspace(instance_root: Path, workspace: WorkspacePaths) -> None:
    """Note where this workspace lives, so a later Clipen can list the workspaces it has opened.

    Best effort: the record only helps find workspaces again, so failing to write it never stops Clipen."""
    try:
        instance_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if instance_root.is_symlink() or not instance_root.is_dir():
            return
        _atomic_json(
            instance_root / "workspace.json",
            {
                "schema": _WORKSPACE_SCHEMA,
                "workspace_id": workspace.workspace_id,
                "path": str(workspace.root),
                "last_opened_at": _utc_now(),
            },
        )
    except OSError:
        pass


def _read_project(database: Path) -> tuple:
    """The integrity check, schema version and project id, read without changing the project.

    Read-only first. A read-only connection cannot rebuild the WAL index SQLite keeps beside a
    database, and on some disks (exFAT) a project Clipen closed normally then reads as a disk I/O
    error; a query-only connection lets SQLite rebuild that index and leaves the data untouched."""
    uri = database.resolve(strict=True).as_uri()
    for mode in ("ro", "rw"):
        connection = sqlite3.connect(f"{uri}?mode={mode}", uri=True, timeout=5)
        try:
            connection.execute("PRAGMA query_only = ON")
            return (
                connection.execute("PRAGMA quick_check").fetchone(),
                connection.execute("PRAGMA user_version").fetchone(),
                connection.execute("SELECT project_id FROM project LIMIT 1").fetchone(),
            )
        except sqlite3.OperationalError:
            if mode == "rw":
                raise
        finally:
            connection.close()
    raise AssertionError("unreachable")


def inspect_workspace_projects(workspace: WorkspacePaths) -> WorkspaceInspection:
    """Look at every managed project before anything opens one. A project that is damaged, or that another version of Clipen made, is
    left exactly as it is and never opened; the others open as ever."""
    from clipen import errorlog, trouble
    from clipen.projects.storage import LEFT_ALONE

    try:
        entries = tuple(workspace.projects_root.iterdir())
    except OSError as error:
        raise WorkspaceError(
            tr("Clipen 無法檢查目前目錄的作品。", "Clipen cannot check the projects in this folder.")
        ) from error

    project_count, left_alone = 0, {}
    for entry in entries:
        if not entry.name.startswith("prj_"):
            continue
        try:
            code = _what_is_wrong(entry)
        except (OSError, sqlite3.Error) as error:
            if trouble.of_the_disk(workspace.projects_root, error) or "is locked" in str(error):
                project_count += 1  # The disk is full, or something else has it open just now: nothing is wrong with the project.
                continue
            code = "storage_corrupt"
            errorlog.note(f"project {entry.name} cannot be read; it is left as it is", error)
        if code is None:
            project_count += 1
        elif code != "deleted":
            left_alone[entry.name] = code
    LEFT_ALONE.clear()
    LEFT_ALONE.update(left_alone)
    return WorkspaceInspection(project_count, tuple(sorted(left_alone)))


def _was_deleted(entry: Path) -> bool:
    for receipt in (entry.parent / ".delete-receipts").glob("*.json"):
        try:
            if json.loads(receipt.read_text(encoding="utf-8"))["project_id"] == entry.name:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def _what_is_wrong(entry: Path) -> str | None:
    """Why this project is not opened, or None."""
    if _PROJECT_DIRECTORY.fullmatch(entry.name) is None or entry.is_symlink() or not entry.is_dir() or os.path.ismount(entry):
        return "storage_unsafe"
    database = entry / "project.sqlite3"
    try:
        info = database.lstat()
    except FileNotFoundError:
        # What something still at work wrote back after its project was deleted; the deletion clears it away.
        return "deleted" if _was_deleted(entry) else "storage_corrupt"
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return "storage_unsafe"
    check, version, row = _read_project(database)
    if check is None or check[0] != "ok" or row is None or row[0] != entry.name:
        return "storage_corrupt"
    if version is None or not isinstance(version[0], int) or not 1 <= version[0] <= PROJECT_SCHEMA_VERSION:
        return "migration_required"
    return None


def other_workspaces(data_root: Path, current_root: Path) -> list[dict]:
    """Other folders Clipen was started from that hold projects, newest first.

    Projects live in `.clipen` under the folder Clipen is started from, so starting it elsewhere shows none of
    them. This only reads the notes `remember_workspace` left and counts project folders; nothing is moved or
    opened, and a folder on a disk that is not connected is skipped."""
    found = []
    try:
        records = sorted((data_root / "workspace-instances").glob("wsp_*/workspace.json"))
    except OSError:
        return []
    for record in records:
        try:
            value = json.loads(record.read_text(encoding="utf-8"))
            root = Path(value["path"])
            if root == current_root:
                continue
            projects = root / ".clipen" / "projects"
            count = sum(
                1 for entry in projects.iterdir() if _PROJECT_DIRECTORY.fullmatch(entry.name) and entry.is_dir()
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if count:
            found.append({"path": str(root), "project_count": count, "last_opened_at": value.get("last_opened_at")})
    return sorted(found, key=lambda item: item.get("last_opened_at") or "", reverse=True)
