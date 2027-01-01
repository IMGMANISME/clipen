"""Measured checks on a new film: whether anything in it is broken.

Broken means what no viewer would take for a choice: words said that no caption shows, a voice under the
music, a black picture, a graphic that draws nothing, words gone before they can be read, a film of the wrong
length. The Skill owns the numbers (core manifest `film_checks`). How much is designed, where and how often is
never measured. What the shots' light and the song's sections do around a cut is told as a fact to look at
(look_at), not as something to fix. A deviation the story plan declares with a reason is reported as declared.
"""

from __future__ import annotations

import json

from clipen.domain import MediaClip, TrackKind
from clipen.rendering.pace import RETIMED


def standards(skill: dict) -> dict | None:
    """The Skill's numbers, or None for a film frozen before Skills declared them."""
    value = skill.get("film_checks")
    return value if isinstance(value, dict) else None


def duration_range(standard: dict | None, intent: dict) -> tuple[float, float] | None:
    """Seconds the film should run: the person's own target when they set one, else the Skill's default."""
    target = intent.get("target_duration_seconds")
    if isinstance(target, int) and not isinstance(target, bool):
        return round(target * 0.9, 1), round(target * 1.1, 1)
    if not standard:
        return None
    table = standard.get("duration_seconds") or {}
    pair = table.get(intent.get("aspect_ratio", "16:9")) or table.get("16:9")
    return (float(pair[0]), float(pair[1])) if pair else None


# A graphic's kind as the AI named it, for films made before graphics carried their category.
_NAMED_KINDS = {"轉場": "transition", "文字": "text", "圖像": "picture", "特效": "effect"}


def graphic_kind(profile: dict, name: str) -> str:
    """transition, text, picture or effect: the category the graphic was made with, else its name's kind word."""
    if profile.get("category") in _NAMED_KINDS.values():
        return profile["category"]
    return next((kind for word, kind in _NAMED_KINDS.items() if (name or "").startswith(word)), "effect")


def _merged(spans, slack=0.0):
    out: list[list[float]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if out and start <= out[-1][1] + slack:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def heard_speech(projects, project_id, timeline) -> list[tuple[float, float]]:
    """(start, end) seconds of the film where a viewer hears someone speak.

    Two sources, since either can miss words the other caught: the words the cut's own transcription placed,
    and the speech the footage's screening heard, under every shot whose sound is kept. The screening hears
    whole phrases, so a phrase counts where the shot keeps it. A shot whose speed changes is left out: its
    sound no longer lines up with the footage's seconds."""
    from fractions import Fraction

    from .program_audio import dialogue_regions
    from .source_cards import read_speech

    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    spans = list(dialogue_regions(projects, project_id, timeline))
    for track in timeline.tracks:
        if track.kind is not TrackKind.VIDEO:
            continue
        for item in track.items:
            if not isinstance(item, MediaClip) or any(
                e.effect_id in RETIMED or (e.effect_id == "audio.source" and e.parameters.get("mode") == "mute")
                for e in item.effects
            ):
                continue
            span = item.source.span
            unit = Fraction(span.time_base.numerator, span.time_base.denominator)
            left, right = float(int(span.start_pts) * unit), float(int(span.end_pts) * unit)
            at = item.start_frame / fps
            for start, end, *_ in read_speech(projects, project_id, span.version_id, span.stream_index) or ():
                if start < right and end > left:
                    spans.append((max(start, left) - left + at, min(end, right) - left + at))
    return [(a, b) for a, b in _merged(spans)]


_KIND_WORDS = {"transition": "轉場", "text": "文字", "picture": "圖像", "effect": "特效"}


def _current_render(tools):
    from clipen.rendering import PreviewRenderRepository

    from .production_preview import render_recipe_id

    revision = tools.repository.current_revision(tools.project_id, tools.run_id).revision_id
    store = PreviewRenderRepository(tools.repository.projects)
    with tools.repository.projects.connect(tools.project_id) as db:
        rows = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview' ORDER BY sequence DESC",
            (tools.run_id,),
        ).fetchall()
    for row in rows:
        entry = json.loads(row["payload_json"])
        if entry["revision_id"] != revision or entry.get("recipe_id") != render_recipe_id():
            continue
        saved = store.get(tools.project_id, entry["render_id"])
        if saved["state"] == "succeeded":
            return entry["render_id"], store.output_path(tools.project_id, entry["render_id"], prepare=False)
    return None
