"""The footage a painting draws from: a shot's own frames as the film shows them, and beyond its cuts.

Time in a clip is counted from the shot's first frame: 0 is that frame, below 0 the footage before it. The frames carry
the shot's framing and grade. Its camera move and speed are not in them; ``shown`` says what the film makes of them at
every moment, so a painting can begin and end on exactly the picture beside it."""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from clipen import on_disk
from clipen.media.handles import ffmpeg_input, passed
from clipen.projects import ProjectError
from clipen.rendering import hdr

from . import EXACT, store

# How far beyond its cuts a shot's footage may be used, in seconds.
BEYOND = 10
# Frames are taken out of the footage this many at a time.
BLOCK = 24
_RATES = [Fraction(n * 1000, 1001) for n in (24, 30, 48, 60, 120)] + [
    Fraction(n) for n in (24, 25, 30, 48, 50, 60, 120)
]
_guard, _taking = threading.Lock(), {}
_LAID_IN = {"video.grade", "video.reframe", "video.punch_in"}


def true_rate(measured: float) -> Fraction:
    """The footage's frame rate as it really is, from a measured one; at most 120, by leaving out every other frame."""
    near = min(_RATES, key=lambda r: abs(float(r) - measured))
    rate = near if abs(float(near) - measured) < 0.004 * measured else Fraction(str(round(measured, 3)))
    while rate > 120:
        rate /= 2
    return rate


@dataclass(frozen=True)
class Clip:
    item: object
    zero: Fraction  # the second of the footage at which the clip's time is 0
    rate: Fraction
    first: int  # its first and how many frames, counted from zero
    frames: int
    width: int
    height: int
    key: str

    @property
    def folder(self) -> Path:
        return store.cache() / "footage" / self.key

    def index(self, seconds) -> int:
        """The place in the folder of the frame at a second of the clip's time."""
        return round(seconds * self.rate) - self.first

    def path(self, index) -> Path:
        return self.folder / f"{index + 1:05d}.jpg"


