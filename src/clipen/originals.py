"""The person's own footage is only ever read.

Every write, rename, removal, link and change of permissions or dates that Clipen's Python does passes here first, whichever part
of Clipen asks for it and whenever it was written: Python tells of each of them before it happens (sys.addaudithook), and one that
would touch a file that is already in a footage folder is refused there. New files may be put beside the footage (finished films go to
「Clipen 匯出」), and what Clipen itself put there it may take away again. FFmpeg, which Clipen starts, is refused an original as its
output the same way.

Windows has ways of its own, each told of by another name: it copies by itself (shutil.copy2, and so copytree and a move to another
disk), opens files without Python's open, and starts a program with one line in place of a list of words."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
from pathlib import Path

# The last is Windows': what is opened so goes when it is closed.
_WRITES = os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_APPEND | os.O_CREAT | getattr(os, "O_TEMPORARY", 0)
# What Windows is asked to open a file for that changes it (to write, to add, to change what is told of it, to remove), by which it
# begins anew, and that it goes when it is closed.
_WINDOWS_WRITES, _WINDOWS_ANEW, _WINDOWS_GOES = 0x40000000 | 0x10000000 | 0x10000 | 0x2 | 0x4 | 0x10 | 0x100, (2, 5), 0x04000000
# Programs that change the files they are given.
_CHANGERS = frozenset(("rm", "mv", "cp", "ln", "dd", "tee", "truncate", "ditto", "rsync", "xattr", "chmod", "chown", "chflags", "touch", "cmd", "xcopy", "robocopy", "attrib", "icacls", "powershell", "pwsh"))
_SLASHES = re.compile(r"\\*")
# What a stopped export left of its own beside a finished film.
_LEFT = re.compile(r"\.(clipen-[0-9a-f]{12}|.+\.mp4\.part)")
_guard = threading.Lock()
_kept: dict[tuple[int, int], str] = {}  # {(disk, number) of a footage folder or file: where it is}
_own: dict[tuple[int, int], str] = {}  # The same of the folders Clipen keeps its own things in.
_made: set[str] = set()  # What Clipen itself put into a footage folder since it was started.
_seen: dict[str, tuple[int, int]] = {}  # {a folder that was named: (its disk, its number)}
_installed = False
_inside = threading.local()


class OriginalKept(PermissionError):
    """Clipen was about to touch the person's own footage."""


def protect(*places) -> None:
    """These folders or files are the person's: nothing that is in them now is changed, and nothing takes its place."""
    global _installed
    for place in places:
        name = str(place)
        try:
            info = os.stat(name)  # Each time: a disk that was away and came back is another number.
        except (OSError, ValueError):
            continue  # Its disk is not there: it is asked again when it is.
        if _seen.get(name) == (info.st_dev, info.st_ino):
            continue
        with _guard:
            _seen[name] = (info.st_dev, info.st_ino)
            _kept[(info.st_dev, info.st_ino)] = os.path.realpath(name)
            if not _installed:
                _installed = True
                for own in (tempfile.gettempdir(), sys.prefix, *(Path.home() / one for one in (".clipen", ".cache", ".local", "Library", "AppData"))):
                    _keep_own(own)
                sys.addaudithook(_asked)


def own(*places) -> None:
    """Folders Clipen keeps its own things in, though a footage folder may be around them (a whole home folder)."""
    with _guard:
        for place in places:
            _keep_own(place)


def places():
    """(footage folders and files, Clipen's own folders), each by its real name, as far as they are there now."""
    return tuple([path for key in list(known) if (path := _still(known, key))] for known in (_kept, _own))


def _keep_own(place):
    try:
        info = os.stat(place)
        _own[(info.st_dev, info.st_ino)] = os.path.realpath(place)
    except (OSError, ValueError):
        pass


def _still(known, key):
    """Where a folder is, if it still is the one that was meant: numbers are given out again once a folder is gone."""
    if (path := known.get(key)) is None:
        return None
    try:
        info = os.stat(path)
    except OSError:
        info = None
    if info is None or (info.st_dev, info.st_ino) != key:
        known.pop(key, None)
        return None
    return path


def original(path, follow=True) -> bool:
    """Whether there is something at a path now that is the person's own. follow: what a link stands for, rather than the link."""
    path = os.path.abspath(path)
    path = os.path.realpath(path) if follow else os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if path in _made or _LEFT.fullmatch(os.path.basename(path)):
        return False
    while True:
        key = (info.st_dev, info.st_ino)
        if _still(_kept, key):
            return True
        if _still(_own, key):
            return False
        if (up := os.path.dirname(path)) == path:
            return False
        path = up
        try:
            info = os.stat(path)
        except OSError:
            return False


def _around(folder) -> bool:
    """Whether a folder that is to go or to move has footage somewhere in it."""
    folder = os.path.realpath(folder)
    return any(_still(_kept, key) and (path == folder or path.startswith(folder + os.sep)) for key, path in list(_kept.items()))


def _named(path, folder=None):
    """A path as Python tells it: a name, a number of an open file, or a name in a folder that is open."""
    if isinstance(path, int):
        return _open_as(path)
    path = os.fsdecode(path)
    if isinstance(folder, int) and folder >= 0 and not os.path.isabs(path):
        within = _open_as(folder)
        return None if within is None else os.path.join(within, path)
    return path


def _open_as(number):
    try:
        if sys.platform == "darwin":
            import fcntl

            return os.fsdecode(fcntl.fcntl(number, 50, bytes(1024)).split(b"\0", 1)[0])  # F_GETPATH
        return os.readlink(f"/proc/self/fd/{number}")
    except (OSError, ImportError, ValueError):
        return None


