"""How one picture gives way to the next beyond a movement of the camera: it goes in pieces, bends, is peeled off, or a
thing in it becomes a thing in the next. Nothing here is a named effect; each is a few numbers, and they add up."""

import functools
import math

import cv2
import numpy as np

from .ways import Unclear, colour

PIECES = (
    "across",
    "down",
    "uneven",
    "x",
    "y",
    "apart",
    "fall",
    "turn",
    "tip_x",
    "tip_y",
    "size",
    "each",
    "order",
    "vary",
    "arrive",
)
BEND = ("wave", "waves", "twist", "bulge", "round", "back")
ORDERS = ("forward", "back", "middle", "edges", "random")


def _step(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _numbers(said, known, what, limits):
    if not isinstance(said, dict):
        raise Unclear(f"{what} is a set of numbers: {', '.join(known)}", "not_read")
    if unknown := sorted(set(said) - set(known)):
        raise Unclear(f"{what} does not know {', '.join(unknown)}. It takes: {', '.join(known)}", "not_known")
    made = {}
    for key, (usual, low, high) in limits.items():
        value = said.get(key, usual)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise Unclear(f"{what}.{key} is a number from {low:g} to {high:g}", "too_much")
        made[key] = value
    return made


class Pieces:
    """A picture divided, and the way each part of it goes."""

    def __init__(self, said, what):
        limits = {
            "across": (6, 1, 40), "down": (4, 1, 40), "uneven": (0, 0, 1), "x": (0, -4, 4), "y": (0, -4, 4), "apart": (0, -1, 6),
            "fall": (0, -4, 4), "turn": (0, -1080, 1080), "tip_x": (0, -180, 180), "tip_y": (0, -180, 180), "size": (1, 0, 6),
            "each": (0.4, 0, 0.9), "vary": (0, 0, 1),
        }  # fmt: skip
        n = _numbers(said, PIECES, what, limits)
        self.__dict__.update(n)
        self.across, self.down = round(self.across), round(self.down)
        self.order, self.arrive = said.get("order", "forward"), said.get("arrive", False)
        if self.order not in ORDERS:
            raise Unclear(f"{what}.order is one of {', '.join(ORDERS)}", "not_known")
        if not isinstance(self.arrive, bool):
            raise Unclear(f"{what}.arrive is true or false", "not_read")
        if self.across * self.down < 2:
            raise Unclear(f"{what}: one piece is no division; give across or down", "nothing_to_see")
        if not any((self.x, self.y, self.apart, self.fall, self.turn, self.tip_x, self.tip_y, self.size != 1)):
            raise Unclear(f"{what}: the pieces go nowhere. Give x, y, apart, fall, turn, tip_x, tip_y or size", "nothing_to_see")
        # Turned all the way round, the back of each is the next picture.
        self.over = max(abs(self.tip_x), abs(self.tip_y)) > 120

    @functools.lru_cache(maxsize=2)  # noqa: B019 - as long as its join
    def cut(self, W, H, angle):
        """(which piece every place belongs to, [(x, y, w, h)], [middle], [when it goes, 0 to 1], [its own chance])."""
        rng = np.random.default_rng(11)
        count = self.across * self.down
        gx, gy = np.meshgrid(
            (np.arange(self.across) + 0.5) / self.across * W, (np.arange(self.down) + 0.5) / self.down * H
        )
        seeds = np.stack([gx.ravel(), gy.ravel()], 1)
        if self.uneven:
            seeds += rng.uniform(-0.62, 0.62, seeds.shape) * self.uneven * [W / self.across, H / self.down]
            seeds = np.clip(seeds, 1, [W - 2, H - 2])
            field = np.full((H, W), 255, np.uint8)
            at = np.round(seeds).astype(int)
            field[at[:, 1], at[:, 0]] = 0
            _, near = cv2.distanceTransformWithLabels(field, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            which = np.zeros(near.max() + 1, np.int32)
            which[near[at[:, 1], at[:, 0]]] = np.arange(count)
            label = which[near]
        else:
            across = np.minimum((np.arange(W) * self.across) // W, self.across - 1)
            down = np.minimum((np.arange(H) * self.down) // H, self.down - 1)
            label = (down[:, None] * self.across + across[None]).astype(np.int32)
        ys, xs = np.mgrid[0:H, 0:W]
        flat, much = label.ravel(), np.maximum(1, np.bincount(label.ravel(), minlength=count))
        middle = np.stack([np.bincount(flat, v.ravel(), count) / much for v in (xs, ys)], 1)
        boxes = []
        for k in range(count):
            # Its own part only: looking through the whole picture for every piece would take longer than drawing it.
            r = (2.6 if self.uneven else 1.2) * np.array([W / self.across, H / self.down])
            a, b = (
                np.maximum(0, np.floor(middle[k] - r)).astype(int),
                np.minimum([W, H], np.ceil(middle[k] + r) + 1).astype(int),
            )
            x, y, w, h = cv2.boundingRect((label[a[1] : b[1], a[0] : b[0]] == k).astype(np.uint8))
            boxes.append((x + a[0], y + a[1], w, h))
        way = np.array([math.cos(math.radians(angle)) * W / H, math.sin(math.radians(angle))])
        off = (middle / [W, H] - 0.5) * [W / H, 1]
        when = {"forward": off @ way, "back": -off @ way, "middle": np.hypot(*off.T), "edges": -np.hypot(*off.T)}.get(
            self.order
        )
        if when is None:
            when = rng.random(count)
        when = (when - when.min()) / max(1e-6, np.ptp(when))
        return label, boxes, middle, when, rng.uniform(-1, 1, (count, 6))

    def lay(self, going, under, u, way, angle, back=None):
        """going divided over under, at u of 1 of the way."""
        H, W = going.shape[:2]
        label, boxes, middle, when, chance = self.cut(W, H, angle)
        # Each has the same time, some start later; what differs from piece to piece also differs in when.
        starts = np.clip(when + 0.35 * self.vary * chance[:, 5], 0, 1) * self.each
        own = np.clip((u - starts) / (1 - self.each), 0, 1)
        gone = np.array([way(v) for v in own])
        still = gone < 1e-4
        rest = still[label][..., None]
        made = np.where(rest, going, under).astype(np.float32)
        landed = gone > 0.999
        if self.over and back is not None and landed.any() and abs(max(self.tip_x, self.tip_y, key=abs)) == 180:
            made = np.where(landed[label][..., None], back, made)
        far = 1.4 * W
        for k in np.argsort(gone, kind="stable"):
            e = gone[k]
            if still[k] or landed[k]:
                continue
            x, y, w, h = boxes[k]
            if w < 2 or h < 2:
                continue
            c = chance[k] * self.vary
            cx, cy = middle[k]
            spin = math.radians(e * self.turn * (1 + c[0])) * (np.sign(chance[k][1]) or 1 if self.vary > 0.5 else 1)
            tx, ty = (math.radians(e * v * (1 + (0 if self.over else 0.6 * c[2]))) for v in (self.tip_x, self.tip_y))
            size = 1 + (self.size - 1) * e
            to = np.array([
                cx + e * self.x * W * (1 + 0.6 * c[3]) + e * self.apart * (cx - W / 2) * (1 + 0.6 * c[4]),
                cy + e * self.y * H * (1 + 0.6 * c[4]) + e * self.apart * (cy - H / 2) * (1 + 0.6 * c[3]) + e * e * self.fall * H * (1 + 0.5 * c[2]),
            ])  # fmt: skip
            if size < 0.01:
                continue
            turned = math.cos(tx) * math.cos(ty) < 0
            source = going
            if turned:
                if not self.over or back is None:
                    continue
                source = back
            R = (
                np.array([[1, 0, 0], [0, math.cos(tx), -math.sin(tx)], [0, math.sin(tx), math.cos(tx)]])
                @ np.array([[math.cos(ty), 0, math.sin(ty)], [0, 1, 0], [-math.sin(ty), 0, math.cos(ty)]])
                @ np.array([[math.cos(spin), -math.sin(spin), 0], [math.sin(spin), math.cos(spin), 0], [0, 0, 1]])
            )
            # The back of a piece shows the right way round once it has come over.
            flip = (
                np.diag([-1.0 if abs(ty) > math.pi / 2 else 1.0, -1.0 if abs(tx) > math.pi / 2 else 1.0, 1.0])
                if turned
                else np.eye(3)
            )
            lay = np.array([[far, 0, to[0]], [0, far, to[1]], [0, 0, 1.0]])
            P = lay @ (np.c_[R[:, 0] * size, R[:, 1] * size, [0, 0, far]] @ flip)
            P = P @ np.array([[1, 0, -cx], [0, 1, -cy], [0, 0, 1.0]])
            corners = P @ np.array([[x, x + w, x + w, x], [y, y, y + h, y + h], [1, 1, 1, 1.0]])
            if (corners[2] <= 1e-3).any():
                continue
            p = corners[:2] / corners[2]
            x0, y0 = np.maximum(0, np.floor(p.min(1)) - 1).astype(int)
            x1, y1 = np.minimum([W, H], np.ceil(p.max(1)) + 2).astype(int)
            if x1 - x0 < 1 or y1 - y0 < 1:
                continue
            X, Y, Q, S = max(0, x - 1), max(0, y - 1), min(W, x + w + 1), min(H, y + h + 1)
            M = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.0]]) @ P @ np.array([[1, 0, X], [0, 1, Y], [0, 0, 1.0]])
            room = (int(x1 - x0), int(y1 - y0))
            mask = cv2.copyMakeBorder((label[Y:S, X:Q] == k).astype(np.float32), 1, 1, 1, 1, cv2.BORDER_CONSTANT)
            cover = cv2.warpPerspective(
                mask, M @ np.array([[1, 0, -1], [0, 1, -1], [0, 0, 1.0]]), room, flags=cv2.INTER_LINEAR
            )[..., None]
            seen = cv2.warpPerspective(
                source[Y:S, X:Q], M, room, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            )
            # Turned from us it takes less light.
            light = 1 - 0.55 * (1 - abs(math.cos(tx) * math.cos(ty)))
            part = made[y0:y1, x0:x1]
            made[y0:y1, x0:x1] = part * (1 - cover) + seen * light * cover
        return made


class Bend:
    """A picture that is not flat for a moment."""

    def __init__(self, said, what):
        limits = {
            "wave": (0, 0, 1),
            "waves": (2, 0.25, 16),
            "twist": (0, -720, 720),
            "bulge": (0, -1, 1),
            "round": (0.16, 0.02, 2),
        }
        n = _numbers(said, BEND, what, limits)
        self.__dict__.update(n)
        self.back = None if said.get("back") is None else np.float32(colour(said["back"])[::-1]) ** 2.2
        self.moves = bool(self.wave or self.twist or self.bulge)

    def lay(self, pictures, much, at, angle):
        """pictures bent so far (0 flat, 1 all of it); at: how far the waves have run."""
        if not self.moves or much < 1e-3:
            return pictures
        H, W = pictures[0].shape[:2]
        # Bends are wide and even: a quarter of the size is as good, and much quicker.
        h, w = max(2, H // 4), max(2, W // 4)
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        x, y = (x + 0.5) / w * W / H - W / H / 2, (y + 0.5) / h - 0.5
        r = np.hypot(x, y)
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        fx, fy = x, y
        if self.twist:
            a = np.radians(self.twist) * much * np.clip(1 - r / (0.5 * math.hypot(W / H, 1)), 0, 1) ** 2
            fx, fy = np.cos(a) * fx - np.sin(a) * fy, np.sin(a) * fx + np.cos(a) * fy
        if self.bulge:
            k = 1 - self.bulge * much * 0.75 * np.exp(-((r / 0.45) ** 2))
            fx, fy = fx * k, fy * k
        if self.wave:
            along = fx * c + fy * s
            push = 0.16 * self.wave * much * np.sin(2 * math.pi * (self.waves * along - at))
            fx, fy = fx - s * push + 0.35 * c * push, fy + c * push + 0.35 * s * push
        to = [
            cv2.resize(m.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
            for m in ((fx + W / H / 2) * H - 0.5, (fy + 0.5) * H - 0.5)
        ]
        return [
            None if p is None else cv2.remap(p, *to, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
            for p in pictures
        ]

    def peel(self, first, second, e, angle):
        """The first picture taken off the second like a sheet, towards angle; round: how wide it rolls, in heights."""
        H, W = first.shape[:2]
        r = self.round * H
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        along = (x - W / 2) * c + (y - H / 2) * s
        reach = (abs(c) * W + abs(s) * H) / 2
        # The line it lifts from, going from one side to where nothing of the sheet is left.
        line = -reach - 0.02 * H + e * (2 * reach + math.pi * r + 0.04 * H)
        ahead = line - along
        # Every place may see the sheet twice: where it still lies or begins to rise, and where it has come over.
        lean = np.clip(ahead / r, 0, 1)
        rise = np.arcsin(lean)
        lying, over = (
            np.where(ahead <= 0, along, line - r * rise),
            np.where(ahead <= 0, line - r * math.pi + ahead, line - r * (math.pi - rise)),
        )

        def seen(at):
            there = np.clip(reach + 1 - np.abs(at), 0, 1) * (ahead < r)
            move = at - along
            px, py = x + move * c, y + move * s
            there = there * np.clip(np.minimum(px + 1, W - px), 0, 1) * np.clip(np.minimum(py + 1, H - py), 0, 1)
            return cv2.remap(
                first, px.astype(np.float32), py.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            ), there[..., None]

        # Just past the roll the next picture lies in its shadow, and so does the sheet under its own turned part.
        shade = np.where(ahead >= r, 1 - 0.55 * np.exp(-(ahead - r) / (0.6 * r + 1)), 1.0)[..., None]
        made = second * shade
        if e <= 0:
            return first
        front, there = seen(lying)
        light = (0.45 + 0.55 * np.cos(rise))[..., None]
        made = made * (1 - there) + front * light * there
        turned, there = seen(over)
        paper = np.float32([0.62, 0.66, 0.68]) if self.back is None else self.back
        turned = turned * 0.22 + paper * 0.78 if self.back is None else turned * 0.08 + paper * 0.92
        light = (0.72 + 0.28 * np.sin(np.clip(ahead / r, 0, 1) * math.pi / 2))[..., None]
        # What has come over throws a shadow on what still lies before it.
        lead = 2 * line + reach - math.pi * r
        beside = np.where((along > lead) & (ahead < 0), np.exp(-np.clip(along - lead, 0, None) / (0.45 * r + 1)), 0)[
            ..., None
        ]
        beside = beside * float(lead > -reach)
        return made * (1 - 0.4 * beside) * (1 - there) + turned * light * there


def _filled(picture, weight):
    """A picture that goes on, softly, where weight says there is none of it."""
    H, W = weight.shape[:2]
    w = np.clip(weight, 0, 1).astype(np.float32)
    small = lambda p: cv2.resize(p, (W // 8, H // 8), interpolation=cv2.INTER_AREA)  # noqa: E731
    a, b = small(picture * w[..., None]), small(w)
    total, much = np.zeros_like(a), np.zeros_like(b)
    for s, share in ((2, 1.0), (6, 0.05), (20, 2e-3), (70, 1e-4)):
        total += share * cv2.GaussianBlur(a, (0, 0), s * H / 1080 + 0.5)
        much += share * cv2.GaussianBlur(b, (0, 0), s * H / 1080 + 0.5)
    far = cv2.resize(total / np.maximum(much, 1e-6)[..., None], (W, H), interpolation=cv2.INTER_LINEAR)
    return picture * w[..., None] + far * (1 - w[..., None])


def _sides(shape):
    """Of an outline: its top and bottom, and for every row of the picture how far it reaches to either side."""
    H, W = shape.shape
    there = shape > 0.5
    rows = np.flatnonzero(there.sum(1) > max(1, W // 400))
    if len(rows) < 3:
        return None
    left, right = there[rows].argmax(1).astype(float), W - 1 - there[rows][:, ::-1].argmax(1).astype(float)
    every = np.arange(H)
    # A finger or a strap must not pull a whole row with it.
    even = lambda v: cv2.GaussianBlur(
        np.interp(every, rows, v)[:, None].astype(np.float32), (0, 0), sigmaX=0.1, sigmaY=H / 70
    )[:, 0]  # noqa: E731
    return float(rows[0]), float(rows[-1]), even(left), even(right)


def _fitted(picture, own, shape):
    """What is within one outline, laid into another: row for row, from side to side."""
    H, W = picture.shape[:2]
    if own is None or shape is None:
        return picture
    (top, end, left, right), (t2, e2, l2, r2) = own, shape
    y = np.arange(H, dtype=np.float32)
    row = np.clip(top + (y - t2) / max(1.0, e2 - t2) * (end - top), top, end)
    a, b = np.interp(row, np.arange(H), left), np.interp(row, np.arange(H), right)
    share = (np.arange(W, dtype=np.float32)[None] - l2[:, None]) / np.maximum(1.0, r2 - l2)[:, None]
    x = a[:, None] + np.clip(share, 0, 1) * (b - a)[:, None]
    return cv2.remap(
        picture,
        x.astype(np.float32),
        np.repeat(row[:, None], W, 1).astype(np.float32),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def become(first, one, second, two, u, soft, signed):
    """One thing turns into another: both already stand in the same place at the same size. one, two: their outlines."""
    H = first.shape[0]
    e, k = float(_step((u - 0.12) / 0.76)), float(_step((u - 0.34) / 0.32))
    edge = max(1.5, H / 540)
    shape = np.clip(((1 - e) * signed(one) + e * signed(two)) / edge + 0.5, 0, 1)
    wanted = _sides(shape)
    thing = 0
    # Only its own colours: what lay beside it does not come into it.
    for picture, outline, much in ((first, one, 1 - k), (second, two, k)):
        if much > 0:
            thing = thing + _fitted(_filled(picture, outline), _sides(outline), wanted) * much
    shape = shape[..., None]
    # What lies round it changes while everything moves fastest, so that no two places are seen through each other for long.
    b = float(_step((u - 0.5) / (0.06 + 0.6 * soft) + 0.5))
    round_ = 0
    for picture, outline, much in ((first, one, 1 - b), (second, two, b)):
        if much > 0:
            round_ = round_ + _filled(picture, 1 - outline) * much
    made = thing * shape + round_ * (1 - shape)
    into, out = float(_step(u / 0.16)), float(_step((u - 0.84) / 0.16))
    made = first * (1 - into) + made * into
    return made * (1 - out) + second * out
