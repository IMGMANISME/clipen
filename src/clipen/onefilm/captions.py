"""What is said in the shots that are heard, as layers of the film: the AI designs one line, the seconds are measured."""

from __future__ import annotations

import html
import math
import re
from difflib import SequenceMatcher
from types import SimpleNamespace

from clipen.post.ways import Way

from . import paper

SHORTEST = 0.7
# What a person wrote themselves where something is said and stood in no caption: layers of its shot with this in front of their name.
BY_HAND = "caption-by-hand"


def lines(film, book):
    """([Layer], notes). A line stands as long as it is said; how long a part of a long one takes is worked out from its length."""
    return spoken(film, book)[:2]


def spoken(film, book):
    """([Layer], notes, left). left: [{"id", "shot", "at", "to", "why", "text"}], what is heard in the film and stands in no caption, in
    its seconds. id: the clip and its second, the same in every version of the film. text: what was heard, where that is not sure or was
    not written. why: "unsure", the recogniser may have misheard it; "unheard", nobody listened to that clip; "unwritten", whoever made
    the film wrote the captions of other lines and not this one; "room", there was no moment left to show it in. A film nobody
    wanted captions in has none left out."""
    from clipen.editing.caption_lines import line_limit, pages, shown_line, width_of

    from .tongues import instead

    if not film.captions:
        return [], [], _unwritten(film, book)
    design, fixes = film.captions["html"], film.captions["fixes"]
    rows, notes, unsure, used, left, missing = [], [], [], set(), [], lambda shot, clip, start, speed, a, b, why, text="": left.append(_place(shot, clip, start, speed, a, b, why, text))
    for shot, clip, speed, start in _heard(film, book):
        speech = speech_of(book, clip)
        if speech is None:
            missing(shot, clip, start, speed, 0, shot.seconds, "unheard")
        for a, b, words, *more in speech or ():
            begins, ends = (a - start) / speed, (b - start) / speed
            if ends <= 0.1 or begins >= shot.seconds - 0.1:
                continue
            own = [n for n, (c, at, _) in enumerate(fixes) if c == clip and a - 0.3 <= at <= b + 0.3]
            used |= set(own)
            if not own and more and more[0]:
                unsure.append(f"{clip} {a:.1f}-{b:.1f}s 「{words[:16]}」")
                if min(shot.seconds, ends) - max(0.0, begins) >= 0.3:  # The end of a line that belongs to what was cut away is no gap.
                    missing(shot, clip, start, speed, max(0.0, begins), min(shot.seconds, ends), "unsure", words)
                continue
            if begins < -0.25 or ends > shot.seconds + 0.25:
                notes.append(f"{shot.name} cuts into a line that is said: 「{words[:20]}」 goes from {a:.1f} to {b:.1f} s of {clip}")
            begins, ends = max(0.0, begins), min(shot.seconds, ends)
            other = instead(film, clip, a, b)
            words = other or words
            # One that was left empty is shown in no language.
            written = [(fixes[n][2], True) for n in own] if own and (not other or not any(fixes[n][2] for n in own)) else [(shown_line(words[x:y]), False) for x, y in pages(words, line_limit(film.width, film.height))]
            written = [w for w in written if w[0]]
            total = sum(width_of(re.sub(r"<[^>]*>", "", t)) or 1 for t, _ in written)
            at = begins
            for text, theirs in written:
                long = (ends - begins) * (width_of(re.sub(r"<[^>]*>", "", text)) or 1) / total
                rows.append([shot.at + at, shot.at + at + long, text if theirs else html.escape(text), (shot, clip, start, speed), (a, b)])
                at += long
    for n, (clip, at, words) in enumerate(fixes):
        if n not in used:
            notes.append(f"captions fix {clip} at {at:g}: nothing is said there in a shot that is heard, so 「{words[:16]}」 is not shown")
    if unsure:
        notes.append("heard unclearly and left out of the captions; write a fix only where you know what is said: " + "; ".join(unsure[:8]))
    if any(one.speech for one in film.sounds):
        rows.sort(key=lambda row: row[0])  # Who speaks over the pictures does so whatever shot is seen.
    out, before = [], None
    for n, (a, b, words, whose, line) in enumerate(rows):
        if before is not None and a - before < 0.1:
            # Two that are said at once stand one after the other.
            a = before + min(SHORTEST, max(b - before, 0.2) / 2)
        after = rows[n + 1][0] if n + 1 < len(rows) else film.seconds
        # Up long enough to be read, but never into the next one, unless that begins with it.
        ends = min(film.seconds, max(b, a + SHORTEST), after if after - a >= 0.1 else a + min(SHORTEST, max(rows[n + 1][1] - a, 0.2) / 2) if n + 1 < len(rows) else film.seconds)
        if ends - a >= 0.1:
            out.append(paper.Layer(f"caption{n + 1}", design.replace("{words}", words), a, ends - a, {}, 0, of=(None if getattr(whose[0], "of", None) else whose[0].name, whose[1], *line)))
            before = a
        else:
            missing(*whose, a - whose[0].at, max(b, a + 0.3) - whose[0].at, "room", html.unescape(re.sub(r"<[^>]*>", "", words)))
    return out, notes, _merged(_not_there(film, left))


