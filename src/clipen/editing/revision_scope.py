"""A change round limited to parts of the film, such as the shots a person slipped.

The person names frame ranges of the version they handed over. While the AI works on that request, a save may
change only what plays mostly inside those ranges; anything else, and the film's length and frame, stays as it was.
"""

from clipen.projects import ProjectError

MAX_RANGES = 20


def problem(message):
    return ProjectError("revision_scope_invalid", message, status_code=422)


def normalize_scope(scope, duration_frames, fps):
    """The ranges a request is limited to, merged and in order, or None for a request on the whole film."""
    if scope is None:
        return None
    if not isinstance(scope, list) or not 1 <= len(scope) <= MAX_RANGES:
        raise problem(f"限定範圍需要 1 到 {MAX_RANGES} 段。")
    ranges = []
    for entry in scope:
        if not isinstance(entry, dict) or set(entry) - {"start_frame", "end_frame"}:
            raise problem("限定範圍的每一段要有 start_frame 和 end_frame。")
        start, end = entry.get("start_frame"), entry.get("end_frame")
        if (
            any(isinstance(v, bool) or not isinstance(v, int) for v in (start, end))
            or not 0 <= start < end <= duration_frames
        ):
            raise problem("限定範圍要落在影片長度內，而且開始早於結束。")
        ranges.append((start, end))
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return [
        {"start_frame": s, "end_frame": e, "start_seconds": round(s / fps, 3), "end_seconds": round(e / fps, 3)}
        for s, e in merged
    ]


def _ranges(scope):
    return [(int(r["start_frame"]), int(r["end_frame"])) for r in scope]


def inside(start, duration, scope):
    """How many of an item's frames play inside the ranges."""
    end = start + duration
    return sum(max(0, min(end, e) - max(start, s)) for s, e in _ranges(scope))


def in_scope(start, duration, scope):
    """An item belongs to the ranges when at least half of it plays inside them."""
    return inside(start, duration, scope) * 2 >= duration


def _clock(frame, fps):
    seconds = frame / fps
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def describe_scope(scope, fps):
    return "、".join(f"{_clock(s, fps)}–{_clock(e, fps)}" for s, e in _ranges(scope))


def _items(timeline):
    found = {}
    for track in timeline.tracks:
        for item in track.items:
            found[item.item_id] = (track.track_id, item)
    return found


def _describe(track_id, item, fps):
    words = getattr(item, "text", None)
    label = f"「{words[:16]}」" if words else item.item_id
    return (
        f"{track_id} {label}（{_clock(item.start_frame, fps)}–{_clock(item.start_frame + item.duration_frames, fps)}）"
    )


def outside_changes(base, timeline, scope):
    """What `timeline` changed outside the ranges compared with `base`, in words; empty when it kept to them."""
    fps = base.frame_rate.numerator / base.frame_rate.denominator
    found = []
    if (base.duration_frames, base.width, base.height, base.frame_rate) != (
        timeline.duration_frames,
        timeline.width,
        timeline.height,
        timeline.frame_rate,
    ):
        found.append("影片長度或畫面規格")
    before, after = _items(base), _items(timeline)
    for item_id in sorted(set(before) | set(after)):
        old, new = before.get(item_id), after.get(item_id)
        if old is not None and new is not None and old[0] == new[0] and old[1].to_payload() == new[1].to_payload():
            continue
        if old is not None and not in_scope(old[1].start_frame, old[1].duration_frames, scope):
            found.append(_describe(*old, fps))
        elif new is not None and not in_scope(new[1].start_frame, new[1].duration_frames, scope):
            found.append(_describe(*new, fps))
        elif old is not None and new is not None:
            # An item that crosses a range's edge may change, but not reach further outside than it did.
            spill = lambda item: item.duration_frames - inside(item.start_frame, item.duration_frames, scope)  # noqa: E731
            if spill(new[1]) > spill(old[1]):
                found.append(_describe(*new, fps))
    return found


def check_scope(base, timeline, scope):
    """Refuse a save that changes anything outside the ranges the person limited this round to."""
    found = outside_changes(base, timeline, scope)
    if found:
        fps = base.frame_rate.numerator / base.frame_rate.denominator
        listed = "；".join(found[:5]) + (f"；另有 {len(found) - 5} 處" if len(found) > 5 else "")
        raise ProjectError(
            "revision_out_of_scope",
            f"這次只能修改 {describe_scope(scope, fps)} 之間的東西，範圍外要保持原樣。這次儲存改到了範圍外：{listed}。",
            status_code=422,
        )
