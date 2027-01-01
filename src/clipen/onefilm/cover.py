"""The cover of a film: one picture of it, and a title drawn over that when the person wants one.

It is told by the shot it is in and the second of that shot (<cover> in film.html), and followed from one version of the film to the
next by what is in the picture: the same second of the same footage, wherever its shot went."""

from __future__ import annotations

import html
from dataclasses import replace
from types import SimpleNamespace

from clipen.post.ways import Unclear, Way

from . import paper

LAYER = "cover-title"
# A title is drawn as it stands once whatever moves in it has come to rest, and long before it would leave again.
STANDS, WHOLE = 3.0, 6.0


def _numbers(film, shot):
    """(its first frame in the film, how many it has)"""
    first = round(shot.at * film.fps)
    return first, max(1, round((shot.at + shot.seconds) * film.fps) - first)


def _seconds(film, shot, count):
    """The second of its footage a shot shows at each of its frames."""
    way, steps = Way(paper._value(shot.said["speed"], "speed") if "speed" in shot.said else 1, shot.seconds, "speed", 0, 20), 8
    at, found = float(shot.said.get("from", 0) or 0), []
    for k in range(count):
        found.append(at)
        at += sum(way((k + (m + 0.5) / steps) / film.fps) for m in range(steps)) / steps / film.fps
    return found


def _told(film, shot, k):
    first, count = _numbers(film, shot)
    clip = shot.said.get("clip")
    return {"frame": first + k, "shot": shot.name, "at": round(k / film.fps, 3), **({"clip": clip, "second": round(_seconds(film, shot, count)[k], 3)} if clip else {})}


def there(film, said):
    """Where the picture a <cover> names is: {"frame" of the film, "shot", "at", "clip", "second" of it}, or None where there is no such one."""
    shot = next((s for s in film.shots if said and s.name == said.get("shot")), None)
    if shot is None:
        return None
    return _told(film, shot, min(_numbers(film, shot)[1] - 1, max(0, round(said["at"] * film.fps))))


def at_frame(film, frame):
    """The same for a frame of the film."""
    for shot in film.shots:
        first, count = _numbers(film, shot)
        if first <= frame < first + count:
            return _told(film, shot, frame - first)
    return None


def again(film, was, stills=()):
    """Where the picture is that was the cover of an earlier version (was, as there() told it); None where it was cut away.
    stills: the clips that are photos, which show the same for as long as they stand."""
    found = []
    for shot in film.shots:
        _, count = _numbers(film, shot)
        k = round(was["at"] * film.fps)
        if was.get("clip") != shot.said.get("clip"):
            continue
        if was.get("clip") is None:
            if shot.name == was["shot"] and k < count:
                return _told(film, shot, k)
            continue
        if was["clip"] in stills:
            found.append((shot.name != was["shot"], 0.0, len(found), shot, min(k, count - 1)))
            continue
        seconds = _seconds(film, shot, count)
        k = min(range(count), key=lambda n: abs(seconds[n] - was["second"]))
        step = max(seconds[min(count - 1, k + 1)] - seconds[k], seconds[k] - seconds[max(0, k - 1)], 0.0)
        # No farther than to the nearest picture there is: beside it lies another one.
        if (off := abs(seconds[k] - was["second"])) <= step / 2 + 0.005:
            found.append((shot.name != was["shot"], round(off, 4), len(found), shot, k))
    if not found:
        return None
    *_, shot, k = min(found, key=lambda one: one[:3])
    return _told(film, shot, k)


