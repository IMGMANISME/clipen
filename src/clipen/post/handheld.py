"""How the hand that held the camera moved, and what is left of it when it is calmed.

Every picture is laid on the one before it. What is told is what is seen in the middle of the picture: how far everything went
across and down (in shares of the width), how much larger it became and how far it turned. Nothing is told from one flat thing in
the picture: with depth in it, laying every picture on the same wall made a camera that stood still seem to come and go, and
steadying then put that breathing into the film."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

VERSION = 1
WIDTH = 640
_LK = {"winSize": (21, 21), "maxLevel": 4}
# A hand that only wanders this far stands: across and down in shares of the width, size as its logarithm, the turn in radians.
STANDS = (0.03, 0.03, 0.03, math.radians(3))
# One that goes somewhere is seen to: it ends about as far from where it began as it went altogether.
WANDERS, STRAYS = 0.55, (0.07, 0.07, 0.05, math.radians(5))
# The picture is looked at in so many parts, down and across, each worth the same however much is to be seen in it. Those along the
# edge tell of the place rather than of who stands in the middle of it.
DOWN, ACROSS, EACH = 9, 8, 6
EDGE = np.array([[y in (0, DOWN - 1) or x in (0, ACROSS - 1) for x in range(ACROSS)] for y in range(DOWN)])
# Of the parts along the edge, the share that has to go one way for it to be the camera's: below the first it is not known at all,
# from the second on it is.
UNSURE, SURE = 0.45, 0.6
# So many pictures apart, whoever sways before the place has gone somewhere else than the place.
AFAR = 8
# What moves by less than this over the whole shot, in pixels, does not move; a hand never holds that still.
STILL = 0.2
# What comes and goes within so many seconds is trembling; what lasts longer is where the camera goes.
PASSES = 0.35
# Trembling that reaches less far than this, in shares of the width, is not seen. Of what there is along the edge at most so much may be left, at least so
# much of the edge has to have trembled together, and no more of it may come out worse, for the picture to be better for it.
SEEN, LEFT, TOGETHER, WORSE = 0.003, 0.6, 0.4, 0.12


def _points(grey):
    """(places to hold on to, the part of the picture each lies in): where there is something, not where there is only grain."""
    h, w = grey.shape
    soft = cv2.GaussianBlur(grey, (0, 0), 1.2)
    much = cv2.cornerMinEigenVal(soft, 7, 3)
    grain = float(np.median(np.abs(grey.astype(np.float32) - soft))) * 1.48
    least = max(2e-6, (max(grain, 0.8) / 255) ** 2 * 0.02)
    found, parts = [], []
    for y in range(DOWN):
        for x in range(ACROSS):
            a, b, c, d = y * h // DOWN, (y + 1) * h // DOWN, x * w // ACROSS, (x + 1) * w // ACROSS
            some = cv2.goodFeaturesToTrack(soft[a:b, c:d], EACH, 0.05, 6, blockSize=7)
            if some is None:
                continue
            some = some.reshape(-1, 2) + [c, a]
            at = some.round().astype(int)
            some = some[much[np.minimum(at[:, 1], h - 1), np.minimum(at[:, 0], w - 1)] > least]
            found.append(some)
            parts += [(y, x)] * len(some)
    return (np.concatenate(found).astype(np.float32) if found else np.zeros((0, 2), np.float32)), np.array(
        parts, int
    ).reshape(-1, 2)


def _parts_that(agree, parts):
    """The parts of the picture in which most places do."""
    of, all_ = np.zeros((DOWN, ACROSS)), np.zeros((DOWN, ACROSS))
    np.add.at(all_, (parts[:, 0], parts[:, 1]), 1)
    np.add.at(of, (parts[agree, 0], parts[agree, 1]), 1)
    return (of >= 2) & (of > 0.5 * all_)


def _step(a, b):
    """(across, down, size, turn, share of the picture's edge that goes that way)"""
    h, w = a.shape
    begin, parts = _points(a)
    if len(begin) < 12:
        return None
    there, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, begin.reshape(-1, 1, 2), None, **_LK)
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(b, a, there, None, **_LK)
    good = (ok.ravel() & ok2.ravel()).astype(bool) & (np.abs(back.reshape(-1, 2) - begin).max(1) < 0.5)
    begin, there, parts = begin[good], there.reshape(-1, 2)[good], parts[good]
    if len(begin) < 12:
        return None
    left, best = np.arange(len(begin)), None
    # Whoever fills the picture moves as one too, and has more to hold on to than the sky behind them: more than one movement is
    # looked for, and the one that is seen along the edge is the camera's.
    along = np.flatnonzero(EDGE[parts[:, 0], parts[:, 1]])
    for n in range(4):
        # Along the edge by itself first: somebody who goes nearly as the place does would be taken together with it.
        some = along if n == 0 else left
        if len(some) < 12:
            continue
        part, agree = cv2.estimateAffinePartial2D(
            begin[some],
            there[some],
            method=cv2.RANSAC,
            ransacReprojThreshold=0.5 if n == 0 else 0.7,
            maxIters=2000,
            confidence=0.999,
        )
        if part is None:
            continue
        near = np.linalg.norm(begin @ part[:, :2].T + part[:, 2] - there, axis=1) < 0.7
        cells = _parts_that(near, parts)
        score = (float((cells & EDGE).sum()) / EDGE.sum(), float(cells.sum()))
        if best is None or score[0] > best[0][0] + 0.05:
            best = score, part, np.flatnonzero(near)
        if n:
            left = left[~agree.ravel().astype(bool)]
    if best is None:
        return None
    (share, _), part, agree = best
    # Somebody who moves slowly in the middle goes nearly the same way: what stands along the edge says it alone where it can.
    edge = agree[EDGE[parts[agree, 0], parts[agree, 1]]]
    if len(edge) >= 12 and len({tuple(p) for p in parts[edge]}) >= 5:
        for close in (0.45, 0.25):
            part = _laid(begin[edge], there[edge])
            near = edge[np.linalg.norm(begin[edge] @ part[:, :2].T + part[:, 2] - there[edge], axis=1) < close]
            if len(near) < 12 or len({tuple(p) for p in parts[near]}) < 5:
                break
            edge = near
        part = _laid(begin[edge], there[edge])
    return _row(part, w, h, share), (begin, there, parts, agree)


