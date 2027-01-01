"""User-selected programme direction, separate from model-authored treatments."""

from clipen.projects import ProjectError

PROGRAM_DIRECTION = {
    "format": "program",
    "subtitle_style": "program",
    # How the film looks and how much is made comes from the person's request and the selected Skills, not from here.
    "direction": "依使用者的需求、素材與選用的 Skill 製作。",
}
# Runs started before the direction stopped assuming a travel show keep the format they were made with.
_FORMATS = ("program", "travel_program")
# Films made up to 0.6 carry these, decided by Clipen rather than by the person; nothing reads them any more.
_EARLIER = {"title_cards", "production_requirements"}


def validate_direction(value):
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or set(value) - _EARLIER != set(PROGRAM_DIRECTION)
        or value["format"] not in _FORMATS
        or value["subtitle_style"] != "program"
        or not isinstance(value["direction"], str)
        or not 1 <= len(value["direction"].strip()) <= 1000
    ):
        raise ProjectError("editing_direction_invalid", "節目方向需要明確的格式與字幕樣式。", status_code=422)
    return dict(value)
