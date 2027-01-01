"""What Clipen writes to read again later is there whole or not at all. When a disk fills up, a file that is written in its place
stays behind empty or cut off, and from then on it passes for the real one: whatever is built on it fails, long after there is room."""

from __future__ import annotations

import errno
import os
import re
import secrets
from pathlib import Path


def write(path, data):
    """data: text or bytes. What was there before stays when this cannot be written."""
    path = Path(path)
    part = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    try:
        with open(part, "wb") as out:
            out.write(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def there(path):
    """Whether something Clipen wrote is there: an empty file is what an earlier Clipen left when its disk was full."""
    try:
        return os.stat(path).st_size > 0
    except OSError:
        return False


def taken_out(files, said=b""):
    """The pictures a program took out of something, unless there was no room for all of them: such a program goes on and leaves empty
    files. said: what it said was wrong."""
    files = list(files)
    if b"No space left on device" in said or b"quota exceeded" in said or any(not there(one) for one in files):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    return files


_PROJECT = re.compile(r"prj_[0-9a-f]{32}")


def folder(path, mode=0o777):
    """A folder to write in, made with those above it. The folder of a project itself is never made: when the disk it is on is away, or
    somebody moved it, another one in its place would pass for the project, and stand in the way of the real one coming back."""
    path = Path(path)
    above = [path, *path.parents]
    project = next((n for n, one in enumerate(above) if _PROJECT.fullmatch(one.name)), None)
    if project is None:
        path.mkdir(mode=mode, parents=True, exist_ok=True)
        return path
    os.stat(above[project])
    for one in reversed(above[1:project]):
        one.mkdir(exist_ok=True)
    if project:
        path.mkdir(mode=mode, exist_ok=True)
    return path
