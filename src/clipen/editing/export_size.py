"""How large a film comes out at each size and quality, measured on the film itself.

An export keeps a set picture quality, not a set bitrate, so its size is up to what is filmed: grain, leaves and
crowds take several times the room of a calm sky. A fixed number of bits per pixel was therefore out by a half on
some films. Here a few short moments spread over the film are made exactly as the export would make them, and the
whole film is worked out from those. That takes some seconds, so it runs beside the export dialog, which shows a
rough range until it is done. Nothing is kept on disk.
"""

from __future__ import annotations

import json
import math
import statistics
import tempfile
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from clipen import errorlog
from clipen.domain import ClipSource, MediaClip, SourceSpan, TrackKind
from clipen.rendering import hdr

from .aspect import aspect_of, canvas

QUALITIES = ("best", "high")
# The near-lossless cut an export draws its graphics over; it takes room while the export runs.
CUT = "cut"
# Bits per pixel per frame, from films Clipen exported: calm and clean ones near the first number, busy or grainy
# ones near the last.
_ROUGH = {"best": (0.09, 0.35, 0.9), "high": (0.05, 0.2, 0.55), CUT: (0.1, 0.6, 1.6)}
# What the AAC encoder makes of the 320 kbit/s it is asked for, between 250 and 320 in films with sound throughout.
_AUDIO_BITS_PER_SECOND = 290_000
# Many short moments rather than a few long ones: a picture that moves in bursts is easily caught at the wrong time.
_MOMENTS = 24
_MOMENT_FRAMES = 18
# x264 looks ahead to decide what is worth keeping, so the last frames of a moment, with nothing after them, come out
# this much smaller than the same frames do in a shot that goes on.
_TAIL, _TAIL_SHARE = 6, 1 / 1.4
# Every moment is encoded at this quality; the others differ from it by nearly the same share all through a film,
# so one moment in three tells how much.
_USUAL = "best"
# The presets an export uses take twice as long and come out within a few percent of this one.
_PRESET = "medium"
# From this size on a quarter of the picture is encoded, a different one from moment to moment.
_QUARTERS_FROM = 2160
_KEYFRAME_EVERY = 250
# Nobody has looked at the dialog for this long: it was closed.
_UNWATCHED_SECONDS = 15
_KEPT_FILMS = 8
# Everything else changes over the shot, so its moment is reached by drawing the shot from its start.
_STEADY = {"video.grade", "video.reframe", "video.punch_in"}
_AT_CUTS = {"video.transition", "video.transition_out", "video.fade"}

_guard = threading.Lock()
_films: dict[tuple[str, str], dict[int, dict]] = {}
_job: "_Job | None" = None
_at_work: weakref.WeakSet = weakref.WeakSet()  # Also one that was told to end and has not yet.


@dataclass(frozen=True)
class _Moment:
    shot: int
    offset: int
    frames: int
    qualities: tuple[str, ...]
    quarter: int | None
    goes_on: bool


class _Job:
    def __init__(self, key):
        self.key, self.cancel, self.seen, self.thread = key, threading.Event(), time.monotonic(), None


def _seconds(timeline) -> float:
    return timeline.duration_frames * timeline.frame_rate.denominator / timeline.frame_rate.numerator


def rough(timeline, side) -> dict | None:
    """What a film this long may come to without having looked at it: (least, likely, most) bytes by quality."""
    aspect = aspect_of(timeline.width, timeline.height)
    if aspect is None or timeline.duration_frames <= 0:
        return None
    width, height = canvas(aspect, side)
    pixels = width * height * timeline.duration_frames
    # More pixels of the same scene need fewer bits each, but for grain, which is as fine as the picture.
    fewer = min(1, math.sqrt(1280 * 720 / (width * height)))
    sound = _AUDIO_BITS_PER_SECOND * _seconds(timeline)
    return {
        quality: tuple(round((b * pixels * share + sound) / 8) for b, share in zip(bits, (fewer, fewer, 1)))
        for quality, bits in _ROUGH.items()
    }


