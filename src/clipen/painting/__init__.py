"""Passages of the film the AI paints itself, every pixel of every frame, from the film's own footage.

A painting is a stretch of the film: a small script saying what happens when, and shaders saying what each pixel is.
It reads the shots it runs over (as they look in the film, and beyond their cuts), whatever was followed or cut out in
them, and type it draws. ``drawing`` draws its frames on the graphics card in a sealed page, ``materials`` finds things
in the footage, ``eyes`` shows and measures what came out, and ``film`` lays the finished frames into the film.
"""

KIND = "painting"


def is_painting(profile) -> bool:
    return profile.get("component_id") == KIND


# A painted passage's look is kept under this name, so it can be told from the timeline alone.
STYLE = "agent.painting."


def painted_items(timeline):
    """The painted passages of a film, in time order: they are its picture while they last, under every graphic."""
    items = [i for t in timeline.tracks for i in t.items if str(getattr(i, "style_id", "")).startswith(STYLE)]
    return sorted(items, key=lambda i: i.start_frame)


# How footage turns into pictures and painted pictures into film again. Without these FFmpeg rounds down on both ways,
# and a painted passage would sit two levels darker than the film around it.
EXACT = "flags=accurate_rnd+full_chroma_int+full_chroma_inp+bicubic"
