"""Source-linked programme captions; draft ASR never becomes human approval."""

import math
import re
import unicodedata

from clipen.domain import TextClip
from clipen.finishing.models import digest
from clipen.projects import ProjectError

from .production_media import atomic_json, load_text_styles, text_style_path

# A translated line may go by no faster than this many characters a second.
_READ_CHARS_PER_SECOND = 8


def make_subtitle_items(tools, cue, row, part=None):
    """The caption pages for one row of replace_subtitles.

    A row with a translation becomes one caption showing that line from the first word of its sentence to the
    last, timed by the original's own pages; the original words stay on it for checks and edits. part names
    the row among several rows of the same cue."""
    text = row["text"].strip()
    if not text:
        raise ProjectError("agent_input_invalid", "字幕不可空白。", status_code=422)

    def spoken_content(value):
        return "".join(
            c.casefold() for c in unicodedata.normalize("NFKC", value) if unicodedata.category(c)[0] not in "PZC"
        )

    original = cue
    excerpt = row.get("source_excerpt")
    source_text = cue["text"]
    if excerpt:
        left, right = excerpt["start"], excerpt["end"]
        if not 0 <= left < right <= len(source_text):
            raise ProjectError("subtitle_source_mismatch", "字幕引用字元範圍超出來源句。", status_code=422)
        begin = cue["duration_frames"] * left // len(source_text)
        end = cue["duration_frames"] * right // len(source_text)
        cue = {
            **cue,
            "text": source_text[left:right],
            "start_frame": cue["start_frame"] + begin,
            "duration_frames": end - begin,
        }
    if (excerpt or cue.get("verification") == "asr_draft") and spoken_content(text) != spoken_content(cue["text"]):
        raise ProjectError(
            "subtitle_source_mismatch",
            "未核對字幕草稿可以調整標點與分句，不能改寫原話內容或加入新事實；請先核對來源逐字稿。",
            status_code=422,
        )
    from .speech_quality import speech_flags

    if cue.get("verification") == "asr_draft" and speech_flags(text):
        raise ProjectError(
            "subtitle_draft_unreliable",
            "這段 ASR 有可疑的連續重複詞，不能直接作為字幕。請用 source_excerpt 引用原句中可用的部分，或略過這段字幕並保留原音；不可編造替代台詞。",
            status_code=422,
        )
    # Page boundaries are an explicit estimate inside the original ASR segment,
    # not invented word-level alignment. The original audio remains untouched.
    spans = []
    cursor = 0
    for match in re.finditer(r"[^，,。！？!?；;]+[，,。！？!?；;]*", text):
        end = match.end()
        phrase = text[cursor:end]
        count = max(1, math.ceil(len(phrase) / 18))
        spans.extend((cursor + len(phrase) * n // count, cursor + len(phrase) * (n + 1) // count) for n in range(count))
        cursor = end
    if cursor < len(text):
        spans.append((cursor, len(text)))
    pages = []
    for left, right in spans:
        if pages and pages[-1][1] - pages[-1][0] < 6 and right - pages[-1][0] <= 18:
            pages[-1] = (pages[-1][0], right)
        else:
            pages.append((left, right))
    if cue["duration_frames"] < len(pages):
        raise ProjectError("subtitle_too_short", "口語時間不足以顯示分句字幕。", status_code=422)
    aligned = None
    if original.get("words"):
        frame_rate = tools._timeline().frame_rate
        aligned = aligned_pages(original, text, excerpt, pages, frame_rate.numerator / frame_rate.denominator)
        pages = [(left, right) for left, right, _, _ in aligned]
    from .caption_design import chosen_id

    design = chosen_id(tools, row)
    styles = load_text_styles(tools.repository.projects, tools.project_id)
    items = []
    for n, (left, right) in enumerate(pages):
        start = cue["start_frame"] + cue["duration_frames"] * left // len(text)
        end = cue["start_frame"] + cue["duration_frames"] * right // len(text)
        if aligned:
            start, end = aligned[n][2:]
        delivery = row.get("delivery", "dialogue")
        profile = {
            "kind": "program_subtitle",
            "design": design,
            "delivery": delivery,
            "emphasis": [s for s in row.get("emphasis", []) if s in text[left:right]],
            "verification": cue.get("verification", "reviewed_source"),
            "source_revision_id": cue.get("source_revision_id"),
            "segment_id": cue.get("segment_id"),
            "source": cue.get("source"),
            "source_text": source_text,
            "source_excerpt": excerpt,
            "cue_id": cue["cue_id"],
            "anchor_item_id": original.get("item_id"),
            "timing_basis": "forced_alignment"
            if aligned
            else "character_proportional_within_asr_segment"
            if excerpt or len(pages) > 1
            else "asr_segment",
            "caption_text_edited": text != original["text"],
        }
        profile.update(
            {
                key: original[key]
                for key in ("wording_authority", "source_asr_text", "correction_evidence")
                if key in original
            }
        )
        profile["skill_hash"] = tools._skill_value()["content_hash"]
        identifier = "agent.text." + digest(profile)[:24]
        styles[identifier] = profile
        prefix = "subtitle-" + cue["cue_id"] + ("" if part is None else f"-x{part}")
        items.append(TextClip(prefix + "-" + str(n), start, end - start, text[left:right], identifier))
    translation = (row.get("translation") or "").strip()
    if translation:
        items = [_translated(tools, items, styles, translation, text, row)]
    from .production_limits import limits_for

    # The file is shared with graphics and earlier runs; only subtitle styles count here.
    subtitles = sum(1 for style in styles.values() if style.get("kind") == "program_subtitle")
    if subtitles > max(256, limits_for(tools).titles * 2):
        raise ProjectError("agent_input_invalid", "自訂字幕樣式索引超過上限。", status_code=422)
    atomic_json(text_style_path(tools.repository.projects, tools.project_id), styles)
    return items


def _translated(tools, pages, styles, translation, text, row):
    """One caption carrying the line's translation across all of its original pages' time."""
    from dataclasses import replace

    if "\n" in translation:
        raise ProjectError("subtitle_translation_invalid", "譯文要是一行。", status_code=422)
    first, last = pages[0], pages[-1]
    start, end = first.start_frame, last.start_frame + last.duration_frames
    frame_rate = tools._timeline().frame_rate
    seconds = (end - start) * frame_rate.denominator / frame_rate.numerator
    if _reading_load(translation) > max(6, seconds * _READ_CHARS_PER_SECOND):
        raise ProjectError(
            "subtitle_translation_too_long",
            f"這句話只有 {seconds:.1f} 秒，譯文「{translation}」看不完；縮短譯文，或用 source_excerpt 把它拆成兩句各自翻譯。",
            status_code=422,
        )
    profile = {
        **styles[first.style_id],
        "emphasis": [w for w in row.get("emphasis", []) if w in translation],
        "original_text": text,
        "translation": translation,
    }
    identifier = "agent.text." + digest(profile)[:24]
    styles[identifier] = profile
    atomic_json(text_style_path(tools.repository.projects, tools.project_id), styles)
    return replace(
        first,
        item_id=first.item_id.rsplit("-", 1)[0] + "-t",
        duration_frames=end - start,
        text=translation,
        style_id=identifier,
    )


def _reading_load(text):
    """How long a line takes to read, in Chinese characters: a wide character is one, a letter or digit less."""
    return sum(
        1.0 if unicodedata.east_asian_width(c) in "WF" else 0.4 if c.isalnum() else 0.0
        for c in unicodedata.normalize("NFC", text)
    )


def writing_language(text):
    """The writing a line is mostly in, told from its letters: "ja", "ko", "zh", "latin", or None when it has none.

    Japanese and Korean lines often carry Chinese characters, and any line can carry a name in another writing,
    so the larger share decides; one Chinese character weighs about as much as two Latin letters.
    """
    kana = hangul = han = latin = 0
    for c in text:
        code = ord(c)
        if 0x3041 <= code <= 0x309F or 0x30A1 <= code <= 0x30FA:
            kana += 1
        elif 0xAC00 <= code <= 0xD7AF or 0x1100 <= code <= 0x11FF:
            hangul += 1
        elif 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0xF900 <= code <= 0xFAFF:
            han += 1
        elif c.isalpha() and code < 0x0250:
            latin += 1
    if not kana + hangul + han + latin:
        return None
    if latin > 2 * (kana + hangul + han):
        return "latin"
    return "ja" if kana else "ko" if hangul else "zh" if han else "latin"


def spoken_text(item, profile):
    """The words a caption stands for: the original of a translated line, else its own text."""
    return profile.get("original_text", item.text) if profile.get("translation") is not None else item.text


def aligned_pages(cue, text, excerpt, pages, fps=30):
    """Snap display page boundaries to actual words; pauses get no invented duration."""
    from .alignment import significant

    original = cue["text"]
    left, right = (excerpt["start"], excerpt["end"]) if excerpt else (0, len(original))
    if significant(text) != significant(original[left:right]):
        raise ProjectError("subtitle_alignment_text_changed", "文字已改變，請重新對齊後再建立字幕。", status_code=422)
    words = [w for w in cue["words"] if w["char_end"] > left and w["char_start"] < right]
    if not words or words[0]["char_start"] < left or words[-1]["char_end"] > right:
        raise ProjectError(
            "subtitle_word_boundary_required", "摘錄需包含完整對齊字詞，不能在詞內估算時間。", status_code=422
        )
    display_positions = [n for n, c in enumerate(text) if significant(c)]
    start_count = len(significant(original[:left]))
    counts = [
        (
            len(significant(original[: w["char_start"]])) - start_count,
            len(significant(original[: w["char_end"]])) - start_count,
            w,
        )
        for w in words
    ]
    endings = set()
    for previous, following in zip(counts, counts[1:]):
        if following[2]["start_frame"] - previous[2]["end_frame"] > 0.6 * fps:
            endings.add(previous[1])
    for _, end in pages:
        desired = len(significant(text[:end]))
        ending = next((b for a, b, _ in counts if b >= desired), len(display_positions))
        endings.add(ending)
    endings.add(len(display_positions))
    result = []
    previous = 0
    previous_count = 0
    for count in sorted(endings):
        if count <= previous_count:
            continue
        end = display_positions[count] if count < len(display_positions) else len(text)
        included = [word for a, b, word in counts if a >= previous_count and b <= count]
        if not included:
            raise ProjectError("subtitle_alignment_incomplete", "分頁沒有完整對齊字詞。", status_code=422)
        first, last = included[0]["start_frame"], included[-1]["end_frame"]
        if last <= first:
            raise ProjectError("subtitle_too_short", "對齊字詞不足一格，請調整分句。", status_code=422)
        result.append((previous, end, first, last))
        previous = end
        previous_count = count
    # Word evidence can put pauses inside a short phrase (我 / 們, 伴手 / 禮).
    # Join tiny pages using the existing first/last word boundaries; no word
    # timestamps are stretched or estimated, and long pauses remain separate.
    merged = []
    for current in result:
        if merged:
            before = merged[-1]
            short = (
                min(len(significant(text[before[0] : before[1]])), len(significant(text[current[0] : current[1]]))) <= 5
            )
            sentence_end = text[before[0] : before[1]].rstrip().endswith(("。", "！", "？", "!", "?", "."))
            tiny_reply = len(significant(text[current[0] : current[1]])) <= 1
            if (
                short
                and (not sentence_end or tiny_reply)
                and current[2] - before[3] < 1.5 * fps
                and len(significant(text[before[0] : current[1]])) <= 18
            ):
                merged[-1] = (before[0], current[1], before[2], current[3])
                continue
        merged.append(current)
    return merged


def subtitle_status(projects, project_id, timeline):
    from clipen.domain import TrackKind

    styles = load_text_styles(projects, project_id)
    items = [
        i for t in timeline.tracks if t.kind is TrackKind.TITLE and t.track_id == "agent-subtitles" for i in t.items
    ]
    drafts = [i.item_id for i in items if styles.get(i.style_id, {}).get("verification") == "asr_draft"]
    aligned = [i.item_id for i in items if styles.get(i.style_id, {}).get("timing_basis") == "forced_alignment"]
    manual = [i.item_id for i in items if styles.get(i.style_id, {}).get("timing_basis") == "user_adjusted"]
    timed = set(aligned + manual)
    unaligned = [i.item_id for i in items if i.item_id not in timed]
    return {
        "count": len(items),
        "draft_count": len(drafts),
        "draft_item_ids": drafts,
        "unaligned_item_ids": unaligned,
        "aligned_count": len(aligned),
        "manual_timing_item_ids": manual,
        "manual_timing_count": len(manual),
        "audio_listened": False,
        "review_scope": "Source-linked draft captions are not human-verified transcription.",
    }
