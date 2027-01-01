"""Who goes first on this computer: what somebody waits for, before what is only got ready for later.

The footage of a project is gone through while nobody asks for it (editing/source_proxies.py), and that takes every processor and
the whole disk for minutes. A page that is opened, a still that is wanted, a film whose style is being measured would all wait
behind it. So whoever is waited for says so here, and the next of what is only prepared begins once nobody is."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

_AFTER = 1.0  # One thing that is asked for is most often followed by another.
_state = threading.Condition()
_waited_for = [0, float("-inf")]
_prepared = [0]


@contextmanager
def somebody_waits():
    with _state:
        _waited_for[0] += 1
    try:
        yield
    finally:
        with _state:
            _waited_for[0] -= 1
            _waited_for[1] = time.monotonic()
            _state.notify_all()


@contextmanager
def getting_ready():
    """Around what is only prepared."""
    with _state:
        _prepared[0] += 1
    try:
        yield
    finally:
        with _state:
            _prepared[0] -= 1


def preparing() -> bool:
    """Whether something is being prepared just now, with the disk and the processors it takes."""
    return _prepared[0] > 0


def stand_back(cancel, longest=60.0) -> None:
    """Returns once nobody waits for anything, and in any case after so many seconds: what is prepared is waited for one day, too."""
    end = time.monotonic() + longest
    while not cancel.is_set() and time.monotonic() < end:
        with _state:
            if not _waited_for[0] and time.monotonic() - _waited_for[1] >= _AFTER:
                return
            _state.wait(0.2)
