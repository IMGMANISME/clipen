"""What is done to the film after it is cut: things marked in the footage, its speed, a camera of its own over it, how one
shot becomes the next, light and colour, and words and shapes drawn into it.

Every one of these is a few numbers that stand still or go a way through time; nothing here is ready made. ``ways`` is
that one way of saying a number, ``marks`` finds things in the footage, ``drawn`` lays out words and shapes, ``engine``
makes the frames, ``recipe`` reads all of it from a timeline, and ``crew`` has several processes draw side by side."""

CAMERA, LOOK, JOIN, MARKS, FILM_LOOK = "video.camera", "video.look", "video.join", "video.marks", "video.film_look"
EFFECTS = frozenset({CAMERA, LOOK, JOIN, MARKS, FILM_LOOK})
# A drawn thing's look is kept under this name, so it can be told from the timeline alone.
STYLE = "agent.drawn."
DRAWN = "drawn"


def is_drawn(item) -> bool:
    return str(getattr(item, "style_id", "")).startswith(STYLE)


def drawn_items(timeline):
    """The words and shapes drawn into the film, the lowest track first, as the timeline shows which lies over which."""
    return [i for t in timeline.tracks for i in t.items if is_drawn(i)]


def used(timeline) -> bool:
    return bool(drawn_items(timeline)) or any(
        e.effect_id in EFFECTS for t in timeline.tracks for i in t.items for e in getattr(i, "effects", ())
    )
