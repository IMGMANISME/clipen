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
# A run can have several AI processes at once (designers working side by side).
_attempts: dict[str, list[Path]] = {}


def watch(run_id: str, events: Path) -> None:
    with _lock:
        _attempts.setdefault(run_id, []).append(events)


def forget(run_id: str, events: Path) -> None:
    with _lock:
        watched = _attempts.get(run_id, [])
        if events in watched:
            watched.remove(events)
        if not watched:
            _attempts.pop(run_id, None)


def last_output(run_id: str) -> str | None:
    """The ISO time any of the run's AI processes last wrote output, or None when none runs for it."""
    with _lock:
        watched = list(_attempts.get(run_id, ()))
    times = []
    for events in watched:
        try:
            times.append(events.stat().st_mtime)
        except OSError:
            continue
    if not times:
        return None
    return datetime.fromtimestamp(max(times), timezone.utc).isoformat(timespec="microseconds")
