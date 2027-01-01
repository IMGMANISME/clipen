"""All that a record of usage data may hold, and nothing else: numbers, yes or no, days, random codes, and words out of the lists here.
Whatever does not fit its place is left out, and a word nobody listed is only said to be something else. So nothing a person wrote, named,
filmed or said can come along, with a later change of Clipen either.

relay/RECORDS.md names every one of them and says what it is, and the page that asks (apps/web/src/UsageData.tsx) says it in short;
tests/python/test_usage_told.py holds the three against each other."""

from __future__ import annotations

import builtins
import platform
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from clipen import __version__, places
from clipen.editing.film_elements import KINDS as BY_HAND
from clipen.onefilm.table import NAMES as TOOLS
from clipen.post.engine import OPENS
from clipen.post.ways import WHY
from clipen.providers.model_selection import EFFORTS

SCHEMA = 1
KINDS = ("opened", "round_started", "film_round", "feature_day", "hand_changes", "exported", "error")
AIS = ("codex", "claude", "antigravity")
STAGES = ("queued", "opening", "ai_starting", "looking", "writing", "thinking", "handing_over", "making", "saving")
ENDED = ("finished", "stopped", "closed", "usage_limit", "login_lost", "ai_disconnected", "failed", "lost")
FEATURES = (
    "note", "edit_text", "move_item", "undo", "history", "template", "own_skill", "style_export", "find_music", "own_music", "resume",
    "auto_resume", "export_4k", "light_mode", "clean_space", "report",
)  # fmt: skip
# Where in a film's document a refused call was wrong: its tags, what a shot says of its camera and look, or what was asked for outside it.
PARTS = ("film", "shot", "camera", "look", "layer", "over", "join", "mark", "music", "sound", "captions", "say", "style", "script", "document", "request")
KIT = ("mark", "layer", "over", "join", "music", "sound", "captions", "camera", "look", "speed")


# --- What fits a place ------------------------------------------------------------------------------------------------


