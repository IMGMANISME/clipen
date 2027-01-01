"""Whether installed files are still what was installed. Standard library only.

pip notes the SHA-256 of every file it puts in place, in each package's RECORD. Reading the files again and
comparing finds one that a full disk, a failing disk or an antivirus damaged or took, and names its package, so
only that package is installed again."""

from __future__ import annotations

import base64
import csv
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from clipen.places import venv_python, venv_site_packages

_BLOCK = 1024 * 1024


@dataclass
class Found:
    """What a check read, and what was wrong with it."""

    files: int = 0
    bytes: int = 0
    broken: list[str] = field(default_factory=list)


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def packages(environment: Path) -> dict[str, tuple[Path, Path]]:
    """Every installed package: {name: (its dist-info folder, the site-packages it is in)}."""
    found = {}
    for library in venv_site_packages(environment):
        for info in sorted(library.glob("*.dist-info")):
            found[canonical(info.name.removesuffix(".dist-info").rsplit("-", 1)[0])] = (info, library)
    return found


def required(requirements: Path) -> dict[str, str]:
    """The packages a pinned requirements file always installs: {name: the line that installs it}. One that is only
    for some systems (`; python_version < …`) may rightly not be there."""
    names = {}
    for raw in requirements.read_text(encoding="utf-8").splitlines():
        line = raw.partition("#")[0].strip()
        if line and not line.startswith("-") and ";" not in line:
            names[canonical(re.split(r"[<>=!~\[\s@]", line, maxsplit=1)[0])] = line
    return names


def _rows(info: Path) -> list[tuple[str, str]] | None:
    try:
        with (info / "RECORD").open(encoding="utf-8", newline="") as record:
            return [(row[0], row[1]) for row in csv.reader(record) if len(row) >= 2 and row[0]]
    except (OSError, UnicodeError, csv.Error):
        return None


def size_of(environment: Path) -> int:
    """How much a full check reads."""
    total = 0
    for info, library in packages(environment).values():
        for name, digest in _rows(info) or ():
            if digest:
                try:
                    total += (library / name).stat().st_size
                except OSError:
                    pass
    return total


def broken_packages(
    environment: Path, needed: Iterable[str] = (), progress: Callable[[int], None] = lambda count: None
) -> tuple[Found, dict[str, list[str]]]:
    """Read every file pip installed. {package: its files that are missing or changed}; a needed package that is
    not there at all has no files to name."""
    found, bad = Found(), {}
    present = packages(environment)
    for name, (info, library) in present.items():
        rows = _rows(info)
        if rows is None:
            bad[name] = [f"{info.name}/RECORD"]
            continue
        for relative, noted in rows:
            if not noted:
                continue  # Made on this computer after the install, such as compiled Python.
            found.files += 1
            try:
                size = _check(library / relative, noted, progress)
            except (OSError, ValueError):
                size = None
            if size is None:
                bad.setdefault(name, []).append(relative)
            else:
                found.bytes += size
    for name in needed:
        if canonical(name) not in present:
            bad.setdefault(canonical(name), [])
    found.broken = sorted(bad)
    return found, bad


def _check(path: Path, noted: str, progress: Callable[[int], None]) -> int | None:
    algorithm, _, expected = noted.partition("=")
    value, size = hashlib.new(algorithm), 0
    with path.open("rb") as source:
        while block := source.read(_BLOCK):
            value.update(block)
            size += len(block)
            progress(len(block))
    return size if base64.urlsafe_b64encode(value.digest()).rstrip(b"=").decode() == expected else None


def has_python(environment: Path) -> bool:
    """Whether the environment itself is there: its settings and its Python, on the Python running now."""
    from clipen.own_python import built_here

    return not environment.is_symlink() and built_here(environment) and venv_python(environment).is_file()
