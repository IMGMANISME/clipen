"""Where the things drawn over a film stand, in the film's own pixels, for a person who moves them by hand."""

from __future__ import annotations

import re
from dataclasses import replace

import cv2
import numpy as np

from clipen import on_disk

from . import kept, letters, recolour, written
from .drawing import as_drawn as _picture

# What a thing shows less strongly than this is its shadow or its glow, not the thing; of one that is faint all through, less than
# this share of the strongest it ever is. What never gets this strong cannot be seen at all.
SEEN, FAINT, NONE = 40, 0.4, 5
# So many moments of a thing are looked at first; when nothing is seen at them, so many more, and then every other frame.
FEW, MORE, ALL = (0.2, 0.35, 0.5, 0.65, 0.8), 16, 240
# A thing this wide and high fills the picture: moved, it would leave a gap.
FILLS = 0.97


def _box(picture, over=None):
    """[x, y, wide, high] of what is seen of it, or None when nothing is. over: how strong that is, for it."""
    x, y, w, h = cv2.boundingRect((picture[..., 3] > (_over(int(picture[..., 3].max())) if over is None else over)).astype(np.uint8))
    return [x, y, w, h] if w and h else None


def _over(strongest):
    """What counts as seen of a thing that is nowhere stronger than this."""
    return min(SEEN, FAINT * strongest) if strongest >= NONE else 255


def unseen(maker, made, only=None):
    """[(shot or "", name, how many of that name stand before it there)] of the layers that show nothing at any moment of theirs. What was
    drawn already is looked at; of a layer none of whose pictures shows anything, more are drawn before it is said."""
    found, which = [], kept.which(made.film)
    for number, layer, n, begun, count in made.layers:
        shot = made.film.shots[n].name if n is not None else ""
        if only is not None and shot and shot not in only or layer.at < 0:
            continue
        sheet = made.sheets.layers[number]["folder"]
        there = sorted(sheet.glob("[0-9]*.png"), key=lambda f: -f.stat().st_size)
        if not there or any(_picture(f)[..., 3].max() >= NONE for f in there[:3]):
            continue
        some = sorted({round((count - 1) * k / MORE) for k in range(MORE + 1)} if count > 1 else {0})
        made.sheets.draw({number: set(some)})
        if not any(_picture(f)[..., 3].max() >= NONE for k in some if (f := sheet / f"{k:05d}.png").is_file()):
            found.append(which[layer.at])
    return found


def stands(maker, text, at):
    """[x, y, wide, high] of a layer about the middle of its time, from what is drawn already; None where nothing of it is there.
    Nothing is drawn for it: somebody may be waiting for the drawing of something else."""
    film = maker.read(text)
    n, _ = _own(film, at)
    made = maker.prepare(film, False, n if n is not None else 0)
    for number, one, _, _, count in made.layers:
        if one.at == at:
            there = {int(f.stem): f for f in made.sheets.layers[number]["folder"].glob("[0-9]*.png") if f.stem.isdigit()}
            for k in sorted(there, key=lambda k: abs(k - count / 2))[:5]:
                if (picture := _picture(there[k])) is not None and picture[..., 3].max() >= NONE:
                    return _box(picture)
    return None


def _own(film, at):
    """(the number of the shot or None, the layer) whose tag stands there."""
    for n, layers in [*((n, s.layers) for n, s in enumerate(film.shots)), (None, film.over)]:
        for layer in layers:
            if layer.at == at:
                return n, layer
    raise KeyError(at)


def _set_down(maker, made, frames):
    """The layers as they stand at some frames, without the blur of the film. Kept apart from the film's own pictures."""
    aside = maker.folder / "placing"
    for one in made.sheets.layers:
        one["folder"] = aside / one["folder"].name
        on_disk.folder(one["folder"])
    maker.ready(made, frames, False)


def _letters(rows, film):
    """What words are set in as they stand there, and how far they reach, or nothing where there are none."""
    from clipen.post import drawn

    from .drawing import fonts
    from .faces import lacking

    rows = [r for r in rows if len(r) > 10]
    if not rows:
        return {}
    first, said = max(rows, key=lambda r: r[10]), "".join(r[0] for r in rows)
    family, _none = lacking(first[7], first[0])
    reach = [min(r[1] for r in rows) * film.width, min(r[2] for r in rows) * film.height, max(r[1] + r[3] for r in rows) * film.width, max(r[2] + r[4] for r in rows) * film.height]
    return {
        "letters": {
            "font": family or first[7].split(",")[0].strip().strip("\"'"),
            "size": round(first[10], 1),
            "colour": _hex(first[8]),
            "weight": int(float(first[9])),
            "lacks": "".join(dict.fromkeys("".join(lacking(r[7], r[0])[1] for r in rows)))[:12],
            # Beyond the lightest and the heaviest a typeface has, asking for more changes nothing.
            "weights": {n: found for n, path in sorted(fonts().items()) if (found := letters.weights(str(path)))},
            "fonts": sorted(fonts()),
            # Which of them would mix another typeface into these words, and for what.
            "short": {n: "".join(some[:12]) for n in sorted(fonts()) if (some := drawn.lacks(n, said))},
        },
        "reach": [round(v) for v in reach],
    }


