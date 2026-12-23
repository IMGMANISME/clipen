"""Open media files and hand them to ffmpeg the same way on macOS and Windows.

On macOS a file is opened once, below its granted folder without following links, and ffmpeg reads that
open file through /dev/fd, so the file cannot be swapped between the check and the read. Windows has no
/dev/fd, cannot open a folder or pass an open file to a child, and links are junctions and reparse points:
there each path part is checked as it is walked, the file is opened, and ffmpeg gets the path that open
file resolves to.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Iterable

WINDOWS = os.name == "nt"
# Windows reparse tags that point somewhere else: symbolic links, and junctions or mounted folders. Other
# reparse points, such as OneDrive files kept online, are ordinary files here.
_LINK_TAGS = {0xA000000C, 0xA0000003}


def is_link(info: os.stat_result) -> bool:
    """A symbolic link, or on Windows a junction or mounted folder (from os.lstat)."""
    if stat.S_ISLNK(info.st_mode):
        return True
    return WINDOWS and getattr(info, "st_reparse_tag", 0) in _LINK_TAGS


def directory_identity(path: str | os.PathLike[str]) -> int:
    """The inode (Windows: file ID) of a folder that is not a link; OSError when it cannot be read."""
    if WINDOWS:
        info = os.lstat(path)
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(str(path))
        return info.st_ino
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        return os.fstat(descriptor).st_ino
    finally:
        os.close(descriptor)


def open_beneath_windows(root: str, parts: tuple[str, ...], inode: int) -> int:
    """Open root/parts... for reading on Windows, refusing any part that is a link or not what it should be."""
    if directory_identity(root) != inode:
        raise FileNotFoundError("root_changed")
    current = Path(root)
    for component in parts[:-1]:
        current = current / component
        info = os.lstat(current)
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(str(current))
    target = current / parts[-1]
    info = os.lstat(target)
    if is_link(info) or not stat.S_ISREG(info.st_mode):
        raise IsADirectoryError(str(target))
    return os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0))


def read_at(descriptor: int, size: int, offset: int) -> bytes:
    """Read size bytes at offset without sharing a file position (os.pread is not on Windows)."""
    if hasattr(os, "pread"):
        return os.pread(descriptor, size, offset)
    import msvcrt

    # A file opened without O_BINARY on Windows reads in text mode, which changes line ends and stops at
    # Ctrl+Z; the same file must read the same bytes however it was opened.
    msvcrt.setmode(descriptor, os.O_BINARY)
    os.lseek(descriptor, offset, os.SEEK_SET)
    return os.read(descriptor, size)


def ffmpeg_input(descriptor: int) -> str:
    """What ffmpeg opens to read this open file."""
    if not WINDOWS:
        return f"/dev/fd/{descriptor}"
    return _final_path(descriptor)


def passed(descriptors: Iterable[int]) -> tuple[int, ...]:
    """The open files a child process inherits: all of them on macOS, none on Windows, which reads by path."""
    return () if WINDOWS else tuple(descriptors)


def _final_path(descriptor: int) -> str:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    final = kernel.GetFinalPathNameByHandleW
    final.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    final.restype = wintypes.DWORD
    handle = msvcrt.get_osfhandle(descriptor)
    size = 1024
    while True:
        buffer = ctypes.create_unicode_buffer(size)
        length = final(handle, buffer, size, 0)
        if length == 0:
            raise OSError(ctypes.get_last_error(), "cannot resolve an open file's path")
        if length < size:
            break
        size = length + 1
    path = buffer.value
    # \\?\C:\... and \\?\UNC\server\share\... as ffmpeg and other programs accept them.
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[len("\\\\?\\UNC\\") :]
    return path[len("\\\\?\\") :] if path.startswith("\\\\?\\") else path
