"""The disk a folder of footage is on: what it is called, whether it is there, and where it is now.

The same disk comes back under another path when the old one is still taken (「/Volumes/X 1」 on a Mac, another letter on Windows), and
another disk may bear the name of the one that is away. A folder is told by its number on its disk and by the files that were seen in
it, never by its path alone."""

from __future__ import annotations

import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

_AGAIN_SECONDS = 2.0  # What was looked for a moment ago is not looked for again for every file.
_WHERE_LINUX = (("/run/media", 2), ("/media", 2), ("/mnt", 1))
_DISKS = "footage-disks.json"
_guard = threading.Lock()
_told: dict[tuple, tuple[float, str | None]] = {}


class Seen(NamedTuple):
    """What is known of a folder from when it was checked."""

    files: list = []  # some of its files: [(its path in the folder, bytes, when it was changed)]
    disk: str | None = None  # which disk it was on (disk_id)


def root_of(path) -> Path | None:
    """Where the disk of this path stands, if that is one which can be taken away."""
    text = str(path)
    if re.match(r"[A-Za-z]:[\\/]", text):
        return None if text[:2].upper() == os.environ.get("SystemDrive", "C:").upper() else Path(text[:3])
    parts = Path(text).parts
    if parts[:2] == ("/", "Volumes") and len(parts) > 2:
        return Path(*parts[:3])
    for place, deep in _WHERE_LINUX:
        within = Path(place).parts
        if parts[: len(within)] == within and len(parts) >= len(within) + deep:
            return Path(*parts[: len(within) + deep])
    return None


def name_of(path) -> str | None:
    """What the person calls the disk this path is on, or None for the computer's own."""
    root = root_of(path)
    return None if root is None else root.name or str(root)[:2]


def is_away(path) -> bool:
    """Whether the disk this path is on is one that can be taken away, and was."""
    root = root_of(path)
    return root is not None and not (root.is_dir() and os.path.ismount(root))


def _others(root: Path) -> list[Path]:
    """Where other disks stand now that can be taken away."""
    if re.match(r"[A-Za-z]:", str(root)):
        import ctypes

        # Only disks in this computer: a folder of the network that is away would keep everybody waiting.
        return [
            Path(one)
            for one in os.listdrives()
            if ctypes.windll.kernel32.GetDriveTypeW(one) in (2, 3) and Path(one) != root
        ]
    try:
        return [one for one in root.parent.iterdir() if one != root and not one.is_symlink()]
    except OSError:
        return []


def number(path) -> int | None:
    """The number of the folder there, or None where there is none."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        return None
    return int(info.st_ino) if stat.S_ISDIR(info.st_mode) else None


def has_one_of(folder, files) -> bool:
    """Whether one of these files is in the folder just as it was."""
    for relative, size, changed in files:
        try:
            info = os.lstat(Path(folder, *relative.split("/")))
        except (OSError, ValueError):
            continue
        if (info.st_size, info.st_mtime_ns) == (size, changed):
            return True
    return False


def disk_id(path) -> str | None:
    """What tells the disk of this path from any other, whatever they are called."""
    try:
        if sys.platform == "darwin":
            said = subprocess.run(
                ["/usr/sbin/diskutil", "info", "-plist", str(root_of(path) or path)],
                capture_output=True,
                timeout=10,
                check=True,
            ).stdout
            return plistlib.loads(said).get("VolumeUUID")
        return str(os.stat(path).st_dev) if os.name == "nt" else str(os.statvfs(path).f_fsid)
    except (OSError, ValueError, subprocess.SubprocessError, plistlib.InvalidFileException):
        return None


def remember(project: Path, path: str) -> None:
    """Keeps which disk a folder was checked on: what is at its path later may be another disk, or the same with other files."""
    if root_of(path) is None or (found := disk_id(path)) is None:
        return
    kept, part = project / _DISKS, project / f"{_DISKS}.part"
    part.write_text(json.dumps({**_kept(project), path: found}, ensure_ascii=False), encoding="utf-8")
    os.replace(part, kept)


def _kept(project: Path) -> dict:
    try:
        said = json.loads((project / _DISKS).read_text(encoding="utf-8"))
        return said if isinstance(said, dict) else {}
    except (OSError, ValueError):
        return {}


def another_disk(path, seen: Seen) -> bool:
    """Whether what stands at this path, under the same name and with the same number, is a folder of another disk."""
    if root_of(path) is None or not seen.files or has_one_of(path, seen.files):
        return False
    # Not one file of those: all of them were replaced, or it is another disk.
    key = ("which", str(path))
    with _guard:
        if key in _told and time.monotonic() - _told[key][0] < _AGAIN_SECONDS * 5:
            here = _told[key][1]
        else:
            here = None
    if here is None and seen.disk is not None:
        here = disk_id(path)
        with _guard:
            _told[key] = (time.monotonic(), here)
    return seen.disk is None or here != seen.disk


def elsewhere(path, inode: int, seen) -> str | None:
    """Where this folder is now that its disk stands under another path, or None. seen: asks what was seen in it."""
    root = root_of(path)
    if root is None:
        return None
    key, now = (str(path), inode), time.monotonic()
    with _guard:
        if key in _told and now - _told[key][0] < _AGAIN_SECONDS:
            return _told[key][1]
    files = seen().files
    within, found = Path(path).relative_to(root), None
    for other in _others(root):
        if number(there := other / within) == inode and has_one_of(there, files):
            from clipen import originals

            originals.protect(there)
            found = str(there)
            break
    with _guard:
        _told[key] = (now, found)
    return found


def now(database, role: str, path: str, inode: int) -> str:
    """The path of this folder now: the one it was chosen at, or the one its disk stands under since."""
    if root_of(path) is None:
        return path
    known = None

    def seen():
        nonlocal known
        known = seen_in(database, role, path, inode) if known is None else known
        return known

    if number(path) == inode and not another_disk(path, seen()):
        return path
    return elsewhere(path, inode, seen) or path


def seen_in(database, role: str, path: str, inode: int, most: int = 40) -> Seen:
    """What the last whole check of this folder found."""
    disk = _kept(Path(database.execute("PRAGMA database_list").fetchone()[2]).parent).get(path)
    for run in database.execute(
        "SELECT run_id, roots_json FROM inventory_runs WHERE completed_at IS NOT NULL ORDER BY created_at DESC LIMIT 20"
    ).fetchall():
        if any(
            (root["role"], int(root["inode"])) == (role, inode) and root["canonical_path"] == path
            for root in json.loads(run[1])
        ):
            rows = database.execute(
                "SELECT a.relative_path, v.size_bytes, v.mtime_ns FROM inventory_items i JOIN assets a ON a.asset_id=i.asset_id "
                "JOIN asset_versions v ON v.version_id=i.version_id WHERE i.run_id=? AND a.role=? AND i.kind<>'unknown' LIMIT ?",
                (run[0], role, most),
            ).fetchall()
            if rows:
                return Seen([tuple(row) for row in rows], disk)
    return Seen([], disk)
