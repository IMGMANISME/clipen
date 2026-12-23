"""Locks on an open file that keep Clipen's processes apart: flock on macOS, LockFileEx on Windows.

The lock lives as long as the file stays open, and a process that ends lets go of it either way.
"""

from __future__ import annotations

import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

# Windows locks bytes, and a byte locked by one holder cannot be read by others; the lock sits far past
# anything a lock file holds, so the file itself stays readable.
_WINDOWS_OFFSET = 0x7FFFFFFF
_RETRY_SECONDS = 0.05


def lock(descriptor: int, *, blocking: bool = True, shared: bool = False) -> bool:
    """Take the lock: shared with other shared holders, or alone. False when blocking is False and it is taken."""
    if fcntl is not None:
        operation = (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(descriptor, operation)
        except BlockingIOError:
            return False
        return True
    while True:
        if _windows_lock(descriptor, shared):
            return True
        if not blocking:
            return False
        time.sleep(_RETRY_SECONDS)


def unlock(descriptor: int) -> None:
    if fcntl is not None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return
    import msvcrt

    lock_file, unlock_file, overlapped = _kernel()
    unlock_file(msvcrt.get_osfhandle(descriptor), 0, 1, 0, overlapped(Offset=_WINDOWS_OFFSET))


def _windows_lock(descriptor: int, shared: bool) -> bool:
    import msvcrt

    exclusive, fail_immediately = 0x2, 0x1
    flags = fail_immediately | (0 if shared else exclusive)
    lock_file, _, overlapped = _kernel()
    return bool(lock_file(msvcrt.get_osfhandle(descriptor), flags, 0, 1, 0, overlapped(Offset=_WINDOWS_OFFSET)))


_KERNEL = None


def _kernel():
    """LockFileEx and UnlockFileEx with their argument types, so 64-bit handles pass whole."""
    global _KERNEL
    if _KERNEL is None:
        import ctypes
        from ctypes import wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        pointer = ctypes.POINTER(Overlapped)
        lock_file = kernel.LockFileEx
        lock_file.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, pointer]
        lock_file.restype = wintypes.BOOL
        unlock_file = kernel.UnlockFileEx
        unlock_file.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, pointer]
        unlock_file.restype = wintypes.BOOL
        _KERNEL = (lock_file, unlock_file, lambda **fields: ctypes.byref(Overlapped(**fields)))
    return _KERNEL
