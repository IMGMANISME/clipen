"""Lines said in the cut that Clipen is not sure of: they stay off the captions until the person has heard them.

A wrong caption is worse than none. The recogniser cannot say which words it got wrong, but a line gives itself away
in one of these: the recogniser scored it low, the footage's first listen wrote it another way, it loops, or it is in
a language Clipen does not caption. Such a line is told to the AI and shown to the person with the moment to listen
to; the person's own words settle it.
"""

import unicodedata
from difflib import SequenceMatcher
from fractions import Fraction

from clipen.analysis.model_config import AUTO, OTHER
from clipen.analysis.transcription import unsure
from clipen.projects import ProjectError

# How much of a line the other reading must have in the same order. Under it, one of the two misheard.
_AGREES = 0.8
# Characters said the same way that either reading may pick.
_SAME = str.maketrans("她它牠妳祢得地", "他他他你你的的")


def _letters(text):
    return "".join(
        c.casefold() for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c)[0] in "LN"
    ).translate(_SAME)


def agreement(line, other):
    """The share of a line's letters the other reading has too, in order."""
    line, other = _letters(line), _letters(other)
    if not line:
        return 1.0
    matcher = SequenceMatcher(None, line, other, autojunk=False)
    return sum(block.size for block in matcher.get_matching_blocks()) / len(line)


def _seconds(source):
    unit = Fraction(source["time_base"]["num"], source["time_base"]["den"])
    return float(int(source["start_pts"]) * unit), float(int(source["end_pts"]) * unit)


def doubt(cue, first_listen):
    """(why a line is doubted, how the first listen wrote it), or (None, None) for a line to caption.

    first_listen: the footage's lines as the background listen has them, None when it told no languages apart."""
    from .speech_quality import speech_flags

    if cue.get("verification") != "asr_draft":
        return None, None
    if cue.get("language") == OTHER:
        return "language", None
    if speech_flags(cue["text"]):
        return "repeats", None
    other = None
    if first_listen is not None and cue.get("source"):
        left, right = _seconds(cue["source"])
        other = " ".join(line[2] for line in first_listen if line[0] < right and line[1] > left)
        if agreement(cue["text"], other) < _AGREES:
            return "two_ways", other
    if cue.get("confidence") is not None and unsure(cue["confidence"]):
        return "unclear", other if other and _letters(other) != _letters(cue["text"]) else None
    return None, None


def settled(tools, timeline=None):
    """The lines whose captions carry the person's own words: {cue_id: those words}."""
    from .production_media import load_text_styles

    styles = load_text_styles(tools.repository.projects, tools.project_id)
    pages = {}
    for track in (timeline or tools._timeline()).tracks:
        if track.track_id != "agent-subtitles":
            continue
        for caption in sorted(track.items, key=lambda c: c.start_frame):
            profile = styles.get(caption.style_id, {})
            if profile.get("cue_id") and profile.get("translation") is None:
                pages.setdefault(profile["cue_id"], []).append((caption.text, profile))
    found = {}
    for cue_id, shown in pages.items():
        if any(profile.get("verification") == "user_corrected" for _, profile in shown):
            # Corrected on the timeline since: the line is what its pages say now.
            found[cue_id] = "".join(
                text if n == 0 or not (text[:1].isascii() and shown[n - 1][0][-1:].isascii()) else " " + text
                for n, (text, _) in enumerate(shown)
            )
        elif shown[0][1].get("verification") == "told_by_person":
            found[cue_id] = shown[0][1]["source_text"]
    return found


def in_the_persons_words(cue, text):
    """A cue as the person says it goes. Word times stay only where they are the same words."""
    text = text.strip()
    same = _letters(text) == _letters(cue["text"]) and len(text) == len(cue["text"])
    return {
        **cue,
        "text": text,
        "verification": "told_by_person",
        "wording_authority": "user",
        "words": cue.get("words", []) if same else [],
    }


