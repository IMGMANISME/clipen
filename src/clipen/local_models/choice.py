"""Which model of each job this computer uses, which one it can go back to, and what is cleared away.

Kept in active.json beside the models of a job. A computer that never changed models has none, and uses the newest it
has. Standard library only."""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from .catalog import JOBS, Release, catalog, newest, releases

# How long the model before is kept after a change, so going back takes no download. After that it is cleared away;
# going back is still possible, by downloading it again.
KEEP_DAYS = 14
# The person went back from it, so it is not offered again by itself.
WENT_BACK = "went_back"


def folder(data_root: Path, job: str) -> Path:
    return Path(data_root) / JOBS[job].folder


def root(data_root: Path, release: Release) -> Path:
    return folder(data_root, release.job) / release.release_id


def _state_file(data_root: Path, job: str) -> Path:
    return folder(data_root, job) / "active.json"


def _read(data_root: Path, job: str) -> dict:
    path = _state_file(data_root, job)
    try:
        if path.is_symlink() or path.stat().st_size > 64 * 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        targets = value["targets"]
        return targets if isinstance(targets, dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def changed(data_root: Path, job: str) -> bool:
    """Whether a model of this job was ever changed here."""
    return _state_file(data_root, job).is_file()


def state(data_root: Path, job: str, target: str) -> dict:
    """{active, previous, switched_at, refused: {id: why}} as last written; {} when nothing was ever changed."""
    value = _read(data_root, job).get(target)
    return value if isinstance(value, dict) else {}


def _write(data_root: Path, job: str, target: str, value: dict) -> None:
    path = _state_file(data_root, job)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    text = json.dumps({"schema": 1, "targets": {**_read(data_root, job), target: value}}, indent=2) + "\n"
    staging = path.with_name(f".active-{os.getpid()}.json")
    with staging.open("w", encoding="utf-8") as output:
        output.write(text)
        output.flush()
        os.fsync(output.fileno())
    os.replace(staging, path)


def _refused(value: dict) -> dict:
    refused = value.get("refused")
    return refused if isinstance(refused, dict) else {}


def there(data_root: Path, release: Release) -> bool:
    """Whether this release is on the disk, whole or with an install to go on with."""
    place = root(data_root, release)
    return any(
        path.is_dir() and not path.is_symlink() for path in (place, place.with_name(f".partial-{release.release_id}"))
    )


def active(data_root: Path, job: str, target: str) -> Release | None:
    """The model this computer uses for the job, or is to set up when it has none: never a newer one just because the
    list has it."""
    known = releases(job, target)
    value = state(data_root, job, target)
    chosen = next((r for r in known if r.release_id == value.get("active")), None)
    if chosen is not None and there(data_root, chosen):
        return chosen
    for release in reversed(known):
        place = root(data_root, release)
        if place.is_dir() and not place.is_symlink():
            return release
    for release in reversed(known):
        if there(data_root, release):
            return release
    # Nothing here yet: the newest, unless it was tried on this computer and did not do.
    fit = [r for r in known if r.release_id not in _refused(value)]
    return fit[-1] if fit else newest(job, target)


def _position(release: Release) -> int:
    return [r.release_id for r in releases(release.job, release.target)].index(release.release_id)


def newer(one: Release, other: Release) -> bool:
    """Whether `one` comes after `other` in the list."""
    return _position(one) > _position(other)


def offered(data_root: Path, job: str, target: str) -> Release | None:
    """A newer model than the one in use, not yet refused here; None when there is none, or nothing is set up yet."""
    now = active(data_root, job, target)
    if now is None or not there(data_root, now):
        return None
    refused = _refused(state(data_root, job, target))
    newer = [r for r in releases(job, target)[_position(now) + 1 :] if r.pinned and r.release_id not in refused]
    return newer[-1] if newer else None


def previous(data_root: Path, job: str, target: str) -> Release | None:
    """The model to go back to: the one used before, whether or not it is still on the disk."""
    now = active(data_root, job, target)
    before = state(data_root, job, target).get("previous")
    return next((r for r in releases(job, target) if r.release_id == before and r != now), None)


def hold(data_root: Path, now: Release) -> None:
    """Write down that `now` is in use before anything newer is put beside it, so a try that is cut short can never
    be taken for a change."""
    value = state(data_root, now.job, now.target)
    if value.get("active") != now.release_id:
        _write(data_root, now.job, now.target, {**value, "active": now.release_id})


def switch(data_root: Path, now: Release, new: Release, *, went_back: bool = False) -> None:
    """Use `new` from here on and keep `now` to go back to."""
    refused = {
        key: why for key, why in _refused(state(data_root, now.job, now.target)).items() if key != new.release_id
    }
    if went_back:
        refused[now.release_id] = WENT_BACK
    _write(
        data_root,
        now.job,
        now.target,
        {
            "active": new.release_id,
            "previous": now.release_id,
            "switched_at": int(time.time()),
            "refused": refused,
        },
    )


def refuse(data_root: Path, now: Release, new: Release, why: str) -> None:
    """`new` did not do here: `now` stays, and `new` is not offered again until the list has a newer one."""
    value = state(data_root, now.job, now.target)
    _write(
        data_root,
        now.job,
        now.target,
        {**value, "active": now.release_id, "refused": {**_refused(value), new.release_id: why[:200]}},
    )


def _drop(path: Path) -> bool:
    if path.is_symlink() or not path.is_dir():
        return False
    shutil.rmtree(path)
    return True


def forget(data_root: Path, release: Release) -> None:
    """Take one release's files off the disk, finished or not."""
    place = root(data_root, release)
    _drop(place)
    _drop(place.with_name(f".partial-{release.release_id}"))


def tidy(data_root: Path, job: str, target: str, *, now: float | None = None, keep_previous: bool = True) -> list[str]:
    """Clear away what this computer no longer needs, so upgrades never pile up: every listed model of the job other
    than the one in use and, for KEEP_DAYS, the one before it. Does nothing where no model was ever changed."""
    value = state(data_root, job, target)
    using = active(data_root, job, target)
    if using is None or value.get("active") != using.release_id or "switched_at" not in value:
        return []
    age = (time.time() if now is None else now) - value["switched_at"]
    kept = {using.release_id}
    if keep_previous and age < KEEP_DAYS * 86400:
        kept.add(value.get("previous"))
    if (newer := offered(data_root, job, target)) is not None:
        kept.add(newer.release_id)  # Being fetched, or fetched and not compared yet.
    gone = []
    for release in releases(job, target):
        if release.release_id not in kept and there(data_root, release):
            forget(data_root, release)
            gone.append(release.release_id)
    for name in catalog().retired.get(job, ()):
        if _drop(folder(data_root, job) / name):
            gone.append(name)
    return gone
