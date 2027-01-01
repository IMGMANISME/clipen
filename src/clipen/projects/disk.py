"""What files really take on the disk, and what goes back to it when some of them go.

A file under two names is there once and goes back with its last name. Two files that share what they are made of (a copy on a Mac's
own disk) are each as large as they look and give back only what is theirs alone: where the disk tells that it is asked, and a file
that could not be told is never counted for more than it takes."""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
import struct
import sys
from pathlib import Path


def files(folder: Path):
    """Every file in a folder and below; no link is followed or told."""
    waiting = [os.fspath(folder)]
    while waiting:
        try:
            with os.scandir(waiting.pop()) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        waiting.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        yield Path(entry.path)
        except OSError:
            continue  # Gone since it was listed, or not to be read.


def _takes(info) -> int:
    # Windows does not say how much of the disk a file takes.
    return info.st_blocks * 512 if hasattr(info, "st_blocks") else info.st_size


def taken(folder: Path) -> int:
    """What a folder takes, a file with several names in it counted once."""
    seen, whole = set(), 0
    for path in files(folder):
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if info.st_nlink > 1:
            if (info.st_dev, info.st_ino) in seen:
                continue
            seen.add((info.st_dev, info.st_ino))
        whole += _takes(info)
    return whole


def freed_by(paths) -> dict[Path, int]:
    """{file: what the disk gets back once all of these are gone}, without those that would give nothing back because they are still
    there under a name that is not among these: such a file is worth more where it is."""
    names, sizes = {}, {}
    for path in paths:
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            names.setdefault((info.st_dev, info.st_ino) if info.st_nlink > 1 else path, []).append((path, info))
    for same in names.values():
        path, info = same[0]
        if info.st_nlink > len(same):
            continue
        sizes[path] = _takes(info) if (own := _own(path)) is None else min(own, _takes(info))
        sizes.update({other: 0 for other, _ in same[1:]})
    return sizes


def free(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def _own(path) -> int | None:
    """What of a file is shared with no other one, on a Mac's own disk (getattrlist, ATTR_CMNEXT_PRIVATESIZE), or None."""
    if sys.platform != "darwin":
        return None
    try:
        wanted = struct.pack("=HHIIIII", 5, 0, 0, 0, 0, 0, 0x00000008)
        answer = ctypes.create_string_buffer(16)
        library = ctypes.CDLL(None, use_errno=True)
        # 0x1: a link itself, not what it leads to. 0x20: the attributes that were added later.
        if library.getattrlist(os.fsencode(path), wanted, answer, ctypes.c_size_t(len(answer)), ctypes.c_ulong(0x1 | 0x20)) != 0:
            return None
        length, size = struct.unpack("=Iq", answer.raw[:12])
        return size if length >= 12 and size >= 0 else None
    except (AttributeError, OSError, ValueError, struct.error):
        return None
