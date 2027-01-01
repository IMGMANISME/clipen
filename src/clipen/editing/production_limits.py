"""Session-scoped production bounds and the timeline counts they are checked against."""

from dataclasses import dataclass
from fractions import Fraction

from clipen.domain import EditTimeline, MediaClip, TrackKind


@dataclass(frozen=True, slots=True)
class TimelineStats:
    duration_seconds: float
    clip_count: int
    longest_clip_seconds: float
    title_count: int
    effect_count: int


def timeline_stats(timeline: EditTimeline) -> TimelineStats:
    frame_rate = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    video = next((track for track in timeline.tracks if track.kind is TrackKind.VIDEO), None)
    clips = () if video is None else video.items
    clip_seconds = [Fraction(item.duration_frames, 1) / frame_rate for item in clips]
    return TimelineStats(
        float(Fraction(timeline.duration_frames, 1) / frame_rate),
        len(clips),
        float(max(clip_seconds, default=Fraction(0, 1))),
        sum(len(track.items) for track in timeline.tracks if track.kind is TrackKind.TITLE),
        sum(len(item.effects) for track in timeline.tracks for item in track.items if isinstance(item, MediaClip)),
    )


@dataclass(frozen=True)
class ProductionLimits:
    duration_seconds: int = 75
    clips: int = 30
    titles: int = 96
    components: int = 48
    effects: int = 256
    delivery_min_seconds: int = 30


def effective_target(tools):
    """The person's target length, or when they left it empty, the top of the Skill's default range."""
    from .film_checks import duration_range, standards

    intent = tools._session_value()["intent"]
    if "target_duration_seconds" in intent:
        return intent["target_duration_seconds"]
    bounds = duration_range(standards(tools._skill_value()), intent)
    return round(bounds[1]) if bounds else 60


def limits_for(tools):
    target = effective_target(tools)
    return (
        ProductionLimits(max(75, round(target * 1.1)), 180, 960, 128, 1024, round(target * 0.9))
        if target > 75
        # A film of a few seconds is a film too: only its own length says when it is too short.
        else ProductionLimits(delivery_min_seconds=min(30, round(target * 0.9)))
    )


def is_one_film(tools, timeline):
    """Whether the version is a film made whole (editing/one_film.py): its shots are stretches of one finished file."""
    video = next((t for t in timeline.tracks if t.kind is TrackKind.VIDEO), None)
    versions = {i.source.span.version_id for i in video.items if isinstance(i, MediaClip)} if video else set()
    if len(versions) != 1:
        return False
    with tools.repository.projects.connect(tools.project_id) as db:
        row = db.execute(
            "SELECT a.relative_path FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id WHERE v.version_id=? AND a.role='added'",
            (next(iter(versions)),),
        ).fetchone()
    return row is not None and row["relative_path"].startswith(".films/")
