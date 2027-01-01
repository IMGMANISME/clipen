"""How a caption's words are laid out: where a line breaks, and which marks a viewer sees.

Captions in Chinese and Japanese carry no commas or full stops: a space stands where the speaker pauses and
the end of a line is its own stop. Question and exclamation marks, quotation marks and ellipses stay, since
they change how a line reads. Clipen does this itself, on every caption, so it never depends on the AI
remembering. Numbers (1,000 or 3.5), names (U.S., v1.2) and lines in other languages keep their marks.
"""

from __future__ import annotations

import math
import re
import unicodedata

_CLOSING = "」』）)】》〉”’！？!?…"
_OPENING = "「『（(【《〈“‘"
# Particles and closers that belong to the word before them: a line never starts with one.
_NEVER_FIRST = set("的了嗎呢吧啊呀喔哦耶啦嘛著過們，。、！？；：,.!?;:」』）)】》〉…")


def line_limit(width, height):
    """How many Chinese characters fit one caption line in a film of this shape."""
    return 18 if width >= height else 14


def width_of(text):
    """A line's length in Chinese characters: a letter, digit or half-width mark is about half of one."""
    return sum(1.0 if unicodedata.east_asian_width(c) in "WF" else 0.5 for c in text)


def _wide(char):
    return bool(char) and unicodedata.east_asian_width(char) in "WF"


def _near(text, index, step):
    index += step
    while 0 <= index < len(text) and text[index].isspace():
        index += step
    return text[index] if 0 <= index < len(text) else ""


def _writing(text):
    """zh or ja for a line written in it, English names and all; None for any other language."""
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf")
    kana = sum(1 for c in text if "\u3041" <= c <= "\u30fa")
    hangul = sum(1 for c in text if "\uac00" <= c <= "\ud7af")
    latin = sum(1 for c in text if c.isalpha() and c < "\u0250")
    if not han + kana or hangul > han + kana or latin > 8 * (han + kana):
        return None
    return "ja" if kana else "zh"


def shown_line(text):
    """The line as the viewer reads it; see the module's note for which marks go."""
    language = _writing(text)
    if language is None:
        return text.strip()
    out = []
    for n, char in enumerate(text):
        before, after = _near(text, n, -1), _near(text, n, 1)
        beside = (text[n - 1] if n else "", text[n + 1] if n + 1 < len(text) else "")
        if char in "，," and beside[0].isdigit() and beside[1].isdigit():
            out.append(",")
        elif char in "，。｡" or (language == "ja" and char in "、､"):
            out.append(" ")
        elif char == "," and (_wide(before) or _wide(after) or not after):
            out.append(" ")
        elif char == "." and "." not in beside and not after and not re.search(r"\.\w*$", text[:n]):
            out.append(" ")
        elif char == "." and "." not in beside and _wide(beside[0]):
            out.append(" ")
        else:
            out.append(char)
    line = re.sub(r"[ \t\u3000]+", " ", "".join(out)).strip()
    line = re.sub(rf" (?=[{re.escape(_CLOSING)}])", "", line)
    line = re.sub(rf"(?<=[{re.escape(_OPENING)}]) ", "", line)
    return line or text.strip()


def _clauses(text):
    """(start, end, closes a sentence) for each stretch up to a pause mark, marks included."""
    found, start = [], 0
    for match in re.finditer(r"[，,。｡！？!?；;、.…]+[」』）)”’]*", text):
        left, right = match.start(), match.end()
        marks = match.group()
        inside_number = left and right < len(text) and text[left - 1].isdigit() and text[right].isdigit()
        # A half-width full stop ends a sentence only before a space or the end; elsewhere it is part of a name.
        inside_word = set(marks) <= {"."} and right < len(text) and not text[right].isspace()
        if inside_number or inside_word or not text[start:left].strip():
            continue
        found.append((start, right, bool(set(marks) & set("。｡！？!?.…"))))
        start = right
    if text[start:].strip():
        found.append((start, len(text), True))
    elif found:
        found[-1] = (found[-1][0], len(text), found[-1][2])
    return found or [(0, len(text), True)]