def quiet(film, spoken=()):
    """[(frame, whether nothing is written over it)], one of every shot, for when nobody chose: away from its joins and, where there is
    such a moment, from words. spoken: [(from, to, words)] of the captions."""
    from . import written

    busy = [(a, b) for a, b, _ in spoken]
    for shot in (*film.shots, None):
        begins, whole = (shot.at, shot.seconds) if shot else (0.0, film.seconds)
        for layer in shot.layers if shot else film.over:
            if written.texts(layer.html):
                busy.append((begins + layer.start, begins + (layer.start + layer.seconds if layer.seconds is not None else whole)))
    half = lambda shot: float(shot.join.get("seconds", 0.6)) / 2 if shot is not None and shot.join else 0.0
    found = []
    for n, shot in enumerate(film.shots):
        first, count = _numbers(film, shot)
        a, b = shot.at + half(shot) + 0.1, shot.at + shot.seconds - half(film.shots[n + 1] if n + 1 < len(film.shots) else None) - 0.1
        moments = [k for k in range(first, first + count) if a <= k / film.fps <= b] or [first + count // 2]
        free, run = [], []
        for k in moments:
            if any(x <= k / film.fps < y for x, y in busy):
                run = []
                continue
            run = [*run, k]
            free = run if len(run) > len(free) else free
        best = free or moments
        found.append((best[len(best) // 2], bool(free)))
    return found


def titled(film, source):
    """A film with nothing in it but a title, with the style the whole film shares."""
    shot = replace(film.shots[0], layers=[], marks={}, join=None)
    return replace(film, shots=[shot], over=[paper.Layer(LAYER, source, 0.0, None, {}, 0)], music=[], captions=None, cover=None)


def title(folder, film, source, share, cancel=None):
    """(the title as a see-through picture so many times the film's size, the words the page found in it). NotDrawn where it cannot be."""
    from . import drawing, faces

    film = titled(film, source)
    if paper._footage(source):
        raise Unclear("a cover's title takes no footage", "not_together", "cover")
    faces.ready(film)
    sheets = drawing.Sheets(folder / "sheets", film, {}, film.fps, share, cancel)
    where, frame = sheets.add(film.over[0], (film.width, film.height), WHOLE), round(STANDS * film.fps)
    sheets.draw({0: {frame}})
    picture = drawing.as_drawn(where / f"{frame:05d}.png")
    return picture, sheets.said(0).get(f"{frame:05d}.png") or []


# A layer that covers so much of the picture is what the picture shows, whatever is written in it.
MUCH = 0.5
_UNWRITTEN = (
    "<style>[data-unwritten],[data-unwritten] *,[data-unwritten] *::before,[data-unwritten] *::after{-webkit-text-fill-color:transparent!important;-webkit-text-stroke-color:transparent!important;"
    "text-shadow:none!important;text-decoration-color:transparent!important}[data-unwritten] svg text{visibility:hidden!important}</style>"
    "<script>layer.dataset.unwritten='';for(const one of layer.querySelectorAll('*'))if(getComputedStyle(one).webkitBackgroundClip==='text')one.style.setProperty('background-image','none','important')</script>"
)


def unwritten(maker, film, frame):
    """The film without the words that stand in it at a frame, for a title to stand there instead; None where nothing is written then.
    What is seen counts, not how it was made: a card or a caption goes with all that is drawn for it, and of one that covers much of the
    picture, such as a map with its names, only the letters go. Words that were filmed stay: they are in the footage."""
    from .drawing import as_drawn
    from .placing import NONE, SEEN

    made = maker.prepare(film, True, maker.where(SimpleNamespace(film=film), frame)[0])
    maker.ready(made, [frame], False)
    away, bare = set(), set()
    for number, layer, _, first, count in made.layers:
        path = made.sheets.layers[number]["folder"] / f"{min(max(frame - first, 0), count):05d}.png"
        if path.is_file() and any(row[0].strip() for row in made.sheets.said(number).get(path.name) or ()):
            lies = as_drawn(path)[..., 3]
            if lies.max() >= NONE:
                (bare if (lies > SEEN).mean() > MUCH else away).add(layer.at)
    if not away and not bare:
        return None
    left = lambda layers: [replace(one, html=one.html + _UNWRITTEN) if one.at in bare else one for one in layers if one.at not in away]
    return replace(film, shots=[replace(shot, layers=left(shot.layers)) for shot in film.shots], over=left(film.over), captions=None)


def under(maker, film, frame, share=None):
    """The picture of a film at a frame as it is without what is written in it, or None where nothing is. share: how many times the
    film's size, or None for one to look at."""
    if (film := unwritten(maker, film, frame)) is None:
        return None
    maker.larger = max(1.0, share or 1.0)
    made = maker.prepare(film, share is None, maker.where(SimpleNamespace(film=film), frame)[0])
    return next(iter(maker.frames(made, [frame], blurred=share is not None)))


def amiss(picture, words):
    """What is wrong with a title as it was drawn, in words for whoever wrote it, or None."""
    from .placing import NONE

    if picture is None or picture.shape[-1] != 4 or picture[..., 3].max() < NONE:
        return "it shows nothing"
    for text, x, y, w, h, *_ in words:
        # The box of a line is higher than its letters.
        if x < -0.005 or y < -0.14 * h or x + w > 1.005 or y + h > 1 + 0.14 * h:
            return f"「{text[:14]}」 runs out of the picture"
    return None


def over(picture, drawn):
    """A picture with a title over it."""
    import cv2
    import numpy as np

    if drawn.shape[:2] != picture.shape[:2]:
        drawn = cv2.resize(drawn, picture.shape[1::-1], interpolation=cv2.INTER_AREA)
    lies = drawn[..., 3:].astype(np.float32) / 255
    return (picture * (1 - lies) + drawn[..., :3] * lies).round().clip(0, 255).astype(np.uint8)


def plain(film, words):
    """A title for words the person wrote where there is no design for one: in the film's own typeface, low in the picture."""
    from . import faces

    # Of those the film names, the first that has the letters; one that is still to be fetched is taken at its word.
    family = next((name for name in faces.named(film) if not faces.lacking(name, words)[1]), "")
    small = min(film.width, film.height)
    size = round(min(small * 0.13, film.width * 0.82 / max(1.0, _wide(words))))
    font = "font-family:" + (f"'{family}'," if family else "") + "'Noto Sans TC',sans-serif;"
    return (
        f'<div style="position:absolute;left:7%;right:7%;bottom:{round(small * 0.09)}px;text-align:center;{font}font-weight:800;font-size:{size}px;line-height:1.2;'
        f'color:#fff;text-shadow:0 0 {round(size * 0.35)}px rgba(0,0,0,.55),0 {round(size * 0.04)}px {round(size * 0.1)}px rgba(0,0,0,.6)">{html.escape(words)}</div>'
    )


def _wide(words):
    """How wide a line is, in letters as high as they are wide."""
    return sum(1.0 if ord(c) > 0x2E7F else 0.62 for c in words)
