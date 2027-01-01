"""Captions of what is said, as it is said or in the language of whoever asked for the film.

Where the two are the same nothing here has any part in the making of a film. Where they differ, the AI that makes it says
each line that is heard once more, in the other language; both are kept in the document, and which one is shown is a word in
it (`<captions show="spoken">`), changed without asking an AI again."""

from __future__ import annotations

import html
import re

from . import paper

SPOKEN = "spoken"
# So much can be read in a second: characters of Chinese, Japanese and Korean, and letters of any other writing.
READ = {True: 7, False: 17}
_WIDE = {"zh", "ja", "ko"}
_COMMON = {
    "en": "the and to of a in is that for with on it make my me film video from this please",
    "es": "el la los las de que y en un una para con del por mi quiero video hacer este",
    "fr": "le la les des de et un une pour avec du que dans sur mon je veux vidéo faire",
    "de": "der die das und ein eine für mit von zu den im ist mein ich video machen bitte",
    "pt": "o a os as de que e em um uma para com do da por meu quero vídeo fazer",
    "it": "il lo la i gli di che e in un una per con del mio voglio video fare",
}
_NAMED = re.compile(
    r"(?:[中英日韓法德西泰越]文|雙語|中英|翻譯|翻成|譯成|原文|原語)[^。，,.;；\n]{0,8}字幕|字幕[^。，,.;；\n]{0,12}(?:[中英日韓法德西泰越]文|雙語|中英|翻譯|翻成|譯成|原文|原語)"
    r"|\b(?:translat\w+|english|chinese|japanese|korean|spanish|french|german|bilingual|original)\b[^.;\n]{0,20}\b(?:captions?|subtitles?)\b"
    r"|\b(?:captions?|subtitles?)\b[^.;\n]{0,30}\b(?:translat\w+|english|chinese|japanese|korean|spanish|french|german|bilingual|original)\b",
    re.IGNORECASE,
)


def of(text):
    """The language a text is written in; None where nothing tells."""
    count = lambda low, high: sum(low <= c <= high for c in text)
    han, kana, hangul = count("\u4e00", "\u9fff") + count("\u3400", "\u4dbf"), count("\u3041", "\u30fa"), count("\uac00", "\ud7af")
    if hangul > han + kana:
        return "ko"
    if kana > 1:
        return "ja"
    words = re.findall(r"[^\W\d_]+", text.lower())
    if han * 3 >= sum(len(w) for w in words) - han:
        return "zh" if han else None
    found = {k: sum(w in v.split() for w in words) for k, v in _COMMON.items()}
    return max(found, key=found.get) if any(found.values()) else "en" if words else None


def asked(job):
    """The language of the request the film is made for."""
    return of(job.said["asked"]) or ("en" if job.said["language"] == "en" else "zh")


def names_one(text):
    """Whether somebody writes which language the captions are to be in."""
    return _NAMED.search(text or "") is not None


def _asks(change):
    """All that is written in a request for a change, notes and all."""
    notes = (change.get("references") or {}).get("items") or ()
    return "\n".join(filter(None, (change.get("instruction"), *(n.get("note") for n in notes if isinstance(n, dict)))))


def wanted(job):
    """Whether the lines of this film are to be there in the language of the request as well."""
    if job.said.get("settled", {}).get("captions", "").startswith("none"):
        return False
    if change := job.said.get("change"):
        # A film that has only what was spoken stays so until somebody asks for the other.
        return "<say" in job.read("film.html") or names_one(_asks(change))
    return not job.said.get("captions_as_spoken")


def _foreign(row, here):
    a, b, words, unsure, language = (*row, False, None)[:5] if len(row) < 5 else row[:5]
    if unsure or not re.search(r"\w", words):
        return False
    known = (language or "").split("-")[0]
    return (known if known not in ("", "und") else of(words)) != here


