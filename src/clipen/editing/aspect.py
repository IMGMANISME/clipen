"""A film's shape, chosen when it is set up and kept for every revision."""

from __future__ import annotations

from clipen.projects import ProjectError

ASPECT_RATIOS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5)}
DEFAULT_ASPECT = "16:9"
# The sizes a preview may use, by the length of its shorter side.
SHORT_SIDES = (360, 720, 1080)


def checked(aspect: object) -> str:
    if aspect not in ASPECT_RATIOS:
        raise ProjectError("production_input_invalid", "畫面比例必須是 16:9、9:16、1:1 或 4:5。", status_code=422)
    return str(aspect)


def canvas(aspect: str, short_side: int = 720) -> tuple[int, int]:
    """Width and height for the shape, its shorter side short_side pixels, both even."""
    across, down = ASPECT_RATIOS[aspect]
    long_side = round(short_side * max(across, down) / min(across, down) / 2) * 2
    return (long_side, short_side) if across >= down else (short_side, long_side)


def aspect_of(width: int, height: int) -> str | None:
    return next((name for name, (a, d) in ASPECT_RATIOS.items() if width * d == height * a), None)