def _hex(text):
    """#rrggbb of what the page says, or None: a colour that is not one, as words filled with a gradient have."""
    found = [float(v) for v in re.findall(r"[\d.]+", text or "")]
    return "#%02x%02x%02x" % tuple(round(v) for v in found[:3]) if len(found) == 3 or len(found) == 4 and found[3] > 0.05 else None


def _cut(picture, box):
    """The piece of a picture a thing is in, and a little around it, for its shadow and its glow."""
    (x, y, w, h), r = box, 40
    l, t, e, d = max(0, x - r), max(0, y - r), min(picture.shape[1], x + w + r), min(picture.shape[0], y + h + r)
    return {"picture": cv2.imencode(".png", picture[t:d, l:e])[1].tobytes(), "picture_box": [l, t, e - l, d - t]}


def _apart(maker, film, n, k, layer, frame, rows):
    """{"parts": [{"n", "kind", "texts", "box", "picture", "picture_box", "letters"}], "rest"} of a layer with more than one thing in it,
    each drawn by itself; rest is what lies in it besides, as the ground they stand on. {} where it is one thing."""
    if not (parts := written.parts(layer.html)):
        return {}
    alone = [replace(layer, at=-2 - m, said={**layer.said, "only": m}) for m in range(len(parts) + 1)]
    only = replace(film, shots=[replace(s, layers=alone if i == n else []) for i, s in enumerate(film.shots)], over=alone if n is None else [], captions=None)
    made = maker.prepare(only, False, k)
    _set_down(maker, made, [frame])
    seen = {}
    for number, one, _, begun, _count in made.layers:
        path = made.sheets.layers[number]["folder"] / f"{frame - begun:05d}.png"
        if one.at <= -2 and path.is_file():
            seen[-2 - one.at] = _picture(path)
    found = []
    for m, (kind, _) in enumerate(parts, 1):
        if m in seen and (box := _box(seen[m])):
            found.append({"n": m, "kind": kind, "texts": written.texts_of(layer.html, m), "box": box, **_cut(seen[m], box), **_letters([r for r in rows if len(r) > 11 and r[11] == str(m)], film)})
    if len(found) < 2:
        return {}
    ground = _box(seen[0]) if 0 in seen else None
    return {"parts": found, **({"rest": _cut(seen[0], ground)} if ground else {})}


def _all_drawn(made, f):
    """(layer, its picture) of all that stands by itself at a frame."""
    for number, one, _, begun, count in made.layers:
        path = made.sheets.layers[number]["folder"] / f"{f - begun:05d}.png"
        if one.at >= 0 and "stick" not in one.said and 0 <= f - begun <= count and path.is_file():
            yield one, path


def _drawn(made, f, at):
    return (path for one, path in _all_drawn(made, f) if one.at == at)


def _seen_of(colours, own, instead):
    """Those of a design's colours that are to be seen in this picture of it: a drawing is full of ones it never shows, such as the black
    of a line that nothing fills. All of them where none is, as in one that only shimmers through."""
    there = own[own[..., 3] > 40][:, 2::-1].astype(np.int16)
    shown = [one for one in colours if (np.abs(there - [int(instead.get(one, one)[i : i + 2], 16) for i in (1, 3, 5)]).max(axis=1) <= 16).sum() >= 4] if len(there) else []
    return shown or colours


