"""Where something in a shot ends, in every frame, cleanly enough for words to stand behind it.

What it is comes from whoever knows: for a person, a small model that knows what people look like (colours alone cannot
tell dark hair from a dark leaf beside it); for anything else, a small one that finds the thing a picture is of, the
cutout model when it is set up, or the outline carried along. What comes after is the same for all of them: neighbouring frames, laid on each other, keep the edge
from changing its mind, and the picture itself says where exactly it runs and how much of a pixel of hair is hair.
"""

from __future__ import annotations

import functools
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

PEOPLE = Path(__file__).with_name("page") / "people.tflite"
THINGS = PEOPLE.with_name("things.onnx")
_SIDE = 256
_lock = threading.Lock()


@functools.lru_cache(maxsize=1)
def _net():
    return cv2.dnn.readNetFromTFLite(np.frombuffer(PEOPLE.read_bytes(), np.uint8))


@functools.lru_cache(maxsize=1)
def _finder():
    net = cv2.dnn.readNetFromONNX(np.frombuffer(THINGS.read_bytes(), np.uint8))
    return net, net.getUnconnectedOutLayersNames()[0]


def _asked(picture, box, fine=None):
    """What the model takes for a person in a box of the picture. fine: the same picture larger, for it to look at."""
    x0, y0, x1, y1 = box
    part = picture[y0:y1, x0:x1]
    if fine is not None and max(part.shape[:2]) < _SIDE:
        k = fine.shape[1] / picture.shape[1]
        part = fine[round(y0 * k) : round(y1 * k), round(x0 * k) : round(x1 * k)]
    # Made much smaller in one go, a leg falls between the pixels that are read.
    if min(part.shape[:2]) > 1.5 * _SIDE:
        part = cv2.resize(part, (_SIDE, _SIDE), interpolation=cv2.INTER_AREA)
    blob = cv2.dnn.blobFromImage(part, 1 / 255.0, (_SIDE, _SIDE), swapRB=True)
    with _lock:
        net = _net()
        net.setInput(blob)
        found = net.forward()[0, 0].copy()
    return cv2.resize(found, (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC).clip(0, 1)


def _box(mask, share):
    """Around what is marked, wider by a share of its size, never thinner than a third of its length."""
    high, wide = mask.shape
    x, y, w, h = cv2.boundingRect((mask > 127).astype(np.uint8))
    if not w or not h:
        return None
    more = share * max(w, h)
    w2, h2 = max(w + 2 * more, 0.5 * h), max(h + 2 * more, 0.5 * w)
    cx, cy = x + w / 2, y + h / 2
    x0, x1 = max(0, round(cx - w2 / 2)), min(wide, round(cx + w2 / 2))
    y0, y1 = max(0, round(cy - h2 / 2)), min(high, round(cy + h2 / 2))
    return (x0, y0, x1, y1) if x1 - x0 > 16 and y1 - y0 > 16 else None


def _upright(box, picture, more):
    """The square round a box, wider by a share of its longer side, within the picture: a model that is shown a body
    squeezed or stretched does not know it."""
    high, wide = picture
    x0, y0, x1, y1 = box
    side = min(high, wide, round(max(x1 - x0, y1 - y0) * (1 + 2 * more)))
    left = min(max(0, round((x0 + x1 - side) / 2)), wide - side)
    top = min(max(0, round((y0 + y1 - side) / 2)), high - side)
    return left, top, left + side, top + side


def _views(box, picture):
    """Three different looks at the same body. Of somebody as high as the picture the wider squares are one and the same,
    and what one of them takes for a hat would have two votes: a look of another shape stands in."""
    views = list(dict.fromkeys(_upright(box, picture, more) for more in (0.1, 0.25, 0.45)))
    x0, y0, x1, y1 = box
    for more in (0.08, 0.25):
        if len(views) < 3:
            r = more * max(x1 - x0, y1 - y0)
            one = (
                round(max(0, x0 - r)),
                round(max(0, y0 - r)),
                round(min(picture[1], x1 + r)),
                round(min(picture[0], y1 + r)),
            )
            if one not in views:
                views.append(one)
    return views


def _looks(outline):
    """Boxes to look at: (all of what is marked, with more and with less room around it; then, when it is large, a part
    at a time, for its hair and hands)."""
    high, wide = outline.shape
    x, y, w, h = cv2.boundingRect((outline > 127).astype(np.uint8))
    if min(w, h) < 4:
        return [(0, 0, wide, high)], []
    box = x, y, x + w, y + h
    whole_ = _views(box, outline.shape)
    return whole_, _parts(outline) if 0.62 * max(w, h) >= 0.36 * min(high, wide) else []


def _parts(outline, room=0.0):
    """Boxes of what is marked, with some room round it, a part at a time, the way a head or an arm fills a picture."""
    high, wide = outline.shape
    x, y, w, h = cv2.boundingRect((outline > 127).astype(np.uint8))
    if room and (box := _box(outline, room)):
        x, y, w, h = box[0], box[1], box[2] - box[0], box[3] - box[1]
    side, parts = min(round(0.62 * max(w, h)), wide, high), []
    if side < 24:
        return parts
    starts = lambda first, last, most: sorted(  # noqa: E731
        {max(0, min(most - side, round(first + (last - side - first) * k))) for k in (0, 0.5, 1)}
    )
    for top in starts(y, y + h, high):
        for left in starts(x, x + w, wide):
            part = outline[top : top + side, left : left + side] > 127
            # A closer look says something only where the edge runs through it and most of a head or a body is in it.
            if 0.15 < part.mean() < 0.9:
                parts.append((left, top, left + side, top + side))
    return parts


def likely(picture, outline):
    """How much each pixel looks like part of a person, 0 to 1, from several looks at different closeness."""
    high, wide = picture.shape[:2]
    whole_, parts = _looks(outline)
    looks = np.zeros((len(whole_), high, wide), np.float32)
    for n, box in enumerate(whole_):
        x0, y0, x1, y1 = box
        looks[n, y0:y1, x0:x1] = _asked(picture, box)
    body = np.median(looks, axis=0)
    if not parts:
        return body
    total, weight = 2.0 * body, np.full((high, wide), 2.0, np.float32)
    for x0, y0, x1, y1 in parts:
        # A look ends at its own sides, and knows least there. The closer it is, the finer it sees.
        across, down = np.arange(x1 - x0, dtype=np.float32), np.arange(y1 - y0, dtype=np.float32)
        side = 0.12 * min(x1 - x0, y1 - y0)
        near = lambda at, last, low, top: np.minimum(  # noqa: E731
            1.0, np.minimum((at + 1) / side if low else 1.0, (last - at) / side if top else 1.0)
        )
        rim = np.outer(near(down, y1 - y0, y0 > 0, y1 < high), near(across, x1 - x0, x0 > 0, x1 < wide))
        total[y0:y1, x0:x1] += rim * _asked(picture, (x0, y0, x1, y1))
        weight[y0:y1, x0:x1] += rim
    return total / weight


def _squares(shape, picture):
    """Upright squares round everybody in a rough shape: [(where they are, [boxes])]. The model knows a body as a camera
    a few steps away has it: whole, upright, and the largest thing in the picture. Several who stand together are looked
    at one stretch after another."""
    high, wide = picture.shape[:2]
    count, marks, stats, _ = cv2.connectedComponentsWithStats((shape > 0.4).astype(np.uint8), connectivity=8)
    found = []
    for k in range(1, count):
        x, y, w, h, much = stats[k]
        if h < 0.045 * high or much < 0.08 * w * h:
            continue
        # As wide as somebody with their arms out; more than that is several.
        parts = max(1, round(w / (0.75 * h))) if w > 1.1 * h else 1
        for n in range(parts):
            left, right = round(x + n * w / parts), round(x + (n + 1) * w / parts)
            column = marks[:, left:right] == k
            rows = np.flatnonzero(column.any(1))
            if not len(rows):
                continue
            box = left, int(rows[0]), right, int(rows[-1]) + 1
            own = np.zeros(shape.shape, bool)
            own[:, left:right] = column
            found.append((own, _views(box, (high, wide))))
    return found


def each_body(picture, shape, fine=None):
    """A rough shape of everybody, looked at again one body at a time. What is no body when looked at by itself, a post
    or a piece of ground, is gone; a leg that was cut off by the side of an earlier look is there."""
    high, wide = picture.shape[:2]
    made = np.zeros((high, wide), np.float32)
    for own, boxes in _squares(shape, picture):
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        looks = np.zeros((len(boxes), y1 - y0, x1 - x0), np.float32)
        for n, (a, b, c, d) in enumerate(boxes):
            looks[n, b - y0 : d - y0, a - x0 : c - x0] = _asked(picture, (a, b, c, d), fine)
        seen = whole(np.median(looks, axis=0))
        # Others in the same look are found by their own.
        r = max(3, round(0.03 * wide))
        near = cv2.dilate(own[y0:y1, x0:x1].astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8))
        part = made[y0:y1, x0:x1]
        made[y0:y1, x0:x1] = np.maximum(part, seen * near)
    return made


