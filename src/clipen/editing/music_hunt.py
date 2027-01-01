"""One hunt for songs: what is known, what open libraries hold and what the AI finds on the web, in one order."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from clipen.finishing.catalog import same_song
from clipen.finishing.models import digest
from clipen.finishing.music_sites import UNCONFIRMED, site_of
from clipen.i18n import tr
from clipen.projects import ProjectError

from .music_scout import ScoutFailed

# With this many songs left from an earlier hunt for the same wish, nobody is asked again.
ENOUGH = 3

WHY_NO_AI = {
    "ai_unavailable": ("AI 目前不能用", "the AI is not available now"),
    "ai_limit": ("AI 的額度用完了", "the AI's quota is used up"),
    "ai_offline": ("AI 連不上網路", "the AI could not reach its service"),
    "ai_no_search": ("這個版本的 AI 不能上網搜尋", "this version of the AI cannot search the web"),
    "ai_failed": ("AI 這次沒有找成", "the AI's search did not work this time"),
}


# Why a page gave no song, as the person reads it. Those the AI can mend by naming other pages come with _MENDABLE.
WHY_NOT = {
    "search_link": ("只有搜尋工具的轉址，看不到真正的網頁", "only the search tool's own links, not the real pages"),
    "site_rules": ("網站不讓程式讀取", "the site does not let programs read it"),
    "turned_away": ("網站不讓程式讀取", "the site does not let programs read it"),
    "site": ("那裡只能線上聽，不能下載", "songs there can only be played, not downloaded"),
    "no_file": ("頁面上沒有可以直接下載的歌", "the page has no song to download directly"),
    "which_song": ("頁面上找不到那首歌", "the page does not have that song"),
    "gone": ("網頁不存在", "the page does not exist"),
    "unreadable": ("網頁打不開", "the page could not be opened"),
    "license": ("頁面寫明不能用在影片裡", "the page does not allow use in a film"),
    "may_have_singing": ("歌裡有人聲", "the song has singing"),
}
_MENDABLE = {"search_link", "site_rules", "turned_away", "site", "no_file", "which_song", "gone", "license"}
_OTHER = ("歌不適合當配樂", "the song does not suit a film")


def why_none(notes):
    """The commonest reason the AI's pages gave no song, in the person's language, and how many had it."""
    counts = {}
    for page in notes["web_left_out"]:
        words = tr(*WHY_NOT.get(page["reason"], _OTHER))
        counts[words] = counts.get(words, 0) + 1
    words = max(counts, key=counts.get, default=None)
    return words and {"why": words, "pages": counts[words]}


def wish_key(wish, tags):
    words = re.sub(r"[\W_]+", "", str(wish or "").lower())
    return digest([words, sorted(tags)])


def hunt(catalog, scout, wish, tags, cancel, *, seconds=None, exclude=(), avoid=(), told=lambda **stage: None):
    """(songs, notes): the AI's choice first, those whose terms are confirmed before the others.

    scout may be None: then only what is known and the open libraries are looked through."""
    exclude, key = frozenset(exclude), wish_key(wish, tags)
    notes = {
        "asked_ai": False,
        "ai_problem": None,
        "usage": None,
        "pages": 0,
        "left_out": {},
        "web_left_out": [],
        "unreached": [],
        "again": False,
    }
    kept = [s for s in catalog.known.hunted(key) or () if s["catalog_id"] not in exclude]
    if len(kept) >= ENOUGH:
        notes["again"] = True
        return _confirmed_first(kept), notes
    told(stage="libraries")
    on_hand, looked = catalog.look(tags, cancel, seconds=seconds, exclude=exclude)
    notes |= {k: looked[k] for k in ("left_out", "unreached")}
    found = []
    if scout is not None:
        told(stage="ai")
        try:
            asked = (wish or ", ".join(tags), seconds, on_hand, list(avoid), cancel)
            picks = scout.look(*asked, closed=catalog.known.closed_sites())
            notes |= {"asked_ai": True, "usage": scout.usage}
            found = _checked(catalog, picks, exclude, cancel, notes, told)
            failed = notes["web_left_out"]
            if failed and not any(map(from_the_web, found)) and any(p["reason"] in _MENDABLE for p in failed):
                # Every page failed: once more, told why, so it looks elsewhere instead of the film going without.
                told(stage="ai", again=True)
                picks = scout.look(*asked, closed=catalog.known.closed_sites(), failed=failed)
                notes["usage"] = _together(notes["usage"], scout.usage)
                more = _checked(catalog, picks, exclude, cancel, notes, told)
                found = more if any(map(from_the_web, more)) else found
        except ScoutFailed as failure:
            # A second look that fails leaves what the first one found.
            notes["ai_problem"] = None if notes["asked_ai"] else failure.code
        if notes["asked_ai"] and not any(map(from_the_web, found)):
            _note_nothing(scout, notes)
    if on_hand:
        catalog.known.keep(on_hand[:40])
    if found:
        # Only what the AI chose answers this wish; without it the same wish is searched again next time.
        catalog.known.keep(found, wish=key)
    # What the AI passed over still serves when its own run out.
    return _once([*_confirmed_first([*kept, *found]), *on_hand]), notes


def _together(first, second):
    """What two looks used, as one."""
    first, second = first or {}, second or {}
    counts = {k: v + second[k] for k, v in first.items() if isinstance(v, (int, float)) and k in second and second[k]}
    return {**second, **first, **counts}


def from_the_web(song):
    """Whether the AI named this song's page, rather than an open library listing it."""
    return song.get("found_by") == "ai"


