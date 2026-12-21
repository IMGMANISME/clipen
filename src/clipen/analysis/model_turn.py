"""One speech model loaded on this computer at a time, across Clipen's processes.

The footage is transcribed in the background while the AI may ask for speech of its own, each from a
different process with its own model (about 2.6 GB). A process loads the model only while it holds
the turn. The AI goes first: background work hands the turn over between pieces of audio as soon as
the AI is waiting, and any holder lets its model go after a short idle spell when someone else waits.

The turn is a lock file beside the model (clipen.file_lock: flock on macOS, a byte-range lock on Windows).
"""

from __future__ import annotations

import os
import secrets
import threading
from pathlib import Path

from clipen import file_lock, places

_POLL = 0.2
_FOREGROUND, _BACKGROUND = "fg", "bg"


def _alive(pid: int) -> bool:
    return places.alive(pid)


class ModelTurn:
    def __init__(self, folder: Path, *, background: bool = False) -> None:
        self.folder = Path(folder)
        self.background = background
        self._descriptor: int | None = None

    @property
    def held(self) -> bool:
        return self._descriptor is not None

    def acquire(self, cancel: threading.Event | None, error) -> None:
        """Wait for the turn; background work also waits while the AI is waiting for it."""
        if self.held:
            return
        try:
            (self.folder / "waiting").mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor = os.open(self.folder / "turn.lock", os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            # A folder that cannot be written only loses the coordination, never the speech.
            self._descriptor = -1
            return
        marker = (
            self.folder
            / "waiting"
            / f"{_BACKGROUND if self.background else _FOREGROUND}-{os.getpid()}-{secrets.token_hex(6)}"
        )
        try:
            marker.touch(mode=0o600)
            while True:
                if cancel is not None and cancel.is_set():
                    raise error()
                if not (self.background and self.waiting(_FOREGROUND)):
                    if file_lock.lock(descriptor, blocking=False):
                        self._descriptor = descriptor
                        return
                (cancel or threading.Event()).wait(_POLL)
        finally:
            marker.unlink(missing_ok=True)
            if self._descriptor != descriptor:
                os.close(descriptor)

    def release(self) -> None:
        descriptor, self._descriptor = self._descriptor, None
        if descriptor is not None and descriptor >= 0:
            file_lock.unlock(descriptor)
            os.close(descriptor)

    def waiting(self, kind: str | None = None) -> bool:
        """Whether another live process (or another adapter here) waits for the turn; kind 'fg' is the AI."""
        try:
            markers = list((self.folder / "waiting").iterdir())
        except OSError:
            return False
        for marker in markers:
            parts = marker.name.split("-")
            if len(parts) != 3 or not parts[1].isdigit():
                continue
            if not _alive(int(parts[1])):
                marker.unlink(missing_ok=True)  # left by a process that stopped while waiting
                continue
            if kind is None or parts[0] == kind:
                return True
        return False

    def ai_waiting(self) -> bool:
        return self.waiting(_FOREGROUND)
