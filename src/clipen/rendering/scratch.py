"""The folders a render works in, and clearing away those of a render that never got to clear its own.

A render keeps its shots, its sound and its drawn pages beside the film until it is done: gigabytes, for a long
one. A render that ends takes them with it, but one whose program was ended (the AI's tools stop when the AI does,
Clipen is closed, the computer goes off) left them for good."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from clipen.places import alive

_KINDS = ("clipen-shots", "agent-mix", "clipen-title", "clipen-preview", "clipen-cut")
_FOLDER = re.compile(rf"\.(?:{'|'.join(_KINDS)})-(?:(\d+)-)?")
# What a render was still writing: its film before it is checked, the sound beside it, a shot, a kept cut.
_UNFINISHED = re.compile(r"\..+\.(?:partial\..+|part\.mp4|part)\Z")


def folder(kind: str, beside: Path) -> tempfile.TemporaryDirectory:
    """A folder of this kind for the length of one step, named after the program working in it."""
    assert kind in _KINDS
    return tempfile.TemporaryDirectory(prefix=f".{kind}-{os.getpid()}-", dir=beside)


def sweep(project: Path, *, nothing_renders: bool = False) -> int:
    """Clear what ended renders left in a project; returns how many things went.

    Only what belongs to a program that is gone. With nothing_renders, as when Clipen has just started, also what
    does not say whose it was."""
    cleared = 0
    for place in (project / "previews", project / "previews" / "media-cache", project / "exports"):
        if place.is_symlink() or not place.is_dir():
            continue
        for found in _entries(place):
            named = _FOLDER.match(found.name)
            if named is None or found.is_symlink() or not found.is_dir():
                continue
            owner = named.group(1)
            if (nothing_renders and (owner is None or int(owner) != os.getpid())) or (
                owner is not None and not _alive(int(owner))
            ):
                shutil.rmtree(found, ignore_errors=True)
                cleared += 1
    if nothing_renders:
        kept = project / "previews" / "media-cache"
        for place in (project / "previews", kept, kept / "shots"):
            if place.is_symlink() or not place.is_dir():
                continue
            for found in _entries(place):
                if _UNFINISHED.match(found.name) and found.is_file() and not found.is_symlink():
                    try:
                        found.unlink()
                        cleared += 1
                    except OSError:
                        pass
    return cleared


def sweep_4k(project: Path, now: float | None = None) -> int:
    """Clear the shots kept for a 4K export (editing/film_in_4k.py) that nobody came back for within a week."""
    cleared = 0
    for place in project.glob("agent-production/*/onefilm/in-4k"):
        try:
            touched = max(p.stat().st_mtime for p in (place, place / "shots.json", place / "pieces") if p.exists())
            if (now or time.time()) - touched > 7 * 86400 and not place.is_symlink():
                shutil.rmtree(place, ignore_errors=True)
                cleared += 1
        except (OSError, ValueError):
            continue
    return cleared


def _entries(place: Path) -> list[Path]:
    try:
        return [found for found in place.iterdir() if found.name.startswith(".")]
    except OSError:
        return []


def _alive(pid: int) -> bool:
    try:
        return alive(pid)
    except (OSError, OverflowError):
        return True
