"""Words and pictures painted over the film: drawn by the same brush as a passage, and still the person's to change.

What a drawing says and where it is (its words, their typeface, size, place and colour) is kept apart from how it is
drawn. The brush reads those settings, so when a person changes one, Clipen draws the same drawing again by itself.
A drawing is see-through where it paints nothing, and it can read the film under it, so light, shadow and whatever
passes in front can be true to the shot. In a film's records it is a graphic like any other (``rendering.custom_components``
hands every question about it to this module)."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from clipen import on_disk

from . import drawing, film, painted_items, store
from .footage import Footage
from .materials import small

# A person's own choices, by what they change.
SCALES = (0.4, 2.5)
MOST_WORDS, MOST_COLORS = 12, 8
_media: dict[str, object] = {}
_guard = threading.Lock()


def remember(media) -> None:
    """The footage of these projects, for drawings asked for where only the film itself is at hand."""
    if projects := getattr(media, "projects", None):
        with _guard:
            _media[str(projects.root)] = media


def _renderer(project_id):
    from clipen.rendering.renderer import FfmpegPreviewRenderer

    with _guard:
        known = list(_media.values())
    for media in reversed(known):
        if (Path(media.projects.root) / project_id).is_dir():
            return FfmpegPreviewRenderer(media)
    raise drawing.PaintingError("找不到這支片的毛片，畫不出這個字卡。", "painting_footage_missing")


def is_lettering(profile) -> bool:
    return bool(profile.get("drawing"))


def _source(painting):
    return "\n".join(painting["files"].values())


def reads_film(painting) -> bool:
    """Whether what is drawn can depend on the footage at all."""
    return bool(painting.get("materials")) or bool(
        re.search(r"\bfilm\b|\bdata\s*\.\s*(?:shown|between)\b", _source(painting))
    )


@dataclass(frozen=True)
class _Painted:
    """A passage the AI painted, as a clip: under a drawing it is the film's picture like any shot."""

    item: object
    rate: Fraction
    frames: int
    key: str
    first: int = 0

    @property
    def folder(self) -> Path:
        return store.cache() / "footage" / self.key

    def path(self, index) -> Path:
        return self.folder / f"{index + 1:05d}.jpg"


class _Under:
    """The film's picture under a drawing: which clip shows in every frame, and its frames when they are read."""

    def __init__(self, renderer, project_id, timeline, start, duration, taken, cancel):
        self.renderer, self.project_id, self.timeline, self.cancel = renderer, project_id, timeline, cancel
        self.footage = Footage(renderer, project_id, timeline, cancel)
        first, last = start - film.AROUND, start + duration + film.AROUND
        rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
        shots = film.shots(timeline)
        self.clips, self.numbers = {}, {}
        for number, shot in enumerate(shots, 1):
            if shot.start_frame < last and first < shot.start_frame + shot.duration_frames:
                rows = self.footage.shown(shot, first, last - first)
                self.clips[f"film_{number}"] = (self.footage.clip(shot, *taken), rows, -film.AROUND)
                self.numbers[f"film_{number}"] = number
        self.painted = {}
        for number, item in enumerate(painted_items(timeline), 1):
            if not (item.start_frame < last and first < item.start_frame + item.duration_frames):
                continue
            profile = self._profile(item)
            if profile is None:
                continue
            painting = {
                **profile["painting"],
                "duration_frames": max(item.duration_frames, profile["painting"]["duration_frames"]),
            }
            try:
                key = film._print(renderer, project_id, timeline, item, painting)
            except drawing.ProjectError:
                continue  # A shot it was painted from is gone: said by the film's own checks, not here.
            clip = _Painted(item, rate, item.duration_frames, "under-" + key)
            whole = [1, 0, 0, 0, 1, 0, 0, 0, 1]
            rows = [[round(float((f - item.start_frame) / rate), 6), whole] for f in range(first, last)]
            self.clips[f"film_p{number}"] = (clip, rows, -film.AROUND)
            self.painted[f"film_p{number}"] = (item, profile)
            # Which shot is under it, for what was followed in that shot.
            self.numbers[f"film_p{number}"] = next(
                (
                    n
                    for n, s in enumerate(shots, 1)
                    if s.start_frame <= item.start_frame < s.start_frame + s.duration_frames
                ),
                1,
            )
        self.rows = []
        for frame in range(first, last):
            name = next(
                (n for n, (i, _) in self.painted.items() if i.start_frame <= frame < i.start_frame + i.duration_frames),
                None,
            )
            name = name or next(
                (
                    n
                    for n, (clip, *_) in self.clips.items()
                    if n not in self.painted
                    and clip.item.start_frame <= frame < clip.item.start_frame + clip.item.duration_frames
                ),
                None,
            )
            self.rows.append(name)
        held = next((n for n in self.rows if n), None)
        if held is None:
            raise drawing.PaintingError("這段時間沒有畫面可以放字。", "painting_shot_missing")
        for k, name in enumerate(self.rows):
            held = self.rows[k] = name or held

    def timed(self, name):
        """Whether the film shows frames in between the clip's own, because the shot is slowed."""
        from clipen.rendering import between

        clip, rate = self.clips[name][0], self.timeline.frame_rate
        return name not in self.painted and between.wanted(clip.item, clip.rate, rate.numerator / rate.denominator)

    def _profile(self, item):
        from clipen.editing.production_media import load_text_styles

        from . import is_painting

        profile = load_text_styles(self.renderer.media.projects, self.project_id).get(item.style_id) or {}
        return profile if is_painting(profile) else None

    def need(self, clip, wanted):
        if not isinstance(clip, _Painted):
            return self.footage.need(clip, wanted)
        item, profile = next(v for v in self.painted.values() if v[0].item_id == clip.item.item_id)
        on_disk.folder(clip.folder, mode=0o700)
        missing = [n for n in wanted if not clip.path(n).is_file()]
        if missing:
            files = film.item_frames(self.renderer, self.project_id, self.timeline, item, profile, self.cancel, missing)
            for n, file in zip(missing, files):
                _link(file, clip.path(n))
        return None


