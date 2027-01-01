"""Whether a newer Clipen is out, and what each version changed, as clipen.app tells it.

Only two public files are read: npm's latest version of the package, and the release notes the
Clipen website publishes. Nothing about the person, their projects or their footage is sent."""

from __future__ import annotations

import json
import re
import threading
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener

from clipen import __version__, places
from clipen.i18n import tr

NOTES_URL = "https://clipen.app/whats-new.json"
SITE = "https://clipen.app/"
# clipen.app answers from www.clipen.app too, and may send readers there.
SITES = (SITE, "https://www.clipen.app/")
_KEEP_SECONDS = 6 * 60 * 60
_RETRY_SECONDS = 10 * 60  # after an answer that could not be read, e.g. while offline
_lock = threading.Lock()
_cached: tuple[float, dict] | None = None


class _Redirects(HTTPRedirectHandler):
    """Follows 308 as well: clipen.app moves readers to www.clipen.app with one, which Python 3.10 stops at."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if code == 308:
            code = 307
        return super().redirect_request(req, fp, code, msg, headers, newurl)

    http_error_308 = HTTPRedirectHandler.http_error_302


def _read(url: str) -> object:
    request = Request(url, headers={"User-Agent": f"Clipen/{__version__}"})
    with build_opener(_Redirects).open(request, timeout=8) as response:
        return json.load(response)


def _ours(url: object) -> bool:
    return isinstance(url, str) and url.startswith(SITES)


def _key(version: str) -> tuple[float, ...]:
    """Release order: a test version x.y.z-rc.N comes before x.y.z, so it is offered x.y.z. 1.1.90 to 1.1.115 were only
    ever trials of the desktop app and came before 1.1.13 (desktop/app/update.cjs has the same)."""
    release, _, test = version.partition("-")
    numbers = tuple(int(part) for part in re.findall(r"\d+", release))
    if numbers[:2] == (1, 1) and len(numbers) == 3 and 90 <= numbers[2] <= 115:
        return (1, 1, 13, numbers[2] - 1000)
    rc = re.findall(r"\d+", test)
    return (*numbers, (int(rc[0]) if rc else 0) if test else float("inf"))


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
        if not _ours(src):
            continue
        media.append(
            {
                "src": src,
                "poster": poster if _ours(poster) else None,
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
        "url": url if _ours(url) else SITE + "updates",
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
    # `clipen update` renews the npm install; the desktop app is renewed by installing a newer app.
    newer = latest is not None and _key(latest) > _key(__version__) and not places.desktop_app()
    return {
        "current": __version__,
        "latest": latest,
        "update_available": newer,
        "notes": {v: notes[v] for v in {__version__, latest} if v in notes},
    }


def start_update_check():
    """Asks npm for the newest version in the background; the returned call gives it when it is newer than this one.

    The call waits at most `wait` seconds and gives None when npm has not answered, so starting is never slowed down."""
    from clipen.bootstrap import _latest_version

    found: list[str] = []

    def ask() -> None:
        try:
            found.append(_latest_version())
        except Exception:  # Offline or npm unreachable: say nothing.
            pass

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()

    def newer(wait: float = 2.0) -> str | None:
        thread.join(wait)
        latest = found[0] if found else None
        return latest if latest is not None and _key(latest) > _key(__version__) else None

    return newer


def update_notice(terminal, newer=None) -> None:
    """Tells the person in the terminal when a newer Clipen is out."""
    latest = (newer or start_update_check())()
    if latest is not None:
        command = terminal.bold("clipen update")
        terminal.info(
            tr(
                f"新版 {latest} 已推出，執行 {command} 更新",
                f"Clipen {latest} is out; run {command} to update",
            )
        )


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