def speech_of(book, name):
    """What is said in a clip or a sound: None while nobody listened to it."""
    return (book["clips"] if name in book["clips"] else book.get("sounds") or {}).get(name, {}).get("speech")


def _place(shot, clip, start, speed, a, b, why, text=""):
    if film := getattr(shot, "of", None):
        # It is said over the pictures: a caption of it stands in the shot that is seen then.
        at = shot.at + a
        seen = next((s for s in reversed(film.shots) if s.at <= at + 1e-6), film.shots[0])
        return {"id": f"{clip}@{start + a * speed:.1f}", "shot": seen.name, "at": at, "to": shot.at + b, "why": why, "text": text.strip()}
    return {"id": f"{clip}@{start + a * speed:.1f}", "shot": shot.name, "at": shot.at + a, "to": shot.at + b, "why": why, "text": text.strip()}


def _not_there(film, left):
    """Without what stands in the picture all the same: a person wrote it there, or whoever made the film did."""
    own = [(a, _until(l, a, more), l.name.startswith(BY_HAND), _plain(l.html)) for a, more, l in _layers(film)]
    there = lambda one: any(
        min(b, one["to"]) - max(a, one["at"]) > (0.3 * (one["to"] - one["at"]) if hand else 0) and (hand or one["text"] and _alike(_plain(one["text"]), text)) for a, b, hand, text in own
    )
    return [one for one in left if not there(one)]


def _until(layer, at, more):
    return at + (layer.seconds if layer.seconds is not None else more - layer.start)


def _plain(text):
    return _BARE.sub("", html.unescape(re.sub(r"<[^>]*>", "", text))).lower()


def playing(film, book):
    """[(the sound, its first second in the film, its last)] of the sounds of a film that are heard, as far as their files and the film go."""
    known, found = book.get("sounds") or {}, []
    for one in film.sounds:
        whole = (known.get(one.file) or {}).get("seconds")
        left = max(0.0, whole - one.start) if whole is not None else math.inf
        ends = min(film.seconds, one.at + min(left, one.seconds if one.seconds is not None else math.inf))
        if ends - one.at > 0.01:
            found.append((one, one.at, ends))
    return found


def _heard(film, book):
    """(the shot, its clip, how fast its sound goes, the clip's second it begins at) of every shot that is heard, and in the place of a
    shot whoever speaks over the pictures. The sound of a shot whose speed changes goes on as it was filmed (making.py)."""
    for one, a, b in playing(film, book) if any(one.speech for one in film.sounds) else ():
        if one.speech:
            yield SimpleNamespace(name=f'sound "{one.name}"', at=a, seconds=b - a, of=film), one.file, 1.0, one.start
    for shot in film.shots:
        clip = shot.said.get("clip")
        if clip is None or not float(paper.number(shot.said.get("sound", 0), "sound")):
            continue
        way = Way(paper._value(shot.said["speed"], "speed") if "speed" in shot.said else 1, shot.seconds, "speed")
        if speed := way(0) if way.still else 1.0:
            yield shot, clip, speed, float(shot.said.get("from", 0))


_BARE = re.compile(r"[\W_]+")


def _unwritten(film, book):
    """Where whoever made the film wrote the captions line by line: what is said and not among them."""
    shown = [(a, _until(l, a, more), text) for a, more, l in _layers(film) if not l.name.startswith(BY_HAND) and (text := _plain(l.html))]
    found, left = 0, []
    for shot, clip, speed, start in _heard(film, book):
        for a, b, words, *more in speech_of(book, clip) or ():
            begins, ends = max(0.0, (a - start) / speed), min(shot.seconds, (b - start) / speed)
            if ends - begins < 0.3 or not (said := _plain(words)):
                continue
            near = [text for x, y, text in shown if x < shot.at + ends + 0.5 and y > shot.at + begins - 0.5]
            # Written anew it may differ from what was heard: most of either is in the other.
            if any(_alike(said, text) for text in near):
                found += 1
            else:
                left.append(_place(shot, clip, start, speed, begins, ends, "unsure" if more and more[0] else "unwritten", words))
    return _merged(_not_there(film, left)) if found > 1 else []


def _layers(film):
    """(the film's second it begins at, how long it may last from its own shot's start, the layer)"""
    for shot in film.shots:
        yield from ((shot.at + l.start, shot.seconds, l) for l in shot.layers)
    yield from ((l.start, film.seconds, l) for l in film.over)


def _alike(a, b):
    if min(len(a), len(b)) > 1 and (a in b or b in a):
        return True
    same = sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size > 2)
    return same >= 0.6 * min(len(a), len(b)) and same >= 0.3 * max(len(a), len(b))