# What a film that is there as one 1080p file (onefilm/making.py) comes to at 720p, against its own bytes: (least, usual, most) of
# eleven films, measured.
_OF_MADE = {"best": (0.48, 0.58, 0.75), "high": (0.25, 0.33, 0.42)}


def from_made(timeline, side, made) -> dict | None:
    """What a film that is there as one file comes to at 720p, told at once from that file. made: its bytes at 1080p."""
    if side != 720 or not made:
        return None
    sound = _AUDIO_BITS_PER_SECOND * _seconds(timeline) / 8
    picture = max(0, made - sound)
    found = {quality: tuple(round(picture * share + sound) for share in shares) for quality, shares in _OF_MADE.items()}
    return found | {CUT: rough(timeline, side)[CUT]}


def estimate(project_id, revision, side, made=None) -> dict | None:
    """{"measured": bool, quality: (least, likely, most)} as far as it is known now. made: as from_made() takes it."""
    with _guard:
        measured = _films.get((project_id, revision.revision_id), {}).get(side)
    if measured:
        return {"measured": True, **measured}
    if near := from_made(revision.timeline, side, made):
        return {"measured": False, **near}
    guess = rough(revision.timeline, side)
    return guess and {"measured": False, **guess}


# Measuring beside the dialog


def watch(repository, project_id, run_id, revision, sides) -> bool:
    """The dialog is open: measure what is not known yet, one film at a time. Whether that is still under way."""
    global _job
    key = (project_id, revision.revision_id)
    with _guard:
        known = _films.get(key, {})
        # One that could not be measured is known as None and not tried again.
        missing = [side for side in sorted(sides, key=lambda s: (s != 1080, s)) if side not in known]
        if not missing or aspect_of(revision.timeline.width, revision.timeline.height) is None:
            return False
        if _job is not None and _job.key == key and not _job.cancel.is_set():
            _job.seen = time.monotonic()
            return True
        if _job is not None:
            _job.cancel.set()
        job = _job = _Job(key)
        job.thread = threading.Thread(
            target=_measure_all,
            args=(job, repository, project_id, run_id, revision, missing),
            name="clipen-export-size",
            daemon=True,
        )
        _at_work.add(job.thread)
        job.thread.start()
    return True


def measure_now(repository, project_id, run_id, revision, side) -> dict | None:
    """Measures one size while the caller waits, in place of whatever is being measured beside the dialog."""
    global _job
    stop()
    with _guard:
        job = _job = _Job((project_id, revision.revision_id))
    try:
        return measure(repository, project_id, run_id, revision, side, job.cancel)
    finally:
        with _guard:
            if _job is job:
                _job = None


def stop(wait_seconds: float = 0) -> None:
    """End it. With seconds: come back when nothing reads the project any more, or they are over."""
    with _guard:
        if _job is not None:
            _job.cancel.set()
        threads = list(_at_work)
    until = time.monotonic() + wait_seconds
    for thread in threads if wait_seconds else ():
        thread.join(max(0.0, until - time.monotonic()))


def _measure_all(job, repository, project_id, run_id, revision, sides):
    global _job
    done = threading.Event()

    def look():
        while not done.wait(1):
            if time.monotonic() - job.seen > _UNWATCHED_SECONDS:
                job.cancel.set()

    threading.Thread(target=look, name="clipen-export-size-watch", daemon=True).start()
    try:
        for side in sides:
            if job.cancel.is_set():
                return
            measure(repository, project_id, run_id, revision, side, job.cancel)
    finally:
        done.set()
        with _guard:
            if _job is job:
                _job = None


def measure(repository, project_id, run_id, revision, side, cancel) -> dict | None:
    """Measures one size now and remembers it; None when it was cancelled or could not be done."""
    try:
        found = _measure(repository, project_id, run_id, revision, side, cancel)
    except Exception as error:
        if cancel.is_set():
            return None
        # Only the estimate stays rough: an export that has the same trouble will say what it is.
        errorlog.note("export size", error, getattr(error, "details", ""))
        found = None
    key = (project_id, revision.revision_id)
    with _guard:
        film = _films.pop(key, {})
        film[side] = found
        _films[key] = film
        while len(_films) > _KEPT_FILMS:
            _films.pop(next(iter(_films)))
    return found