def person_in(picture, outline):
    """How much of what was marked is a person, 0 to 1; 0 when it is only a part of one, a hand or a face."""
    marked = outline > 127
    if marked.sum() < 400:
        return 0.0
    found = likely(picture, outline) > 0.5
    r = max(3, round(0.03 * picture.shape[1]))
    near = cv2.dilate(marked.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0
    both = float((found & marked).sum())
    if both <= 0.7 * float((found & near).sum()):
        return 0.0
    # Seen whole, a plain round thing is taken for a head and shoulders. Of somebody the parts are known as well.
    closer = [
        float((_asked(picture, box) > 0.5)[marked[box[1] : box[3], box[0] : box[2]]].mean())
        for box in _parts(outline, 0.08)
    ]
    return both / float(marked.sum()) if not closer or np.median(closer) > 0.25 else 0.0


def _guided(guide, rough, r, eps):
    """rough with its edges moved onto those of a colour picture (He, Sun and Tang's guided filter)."""
    box = lambda x: cv2.blur(x, (2 * r + 1, 2 * r + 1))  # noqa: E731
    mean, mean_p = box(guide), box(rough)
    across = box(guide * rough[..., None]) - mean * mean_p[..., None]
    pairs = {
        (i, j): box(guide[..., i] * guide[..., j]) - mean[..., i] * mean[..., j] for i in range(3) for j in range(i, 3)
    }
    a, b, c = pairs[0, 0] + eps, pairs[0, 1], pairs[0, 2]
    d, e, f = pairs[1, 1] + eps, pairs[1, 2], pairs[2, 2] + eps
    # The inverse of each pixel's own 3×3 of how its colours vary together.
    aa, ab, ac = d * f - e * e, c * e - b * f, b * e - c * d
    bb, bc, cc = a * f - c * c, b * c - a * e, a * d - b * b
    whole = a * aa + b * ab + c * ac
    x, y, z = cv2.split(across)
    way = (
        np.dstack([(aa * x + ab * y + ac * z), (ab * x + bb * y + bc * z), (ac * x + bc * y + cc * z)])
        / whole[..., None]
    )
    rest = mean_p - (way * mean).sum(2)
    return (box(way) * guide).sum(2) + box(rest)


def _settled(picture, rough, wide):
    """The rough shape settled on the picture's own edges, hair and all, and nowhere far from where it was."""
    sharp = np.clip((rough - 0.5) * 2.2 + 0.5, 0, 1).astype(np.float32)
    r = max(2, round(wide / 360))
    fine = np.clip((_guided(picture.astype(np.float32) / 255, sharp, r, 1.5e-3) - 0.5) * 1.3 + 0.5, 0, 1)
    k = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    return np.clip(fine, cv2.erode(sharp, k), cv2.dilate(sharp, k)).astype(np.float32)


def _onto(before, after, known=None, pair=None):
    """Where each pixel of after was in before; both grey and half as large as the shapes laid with it.
    known: what was found before, by pair, for whoever asks for the same ones again."""
    high, wide = after.shape
    flow = None if known is None else known.get(pair)
    if flow is None:
        flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM).calc(after, before, None)
        if known is not None:
            known[pair] = flow.astype(np.float16)
    flow = flow.astype(np.float32)
    flow = cv2.resize(flow, (wide * 2, high * 2)) * 2
    y, x = np.mgrid[0 : high * 2, 0 : wide * 2].astype(np.float32)
    return x + flow[..., 0], y + flow[..., 1]


