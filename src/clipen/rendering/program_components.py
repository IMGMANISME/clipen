"""In-picture graphics: every one is a web page the AI designed, drawn by custom_components.

Graphics older films made with the retired built-in templates are no longer drawn; the AI or the
person can remove them, and the AI designs a new one in their place."""

from clipen.i18n import tr
from clipen.painting import is_painting

from . import custom_components


def not_drawn(timeline, styles):
    """The retired built-in graphics in a film: [{"item_id", "seconds"}] of what a file made of it now lacks."""
    from clipen.post import DRAWN

    rate, found = timeline.frame_rate, []
    for track in timeline.tracks:
        for item in track.items:
            profile = styles.get(getattr(item, "style_id", None)) or {}
            known = is_painting(profile) or custom_components.is_custom(profile) or profile.get("component_id") == DRAWN
            if profile.get("kind") == "program_component" and not known:
                found.append({"item_id": item.item_id, "seconds": item.start_frame * rate.denominator / rate.numerator})
    return sorted(found, key=lambda one: one["seconds"])


def not_drawn_told(found):
    """That to the person, or None. key: stays the same for the same graphics, so that it is said once."""
    if not found:
        return None
    # Two in the same second are one place to look at.
    at = list(dict.fromkeys(f"{int(one['seconds']) // 60}:{int(one['seconds']) % 60:02d}" for one in found))
    *before, last = at[:5]
    if len(at) > 5:
        named = tr("、", ", ").join(at[:5]) + tr(f" 等 {len(at)} 處", f" and {len(at) - 5} more")
    else:
        named = tr("、", ", ").join(before) + tr("、", " and ") + last if before else last
    return {
        "key": ",".join(sorted(one["item_id"] for one in found)),
        "said": tr(
            f"{named} 的圖形是舊版做的，現在畫不出來，這支影片裡沒有。",
            f"The graphics at {named} were made with an earlier version and can't be drawn any more. This film is without them."
            if len(found) > 1
            else f"The graphic at {named} was made with an earlier version and can't be drawn any more. This film is without it.",
        ),
    }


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
    if is_painting(profile):
        return (0, 0, timeline.width, timeline.height), None, 0
    if not custom_components.is_custom(profile):
        return None, None, 0
    box = custom_components.bounds(timeline, item, profile)
    dx, dy = custom_components._offset(timeline, profile)
    return (box or (dx, dy, dx, dy)), None, 0


def draw_program_component(draw, font_path, timeline, item, profile, relative_frame=None):
    if custom_components.is_custom(profile):
        return custom_components.draw(draw, timeline, item, profile, relative_frame)
    return None