# One size of one film


def _measure(repository, project_id, run_id, revision, side, cancel) -> dict:
    from clipen.media import MediaPreviewRepository
    from clipen.painting import painted_items
    from clipen.rendering import FfmpegPreviewRenderer
    from clipen.rendering.hardware import encoder
    from clipen.rendering.shots import WORKERS

    timeline = revision.timeline
    width, height = canvas(aspect_of(timeline.width, timeline.height), side)
    film = replace(timeline, width=width, height=height)
    shots = next(t for t in timeline.tracks if t.kind is TrackKind.VIDEO and t.items).items
    painted = painted_items(timeline)
    titles = [i for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items if i not in painted]
    preview = _preview(repository, project_id, run_id, revision)
    renderer = FfmpegPreviewRenderer(
        MediaPreviewRepository(repository.projects), hardware_acceleration=encoder() is not None, quality="high"
    )

    def shows(items, start, frames):
        return any(i.start_frame < start + frames and start < i.start_frame + i.duration_frames for i in items)

    def look(number, moment, work):
        start = shots[moment.shot].start_frame + moment.offset
        cut, whole = preview
        near = Path(work) / f"{number}.mp4"
        view = _view(film, moment.quarter)
        if shows(painted, start, moment.frames) and (cut or whole):
            _again(cut or whole, near, start, moment, film, view, renderer, cancel)
        else:
            _draw(renderer, project_id, film, shots[moment.shot], moment, view, near, cancel)
        found = _encoded(near, moment, renderer, cancel)
        if whole and shows(titles, start, moment.frames):
            # The review film already has its graphics: what they add there, they add here.
            over = _encoded(whole, moment, renderer, cancel, start=start, film=film, view=view)
            under = _encoded(cut, moment, renderer, cancel, start=start, film=film, view=view) if cut else None
            found |= {q: _with_graphics(found[q], over[q], under and under[q]) for q in over}
        whole_picture = 1 if moment.quarter is None else 4
        return {q: (first * whole_picture, rest * whole_picture) for q, (first, rest) in found.items()}

    with tempfile.TemporaryDirectory(prefix="clipen-size-") as work, ThreadPoolExecutor(min(3, WORKERS)) as pool:
        waiting = [pool.submit(look, n, moment, work) for n, moment in enumerate(_moments(shots, timeline, side))]
        try:
            samples = [future.result() for future in waiting]
        except BaseException:
            for future in waiting:
                future.cancel()
            raise
    sound = _sound(preview[1], cancel) * _seconds(timeline) / 8
    return _whole(samples, [shot.duration_frames for shot in shots], sound)


