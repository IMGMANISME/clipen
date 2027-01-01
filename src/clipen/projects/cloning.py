"""Copy files without using the space again, where the disk can.

APFS on a Mac can make a second file that shares the first one's contents until either is changed (`cp -c`,
Finder's Duplicate). Python's own copying does not ask for it: shutil writes the bytes a second time on macOS.
NTFS has nothing like it, and a hard link is no substitute, since both names would then be one file. Windows'
ReFS drives share by themselves in the copy shutil makes.
"""

from __future__ import annotations

import ctypes
import os
import secrets
import shutil
import sys
from pathlib import Path


def _clone(source: str, target: str) -> bool:
    """clonefile(2): a new file at `target`, which must not exist; False where this disk or system cannot."""
    if sys.platform != "darwin":
        return False
    try:
        clonefile = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).clonefile
    except (OSError, AttributeError):
        return False
    clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
    clonefile.restype = ctypes.c_int
    return clonefile(os.fsencode(source), os.fsencode(target), 0) == 0


def duplicate(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> str:
    """shutil.copy2, sharing the contents where possible; made to be shutil.copytree's copy_function."""
    if not _clone(os.fspath(source), os.fspath(target)):
        shutil.copy2(source, target)
    return os.fspath(target)


def shares(source: Path, folder: Path) -> bool:
    """Whether files under `source` would share their contents with copies made in `folder`: tried, not guessed."""
    probe = folder / f".clipen-share-{secrets.token_hex(6)}"
    second = probe.with_name(probe.name + "-copy")
    try:
        if os.stat(source).st_dev != os.stat(folder).st_dev:
            return False
        probe.write_bytes(b"clipen")
        return _clone(str(probe), str(second)) and second.read_bytes() == b"clipen"
    except OSError:
        return False
    finally:
        for path in (probe, second):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