def _row(part, w, h, share):
    x, y = part @ [w / 2, h / 2, 1.0] - [w / 2, h / 2]
    size, turn = math.log(max(1e-6, math.hypot(part[0, 0], part[1, 0]))), math.atan2(part[1, 0], part[0, 0])
    return [x / w, y / w, size, turn, share]


def _with_the_place(found, small, w, h):
    """The rows, told only from the parts of the picture that go along with the place over many pictures: somebody who sways slowly
    goes with it from one picture to the next, and is well away from it after some."""
    rows = [one and one[0] for one in found]
    for at in range(0, len(found), AFAR):
        end = min(len(found), at + AFAR)
        far = _step(small[max(0, end - AFAR)], small[end])
        if far is None or far[0][4] < UNSURE:
            continue
        place = _parts_that(far[1][3], far[1][2]) & EDGE
        for n in range(at, end):
            if found[n] is None:
                continue
            row, (a, b, parts, _) = found[n]
            here = np.flatnonzero(place[parts[:, 0], parts[:, 1]])
            if len(here) < 12 or len({tuple(p) for p in parts[here]}) < 5:
                continue
            rows[n] = _row(_closely(a[here], b[here]), w, h, min(row[4], far[0][4]))
    return rows


def _closely(a, b):
    """The shift, turn and size that lay most of the places a on b."""
    keep = np.ones(len(a), bool)
    for _ in range(4):
        part = _laid(a[keep], b[keep])
        off = np.linalg.norm(a @ part[:, :2].T + part[:, 2] - b, axis=1)
        new = off < max(0.15, 2.5 * float(np.median(off)))
        if new.sum() < 12 or (new == keep).all():
            break
        keep = new
    return part


