"""What a film was settled on before it began, and what may change it afterwards.

The page reads the person's request for the settings they wrote into it (length, shape, captions, music), and asks
them where a setting they chose says something else. What comes here is the outcome: nobody guesses at it again, and
the AI does not change it. Only the person changes it, by saying so when they ask for a revision.
"""

from __future__ import annotations

import re

from clipen.projects import ProjectError

SETTINGS = ("length", "shape", "captions", "music")
CAPTIONS = ("none", "wanted")

_ABOUT = {
    "captions": r"字幕|字卡|上字|放字|文字|\b(?:captions?|subtitles?|subs|text)\b",
    "music": r"配樂|音樂|背景樂|歌|\b(?:bgm|music|soundtrack|songs?|track)\b",
    "shape": r"直式|橫式|直版|橫版|直向|橫向|方形|比例|\d+\s*[:：比]\s*\d+|\b(?:vertical|portrait|landscape|horizontal|square|aspect|ratio)\b",
    "length": r"片長|總長|全長|長度|時長|分鐘|\b(?:length|duration|minutes?|mins?|runtime)\b",
}
_REFUSED = (
    r"(?:不要|不用|不需要|不想要|別|沒有|無|拿掉|去掉|刪掉|關掉|\b(?:no|without|remove|drop|don't|do not|turn off)\b)"
)


def speaks_of(text: str, setting: str) -> bool:
    return re.search(_ABOUT[setting], text or "", re.IGNORECASE) is not None


def _refuses(text: str, setting: str) -> bool:
    about = _ABOUT[setting]
    return bool(
        re.search(rf"{_REFUSED}[^，。,.;；\n]{{0,8}}(?:{about})", text, re.IGNORECASE)
        or re.search(rf"(?:{about})\s*(?:也|都|還是)?{_REFUSED}", text, re.IGNORECASE)
    )


def checked(production: dict) -> dict:
    """The settled values as the page sent them, or a refusal; {} when the request and the person left them open."""
    captions, no_music, overruled = (production.get(k) for k in ("captions", "no_music", "brief_overruled"))
    if captions is not None and captions not in CAPTIONS:
        raise ProjectError("production_input_invalid", "字幕設定不正確。", status_code=422)
    if (language := production.get("caption_language")) not in (None, "spoken"):
        raise ProjectError("production_input_invalid", "字幕設定不正確。", status_code=422)
    if no_music is not None and no_music is not True:
        raise ProjectError("production_input_invalid", "配樂設定不正確。", status_code=422)
    if no_music and production.get("music_asset_id"):
        raise ProjectError("production_input_invalid", "不放配樂時不能同時指定一首歌。", status_code=422)
    if overruled is not None and (
        not isinstance(overruled, list)
        or not 0 < len(overruled) <= len(SETTINGS)
        or not all(
            isinstance(row, dict)
            and set(row) == {"setting", "words"}
            and row["setting"] in SETTINGS
            and isinstance(row["words"], str)
            and 0 < len(row["words"].strip()) <= 500
            for row in overruled
        )
        or len({row["setting"] for row in overruled}) != len(overruled)
    ):
        raise ProjectError("production_input_invalid", "要求和設定的選擇格式不正確。", status_code=422)
    return {
        **({"captions": captions} if captions else {}),
        **({"caption_language": language} if language else {}),
        **({"no_music": True} if no_music else {}),
        **({"brief_overruled": overruled} if overruled else {}),
    }


def without_music(intent: dict) -> bool:
    return (intent.get("music_choice") or {}).get("mode") == "none"


def asked_words(request: dict) -> list[str]:
    """What the person wrote when they asked for this revision: the request itself and the notes sent with it."""
    notes = (request.get("references") or {}).get("items") or ()
    return [
        text
        for text in (request.get("instruction"), *(n.get("note") for n in notes if isinstance(n, dict)))
        if isinstance(text, str) and text.strip()
    ]


def follow_revision(intent: dict, *, new_music: bool) -> None:
    """A revision that speaks of captions or music settles them anew; what was agreed for the first cut gives way.

    Only the person's words do this. A request about something else leaves the settings as they were."""
    said = asked_words(intent.get("latest_revision_request") or {})
    if "captions" in intent and any(
        speaks_of(text, "captions") and _refuses(text, "captions") == (intent["captions"] == "wanted") for text in said
    ):
        intent.pop("captions")
    if without_music(intent) and (
        new_music or any(speaks_of(text, "music") and not _refuses(text, "music") for text in said)
    ):
        intent["music_choice"] = None