def _merged(left):
    """What follows right after another in its shot is one place."""
    found = []
    for one in sorted(left, key=lambda one: one["at"]):
        last = found[-1] if found else None
        if last and one["shot"] == last["shot"] and one["at"] - last["to"] < 0.4:
            last["to"], last["text"] = max(last["to"], one["to"]), "\n".join(filter(None, (last["text"], one["text"])))
        else:
            found.append(dict(one))
    return [{**o, "at": round(o["at"], 2), "to": round(o["to"], 2)} for o in found]


def written(text, film, book, place, words):
    """The document with what a person wrote for a place where something is said (spoken()): in the design the film's own captions have,
    a line of theirs after the other, each as long as its length asks for."""
    from clipen.editing.caption_lines import line_limit, pages, shown_line, width_of

    lines = [line[x:y].strip() for line in map(str.strip, words.splitlines()) if line for x, y in pages(line, line_limit(film.width, film.height))]
    lines = [shown_line(line) for line in lines if line]
    if not lines:
        raise paper.Unclear("there is nothing written")
    shot = next(s for s in film.shots if s.name == place["shot"])
    design, tag = _design(text, film, book, place["at"])
    names = {l.name for s in film.shots for l in s.layers}
    # Long enough to be read, as far as the next caption leaves room.
    shown = [l.start for l in spoken(film, book)[0]] if film.captions else [a for a, _ in _own(film, book)]
    until = min([max(place["to"], min(shot.at + shot.seconds, place["at"] + SHORTEST * len(lines))), *(a for a in shown if a > place["at"] + 0.3)])
    total, at, inner = sum(width_of(line) for line in lines), place["at"] - shot.at, ""
    for line in lines:
        n = next(n for n in range(1, 10_000) if f"{BY_HAND}-{n}" not in names)
        names.add(f"{BY_HAND}-{n}")
        long = (until - place["at"]) * width_of(line) / total
        inner += f'<layer name="{BY_HAND}-{n}" from="{at:.2f}" seconds="{max(0.3, long):.2f}"{tag}>{design(html.escape(line))}</layer>'
        at += long
    return paper.put_in(text, shot.name, inner)


def by_hand(text, film, book, some):
    """The document in which the lines these captions are of (their first seconds in the film) stand in their shots one by one, as
    they were seen, for a person to change them: (the document, {first second: the name it has there}). A long line is seen as several;
    all of it is taken up, wherever it is said."""
    all_, names, found = lines(film, book)[0], {l.name for s in film.shots for l in s.layers} | {l.name for l in film.over}, {}
    wanted = {one.of[1:] for at in some if (one := min(all_, key=lambda l: abs(l.start - at), default=None)) is not None and abs(one.start - at) < 0.1}
    begins, n = {s.name: s.at for s in film.shots}, 0
    for one in all_:
        if one.of[1:] not in wanted:
            continue
        while f"{BY_HAND}-{(n := n + 1)}" in names:
            pass
        shot, name = one.of[0], f"{BY_HAND}-{n}"
        tag = f'name="{name}" from="{one.start - begins.get(shot, 0.0):.3f}" seconds="{one.seconds:.3f}"'
        text = paper.put_in(text, shot, f"<layer {tag}>{one.html}</layer>") if shot else paper.put_over(text, f"<over {tag}>{one.html}</over>")
        found[one.start] = name
    empty = "".join(f'<fix clip="{html.escape(clip)}" at="{(a + b) / 2:.2f}"></fix>' for clip, a, b in sorted(wanted))
    return paper.in_captions(text, lambda clip, at: any(clip == c and a - 0.3 <= at <= b + 0.3 for c, a, b in wanted), empty), found


def _design(text, film, book, at):
    """(what puts words into the design of a caption, the other attributes it had): of the one nearest to that moment."""
    if film.captions:
        return lambda words: film.captions["html"].replace("{words}", words), ""
    if not (own := _own(film, book)):
        raise paper.Unclear("the film has no caption to take the design of")
    layer = min(own, key=lambda one: abs(one[0] - at))[1]
    return lambda words: _refilled(layer.html, words), paper.attributes(text, layer.at, but=("name", "from", "seconds", "on", "follow", "behind", "empty-at"))


def _own(film, book):
    """[(when it comes, the layer)] of the captions somebody wrote one by one."""
    said = [(shot.at + (a - start) / speed, _plain(words)) for shot, clip, speed, start in _heard(film, book) for a, _, words, *_ in speech_of(book, clip) or ()]
    return [(a, l) for a, _, l in _layers(film) if l.name.startswith(BY_HAND) or any(abs(t - a) < 4 and _alike(words, _plain(l.html)) for t, words in said if words)]


def _refilled(source, words):
    """The same tags with other words in them, where the first of the old ones stood."""
    out, put = [], False
    for part in re.split(r"(<(?:script|style)\b.*?</(?:script|style)\s*>|<!--.*?-->|<[^>]*>)", source, flags=re.S | re.I):
        if part.startswith("<"):
            out.append("" if put and re.match(r"<br\b", part, re.I) else part)
        elif part.strip():
            out.append("" if put else words)
            put = True
        else:
            out.append(part)
    return "".join(out)