def _number(most, places=0):
    def fits(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
            return None
        kept = min(most, max(0, round(value, places)))
        return int(kept) if kept == int(kept) else kept

    return fits


def _at_most(steps):
    """The highest of the steps a number reaches."""
    number = _number(10**9)
    return lambda value: None if number(value) is None else max((s for s in steps if s <= value), default=0)


def _nearest(steps):
    number = _number(10**6)
    return lambda value: None if not number(value) else min(steps, key=lambda s: abs(s - value))


def _flag(value):
    return value if isinstance(value, bool) else None


def _one_of(*words):
    return lambda value: None if value is None or value == "" else value if isinstance(value, str) and value in words else "other"


def _side(value):
    return value if value in (720, 1080, 2160) and not isinstance(value, bool) else None


def _matches(pattern):
    fits = re.compile(pattern)
    return lambda value: value if isinstance(value, str) and fits.fullmatch(value) else None


def _record(shape):
    def fits(value):
        if not isinstance(value, dict):
            return None
        kept = {name: found for name, check in shape.items() if (found := check(value.get(name))) is not None}
        return kept or None

    return fits


def _each(words, inside=_number(99_999)):
    """{one of the words: what is kept of it}; what is under other words is added up under other, where it is a number."""
    named = _one_of(*words)

    def fits(value):
        if not isinstance(value, dict):
            return None
        kept = {}
        for key, one in value.items():
            word, one = named(key), inside(one)
            if word and one is not None and (word not in kept or isinstance(one, int)):
                kept[word] = kept[word] + one if word in kept else one
        return kept or None

    return fits


def _mistakes(value):
    """[[tool, where in the film's document, what was wrong, how often]]"""
    kept = {}
    for one in value if isinstance(value, (list, tuple)) else ():
        if isinstance(one, (list, tuple)) and len(one) == 4 and (times := _number(99_999)(one[3])):
            key = _one_of(*TOOLS)(one[0]), _one_of(*PARTS)(one[1]), _one_of(*WHY)(one[2])
            if all(key):
                kept[key] = kept.get(key, 0) + times
    return [[*key, times] for key, times in sorted(kept.items(), key=lambda row: -row[1])[:40]] or None


@lru_cache(maxsize=1)
def _codes() -> frozenset[str]:
    """The error codes in Clipen's own program."""
    found = set()
    for path in Path(__file__).parent.rglob("*.py"):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        found.update(re.findall(r"""(?:Error\(\s*|error_code["']?\s*[:=]\s*|\bcode\s*[:=]\s*)["']([a-z][a-z0-9_]{2,59})["']""", text))
    return frozenset(found)


def _code(value):
    return None if value is None or value == "" else value if isinstance(value, str) and value in _codes() else "other"


# Errors of what Clipen is built with; Python's own are known by themselves and Clipen's stand in its program.
_OF_OTHERS = frozenset(
    """JSONDecodeError OperationalError IntegrityError DatabaseError InterfaceError ProgrammingError CalledProcessError TimeoutExpired HTTPException
    RemoteDisconnected BadStatusLine IncompleteRead URLError HTTPError SSLError gaierror UnidentifiedImageError DecompressionBombError
    TargetClosedError LinAlgError ClientDisconnect ExceptionGroup Empty Full CancelledError error""".split()
)


@lru_cache(maxsize=1)
def _own_errors() -> frozenset[str]:
    found = set()
    for path in Path(__file__).parent.rglob("*.py"):
        try:
            found.update(re.findall(r"^\s*class (\w+)\(", path.read_text(encoding="utf-8"), re.M))
        except (OSError, UnicodeError):
            continue
    return frozenset(found)


def _error(value):
    if not isinstance(value, str) or not value:
        return None
    ours = isinstance(getattr(builtins, value, None), type) and issubclass(getattr(builtins, value), BaseException)
    return value if ours or value in _OF_OTHERS or value in _own_errors() else "other"


@lru_cache(maxsize=64)
def _functions(file: str) -> frozenset[str]:
    try:
        text = (Path(__file__).parent / file).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return frozenset()
    return frozenset(re.findall(r"\bdef (\w+)", text)) | {"<module>", "<lambda>", "<genexpr>", "<listcomp>", "<dictcomp>", "<setcomp>"} | frozenset(re.findall(r"^\s*class (\w+)", text, re.M))


def _places(value):
    """Where in Clipen's own code something went wrong: [["rendering/shots.py", 210, "join"]]"""
    kept = []
    for one in value if isinstance(value, (list, tuple)) else ():
        if (
            isinstance(one, (list, tuple))
            and len(one) == 3
            and isinstance(one[0], str)
            and re.fullmatch(r"[a-z0-9_]+(?:/[a-z0-9_]+)*\.py", one[0])
            and isinstance(one[1], int)
            and not isinstance(one[1], bool)
            and 0 < one[1] < 100_000
            and one[2] in _functions(one[0])
        ):
            kept.append([one[0], one[1], one[2]])
    return kept[-6:] or None


# The parts the models are named with. A model somebody named themselves would say who they are.
_MODEL_WORDS = frozenset(
    """claude opus sonnet haiku fable gpt codex gemini pro flash lite mini nano max plus ultra high low medium preview
    exp experimental thinking fast latest spark image oss chat turbo instant auto default""".split()
)


def model_name(value) -> str | None:
    """A model by its public name; one that is made of anything else is another."""
    if not isinstance(value, str) or not value:
        return None
    parts = re.split(r"[-_ ]", value.lower().split("/")[-1].split("[")[0])
    known = all(p in _MODEL_WORDS or re.fullmatch(r"o?\d{1,2}(?:\.\d{1,2})?[a-z]?|20\d{6}", p) for p in parts)
    return "-".join(parts) if known and len(parts) <= 8 and any(p in _MODEL_WORDS for p in parts) else "other"


# --- The records ------------------------------------------------------------------------------------------------------

_SECONDS = _number(7 * 24 * 3600, 1)  # To a tenth: by whole ones alone it would be half a second off.
_COUNT = _number(99_999)
_TOKENS = _number(10**10)
_CODE = _matches(r"[0-9a-f]{12}")

# What every record holds beside its own: put there by usage_data.note, never by whoever tells it.
HEAD = {
    "schema": _number(99),
    "id": _matches(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"),
    "seq": _number(10**9),
    "kind": _one_of(*KINDS),
    "day": _matches(r"\d{4}-\d{2}-\d{2}"),
    "clipen": _matches(r"\d{1,4}(?:\.\d{1,4}){0,3}(?:-rc\.\d{1,3})?"),
    "app": _one_of("app", "npm"),
    "system": _one_of("mac", "windows"),
    "system_version": _number(999),
    "chip": _matches(r"Apple M\d{1,2}(?: Pro| Max| Ultra)?|Intel|AMD|other"),
    "memory_gb": _at_most((8, 16, 24, 32, 64)),
}
SHAPES = {
    "opened": {"ai": _one_of(*AIS, "none"), "ai_state": _one_of("ready", "login_required", "missing", "unsupported", "confinement_failed")},
    "round_started": {
        "film": _CODE,
        "run": _CODE,
        "round": _one_of("new_film", "change", "continue"),
        "nth": _number(999),
        "ai": _one_of(*AIS),
        "model": model_name,
        "effort": _one_of(*EFFORTS, "default"),
        "clips": _COUNT,
        "footage_minutes": _at_most((5, 15, 60)),
        "footage_side": _nearest((720, 1080, 1440, 2160)),
        "asked_seconds": _SECONDS,
    },
    "film_round": {
        "film": _CODE,
        "run": _CODE,
        "ended": _one_of(*ENDED),
        "stopped_at": _one_of(*STAGES),
        "handed_over": _flag,
        "measured": _flag,
        "error_code": _code,
        "model": model_name,
        "effort": _one_of(*EFFORTS, "default"),
        "longest_silence": _SECONDS,
        "seconds": _SECONDS,
        "seconds_measure": _SECONDS,
        "to_ai": _SECONDS,
        "to_rough_cut": _SECONDS,
        "to_delivery": _SECONDS,
        "to_watchable": _SECONDS,
        "seconds_ai": _SECONDS,
        "seconds_tools": _SECONDS,
        "seconds_render": _SECONDS,
        "tools": _each(TOOLS, _record({"times": _COUNT, "seconds": _SECONDS, "refused": _COUNT, "recovered": _COUNT, "broke": _COUNT})),
        "refused_for": _each(WHY),
        "mistakes": _mistakes,
        "film_seconds": _SECONDS,
        "shots": _COUNT,
        "tokens_in": _TOKENS,
        "tokens_out": _TOKENS,
        # For whoever mends the tools: how well the AI got on with them, and what the film was made with.
        "use": _record({**dict.fromkeys(("tried", "right", "kinds", "again", "warned", "left"), _COUNT), "looked": _flag}),
        "changes": _COUNT,
        "changed_again": _COUNT,
        "thrown_away": _COUNT,
        "missing": _COUNT,
        "kit": _each(KIT),
        "joins": _each(OPENS),
        "seconds_bare": _SECONDS,
        "longest_bare": _SECONDS,
    },
    "feature_day": {name: _record({"seen": _flag, "used": _flag}) for name in FEATURES},
    "hand_changes": {"film": _CODE, "run": _CODE, **dict.fromkeys(BY_HAND, _COUNT)},
    "exported": {
        "film": _CODE,
        "ended": _one_of("succeeded", "failed", "cancelled"),
        "error_code": _code,
        "side": _side,
        "seconds": _SECONDS,
        "film_seconds": _SECONDS,
    },
    "error": {"error": _error, "error_code": _code, "places": _places, "stage": _one_of(*STAGES, "idle"), "times": _COUNT},
}

def fitted(kind: str, facts: dict) -> dict | None:
    """What of the facts has a place in this kind of record, or None when nothing is left."""
    return _record(SHAPES[kind])(facts)


# --- This computer ----------------------------------------------------------------------------------------------------


def _asked(*command) -> str:
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


@lru_cache(maxsize=1)
def computer() -> dict:
    """The kind of computer, never which one."""
    system, memory = {"darwin": "mac", "win32": "windows"}.get(sys.platform, "other"), 0
    if system == "mac":
        version = platform.mac_ver()[0]
        chip = _asked("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string")
        memory = int(_asked("/usr/sbin/sysctl", "-n", "hw.memsize") or 0)
    else:
        version, named = platform.version() if system == "windows" else "", platform.processor()
        chip = named
        if system == "windows":
            memory = _windows_memory()
            # Windows 11 still calls itself 10, by a number of its own from here on.
            build = version.split(".")[-1]
            version = "11" if build.isdigit() and int(build) >= 22000 else version
    major = re.match(r"\d+", version)
    made = {
        "clipen": __version__,
        "app": "app" if places.desktop_app() else "npm",
        "system": system,
        "system_version": int(major[0]) if major else None,
        "chip": chip if HEAD["chip"](chip) else "Intel" if "Intel" in chip else "AMD" if "AMD" in chip else "other",
        # A computer that says 16 has a little less.
        "memory_gb": round(memory / 1024**3) if memory else None,
    }
    return _record(HEAD)(made) or {}


def _windows_memory() -> int:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "free", "page", "page_free", "virtual", "virtual_free", "extended")
        ]

    status = Status(length=ctypes.sizeof(Status))
    try:
        return status.total if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else 0
    except (AttributeError, OSError):
        return 0
