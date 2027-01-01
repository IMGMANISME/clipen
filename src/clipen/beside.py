"""What was done beside the making of films, kept in logs/beside-films.log for a problem report: how long an AI's quota took to
read and whether it came, what writing down an editing style took, and when captions were turned to the other language.
Counts, seconds and states only: no words of a film or of a person, no names, nothing of an account."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path

_MOST = 8  # of each kind, so that one that comes often does not push the others out
_file: Path | None = None
_lock = threading.Lock()


def keep_in(log: Path) -> None:
    global _file
    _file = log


def note(kind: str, said: str) -> None:
    """One line of its kind; the oldest of that kind goes when there are enough."""
    if _file is None:
        return
    with _lock:
        try:
            lines = _file.read_text(encoding="utf-8").splitlines() if _file.is_file() else []
            alike = [n for n, line in enumerate(lines) if line.partition("  ")[2].startswith(f"{kind}: ")]
            gone = set(alike[: max(0, len(alike) - _MOST + 1)])
            lines = [line for n, line in enumerate(lines) if n not in gone]
            lines.append(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}  {kind}: {said}")
            _file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            new = _file.with_name(_file.name + ".new")
            new.write_text("\n".join(lines) + "\n", encoding="utf-8")
            new.replace(_file)
        except OSError:
            pass  # What was done matters more than its account.


def used(usage) -> str:
    """What an AI read and wrote, of a ProviderUsage or None."""
    if usage is None:
        return "tokens not told"
    return f"read {usage.input_tokens} (from the cache {usage.cached_input_tokens}), wrote {usage.output_tokens}"