def _word_breaks(text, start, end):
    """Places inside a clause where a line may end: between words, never inside a number or a Latin word."""
    places = []
    for n in range(start + 1, end):
        left, right = text[n - 1], text[n]
        if right in _NEVER_FIRST or left in _OPENING:
            continue
        if not left.isspace() and not _wide(left) and not _wide(right) and not right.isspace():
            continue
        places.append(n)
    return places


def _split_long(text, start, end, limit):
    count = max(1, math.ceil(width_of(text[start:end].strip()) / limit))
    if count == 1:
        return [(start, end)]
    places, pieces, left = _word_breaks(text, start, end), [], start
    for n in range(count, 1, -1):
        target = width_of(text[left:end]) / n
        options = [p for p in places if left < p < end and width_of(text[left:p].strip()) <= limit]
        if not options:
            break
        # A space is where the speaker's words part; otherwise the most even break wins.
        best = min(
            options,
            key=lambda p: abs(width_of(text[left:p]) - target) - (1.5 if text[p - 1].isspace() else 0),
        )
        pieces.append((left, best))
        left = best
    pieces.append((left, end))
    return pieces


def pages(text, limit):
    """[(start, end)] of each caption line: whole clauses together while they fit, a short line never split."""
    if width_of(shown_line(text)) <= limit and len(_sentences(text)) == 1:
        return [(0, len(text))]
    spans = []
    for start, end, closes in _clauses(text):
        for piece in _split_long(text, start, end, limit):
            spans.append((*piece, closes and piece[1] == end))
    result = []
    for start, end, closes in spans:
        if result:
            left, right, ended = result[-1]
            fits = width_of(text[left:end].strip()) <= limit
            tiny = min(width_of(text[left:right].strip()), width_of(text[start:end].strip())) < 6
            if fits and (not ended or tiny):
                result[-1] = (left, end, closes)
                continue
        result.append((start, end, closes))
    return [(start, end) for start, end, _ in result]


def _sentences(text):
    return [c for c in _clauses(text) if c[2]] or [(0, len(text), True)]


def join_until(spans, lengths, shortest):
    """Pages merged until each lasts at least shortest; lengths are in the same unit, one per page."""
    spans, lengths = list(spans), list(lengths)
    while len(spans) > 1:
        index = min(range(len(spans)), key=lambda i: lengths[i])
        if lengths[index] >= shortest:
            break
        into = (
            index - 1 if index and (index + 1 == len(spans) or lengths[index - 1] <= lengths[index + 1]) else index + 1
        )
        first, second = sorted((index, into))
        spans[first : second + 1] = [(spans[first][0], spans[second][1])]
        lengths[first : second + 1] = [lengths[first] + lengths[second]]
    return spans


def hold_seconds(text):
    """How long a line should stay up to be read at a glance."""
    return max(0.8, min(2.5, width_of(text) / 9))


def held(captions, shots, fps, until=None):
    """Captions that end before they can be read, kept up into the silence after them.

    A line never runs into the next one, past the end of its shot, or past until; words keep the start they
    were heard at, so only a short line's end moves."""
    from dataclasses import replace

    ordered = sorted(captions, key=lambda c: c.start_frame)
    result = []
    for n, caption in enumerate(ordered):
        end = caption.start_frame + caption.duration_frames
        wanted = caption.start_frame + round(hold_seconds(caption.text) * fps)
        if wanted > end:
            stops = [ordered[n + 1].start_frame] if n + 1 < len(ordered) else []
            stops += [
                s.start_frame + s.duration_frames
                for s in shots
                if s.start_frame <= caption.start_frame < s.start_frame + s.duration_frames
            ]
            stops += [until(caption)] if until and until(caption) is not None else []
            caption = replace(caption, duration_frames=max(end, min([wanted, *stops])) - caption.start_frame)
        result.append(caption)
    return result