def _note_nothing(scout, notes):
    """An AI that answers without having searched looks like one that searched in vain; the log tells them apart."""
    from clipen import errorlog

    said = {
        "pages": notes["pages"],
        "steps": getattr(scout, "steps", []),
        "left_out": [
            " ".join(filter(None, (_shown(p["page_url"]), p["reason"], p.get("detail")))) for p in notes["web_left_out"]
        ],
    }
    errorlog.note(f"{scout.name} looked for songs and brought none from the web", details=str(said))


def _shown(url):
    """A page as the log names it: its site and path, without what a search may have put after them."""
    return (site_of(url) + urlsplit(url).path)[:120]


def _checked(catalog, picks, exclude, cancel, notes, told):
    named = [p for p in picks if "page_url" in p]
    notes["pages"] += len(named)
    told(stage="reading", pages=len(named))
    answers = iter(catalog.confirm_each(named, cancel))
    songs, gave, closed = [], set(), {}
    for pick in picks:
        song, page = (pick["song"], None) if pick.get("song") else next(answers)
        if page is not None:
            notes["web_left_out"].append({"title": pick["title"], **page})
            if page["reason"] in {"site_rules", "turned_away", "no_file"}:
                closed[site_of(page["page_url"])] = page["reason"]
            continue
        if not pick.get("song"):
            gave.add(site_of(song["source_url"]))
        if song["catalog_id"] not in exclude:
            songs.append({**song, "why": pick["why"]})
    catalog.known.visited(gave, closed)
    return songs


def _once(songs):
    """One entry a song, the first standing."""
    seen, kept = set(), []
    for song in songs:
        names = {song["catalog_id"], same_song(song["title"], song["creator"])}
        if not names & seen:
            kept.append(song)
        seen |= names
    return kept


def _confirmed_first(songs):
    return sorted(songs, key=lambda s: s["license"] == UNCONFIRMED)


def nothing_found(notes):
    """Why a hunt has nothing to show, as the person should hear it."""
    if notes["unreached"] and not notes["asked_ai"]:
        return ProjectError("finishing_catalog_unavailable", "連不到音樂網站，請確認網路後再找一次。", status_code=409)
    return ProjectError(
        "finishing_music_unavailable", "這個感覺找不到可以用的歌，請換幾個字再找一次。", status_code=409
    )


def nothing_fetched():
    return ProjectError("finishing_music_unusable", "找到的歌都拿不到能用的檔案，請再找一次。", status_code=409)
