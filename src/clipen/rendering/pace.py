"""How fast a shot plays: one speed, or speeds that change through it.

The footage's own frames are timed anew before they are brought to the film's frame rate, so slowed 60 fps footage
stays smooth and a faster part skips evenly. The shot keeps its place and length in the film; what changes is how
much of its footage it uses.
"""

from __future__ import annotations

import math
from fractions import Fraction

EFFECT = "video.speed"
# A shot whose sound and words no longer run along with its picture.
RETIMED = frozenset({"video.speed_ramp", EFFECT})


def is_retimed(item) -> bool:
    return any(e.effect_id in RETIMED for e in item.effects)


def points(item):
    """[(part of the shot 0–1, rate)] of the shot's speed, or None when it plays as shot."""
    p = next((e.parameters for e in item.effects if e.effect_id == EFFECT), None)
    return [(float(at), float(rate)) for at, rate in p["points"]] if p else None


def mean(curve) -> Fraction:
    """How much footage a second of the shot uses, over the whole shot."""
    total = curve[0][0] * curve[0][1] + (1 - curve[-1][0]) * curve[-1][1]
    for (a, first), (b, second) in zip(curve, curve[1:]):
        total += (b - a) * (first + second) / 2
    return Fraction(str(round(total, 6)))


def rate(item) -> Fraction:
    curve = points(item)
    return mean(curve) if curve else Fraction(1)


def _pieces(curve, seconds):
    """(start, end, rate there, rate at the end, footage used before it), in seconds of the shot."""
    marks = [(at * seconds, value) for at, value in curve]
    if marks[0][0] > 0:
        marks.insert(0, (0.0, marks[0][1]))
    if marks[-1][0] < seconds:
        marks.append((seconds, marks[-1][1]))
    used, found = 0.0, []
    for (a, first), (b, second) in zip(marks, marks[1:]):
        if b - a > 1e-9:
            found.append((a, b, first, second, used))
            used += (b - a) * (first + second) / 2
    return found


def footage_seconds(curve, seconds, at) -> float:
    """How far into its footage the shot is, at seconds into it."""
    for a, b, first, second, used in _pieces(curve, seconds):
        if at <= b:
            t = max(0.0, at - a)
            return used + first * t + (second - first) / (b - a) * t * t / 2
    return used + (b - a) * (first + second) / 2


def filter_for(item, seconds) -> str:
    """The FFmpeg filter that gives each frame of the footage its time in the shot, seconds long; "" at one speed."""
    curve = points(item)
    if curve is None:
        return ""
    text = ""
    for a, b, first, second, used in reversed(_pieces(curve, seconds)):
        grows = (second - first) / (b - a)
        if abs(grows) < 1e-9:
            time = f"{a:.7f}+(T-{used:.7f})/{first:.7f}"
        else:
            time = f"{a:.7f}+(sqrt(max(0,{first * first:.9f}+{2 * grows:.9f}*(T-{used:.7f})))-{first:.7f})/{grows:.9f}"
        end = used + (b - a) * (first + second) / 2
        text = f"if(lt(T,{end:.7f}),{time},{text})" if text else time
    return f"setpts='({text})/TB'"


def slowest(curve) -> float:
    return min(value for _, value in curve)


def shutter(points_, timeline) -> int:
    """How many moments of the camera's move one frame of the film should hold: more when it moves so far in a frame
    that the eye would see separate pictures."""
    fastest = 0.0
    for (f0, z0, x0, y0, d0), (f1, z1, x1, y1, d1) in zip(points_, points_[1:]):
        frames = max(1, f1 - f0)
        across = math.hypot((x1 - x0) * timeline.width, (y1 - y0) * timeline.height) * max(z0, z1)
        turned = abs(math.radians(d1 - d0)) * timeline.width / 2
        closer = abs(z1 / z0 - 1) * timeline.width / 2
        # An eased move is one and a half times as fast in its middle.
        fastest = max(fastest, 1.5 * (across + turned + closer) / frames)
    return 1 if fastest < timeline.width * 0.012 else 5
