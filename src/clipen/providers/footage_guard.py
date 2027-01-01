"""On a Mac the system itself keeps the AI's program from writing to the person's footage.

Claude's program is started without any tool of its own and Gemini's with each of them forbidden by name; a tool that comes with a
later version of either would be on nobody's list. So the program, and whatever it starts, runs where macOS refuses every write,
rename and removal in the footage folders (sandbox-exec, which Codex uses for its own commands: a second one around Codex would stop
those, so it is left to its own). The network and the program's own files are as they were.

Gemini's program reads files with a tool of its own, which its settings alone keep in the folder it works in (antigravity.confined).
So there the system refuses reading too: the home folder, other people's and other disks, but for the footage, Clipen's own folders,
which Clipen's tools need that this program starts, and what the program signs in with. Whether both still start and the sign-in is
still found is tried before; where not, reading stays with the program's own settings, and Clipen's log says so."""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from clipen import errorlog, originals, own_python, places

SANDBOX = "/usr/bin/sandbox-exec"
GUARDED = frozenset({"claude", "antigravity"})
_TRY = 'echo x >> "$1/footage/a"; mv "$1/footage/a" "$1/b"; rm -f "$1/footage/a"; echo x > "$1/footage/new"; echo ok > "$1/own"'


def _quoted(path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pattern(path):
    """A path as a part of a macOS rule's pattern."""
    return re.sub(r'([.^$*+?()\[\]{}|\\"])', r"\\\1", path)


def _within(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def profile(footage, own=(), home=None):
    """What macOS is told: later rules win over earlier ones. own: Clipen's folders, for footage folders that lie around them."""
    footage, home = sorted({str(f) for f in footage}), str(home or Path.home())
    rules = ["(version 1)", "(allow default)"]
    rules += [f"(deny file-write* (subpath {_quoted(f)}))" for f in footage]
    # A folder further up that is renamed takes the footage along.
    above = sorted({str(p) for f in footage for p in Path(f).parents if str(p) != "/"})
    rules += [f"(deny file-write-unlink (literal {_quoted(p)}))" for p in above]
    if any(_within(home, f) for f in footage):
        # Footage in the whole home folder: the program still keeps its sign-in and its records there.
        rules.append(f'(allow file-write* (regex #"^{_pattern(home)}/[.]"))')
        rules.append(f"(allow file-write* (subpath {_quoted(home + '/Library')}))")
    kept = sorted({str(o) for o in own if any(_within(str(o), f) and str(o) != f for f in footage)})
    rules += [f"(allow file-write* (subpath {_quoted(o)}))" for o in kept]
    # What is footage inside of those is footage all the same.
    rules += [f"(deny file-write* (subpath {_quoted(f)}))" for f in footage if any(_within(f, o) for o in (*kept, home + "/Library")) and not _within(home, f)]
    return "\n".join(rules)


def reading(allowed, refused=(), home=None):
    """What is added for a program that reads files itself: nothing that is a person's but what is allowed."""
    home = os.path.realpath(home or Path.home())
    rules = [f"(deny file-read-data (subpath {_quoted(p)}))" for p in dict.fromkeys((home, "/Users", "/Volumes"))]
    rules += [f"(allow file-read-data (subpath {_quoted(p)}))" for p in sorted({str(a) for a in allowed})]
    return "\n".join([*rules, *(f"(deny file-read-data (subpath {_quoted(p)}))" for p in refused)])


def _needed(program):
    """What Gemini's program and Clipen's tools have to read, by the real names macOS goes by."""
    from clipen.painting.drawing import painter

    home, data = Path.home(), places.data_root()
    footage, own = originals.places()
    # Clipen keeps things of its own in these, and so does everybody else.
    shared = {os.path.realpath(p) for p in (home, *home.parents, *(home / n for n in (".cache", ".local", "Library")))}
    programs = [program, *filter(None, (shutil.which("ffmpeg"), shutil.which("ffprobe")))]
    app = [p for p in Path((painter() or ["/"])[0]).parents if p.suffix == ".app"][-1:]
    wanted = [
        *(p for p in own if p not in shared),
        *app,
        *(data, places.browser_cache(home), Path(__file__).parents[3], sys.prefix, sys.base_prefix),
        *(Path(os.path.realpath(p)).parent for p in programs),
        *(home / n for n in (".gemini", "Library/Keychains", "Library/Fonts")),
    ]
    # A footage folder is allowed whatever it is: the person chose it.
    allowed = {*footage, *(r for p in wanted if (r := os.path.realpath(p)) not in shared)}
    # The keys to the Clipen that is open.
    return allowed, [os.path.realpath(data / "workspace-instances")]


def _told():
    footage, own = originals.places()
    return profile(footage, own) if footage else None


@functools.lru_cache(maxsize=32)
def _holds(said):
    """Whether macOS takes these very rules and keeps to them, tried on a file made for it: never on the footage."""
    with tempfile.TemporaryDirectory(prefix="clipen-guard-") as place:
        place = Path(os.path.realpath(place))
        (place / "footage").mkdir()
        (place / "footage" / "a").write_text("kept")
        rules = f"{said}\n(deny file-write* (subpath {_quoted(place / 'footage')}))"
        try:
            done = subprocess.run([SANDBOX, "-p", rules, "/bin/sh", "-c", _TRY, "sh", str(place)], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as error:
            errorlog.note("the system's guard of the footage", error)
            return False
        kept = [p.name for p in (place / "footage").iterdir()] == ["a"] and (place / "footage" / "a").read_text() == "kept"
        if kept and (place / "own").is_file():
            return True
        errorlog.note("the system's guard of the footage", RuntimeError(done.stderr.decode(errors="replace")[-300:] or f"kept: {kept}"))
        return False


_PEEK = 'cat "$1/kept/a" > "$1/seen"; ls "$1/kept" >> "$1/seen"; cat "$1/kept/open/b" > "$1/read"'


# What tells whether Gemini's program is signed in; one that does not know the first is asked for what is left of the plan.
_SIGNED_IN = (("login", "--status"), ("usage", "--json"))


def _ends(command, environment=None):
    try:
        return subprocess.run(command, env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=30).returncode
    except (OSError, subprocess.TimeoutExpired):
        return None


@functools.lru_cache(maxsize=32)
def _reads_only(said, program):
    """Whether macOS keeps to the rules on reading, and the program and Clipen's tools start under them as they do without: the program
    finds its sign-in, no model is asked."""
    from . import antigravity

    with tempfile.TemporaryDirectory(prefix="clipen-guard-") as place:
        place = Path(os.path.realpath(place))
        (place / "kept" / "open").mkdir(parents=True)
        (place / "kept" / "a").write_text("hidden")
        (place / "kept" / "open" / "b").write_text("shown")
        tried = f"(version 1)\n(allow default)\n{reading([place / 'kept' / 'open'], home=place / 'kept')}"
        _ends([SANDBOX, "-p", tried, "/bin/sh", "-c", _PEEK, "sh", str(place)])
        read = [(place / n).read_text() if (place / n).is_file() else None for n in ("seen", "read")]
    under, environment = (SANDBOX, "-p", said), antigravity.antigravity_environment()
    why = None
    if read[1] != "shown" or read[0] is None or {"hidden", "a"} & set(read[0].split()):
        why = "macOS did not keep to them"
    elif _ends([*under, sys.executable, "-c", "import clipen.onefilm.server"], {**own_python.sealed_environment(environment), "PYTHONPATH": str(Path(__file__).parents[2])}) != 0:
        why = "Clipen's own tools did not start"
    elif _ends([*under, program, "--version"], environment) != 0:
        why = "the program did not start"
    elif (asks := next((one for one in _SIGNED_IN if _ends([program, *one], environment) == 0), None)) and _ends([*under, program, *asks], environment) != 0:
        why = "the program did not find its sign-in"
    if why:
        errorlog.note("the system's guard of the person's files", RuntimeError(why))
    return why is None


def holds(provider_id):
    """True: the system keeps this AI from the footage. False: it should and does not, which the person is told. None: there is no such guard
    for it here (another system, or an AI that brings its own)."""
    if sys.platform != "darwin" or provider_id not in GUARDED or (said := _told()) is None:
        return None
    return _holds(said)


def around(provider_id, command):
    """The command of an AI's program, kept from the footage where the system can do that."""
    said = _told() if holds(provider_id) else None
    if sys.platform == "darwin" and provider_id == "antigravity":
        whole = "\n".join([said or "(version 1)\n(allow default)", reading(*_needed(command[0]))])
        said = whole if _reads_only(whole, command[0]) else said
    return (SANDBOX, "-p", said, *command) if said else tuple(command)
