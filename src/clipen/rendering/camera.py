"""Moving over a shot's picture smoothly: closer, across, turned, between any number of moments.

FFmpeg's zoompan and crop place the picture on whole pixels, so a slow push went back a pixel as often as it went
forward (54 of 89 frames in a 3 s push from 1.0 to 1.08) and the picture trembled. Its perspective filter samples
between pixels, frame by frame, so the same push only ever moves one way.
"""

from __future__ import annotations

import math

EASES = ("smooth", "linear")


def _eased(t: str, ease: str) -> str:
    return t if ease == "linear" else f"({t}*{t}*(3-2*{t}))"


def over_time(points, value, ease="linear", clock="in") -> str:
    """An FFmpeg expression of the frame number that goes through value(point) at each point's frame (point[0]),
    holding the first before it and the last after it."""
    values = [float(value(p)) for p in points]
    if all(abs(v - values[0]) < 1e-9 for v in values):
        return f"{values[0]:.7f}"
    text = f"{values[-1]:.7f}"
    for n in range(len(points) - 1, 0, -1):
        start, end = points[n - 1][0], points[n][0]
        step = _eased(f"(({clock}-{start})/{max(1, end - start)})", ease)
        text = f"if(lt({clock},{end}),{values[n - 1]:.7f}+({values[n] - values[n - 1]:.7f})*{step},{text})"
    if points[0][0] > 0:
        text = f"if(lt({clock},{points[0][0]}),{values[0]:.7f},{text})"
    return f"({text})"


def camera_filter(points, timeline, ease="linear") -> str:
    """The picture seen through a camera that passes points: (frame, zoom, x, y, degrees), where x and y are the
    place of the picture the camera looks at (0.5, 0.5 the middle) and degrees turns it. The camera never looks
    past the picture's edge."""
    if all(p[1] == 1 and p[4] == 0 for p in points):
        return ""
    w, h = timeline.width, timeline.height
    placed = []
    for frame, zoom, x, y, degrees in points:
        turn = math.radians(degrees)
        # Half of what a turned window covers across and down: closer than asked when it would reach outside.
        across = abs(math.cos(turn)) * w + abs(math.sin(turn)) * h
        down = abs(math.sin(turn)) * w + abs(math.cos(turn)) * h
        zoom = max(zoom, across / w, down / h)
        half_x, half_y = across / zoom / 2, down / zoom / 2
        placed.append((frame, zoom, min(w - half_x, max(half_x, x * w)), min(h - half_y, max(half_y, y * h)), turn))
    zoom, x, y, turn = (over_time(placed, lambda p, k=k: p[k], ease) for k in range(1, 5))
    corners = []
    still = all(p[4] == 0 for p in placed)
    for n, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
        dx, dy = f"({sx * w / 2:.4f}/{zoom})", f"({sy * h / 2:.4f}/{zoom})"
        if still:
            corners.append(f"x{n}='{x}+{dx}':y{n}='{y}+{dy}'")
        else:
            corners.append(f"x{n}='{x}+{dx}*cos({turn})-{dy}*sin({turn})':y{n}='{y}+{dx}*sin({turn})+{dy}*cos({turn})'")
    return ",perspective=sense=source:eval=frame:interpolation=cubic:" + ":".join(corners)


def moving(parameters, duration_frames, timeline) -> str:
    """The filters of a camera move over a shot: points given as parts of the shot, passed smoothly. A move so fast
    that single frames would stand apart is drawn at several moments a frame and blended, as a shutter does."""
    from .pace import shutter

    last = max(1, duration_frames - 1)
    points = [(p["at"] * last, p["zoom"], p["x"], p["y"], p["rotate"]) for p in parameters["points"]]
    ease = parameters.get("ease", "smooth")
    moments = shutter(points, timeline)
    if moments == 1:
        return camera_filter([(round(p[0]), *p[1:]) for p in points], timeline, ease)
    rate = f"{timeline.frame_rate.numerator}/{timeline.frame_rate.denominator}"
    # The moments of a frame all hold that frame's own picture and stand around its time. Taking the moments of two
    # neighbouring frames together would show everything that moves in the footage twice.
    middle = moments // 2
    drawn = camera_filter([(round(p[0] * moments) + middle, *p[1:]) for p in points], timeline, ease)
    return (
        f",fps={timeline.frame_rate.numerator * moments}/{timeline.frame_rate.denominator}{drawn},"
        f"tmix=frames={moments},select='eq(mod(n,{moments}),{moments - 1})',setpts=N*{timeline.frame_rate.denominator}/"
        f"({timeline.frame_rate.numerator}*TB),fps={rate}"
    )


def at_rest(effect, side):
    """The effect as it stands beyond the shot's end ("after") or before its start ("before")."""
    from clipen.domain import EffectRequest

    if effect.effect_id == "video.slow_push":
        scale = float(
            effect.parameters.get("scale_to" if side == "after" else "scale_from", 1.08 if side == "after" else 1)
        )
        return EffectRequest("video.slow_push", {"scale_from": scale, "scale_to": scale})
    if effect.effect_id == "video.motion":
        points = effect.parameters["points"]
        point = points[-1] if side == "after" else points[0]
        return EffectRequest("video.motion", {**effect.parameters, "points": [{**point, "at": 0.0}]})
    return effect


def standing(effect, frame, duration_frames):
    """The effect as a still camera would show it at one frame of the shot."""
    from clipen.domain import EffectRequest

    if effect.effect_id != "video.motion":
        return effect
    last = max(1, duration_frames - 1)
    points, at = effect.parameters["points"], frame / last
    before = [p for p in points if p["at"] <= at] or points[:1]
    after = [p for p in points if p["at"] > at] or points[-1:]
    a, b = before[-1], after[0]
    t = 0 if b["at"] <= a["at"] else (at - a["at"]) / (b["at"] - a["at"])
    t = max(0.0, min(1.0, t))
    if effect.parameters.get("ease", "smooth") == "smooth":
        t = t * t * (3 - 2 * t)
    point = {"at": 0.0} | {k: a[k] + (b[k] - a[k]) * t for k in ("zoom", "x", "y", "rotate")}
    return EffectRequest("video.motion", {**effect.parameters, "points": [point]})
