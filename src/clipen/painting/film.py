"""A painting as part of the film: which shots it draws from, and its finished frames where the film needs them."""

from __future__ import annotations

import hashlib
import json
import os
import time
from fractions import Fraction

from clipen.domain import MediaClip, TrackKind

from . import drawing, store
from .footage import Footage
from .materials import small

# A painting is drawn with a few frames of the film's own movement known on either side of it.
AROUND = 2


def shots(timeline):
    return [i for t in timeline.tracks if t.kind is TrackKind.VIDEO for i in t.items if isinstance(i, MediaClip)]


def found_shots(timeline, painting):
    """Each clip of the painting as the film's shot it names."""
    by_id = {i.item_id: i for i in shots(timeline)}
    result = {}
    for name, shot in painting["clips"].items():
        if shot not in by_id:
            raise drawing.PaintingError(f"畫筆的 {name} 用的鏡頭 {shot} 已經不在片子裡。", "painting_shot_missing")
        result[name] = by_id[shot]
    return result


def materials_of(projects, project_id, painting, clips, footage_for):
    """(what the page needs to know of each material, where its pictures are)."""
    told, folders = {}, {}
    for name, identifier in (painting.get("materials") or {}).items():
        folder = store.material_folder(projects, project_id, identifier)
        try:
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise drawing.PaintingError(
                f"畫筆用到的標記 {name} 不見了，要重新標一次。", "painting_material_missing"
            ) from error
        clip = next((c for c, *_ in clips.values() if c.item.item_id == meta["item"]), None)
        if clip is None:
            # Marked in a shot this painting does not use as a clip: followed all the same, from that shot as it is.
            clip = footage_for(meta["item"])
        # The shot may start elsewhere in its footage than when the place was marked.
        moved = round((Fraction(meta["zero"]) - clip.zero) * clip.rate) if clip is not None else 0
        told[name] = {**meta, "id": identifier, "first": meta["first"] + moved}
        folders[name] = folder
    return told, folders


def render_frames(
    renderer,
    project_id,
    timeline,
    start_frame,
    painting,
    wanted,
    *,
    size=None,
    samples=None,
    region=None,
    cancel=None,
    times=None,
    stands=None,
):
    """The painting's frames at wanted (counted from its first), as a ``drawing.Drawn``; size draws them smaller."""
    projects = renderer.media.projects
    width, height = size or (timeline.width, timeline.height)
    footage = Footage(renderer, project_id, timeline, cancel)
    rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    # Every small size draws from the same small footage, the one look_at_footage shows: taking it out is the slow part.
    taken = (
        small(timeline, min(drawing.SMALL, timeline.width)) if max(width, height) <= drawing.SMALL else (width, height)
    )
    clips = {}
    for name, item in found_shots(timeline, painting).items():
        rows = footage.shown(item, start_frame - AROUND, painting["duration_frames"] + 2 * AROUND)
        clips[name] = (footage.clip(item, *taken), rows, -AROUND)
    by_id = {i.item_id: i for i in shots(timeline)}
    materials, folders = materials_of(
        projects, project_id, painting, clips, lambda i: footage.clip(by_id[i], *taken) if i in by_id else None
    )
    moments = times if times is not None else [float(n / rate) for n in wanted]
    return drawing.draw(
        painting,
        clips,
        materials,
        folders,
        footage,
        float(rate),
        (width, height),
        moments,
        samples=samples,
        region=region,
        cancel=cancel,
        stands=stands,
    )


def placed_frames(renderer, project_id, timeline, item, profile, cancel=None, wanted=None):
    """A placed passage's frames as a ``drawing.Drawn``. Which files they are is kept beside them, so a film that is
    made again does not start the drawing only to hear that nothing changed."""
    painting = profile["painting"]
    if item.duration_frames > painting["duration_frames"]:
        painting = {**painting, "duration_frames": item.duration_frames}
    wanted = list(range(item.duration_frames)) if wanted is None else [int(n) for n in wanted]
    known = store.cache() / "known" / f"{_print(renderer, project_id, timeline, item, painting)}.json"
    try:
        names = json.loads(known.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        names = {}
    files = [store.frames_folder() / f"{names.get(str(n), 'none')}.jpg" for n in wanted]
    if all(f.is_file() for f in files):
        now = time.time()
        for f in {*files, known}:
            os.utime(f, (now, now))
        return drawing.Drawn(files, reused=len(files), notes=names.get("notes") or [])
    drawn = render_frames(renderer, project_id, timeline, item.start_frame, painting, wanted, cancel=cancel)
    store.write_json(known, {**names, **{str(n): f.stem for n, f in zip(wanted, drawn.files)}, "notes": drawn.notes})
    return drawn


def item_frames(renderer, project_id, timeline, item, profile, cancel=None, wanted=None):
    """The files of a placed passage's frames, one for each of the item's (or for the wanted ones)."""
    return placed_frames(renderer, project_id, timeline, item, profile, cancel, wanted).files


def _print(renderer, project_id, timeline, item, painting):
    """Changes whenever a frame of the passage could come out differently."""
    footage = Footage(renderer, project_id, timeline)
    material = [2, painting, timeline.width, timeline.height, str(timeline.frame_rate)]
    material += [(drawing.PAGE / name).read_text(encoding="utf-8") for name in ("draw.js",)]
    for name, shot in sorted(found_shots(timeline, painting).items()):
        clip = footage.clip(shot, timeline.width, timeline.height)
        material.append([name, clip.key, footage.shown(shot, item.start_frame, painting["duration_frames"])])
    return hashlib.sha256(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:32]