def _moments(shots, timeline, side) -> list[_Moment]:
    """Moments at even distances through the film, each within one shot."""
    count = min(_MOMENTS, math.ceil(timeline.duration_frames / _MOMENT_FRAMES))
    found = []
    for n in range(count):
        at = int((n + 0.5) * timeline.duration_frames / count)
        index = next((k for k, s in enumerate(shots) if s.start_frame <= at < s.start_frame + s.duration_frames), None)
        if index is None:
            continue
        length = shots[index].duration_frames
        frames = min(length, _MOMENT_FRAMES)
        offset = min(max(0, at - shots[index].start_frame - frames // 2), length - frames)
        quarter = n % 4 if side >= _QUARTERS_FROM else None
        qualities = QUALITIES if n % 3 == min(1, count - 1) else (_USUAL,)
        found.append(_Moment(index, offset, frames, qualities, quarter, offset + frames + _TAIL <= length))
    return found


def _part(item, moment, rate) -> tuple[MediaClip, int]:
    """The shot cut down to the moment, and how many frames still come before it."""
    effects = tuple(e for e in item.effects if e.effect_id.startswith("video.") and e.effect_id not in _AT_CUTS)
    if any(e.effect_id not in _STEADY for e in effects):
        return replace(item, effects=effects), moment.offset
    span = item.source.span
    ticks = span.time_base.denominator * rate.denominator / (span.time_base.numerator * rate.numerator)
    start = int(span.start_pts) + round(moment.offset * ticks)
    # One frame more than is used, so a footage frame that falls a hair late is still there.
    end = min(int(span.end_pts), start + round((moment.frames + 1) * ticks))
    part = SourceSpan(span.version_id, span.stream_index, str(start), str(max(start + 1, end)), span.time_base)
    return replace(item, duration_frames=moment.frames, source=ClipSource(part), effects=effects), 0


def _draw(renderer, project_id, film, shot, moment, view, target, cancel):
    """The moment's footage as the export's first step makes it."""
    from clipen.finishing.audio import run_process
    from clipen.media.handles import passed

    item, before = _part(shot, moment, film.frame_rate)
    opened = []
    try:
        command, filters = _head(renderer), []
        index, duration, source = renderer._add_input(command, opened, project_id, item)
        stream = renderer._stream_index(
            item.source.span.stream_index, source.video_stream_indices, "preview_video_stream_missing"
        )
        renderer.shot_filters(filters, f"{index}:{stream}", duration, item, None, film, 0, hdr.of(source, stream))
        within = f"trim=start_frame={before}:end_frame={before + moment.frames},setpts=PTS-STARTPTS"
        filters.append(f"[v0]{within},{view}[v]")
        command += ["-filter_complex", ";".join(filters), *_near_lossless(renderer, film, moment.frames), str(target)]
        run_process(command, cancel, pass_fds=passed(tuple(s.descriptor for s in opened)), timeout=300)
    finally:
        for source in opened:
            source.close()


def _again(path, target, start, moment, film, view, renderer, cancel):
    """The same for a painted passage, whose picture is taken from the review film."""
    from clipen.finishing.audio import run_process

    command = [*_head(renderer), "-ss", _clock(start, film), "-i", str(path)]
    command += ["-filter_complex", f"[0:v]{_fit(film)},{view}[v]"]
    run_process([*command, *_near_lossless(renderer, film, moment.frames), str(target)], cancel, timeout=300)


def _head(renderer):
    return [renderer.executable, "-v", "error", "-nostdin", "-y", "-filter_complex_threads", "2"]


def _near_lossless(renderer, film, frames):
    rate = f"{film.frame_rate.numerator}/{film.frame_rate.denominator}"
    return ["-map", "[v]", "-an", "-frames:v", str(frames), "-r", rate, *renderer.video_codec(intermediate=True)]


def _clock(start, film) -> str:
    # Half a frame early, so rounding never skips the frame meant.
    return f"{max(0, start - 0.5) * film.frame_rate.denominator / film.frame_rate.numerator:.6f}"


def _fit(film) -> str:
    return f"scale={film.width}:{film.height},setsar=1,format=yuv420p"


def _view(film, quarter) -> str:
    if quarter is None:
        return "null"
    # Half the width and height, kept even as x264 needs.
    width, height = film.width // 4 * 2, film.height // 4 * 2
    return f"crop={width}:{height}:{quarter % 2 * (film.width - width)}:{quarter // 2 * (film.height - height)}"


def _encoded(path, moment, renderer, cancel, *, start=None, film=None, view=None) -> dict[str, tuple[float, float]]:
    """(first frame, each frame after it) in bytes at each of the moment's qualities; for a near-lossless moment,
    also as that file stands, under CUT."""
    from clipen.finishing.audio import run_process

    asked = moment.qualities
    seek, fit = ([], "null") if start is None else (["-ss", _clock(start, film)], f"{_fit(film)},{view}")
    command = [*_head(renderer), *seek, "-i", str(path)]
    command += ["-filter_complex", f"[0:v]{fit},split={len(asked)}" + "".join(f"[q{n}]" for n in range(len(asked)))]
    for n, quality in enumerate(asked):
        crf, _ = renderer.EXPORT_QUALITIES[quality]
        command += ["-map", f"[q{n}]", f"-c:v:{n}", "libx264", f"-preset:v:{n}", _PRESET, f"-crf:v:{n}", str(crf)]
    names = [*asked]
    if start is None:
        command += ["-map", "0:v", f"-c:v:{len(asked)}", "copy"]
        names.append(CUT)
    raw = run_process([*command, "-frames:v", str(moment.frames), "-f", "framecrc", "-"], cancel, timeout=300)
    packets = [[] for _ in names]
    for line in raw.decode("ascii", "replace").splitlines():
        if line and not line.startswith("#"):
            fields = line.split(",")
            packets[int(fields[0])].append(int(fields[4]))
    return {name: _split(sizes, moment.goes_on) for name, sizes in zip(names, packets)}


def _split(sizes, goes_on) -> tuple[float, float]:
    first, rest = sizes[0], sizes[1:]
    if not rest:
        return first, first
    inside, tail = rest[:-_TAIL], rest[-_TAIL:]
    return first, (sum(inside) + sum(tail) / (_TAIL_SHARE if goes_on else 1)) / len(rest)


def _with_graphics(footage, over, under):
    if under is None:
        # Without the film as it was before its graphics, it can only be said to be at least this much.
        return tuple(max(a, b) for a, b in zip(footage, over))
    # A graphic that hides the footage saves the same share of it; whatever else it adds, it adds.
    return tuple(a * min(1.0, o / max(1.0, u)) + max(0.0, o - u) for a, o, u in zip(footage, over, under))


def _sound(whole, cancel) -> float:
    """Bits per second of the film's sound; a silent film's takes next to nothing, as in its review film."""
    from clipen.finishing.audio import run_process

    if whole is None:
        return _AUDIO_BITS_PER_SECOND
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=bit_rate", "-of"]
    rate = run_process([*command, "csv=p=0", str(whole)], cancel, timeout=20).decode().strip()
    # The review film's sound is asked for at half of the export's.
    return min(_AUDIO_BITS_PER_SECOND, 2 * int(rate)) if rate.isdigit() else _AUDIO_BITS_PER_SECOND


def _whole(samples, shots, sound) -> dict[str, tuple[int, int, int]]:
    """The whole film from its moments, with the range its size should land in."""
    keyframes = sum(math.ceil(length / _KEYFRAME_EVERY) for length in shots)
    others = sum(shots) - keyframes

    def film(sample, name):
        return keyframes * sample[name][0] + others * sample[name][1]

    usual = [film(sample, _USUAL) for sample in samples]
    likely = statistics.fmean(usual)
    # Most films land within a fifth of it; few moments that differ much say less about the rest of the film.
    doubt = 1.5 * statistics.stdev(usual) / math.sqrt(len(usual)) / max(1, likely) if len(usual) > 1 else 0.25
    spread = min(0.4, max(0.2, doubt))
    result = {}
    for name in (*QUALITIES, CUT):
        both = [sample for sample in samples if name in sample]
        share = sum(film(sample, name) for sample in both) / max(1, sum(film(sample, _USUAL) for sample in both))
        result[name] = tuple(round(likely * share * part + sound) for part in (1 - spread, 1, 1 + spread))
    return result


def _preview(repository, project_id, run_id, revision) -> tuple[Path | None, Path | None]:
    """The review film of this very version without its graphics and with them, where they are still there."""
    from clipen.media import MediaPreviewRepository
    from clipen.projects import ProjectError
    from clipen.rendering import FfmpegPreviewRenderer
    from clipen.rendering.storage import PreviewRenderRepository

    store = PreviewRenderRepository(repository.projects)
    with repository.projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview' "
            "ORDER BY sequence DESC",
            (run_id,),
        ).fetchall()
    for row in rows:
        entry = json.loads(row["payload_json"])
        if entry["revision_id"] != revision.revision_id:
            continue
        try:
            whole = store.media_path(project_id, entry["render_id"])
        except ProjectError:
            continue
        renderer = FfmpegPreviewRenderer(MediaPreviewRepository(repository.projects))
        for size in [entry.get("size"), None]:
            timeline = replace(revision.timeline, width=size[0], height=size[1]) if size else revision.timeline
            cut = renderer.media_cache_path(project_id, timeline)
            if cut is not None and cut.is_file():
                return cut, whole
        return None, whole
    return None, None
