"""Move the desktop app's projects to another folder, such as one on an external disk.

Run on its own while no Clipen has the projects open. Every project is copied and compared first; only when all of
them are there are they put in place, and only after the app has switched to the new folder are the old ones removed.
Whatever goes wrong before that leaves the old folder as it was, and in use.
"""

from __future__ import annotations

import filecmp
import json
import os
import secrets
import shutil
import sqlite3
from pathlib import Path
from typing import Callable

from clipen.i18n import tr
from clipen.workspace import WorkspaceError, prepare_workspace

from .cloning import duplicate, shares
from .importing import (
    LITTLE_SPARE_BYTES,
    SPARE_BYTES,
    copy_project,
    left_out,
    project_files,
    project_folders,
    settle_copy,
)

_STAGING = ".move-"


def _keep(path: str | os.PathLike[str]) -> None:
    """Have the disk really hold the file: the original is deleted later, and an outside disk may be pulled out."""
    try:
        with open(path, "rb+") as handle:
            os.fsync(handle.fileno())
    except PermissionError:
        pass


def _reason(error: Exception) -> str:
    """copytree gathers one entry per file; the first says enough."""
    if isinstance(error, shutil.Error) and error.args and isinstance(error.args[0], list) and error.args[0]:
        return str(error.args[0][0][-1])
    return str(error)


def move_projects(source: Path, target: Path, report: Callable[[int, str], None] = lambda *_: None) -> int:
    """Copy every project of the workspace `source` into the workspace `target`, made if need be. Returns how many."""
    old = source / ".clipen" / "projects"
    projects = sorted(project_folders(old))
    new = prepare_workspace(target).projects_root
    for leftover in new.glob(_STAGING + "*"):
        shutil.rmtree(leftover, ignore_errors=True)
    if any((new / project.name).exists() for project in projects):
        raise WorkspaceError(
            tr(
                "那個位置已經有同樣的作品，請換一個資料夾。",
                "That place already holds the same projects. Choose another folder.",
            )
        )
    sharing = shares(old, new)
    left = {project: left_out(project, sharing) for project in projects}
    sizes = {
        project: sum(taken for path, taken in project_files(project) if path not in left[project])
        for project in projects
    }
    total = sum(sizes.values())
    needed = 0 if sharing else total
    if shutil.disk_usage(new).free < needed + min(SPARE_BYTES, LITTLE_SPARE_BYTES + needed):
        raise WorkspaceError(
            tr("那個磁碟空間不夠，作品還在原來的位置。", "Not enough space there. Your projects are where they were.")
        )
    staging = new / f"{_STAGING}{secrets.token_hex(6)}"
    placed: list[Path] = []
    copied = 0
    try:
        staging.mkdir(mode=0o700)
        for project in projects:
            copy = staging / project.name

            def copy_one(one, other):
                nonlocal copied
                duplicate(one, other)
                size = os.stat(other).st_size
                if not filecmp.cmp(one, other, shallow=False):
                    raise OSError(f"copy differs: {other}")
                if not sharing:
                    _keep(other)
                copied += size
                report(min(99, round(copied / max(1, total) * 99)), project.name)
                return os.fspath(other)

            copy_project(project, copy, left[project], copy_one)
            settle_copy(staging, project.name)
        for project in projects:
            os.replace(staging / project.name, new / project.name)
            placed.append(new / project.name)
    except (OSError, shutil.Error, sqlite3.Error, RuntimeError) as error:
        for path in placed:
            shutil.rmtree(path, ignore_errors=True)
        raise WorkspaceError(
            tr("沒有搬完，作品都還在原來的位置。", "The move did not finish. Your projects are where they were.")
            + f" ({_reason(error)})"
        ) from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    report(100, "")
    return len(projects)


def forget_moved(source: Path, target: Path) -> int:
    """Remove from `source` the projects that `target` holds and can open. Returns how many were removed."""
    removed = 0
    for project in project_folders(source / ".clipen" / "projects"):
        database = target / ".clipen" / "projects" / project.name / "project.sqlite3"
        try:
            connection = sqlite3.connect(f"{database.resolve(strict=True).as_uri()}?mode=rw", uri=True, timeout=5)
            try:
                connection.execute("PRAGMA query_only = ON")
                there = connection.execute("SELECT project_id FROM project LIMIT 1").fetchone() == (project.name,)
            finally:
                connection.close()
        except (OSError, sqlite3.Error):
            continue
        if there:
            # Out of the list first, so a removal cut short never leaves half a project there.
            going = project.with_name(f"{_STAGING}{secrets.token_hex(6)}")
            os.replace(project, going)
            shutil.rmtree(going, ignore_errors=True)
            removed += 1
    for leftover in (source / ".clipen" / "projects").glob(_STAGING + "*"):
        shutil.rmtree(leftover, ignore_errors=True)
    return removed


def main(arguments: list[str]) -> int:
    """desktop-move FROM TO, desktop-forget FROM TO: each line printed is what the app's window shows."""

    def say(**value: object) -> None:
        print("CLIPEN_MOVE " + json.dumps(value), flush=True)

    source, target = Path(arguments[1]), Path(arguments[2])
    try:
        if arguments[0] == "desktop-forget":
            say(removed=forget_moved(source, target))
        else:
            target.mkdir(parents=True, exist_ok=True)
            last = [-1]

            def report(percent: int, _: str) -> None:
                if percent != last[0]:
                    last[0] = percent
                    say(percent=percent)

            say(moved=move_projects(source, target, report))
        return 0
    except (OSError, WorkspaceError, sqlite3.Error) as error:
        say(error=str(error))
        return 1