def _laid(a, b):
    """The shift, turn and size that lay the places a on b best."""
    ma, mb = a.mean(0), b.mean(0)
    p, q = (a - ma).astype(float), (b - mb).astype(float)
    much = max(1e-9, float((p * p).sum()))
    c, d = float((p * q).sum()) / much, float((p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]).sum()) / much
    m = np.array([[c, -d], [d, c]])
    return np.hstack([m, (mb - m @ ma)[:, None]])


def _looks(small):
    """(the numbers of seven places in the shot, how it looks there: a few pictures laid together, so that the grain is gone)"""
    n, some = len(small), max(1, min(6, len(small) // 8))
    begins = np.linspace(0, n - some, 7).round().astype(int)
    return begins + some // 2, [
        np.mean([cv2.GaussianBlur(p.astype(np.float32), (0, 0), 1.6) for p in small[a : a + some]], axis=0)
        for a in begins
    ]


def _shifts(looks):
    """For each part along the edge where a shift can be told at all: ((down, across), which way it can be told, how far it went that
    way in each look against the middle one, in pixels, how finely that is known, how much else it looks for its grain). A plain sky only tells of one way."""
    h, w = looks[0].shape
    first = looks[3]
    cells = [
        (
            cell,
            np.s_[cell[0] * h // DOWN : (cell[0] + 1) * h // DOWN, cell[1] * w // ACROSS : (cell[1] + 1) * w // ACROSS],
        )
        for cell in zip(*np.nonzero(EDGE))
    ]
    # What differs where the least moves is the grain.
    differs = np.abs(looks[3] - looks[2])
    grain = float(np.percentile([np.median(differs[at]) for _, at in cells], 10)) * 1.48 + 0.05
    slopes = cv2.Sobel(first, cv2.CV_32F, 1, 0, scale=0.125), cv2.Sobel(first, cv2.CV_32F, 0, 1, scale=0.125)
    for cell, at in cells:
        gx, gy = (g[at].ravel() for g in slopes)
        much, ways = np.linalg.eigh(np.array([[gx @ gx, gx @ gy], [gx @ gy, gy @ gy]], float))
        fine = 5 * grain / np.sqrt(np.maximum(1e-9, much))
        lines = [one[at].ravel() - first[at].ravel() for one in looks]
        for k in (0, 1):
            along = gx * ways[0, k] + gy * ways[1, k]
            yield (
                cell,
                ways[:, k],
                np.array([-(along @ one) / max(1e-9, much[k]) for one in lines]),
                fine[k],
                max(float(np.sqrt(np.mean(one**2))) for one in lines) / grain,
            )


def _stands(looks):
    """Whether the camera stood on something: parts along the edge that show the very same place all through the shot. What moves
    is then what is before it, however much of the picture it fills."""
    parts = {}
    for cell, _, went, fine, _ in _shifts(looks):
        # How well a shift can be told here at all, in pixels; what the grain leaves is alike over a few of them.
        parts.setdefault(cell, []).append(None if fine > STILL / 2 else np.abs(went).max() < STILL)
    known = [all(both) for both in parts.values() if None not in both]
    return sum(known) >= 3 and sum(known) >= 0.3 * len(known)


def _gainsaid(rows, at, looks):
    """Whether something plain along the edge, which gives nothing to hold on to, stays while the picture is said to move: then it was
    somebody before it who moved."""
    h, w = looks[0].shape
    way = np.vstack([np.zeros(4), np.cumsum(rows[:, :4], 0)])
    way = way[np.minimum(at, len(way) - 1)] - way[min(at[3], len(way) - 1)]
    against, told = set(), set()
    for (y, x), line, went, fine, other in _shifts(looks):
        if fine > 1:
            continue
        cx, cy = (x + 0.5) * w / ACROSS - w / 2, (y + 0.5) * h / DOWN - h / 2
        should = (
            np.stack(
                [way[:, 0] * w + way[:, 2] * cx - way[:, 3] * cy, way[:, 1] * w + way[:, 3] * cx + way[:, 2] * cy], 1
            )
            @ line
        )
        if np.abs(should).max() < 2:
            continue
        told.add((y, x))
        # Whatever stays looks the same all through; how far something with more to it went cannot be told this way.
        if other < 4 and np.abs(went).max() < 0.25 * np.abs(should).max():
            against.add((y, x))
    return len(against) >= 4 and len(against) >= 0.2 * len(told)


def _small(pictures):
    small = []
    for p in pictures:
        grey = cv2.cvtColor(p, cv2.COLOR_BGR2GRAY) if p.ndim == 3 else p
        if grey.shape[1] > WIDTH:
            grey = cv2.resize(
                grey, (WIDTH, max(2, round(grey.shape[0] * WIDTH / grey.shape[1]))), interpolation=cv2.INTER_AREA
            )
        small.append(grey)
    return small


def steps(pictures):
    """[(across, down, size, turn, share)] from each picture to the next; share: how much of the picture's edge goes that way."""
    small = _small(pictures)
    seen_at, looks = _looks(small) if len(small) >= 8 else ((), None)
    if looks and _stands(looks):
        return [[0.0, 0.0, 0.0, 0.0, 1.0] for _ in small[1:]]
    found = [_step(a, b) for a, b in zip(small, small[1:])]
    h, w = small[0].shape
    rows = _with_the_place(found, small, w, h)
    known = [r for r in rows if r and r[4] >= UNSURE]
    if not known:
        return [[0.0, 0.0, 0.0, 0.0, 0.0] for _ in rows]
    # A picture nothing can be told of moves as those around it do.
    at = [n for n, r in enumerate(rows) if r and r[4] >= UNSURE]
    whole = np.array(
        [
            [np.interp(n, at, [rows[k][c] for k in at]) for c in range(4)] + [rows[n][4] if rows[n] else 0.0]
            for n in range(len(rows))
        ]
    )
    # One step that has nothing to do with those around it is somebody passing, not the hand.
    pad = np.pad(whole[:, :4], ((3, 3), (0, 0)), mode="edge")
    near = np.stack([pad[k : k + len(whole)] for k in range(7)])
    middle = np.median(near, axis=0)
    usual = np.median(np.abs(near - middle), axis=0)
    off = np.abs(whole[:, :4] - middle) > np.maximum(8 * usual, 0.02)
    whole[:, :4] = np.where(off, middle, whole[:, :4])
    if looks and _gainsaid(whole, seen_at, looks):
        whole[:, 4] = 0
    return whole.round(7).tolist()


def _passing(rows, wide):
    """What of values over time comes and goes: they without the line that lies through those around them. Unknown ones are nan."""
    n, there = np.arange(len(rows)), ~np.isnan(rows)
    far = (n[None] - n[:, None]).astype(float)
    w = np.exp(-0.5 * (far / wide) ** 2)
    known, value = there.reshape(len(rows), -1).astype(float), np.where(there, rows, 0).reshape(len(rows), -1)
    s0, s1, s2, b0, b1 = w @ known, (w * far) @ known, (w * far * far) @ known, w @ value, (w * far) @ value
    much = s0 * s2 - s1 * s1
    line = np.where(much > 1e-6, (b0 * s2 - b1 * s1) / np.maximum(much, 1e-6), np.nan)
    return rows - line.reshape(rows.shape)


def _went(a, b):
    """How far each part of the picture went from one to the next, in pixels; nan where nothing says it."""
    out = np.full((DOWN, ACROSS, 2), np.nan)
    begin, parts = _points(a)
    if len(begin):
        there, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, begin.reshape(-1, 1, 2), None, **_LK)
        back, ok2, _ = cv2.calcOpticalFlowPyrLK(b, a, there, None, **_LK)
        good = (ok.ravel() & ok2.ravel()).astype(bool) & (np.abs(back.reshape(-1, 2) - begin).max(1) < 0.5)
        far, parts = (there.reshape(-1, 2) - begin)[good], parts[good]
        for y, x in {tuple(p) for p in parts}:
            here = far[(parts == (y, x)).all(1)]
            if len(here) >= 2:
                out[y, x] = np.median(here, axis=0)
    return out


def _unrest(small, way):
    """How much each part of the picture differs from how it looked a moment before and after, once every picture is moved back by
    its row of way: seen in the pictures themselves, so also where there is nothing to hold on to."""
    h, w = small[0].shape
    laid = []
    for one, (x, y, s, a) in zip(small, -way):
        c, d = math.cos(a) * math.exp(s), math.sin(a) * math.exp(s)
        m = np.array([[c, -d, w / 2 - c * w / 2 + d * h / 2 + x * w], [d, c, h / 2 - d * w / 2 - c * h / 2 + y * w]])
        laid.append(cv2.warpAffine(one, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
    laid = np.stack(laid).astype(np.float32)
    off = np.abs(laid[2:-2] - (laid[:-4] + laid[4:]) / 2).mean(0)
    # What comes in at the very edge was not there to compare with.
    y, x = max(1, h // 25), max(1, w // 25)
    return cv2.resize(off[y:-y, x:-x], (ACROSS, DOWN), interpolation=cv2.INTER_AREA)


def trembling(pictures, rate):
    """The hand of somebody who goes along with what they film. Near things pass quicker than far ones then, and no one movement
    lays a picture on the next (sure() is 0). Where each part of it goes by that, it goes evenly; what comes and goes in all of
    them at once is the hand. {"steps": as steps() has them, of nothing but that, "left": how much of it is still seen along the
    edge when it is taken out by 0, a quarter ... all, "why": None, or why it is not to be used: "still", "mixed"}"""
    small = _small(pictures)
    none = lambda why: {"steps": [[0.0] * 4 + [0.0]] * (len(small) - 1), "left": [1.0] * 5, "why": why}
    if len(small) < 12:
        return none("mixed")
    h, w = small[0].shape
    with ThreadPoolExecutor(3) as pool:
        went = np.stack(list(pool.map(_went, small, small[1:])))
    wide = PASSES * float(rate)
    went = _passing(went, wide).reshape(len(went), -1, 2)
    there = ~np.isnan(went[..., 0])
    went, often = np.where(there[..., None], went, 0), there.mean(0) > 0.5
    if (often & EDGE.ravel()).sum() < TOGETHER * EDGE.sum():
        return none("mixed")
    y, x = np.divmod(np.arange(DOWN * ACROSS), ACROSS)
    x, y, one, no = (x + 0.5) * w / ACROSS - w / 2, (y + 0.5) * h / DOWN - h / 2, np.ones(len(x)), np.zeros(len(x))
    # Across, down, size, turn of the whole picture, as each part of it goes along.
    goes = np.stack([np.stack([one, no, x, -y], 1), np.stack([no, one, y, x], 1)], 1) * [w, w, 1, 1]
    count, trust = np.maximum(1, there.sum(0)), often.astype(float)
    much = lambda v: np.sqrt((v**2).sum(-1).sum(0) / count)
    hand = np.zeros((len(went), 4))
    for _ in range(12):
        # Whoever walks there moves by themselves as well: a part that keeps going its own way has less and less to say.
        for n in range(len(went)):
            weight = trust * there[n]
            if (weight > 0).sum() < 6:
                continue
            for _ in range(3):
                a = np.einsum("i,ikb,ikc->bc", weight, goes, goes) + np.eye(4) * 1e-6
                hand[n] = np.linalg.solve(a, np.einsum("i,ikb,ik->b", weight, goes, went[n]))
                off = np.linalg.norm(went[n] - goes @ hand[n], axis=1)
                usual = max(0.15, 1.5 * float(np.median(off[weight > 0])))
                weight = trust * there[n] / np.maximum(1, off / usual)
        off = much(went - np.einsum("ikb,nb->nik", goes, hand))
        trust = often / np.maximum(1, off / max(0.1, float(np.median(off[often])))) ** 2
    along = often & EDGE.ravel()
    before, total = much(went), lambda v: float(np.sqrt((v[along] ** 2).mean()))
    left = [much(went - np.einsum("ikb,nb->nik", goes, hand) * k) for k in (0, 0.25, 0.5, 0.75, 1)]
    told = {
        "steps": np.hstack([hand, np.ones((len(hand), 1))]).round(7).tolist(),
        "left": [round(total(v) / max(1e-9, total(before)), 3) for v in left],
        "why": None,
    }
    way = np.vstack([np.zeros(4), np.cumsum(hand, 0)])
    way -= way.mean(0)
    if float(np.ptp(way[:, :2], axis=0).max()) < SEEN:
        return {**told, "why": "still"}
    looks = [
        cv2.GaussianBlur(cv2.resize(p, (320, round(320 * h / w)), interpolation=cv2.INTER_AREA), (0, 0), 1)
        for p in small
    ]
    was, now = _unrest(looks, way * 0), _unrest(looks, way)
    worse = float((now > 1.25 * was + 0.15)[EDGE].mean())
    together = float((left[-1] < 0.6 * before)[along].sum() / EDGE.sum())
    if told["left"][-1] > LEFT or together < TOGETHER or worse > WORSE:
        return {**told, "why": "mixed", "seen": [round(together, 3), round(worse, 3)]}
    return {**told, "seen": [round(together, 3), round(worse, 3)]}


def places(rows, still, high):
    """Where the picture's places are in every picture, against the one numbered still, as matrices in shares of the picture.
    high: its height against its width."""
    size, ways = np.diag([1.0, high, 1.0]), [np.eye(3)]
    for x, y, s, a, *_ in rows:
        c, d = math.cos(a) * math.exp(s), math.sin(a) * math.exp(s)
        mx, my = 0.5, high / 2
        ways.append(
            np.array([[c, -d, mx - c * mx + d * my + x], [d, c, my - d * mx - c * my + y], [0, 0, 1.0]]) @ ways[-1]
        )
    back = np.linalg.inv(ways[still])
    return [np.linalg.inv(size) @ w @ back @ size for w in ways]


def sure(share):
    """How far a movement so much of the picture agrees on is to be followed, 0 to 1."""
    return min(1.0, max(0.0, (share - UNSURE) / (SURE - UNSURE)))


def _slow(rows, wide):
    """Every row on the line that fits those around it, nearer ones more: it goes on at the ends as it goes in the middle."""
    n = np.arange(len(rows), dtype=float)
    out = np.empty_like(rows)
    for k in range(len(rows)):
        x = (n - k) / wide
        w = np.exp(-0.25 * x * x)
        out[k] = np.linalg.lstsq(np.stack([np.ones_like(x), x], 1) * w[:, None], rows * w[:, None], rcond=None)[0][0]
    return out


def calmed(rows, rate, pace=1.0):
    """The way of a hand that is calm, for the way it took: rows of (across, down, size, turn), so many a second of the film.
    One that stands is quite still. One that goes somewhere goes there evenly. pace: how fast the footage plays; what trembles
    in slow motion comes and goes slowly, and is trembling all the same."""
    rows = np.asarray(rows, float)
    if len(rows) < 4:
        return np.repeat(rows.mean(0, keepdims=True), len(rows), 0)
    wide = max(3.0, min(0.7 * rate / max(0.2, min(2.0, pace)), 0.45 * len(rows)))
    slow = _slow(rows, wide)
    out = slow.copy()
    middle = (rows.max(0) + rows.min(0)) / 2

    def stands(columns):
        for c in columns:
            reach, gone = float(np.ptp(slow[:, c])), abs(float(slow[-1, c] - slow[0, c]))
            went = float(np.abs(np.diff(slow[:, c])).sum())
            if reach > STANDS[c] and not (reach < STRAYS[c] and gone < WANDERS * went):
                return False
        return True

    for columns in ((0, 1), (2,), (3,)):
        if stands(columns):
            out[:, columns] = middle[list(columns)]
    return out
