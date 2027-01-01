"""The song an AI chose by itself: what it may compare, and the account it gives of the choice."""

from __future__ import annotations

from clipen.finishing.music_sites import UNCONFIRMED


def not_confirmed(asset):
    return (asset.get("provenance") or {}).get("license") == UNCONFIRMED


def not_confirmed_notice(names):
    """Said by Clipen about every song in the film whose terms nobody could confirm, whoever chose it."""
    from clipen.i18n import tr

    listed = "、".join(f"「{n}」" for n in names)
    return tr(
        f"配樂{listed}的授權狀態未確認。公開影片前，請到歌曲的來源頁確認可不可以用；連結在「影片資訊與配樂來源」。",
        f"The licence of {', '.join(names)} is not confirmed. Before publishing, check on the song's own page that you "
        "may use it; the link is under Film details.",
    )
