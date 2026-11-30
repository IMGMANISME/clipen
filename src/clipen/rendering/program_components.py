"""In-picture graphics: every one is a web page the AI designed, drawn by custom_components.

Graphics older films made with the retired built-in templates are no longer drawn; the AI or the
person can remove them, and the AI designs a new one in their place."""

from . import custom_components


def animation_boundaries(item, profile, timeline=None, cancel=None):
    if not custom_components.is_custom(profile):
        return {item.start_frame, item.start_frame + item.duration_frames}
    # A free design can change on any frame; the frames themselves say where.
    return (
        custom_components.changes(timeline, item, profile, cancel)
        if timeline is not None
        else set(range(item.start_frame, item.start_frame + item.duration_frames + 1))
    )


def component_bounds(draw, font_path, timeline, item, profile):
    """The graphic's box on the picture, or None for a retired built-in one that draws nothing."""
    if not custom_components.is_custom(profile):
        return None, None, 0
    box = custom_components.bounds(timeline, item, profile)
    dx, dy = round(profile.get("x", 0) * timeline.width), round(profile.get("y", 0) * timeline.height)
    return (box or (dx, dy, dx, dy)), None, 0


def draw_program_component(draw, font_path, timeline, item, profile, relative_frame=None):
    if custom_components.is_custom(profile):
        return custom_components.draw(draw, timeline, item, profile, relative_frame)
    return None
