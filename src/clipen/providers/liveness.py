"""What each running AI is doing and when it last gave a sign, so the page can tell working from stuck.

Its program's stream is read as it comes (signals.py). Where nobody reads one, the time its file was written last says when
it spoke. Kept in memory: it only means something while Clipen runs.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .signals import Signals

_lock = threading.Lock()
# A run can have several AI processes at once (designers working side by side).
_attempts: dict[str, list[Path]] = {}
_heard: dict[Path, Signals] = {}


def watch(run_id: str, events: Path) -> None:
    with _lock:
        _attempts.setdefault(run_id, []).append(events)


def beside(run_id: str, who: str) -> str:
    """The name under which another AI is known that works for the same film at the same time."""
    return f"{run_id}/{who}"


@contextmanager
def watched(key: str | None, events: Path):
    """The same for as long as the program runs."""
    if key:
        watch(key, events)
    try:
        yield
    finally:
        if key:
            forget(key, events)


def listen(events: Path) -> Signals:
    """Whoever runs the program whose stream is kept there says here what comes."""
    with _lock:
        _heard[events] = signals = Signals()
        # Of attempts nobody asked about nothing is kept for long.
        watched = {path for paths in _attempts.values() for path in paths} | {events}
        for old in [path for path in _heard if path not in watched]:
            del _heard[old]
        return signals


def heard(events: Path) -> Signals | None:
    with _lock:
        return _heard.get(events)


def forget(run_id: str, events: Path) -> None:
    with _lock:
        watched = _attempts.get(run_id, [])
        if events in watched:
            watched.remove(events)
        if not watched:
            _attempts.pop(run_id, None)
        _heard.pop(events, None)


def _of(run_id: str) -> list[tuple[Path, Signals | None]]:
    with _lock:
        return [(events, _heard.get(events)) for events in _attempts.get(run_id, ())]


def now(run_id: str) -> dict | None:
    """What the run's AI is doing (Signals.now), or None when none runs for it or it tells nothing."""
    speaking = [signals for _, signals in _of(run_id) if signals is not None]
    return max(speaking, key=lambda s: s.at).now() if speaking else None


def told(run_id: str) -> dict | None:
    """The same as a record (Signals.told)."""
    speaking = [signals for _, signals in _of(run_id) if signals is not None]
    return max(speaking, key=lambda s: s.at).told() if speaking else None


def last_output(run_id: str) -> str | None:
    """The ISO time any of the run's AI processes last wrote output, or None when none runs for it."""
    times = []
    for events, signals in _of(run_id):
        try:
            times.append(signals.at if signals is not None else events.stat().st_mtime)
        except OSError:
            continue
    if not times:
        return None
    return datetime.fromtimestamp(max(times), timezone.utc).isoformat(timespec="microseconds")
