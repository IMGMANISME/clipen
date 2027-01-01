"""Old provider attempt folders are removed so they do not fill the disk.

Every editing turn (``agent-…``) and every look at footage (``obs_…``) gets its own folder of logs
and pictures, about ten megabytes each. They matter while the attempt runs and when Clipen recovers
an interrupted one on its next start; after that nothing reads them. Other files in the attempt root
(the remembered model and account) are never touched.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
from pathlib import Path

ATTEMPTS_LIMIT_BYTES = 1024**3
# An attempt nothing has written to for this long goes even when the folder is under its limit.
ATTEMPT_UNUSED_SECONDS = 14 * 24 * 3600
# An attempt written to this recently is never removed: it may still be running, or waiting to be recovered.
ATTEMPT_IN_USE_SECONDS = 24 * 3600
SWEEP_INTERVAL_SECONDS = 3600

_ATTEMPT = re.compile(r"(agent-|obs_)[0-9a-f]{32}")
_guard = threading.Lock()
_last_sweep: dict[Path, float] = {}


def _activity(folder: Path) -> tuple[float, int]:
    """When anything in the attempt was last written, and how many bytes it holds."""
    latest = folder.lstat().st_mtime
    total = 0
    for directory, _, names in os.walk(folder):
        for name in names:
            try:
                stat = os.lstat(os.path.join(directory, name))
            except OSError:
                continue
            latest = max(latest, stat.st_mtime)
            total += stat.st_size
    return latest, total


def over(root: Path, now: float | None = None) -> list[Path]:
    """Every file of the attempts nothing has written to within the last day: they are over, and nothing reads them again."""
    now, found = time.time() if now is None else now, []
    try:
        entries = [e for e in os.scandir(root) if _ATTEMPT.fullmatch(e.name) and e.is_dir(follow_symlinks=False)]
    except OSError:
        return found
    for entry in entries:
        try:
            if now - _activity(Path(entry.path))[0] < ATTEMPT_IN_USE_SECONDS:
                continue
        except OSError:
            continue
        found += [Path(directory) / name for directory, _, names in os.walk(entry.path) for name in names]
    return found


def sweep_attempts(root: Path, now: float | None = None) -> int:
    """Removes attempts unused for two weeks, then the oldest until the folder fits its limit.
    Attempts written to within the last day are kept. Returns the bytes freed."""
    now = time.time() if now is None else now
    attempts = []
    try:
        entries = list(os.scandir(root))
    except OSError:
        return 0
    for entry in entries:
        if not _ATTEMPT.fullmatch(entry.name) or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            attempts.append((*_activity(Path(entry.path)), entry.name))
        except OSError:
            continue
    attempts.sort()
    total = sum(size for _, size, _ in attempts)
    freed = 0
    for used, size, name in attempts:
        if now - used < ATTEMPT_IN_USE_SECONDS:
            break
        if total <= ATTEMPTS_LIMIT_BYTES and now - used < ATTEMPT_UNUSED_SECONDS:
            break
        shutil.rmtree(Path(root) / name, ignore_errors=True)
        total -= size
        freed += size
    return freed


def sweep_now_and_then(root: Path) -> None:
    """Sweeps in the background at most once an hour, so starting Clipen or a turn never waits for it."""
    key = Path(root)
    now = time.monotonic()
    with _guard:
        last = _last_sweep.get(key)
        if last is not None and now - last < SWEEP_INTERVAL_SECONDS:
            return
        _last_sweep[key] = now
    threading.Thread(target=sweep_attempts, args=(key,), name="clipen-attempt-sweep", daemon=True).start()
