"""What a person may change of a drawn thing by hand, and the thing as they left it.

What the AI set and what the person changed are kept apart: drawn again by the AI, it is still the person's words that
stand there, unless the AI was asked for other ones."""

from __future__ import annotations

KEY = "it"


# What words are set in when nothing is said of it: a clear one that has Chinese and Japanese too.
FONT = "Zen Maru Gothic"


def settings(profile):
    """The thing as it is to be drawn: what the AI set, with what the person changed."""
    said = dict(profile.get("settings") or {})
    edits = profile.get("edits") or {}
    one = lambda kind: (edits.get(kind) or {}).get(KEY)
    if text := one("texts"):
        said["text"] = text
    if colour := one("colors"):
        said["colour"] = colour
    if font := one("fonts"):
        said["font"] = font
    if times := one("sizes"):
        said["grown"] = times
    if profile.get("x") or profile.get("y"):
        said["moved"] = [profile.get("x") or 0, profile.get("y") or 0]
    return said
