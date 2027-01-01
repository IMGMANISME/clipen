"""Whether this Clipen is a test version, which its version number says: x.y.z-rc.N is one, x.y.z is what everybody gets. One
that is packed to be tried as everybody will get it keeps its number and has a file beside this one (desktop/build.mjs --as-release).

What only its makers need is there in a test version and nowhere else: the Skill update file, the film's data as a file, the
whole account of a film in a problem report, errors of the program in the terminal, and the settings below. Everything asks
here; the page is told with its session, and the two that are there before any Python read the same number themselves: the
app's own window (desktop/app/trial.cjs) and npm's launcher (bin/clipen.js)."""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

from clipen import __version__, places

TRIAL = "-rc." in __version__ and not Path(__file__).with_name("as-release").is_file()

# The one setting a person has.
LANGUAGE = "CLIPEN_LANG"
# Settings a test is run with, given to Clipen from outside: another program that draws, another FFmpeg, other places to keep
# what was drawn. Clipen gives none of these to itself.
FOR_TESTS = frozenset(
    f"CLIPEN_{name}"
    for name in (
        "FILM_PAINTER", "PAINT_SOFTWARE", "DRAW_HERE", "PAINT_CACHE", "STILL_CACHE", "CUSTOM_COMPONENT_CACHE", "FONT_CACHE", "OWN_BRAND",
        "TITLE_FONT", "FFMPEG", "FFPROBE",
    )
)  # fmt: skip
# What the app tells the program inside it. A Clipen from npm has no app to hear them from.
FROM_THE_APP = frozenset({"CLIPEN_PAINTER", "CLIPEN_DRAWING_ROOM", "CLIPEN_APP_PORT", "CLIPEN_APP_MODEL", "CLIPEN_APP_ASKS"})


def app_draws() -> bool:
    """Whether a program of the app may be drawing for this Clipen."""
    return TRIAL or places.desktop_app()


def leave_out(environment: MutableMapping[str, str] = os.environ) -> None:
    """Takes away the settings that do not count, before anything of Clipen has read one: each of its processes begins with
    this (clipen/__init__.py)."""
    if TRIAL:
        return
    gone = FOR_TESTS if places.desktop_app() else FOR_TESTS | FROM_THE_APP
    for name in [name for name in environment if name.upper() in gone]:
        del environment[name]


def at_the_door(environment: MutableMapping[str, str] = os.environ) -> None:
    """Where a person's own command comes in (bootstrap.main): of what is set outside only the language counts. The app has
    shut its own door already (desktop/app/trial.cjs) and what comes from there is Clipen's."""
    if TRIAL or places.desktop_app():
        return
    for name in [name for name in environment if name.upper().startswith("CLIPEN_") and name.upper() != LANGUAGE]:
        del environment[name]


def for_the_tools(environment: MutableMapping[str, str] = os.environ) -> tuple[str, ...]:
    """What the program with a film's tools is started with (onefilm/server.py): an AI's program starts it, with an environment
    of its own, so what a test is run with is told as arguments. Never through the project, which may be somebody else's."""
    return tuple(part for name in sorted(FOR_TESTS & set(environment)) for part in ("--set", f"{name}={environment[name]}")) if TRIAL else ()


def taken_by_the_tools(told, environment: MutableMapping[str, str] = os.environ) -> None:
    """told: the --set of for_the_tools()."""
    environment.update((name, value) for name, _, value in (one.partition("=") for one in told) if TRIAL and name in FOR_TESTS)
