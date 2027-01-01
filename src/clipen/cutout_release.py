"""Which model lifts an object out of a frame on this computer. Standard library only: the desktop app checks its
downloads with it before Clipen's dependencies are known to be whole.

The models themselves are entries in local_models/catalog.json."""

from __future__ import annotations

from pathlib import Path

from clipen import places
from clipen.local_models import choice
from clipen.local_models.catalog import Release, newest


def target() -> str:
    return "windows" if places.WINDOWS else "mac"


def release_for(data_root: Path | None = None) -> Release:
    """The model in use, or the one to set up."""
    found = newest("cutout", target()) if data_root is None else choice.active(Path(data_root), "cutout", target())
    if found is None:
        raise ValueError("no cutout model is listed for this computer")
    return found


def root_for(data_root: Path) -> Path:
    return choice.root(Path(data_root), release_for(data_root))
