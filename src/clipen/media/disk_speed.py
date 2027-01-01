"""How quickly the disk the footage lies on gives it, told from the first files a check reads anyway.

A cable that only carries USB 2 turns an SSD into something slower than a hard disk, and nothing on the computer says so: 480 Mb/s
is about 40 MB/s of footage. An ordinary external hard disk gives 80 to 150, a slow old one about 60. Below SLOW it is worth a
word; above, nobody is told anything. Whatever else reads the disk meanwhile only makes it seem slower than it is, so a disk that
seems slow while Clipen itself is busy with it is not called that."""

from __future__ import annotations

import os
import plistlib
import re
import statistics
import subprocess
import sys
import threading
import time

from .discovery import DiscoveryError, open_file_beneath
from .handles import read_at

SLOW = 55.0  # MB/s
_PIECE = 6 * 1024 * 1024  # About what is read of a file to know what it is.
_LONG = 24 * 1024 * 1024  # Read in one go before a number is told.
_FILES = 4
_KEPT = 1500.0  # MB/s: more than any disk on a cable gives; it came from the computer's own memory.


def _read(root, relative_path, offset, much=_PIECE):
    """MB/s of one piece of one file, or None. The first of it is not timed: a hard disk has to get there."""
    try:
        descriptor = open_file_beneath(root, relative_path)
    except (DiscoveryError, OSError):
        return None
    try:
        read_at(descriptor, 65536, offset)
        began, had, step = time.perf_counter(), 0, 1024 * 1024
        while had < much:
            piece = len(read_at(descriptor, step, offset + 65536 + had))
            if not piece:
                break
            had += piece
        took = time.perf_counter() - began
        return had / 1e6 / took if had >= much // 2 and took > 0 else None
    except OSError:
        return None
    finally:
        os.close(descriptor)


def measured(files, cancel, elsewhere=False):
    """MB/s, or None when it cannot be told. files: (root, what was found there), of a check that is about to read them.
    elsewhere: another part of the files than a check reads, for when it has read them already."""
    large = [(root, one) for root, one in files if one.should_probe and (one.size_bytes or 0) >= 2 * _PIECE]
    if len(large) < 2:
        return None
    # Spread over the folder: what lies side by side was often written, and is kept in memory, together.
    chosen, found = [large[round(n * (len(large) - 1) / (_FILES - 1))] for n in range(_FILES)], []
    for root, one in dict.fromkeys(chosen):
        if cancel.is_set():
            return None
        part = int.from_bytes(os.urandom(2), "big") / 65536 if elsewhere else 0
        speed = _read(root, one.relative_path, int(part * (one.size_bytes - _PIECE - 65536)))
        if speed is not None:
            found.append(speed)
    disk = [speed for speed in found if speed < _KEPT]
    return round(statistics.median(disk or found), 1) if found else None


def _surely(files, speed):
    """The number that is told: of a longer piece of the largest file, which a short pause does not change much."""
    root, one = max(files, key=lambda file: file[1].size_bytes or 0)
    room = (one.size_bytes or 0) - _LONG - 65536
    longer = _read(root, one.relative_path, room // 2, _LONG) if room > 0 else None
    return speed if longer is None or longer >= _KEPT else round(longer, 1)


def on_a_cable(path) -> bool:
    """Whether the folder lies on a disk that is plugged in: not the computer's own, and not another computer's."""
    try:
        if sys.platform == "darwin":
            return _mac(path)
        if os.name == "nt":
            return _windows(path)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass
    return False


def _mac(path):
    place = os.path.realpath(path)
    while not os.path.ismount(place):
        place = os.path.dirname(place)
    # Another computer's folder is no disk to it, and it says so by failing.
    told = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", place], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    if told.returncode:
        return False
    facts = plistlib.loads(told.stdout)
    return facts.get("Internal") is False and facts.get("BusProtocol") not in (None, "Disk Image", "Virtual Interface")


def _windows(path):
    import ctypes
    from ctypes import wintypes

    drive = os.path.splitdrive(os.path.realpath(path))[0]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    # 2: can be taken out, 3: a disk; anything else is another computer's, a disc or none.
    if not re.fullmatch(r"[A-Za-z]:", drive) or kernel.GetDriveTypeW(drive + "\\") not in (2, 3):
        return False
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPVOID]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    disk = kernel.CreateFileW("\\\\.\\" + drive, 0, 3, None, 3, 0, None)
    if disk in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        asked, answer, got = ctypes.create_string_buffer(12), ctypes.create_string_buffer(1024), wintypes.DWORD()
        # IOCTL_STORAGE_QUERY_PROPERTY, StorageDeviceProperty; the kind of bus is the eighth number of what it answers.
        if not kernel.DeviceIoControl(disk, 0x2D1400, asked, len(asked), answer, len(answer), ctypes.byref(got), None) or got.value < 32:
            return False
        return int.from_bytes(answer.raw[28:32], "little") in (4, 7, 12, 13)  # FireWire, USB, SD, MMC
    finally:
        kernel.CloseHandle(disk)


class DiskSpeeds:
    """What is known of the disk of each project's footage, for as long as Clipen runs."""

    def __init__(self) -> None:
        self._lock, self._slow, self._again = threading.Lock(), {}, {}

    def look(self, project_id, files, cancel, busy=False) -> None:
        """While a check begins. busy: Clipen reads much of some disk itself just now."""
        speed = measured(files, cancel)
        slow = speed is not None and speed < SLOW and not busy and on_a_cable(files[0][0].canonical_path)
        if slow:
            speed = _surely(files, speed)
            slow = speed < SLOW
        with self._lock:
            if slow:
                self._slow[project_id], self._again[project_id] = speed, list(files)
            elif speed is None and busy and project_id in self._slow:
                pass
            else:
                self._slow.pop(project_id, None)
                self._again.pop(project_id, None)

    def slow(self, project_id) -> float | None:
        with self._lock:
            return self._slow.get(project_id)

    def once_more(self, project_id) -> float | None:
        """Whether it is slow still: a little is read again of files it lies in, so what is told goes away with its cause."""
        with self._lock:
            files = self._again.get(project_id)
        if files is None:
            return None
        speed = measured(files, threading.Event(), elsewhere=True)
        with self._lock:
            if speed is not None and speed >= SLOW and self._again.get(project_id) is files:
                self._slow.pop(project_id, None)
                self._again.pop(project_id, None)
            return self._slow.get(project_id)

    def forget(self, project_id) -> None:
        with self._lock:
            self._slow.pop(project_id, None)
            self._again.pop(project_id, None)
