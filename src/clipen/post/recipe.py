"""What the film's timeline says, as the engine is told it: one small film for every shot that has anything done to it.

Each of these holds only what shows in that shot: itself, the shot on the other side of a join, what is drawn in them.
So a shot is drawn anew only when something that shows in it changed."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from fractions import Fraction

from clipen.domain import ClipSource, TrackKind
from clipen.painting.footage import Footage

from . import CAMERA, FILM_LOOK, JOIN, LOOK, MARKS, drawn_items, edited, marks
from .ways import Way

# Bumped when the same words would come out as a different picture.
VERSION = 1
SIZES = (1.0, 1.5, 2.0, 3.0)
_LEGACY_CAMERA = {"video.motion", "video.slow_push", "video.punch_in"}


def effect(item, name):
    return next((dict(e.parameters) for e in item.effects if e.effect_id == name), None)


def shots_of(timeline):
    return next(t for t in timeline.tracks if t.kind is TrackKind.VIDEO).items


def film_look(items):
    return next((look for i in items if (look := effect(i, FILM_LOOK))), {})


def fonts():
    """Every typeface that can be drawn with, and where its file is."""
    from importlib.resources import files

    from clipen.rendering import fetched_fonts, own_brand
    from clipen.rendering.custom_components import BUNDLED

    own = files("clipen.rendering").joinpath("fonts")
    found = {family: str(file) for family, file in own_brand.drawn_with().items()}
    found |= {family: str(own.joinpath(entry["file"])) for family, entry in BUNDLED.items()}
    found |= {family: str(fetched_fonts.root() / entry["path"]) for family, entry in fetched_fonts.available().items()}
    return found


class Recipe:
    def __init__(self, renderer, project_id, timeline, styles, cancel=None, footage=None):
        self.renderer, self.project_id, self.timeline = renderer, project_id, timeline
        self.styles = styles
        self.footage = footage or Footage(renderer, project_id, timeline, cancel)
        self.items = shots_of(timeline)
        self.rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
        self.look = film_look(self.items)
        self.things = [(i, styles.get(i.style_id) or {}) for i in drawn_items(timeline)]
        # What names something that is no longer there, as after a shot was given other footage: [(item, what, name)].
        self.lost = []
        self.joins = self._joins()
        self.posted = self._posted()

    # Which shots the engine draws

    def _shot_under(self, frame):
        return next(
            (n for n, i in enumerate(self.items) if i.start_frame <= frame < i.start_frame + i.duration_frames), 0
        )

    def on(self, item, profile):
        """The number of the shot a drawn thing is in, or None when it lies over the film."""
        if profile.get("over"):
            return None
        anchor = profile.get("anchor_item_id")
        n = next((n for n, i in enumerate(self.items) if i.item_id == anchor), None)
        if n is not None:
            shot = self.items[n]
            # It may begin while its shot is still coming in.
            if (
                item.start_frame < shot.start_frame + shot.duration_frames
                and item.start_frame + item.duration_frames > shot.start_frame
            ):
                return n
        return self._shot_under(item.start_frame)

    def join_into(self, n):
        """How shot n comes in after the one before it, or None for a plain cut."""
        return self.joins.get(n)

    def _joins(self):
        """Every join, no longer than its shots have room for: a cut made shorter afterwards must still play."""
        found = {n: dict(join) for n in range(1, len(self.items)) if (join := self._join_said(n))}
        long = [float(i.duration_frames / self.rate) for i in self.items]
        for n, join in found.items():
            join["seconds"] = min(float(join.get("seconds", 0.6)), 1.25 * min(long[n - 1], long[n]))
        room = [
            min(1.0, 0.98 * long[n] / most)
            if (most := sum(found[k]["seconds"] for k in (n, n + 1) if k in found) / 2)
            else 1.0
            for n in range(len(self.items))
        ]
        for n, join in found.items():
            join["seconds"] = max(0.1, round(join["seconds"] * min(room[n - 1], room[n]), 4))
            for key, shot in (("of", n - 1), ("to", n)):
                name = join.get(key)
                if not name or name in (effect(self.items[shot], MARKS) or {}):
                    continue
                if not any(name == (p.get("name") or i.item_id) and self.on(i, p) == shot for i, p in self.things):
                    self.lost.append((self.items[n], "join", name))
                    for gone in ("of", "to"):
                        join.pop(gone, None)
                    moves = join.get("zoom", 1) != 1 or any(join.get(k) for k in ("x", "y", "turn"))
                    join["open"] = "cut" if moves else "fade"
        return found

    def _join_said(self, n):
        item = self.items[n]
        if (join := effect(item, JOIN)) is not None:
            return join
        old = effect(item, "video.transition")
        if old:
            seconds = float(old["duration_frames"] / self.rate)
            colour = {"dip_black": "#000000", "dip_white": "#ffffff"}.get(old["kind"])
            return {"open": "fade", "seconds": seconds, **({"colour": colour} if colour else {})}
        return None

    def _posted(self):
        if self.look:
            return set(range(len(self.items)))
        found = set()
        for n, item in enumerate(self.items):
            if any(effect(item, name) for name in (CAMERA, LOOK)):
                found.add(n)
            if effect(item, JOIN):
                found |= {n - 1, n} if n else set()
        for item, profile in self.things:
            first, last = item.start_frame, item.start_frame + item.duration_frames - 1
            if profile.get("over"):
                found |= set(range(self._shot_under(first), self._shot_under(last) + 1))
            else:
                found.add(self.on(item, profile))
        # What joins two shots shows in both, whichever way it is made.
        while True:
            more = {
                m for n in range(1, len(self.items)) if self.join_into(n) and {n - 1, n} & found for m in (n - 1, n)
            }
            if more <= found:
                return found
            found |= more

    # One shot, as the engine wants it

    def whole(self, item, *, width, rate=None):
        """The shot's whole footage at a width, as frames that can be asked for by their place in it."""
        span = item.source.span
        row = self.footage.rows[(span.version_id, span.stream_index)]
        wide, high = row.get("size") or (self.timeline.width, self.timeline.height)
        size = (round(width / 2) * 2, round(width * high / wide / 2) * 2)
        kept = tuple(e for e in item.effects if e.effect_id == "video.grade")
        every = replace(
            item, effects=kept, source=ClipSource(replace(span, start_pts=row["start_pts"], end_pts=row["end_pts"]))
        )
        clip = self.footage.clip(every, *size)
        if rate is not None and rate != clip.rate:
            key = hashlib.sha256(f"{clip.key} at {rate}".encode()).hexdigest()[:32]
            clip = replace(clip, rate=rate, frames=math.ceil(clip.frames * rate / clip.rate), key=key)
        return clip

    def begins(self, item, clip):
        """The second of the footage the shot starts on: that of a frame of it."""
        span = item.source.span
        base = Fraction(span.time_base.numerator, span.time_base.denominator)
        second = int(span.start_pts) * base - clip.zero
        return Fraction(max(0, math.ceil(second * clip.rate - Fraction(1, 100)))) / clip.rate

    def _native(self, item):
        row = self.footage.rows[(item.source.span.version_id, item.source.span.stream_index)]
        return row.get("size") or (self.timeline.width, self.timeline.height)

    def camera(self, item, seconds):
        """The shot's camera, with what older ways of moving it said put in the same words."""
        own = effect(item, CAMERA) or {}
        wide, high = self._native(item)
        W, H = self.timeline.width, self.timeline.height
        k = max(W / wide, H / high)
        half = W / (wide * k) / 2, H / (high * k) / 2
        frame = effect(item, "video.reframe") or {}
        middle = [h + min(1.0, max(0.0, float(frame.get(a, 0.5)))) * (1 - 2 * h) for a, h in zip("xy", half)]
        made = {"x": round(middle[0], 6), "y": round(middle[1], 6)}
        if frame:
            made["zoom"] = 1.08
        place = lambda x, y: (middle[0] + (x - 0.5) * 2 * half[0], middle[1] + (y - 0.5) * 2 * half[1])
        if punch := effect(item, "video.punch_in"):
            made["zoom"] = min(2.0, max(1.01, float(punch.get("scale", 1.08))))
            made["x"], made["y"] = place(float(punch.get("center_x", 0.5)), float(punch.get("center_y", 0.5)))
        if push := effect(item, "video.slow_push"):
            made["zoom"] = [
                [0, float(push.get("scale_from", 1.0))],
                [seconds, float(push.get("scale_to", 1.08)), "line"],
            ]
        if motion := effect(item, "video.motion"):
            ease = "line" if motion.get("ease") == "linear" else "inout"
            at = [(p["at"] * seconds, p) for p in motion["points"]]
            made["zoom"] = [[t, p["zoom"], ease] for t, p in at]
            made["turn"] = [[t, p["rotate"], ease] for t, p in at]
            made["x"] = [[t, place(p["x"], p["y"])[0], ease] for t, p in at]
            made["y"] = [[t, place(p["x"], p["y"])[1], ease] for t, p in at]
        return {**made, **own}

    def speed(self, item, seconds):
        from clipen.rendering import pace
        from clipen.rendering.renderer import FfmpegPreviewRenderer

        if curve := pace.points(item):
            keys, last = [], -1.0
            for at, value in curve:
                at = at * seconds if at * seconds > last + 1e-6 else last + 1e-4
                keys.append([at, value, "line"])
                last = at
            return keys if len(keys) > 1 else keys[0][1]
        if ramp := FfmpegPreviewRenderer._speed_profile(item):
            outside, centre = ramp
            a, b = 0.4 * outside * seconds, 0.6 * seconds
            return (
                [
                    [0, outside],
                    [max(1e-3, 0.4 * seconds), outside, "line"],
                    [0.4 * seconds + 0.02, centre, "line"],
                    [b, centre, "line"],
                    [b + 0.02, outside, "line"],
                ]
                if a
                else 1
            )
        return 1

    def _look(self, item, n, seconds):
        look = effect(item, LOOK) or {}
        fade = effect(item, "video.fade")
        if fade and "dark" not in look:
            first, last = (float(fade[k] / self.rate) for k in ("fade_in_frames", "fade_out_frames"))
            keys = ([[0, 1], [first, 0, "line"]] if first else []) + (
                [[max(first + 1e-3, seconds - last), 0, "line"], [seconds, 1, "line"]] if last else []
            )
            if keys:
                look["dark"] = keys
        return look

    def shot(self, n, scale, clips):
        item = self.items[n]
        seconds = float(item.duration_frames / self.rate)
        camera = self.camera(item, seconds)
        wide, high = self._native(item)
        k = max(self.timeline.width * scale / wide, self.timeline.height * scale / high)
        zoom = Way(camera.get("zoom", 1), seconds, "zoom")
        near = max(float(v[1][0]) for v in zoom.keys)
        step = next((s for s in SIZES if s * 1.15 >= near), SIZES[-1])
        clip = self.whole(item, width=min(wide, wide * k * step))
        clips[clip.key] = clip
        there = {"scene", *(effect(item, MARKS) or {})}
        for what, name in (("hold", camera.get("hold")), ("depth_of", camera.get("depth_of"))):
            if name and name not in there:
                self.lost.append((item, what, name))
                camera = {k: v for k, v in camera.items() if k not in ((what,) if what == "hold" else ("depth", what))}
        look = self._look(item, n, seconds)
        for what in ("only", "except"):
            if gone := [m for m in look.get(what) or () if m not in there]:
                self.lost += [(item, what, m) for m in gone]
                look[what] = [m for m in look[what] if m in there]
        said = {
            "clip": clip.key,
            "name": f"shot {n + 1}",
            "start": float(self.begins(item, clip)),
            "seconds": seconds,
            "speed": self.speed(item, seconds),
            "camera": camera,
            "look": look,
            "marks": {name: marks.placed(self, item, one) for name, one in (effect(item, MARKS) or {}).items()},
        }
        regions = [r for e in item.effects if e.effect_id == "video.mosaic" for r in e.parameters["regions"]]
        if regions:
            said["mosaic"] = [
                {
                    "box": [r["x"], r["y"], r["width"], r["height"]],
                    "start": r["start_frame"],
                    "frames": r["duration_frames"],
                    "block": r["block_size"] / self.timeline.height,
                }
                for r in regions
            ]
        return said

    def film(self, n, scale):
        """(what the engine is told of shot n, the footage it names)"""
        clips, items = {}, self.items
        self.lost = [x for x in self.lost if x[1] == "join"]
        first = n - 1 if self.join_into(n) else n
        last = n + 1 if self.join_into(n + 1) else n
        zero = items[n].start_frame
        shots, joins, draw = [], [], []
        for m in range(first, last + 1):
            one = self.shot(m, scale, clips)
            one["at"] = float((items[m].start_frame - zero) / self.rate)
            shots.append(one)
            if m > first:
                joins.append({**self.join_into(m), "after": m - 1 - first})
        a, b = zero, zero + items[n].duration_frames
        for item, profile in self.things:
            said = {k: v for k, v in edited.settings(profile).items() if v is not None}
            said["name"] = profile.get("name") or item.item_id
            said["seconds"] = float(item.duration_frames / self.rate)
            on = self.on(item, profile)
            if on is None:
                if item.start_frame < b and item.start_frame + item.duration_frames > a:
                    draw.append({**said, "from": float((item.start_frame - zero) / self.rate)})
                continue
            if not first <= on <= last:
                continue
            said |= {"on": on - first, "from": float((item.start_frame - items[on].start_frame) / self.rate)}
            there = {"scene", *(effect(items[on], MARKS) or {})}
            if said.get("stick") and said["stick"] not in there:
                self.lost.append((item, "stick", said.pop("stick")))
            if gone := [b for b in said.get("behind") or () if b not in there]:
                self.lost += [(item, "behind", b) for b in gone]
                said["behind"] = [b for b in said["behind"] if b in there]
            if fill := said.get("fill"):
                said["fill"] = self._fill(fill, scale, clips)
            draw.append(said)
        for number, one in enumerate(shots):
            if self._wants_scene(one, [d for d in draw if d.get("on") == number]) and "scene" not in one["marks"]:
                one["marks"]["scene"] = marks.scene(self, items[first + number], one)
        said = {
            "size": [self.timeline.width, self.timeline.height],
            "fps": float(self.rate),
            "clips": {
                k: {
                    "folder": str(c.folder),
                    "rate": float(c.rate),
                    "frames": c.frames,
                    "width": c.width,
                    "height": c.height,
                }
                for k, c in clips.items()
            },
            "shots": shots,
            "joins": joins,
            "draw": draw,
            "look": self.look,
            "seconds": float(self.timeline.duration_frames / self.rate),
        }
        if self.look and any(isinstance(v, (list, dict)) for v in self.look.values()):
            said["begins"] = float(zero / self.rate)
        return said, clips

    def _fill(self, fill, scale, clips):
        """Another piece of footage inside a drawn thing: that of a shot of the film, from any second of it."""
        fill = dict(fill)
        if source := fill.pop("source", None):
            item = self._of_source(*source)
        else:
            item = next((i for i in self.items if i.item_id == fill.get("shot")), None)
        if item is None:
            # The shot went out of the film: the drawn thing shows its own shot's footage until it is given another.
            self.lost.append((None, "fill", str(fill.get("shot") or "footage")))
            item = self.items[0]
        wide, _ = self._native(item)
        k = max(self.timeline.width * scale / wide, 0)
        clip = self.whole(item, width=min(wide, wide * k * 1.5))
        clips[clip.key] = clip
        start = fill.pop("start", None)
        fill.pop("shot", None)
        return {**fill, "clip": clip.key, "start": float(self.begins(item, clip)) if start is None else float(start)}

    def _of_source(self, version_id, stream_index):
        """All of one piece of footage, as a shot that is not in the film."""
        from clipen.domain import MediaClip, Rational, SourceSpan

        row = self.footage.rows.get((version_id, stream_index))
        if row is None:
            return None
        base = Rational(row["time_base"]["num"], row["time_base"]["den"])
        return MediaClip(
            "fill", 0, 1, ClipSource(SourceSpan(version_id, stream_index, row["start_pts"], row["end_pts"], base))
        )

    @staticmethod
    def _wants_scene(shot, drawn):
        camera = shot["camera"]
        return (
            bool(camera.get("steady")) or camera.get("hold") == "scene" or any(d.get("stick") == "scene" for d in drawn)
        )

    def key(self, said, scale):
        return hashlib.sha256(
            json.dumps([VERSION, said, scale], sort_keys=True, ensure_ascii=False, default=str).encode()
        ).hexdigest()[:32]

    def ready(self, said, clips, frames=None):
        """Takes out of the footage every frame these frames of the shot are made of."""
        from . import drawn
        from .engine import Film

        drawn.fonts(fonts())
        film = Film(said, 0.1)
        if frames is None:
            own = next(s for s in film.shots if abs(s.at) < 1e-9)
            frames = range(round(own.seconds * film.fps))
        for name, wanted in film.footage(frames).items():
            if wanted:
                self.footage.need(clips[name], wanted)
        return film
