"""On Windows a file is nobody's to replace or remove while somebody has it open.

A Mac gives the name to the new file, and whoever reads the old one reads on. Windows refuses, and the page that reads a picture, the
AI's tools that read the film Clipen writes, or a virus scanner that looks into every new file is always there for a moment. So what
is refused for that is tried again for a second before it counts as failed, whichever part of Clipen asks for it: a film that took
twenty minutes does not end over one of them. What was there stays whole meanwhile, and nobody waits where nothing is in the way."""

from __future__ import annotations

import functools
import os
import time

WINDOWS = os.name == "nt"
# Access denied (also what is said of a file that is about to go), open somewhere else, a part of it locked.
_IN_USE = frozenset((5, 32, 33))
_WAITS = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4)


def patiently(does):
    """The same, tried again while Windows says that somebody has the file."""

    @functools.wraps(does)
    def tried(*arguments, **more):
        for wait in _WAITS:
            try:
                return does(*arguments, **more)
            except OSError as error:
                # Clipen's own refusal to touch the footage (originals.py) has no such number: that stands at once.
                if getattr(error, "winerror", None) not in _IN_USE:
                    raise
            time.sleep(wait)
        return does(*arguments, **more)

    tried.of_clipen = True
    return tried


def read_text(path) -> str:
    """What is in a text that another program of Clipen's may be replacing right now."""
    for wait in _WAITS if WINDOWS else ():
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:  # Opened by C's own library, which leaves Windows' number out.
            time.sleep(wait)
    return path.read_text(encoding="utf-8")


def settle() -> None:
    """Once, before anything else of Clipen runs (clipen/__init__.py). pathlib and shutil go by these too."""
    if not WINDOWS:
        return
    for name in ("replace", "rename", "unlink", "remove", "rmdir"):
        if not hasattr(does := getattr(os, name), "of_clipen"):
            setattr(os, name, patiently(does))
