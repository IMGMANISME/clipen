"""User-selected programme direction, separate from model-authored treatments."""

from clipen.projects import ProjectError

PROGRAM_DIRECTION = {
    "format": "program",
    "title_cards": False,
    "subtitle_style": "program",
    # How the story is told comes from the selected Skills and the person's request, not from here.
    "direction": "依使用者的需求、素材與選用的 Skill 製作。",
}
# Runs started before the direction stopped assuming a travel show keep the format they were made with.
_FORMATS = ("program", "travel_program")

FULL_PRODUCTION_REQUIREMENTS = {"music": True, "editing": True, "transitions": True}


def validate_direction(value):
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or set(value) not in (set(PROGRAM_DIRECTION), set(PROGRAM_DIRECTION) | {"production_requirements"})
        or value["format"] not in _FORMATS
        or value["title_cards"] is not False
        or value["subtitle_style"] != "program"
        or not isinstance(value["direction"], str)
        or not 1 <= len(value["direction"].strip()) <= 1000
    ):
        raise ProjectError(
            "editing_direction_invalid", "節目方向需要明確的格式、字幕樣式與不使用字卡設定。", status_code=422
        )
    requirements = value.get("production_requirements")
    if "production_requirements" in value and (
        not isinstance(requirements, dict)
        or set(requirements) != set(FULL_PRODUCTION_REQUIREMENTS)
        or any(type(v) is not bool for v in requirements.values())
    ):
        raise ProjectError(
            "editing_direction_invalid", "後製需求需明確指定 music、editing、transitions。", status_code=422
        )
    return dict(value)


def direction_for(tools):
    return tools.repository.creative_direction(tools.project_id, tools.run_id)


def direction_issues(tools):
    if direction_for(tools).get("title_cards") is not False:
        return []
    from clipen.domain import TrackKind

    issues = [
        {"code": "title_cards_disabled", "item_id": i.item_id}
        for t in tools._timeline().tracks
        if t.kind is TrackKind.TITLE
        and t.track_id not in {"agent-subtitles", "program-components"}
        and not t.track_id.startswith("program-components-")
        for i in t.items
    ]
    from .production_media import load_text_styles

    styles = load_text_styles(tools.repository.projects, tools.project_id)
    issues += [
        {"code": "program_subtitle_style_required", "item_id": i.item_id}
        for t in tools._timeline().tracks
        if t.track_id == "agent-subtitles"
        for i in t.items
        if styles.get(i.style_id, {}).get("kind") != "program_subtitle"
    ]
    from .speech_quality import speech_flags

    issues += [
        {
            "code": "subtitle_draft_unreliable",
            "item_id": i.item_id,
            "message": "ASR 有可疑重複詞。請以 source_excerpt 選擇可用字串，或移除這段字幕並保留原音。",
        }
        for t in tools._timeline().tracks
        if t.track_id == "agent-subtitles"
        for i in t.items
        if (p := styles.get(i.style_id, {})).get("verification") == "asr_draft"
        and speech_flags(i.text if p.get("source_excerpt") else p.get("source_text", i.text))
    ]
    return issues