def told_of(job, names):
    """What an AI is told once, when it first hears of a clip in which another language is spoken than the request's."""
    if not wanted(job) or job.said.get("change"):
        return None
    from .captions import speech_of

    here = asked(job)
    if not any(_foreign(row, here) for name in names for row in speech_of(job.book, name) or ()):
        return None
    return (
        "What is said here is in another language than the request. Captions of it are shown in the request's language, and the person can turn "
        "them to what was spoken. If the film has captions of speech, write the design in <captions> as ever; once the film is set down you are "
        "given the lines that are heard in it, to say in that language."
    )


def missing(film, job):
    """[(clip, from, to, words, seconds in the film)] of what is heard in the film and is not there in the request's language yet."""
    from .captions import _heard, speech_of

    if not film.captions or film.captions["show"] == SPOKEN or not wanted(job):
        return []
    here, there, found = asked(job), film.captions["says"], {}
    if (change := job.said.get("change")) and names_one(_asks(change)) and not there:
        here = None  # Which language they want is in their words: every line is told.
    for shot, clip, speed, start in _heard(film, job.book):
        for row in speech_of(job.book, clip) or ():
            a, b = row[0], row[1]
            begins, ends = max(0.0, (a - start) / speed), min(shot.seconds, (b - start) / speed)
            if ends - begins < 0.3 or not _foreign(row, here) or _said_of(there, clip, a, b) is not None:
                continue
            found[clip, a] = (clip, a, b, row[2], ends - begins)
    return list(found.values())


def lines_to_say(rows, job):
    """The same for an AI to read, with how long each may be."""
    named = names_one(_asks(job.said.get("change") or {}) or job.said["asked"])
    fast = READ[asked(job) in _WIDE]
    told = [
        "These lines are heard in the film. Say each in the language of the request"
        + (", or the one the person names for captions" if named else "")
        + ', the way a person would say it there: <say clip="c1" at="3.4">…</say>, `at` a second at which it is said. Put them into the document as they are, '
        "outside of any shot; change_film with `add` and look: false does it in one call. Names of people, places, shops and dishes stay as they are; a line "
        "that is no more than such a name or a sound is given as it is. So many characters can be read while a line is said; say it shorter where it needs more.",
    ]
    if named:
        told.append('If they want captions as spoken, write no <say> but show="spoken" on <captions>.')
    return "\n".join(told + [f"{clip} {a:.1f}-{b:.1f}, up to {max(4, round(seconds * fast))}: {words}" for clip, a, b, words, seconds in rows])


def _said_of(says, clip, a, b):
    return next((words for c, at, words in says if c == clip and a - 0.3 <= at <= b + 0.3), None)


def instead(film, clip, a, b):
    """What is shown for a line that is said, where it is there in the other language and that is the one shown."""
    if not film.captions or film.captions["show"] == SPOKEN:
        return None
    words = _said_of(film.captions["says"], clip, a, b)
    return html.unescape(re.sub(r"<[^>]*>", "", words)).strip() or None if words else None


def kept(before, after):
    """The document with every line that was said in the other language and is not in it any more, and the choice of the two."""
    had, have = paper.says(before), paper.says(after)
    lost = [(c, at, words) for c, at, words in had if not any(c == d and abs(at - other) < 0.05 for d, other, _ in have)]
    if lost:
        end = after.rfind("</film>")
        after = after[:end] + "".join(f'<say clip="{c}" at="{at:g}">{words}</say>\n' for c, at, words in lost) + after[end:]
    if had and paper.shown(after) is None and (show := paper.shown(before)) is not None:
        after = paper.show(after, show)
    return after


def state(film, job):
    """For the page: which of the two is shown, whether both are there, and whether an AI could be asked for the other; None where
    there is nothing to choose."""
    if not film.captions:
        return None
    from .captions import _heard, speech_of

    here = asked(job)
    heard = [row for _, clip, _, _ in _heard(film, job.book) for row in speech_of(job.book, clip) or ()]
    both = bool(film.captions["says"])
    if not both and not any(_foreign(row, here) for row in heard):
        return None
    return {"shown": SPOKEN if not both or film.captions["show"] == SPOKEN else "said", "both": both, "language": here}
