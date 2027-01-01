"""What was already made for the same footage in another project: stand-ins, cards and recognised speech.

People cut the same trip more than once, each time as a new project. A file is the same one when its content, size and
time of last change are; what is taken over is then exactly what would be made again."""

from __future__ import annotations

import os
import sqlite3
import uuid
from pathlib import Path

from clipen.projects.cloning import duplicate

from . import source_cards

# In this order: what says that a stand-in or a card is finished comes after the picture or film it speaks of.
_STAND_IN = (".mp4", ".json")
_CARD = (".jpg", ".json")


def _streams(folder: Path) -> dict:
    """{name of what is made of a stream: what file it is a stream of} for one project's footage."""
    database = sqlite3.connect(f"{(folder / 'project.sqlite3').as_uri()}?mode=ro", uri=True, timeout=2)
    try:
        rows = database.execute(
            "SELECT versions.version_id,streams.stream_index,versions.fingerprint,versions.size_bytes,versions.mtime_ns "
            "FROM asset_versions AS versions JOIN media_streams AS streams ON streams.version_id=versions.version_id "
            "WHERE streams.kind='video' AND versions.fingerprint IS NOT NULL"
        ).fetchall()
    finally:
        database.close()
    return {
        source_cards.name(version, stream): (print_, size, changed, stream)
        for version, stream, print_, size, changed in rows
    }


def _take(source: Path, target: Path) -> bool:
    if target.exists() or source.is_symlink() or not source.is_file():
        return target.exists()
    partial = target.with_name(f"{target.stem}.part.{uuid.uuid4().hex}")
    try:
        duplicate(source, partial)
        os.replace(partial, target)
    except OSError:
        partial.unlink(missing_ok=True)
        return False
    return True


def borrow(projects, project_id) -> int:
    """Fills in what this project's footage still lacks from the other projects here; how many sources got something."""
    own = Path(projects.root) / project_id
    try:
        mine = _streams(own)
    except sqlite3.Error:
        return 0
    wanted: dict = {}
    for name, file in mine.items():
        if (
            not (own / "proxies" / f"{name}.json").is_file()
            or not (own / source_cards.FOLDER / f"{name}.json").is_file()
        ):
            wanted.setdefault(file, []).append(name)
    others = [
        p for p in Path(projects.root).glob("prj_*") if p.name != project_id and not p.is_symlink() and p.is_dir()
    ]
    helped = 0
    for other in sorted(others, key=lambda p: p.stat().st_mtime, reverse=True):
        if not wanted:
            break
        folders = [other / "proxies", other / source_cards.FOLDER]
        if any(f.is_symlink() for f in folders) or not any(f.is_dir() for f in folders):
            continue
        try:
            theirs = _streams(other)
        except sqlite3.Error:
            continue
        for name, file in theirs.items():
            for ours in list(wanted.get(file, ())):
                stand_in = all(_take(folders[0] / (name + end), own / "proxies" / (ours + end)) for end in _STAND_IN)
                card = all(_take(folders[1] / (name + end), own / source_cards.FOLDER / (ours + end)) for end in _CARD)
                for speech in folders[1].glob(f"{name}.speech-*.json") if folders[1].is_dir() else ():
                    _take(speech, own / source_cards.FOLDER / (ours + speech.name[len(name) :]))
                helped += stand_in or card
                if stand_in and card:
                    wanted[file].remove(ours)
                    if not wanted[file]:
                        del wanted[file]
    return helped
