"""Whether a newer Clipen is out, and what each version changed, as clipen.app tells it.

Only two public files are read: npm's latest version of the package, and the release notes the
Clipen website publishes. Nothing about the person, their projects or their footage is sent."""

from __future__ import annotations

import json
import re
import threading
import time
from urllib.request import Request, urlopen

from clipen import __version__

NOTES_URL = "https://clipen.app/whats-new.json"
SITE = "https://clipen.app/"
_KEEP_SECONDS = 6 * 60 * 60
_RETRY_SECONDS = 10 * 60  # after an answer that could not be read, e.g. while offline
_lock = threading.Lock()
_cached: tuple[float, dict] | None = None


def _read(url: str) -> object:
    with urlopen(Request(url, headers={"User-Agent": f"Clipen/{__version__}"}), timeout=8) as response:
        return json.load(response)


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version.split("-")[0]))


def _pair(value: object) -> dict | None:
    """A {zh, en} pair of plain text, or None when the notes do not hold one."""
    if not isinstance(value, dict) or not all(isinstance(value.get(k), str) for k in ("zh", "en")):
        return None
    return {"zh": value["zh"][:600], "en": value["en"][:600]}


def _release(entry: object) -> dict | None:
    """One version's notes, kept only as text and pictures from clipen.app itself."""
    if not isinstance(entry, dict) or not isinstance(entry.get("version"), str):
        return None
    summary = _pair(entry.get("summary"))
    changes = entry.get("changes")
    if summary is None or not isinstance(changes, dict):
        return None
    lists = {k: [c[:400] for c in changes.get(k, []) if isinstance(c, str)][:20] for k in ("zh", "en")}
    media = []
    for item in entry.get("media") or []:
        if not isinstance(item, dict):
            continue
        src, poster = item.get("src"), item.get("poster")
        if not isinstance(src, str) or not src.startswith(SITE):
            continue
        media.append(
            {
                "src": src,
                "poster": poster if isinstance(poster, str) and poster.startswith(SITE) else None,
                "alt": _pair(item.get("alt")) or {"zh": "", "en": ""},
                "caption": _pair(item.get("caption")),
            }
        )
    url = entry.get("url")
    return {
        "version": entry["version"],
        "published_at": entry.get("published_at") if isinstance(entry.get("published_at"), str) else None,
        "summary": summary,
        "changes": lists,
        "media": media[:4],
        "url": url if isinstance(url, str) and url.startswith(SITE) else SITE + "updates",
    }


def _check() -> dict:
    from clipen.bootstrap import _latest_version

    try:
        latest = _latest_version()
    except Exception:  # Offline or npm unreachable: say nothing rather than guess.
        latest = None
    notes = {}
    try:
        for entry in (_read(NOTES_URL) or {}).get("releases", []):
            release = _release(entry)
            if release is not None:
                notes[release["version"]] = release
    except Exception:  # The reminder still works without the notes.
        notes = {}
    newer = latest is not None and _key(latest) > _key(__version__)
    return {
        "current": __version__,
        "latest": latest,
        "update_available": newer,
        "notes": {v: notes[v] for v in {__version__, latest} if v in notes},
    }


def update_status() -> dict:
    """What the workbench shows about versions; checked at most every few hours."""
    global _cached
    with _lock:
        if _cached is not None and time.monotonic() < _cached[0]:
            return _cached[1]
    result = _check()
    with _lock:
        keep = _KEEP_SECONDS if result["latest"] is not None else _RETRY_SECONDS
        _cached = (time.monotonic() + keep, result)
    return result
