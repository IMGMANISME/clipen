"""Programs come from where the computer keeps them, never from the folder Clipen was started in.

Started from a terminal, that folder is the one with the footage, and anybody may have put a file there. Windows looks in it first
for a program that is only named (`ffmpeg`), and so does every system where the PATH has an entry that is no whole path. So each
program is found here before it is started, by the whole paths of the PATH alone, whichever part of Clipen starts it and whenever
that was written. (Python's own `-m` looks there for modules too: own_python.py seals that.)"""

from __future__ import annotations

import errno
import os
import re
import subprocess

WINDOWS = os.name == "nt"
# Windows' own word for it; what Python looks for (shutil.which) and what a program of ours starts in turn go by it too.
_NOT_HERE = "NoDefaultCurrentDirectoryInExePath"


def whole_paths(path: str) -> str:
    """That PATH without the entries that mean whichever folder one is in."""
    return os.pathsep.join(entry for entry in path.split(os.pathsep) if os.path.isabs(entry.strip('"')))


def located(command):
    """The command with the whole path of a program that is only named, as Windows starts it: an .exe unless it says otherwise."""
    if not isinstance(command, (list, tuple)) or not command or not isinstance(command[0], (str, os.PathLike)):
        return command
    name = os.fspath(command[0])
    if not isinstance(name, str) or not name or re.search(r"[\\/:]", name):
        return command
    file = name if os.path.splitext(name)[1] else f"{name}.exe"
    for folder in whole_paths(os.environ.get("PATH", "")).split(os.pathsep):
        if folder and os.path.isfile(found := os.path.join(folder.strip('"'), file)):
            return [found, *command[1:]]
    raise FileNotFoundError(errno.ENOENT, "no such program on the PATH", name)


def _finding(popen):
    class Popen(popen):
        def __init__(self, args, *others, **options):
            named = options.get("executable") or options.get("shell") or len(others) > 1
            super().__init__(args if named else located(args), *others, **options)

    return Popen


def settle() -> None:
    """Once, before anything else of Clipen runs (clipen/__init__.py)."""
    path = os.environ.get("PATH")
    if path and (whole := whole_paths(path)) and whole != path:
        os.environ["PATH"] = whole
    if WINDOWS:
        os.environ[_NOT_HERE] = "1"
        if subprocess.Popen.__module__ != __name__:
            subprocess.Popen = _finding(subprocess.Popen)