class Footage:
    """Takes frames out of a project's footage and keeps them."""

    def __init__(self, renderer, project_id, timeline, cancel=None):
        from clipen.editing.production_media import source_rows

        self.renderer, self.project_id, self.timeline = renderer, project_id, timeline
        self.cancel = cancel or threading.Event()
        self.rows = {(r["version_id"], r["stream_index"]): r for r in source_rows(renderer.media.projects, project_id)}

    def clip(self, item, width, height) -> Clip:
        span = item.source.span
        row = self.rows.get((span.version_id, span.stream_index))
        if row is None:
            raise ProjectError("painting_footage_missing", "這顆鏡頭的原始影片找不到了。", status_code=409)
        base = Fraction(span.time_base.numerator, span.time_base.denominator)
        start, begins, ends = int(span.start_pts) * base, int(row["start_pts"]) * base, int(row["end_pts"]) * base
        rate = true_rate(row["frame_rate"] or 30)
        # The film's first frame of the shot is the footage's first one at or after the shot's start.
        zero = begins + Fraction(math.ceil((start - begins) * rate - Fraction(1, 100))) / rate
        length = Fraction(int(span.end_pts) - int(span.start_pts)) * base
        first = -min(math.floor((zero - begins) * rate), BEYOND * math.ceil(rate))
        last = min(math.ceil((ends - zero) * rate) - 1, math.ceil((length + BEYOND) * rate))
        laid = [[e.effect_id, dict(e.parameters)] for e in item.effects if e.effect_id in _LAID_IN]
        material = [2, span.version_id, span.stream_index, str(zero), str(rate), first, last, width, height, laid]
        key = hashlib.sha256(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:32]
        return Clip(item, zero, rate, first, last - first + 1, width, height, key)

    def need(self, clip, wanted) -> None:
        """Takes out the wanted frames (places in the clip's folder) that are not there yet."""
        # Several drawings of one passage ask for the same frames at once: they are taken out of the footage once.
        with _guard:
            turn = _taking.setdefault(clip.key, threading.Lock())
        with turn:
            self._bring(clip, wanted)

    def _bring(self, clip, wanted) -> None:
        blocks = sorted({n // BLOCK for n in wanted if 0 <= n < clip.frames})
        on_disk.folder(clip.folder, mode=0o700)
        missing = [
            b
            for b in blocks
            if not all(on_disk.there(clip.path(n)) for n in range(b * BLOCK, min(clip.frames, (b + 1) * BLOCK)))
        ]
        runs = []
        for b in missing:
            if runs and b == runs[-1][1] + 1:
                runs[-1][1] = b
            else:
                runs.append([b, b])
        for a, b in runs:
            self._take(clip, a * BLOCK, min(clip.frames, (b + 1) * BLOCK))
        for b in blocks:
            for n in range(b * BLOCK, min(clip.frames, (b + 1) * BLOCK)):
                try:
                    os.utime(clip.path(n))
                except OSError:
                    pass

    def _take(self, clip, start, end) -> None:
        import tempfile

        from clipen.finishing.audio import run_process
        from clipen.rendering.production_effects import grade_filters

        count = end - start
        # Half a frame early, so a frame whose time is a hair off still falls in its own place.
        at = clip.zero + (clip.first + start - Fraction(1, 2)) / clip.rate
        plain = replace(clip.item, effects=tuple(e for e in clip.item.effects if e.effect_id in _LAID_IN))
        timeline = replace(self.timeline, width=clip.width, height=clip.height)
        source = self.renderer._open(self.project_id, clip.item)
        try:
            stream = self.renderer._stream_index(
                clip.item.source.span.stream_index, source.video_stream_indices, "preview_video_stream_missing"
            )
            row = self.rows[(clip.item.source.span.version_id, clip.item.source.span.stream_index)]
            begins = max(at, int(row["start_pts"]) * Fraction(row["time_base"]["num"], row["time_base"]["den"]))
            filters = (
                f"setpts=PTS+{float(begins - at):.7f}/TB,fps={clip.rate.numerator}/{clip.rate.denominator}:start_time=0:round=down,"
                f"{self.renderer.framed(plain, plain, timeline, hdr.of(source, stream))},null"
                f"{grade_filters(plain)},scale={clip.width}:{clip.height}:in_color_matrix=bt709:out_color_matrix=bt601:"
                f"out_range=full:{EXACT},format=yuvj420p,setparams=colorspace=smpte170m"
            )
            with tempfile.TemporaryDirectory(prefix=".take-", dir=clip.folder.parent) as work:
                command = [self.renderer.executable, "-v", "error", "-nostdin", "-y", "-seek_timestamp", "1"]
                command += ["-ss", f"{float(begins):.6f}"]
                command += ["-t", f"{float((count + 2) / clip.rate):.6f}", "-i", ffmpeg_input(source.descriptor)]
                command += ["-map", f"0:{stream}", "-an", "-vf", filters, "-frames:v", str(count), "-q:v", "2"]
                command += ["-start_number", str(start + 1), str(Path(work) / "%05d.jpg")]
                run_process(command, self.cancel, pass_fds=passed((source.descriptor,)), timeout=600)
                made = on_disk.taken_out(sorted(Path(work).glob("*.jpg")))
                if not made:
                    raise ProjectError("painting_footage_unreadable", "這段毛片讀不出畫面。", status_code=409)
                last = None
                for n in range(start, end):
                    one = Path(work) / f"{n + 1:05d}.jpg"
                    if one.is_file():
                        os.replace(one, clip.path(n))
                        last = clip.path(n)
                    elif last is not None:
                        # Footage that ends a little early holds its last frame.
                        _copy(last, clip.path(n))
        finally:
            source.close()

    # What the film itself shows

    def shown(self, item, first_frame, count):
        """For count frames of the film from first_frame: the second of the shot's clip on screen, and which part of
        the clip's picture fills the frame, as a matrix from a place in the film to a place in the clip."""
        from clipen.rendering import pace

        rate = Fraction(self.timeline.frame_rate.numerator, self.timeline.frame_rate.denominator)
        seconds, curve = float(item.duration_frames / rate), pace.points(item)
        rows = []
        for frame in range(first_frame, first_frame + count):
            local = frame - item.start_frame
            at = float(local / rate)
            if curve is None:
                time = at
            elif at < 0:
                time = at * curve[0][1]
            elif at > seconds:
                time = pace.footage_seconds(curve, seconds, seconds) + (at - seconds) * curve[-1][1]
            else:
                time = pace.footage_seconds(curve, seconds, at)
            rows.append([round(time, 6), [round(v, 8) for v in self._view(item, local)]])
        return rows

    def _view(self, item, local):
        from clipen.rendering.camera import standing

        w, h, last = self.timeline.width, self.timeline.height, max(1, item.duration_frames - 1)
        local = min(last, max(0, local))
        whole = [1, 0, 0, 0, 1, 0, 0, 0, 1]
        for effect in item.effects:
            if effect.effect_id == "video.slow_push":
                a, b = (float(effect.parameters.get(k, d)) for k, d in (("scale_from", 1.0), ("scale_to", 1.08)))
                zoom, x, y, turn = a + (b - a) * local / last, 0.5, 0.5, 0.0
            elif effect.effect_id == "video.motion":
                point = standing(effect, local, item.duration_frames).parameters["points"][0]
                zoom, x, y, turn = point["zoom"], point["x"], point["y"], math.radians(point["rotate"])
            else:
                continue
            # The camera never looks past the picture's edge (rendering.camera.camera_filter).
            across, down = (
                abs(math.cos(turn)) * w + abs(math.sin(turn)) * h,
                abs(math.sin(turn)) * w + abs(math.cos(turn)) * h,
            )
            zoom = max(zoom, across / w, down / h)
            cx = min(w - across / zoom / 2, max(across / zoom / 2, x * w))
            cy = min(h - down / zoom / 2, max(down / zoom / 2, y * h))
            c, s = math.cos(turn) / zoom, math.sin(turn) / zoom
            one = [c, -s * h / w, cx / w - c / 2 + s * h / w / 2, s * w / h, c, cy / h - s * w / h / 2 - c / 2, 0, 0, 1]
            whole = [sum(whole[3 * r + k] * one[3 * k + col] for k in range(3)) for r in range(3) for col in range(3)]
        return whole


def _copy(source, target):
    import shutil

    partial = target.with_suffix(".part")
    shutil.copyfile(source, partial)
    os.replace(partial, target)
