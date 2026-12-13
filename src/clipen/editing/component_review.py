"""Content checks that keep programme graphics tied to a moment, not a template."""

from collections import Counter

SAME_POSITION_DISTANCE = 0.03
SAME_POSITION_RUN = 3
UNIFORM_DURATION_SHARE = 0.5
UNIFORM_DURATION_MINIMUM = 4
# Shorter than this a graphic cannot be seen at normal speed; the add tools already refuse it,
# so a shorter one means a later recut squeezed it.
SHORTEST_GRAPHIC_SECONDS = 0.2
LISTED_GAPS = 3


def design_notes(timeline, elements, styles):
    """Advisory findings; heuristics never block delivery on their own."""
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    ordered = sorted(elements, key=lambda i: (i.start_frame, i.item_id))
    notes = []
    run = []
    for element in ordered:
        profile = styles.get(element.style_id, {})
        point = (profile.get("x"), profile.get("y"))
        if run and None not in point and all(abs(a - b) <= SAME_POSITION_DISTANCE for a, b in zip(point, run[-1][1])):
            run.append((element.item_id, point))
        else:
            if len(run) >= SAME_POSITION_RUN:
                notes.append({"code": "component_position_repeated", "item_ids": [i for i, _ in run]})
            run = [(element.item_id, point)] if None not in point else []
    if len(run) >= SAME_POSITION_RUN:
        notes.append({"code": "component_position_repeated", "item_ids": [i for i, _ in run]})
    if len(ordered) >= UNIFORM_DURATION_MINIMUM:
        duration, count = Counter(round(i.duration_frames / fps * 2) / 2 for i in ordered).most_common(1)[0]
        if count / len(ordered) > UNIFORM_DURATION_SHARE:
            notes.append({"code": "component_duration_uniform", "seconds": duration, "count": count})
    messages = {
        "component_position_repeated": "連續多個畫面效果擺在同一位置。請依每個畫面的人物、物件與空白處重新決定位置。",
        "component_duration_uniform": "多數畫面效果的顯示時長相同，節奏像固定節拍。請依每個瞬間的閱讀需要調整。",
    }
    return [{**note, "message": messages[note["code"]]} for note in notes]


def graphics_timing(timeline, elements):
    """When each graphic shows and how long the film runs without one.

    Measurement only: the selected Skills decide what a gap means for this film.
    """
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    end = timeline.duration_frames
    ordered = sorted(elements, key=lambda i: (i.start_frame, i.item_id))
    seconds = lambda frames: round(frames / fps, 2)
    items = [
        {
            "item_id": i.item_id,
            "name": (i.text or "").split("\n", 1)[0][:40],
            "start_seconds": seconds(i.start_frame),
            "end_seconds": seconds(i.start_frame + i.duration_frames),
            "seconds": seconds(i.duration_frames),
        }
        for i in ordered
    ]
    gaps, covered = [], 0
    for i in ordered:
        start = min(max(i.start_frame, 0), end)
        if start > covered:
            gaps.append((covered, start))
        covered = max(covered, min(i.start_frame + i.duration_frames, end))
    if end > covered:
        gaps.append((covered, end))
    gaps.sort(key=lambda g: g[0] - g[1])
    shots = [
        (c.start_frame, c.start_frame + c.duration_frames)
        for t in timeline.tracks
        if t.track_id == "video-main"
        for c in t.items
    ]
    return {
        "film_seconds": seconds(end),
        "count": len(items),
        "items": items,
        "longest_gaps": [
            {
                "start_seconds": seconds(a),
                "end_seconds": seconds(b),
                "seconds": seconds(b - a),
                "shots": sum(1 for s, e in shots if s < b and e > a),
            }
            for a, b in gaps[:LISTED_GAPS]
        ],
        "too_short_item_ids": [
            i.item_id for i in ordered if i.duration_frames < SHORTEST_GRAPHIC_SECONDS * fps
        ],
        "note": "Measured from the timeline only. The selected Skills and the brief decide whether a gap is purposeful.",
    }
