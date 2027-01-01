"""How a cut sits with its song, and how its shots meet: measured on the timeline, before anything is rendered.

Two facts worth a look: a song that moves on while the picture just goes on, and two shots whose light or
colour jump at a hard cut. Neither is a fault by itself; the AI looks and decides. The Skill owns the numbers
(core manifest film_checks.cuts); a film frozen before they existed is not measured. A stretch the story plan
gives its reason (cut_reasons) is not brought up again.
"""

from __future__ import annotations

from clipen.domain import MediaClip, TrackKind


def _fps(timeline):
    return timeline.frame_rate.numerator / timeline.frame_rate.denominator


def _shots(timeline):
    return [i for t in timeline.tracks if t.kind is TrackKind.VIDEO for i in t.items if isinstance(i, MediaClip)]