def look(maker, text, at, frame=None, alone=False):
    """What the layer whose tag stands at `at` shows: where it is, the frame it is seen at best, its own picture, the film
    without it, and where the others are at that frame: {"frame", "box", "fills", "picture", "without", "others": {at: box}}, and
    its parts by themselves (_apart). Where nothing is seen of it at any moment, box is None and why says more: "broken" (it could not
    be drawn; what the page said is in "said"), "outside" (it stands beside the picture) or "nothing" (its drawing is empty); the film without it is there all the same.

    frame: one to look at where it is seen; where nothing of it is seen then, or none is given, the one where most of it is there. alone: only itself, for how it would look."""
    film = maker.read(text)
    n, layer = _own(film, at)
    asked = lambda one: replace(one, said={**one.said, "tells": True}) if one.at == at else one
    film = replace(film, shots=[replace(s, layers=[asked(one) for one in s.layers]) for s in film.shots], over=[asked(one) for one in film.over])
    left = lambda film, keep: replace(film, shots=[replace(s, layers=[one for one in s.layers if keep(one)]) for s in film.shots], over=[one for one in film.over if keep(one)])
    if alone:
        film = replace(left(film, lambda one: one.at == at), captions=None)
    if written.parts(layer.html):
        # So that the page tells which of its words stand in which part.
        mark = lambda one: replace(one, said={**one.said, "only": -1}) if one.at == at else one
        film = replace(film, shots=[replace(s, layers=[mark(one) for one in s.layers]) for s in film.shots], over=[mark(one) for one in film.over])
    fps, begins = film.fps, film.shots[n].at if n is not None else 0.0
    ends = begins + film.shots[n].seconds if n is not None else film.seconds
    first = round((begins + layer.start) * fps)
    last = min(round(ends * fps), first + round(layer.seconds * fps) if layer.seconds is not None else round(ends * fps)) - 1
    if n is None:
        # One shot of those it lies over is enough to see it on.
        middle = frame if frame is not None and first <= frame <= last else (first + last) // 2
        k = max(k for k, s in enumerate(film.shots) if round(s.at * fps) <= middle)
        shot = film.shots[k]
        a, b = max(first, round(shot.at * fps)), min(last, round((shot.at + shot.seconds) * fps) - 1)
    else:
        k, a, b = n, first, last
    made = maker.prepare(film, False, k)
    evenly = lambda count: {a + round((b - a) * s / count) for s in range(count + 1)}
    looked, strong = {}, {}
    for turn, some in enumerate(([frame] if frame is not None and a <= frame <= b else [], {a + round((b - a) * s) for s in FEW}, evenly(MORE), range(a, b + 1, max(1, min(2, b - a), (b - a) // ALL)))):
        some = sorted(set(some) - set(looked))
        if some:
            _set_down(maker, made, some)
        for f in some:
            # Kept as how strong it is and nothing else: there may be hundreds.
            looked[f] = next((_picture(path)[..., 3] for path in _drawn(made, f, at)), None)
            strong[f] = 0 if looked[f] is None else int(looked[f].max())
        # What is faint where it is looked at first may be strong at another moment.
        if strong and max(strong.values()) >= (NONE if turn in (0, 2) else SEEN):
            break
    over = _over(max(strong.values()))
    there = {f: float((p > over).sum()) if p is not None else 0.0 for f, p in looked.items()}
    some = sorted(there)
    middle = some[len(some) // 2]
    best = max(there, key=there.get)
    if there[middle] >= 0.97 * there[best]:
        best = middle
    looked.clear()
    shown = {best: {one.at: _picture(path) for one, path in _all_drawn(made, best)}}
    boxes = {one: _box(p, over if one == at else None) for one, p in shown[best].items()}
    rows = next((made.sheets.said(number).get(f"{best - begun:05d}.png") or () for number, one, _, begun, _count in made.layers if one.at == at), ())
    told, rows = rows, [r for r in rows if r[0] != recolour.TOLD]
    own_letters = _letters(rows, film)
    bare = lambda: {} if alone else {"without": cv2.imencode(".jpg", next(iter(maker.frames(maker.prepare(left(film, lambda one: one.at != at), True, k), [best]))), (cv2.IMWRITE_JPEG_QUALITY, 88))[1].tobytes()}
    if not boxes.get(at):
        said = next((t.split(": ", 1)[-1] for t in made.trouble if t.split(":")[0] == layer.name), None)
        x, y, e, d = own_letters.get("reach") or (0, 0, 1, 1)
        why = "broken" if said else "outside" if e <= 0 or d <= 0 or x >= film.width or y >= film.height else "nothing"
        return {"frame": best, "box": None, "fills": False, "others": {}, "why": why, **({"said": said[:200]} if said else {}), **bare(), **own_letters}
    x, y, w, h = boxes[at]
    own = shown[best][at]
    return {
        "frame": best,
        "box": [x, y, w, h],
        "colours": _seen_of(next((row[1] for row in told if row[0] == recolour.TOLD), []), own, layer.said.get("colours") or {}),
        "fills": w >= FILLS * film.width and h >= FILLS * film.height,
        **_cut(own, boxes[at]),
        **_apart(maker, film, n, k, layer, best, rows),
        **bare(),
        **own_letters,
        "others": {one: box for one, box in boxes.items() if one != at and box and not (box[2] >= FILLS * film.width and box[3] >= FILLS * film.height)},
    }
