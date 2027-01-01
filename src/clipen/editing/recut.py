"""Lanes of graphics after the cut changed under them."""

from clipen.domain import TrackKind


def relane(lanes):
    """Component lanes from lists of graphics. Graphics that run past a cut may meet others after a recut:
    each keeps its lane while it fits, otherwise it moves to the first lane that is free at that time."""
    from clipen.domain import Track

    fits = lambda lane, item: all(
        i.start_frame + i.duration_frames <= item.start_frame
        or item.start_frame + item.duration_frames <= i.start_frame
        for i in lane
    )
    placed, moved = [[] for _ in lanes], []
    for n, items in enumerate(lanes):
        for item in sorted(items, key=lambda i: i.start_frame):
            (placed[n] if fits(placed[n], item) else moved).append(item)
    for item in moved:
        target = next((lane for lane in placed if fits(lane, item)), None)
        if target is None:
            target = []
            placed.append(target)
        target.append(item)
    return tuple(
        Track(
            "program-components" if n == 0 else f"program-components-{n + 1}",
            TrackKind.TITLE,
            tuple(sorted(lane, key=lambda i: i.start_frame)),
        )
        for n, lane in enumerate([l for l in placed if l])
    )
