"""When each running AI attempt last wrote output, so the UI can tell working from stuck.

The provider streams its events into a file while it works; that file's modification time is
the last moment the AI process said anything, including the long thinking between tool calls
that leaves no tool activity behind. Kept in memory: it only means something while Clipen runs.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()
_attempts: dict[str, Path] = {}


def watch(run_id: str, events: Path) -> None:
    with _lock:
        _attempts[run_id] = events


def forget(run_id: str, events: Path) -> None:
    with _lock:
        if _attempts.get(run_id) == events:
            del _attempts[run_id]


def last_output(run_id: str) -> str | None:
    """The ISO time the run's AI process last wrote output, or None when no process runs for it."""
    with _lock:
        events = _attempts.get(run_id)
    if events is None:
        return None
    try:
        written = events.stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(written, timezone.utc).isoformat(timespec="microseconds")
