"""What stood in the way when something of Clipen's failed, looked up on the computer itself and not guessed from the words of an
error: the disk with the projects is gone, full or cannot be written to, or footage is not where it was. One place, for every job and
every request, so the same thing is always told the same way."""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

# With less than this left SQLite cannot even open a project to read it.
NOTHING_LEFT = 8 * 1024 * 1024
WORDS = {
    "workspace_gone": ("作品磁碟未連接。連接後可繼續。", 503),
    "workspace_moved": ("找不到作品資料夾。還原位置後可繼續。", 503),
    "disk_full": ("磁碟空間不足。釋出空間後再試一次。", 507),
    "disk_readonly": ("磁碟無法寫入。請確認磁碟未鎖定。", 507),
}


def of_the_disk(root: Path, error: BaseException | None = None) -> str | None:
    """One of WORDS, or None where the disk the projects are on is not to blame."""
    if not Path(root).is_dir():
        from clipen.projects import mounts

        return "workspace_gone" if mounts.is_away(root) else "workspace_moved"
    seen = 0
    while error is not None and seen < 12:
        number = getattr(error, "errno", None)
        if number in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)) or getattr(error, "winerror", None) in (39, 112):
            return "disk_full"
        if number == errno.EROFS or getattr(error, "winerror", None) == 19:
            return "disk_readonly"
        error, seen = error.__cause__ or error.__context__, seen + 1
    try:
        if shutil.disk_usage(root).free < NOTHING_LEFT:
            return "disk_full"
        if hasattr(os, "statvfs") and os.statvfs(root).f_flag & getattr(os, "ST_RDONLY", 1):
            return "disk_readonly"
    except OSError:
        pass
    return None


def said(root: Path, error: BaseException | None = None):
    """The same as an error a request answers with, or None."""
    from clipen.projects.models import ProjectError

    found = of_the_disk(root, error)
    return found and ProjectError(found, WORDS[found][0], status_code=WORDS[found][1])


def written(write, cancel, every: float = 3):
    """Writes down how something ended, and again for as long as the disk is what stands in the way: what is over never stays "being
    made" because there was no room to say so. cancel: Clipen is closing."""
    from clipen.projects.models import ProjectError

    while True:
        try:
            return write()
        except ProjectError as error:
            if error.code not in WORDS or cancel.wait(every):
                raise


def _the_file(path: Path, size: int) -> bool:
    try:
        return path.is_file() and path.stat().st_size == size
    except OSError:
        return False


def of_the_footage(projects, project_id: str, version_ids) -> tuple[str, str] | None:
    """("footage_gone", the disk) or ("footage_folder_gone", the folder) where that is what this project's footage is on, ("footage_missing", the
    files' names, "a.mov / b.mov / +2") where only some of the files are not where they were found, in none of the folders they may lie in."""
    from clipen.media import whence
    from clipen.projects import DirectoryRole, mounts

    names = []
    with projects.connect(project_id) as db:
        for version_id in dict.fromkeys(version_ids):
            row = db.execute(
                "SELECT assets.role,assets.relative_path,versions.size_bytes FROM asset_versions AS versions JOIN assets ON assets.asset_id=versions.asset_id "
                "WHERE versions.version_id=? AND assets.project_id=?",
                (version_id, project_id),
            ).fetchone()
            if row is None or row["relative_path"].startswith("."):
                continue  # What Clipen made itself is nobody's footage.
            added = row["role"] == DirectoryRole.ADDED.value
            folders = [projects.added_footage_folder(project_id)] if added else [Path(one.canonical_path) for one in whence.folders(db, version_id, row["role"])]
            if any(_the_file(folder / row["relative_path"], row["size_bytes"]) for folder in folders):
                continue
            away = [folder for folder in folders if not folder.is_dir() or mounts.is_away(folder)]
            if away and not added:
                disk = mounts.name_of(away[0])
                return ("footage_gone", disk) if disk else ("footage_folder_gone", away[0].name)
            names.append(Path(row["relative_path"]).name)
    names = list(dict.fromkeys(names))
    return ("footage_missing", " / ".join(names[:3] + ([f"+{len(names) - 3}"] if len(names) > 3 else []))) if names else None
