"""What Clipen has the desktop app's own window do for it: ask the person for a folder.

The app holds Clipen's standard output and input (desktop/app/engine.cjs). A question goes out as one line that begins with
CLIPEN_ASK and the answer comes back as one line. The app is running already, so its window for picking a folder is there at once,
where a program started for it alone takes seconds on a busy computer."""

from __future__ import annotations

import json
import os
import secrets
import threading

ASK = "CLIPEN_ASK "
# Set by an app that answers.
ANSWERS = "CLIPEN_APP_ASKS"

_lock = threading.Lock()
_open: dict[str, tuple[threading.Event, dict]] = {}
_gone = False


def there() -> bool:
    return bool(os.environ.get(ANSWERS)) and not _gone


def folder(title: str) -> str | None:
    """The folder the person picks in the app, or None when they pick none."""
    number, done, answer = secrets.token_hex(8), threading.Event(), {}
    with _lock:
        _open[number] = done, answer
    try:
        print(ASK + json.dumps({"id": number, "folder": title}), flush=True)
        done.wait()
    finally:
        with _lock:
            _open.pop(number, None)
    return answer.get("path") or None


def said(line: bytes) -> None:
    """One line the app wrote back."""
    try:
        told = json.loads(line)
        with _lock:
            done, answer = _open[told["id"]]
    except (ValueError, KeyError, TypeError):
        return
    answer.update(told)
    done.set()


def closed() -> None:
    """The app has gone, and nobody will answer any more."""
    global _gone
    _gone = True
    with _lock:
        for done, _ in _open.values():
            done.set()
