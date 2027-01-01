"""Holding a graphic to a place in the footage: a wall, a table top, a horizon, a sign, a person.

The AI marks the place in one frame of a shot. tracking works out on this computer where that place is in the frames
the graphic shows, and what stands in front of it; the page then says which layer lies on it and which goes behind.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from clipen import on_disk
from clipen.projects import ProjectError

# Longest stretch of a shot a place is followed through, in frames.
LONGEST = 600
# What stands in front is worked out on pictures this wide.
MATTE_WIDTH = 960
# The parts of a shot that decide where things are in its picture.
_PLACED = (
    "video.reframe",
    "video.punch_in",
    "video.slow_push",
    "video.speed_ramp",
    "video.speed",
    "video.motion",
    "video.camera",
)


def refuse(code, message):
    raise ProjectError(code, message, status_code=422)


def shot_print(shot) -> str:
    """Changes when things in the shot's picture stand somewhere else than they did."""
    value = [
        shot.source.span.to_storage(),
        shot.duration_frames,
        sorted(
            [e.effect_id, json.dumps(e.parameters, sort_keys=True, default=str)]
            for e in shot.effects
            if e.effect_id in _PLACED
        ),
    ]
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:24]


def hold(tools, spec, shot, first, last):
    """The place spec marks, followed over frames first to last of the shot (both included)."""
    from clipen.rendering.custom_components import still_root

    timeline = tools._timeline()
    reference = spec["offset_frames"]
    if reference >= shot.duration_frames:
        refuse("component_hold_out_of_bounds", f"標記的那一格要在鏡頭裡（這個鏡頭長 {shot.duration_frames} 格）。")
    kind, points = spec["on"], [list(p) for p in spec.get("points") or ()]
    least = {"surface": 3, "line": 2, "point": 1, "thing": 2, "scene": 0}[kind]
    if len(points) < least:
        refuse("component_hold_points", f"on={kind} 至少要標 {least} 個點。")
    if spec.get("behind") and kind != "surface":
        refuse("component_hold_points", "behind 要標一個面（on=surface）；其他東西用去背（stills 的 cutout）。")
    first, last = min(first, reference), max(last, reference)
    if last - first + 1 > LONGEST:
        refuse("component_hold_too_long", f"一次最多跟 {LONGEST} 格；把畫面效果縮短，或標近一點的那一格。")
    asked = {k: spec.get(k) for k in ("offset_frames", "on", "points", "face", "behind")}
    material = [shot_print(shot), timeline.width, timeline.height, str(timeline.frame_rate), asked, first, last, 1]
    if spec.get("behind"):
        # What is in front is told by colour, so a new grade asks for it again.
        material.append(
            [json.dumps(e.parameters, sort_keys=True) for e in shot.effects if e.effect_id == "video.grade"]
        )
    key = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()[:32]
    kept = still_root() / "follows" / f"hold-{key}.json"
    try:
        found = json.loads(kept.read_text(encoding="utf-8"))
        if all((still_root() / f).is_file() for f in found.get("front") or () if f):
            return found
    except (OSError, ValueError):
        pass
    found = {
        **asked,
        "item_id": shot.item_id,
        "shot": shot_print(shot),
        "from_frame": first,
        **_followed(tools, shot, timeline, spec, first, last),
    }
    on_disk.folder(kept.parent, mode=0o700)
    partial = kept.with_name(f".{kept.name}.{os.getpid()}.part")
    partial.write_text(json.dumps(found), encoding="utf-8")
    os.replace(partial, kept)
    return found


