"""Downloads that survive a bad connection. Standard library only: the installer uses it before Clipen's
dependencies exist.

Everything Clipen downloads by itself is pinned by size and SHA-256. What has arrived is kept beside its final
place as <name>.part, so a dropped connection, or closing Clipen, costs only the part still missing."""

from __future__ import annotations

import hashlib
import http.client
import os
import time
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# How long to wait before each new try while nothing arrives: about four minutes in all, long enough for a
# router to restart. Anything that arrives starts the count again.
WAITS = (2, 5, 10, 20, 30, 30, 45, 45, 60)
_BLOCK = 1024 * 1024
# What pip, Playwright and Python print when the internet, rather than the download, is the trouble.
_OFFLINE = (
    "newconnectionerror",
    "connectionerror",
    "connection aborted",
    "connection broken",
    "connection refused",
    "connection reset",
    "connection timed out",
    "connecttimeouterror",
    "readtimeouterror",
    "read timed out",
    "incompleteread",
    "incomplete-download",
    "failed to establish a new connection",
    "name resolution",
    "name or service not known",
    "nodename nor servname",
    "getaddrinfo",
    "cannot connect to proxy",
    "proxyerror",
    "network is unreachable",
    "remote end closed connection",
    "socket hang up",
    "enotfound",
    "eai_again",
    "econnreset",
    "econnrefused",
    "etimedout",
    "enetunreach",
)
_FULL = ("no space left on device", "not enough space on the disk", "enospc")


class FetchError(RuntimeError):
    """`kind`: offline, server (it answered, but not with the file), invalid (not the pinned file), disk (full or
    not writable) or cancelled."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def trouble(text: str) -> str | None:
    """What a program that downloads for itself blames in its output: "offline", "disk" or None."""
    lowered = text.lower()
    if any(marker in lowered for marker in _FULL):
        return "disk"
    return "offline" if any(marker in lowered for marker in _OFFLINE) else None


def digest_of(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(_BLOCK):
            value.update(block)
    return value.hexdigest()


def pause(seconds: float, cancelled: Callable[[], bool]) -> None:
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        if cancelled():
            raise FetchError("cancelled")
        time.sleep(min(0.2, left))


def patiently(
    work: Callable[[], None],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    waiting: Callable[[bool], None] = lambda waits: None,
    waits: tuple[float, ...] = WAITS,
) -> None:
    """Run something that downloads for itself and can be run again, until it is done or stays offline too long."""
    for wait in (*waits, None):
        try:
            return work()
        except FetchError as error:
            if error.kind != "offline" or wait is None:
                raise
        waiting(True)
        pause(wait, cancelled)
        waiting(False)


def fetch(
    url: str,
    destination: Path,
    size: int,
    sha256: str,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int], None] = lambda done: None,
    waiting: Callable[[bool], None] = lambda waits: None,
    open_url: Callable | None = None,
    waits: tuple[float, ...] = WAITS,
) -> None:
    """Download one pinned file, going on from what an earlier try left. Only the checked file gets its own name."""
    part = destination.with_name(destination.name + ".part")
    failures, again, furthest = 0, False, 0
    while True:
        try:
            have = part.stat().st_size if part.is_file() else 0
            if have > size:
                part.unlink()
                have = 0
            if have < size:
                _receive(url, part, have, size, cancelled, progress, open_url or urlopen)
            if digest_of(part) == sha256:
                os.replace(part, destination)
                return
            # Every byte is there, but not the right ones: once more from the start, in case it broke on the way.
            part.unlink()
            if again:
                raise FetchError("invalid")
            again = True
        except _Interrupted as error:
            # Only getting further than ever before counts as going on: a server may start over each time.
            reached = part.stat().st_size if part.is_file() else 0
            failures = 0 if reached > furthest else failures + 1
            furthest = max(furthest, reached)
            if failures > len(waits):
                raise FetchError("offline", str(error)) from error
            waiting(True)
            pause(waits[max(0, failures - 1)] if waits else 0, cancelled)
            waiting(False)
        except OSError as error:
            raise FetchError("disk", str(error)) from error


class _Interrupted(Exception):
    pass


def _receive(url, part, have, size, cancelled, progress, open_url) -> None:
    """Append what is missing. Trouble on the network is _Interrupted; trouble on the disk stays an OSError."""
    headers = {"User-Agent": "Clipen", **({"Range": f"bytes={have}-"} if have else {})}
    try:
        response = open_url(Request(url, headers=headers), timeout=30)
    except HTTPError as error:
        if error.code == 416:  # What is left of an earlier try is not a start of this file.
            part.unlink(missing_ok=True)
            raise _Interrupted("the server refused to go on") from error
        if error.code in (408, 429) or error.code >= 500:
            raise _Interrupted(f"HTTP {error.code}") from error
        raise FetchError("server", f"HTTP {error.code}: {url}") from error
    except (URLError, OSError, http.client.HTTPException) as error:
        raise _Interrupted(str(error)) from error
    with response:
        # A server that ignores the range sends the whole file again.
        whole = getattr(response, "status", 200) != 206
        with part.open("wb" if whole else "ab") as output:
            done = 0 if whole else have
            progress(done)
            while True:
                if cancelled():
                    raise FetchError("cancelled")
                try:
                    block = response.read(_BLOCK)
                except (OSError, http.client.HTTPException) as error:
                    kept = getattr(error, "partial", b"")
                    if kept and done + len(kept) <= size:
                        output.write(kept)
                    raise _Interrupted(str(error)) from error
                if not block:
                    break
                done += len(block)
                if done > size:
                    raise FetchError("invalid", "the download is larger than expected")
                output.write(block)
                progress(done)
            output.flush()
            os.fsync(output.fileno())
    if done < size:
        raise _Interrupted("the connection closed early")