def _link(source, target):
    import shutil

    partial = target.with_name(f".{target.name}.{threading.get_ident()}")
    try:
        os.link(source, partial)
    except OSError:
        shutil.copyfile(source, partial)
    os.replace(partial, target)


def variant(profile):
    """What the person changed, as the brush reads it."""
    edits = profile.get("edits") or {}
    words = {}
    for kind, name in (("texts", "text"), ("fonts", "font"), ("sizes", "scale")):
        for key, value in (edits.get(kind) or {}).items():
            words.setdefault(key, {})[name] = value
    return {
        "words": words,
        "colors": dict(edits.get("colors") or {}),
        "shift": [profile.get("x", 0) or 0, profile.get("y", 0) or 0],
    }


def draw(
    project_id,
    timeline,
    start,
    painting,
    moments,
    *,
    size,
    variants=None,
    samples=None,
    region=None,
    cancel=None,
    renderer=None,
):
    """The drawing at moments (seconds from its start), once for each variant, as a ``drawing.Drawn`` of see-through
    pictures; told says how the words came out."""
    renderer = renderer or _renderer(project_id)
    cancel = cancel or threading.Event()
    taken = small(timeline, min(drawing.SMALL, timeline.width)) if max(size) <= drawing.SMALL else tuple(size)
    under = _Under(renderer, project_id, timeline, start, painting["duration_frames"], taken, cancel)
    by_id = {i.item_id: i for i in film.shots(timeline)}
    materials, folders = film.materials_of(
        renderer.media.projects,
        project_id,
        painting,
        {n: c for n, c in under.clips.items() if n not in under.painted},
        lambda i: under.footage.clip(by_id[i], *taken) if i in by_id else None,
    )
    words = {w["key"]: {k: v for k, v in w.items() if k not in {"key", "label"}} for w in painting.get("words") or ()}
    colors = {c["key"]: {"value": c["value"]} for c in painting.get("colors") or ()}
    layer = {
        "words": words,
        "colors": colors,
        "variants": variants or [{}],
        "clips": {n: {"shot": under.numbers[n], "timed": under.timed(n)} for n in under.clips},
        "film": {"first": -film.AROUND, "rows": under.rows},
    }
    seen = [painting["duration_frames"], words, colors, sorted(folders.items(), key=lambda v: v[0]), layer["film"]]
    seen += [[n, c.key, rows] for n, (c, rows, _) in sorted(under.clips.items())]
    layer["key"] = hashlib.sha256(json.dumps(seen, sort_keys=True, default=str).encode()).hexdigest()[:24]
    rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    return drawing.draw(
        painting,
        under.clips,
        materials,
        folders,
        under,
        float(rate),
        tuple(size),
        moments,
        samples=samples,
        region=region,
        cancel=cancel,
        layer=layer,
    )


def _drawing_of(item, profile):
    return {**profile["drawing"], "duration_frames": item.duration_frames}


