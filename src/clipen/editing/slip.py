"""Slip a shot: it keeps where and how long it plays in the film, and shows an earlier or later stretch
of its footage, for example to let a sentence finish that the cut stopped short."""

from dataclasses import replace
from fractions import Fraction
from math import floor

from clipen.domain import TextClip
from clipen.projects import ProjectError
from clipen.rendering.pace import rate

# Picture treatment drawn for particular moments of the footage cannot follow it to other moments.
_PINNED_TO_MOMENTS = frozenset({"video.mosaic"})


def problem(message):
    return ProjectError("slip_invalid", message, status_code=422)


def room(tools, item):
    """How many frames the shot can slip earlier and later before it runs off its footage."""
    span = item.source.span
    row = next(
        (
            r
            for r in tools._source_rows()
            if r["version_id"] == span.version_id and r["stream_index"] == span.stream_index
        ),
        None,
    )
    if row is None or row.get("made"):
        # A shot of a film made as one file has nothing before or after it but the shots beside it.
        return 0, 0
    timeline = tools._timeline()
    unit = Fraction(span.time_base.numerator, span.time_base.denominator)
    fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    earlier = floor((int(span.start_pts) - int(row["start_pts"])) * unit * fps / rate(item))
    later = floor((int(row["end_pts"]) - int(span.end_pts)) * unit * fps / rate(item))
    return max(0, earlier), max(0, later)


def slipped(tools, item_id, frames):
    """The timeline with the shot moved `frames` later in its footage (earlier when negative).

    Its captions move with the speech they show and leave when that speech leaves the shot; graphics,
    music and every other shot stay where they are."""
    if isinstance(frames, bool) or not isinstance(frames, int) or frames == 0:
        raise problem("請指定要往前或往後移動幾格。")
    timeline = tools._timeline()
    video = tools._video()
    item = next((i for i in video.items if i.item_id == item_id), None)
    if item is None:
        raise problem("找不到這個鏡頭。")
    fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    earlier, later = room(tools, item)
    if not -earlier <= frames <= later:
        raise problem(
            f"這個鏡頭最多只能往前 {float(earlier / fps):.1f} 秒、往後 {float(later / fps):.1f} 秒，再過去就沒有毛片了。"
        )
    span = item.source.span
    unit = Fraction(span.time_base.numerator, span.time_base.denominator)
    shift = round(Fraction(frames) / fps * rate(item) / unit)
    moved_span = replace(span, start_pts=str(int(span.start_pts) + shift), end_pts=str(int(span.end_pts) + shift))
    removed_effects = [e.effect_id for e in item.effects if e.effect_id in _PINNED_TO_MOMENTS]
    shot = replace(
        item,
        source=replace(item.source, span=moved_span, handle_before_pts=0, handle_after_pts=0),
        effects=tuple(e for e in item.effects if e.effect_id not in _PINNED_TO_MOMENTS),
    )

    from .production_media import load_text_styles

    styles = load_text_styles(tools.repository.projects, tools.project_id)
    first, last = item.start_frame, item.start_frame + item.duration_frames
    moved, removed = [], []
    tracks = []
    for track in timeline.tracks:
        if track.track_id == video.track_id:
            tracks.append(replace(track, items=tuple(shot if i.item_id == item_id else i for i in track.items)))
            continue
        if track.track_id != "agent-subtitles":
            tracks.append(track)
            continue
        kept = []
        for caption in track.items:
            profile = styles.get(caption.style_id, {}) if isinstance(caption, TextClip) else {}
            anchored = profile.get("anchor_item_id")
            belongs = anchored == item_id or (
                anchored is None
                and first <= caption.start_frame
                and caption.start_frame + caption.duration_frames <= last
            )
            if not belongs:
                kept.append(caption)
                continue
            start = caption.start_frame - frames
            if first <= start and start + caption.duration_frames <= last:
                kept.append(replace(caption, start_frame=start))
                moved.append(caption.item_id)
            else:
                removed.append({"item_id": caption.item_id, "text": getattr(caption, "text", "")})
        tracks.append(replace(track, items=tuple(kept)))
    seconds = float(Fraction(int(moved_span.start_pts)) * unit)
    return replace(timeline, tracks=tuple(tracks)), {
        "item_id": item_id,
        "source_start_seconds": round(seconds, 3),
        "source_end_seconds": round(float(Fraction(int(moved_span.end_pts)) * unit), 3),
        "moved_captions": moved,
        "removed_captions": removed,
        "removed_effects": removed_effects,
    }