def _picture(path):
    """A picture as OpenCV holds it. OpenCV's own reader cannot open a path with Chinese in it on Windows."""
    import cv2
    import numpy as np

    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def _followed(tools, shot, timeline, spec, first, last):
    import cv2
    import numpy as np

    from clipen.media import MediaPreviewRepository

    from . import tracking
    from .production_media import still_frames

    media = getattr(tools, "media", None) or MediaPreviewRepository(tools.repository.projects)
    reference, points = spec["offset_frames"] - first, [tuple(p) for p in spec.get("points") or ()]
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        names = still_frames(
            media, tools.project_id, shot, timeline, first, last - first + 1, tools._cancel_event(), folder=folder
        )
        small, large = [], []
        for name in names:
            picture = _picture(folder / name)
            height, width = picture.shape[:2]
            scale = tracking.WORK_WIDTH / max(width, height)
            gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
            small.append(
                cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
            )
            if spec.get("behind"):
                wide = MATTE_WIDTH / max(width, height)
                large.append(
                    cv2.resize(picture, None, fx=wide, fy=wide, interpolation=cv2.INTER_AREA) if wide < 1 else picture
                )
    try:
        matrices = tracking.follow(small, reference, spec["on"], points)
    except tracking.Lost as lost:
        raise ProjectError("component_hold_lost", str(lost), status_code=422) from lost

    def as_shares(matrix, width, height):
        size = np.diag([1 / width, 1 / height, 1])
        moved = size @ matrix @ np.linalg.inv(size)
        return moved / moved[2, 2]

    height, width = small[0].shape
    shares = [None if m is None else as_shares(m, width, height) for m in matrices]
    result = {
        "matrices": [None if m is None else [[round(float(v), 7) for v in row] for row in m] for m in shares],
        "lost": [first + n for n, m in enumerate(matrices) if m is None],
    }
    if spec.get("behind"):
        height, width = large[0].shape[:2]
        size = np.diag([width, height, 1])
        mattes = tracking.in_front(
            large, reference, [None if m is None else size @ m @ np.linalg.inv(size) for m in shares], points
        )
        files = []
        for matte in mattes:
            if matte is None or matte.max() < 0.02:
                files.append(None)
                continue
            picture = np.zeros((*matte.shape, 4), np.uint8)
            picture[..., 3] = (matte * 255).astype(np.uint8)
            files.append(tools._keep_still(cv2.imencode(".png", picture)[1].tobytes(), ".png"))
        result["front"] = files
    return result


def component_holds(tools, wanted, shot_of, start_frame, duration_frames):
    """Every hold a graphic asks for, over the frames it shows; start_frame is where it starts in the film."""
    holds = {}
    for spec in wanted:
        if spec["key"] in holds:
            refuse("component_hold_duplicate", "每個 hold 的 key 不能重複。")
        shot = shot_of(spec["item_id"])
        if shot is None:
            refuse("component_hold_out_of_bounds", "hold 要標在目前剪輯裡的鏡頭上。")
        first = max(0, start_frame - shot.start_frame)
        last = min(shot.duration_frames, start_frame + duration_frames - shot.start_frame) - 1
        if last < first:
            refuse("component_hold_out_of_bounds", "這個畫面效果出現的時候，標記的鏡頭不在畫面上。")
        holds[spec["key"]] = hold(tools, spec, shot, first, last)
    return holds


def specs(holds):
    """What was asked for each hold, to follow it again over other frames."""
    return [
        {"key": key, "item_id": value["item_id"]}
        | {k: value[k] for k in ("offset_frames", "on", "points", "face", "behind") if value.get(k) is not None}
        for key, value in (holds or {}).items()
    ]


def remake(media, project_id, shot, timeline, held, root, cancel):
    """The pictures of what stands in front, made again under the names a graphic already has for them."""
    from types import SimpleNamespace

    made = []

    def keep(data, suffix):
        made.append(data)
        return str(len(made) - 1)

    tools = SimpleNamespace(media=media, project_id=project_id, _cancel_event=lambda: cancel, _keep_still=keep)
    first = held["from_frame"]
    again = _followed(tools, shot, timeline, held, first, first + len(held["matrices"]) - 1)
    for name, number in zip(held["front"], again["front"]):
        if name is None or number is None or (root / name).is_file():
            continue
        partial = root / f".{name}.part"
        partial.write_bytes(made[int(number)])
        os.replace(partial, root / name)