@functools.lru_cache(maxsize=8)
def _page(stamp):
    return hashlib.sha256(b"".join((drawing.PAGE / name).read_bytes() for name in ("draw.js", "words.js"))).hexdigest()


def _known(renderer, project_id, timeline, item, profile):
    """The list of this drawing's finished frames, under everything a frame of it depends on."""
    painting = _drawing_of(item, profile)
    material = [1, painting, variant(profile), timeline.width, timeline.height, str(timeline.frame_rate)]
    material.append(_page(tuple((drawing.PAGE / n).stat().st_mtime_ns for n in ("draw.js", "words.js"))))
    if reads_film(painting):
        under = _Under(
            renderer,
            project_id,
            timeline,
            item.start_frame,
            item.duration_frames,
            (timeline.width, timeline.height),
            None,
        )
        material += [under.rows, [[n, c.key, rows] for n, (c, rows, _) in sorted(under.clips.items())]]
    name = hashlib.sha256(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:32]
    return store.cache() / "known" / f"words-{name}.json"


_turns: dict[str, threading.Lock] = {}


def frames(timeline, item, profile, wanted, cancel=None):
    """Paths of the wanted frames of a drawing, those missing drawn in one go: {frame: file}."""
    renderer = _renderer(timeline.project_id)
    wanted = sorted({min(max(0, int(n)), item.duration_frames - 1) for n in wanted})
    known = _known(renderer, timeline.project_id, timeline, item, profile)
    with _guard:
        turn = _turns.setdefault(known.name, threading.Lock())
    with turn:
        names = _read(known)
        have = {n: store.frames_folder() / f"{names['frames'].get(str(n), 'none')}.png" for n in wanted}
        missing = [n for n, path in have.items() if not path.is_file()]
        if missing:
            rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
            made = draw(
                timeline.project_id,
                timeline,
                item.start_frame,
                _drawing_of(item, profile),
                [float(n / rate) for n in missing],
                size=(timeline.width, timeline.height),
                variants=[variant(profile)],
                cancel=cancel,
                renderer=renderer,
            )
            names["frames"].update({str(n): f.stem for n, f in zip(missing, made.files)})
            store.write_json(
                known, {"frames": names["frames"], "words": made.words or names.get("words"), "notes": made.notes}
            )
            have.update(zip(missing, made.files))
        now = time.time()
        for path in {*have.values(), known}:
            try:
                os.utime(path, (now, now))
            except OSError:
                pass
    return have


def _read(known):
    try:
        value = json.loads(known.read_text(encoding="utf-8"))
        return value if isinstance(value.get("frames"), dict) else {"frames": {}}
    except (OSError, ValueError, AttributeError):
        return {"frames": {}}


def lacking(profile):
    """The characters the drawing's typefaces do not have, as [(words' key, typeface, characters)]."""
    from clipen.rendering import custom_components, fetched_fonts

    edits, found = profile.get("edits") or {}, []
    for word in profile["drawing"].get("words") or ():
        family = (edits.get("fonts") or {}).get(word["key"], word["font"])
        text = (edits.get("texts") or {}).get(word["key"], word["text"])
        if family in custom_components.BUNDLED:
            there = custom_components.covered(family)
        elif family in (fetched := fetched_fonts.available()):
            there = custom_components.covered_by(str(fetched_fonts.root() / fetched[family]["path"]))
        else:
            continue  # A typeface of the computer itself: the computer draws what it lacks in another.
        if gone := "".join(dict.fromkeys(c for c in text if not c.isspace() and ord(c) not in there)):
            found.append((word["key"], family, gone))
    return found


# The one drawing being made for each graphic's panel: a newer change stops the one before it.
_WANTED, _WANTED_LOCK = {}, threading.Lock()


def live_page(timeline, item, profile):
    """The drawing for the person's browser: its frames, drawn small, played by the page's own clock. Drawing them all
    takes the computer a moment; the panel goes on showing the drawing as it was until this page is there."""
    scale = min(1, 960 / max(timeline.width, timeline.height))
    size = tuple(max(2, round(v * scale / 2) * 2) for v in (timeline.width, timeline.height))
    rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    # Every other frame of a long one: it is a look at the change, and the film itself has them all.
    step = 1 if item.duration_frames <= 3 * rate else 2
    wanted = list(range(0, item.duration_frames, step))
    if finished := _finished(timeline, item, profile, wanted, size):
        return _played(timeline, profile, step, finished)
    mine, key = threading.Event(), (timeline.project_id, item.item_id)
    with _WANTED_LOCK:
        if before := _WANTED.get(key):
            before.set()
        _WANTED[key] = mine
    try:
        made = draw(
            timeline.project_id,
            timeline,
            item.start_frame,
            _drawing_of(item, profile),
            [float(n / rate) for n in wanted],
            size=size,
            samples=2,
            variants=[variant(profile)],
            cancel=mine,
        )
    finally:
        with _WANTED_LOCK:
            if _WANTED.get(key) is mine:
                del _WANTED[key]
    return _played(timeline, profile, step, [(f.name, f.read_bytes) for f in made.files])