def _by_clipen() -> bool:
    frame = sys._getframe(3)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if name.startswith("clipen.") and name not in (__name__, "clipen.in_use"):
            return True
        frame = frame.f_back
    return False


def _refuse(what, path):
    if _by_clipen():
        raise OriginalKept(f"Clipen only reads the footage: {what} was refused for {path}")


def _change(what, path, folder=None, follow=True):
    if (name := _named(path, folder)) is not None and original(name, follow):
        _refuse(what, name)


def _put(path, folder=None):
    if (name := _named(path, folder)) is not None:
        name = os.path.realpath(os.path.abspath(name))
        if not os.path.lexists(name) and original(os.path.dirname(name)) and _by_clipen():
            _made.add(name)


def _asked(event, args):
    if event not in _EVENTS or getattr(_inside, "busy", False):
        return
    _inside.busy = True
    try:
        _EVENTS[event](*args)
    finally:
        _inside.busy = False


def _open(path, mode=None, flags=0, *_):
    if isinstance(path, int) or not isinstance(flags, int) or not flags & _WRITES:
        return
    _change("writing", path)
    _put(path)


def _rename(source, target, source_folder=-1, target_folder=-1):
    _change("renaming", source, source_folder, False)
    _change("putting another file in its place", target, target_folder, False)
    if (name := _named(source, source_folder)) is not None and os.path.isdir(name) and _around(name):
        _refuse("moving", name)
    _put(target, target_folder)


def _remove(path, folder=-1, *_):
    _change("removing", path, folder, False)


def _tree(path, folder=None, *_):
    if (name := _named(path, folder)) is not None and (_around(name) or original(name, False)):
        _refuse("removing", name)


def _link(source, target, source_folder=-1, target_folder=-1):
    # A second name of an original would let it be changed under that name.
    _change("a second name", source, source_folder)
    _put(target, target_folder)


def _copied(source, target, *_):
    _change("copying over it", target)
    _put(target)


def _opened_by_windows(path, access, share, disposition, flags, *_):
    # A pipe has no folder, and asking about it would use it up.
    if path.startswith("\\\\.\\") or not (access & _WINDOWS_WRITES or disposition in _WINDOWS_ANEW or flags & _WINDOWS_GOES):
        return
    _change("writing", path)
    _put(path)


def _words(line):
    """The words of the one line a program is started with on Windows, as the program will read them: what
    subprocess.list2cmdline() put together."""
    words, word, quoted, n = [], None, False, 0
    while n < len(line):
        slashes = _SLASHES.match(line, n).end() - n
        n += slashes
        mark = line[n : n + 1]
        if slashes:
            word = (word or "") + "\\" * (slashes // 2 if mark == '"' else slashes)
        if mark == '"':
            if slashes % 2:
                word += mark
            elif quoted and line[n + 1 : n + 2] == '"':
                word, n = word + mark, n + 1
            else:
                word, quoted = word or "", not quoted
        elif mark in (" ", "\t") and not quoted:
            if word is not None:
                words.append(word)
            word = None
        elif mark:
            word = (word or "") + mark
        n += 1
    return words if word is None else [*words, word]


def _program(program, arguments, *_):
    if isinstance(arguments, (str, bytes)):
        arguments = _words(os.fsdecode(arguments))
    if not arguments:
        return
    words = [os.fsdecode(a) if isinstance(a, (str, bytes, os.PathLike)) else str(a) for a in arguments]
    name = os.path.basename(words[0].replace("\\", "/")).lower().removesuffix(".exe")
    if name in _CHANGERS:
        for word in words[1:]:
            _change(name, word)
    if name == "ffmpeg":
        for before, word in zip(words, words[1:]):
            word = word.removeprefix("file:")
            if before != "-i" and not word.startswith("-") and (os.sep in word or "/" in word) and len(word) < 4096 and original(word):
                _refuse("writing over it with FFmpeg", word)


def _database(name, *_):
    # Clipen's own are opened all the time and are never footage.
    if isinstance(name, int) or ".sqlite3" in (name := os.fsdecode(name)) or not name or name == ":memory:":
        return
    if name.startswith("file:"):
        from urllib.parse import unquote, urlsplit

        # An address has a stroke before Windows' disk: file:///C:/films/a.db
        name = re.sub(r"^/+(?=[A-Za-z]:)", "", unquote(urlsplit(name).path))
    _change("opening it as a database", name)


_EVENTS = {
    "open": _open,
    "os.rename": _rename,
    "os.remove": _remove,
    "os.rmdir": _tree,
    "shutil.rmtree": _tree,
    "os.link": _link,
    "os.truncate": lambda path, *_: _change("cutting it short", path),
    "os.chmod": lambda path, mode, folder=-1, *_: _change("changing its permissions", path, folder),
    "os.chown": lambda path, uid, gid, folder=-1, *_: _change("changing its owner", path, folder),
    "os.utime": lambda path, times, ns, folder=-1, *_: _change("changing its dates", path, folder),
    "os.chflags": lambda path, *_: _change("changing it", path),
    "os.setxattr": lambda path, *_: _change("changing it", path),
    "os.removexattr": lambda path, *_: _change("changing it", path),
    "_winapi.CopyFile2": _copied,
    "_winapi.CreateFile": _opened_by_windows,
    "sqlite3.connect": _database,
    "subprocess.Popen": _program,
    "os.posix_spawn": _program,
    "os.exec": _program,
    "os.spawn": lambda mode, program, arguments, *_: _program(program, arguments),
    "os.system": lambda line, *_: _program(None, line),
}