def left_out(tools, cues=None):
    """Every doubted line of the current cut that the person has not settled, in film order:
    [{cue, why, other}]."""
    from .source_cards import read_speech

    if cues is None:
        cues = tools.list_transcripts({"include_drafts": True}).payload["cues"]
    said = settled(tools)
    begins = {
        (row["version_id"], row["stream_index"]): float(
            int(row["start_pts"]) * Fraction(row["time_base"]["num"], row["time_base"]["den"])
        )
        for row in tools._source_rows()
    }
    from .caption_reading import doubts, utterance

    listens, found, read = {}, [], doubts(tools)
    for cue in cues:
        if cue["cue_id"] in said:
            continue
        if (unread := read.get(utterance(cue))) is not None:
            found.append({"cue": cue, "why": "no_sense", "other": None, "guess": unread["guess"]})
            continue
        source = cue.get("source") or {}
        key = (source.get("version_id"), source.get("stream_index"))
        if key not in listens:
            heard = read_speech(tools.repository.projects, tools.project_id, *key, AUTO) if key in begins else None
            # A listen counts from where the footage begins; the cut counts in the footage's own clock.
            listens[key] = heard and [(line[0] + begins[key], line[1] + begins[key], line[2]) for line in heard]
        why, other = doubt(cue, listens[key])
        if why:
            found.append({"cue": cue, "why": why, "other": other})
    return found


def for_the_person(tools):
    """The doubted lines as the page shows them: the moment, what Clipen thinks was said, and why it held back."""
    from .caption_reading import doubts

    if not any(t.track_id == "agent-subtitles" for t in tools._timeline().tracks) and not doubts(tools):
        return []  # A film without captions leaves nothing out.
    from .evidence_jobs import _captioned_cues

    captioned = set().union(*_captioned_cues(tools, tools._timeline()).values(), ())
    return [
        {
            "cue_id": row["cue"]["cue_id"],
            "start_frame": row["cue"]["start_frame"],
            "duration_frames": row["cue"]["duration_frames"],
            "text": row["cue"]["text"],
            "language": row["cue"].get("language"),
            "why": row["why"],
            **({"other": row["other"][:200]} if row["other"] else {}),
            **({"guess": row["guess"][:80]} if row.get("guess") else {}),
        }
        for row in left_out(tools)
        if row["cue"]["cue_id"] not in captioned
    ]


def captions_by_person(tools, lines):
    """A person settles doubted lines, [{cue_id, text}]: their captions, in their words, among those the film has."""
    timeline = tools._timeline()
    waiting = {row["cue"]["cue_id"]: row["cue"] for row in left_out(tools)}
    if (
        not isinstance(lines, list)
        or not lines
        or not all(isinstance(line, dict) and set(line) == {"cue_id", "text"} for line in lines)
        or len({line["cue_id"] for line in lines}) != len(lines)
    ):
        raise ProjectError("agent_input_invalid", "沒有要放上的字幕。", status_code=422)
    for line in lines:
        cue = waiting.get(line["cue_id"])
        if cue is None:
            raise ProjectError("caption_not_found", "找不到這句字幕，影片可能已經更新，請重新讀取。", status_code=404)
        timeline = _with_caption(tools, timeline, cue, line["text"])
    return timeline


def _with_caption(tools, timeline, cue, text):
    from dataclasses import replace

    from clipen.domain import Track, TrackKind

    from .caption_lines import held
    from .program_subtitles import make_subtitle_items

    if not isinstance(text, str) or not text.strip() or len(text.strip()) > 80 or "\n" in text:
        raise ProjectError("caption_text_invalid", "字幕要是一行、1–80 個字。", status_code=422)
    new = make_subtitle_items(tools, in_the_persons_words(cue, text), {"cue_id": cue["cue_id"], "text": text.strip()})
    start = new[0].start_frame
    kept = []
    for track in timeline.tracks:
        if track.track_id != "agent-subtitles":
            continue
        for caption in track.items:
            # A caption held on screen into this line's time gives it back.
            if caption.start_frame < start < caption.start_frame + caption.duration_frames:
                caption = replace(caption, duration_frames=start - caption.start_frame)
            kept.append(caption)
    after = min((c.start_frame for c in kept if c.start_frame >= start), default=timeline.duration_frames)
    new = [
        replace(c, duration_frames=min(c.duration_frames, after - c.start_frame)) for c in new if c.start_frame < after
    ]
    if not new:
        raise ProjectError("caption_no_room", "這個時間已經有別的字幕了，請直接修改那一句。", status_code=409)
    rate = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    ends = {c.item_id: c for c in held(sorted(kept + new, key=lambda c: c.start_frame), tools._video().items, rate)}
    captions = sorted(kept + [ends[c.item_id] for c in new], key=lambda c: c.start_frame)
    track = Track("agent-subtitles", TrackKind.TITLE, tuple(captions))
    return replace(timeline, tracks=tuple(t for t in timeline.tracks if t.track_id != "agent-subtitles") + (track,))
