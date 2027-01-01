"""Which folder a file of the project's footage lies in.

A project looks at one folder of footage at a time, and a film may be made of another it looked at before: the person chose a
different folder, or none, after the film was cut. What an earlier check of the footage found is still where that check found it."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path, PurePath, PurePosixPath

from clipen.i18n import tr
from clipen.places import read_id
from clipen.projects import DirectoryRole, ProjectError, mounts

from .discovery import DiscoveryError, open_file_beneath
from .models import InventoryRoot


def folders(database, version_id: str, role: str) -> list[InventoryRoot]:
    """The folders this file may lie in: the one the project has now, then those it was found in before, the newest first."""
    now = database.execute(
        "SELECT role,canonical_path,device,inode,saved_at FROM project_directories WHERE role=?", (role,)
    ).fetchone()
    found = (
        [
            InventoryRoot(
                DirectoryRole(now["role"]),
                now["canonical_path"],
                read_id(now["device"]),
                read_id(now["inode"]),
                now["saved_at"],
            )
        ]
        if now
        else []
    )
    for row in database.execute(
        "SELECT runs.roots_json FROM asset_versions AS versions CROSS JOIN inventory_runs AS runs JOIN inventory_items AS items "
        "ON items.run_id=runs.run_id AND items.asset_id=versions.asset_id AND items.version_id=versions.version_id "
        "WHERE versions.version_id=? ORDER BY runs.created_at DESC",
        (version_id,),
    ):
        for value in json.loads(row["roots_json"]):
            root = InventoryRoot.from_storage(value)
            if root.role.value == role and all(
                (root.canonical_path, root.inode) != (one.canonical_path, one.inode) for one in found
            ):
                found.append(root)
    return [replace(one, canonical_path=mounts.now(database, role, one.canonical_path, one.inode)) for one in found]


def opened_beneath(roots, relative_path: str, size: int, mtime_ns: int, open_file=open_file_beneath):
    """(the file, the folder it is in), opened to be read: the very file that was checked, in the first of these folders that has it."""
    wrong = None
    for root in roots:
        try:
            descriptor = open_file(root, relative_path)
        except DiscoveryError as error:
            wrong = error
            continue
        info = os.fstat(descriptor)
        if (info.st_size, info.st_mtime_ns) == (size, mtime_ns):
            return descriptor, root
        os.close(descriptor)
        wrong = ProjectError("media_changed", "素材已變更，請重新檢查素材。", status_code=409)
    # Of a film's own folder that cannot be read this says more than of the one that took its place.
    raise wrong or ProjectError("media_not_found", "找不到這個素材。", status_code=404)


def again(project: Path, paths) -> dict[str, tuple[str, int, int]]:
    """{a file of the footage that is not where it was: (where it is now, or was; its bytes; when it was changed)}, as the checks of this
    project saw it. project: its folder."""
    found, base = {}, project / "project.sqlite3"
    if not base.is_file():
        return found
    with closing(sqlite3.connect(f"{base.as_uri()}?mode=ro", uri=True, timeout=5)) as database:
        database.row_factory = sqlite3.Row
        for path in paths:
            text = PurePath(path).as_posix()
            for row in database.execute(
                "SELECT v.version_id,v.size_bytes,v.mtime_ns,a.relative_path,a.role FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id "
                "WHERE a.role<>'added' AND substr(?,-length(a.relative_path)-1)='/'||a.relative_path ORDER BY v.created_at DESC",
                (text,),
            ).fetchall():
                there = [
                    Path(root.canonical_path, *row["relative_path"].split("/"))
                    for root in folders(database, row["version_id"], row["role"])
                ]
                here = next((one for one in there if _is(one, row["size_bytes"], row["mtime_ns"])), None)
                if here is not None or path not in found:
                    found[path] = (str(here or path), row["size_bytes"], row["mtime_ns"])
                if here is not None:
                    break
    return found


def source_folder(projects, project_id: str) -> tuple[Path | None, str | None]:
    """(the project's folder of footage as it stands now, the name of its disk while that is not connected)"""
    with projects.connect(project_id) as database:
        row = database.execute(
            "SELECT role,canonical_path,inode FROM project_directories WHERE role='source'"
        ).fetchone()
        if row is None:
            return None, None
        path = mounts.now(database, row["role"], row["canonical_path"], read_id(row["inode"]))
    return Path(path), mounts.name_of(path) if mounts.is_away(path) else None


def needed(projects, project_id: str, versions=None) -> None:
    """Says which disk has to be there before anything is begun that reads the footage itself. versions: [(version, role)] a film was
    granted; None: the folder the project has now."""
    if versions is None:
        folder, disk = source_folder(projects, project_id)
        if disk is not None:
            raise away(folder, begins=True)
        return
    gone, there = None, set()
    with projects.connect(project_id) as database:
        for version, role in versions:
            roots = [(root.canonical_path, root.inode) for root in folders(database, version, role)]
            if not there.intersection(roots):
                now = {one for one in roots if mounts.number(one[0]) == one[1]}
                there |= now
                if not now and (gone := next((path for path, _ in roots if mounts.is_away(path)), None)):
                    break
    if gone is not None:
        raise away(gone)


def away(path, begins=False) -> ProjectError:
    """What is said where something needs the footage itself and its disk is not connected. begins: a new film, not a change to one."""
    name = mounts.name_of(path)
    cannot = tr("無法開始", "a film cannot be started") if begins else tr("無法修改", "the film cannot be changed")
    if name is None:
        return ProjectError(
            "footage_away",
            tr(
                f"找不到原始素材，{cannot}。作品未更動，還原位置後可再試。",
                f"The original footage cannot be found, so {cannot}. Nothing was changed; restore its location to try again.",
            ),
            status_code=409,
        )
    return ProjectError(
        "footage_away",
        tr(
            f"素材磁碟「{name}」未連接，{cannot}。作品未更動，連接後可再試。",
            f"The footage disk “{name}” is not connected, so {cannot}. Nothing was changed; connect it to try again.",
        ),
        status_code=409,
    )


def _is(path: Path, size: int, mtime_ns: int) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return (info.st_size, info.st_mtime_ns) == (size, mtime_ns)


def path_in(root: InventoryRoot, relative_path: str) -> Path:
    return Path(root.canonical_path).joinpath(*PurePosixPath(relative_path).parts)
