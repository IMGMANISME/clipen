"""The sound files of a project's footage: what each of them seems to be, and what the person says it is.

What it seems to be is told from its sound alone and is a word to whoever makes the film, never a rule: music may be laid down as
a sound that happens and a voice as music. What the person says goes before it."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

KINDS = ("music", "voice", "effect")
_VERSION = 1
_READ = 60  # So many seconds of a file are enough to know it by.


def of(path, seconds=None):
    """{"seems", "loudest": the second it is loudest at, "level": how loud its loud parts are, in dB below full}"""
    import numpy as np

    from clipen.onefilm import voices

    sound = voices.samples(path, 0, _READ)
    rows = voices.measured(np.concatenate([sound, np.zeros(2048, np.float32)])) if len(sound) else np.zeros((0, 2))
    if not len(rows):
        return {"seems": "effect", "loudest": 0.0, "level": None}
    power = np.array([float((sound[k : k + voices.STEP] ** 2).mean()) for k in range(0, len(sound), voices.STEP)]) + 1e-10
    decibels = 10 * np.log10(power)
    rows = rows[: len(decibels)]
    told = {"loudest": round(float(np.argmax(power)) * voices.STEP / voices.RATE, 2), "level": round(float(np.percentile(decibels, 95)))}
    long = seconds if seconds is not None else len(sound) / voices.RATE
    return {"seems": "voice" if _spoken(rows, decibels) else "effect" if long < 10 or _murmurs(rows, decibels) else "music", **told}


def _spoken(rows, decibels):
    """Whether it sounds like one person speaking: the tone of a voice that comes and goes several times a second, as loud and as low
    as syllables are, with quiet between the lines. Songs are hardly ever quiet, and what knocks or rushes has no such tone."""
    import numpy as np

    top = np.percentile(decibels, 95)
    heard = decibels > top - 22
    if heard.sum() < 16 or top < -60:
        return False
    first, last = np.flatnonzero(heard)[[0, -1]]
    inside, seconds = heard[first : last + 1], (last + 1 - first) * 0.05
    voiced = rows[first : last + 1, 1][inside] > 0.45
    moves = np.abs(np.diff(decibels[first : last + 1][inside])).mean()
    turns = np.count_nonzero(np.diff(voiced.astype(int))) / seconds
    # A short one has no lines to tell by, and birds and drums come near: it has to go up and down the more.
    short = seconds < 5
    return bool(voiced.mean() > 0.35 and moves > (5 if short else 2.2) and turns > 1.5 and (short or 1 - inside.mean() > 0.015))


def _murmurs(rows, decibels):
    """Rain, a street, a room: no tone, and as loud from beginning to end."""
    import numpy as np

    return bool((rows[:, 1] > 0.45).mean() < 0.12 and np.std(decibels) < 3.5)


def _file(projects, project_id):
    return projects.root / project_id / "sounds.json"


def _read(projects, project_id):
    path = _file(projects, project_id)
    try:
        said = json.loads(path.read_text(encoding="utf-8")) if not path.is_symlink() else {}
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def told(projects, project_id, files, longest=3.0):
    """{version: {"is", "seems", "by_hand", "loudest", "level"}}. files: {version: (its path, its seconds)}. What was measured is kept.
    What cannot be measured in this time is told from its length alone and measured the next time: nobody waits for it."""
    kept, until = _read(projects, project_id), time.monotonic() + longest
    todo = [v for v in files if (kept.get(v) or {}).get("version") != _VERSION]

    def one(version):
        if time.monotonic() > until:
            return None
        path, seconds = files[version]
        try:
            return {**of(path, seconds), "version": _VERSION}
        except Exception as error:  # noqa: BLE001 - it is listed all the same
            from clipen import errorlog

            errorlog.note("what a sound file seems to be", error)
            return None

    if todo:
        with ThreadPoolExecutor(3) as pool:
            new = {v: m for v, m in zip(todo, pool.map(one, todo)) if m}
        if new:
            _keep(projects, project_id, new)
            kept = _read(projects, project_id)
    out = {}
    for version, (_, seconds) in files.items():
        row = kept.get(version) or {}
        seems = row.get("seems") or ("effect" if seconds is not None and seconds < 10 else "music")
        out[version] = {"is": row.get("is") or seems, "seems": seems, "by_hand": bool(row.get("is")), "loudest": row.get("loudest"), "level": row.get("level")}
    return out


def _keep(projects, project_id, new):
    from .production_media import atomic_json

    kept = _read(projects, project_id)
    atomic_json(_file(projects, project_id), {**kept, **{v: {**(kept.get(v) or {}), **row} for v, row in new.items()}})


def say(projects, project_id, version_id, kind):
    """What the person says a file is; None: what it seems to be, again."""
    _keep(projects, project_id, {version_id: {"is": kind if kind in KINDS else None}})