def _unchanged(path):
    import cv2
    import numpy as np

    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)


def _finished(timeline, item, profile, wanted, size):
    """The frames the film itself has of it, made small: a graphic just opened is there at once."""
    import cv2

    known = _read(_known(_renderer(timeline.project_id), timeline.project_id, timeline, item, profile))
    paths = [store.frames_folder() / f"{known['frames'].get(str(n), 'none')}.png" for n in wanted]
    if not all(path.is_file() for path in paths):
        return None

    def reduced(path):
        picture = cv2.resize(_unchanged(path), size, interpolation=cv2.INTER_AREA)
        return cv2.imencode(".png", picture)[1].tobytes()

    return [(path.name, functools.partial(reduced, path)) for path in paths]


def _drawn_box(picture):
    """Where a frame draws anything, in shares of the picture: what a person takes hold of to move it. None: nowhere."""
    import cv2
    import numpy as np

    cover = cv2.imdecode(np.frombuffer(picture, np.uint8), cv2.IMREAD_UNCHANGED)
    if cover is None or cover.ndim < 3 or cover.shape[2] < 4:
        return None
    left, top, width, height = cv2.boundingRect((cover[..., 3] > 60).astype(np.uint8))
    high, wide = cover.shape[:2]
    return {"x": left / wide, "y": top / high, "width": width / wide, "height": height / high} if width else None


def _played(timeline, profile, step, files):
    """The page that plays the frames: files are (name, a call for its bytes), in order."""
    import base64

    shown, boxes = {}, {}
    for name, read in files:
        if name not in shown:
            picture = read()
            shown[name] = "data:image/png;base64," + base64.b64encode(picture).decode("ascii")
            boxes[name] = _drawn_box(picture)
    names = list(shown)
    value = {
        "pictures": list(shown.values()),
        "order": [names.index(name) for name, _ in files],
        "step": step,
        "shift": [profile.get("x", 0) or 0, profile.get("y", 0) or 0],
        "boxes": list(boxes.values()),
        "size": [timeline.width, timeline.height],
    }
    return _LIVE.replace("__DRAWN__", json.dumps(value).replace("</", "<\\/"))


# The player's page for a drawing: it answers the same messages a design's own page does. While a person drags it, the
# picture moves whole; once they let go it is drawn again in its new place, in the light that is there.
_LIVE = """<!doctype html><meta charset="utf-8"><style>html,body{margin:0;overflow:hidden!important;background:transparent}img{position:absolute;inset:0;width:100vw;height:100vh;visibility:hidden}</style>
<script>
const drawn = __DRAWN__, images = drawn.pictures.map((src) => { const i = new Image(); i.src = src; return i }), [W, H] = drawn.size;
let shown = null;
addEventListener('message', (event) => {
  if (event.source !== parent || !event.data || typeof event.data.frame !== 'number') return;
  const n = Math.max(0, Math.min(drawn.order.length - 1, Math.round(event.data.frame / drawn.step))), next = images[drawn.order[n]];
  const shift = Array.isArray(event.data.shift) ? event.data.shift : [drawn.shift[0] * W, drawn.shift[1] * H];
  const dx = shift[0] / W - drawn.shift[0], dy = shift[1] / H - drawn.shift[1];
  if (shown && shown !== next) shown.style.visibility = 'hidden';
  next.style.visibility = 'visible'; next.style.transform = `translate(${dx * 100}vw, ${dy * 100}vh)`; shown = next;
  const b = drawn.boxes[drawn.order[n]];
  parent.postMessage({ clipenFrame: event.data.frame, box: b && { ...b, x: b.x + dx, y: b.y + dy }, anchored: true }, '*');
});
addEventListener('load', () => Promise.all(images.map((i) => i.decode().catch(() => {}))).then(() => { images.forEach((i) => document.body.append(i)); parent.postMessage({ clipenReady: true }, '*') }));
</script><body></body>"""