def whole(shape):
    """A shape without the doubts in the middle of it: a model that is sure of a body all around a dark back or a bag
    strap has no reason to leave a hole there. Where it sees nothing of the thing, as under a bent arm, is one."""
    shape = shape.copy()
    r = max(1, round(0.003 * shape.shape[1]))
    k3 = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    for level in (0.95, 0.8, 0.65, 0.5):
        # Closed over the hair's breadth by which a doubt may touch the edge.
        solid = cv2.dilate((shape > level).astype(np.uint8), k3)
        count, marks, stats, _ = cv2.connectedComponentsWithStats(1 - solid, connectivity=4)
        if count < 3:
            continue
        # Each doubt with how sure it is by itself; what lies behind is not the thing at all.
        sure = np.bincount(marks.ravel(), shape.ravel(), count) / np.maximum(1, stats[:, 4])
        inside = [k for k in range(1, count) if sure[k] > 0.4 and stats[k][4] < solid.sum()]
        if inside:
            there = cv2.dilate(np.isin(marks, inside).astype(np.uint8), k3) > 0
            shape[there] = np.maximum(shape[there], level)
    return shape


def borne_out(pictures, found, sure=False, bodies=False):
    """Each shape as those of the frames looked at just before and after it bear it out: who is seen in them is there in
    this one too, though not recognised; what is taken for somebody only once is not. sure: each knows what it found, and only its doubts are settled so.
    bodies: everybody was looked at by themselves, so that is asked of somebody as a whole: a leg that swings is nowhere
    near where it was, and is theirs all the same."""
    high, wide = (v // 2 * 2 for v in pictures[0].shape[:2])
    half = {
        n: cv2.resize(
            cv2.cvtColor(pictures[n][:high, :wide], cv2.COLOR_BGR2GRAY),
            None,
            fx=0.5,
            fy=0.5,
            interpolation=cv2.INTER_AREA,
        )
        for n in found
    }
    keys = sorted(found)

    def one(k):
        n = keys[k]
        seen, sure_of = [found[n][:high, :wide]], []
        for other in keys[max(0, k - 2) : k] + keys[k + 1 : k + 3]:
            x, y = _onto(half[other], half[n])
            grey = cv2.remap(
                half[other], x[::2, ::2] / 2, y[::2, ::2] / 2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            )
            off = cv2.blur(cv2.absdiff(grey, half[n]).astype(np.float32), (5, 5))
            same = cv2.resize(np.exp(-((off / 18) ** 2)), (wide, high))
            if same.mean() < 0.35:
                continue  # Another shot altogether, across a cut: it says nothing of who is here.
            seen.append(same * cv2.remap(found[other], x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
            sure_of.append(same)
        if len(seen) < 3:
            return found[n]
        ranked = np.sort(np.stack(seen), axis=0)
        # Two others who saw it are enough; one alone, this one or another, is not.
        shape = found[n].copy()
        if bodies:
            others = np.sort(np.stack(seen[1:]), axis=0)[-2:]
            kept = _whole_bodies(seen[0], others[-1], others[0])
            shape[:high, :wide] = _settled_between(kept, seen[1:], sure_of)
        else:
            shape[:high, :wide] = np.maximum(seen[0], np.minimum(ranked[-2], 4 * seen[0])) if sure else ranked[-2]
        return shape

    with ThreadPoolExecutor(3) as pool:
        return dict(zip(keys, pool.map(one, range(len(keys)))))


def _settled_between(own, others, sure):
    """A shape's own doubts settled by those around it, wherever the picture shows for certain what it showed there: the
    middle one of them all. Where something swings past, each frame knows best itself."""
    # How surely the same thing is seen, more strictly than when somebody is looked for.
    strict = [np.power(one, 5) for one in sure]
    shapes = np.stack([own, *(shape / np.maximum(s, 0.05) for shape, s in zip(others, sure))]).clip(0, 1)
    weights = np.stack([np.ones_like(own), *strict])
    order = np.argsort(shapes, axis=0)
    ranked = np.take_along_axis(shapes, order, axis=0)
    reached = np.cumsum(np.take_along_axis(weights, order, axis=0), axis=0)
    middle = np.take_along_axis(ranked, (reached >= reached[-1] / 2).argmax(0)[None], axis=0)[0]
    known = np.clip(weights[1:].sum(0) - 1.5, 0, 1)
    return (own * (1 - known) + middle * known).astype(np.float32)


def _whole_bodies(own, once, twice):
    """Everybody in a frame's own shape whom one of the others knows as well, and who is in two of the others though not
    in this one. once, twice: what at least one and two of the others show, laid onto this frame."""
    kept = own.copy()
    pieces = lambda shape: cv2.connectedComponents((shape > 0.4).astype(np.uint8), connectivity=8)  # noqa: E731
    count, marks = pieces(own)
    much = np.maximum(1, np.bincount(marks.ravel(), minlength=count))
    known = np.bincount(marks.ravel(), (once > 0.4).ravel(), count) / much
    for k in range(1, count):
        if known[k] < 0.35:
            gone = cv2.dilate((marks == k).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
            kept[gone] = np.minimum(kept[gone], twice[gone])
    count, marks = pieces(twice)
    much = np.maximum(1, np.bincount(marks.ravel(), minlength=count))
    here = np.bincount(marks.ravel(), (own > 0.4).ravel(), count) / much
    for k in range(1, count):
        if here[k] < 0.35:
            add = cv2.dilate((marks == k).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
            kept[add] = np.maximum(kept[add], twice[add])
    return kept


def between(pictures, found):
    """The shapes of every frame from those of some, the others' laid on from both sides along how the picture moves.
    Who walks moves a few pixels from one frame to the next: that is followed far more quickly than looked for anew."""
    high, wide = (v // 2 * 2 for v in pictures[0].shape[:2])
    grey = (
        lambda n: cv2.resize(  # noqa: E731
            cv2.cvtColor(pictures[n][:high, :wide], cv2.COLOR_BGR2GRAY),
            None,
            fx=0.5,
            fy=0.5,
            interpolation=cv2.INTER_AREA,
        )
    )
    keys = sorted(found)

    def one(n):
        if n in found:
            return found[n]
        shape, here = np.zeros(pictures[0].shape[:2], np.float32), grey(n)
        total, weight = np.zeros((high, wide), np.float32), np.full((high, wide), 1e-4, np.float32)
        a, b = max(k for k in keys if k < n), min(k for k in keys if k > n)
        for k, near in ((a, b - n), (b, n - a)):
            there = grey(k)
            x, y = _onto(there, here)
            laid = cv2.remap(there, x[::2, ::2] / 2, y[::2, ::2] / 2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            off = cv2.blur(cv2.absdiff(laid, here).astype(np.float32), (5, 5))
            same = near / (b - a) * (0.02 + cv2.resize(np.exp(-((off / 14) ** 2)), (wide, high)))
            total += same * cv2.remap(found[k], x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            weight += same
        shape[:high, :wide] = total / weight
        shape[high:], shape[:, wide:] = shape[high - 1 : high], shape[:, wide - 1 : wide]
        return shape

    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(one, range(len(pictures))))


def _agreed(pictures, shapes, known=None):
    """Each shape averaged with its neighbours' laid onto it, where they show the same thing there."""
    high, wide = (v // 2 * 2 for v in pictures[0].shape[:2])
    half = [
        cv2.resize(
            cv2.cvtColor(p[:high, :wide], cv2.COLOR_BGR2GRAY), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA
        )
        for p in pictures
    ]

    def one(n):
        shape = shapes[n].copy()
        here = shape[:high, :wide]
        total, weight = here.copy(), np.ones_like(here)
        for k, most in ((n - 1, 0.9), (n + 1, 0.9), (n - 2, 0.6), (n + 2, 0.6), (n - 3, 0.35), (n + 3, 0.35)):
            if not 0 <= k < len(pictures):
                continue
            x, y = _onto(half[k], half[n], known, (k, n))
            laid = cv2.remap(shapes[k], x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            grey = cv2.remap(
                half[k], x[::2, ::2] / 2, y[::2, ::2] / 2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            )
            off = cv2.blur(cv2.absdiff(grey, half[n]).astype(np.float32), (5, 5))
            same = most * cv2.resize(np.exp(-((off / 14) ** 2)), (wide, high))
            total += same * laid
            weight += same
        shape[:high, :wide] = total / weight
        return shape

    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(one, range(len(pictures))))


def the_thing(picture, outline):
    """How much each pixel looks like part of the one thing a picture of just what was marked would be of, 0 to 1.
    Somebody walking in front of it is not. Where the model is half sure, a dark bag on a pale case or an arm at the
    end of a car, the outline that was marked says which."""
    high, wide = picture.shape[:2]
    total, count = np.zeros((high, wide), np.float32), 0
    # What is all of the picture looks like the wall behind it, and with much around it something else is the thing.
    for share in (0.25, 0.1):
        if count and ((total > 0.2) & (total < 0.8)).sum() < 0.05 * (total > 0.5).sum():
            break  # Sure of all of it at the first look.
        box = _box(outline, share)
        if box is None:
            continue
        x0, y0, x1, y1 = box
        part = cv2.resize(picture[y0:y1, x0:x1], (320, 320), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32)
        part = (part / max(float(part.max()), 1.0) - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
        with _lock:
            net, name = _finder()
            net.setInput(part.transpose(2, 0, 1)[None].astype(np.float32))
            seen = net.forward(name)[0, 0].copy()
        total[y0:y1, x0:x1] += cv2.resize(seen, (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC).clip(0, 1)
        count += 1
    found = total / max(count, 1)
    marked = cv2.GaussianBlur(outline.astype(np.float32) / 255, (0, 0), 0.006 * wide)
    unsure = np.minimum(1.0, 6 * found * (1 - found))
    return np.clip(found + 0.8 * (marked - 0.5) * unsure, 0, 1)


def is_one_thing(picture, outline):
    """Whether what was marked is what the small model finds there, no more and no less."""
    marked = outline > 127
    if marked.sum() < 400:
        return False
    found = roughly(the_thing, picture, outline) > 0.5
    return float((found & marked).sum()) > 0.8 * max(marked.sum(), found.sum())


def _near(outline):
    """How far from an outline the thing may still reach."""
    r = max(3, round(0.075 * outline.shape[1]))
    return cv2.dilate(outline, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))


def roughly(seen_as, picture, outline, near=None):
    """What was marked as a model sees it, without anything else close by, unless they touch. near: how far it may
    reach, when not just around the outline."""
    high, wide = picture.shape[:2]
    if not (outline > 127).any():
        return np.zeros((high, wide), np.float32)
    r = max(3, round(0.075 * wide))
    near = _near(outline) if near is None else near
    shape = seen_as(picture, outline) * cv2.GaussianBlur(near.astype(np.float32) / 255, (0, 0), r / 4)
    count, marks = cv2.connectedComponents((shape > 0.5).astype(np.uint8))
    held = [int(((marks == k) & (outline > 127)).sum()) for k in range(1, count)]
    for k, own in enumerate(held, 1):
        if own < 0.2 * max(held):
            shape[cv2.dilate((marks == k).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0] = 0
    return shape.astype(np.float32)


def followed(seen_as, pictures, outlines, marked, step=2):
    """What was marked in one frame, in all of them. outlines: the mark itself, carried along. Where it has slid off, as
    from a back that turns or an arm that passes, the shape found just before says where to look as well."""
    high, wide = (v // 2 * 2 for v in pictures[0].shape[:2])
    grey = (
        lambda n: cv2.resize(  # noqa: E731
            cv2.cvtColor(pictures[n][:high, :wide], cv2.COLOR_BGR2GRAY),
            None,
            fx=0.5,
            fy=0.5,
            interpolation=cv2.INTER_AREA,
        )
    )
    solid = lambda shape: (np.clip(shape, 0, 1) * 255).astype(np.uint8)  # noqa: E731
    share = lambda part, of: float(((part > 127) & (of > 127)).sum()) / max(1.0, float((of > 127).sum()))  # noqa: E731
    r = max(3, round(0.02 * wide))
    round_ = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    first = whole(roughly(seen_as, pictures[marked], outlines[marked]))
    found = {marked: first}
    filled = share(solid(first), outlines[marked])
    for way in (step, -step):
        before, known, last = marked, solid(first), len(pictures) - 1 if way > 0 else 0
        while before != last:
            n = min(last, before + way) if way > 0 else max(last, before + way)
            x, y = _onto(grey(before), grey(n))
            carried = np.zeros_like(outlines[n])
            carried[:high, :wide] = cv2.remap(known, x, y, cv2.INTER_LINEAR)
            outline, near = outlines[n], None
            # As long as the thing fills the mark as it did at first, the mark holds, and keeps out whoever stands beside.
            if filled > 0.3 and (carried > 127).any() and share(carried, outlines[n]) < 0.8 * filled:
                left = share(outlines[n], carried) > 0.25
                outline = np.maximum(carried, outlines[n]) if left else carried
                near = np.maximum(cv2.dilate(carried, round_), _near(outlines[n])) if left else _near(carried)
            shape = whole(roughly(seen_as, pictures[n], outline, near))
            found[n] = shape
            # Lost for a moment, in a blur or behind somebody: what was known goes on being carried.
            known = solid(shape) if share(solid(shape), carried) > 0.5 or not (carried > 127).any() else carried
            before = n
    return between(pictures, borne_out(pictures, found, sure=True))


def _apart(picture, shape):
    """The shape without what beside its edge has the colours of what is behind it. Who knows the thing keeps out what
    only shares its colours, like a leaf by dark hair; the colours keep out what is only near it, like the wall."""
    high, wide = shape.shape
    r = max(1, round(0.004 * wide))
    k = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    unsure = ((shape > 0.08) & (shape < 0.92)).astype(np.uint8)
    # What is close by tells the colours; the rest of the picture may hold any.
    x, y, w, h = cv2.boundingRect(cv2.dilate(unsure, np.ones((16 * r + 1, 16 * r + 1), np.uint8)))
    if not w or not h:
        return shape
    part = np.s_[y : y + h, x : x + w]
    inside = cv2.erode((shape > 0.92).astype(np.uint8), k)[part] > 0
    outside = cv2.dilate((shape > 0.08).astype(np.uint8), k)[part] == 0
    if inside.sum() <= 50 or outside.sum() <= 50:
        return shape
    maybe = np.where(shape[part] > 0.5, cv2.GC_PR_FGD, cv2.GC_PR_BGD)
    told = np.where(inside, cv2.GC_FGD, np.where(outside, cv2.GC_BGD, maybe)).astype(np.uint8)
    cv2.setRNGSeed(1)
    cv2.grabCut(picture[part].copy(), told, None, np.zeros((1, 65)), np.zeros((1, 65)), 3, cv2.GC_INIT_WITH_MASK)
    kept = shape.copy()
    kept[part] = (told == cv2.GC_FGD) | (told == cv2.GC_PR_FGD)
    # A buckle, a strap or a watch has other colours too: a hole all around in the thing is part of it when it is small,
    # or when who knows the thing saw it there.
    count, marks, stats, _ = cv2.connectedComponentsWithStats((kept < 0.5).astype(np.uint8), connectivity=4)
    seen = np.bincount(marks.ravel(), shape.ravel(), count) / np.maximum(1, stats[:, 4])
    own = [k for k in range(1, count) if stats[k][4] < (0.03 * wide) ** 2 or seen[k] > 0.35]
    kept[np.isin(marks, own)] = 1.0
    return np.minimum(shape, cv2.GaussianBlur(kept, (0, 0), 1.2))


def finished(pictures, rough, larger=None, apart=False):
    """Rough shapes, 0 to 1 for every frame, made to agree from frame to frame and settled on the picture's own edges.
    larger(n) gives frame n as large as its shape is wanted, for the edge itself. apart: whoever found the shape knew
    the thing but not its colours, so these are asked as well."""
    high, wide = pictures[0].shape[:2]
    known = {} if apart else None
    rough = _agreed(pictures, rough, known)
    if apart:
        with ThreadPoolExecutor(3) as pool:
            rough = _agreed(pictures, list(pool.map(lambda p, r: whole(_apart(p, r)), pictures, rough)), known)
    known = None

    def edged(n):
        picture = larger(n) if larger else pictures[n]
        size = picture.shape[1::-1]
        shape = rough[n] if size == (wide, high) else cv2.resize(rough[n], size, interpolation=cv2.INTER_CUBIC)
        # Only where the edge runs is there anything to settle.
        x, y, w, h = cv2.boundingRect(((shape > 0.02) & (shape < 0.98)).astype(np.uint8))
        result = (shape > 0.5).astype(np.float32)
        if w and h:
            m = max(8, round(size[0] / 60))
            part = np.s_[max(0, y - m) : y + h + m, max(0, x - m) : x + w + m]
            result[part] = _settled(picture[part], shape[part], size[0])
        return result

    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(edged, range(len(pictures))))


def _snapped(picture, shape, spot):
    """A place outlined by hand, with its side moved onto where the picture itself ends there."""
    high, wide = spot.shape
    x, y, w, h = cv2.boundingRect((spot > 0.5).astype(np.uint8))
    if min(w, h) < 4:
        return spot
    m = max(6, round(0.35 * max(w, h)))
    part = np.s_[max(0, y - m) : y + h + m, max(0, x - m) : x + w + m]
    inside, own = spot[part] > 0.5, shape[part] > 0.9
    r = max(1, round(0.12 * min(w, h)))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    core = cv2.erode(inside.astype(np.uint8), k) > 0
    around = cv2.dilate(inside.astype(np.uint8), k) > 0
    told = np.full(inside.shape, cv2.GC_BGD, np.uint8)
    told[around] = cv2.GC_PR_BGD
    told[inside] = cv2.GC_PR_FGD
    told[core | (own & around)] = cv2.GC_FGD
    if (told == cv2.GC_BGD).sum() < 50 or (told == cv2.GC_FGD).sum() < 20:
        return spot
    cv2.setRNGSeed(1)
    cv2.grabCut(picture[part].copy(), told, None, np.zeros((1, 65)), np.zeros((1, 65)), 3, cv2.GC_INIT_WITH_MASK)
    found = ((told == cv2.GC_FGD) | (told == cv2.GC_PR_FGD)) & around
    # Colours that say something quite different from the hand that drew it have not understood it.
    if (found & inside).sum() < 0.4 * inside.sum():
        return spot
    made = np.zeros((high, wide), np.float32)
    made[part] = cv2.GaussianBlur(found.astype(np.float32), (0, 0), 0.8)
    return made


def mended(pictures, shapes, points, marked, add, first, last):
    """Shapes with one place put right: outlined in frame marked, it goes along with what moves there from first to last,
    and belongs to the thing (add) or does not."""
    high, wide = (v // 2 * 2 for v in pictures[0].shape[:2])
    size = pictures[0].shape[1::-1]
    grey = (
        lambda n: cv2.resize(  # noqa: E731
            cv2.cvtColor(pictures[n][:high, :wide], cv2.COLOR_BGR2GRAY),
            None,
            fx=0.5,
            fy=0.5,
            interpolation=cv2.INTER_AREA,
        )
    )
    spot = np.zeros(size[::-1], np.uint8)
    cv2.fillPoly(spot, [np.round(np.array(points, float) * size * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    spot = spot.astype(np.float32) / 255
    if add:
        spot = _snapped(pictures[marked], cv2.resize(shapes[marked], size, interpolation=cv2.INTER_AREA), spot)
    laid = {marked: spot}
    for way, end in ((1, last), (-1, first)):
        n, there = marked, grey(marked)
        while n != end and (end - n) * way > 0:
            here = grey(n + way)
            x, y = _onto(there, here)
            one = np.zeros_like(spot)
            one[:high, :wide] = cv2.remap(laid[n], x, y, cv2.INTER_LINEAR)
            n, there = n + way, here
            laid[n] = one
    made = list(shapes)
    for n, one in laid.items():
        if not first <= n <= last:
            continue
        one = cv2.resize(one, shapes[n].shape[1::-1], interpolation=cv2.INTER_CUBIC).clip(0, 1)
        # Carried over many frames its side grows soft; what is inside it is inside.
        one = np.clip((one - 0.5) * 2 + 0.5, 0, 1).astype(np.float32)
        made[n] = np.maximum(shapes[n], one) if add else np.minimum(shapes[n], 1 - one)
    return made


def bites(pictures, shapes, where=None):
    """Where the edge jumps by itself from one frame to the next, apart from how the picture moves, as when a leaf
    beside a head counts as hair in one frame and not in the next: for every step, how much jumped and how long the
    edge is, both in shares of the picture's width. where: only what is inside these places counts."""
    wide = 640
    high = round(wide * pictures[0].shape[0] / pictures[0].shape[1] / 2) * 2
    fit = lambda one: cv2.resize(one, (wide, high), interpolation=cv2.INTER_AREA)  # noqa: E731
    half = [
        cv2.resize(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY), (wide // 2, high // 2), interpolation=cv2.INTER_AREA)
        for p in pictures
    ]
    shapes = [fit(one) for one in shapes]
    where = None if where is None else [fit(one.astype(np.float32)) > 0.5 for one in where]
    # The grain of the picture moves an edge a little everywhere; a jump is a piece as wide as this.
    piece = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    soft = lambda one: cv2.GaussianBlur(one, (0, 0), 0.8)  # noqa: E731
    found = []
    for n in range(len(shapes) - 1):
        x, y = _onto(half[n], half[n + 1])
        laid = cv2.remap(shapes[n], x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        # Only where the picture itself is sure to be the same thing in both: what moves fast, comes into the frame or
        # out from behind something has a new edge, not a wrong one.
        back_x, back_y = _onto(half[n + 1], half[n])
        there = lambda one: cv2.remap(one, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        own_y, own_x = np.mgrid[0:high, 0:wide]
        lost = np.hypot(there(back_x) - own_x, there(back_y) - own_y)
        grey = cv2.remap(half[n], x[::2, ::2] / 2, y[::2, ::2] / 2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        off = cv2.resize(cv2.blur(cv2.absdiff(grey, half[n + 1]).astype(np.float32), (3, 3)), (wide, high))
        here = (x > 2) & (y > 2) & (x < wide - 3) & (y < high - 3) & (lost < 1.0) & (off < 10)
        if where is not None:
            here &= where[n + 1] & (cv2.remap(where[n].astype(np.uint8), x, y, cv2.INTER_NEAREST) > 0)
        jumped = ((np.abs(soft(laid) - soft(shapes[n + 1])) > 0.45) & here).astype(np.uint8)
        solid = (shapes[n + 1] > 0.5).astype(np.uint8)
        edge = (cv2.morphologyEx(solid, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0) & here
        found.append(
            (float(cv2.morphologyEx(jumped, cv2.MORPH_OPEN, piece).sum()) / wide, float(edge.sum()) / 2 / wide)
        )
    return found


# A jump smaller than this, in shares of the width, is not seen.
BITE = 0.03


def bitten(steps, least=0.03):
    """The steps where an edge jumps by itself, when that is how it is and not something that happens once."""
    judged = [k for k, (_, long) in enumerate(steps) if long > least]
    bad = [k for k in judged if steps[k][0] > BITE]
    return bad if len(bad) >= 4 and len(bad) > 0.12 * len(judged) else []
