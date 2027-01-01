"""The one a shot is about, cut out to stand before words: the person, and what they hold, carry or pull.

Who that is and roughly where, the small model of silhouette.py says. Where they end, the cutout model says, asked about
them alone; it answers 256 places across, so its edge is moved onto the picture's own at full size, all of a piece: an
edge that follows every pixel's colour follows the grain of the footage as well, and comes out like a saw. Passers-by are
the place, not the person, and stay behind the words.

What the model was not sure of is kept beside the outline. Clear air between an arm and a body, a corner of an umbrella
against the sky: there it hesitates, and there words would show what is wrong.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from . import silhouette

# Every so many frames the model is asked; between them the shapes go along with the picture.
STEP = 3
# Of the picture, what the lead has to fill, and how much of their outline others may touch: below and above that the
# model's 256 places are too few, or it takes two for one.
LEAST, TOUCHED = 0.04, 0.1
# How far the outline may be moved to the picture's own edge, and what is smoothed out of it, of a picture 1280 wide.
REACH, SMOOTH, BACK, SOFT = 5.0, 2.2, 0.6, 1.6
_ellipse = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
_likely = lambda odds: 1 / (1 + np.exp(-2 * odds))


def unfit(pictures, rough):
    """Why this shot is not one to cut its lead out of, told from a few looks before anything is cut: "small", or
    "crowded" when others stand against them or before them. Nothing when it is."""
    count = len(pictures)
    looks = [rough[n] > 0.4 for n in sorted({round((count - 1) * k / 6) for k in range(7)})]
    said = []
    if float(np.median([one.mean() for one in looks])) < LEAST:
        said.append("small")
    touched = []
    for n in sorted({round((count - 1) * (k + 0.5) / 5) for k in range(5)}):
        line = cv2.morphologyEx((rough[n] > 0.4).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
        near = cv2.dilate(beside(pictures[n], rough[n]).astype(np.uint8), _ellipse(round(0.02 * line.shape[1]))) > 0
        touched.append(float((line & near).sum()) / max(1, line.sum()))
    if float(np.median(touched)) > TOUCHED:
        said.append("crowded")
    return said


def doubtful(sure, shape):
    """Where the model could not say whether it is the lead or the place, as wide as can be seen: its doubts along every
    edge are only as wide as it can tell places apart."""
    _, _, w, h = cv2.boundingRect((shape > 0.5).astype(np.uint8))
    r = max(2, round(max(w, h) * 1.5 / 256 * 1.6))
    return cv2.morphologyEx(((sure > 0.12) & (sure < 0.88)).astype(np.uint8), cv2.MORPH_OPEN, _ellipse(r)) > 0


def question(own, others, wide, high):
    """What the cutout model is asked about one body: the square of the picture to look at, in its pixels, a box, points
    on it and points on others who stand near."""
    from clipen.editing.cutout_worker import inside_points

    h, w = own.shape
    ys, xs = np.nonzero(own)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    room = 0.06 * max(x1 - x0, y1 - y0)
    box = [max(0, (x0 - room) / w), max(0, (y0 - room) / h), min(1, (x1 + room) / w), min(1, (y1 + room) / h)]
    core = cv2.erode(own.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(1, round(0.02 * (y1 - y0)))) > 0
    side = max(160, max(x1 - x0, y1 - y0) * 1.5 * wide / w)

    def span(middle, full):
        much = min(side, full)
        a = min(max(0, middle - much / 2), full - much)
        return round(a), round(a + much)

    (a, b), (c, d) = span((x0 + x1) / 2 * wide / w, wide), span((y0 + y1) / 2 * high / h, high)
    leave = []
    count, marks, stats, _ = cv2.connectedComponentsWithStats((others & ~own).astype(np.uint8))
    for k in sorted(range(1, count), key=lambda k: -stats[k][4])[:4]:
        oy, ox = np.nonzero(marks == k)
        if len(ox) < 30:
            continue
        i = int(((ox - ox.mean()) ** 2 + (oy - oy.mean()) ** 2).argmin())
        x, y = (ox[i] + 0.5) / w, (oy[i] + 0.5) / h
        if a < x * wide < b and c < y * high < d:
            leave.append((x, y))
    return {
        "crop": [a, c, b, d],
        "box": [round(float(v), 4) for v in box],
        "include": [[round(float(v), 4) for v in p] for p in inside_points(core if core.sum() > 40 else own)],
        "exclude": [[round(float(v), 4) for v in p] for p in leave],
    }


def _odds(answer, shape, size):
    """The model's own odds laid into the picture, of its three answers the one that fits what was already known."""
    h, w = shape.shape
    x0, y0, x1, y1 = (round(v * w / size[0]) for v in answer["crop"])
    known = (shape > 0.4).astype(np.float32)
    best = None
    for score, one in zip(answer["scores"], answer["odds"]):
        odds = np.full((h, w), -4, np.float32)
        odds[y0:y1, x0:x1] = cv2.resize(np.clip(one, -4, 4).astype(np.float32), (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC)
        p = _likely(odds)
        fits = (p * known).sum() / max(1, known.sum())
        fits += 0.3 * float(score) - 0.7 * (p * (1 - known)).sum() / max(1, p.sum())
        if best is None or fits > best[0]:
            best = (fits, odds)
    return best[1]


def _their_own(odds, shape, box):
    """The odds of the body asked about, without the shadow at its feet and without whoever stands beside."""
    h, w = odds.shape
    odds = odds.copy()
    x0, x1 = (round(v * w) for v in (box[0] - 0.06 * (box[2] - box[0]), box[2] + 0.06 * (box[2] - box[0])))
    odds[:, : max(0, x0)], odds[:, max(0, x1) :] = -4, -4
    near = cv2.dilate((shape > 0.3).astype(np.uint8), _ellipse(max(3, round(0.03 * (box[3] - box[1]) * h))))
    below = near == 0
    below[: round((box[1] + box[3]) / 2 * h)] = False
    odds[below] = np.minimum(odds[below], -3)
    return odds


def _one_piece(shape):
    """One body is one piece: what lies apart from it is somebody else, and a pinhole in it is no hole."""
    count, marks, stats, _ = cv2.connectedComponentsWithStats((shape > 0.5).astype(np.uint8))
    if count < 2:
        return shape
    least = 0.35 * stats[1:, 4].max()
    kept = np.isin(marks, [k for k in range(1, count) if stats[k, 4] > least]).astype(np.uint8)
    shape = np.where(cv2.dilate(kept, _ellipse(3)) > 0, shape, 0)
    count, marks, stats, _ = cv2.connectedComponentsWithStats(1 - (shape > 0.5).astype(np.uint8))
    return np.where(np.isin(marks, [k for k in range(1, count) if stats[k, 4] < 60]), 1, shape).astype(np.float32)


def shapes(pictures, rough, held, ask, size, person=True):
    """(a shape for every frame, {frame: how sure the model was}, the flow already worked out), or None when the model
    has no answer. rough: the lead as the small model has them. held: what they hold, each a mark carried along.
    ask([(frame, question, person)]) -> an answer for each. person: whether the lead is one, or a thing."""
    count = len(pictures)
    asked, who = [], []
    for n in sorted({*range(0, count, STEP), count - 1}):
        body = rough[n] > 0.4
        if body.sum() < 400:
            continue
        around = beside(pictures[n], rough[n])
        asked.append((n, question(body, around, *size), person))
        who.append((rough[n], True))
        for one in held:
            if (one[n] > 127).sum() > 40:
                asked.append((n, question(one[n] > 127, body, *size), False))
                who.append((one[n].astype(np.float32) / 255, False))
    if not asked or (answers := ask(asked)) is None:
        return None
    people, things, sure = {}, {}, {}
    for (n, said, _), (shape, leads), answer in zip(asked, who, answers):
        if answer is None:
            continue
        odds = _odds(answer, shape, size)
        if leads and person:
            odds = _their_own(odds, shape, said["box"])
        into = people if leads else things
        into[n] = np.maximum(into.get(n, 0), _likely(odds)).astype(np.float32)
        sure[n] = np.maximum(sure.get(n, 0), 1 / (1 + np.exp(-odds))).astype(np.float32)
    if len(people) < min(2, count):
        return None
    # Beyond the first and last answer nothing is known but what the small model saw.
    for n in (0, count - 1):
        people.setdefault(n, rough[n])
    known = {}
    settle = lambda found, **how: [
        _one_piece(one)
        for one in silhouette._agreed(
            pictures, silhouette.between(pictures, silhouette.borne_out(pictures, found, **how)), known
        )
    ]
    made = settle(people, bodies=True) if person else settle(people, sure=True)
    if things:
        for n in people:
            things.setdefault(n, np.zeros_like(people[n]))
        made = [np.maximum(a, b) for a, b in zip(made, settle(things, sure=True))]
    return made, sure, known


def beside(picture, shape):
    """Others in the picture close to the lead, as the small model sees them when it looks round the lead."""
    high, wide = shape.shape
    x, y, w, h = cv2.boundingRect((shape > 0.4).astype(np.uint8))
    a, b, c, d = silhouette._upright((x, y, x + w, y + h), (high, wide), 0.5)
    seen = np.zeros(shape.shape, bool)
    seen[b:d, a:c] = silhouette._asked(picture, (a, b, c, d)) > 0.5
    own = cv2.dilate((shape > 0.3).astype(np.uint8), _ellipse(round(0.012 * wide))) > 0
    return cv2.morphologyEx((seen & ~own).astype(np.uint8), cv2.MORPH_OPEN, _ellipse(max(1, wide // 400))) > 0


def inside(picture, shape):
    """How far inside the outline every place of a picture is, in its pixels, below 0 outside: the shape's outline moved,
    a few pixels at most and turning little on its way, onto where the picture itself changes colour."""
    high, wide = picture.shape[:2]
    unit = wide / 1280
    x, y, w, h = cv2.boundingRect(
        cv2.resize((shape > 0.4).astype(np.uint8), (wide, high), interpolation=cv2.INTER_NEAREST)
    )
    far = 12 * unit
    if not w or not h:
        return np.full((high, wide), -far, np.float32)
    room = round(24 * unit)
    a, b, c, d = max(0, x - room), max(0, y - room), min(wide, x + w + room), min(high, y + h + room)
    whole = cv2.resize(shape, (wide, high), interpolation=cv2.INTER_CUBIC)[b:d, a:c]
    part = _moved(picture[b:d, a:c], whole, unit, (a == 0, b == 0, c == wide, d == high))
    made = np.full((high, wide), -far, np.float32)
    made[b:d, a:c] = np.clip(part, -far, far)
    return made


def _moved(picture, shape, unit, sides):
    """inside, of the part of the picture that holds it all. sides: which of the part's are the picture's own."""
    high, wide = shape.shape
    twice = 2
    soft = cv2.GaussianBlur(shape, (0, 0), SMOOTH * unit)
    soft = cv2.resize(soft, None, fx=twice, fy=twice, interpolation=cv2.INTER_CUBIC)
    # Where the thing goes on beyond the picture there is no edge.
    solid = cv2.copyMakeBorder(soft, 4, 4, 4, 4, cv2.BORDER_REPLICATE)
    solid = cv2.copyMakeBorder((solid > 0.5).astype(np.uint8), 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    found, _ = cv2.findContours(solid, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    colours = cv2.cvtColor(picture.astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    colours = cv2.copyMakeBorder(cv2.GaussianBlur(colours, (0, 0), 0.7 * unit), 8, 8, 8, 8, cv2.BORDER_REPLICATE)
    steps = np.arange(-REACH, REACH + 0.01, 0.5)
    lines = []
    for one in found:
        points = one[:, 0].astype(np.float64) - 6
        n = len(points)
        if n < 40:
            continue
        count = max(24, n // 3)
        s = np.arange(count) * n / count
        points = np.stack([np.interp(s, np.arange(n), _round(points[:, i], 4 * unit)) for i in (0, 1)], 1)
        way = np.roll(points, -2, 0) - np.roll(points, 2, 0)
        way /= np.linalg.norm(way, axis=1)[:, None] + 1e-9
        out = np.stack([way[:, 1], -way[:, 0]], 1)
        seen = lambda at: cv2.remap(
            soft,
            at[None, :, 0].astype(np.float32),
            at[None, :, 1].astype(np.float32),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )[0]
        out[seen(points + out * 6) > seen(points - out * 6)] *= -1

        def colour(far):
            at = ((points + out * far * unit * twice) / twice + 8 - 0.25).astype(np.float32)
            return cv2.remap(
                colours, at[None, :, 0], at[None, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            )[0]

        across = {far: colour(far) for far in np.arange(-REACH - 3, REACH + 3.01, 0.5)}
        change = np.stack(
            [
                2 * np.linalg.norm(across[o - 0.5] - across[o + 0.5], axis=1)
                + 0.35 * np.linalg.norm(sum(across[o - k] - across[o + k] for k in (1, 2, 3)) / 3, axis=1)
                for o in steps
            ],
            1,
        )
        cost = 0.035 * np.abs(steps) ** 1.5 - np.minimum(change, 40) / (12 + 0.5 * np.median(change.max(1)))
        edge = np.zeros(count, bool)
        for own, near in zip(
            sides,
            (
                points[:, 0] < 6,
                points[:, 1] < 6,
                points[:, 0] > wide * twice - 7,
                points[:, 1] > high * twice - 7,
            ),
        ):
            edge |= near & own
        cost[edge] = 0.3 * np.abs(steps)
        off = _round(steps[_best_way(cost)], 2.0)
        lines.append(points + out * (off * unit * twice)[:, None])
    drawn = np.zeros((high * twice, wide * twice), np.uint8)
    if lines:
        cv2.fillPoly(drawn, [np.round((p + 0.25) * 16).astype(np.int32) for p in lines], 1, shift=4)
    deep = cv2.distanceTransform(drawn, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - drawn, cv2.DIST_L2, 5)
    return cv2.resize(deep, (wide, high), interpolation=cv2.INTER_AREA) / twice


def _round(values, much):
    """Values along a closed line, smoothed."""
    n = len(values)
    return np.fft.irfft(np.fft.rfft(values) * np.exp(-0.5 * (2 * np.pi * np.fft.rfftfreq(n) * much) ** 2), n)


def _best_way(cost):
    """For every place of a closed line which step it takes, so that they cost least together and turn little."""
    count, many = cost.shape
    twice = np.vstack([cost, cost])
    total, came = twice[0].copy(), np.zeros((2 * count, many), np.int8)
    turn, far, every = 0.22, np.full(1, 1e9), np.arange(many)
    for k in range(1, 2 * count):
        three = np.stack([np.r_[far, total[:-1]] + turn, total, np.r_[total[1:], far] + turn])
        best = three.argmin(0)
        came[k] = best - 1
        total = three[best, every] + twice[k]
    at, way = int(total.argmin()), np.zeros(2 * count, int)
    for k in range(2 * count - 1, -1, -1):
        way[k] = at
        at += came[k, at]
    return np.r_[way[count : count + count // 2], way[count // 2 : count]]


def outlines(pictures, rough, held, ask, size, larger=None, person=True):
    """(outlines, 0 to 1, as large as larger gives them; {frame: where the model was in doubt}) of the lead and what they
    hold; None when the cutout model has no answer."""
    if (found := shapes(pictures, rough, held, ask, size, person)) is None:
        return None
    made, sure, known = found
    fine = larger or (lambda n: pictures[n])
    high, wide = pictures[0].shape[:2]

    def deep(n):
        one = fine(n)
        return cv2.resize(inside(one, made[n]) * 1280 / one.shape[1], (wide, high), interpolation=cv2.INTER_AREA)

    with ThreadPoolExecutor(4) as pool:
        far = list(pool.map(deep, range(len(pictures))))
        # The same edge in the frames around it, wherever they show the same thing there.
        far = silhouette._agreed(pictures, [(one + 12) / 24 for one in far], known)

        def soft(n):
            w, h = fine(n).shape[1::-1]
            one = cv2.resize(far[n], (w, h), interpolation=cv2.INTER_CUBIC) * 24 - 12
            return np.clip((one - BACK) / SOFT * max(1, w / 1280) + 0.5, 0, 1).astype(np.float32)

        return list(pool.map(soft, range(len(pictures)))), {n: doubtful(one, made[n]) for n, one in sure.items()}
