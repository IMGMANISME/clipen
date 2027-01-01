"""Where a place in the picture goes while the camera or the thing itself moves, worked out on this computer.

The AI says what to hold on to in one frame of a shot (a surface, a line, a point, a thing, or the whole scene);
this says how that frame's picture has to be moved, turned and slanted to lie on it in every other frame. Text drawn
over the one frame then sticks to the wall, the table or the horizon without anyone reading coordinates off a
thumbnail, which is what made it slide. What stands or passes in front of a surface shows as a difference from the
surface as it was, so text on it can go behind.

Every frame is matched against the one frame itself rather than against the frame before, so errors do not add up.
"""

from __future__ import annotations

import math

KINDS = ("surface", "line", "point", "thing", "scene")
# Frames are matched at this width: enough for a tenth of a pixel of a 1080p film, and a few ms a frame.
WORK_WIDTH = 960
# How many frames in a row a place may be out of sight before it counts as lost.
MOST_UNSEEN = 45
_LK = {"winSize": (21, 21), "maxLevel": 4}


class Lost(ValueError):
    """The place asked for holds nothing that can be followed; the message says what to choose instead."""


def _area(points, width, height):
    """The marked area in pixels: a polygon as given, or the box two points span."""
    import numpy as np

    marked = np.array([[x * width, y * height] for x, y in points], np.float32)
    if len(marked) == 2:
        (x0, y0), (x1, y1) = marked
        marked = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)
    return marked


def _mask(shape, area):
    import cv2
    import numpy as np

    mask = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.round(area).astype(np.int32)], 255)
    return mask


def _fit(kind, before, after):
    """The movement from before to after most points agree on, and which do."""
    import cv2
    import numpy as np

    if kind == "surface" or kind == "scene":
        if len(before) < 8:
            return None, None
        matrix, agree = cv2.findHomography(before, after, cv2.USAC_MAGSAC, 1.5, maxIters=3000, confidence=0.999)
    else:
        if len(before) < 3:
            return None, None
        part, agree = cv2.estimateAffinePartial2D(before, after, method=cv2.RANSAC, ransacReprojThreshold=1.5)
        matrix = None if part is None else np.vstack([part, [0, 0, 1]])
    return matrix, None if agree is None else agree.ravel().astype(bool)


def _moved(matrix, points):
    import cv2
    import numpy as np

    return cv2.perspectiveTransform(np.asarray(points, np.float32).reshape(-1, 1, 2), matrix).reshape(-1, 2)


def _sane(matrix, area, shape):
    """Whether the marked area still looks like itself: not turned inside out, blown up or thrown far away."""
    import cv2
    import numpy as np

    if matrix is None or not np.isfinite(matrix).all():
        return False
    corners = _moved(matrix, area)
    was = cv2.contourArea(np.asarray(area, np.float32), oriented=True)
    now = cv2.contourArea(corners, oriented=True)
    if was * now <= 0 or not 1 / 9 < now / was < 9:
        return False
    height, width = shape[:2]
    return bool((np.abs(corners) < 4 * max(width, height)).all())


def _settled(guess, before, after, area):
    """The guess corrected by what the points say, as far as they say it: points all in one corner, because something
    covers the rest, move the surface but may not tilt it."""
    import cv2
    import numpy as np

    x0, y0 = area.min(0)
    x1, y1 = area.max(0)
    middle, half = np.array([(x0 + x1) / 2, (y0 + y1) / 2]), np.array([(x1 - x0) / 2, (y1 - y0) / 2])
    left = after - _moved(guess, before)

    def terms(points):
        x, y = ((points - middle) / half).T
        one, no = np.ones_like(x), np.zeros_like(x)
        # Moved, turned and stretched, and tilted away: a small change of a flat surface's picture.
        across = np.stack([one, x, y, no, no, no, x * x, x * y], 1)
        down = np.stack([no, no, no, one, x, y, x * y, y * y], 1)
        return across, down

    across, down = terms(before)
    system = np.vstack([across, down])
    # About six points' worth of believing the guess for each way of tilting, one for turning, none for moving.
    trust = np.sqrt(np.array([0, 1, 1, 0, 1, 1, 6, 6], np.float64))
    solved = np.linalg.lstsq(
        np.vstack([system, np.diag(trust)]), np.concatenate([left[:, 0], left[:, 1], np.zeros(8)]), rcond=None
    )[0]
    corners = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)
    across, down = terms(corners)
    placed = _moved(guess, corners) + np.stack([across @ solved, down @ solved], 1)
    return cv2.getPerspectiveTransform(corners, placed.astype(np.float32))


class _Matcher:
    """Finds the reference frame's points in another frame, starting from where they were thought to be."""

    def __init__(self, reference, mask, kind, area=None):
        import cv2
        import numpy as np

        self.reference, self.kind, self.area = reference, kind, area
        most = 60 if kind == "point" else 500
        found = cv2.goodFeaturesToTrack(reference, most, 0.005, 5 if kind == "point" else 8, mask=mask, blockSize=5)
        if found is None:
            found = np.zeros((0, 1, 2), np.float32)
        self.points = found.reshape(-1, 2)

    def match(self, frame, guess):
        import cv2
        import numpy as np

        height, width = self.reference.shape
        # The reference is first laid where it is thought to be, so only the small rest has to be found, however
        # far, large or slanted the place has become.
        laid = cv2.warpPerspective(self.reference, guess, (width, height), borderMode=cv2.BORDER_REPLICATE)
        start = _moved(guess, self.points)
        inside = (start > 12).all(1) & (start < [width - 12, height - 12]).all(1)
        if inside.sum() < 3:
            return None, 0
        begin = start[inside].astype(np.float32).reshape(-1, 1, 2)
        there, ok, _ = cv2.calcOpticalFlowPyrLK(laid, frame, begin, None, **_LK)
        back, ok2, _ = cv2.calcOpticalFlowPyrLK(frame, laid, there, None, **_LK)
        good = (ok.ravel() == 1) & (ok2.ravel() == 1) & (np.abs(back - begin).reshape(-1, 2).max(1) < 0.8)
        before, after = self.points[inside][good], there.reshape(-1, 2)[good]
        matrix, agree = _fit(self.kind, before, after)
        if matrix is None:
            return None, 0
        if self.kind == "surface":
            matrix = _settled(guess, before[agree], after[agree], self.area)
        return matrix, int(agree.sum())


def _step(before, after, guess_mask, kind):
    """The movement of the place from one frame to the next, for when it no longer matches the reference."""
    import cv2

    points = cv2.goodFeaturesToTrack(before, 400, 0.01, 8, mask=guess_mask, blockSize=5)
    if points is None or len(points) < 4:
        return None
    there, ok, _ = cv2.calcOpticalFlowPyrLK(before, after, points, None, **_LK)
    good = ok.ravel() == 1
    matrix, agree = _fit(
        kind if kind != "surface" else "thing", points.reshape(-1, 2)[good], there.reshape(-1, 2)[good]
    )
    return matrix if matrix is not None and agree.sum() >= 4 else None


class _Scene:
    """How the whole picture moves between frames, seen from the reference frame."""

    def __init__(self, frames, reference):
        import numpy as np

        self.frames, self.reference = frames, reference
        self.matcher = _Matcher(frames[reference], None, "scene")
        self.known = {reference: np.eye(3)}

    def at(self, n):
        if n not in self.known:
            start = self.known[min((k for k in self.known if self.known[k] is not None), key=lambda k: abs(k - n))]
            matrix, count = self.matcher.match(self.frames[n], start)
            self.known[n] = matrix if count >= 20 else None
        return self.known[n]

    def between(self, before, after):
        import numpy as np

        a, b = self.at(before), self.at(after)
        return None if a is None or b is None else b @ np.linalg.inv(a)


def _line_at(frame, ends, reach):
    """The line's place near ends: across it, at many places along it, the strongest change of light."""
    import cv2
    import numpy as np

    (x0, y0), (x1, y1) = ends
    length = math.hypot(x1 - x0, y1 - y0)
    along = np.array([(x1 - x0) / length, (y1 - y0) / length])
    across = np.array([-along[1], along[0]])
    count = int(max(24, min(160, length / 5)))
    middle = np.linspace(0.02, 0.98, count)[:, None] * length * along + [x0, y0]
    offsets = np.arange(-reach, reach + 0.25, 0.5)
    sample = middle[:, None] + offsets[None, :, None] * across
    light = cv2.remap(frame, sample[..., 0].astype(np.float32), sample[..., 1].astype(np.float32), cv2.INTER_LINEAR)
    # Averaged along the line a little, so a wave or a twig does not decide.
    light = cv2.blur(light.astype(np.float32), (1, 5))
    change = np.gradient(cv2.GaussianBlur(light, (5, 1), 0), axis=1)
    height, width = frame.shape
    seen = ((middle > 3) & (middle < [width - 3, height - 3])).all(1)
    return middle, across, offsets, change, seen


def _follow_line(frame, ends, sign, reach, expected=None):
    import cv2
    import numpy as np

    middle, across, offsets, change, seen = _line_at(frame, ends, reach)
    strength = change * sign if sign else np.abs(change)
    # A line that belongs to something nearer may run beside it: closeness to where it should be counts too.
    strength = strength * np.exp(-((offsets / (reach * 0.6)) ** 2))
    best = strength.argmax(1)
    value = strength[np.arange(len(best)), best]
    good = seen & (value > max(0.6, np.median(value) * 0.4))
    if good.sum() < 10:
        return None, 0, 0.0
    # Between the samples: the top of the curve through the strongest one and its neighbours.
    n = np.clip(best, 1, len(offsets) - 2)
    a, b, c = (strength[np.arange(len(n)), n + d] for d in (-1, 0, 1))
    fine = np.clip(
        np.divide(a - c, 2 * (a - 2 * b + c), out=np.zeros_like(a), where=np.abs(a - 2 * b + c) > 1e-6), -1, 1
    )
    points = (middle + (offsets[n] + fine * 0.5)[:, None] * across)[good].astype(np.float32)
    vx, vy, px, py = cv2.fitLine(points, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    away = np.abs((points[:, 0] - px) * vy - (points[:, 1] - py) * vx)
    near = away < 1.2
    if near.sum() < 10:
        return None, 0, 0.0
    vx, vy, px, py = cv2.fitLine(points[near], cv2.DIST_L2, 0, 0.01, 0.01).ravel()
    placed = [((x - px) * vx + (y - py) * vy) for x, y in ends]
    return np.array([[px + d * vx, py + d * vy] for d in placed]), int(near.sum()), float(np.median(value[good]))


def _smoothed(matrices, area):
    """The movement without the last tenth of a pixel of trembling: each place taken from a curve through it and
    the three frames either side, which keeps a real movement as it is."""
    import cv2
    import numpy as np

    known = [n for n, m in enumerate(matrices) if m is not None]
    if len(known) < 7:
        return matrices
    corners = np.asarray(area, np.float32)
    if len(corners) != 4:
        x0, y0 = corners.min(0)
        x1, y1 = corners.max(0)
        corners = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)
    places = {n: _moved(matrices[n], corners).astype(np.float64) for n in known}
    weights = np.array([-2, 3, 6, 7, 6, 3, -2]) / 21
    result = list(matrices)
    for n in known:
        near = [places.get(n + d) for d in range(-3, 4)]
        if any(p is None for p in near):
            continue
        calm = sum(w * p for w, p in zip(weights, near))
        result[n] = cv2.getPerspectiveTransform(corners, calm.astype(np.float32))
    return result


class _Line:
    """A line known by how the light changes across it, so a soft horizon is told from the hard rail beside it."""

    PIECES = 14
    REACH = 9.0
    STEP = 0.25

    def __init__(self, frame, ends):
        import numpy as np

        change, _ = self._across(frame, ends, self.REACH)
        middle = change.shape[1] // 2
        whole = np.median(change, 0)
        # Only as much of what is beside the line as belongs to it: up to where a stronger change begins.
        limit = max(4.0, 2.5 * np.abs(whole[middle - 6 : middle + 7]).max())
        sides = []
        for side in (range(middle, -1, -1), range(middle, len(whole))):
            side = list(side)
            stop = next((k for k, at in enumerate(side) if k > 8 and abs(whole[at]) > limit), len(side)) - 6
            sides.append(max(8, stop))
        self.low, self.high = middle - sides[0] + 1, middle + sides[1]
        self.shape = change[:, self.low : self.high]
        self.whole = whole[self.low : self.high]

    def _across(self, frame, ends, reach):
        import cv2
        import numpy as np

        (x0, y0), (x1, y1) = ends
        length = math.hypot(x1 - x0, y1 - y0)
        along = np.array([(x1 - x0), (y1 - y0)]) / length
        across = np.array([-along[1], along[0]])
        offsets = np.arange(-reach, reach + self.STEP / 2, self.STEP)
        places = np.linspace(0.01, 0.99, self.PIECES * 16)[:, None] * length * along + [x0, y0]
        sample = (places[:, None] + offsets[None, :, None] * across).astype(np.float32)
        light = cv2.remap(frame, sample[..., 0], sample[..., 1], cv2.INTER_LINEAR).astype(np.float32)
        height, width = frame.shape
        seen = ((places > 2) & (places < [width - 2, height - 2])).all(1)
        # The middle of each piece: a post or a wave crossing the line does not count.
        pieces = np.median(light.reshape(self.PIECES, 16, -1), 1)
        change = np.gradient(cv2.GaussianBlur(pieces, (0, 0), sigmaX=3, sigmaY=0.01), axis=1) / self.STEP
        return change, (
            places.reshape(self.PIECES, 16, 2).mean(1),
            across,
            offsets,
            seen.reshape(self.PIECES, 16).mean(1) > 0.6,
        )

    def find(self, frame, ends, reach):
        """The line near ends, or None where nothing changes the way it does."""
        import cv2
        import numpy as np

        change, (places, across, offsets, seen) = self._across(frame, ends, self.REACH + reach)
        size, extra = self.shape.shape[1], round(reach / self.STEP)
        windows = np.stack([change[:, self.low + k : self.low + k + size] for k in range(2 * extra + 1)], 1)
        shape = np.repeat(self.whole[None], len(windows), 0)
        power = np.sqrt((shape**2).sum(1))[:, None] * np.sqrt((windows**2).sum(2)) + 1e-6
        alike = (windows * shape[:, None]).sum(2) / power
        strength = (windows * shape[:, None]).sum(2) / ((shape**2).sum(1)[:, None] + 1e-6)
        shifts = (np.arange(2 * extra + 1) - extra) * self.STEP
        score = np.where((strength > 0.4) & (strength < 2.5), alike, 0) * (1 - 0.25 * np.abs(shifts) / reach)
        best = score.argmax(1)
        good = seen & (score[np.arange(len(best)), best] > 0.7)
        if good.sum() < 4:
            return None
        n = np.clip(best, 1, len(shifts) - 2)
        a, b, c = (alike[np.arange(len(n)), n + d] for d in (-1, 0, 1))
        bend = a - 2 * b + c
        fine = np.clip(np.divide(a - c, 2 * bend, out=np.zeros_like(a), where=np.abs(bend) > 1e-9), -1, 1)
        points = (places + (shifts[n] + fine * self.STEP)[:, None] * across)[good].astype(np.float32)
        vx, vy, px, py = cv2.fitLine(points, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        near = np.abs((points[:, 0] - px) * vy - (points[:, 1] - py) * vx) < 1.0
        if near.sum() < 4:
            return None
        vx, vy, px, py = cv2.fitLine(points[near], cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        if near.sum() < self.PIECES / 2:
            # Seen in too few places to say how it is tilted.
            (x0, y0), (x1, y1) = ends
            length = math.hypot(x1 - x0, y1 - y0)
            vx, vy = (x1 - x0) / length, (y1 - y0) / length
        placed = [((x - px) * vx + (y - py) * vy) for x, y in ends]
        return np.array([[px + d * vx, py + d * vy] for d in placed])


def follow(frames, reference, kind, points):
    """For each frame, the 3×3 movement from frames[reference] onto it (in pixels), or None where the place is lost.

    frames are greyscale pictures of one size; points mark the place in the reference as fractions of it."""
    import cv2
    import numpy as np

    if kind not in KINDS:
        raise ValueError(kind)
    height, width = frames[reference].shape
    if kind == "line":
        return _follow_a_line(frames, reference, points)
    # Dark floors and hazy walls have grain too: each part of the picture is given the same contrast first.
    even = cv2.createCLAHE(clipLimit=4.0, tileGridSize=(12, 12))
    frames = [even.apply(frame) for frame in frames]
    if kind == "point":
        x, y = points[0]
        r = 0.05
        points = [(x - r, y - r * width / height), (x + r, y + r * width / height)]
    if kind == "scene":
        points = [(0.0, 0.0), (1.0, 1.0)] if not points else points
    area = _area(points, width, height)
    matcher = _Matcher(frames[reference], _mask(frames[reference].shape, area), kind, area)
    least = {"surface": 12, "scene": 20}.get(kind, 5)
    if len(matcher.points) < least:
        raise Lost("這塊地方太平，沒有紋理可以跟；框大一點，或改框旁邊同一個面上有紋路、邊角的地方。")
    scene = _Scene(frames, reference) if kind != "scene" else None
    result = [None] * len(frames)
    result[reference] = np.eye(3)
    sure = [0] * len(frames)
    sure[reference] = len(matcher.points)
    for direction in (1, -1):
        guess, missing = np.eye(3), 0
        speed = np.eye(3)
        n = reference + direction
        while 0 <= n < len(frames):
            # Where the rest of the picture says it went, which nothing passing in front disturbs.
            step = scene.between(n - direction, n) if kind == "surface" else None
            tries = [m @ guess for m in (step, speed) if m is not None] + [guess]
            matrix, count = None, 0
            for start in tries:
                matrix, count = matcher.match(frames[n], start)
                if count >= least and _sane(matrix, area, frames[n].shape):
                    break
                matrix = None
            if matrix is None:
                # Blurred, or something passes in front: the place goes on moving as the rest of the picture does,
                # which is never taken from whatever covers it.
                step = step if step is not None else scene.between(n - direction, n) if scene is not None else None
                if step is None:
                    seen = _mask(frames[n].shape, _moved(guess, area))
                    step = _step(frames[n - direction], frames[n], seen, kind)
                if step is not None and _sane(step @ guess, area, frames[n].shape):
                    # Then settled on the reference again from the better guess.
                    matrix, count = matcher.match(frames[n], step @ guess)
                    if count < least or not _sane(matrix, area, frames[n].shape):
                        matrix = step @ guess
                missing += 1
            else:
                missing = 0
            if matrix is None or missing > MOST_UNSEEN:
                break
            speed = matrix @ np.linalg.inv(guess)
            guess = matrix / matrix[2, 2]
            result[n], sure[n] = guess, count if missing == 0 else 0
            n += direction
    if kind == "surface":
        return _calmed(result, sure, frames, reference, area)
    return _smoothed(result, area)


def _calmed(matrices, sure, frames, reference, area):
    """A surface's movement with the trembling taken out where little of it shows.

    The whole picture's movement is known well in every frame, and how a surface moves apart from it changes slowly.
    So only that difference is made calm, the more so the fewer points held it; a real shake of the camera stays."""
    import cv2
    import numpy as np

    known = [n for n, m in enumerate(matrices) if m is not None]
    if len(known) < 7:
        return matrices
    whole = {reference: np.eye(3)}
    for direction in (1, -1):
        n = reference + direction
        while n in range(known[0], known[-1] + 1):
            step = _onward(frames[n - direction], frames[n])
            whole[n] = (step if step is not None else np.eye(3)) @ whole[n - direction]
            n += direction
    corners = np.array(cv2.boxPoints(cv2.minAreaRect(np.asarray(area, np.float32))), np.float32)
    places = np.array([_moved(matrices[n], corners) for n in known], np.float64)
    weight = np.array([max(sure[n], 4.0) for n in known])
    time = np.array(known, float)

    def calm(values):
        flat, result = values.reshape(len(known), -1), values.reshape(len(known), -1).copy()
        for i, t in enumerate(time):
            # A surface held by hundreds of points needs next to none of its neighbours; one held by ten, a second.
            span = float(np.clip(1.1 * math.sqrt(400 / weight[i]), 1.1, 7.0))
            near = np.abs(time - t) <= span * 2.5
            if near.sum() < 4:
                continue
            x = (time[near] - t) / span
            base = weight[near] * np.exp(-0.5 * x**2)
            terms = np.stack([np.ones_like(x), x, x * x], 1)
            trust = np.ones_like(x)
            for _ in range(4):
                w = np.sqrt(base * trust)[:, None]
                fit = np.linalg.lstsq(terms * w, flat[near] * w, rcond=None)[0]
                off = np.abs(flat[near] - terms @ fit).max(1)
                usual = max(0.15, 1.5 * float(np.median(off)))
                trust = 1 / np.maximum(1, off / usual) ** 2
            result[i] = fit[0]
        return result.reshape(values.shape)

    def shakes(values):
        return float((np.abs(values[2:] - 2 * values[1:-1] + values[:-2]).max((1, 2)) * weight[1:-1]).sum())

    # Something large going past can take the whole picture's movement with it: then the surface's own is calmer.
    whole = np.array([_moved(whole[n], corners) for n in known], np.float64)
    placed = whole + calm(places - whole) if shakes(places - whole) < shakes(places) else calm(places)
    result = list(matrices)
    for n, place in zip(known, placed):
        result[n] = cv2.getPerspectiveTransform(corners, place.astype(np.float32))
    return result


def _onward(before, after):
    """The whole picture's shift, turn and size from one frame to the next, or None."""
    import cv2
    import numpy as np

    points = cv2.goodFeaturesToTrack(before, 600, 0.005, 7, blockSize=5)
    if points is None or len(points) < 12:
        return None
    there, ok, _ = cv2.calcOpticalFlowPyrLK(before, after, points, None, **_LK)
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(after, before, there, None, **_LK)
    good = (ok.ravel() & ok2.ravel()).astype(bool) & (np.abs(points - back).reshape(-1, 2).max(1) < 0.7)
    if good.sum() < 12:
        return None
    part, _ = cv2.estimateAffinePartial2D(points[good], there[good], method=cv2.RANSAC, ransacReprojThreshold=1.0)
    return None if part is None else np.vstack([part, [0, 0, 1]])


def _follow_a_line(frames, reference, points):
    import cv2
    import numpy as np

    height, width = frames[reference].shape
    ends = np.array([[x * width, y * height] for x, y in points[:2]], np.float64)
    if math.hypot(*(ends[1] - ends[0])) < width * 0.05:
        raise Lost("這條線太短；給線上離得遠一點的兩個點。")
    reach = height * 0.012
    base, _, _ = _follow_line(frames[reference], ends, 0, reach)
    if base is None:
        raise Lost("這裡沒有清楚的線；兩個點要落在看得見的邊緣上，例如地平線、桌緣、牆頂。")
    look = _Line(frames[reference], base)
    # A line says how high and how tilted it is, not how far along it something is: that comes from the whole picture,
    # frame by frame, because what is near leaves the picture long before a horizon does.
    result = [None] * len(frames)
    result[reference] = np.eye(3)
    for direction in (1, -1):
        line, unseen, n = base.astype(np.float64), 0, reference + direction
        # How the line's height and tilt differ from the whole picture's movement: something near passes faster.
        apart = np.zeros(2)
        while 0 <= n < len(frames) and unseen <= MOST_UNSEEN:
            step = _onward(frames[n - direction], frames[n])
            carried = _moved(step, line).astype(np.float64) if step is not None else line
            along = (carried[1] - carried[0]) / np.linalg.norm(carried[1] - carried[0])
            across = np.array([-along[1], along[0]])
            guess = carried + (apart[:, None] * across)
            found = look.find(frames[n], guess, reach / 2)
            if found is None and unseen < 3:
                found = look.find(frames[n], guess, reach * 1.5)
            if found is None:
                # Behind something: it goes on as it was going, ever more as the picture does, until it shows again.
                line, unseen, apart = guess, unseen + 1, apart * 0.9
            else:
                away = (found - carried) @ across
                apart = apart * 0.8 + np.clip(away, -4, 4) * 0.2
                direct = (found[1] - found[0]) / np.linalg.norm(found[1] - found[0])
                half = direct * np.linalg.norm(carried[1] - carried[0]) / 2
                middle = found[0] + direct * np.dot(carried.mean(0) - found[0], direct)
                line, unseen = np.array([middle - half, middle + half]), 0
            part, _ = cv2.estimateAffinePartial2D(base.astype(np.float32), line.astype(np.float32))
            if part is None:
                break
            result[n] = np.vstack([part, [0, 0, 1]])
            n += direction
    return _smoothed(result, _area([(0.1, 0.1), (0.9, 0.9)], width, height))


def in_front(pictures, reference, matrices, points, soft=1.0):
    """How much of each picture stands in front of the marked surface, 0 to 1 a pixel, inside where the surface is.

    The surface as the reference shows it is laid onto each picture; what no longer looks like it is in front. The
    surface has to be clear in the reference frame."""
    import cv2
    import numpy as np

    height, width = pictures[reference].shape[:2]
    area = _area(points, width, height)
    was = cv2.cvtColor(pictures[reference], cv2.COLOR_BGR2LAB).astype(np.float32)
    inside = _mask(pictures[reference].shape, area)
    result = [None] * len(pictures)
    # From the reference outwards, so what was still clear a frame ago says what the light does now: by the time
    # something covers most of the surface, most of the difference is that thing.
    order = [*range(reference, len(pictures)), *range(reference - 1, -1, -1)]
    calm = (np.zeros(3, np.float32), 0.0, None)
    known = calm
    for n in order:
        if n == reference - 1:
            known = calm
        picture, matrix = pictures[n], matrices[n]
        if matrix is None:
            continue
        size = (width, height)
        laid = cv2.warpPerspective(was, matrix, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        where = cv2.warpPerspective(inside, matrix, size)
        now = cv2.cvtColor(picture, cv2.COLOR_BGR2LAB).astype(np.float32)
        shows = where > 127
        if not shows.any():
            result[n] = np.zeros((height, width), np.float32)
            continue
        light, grain, covered = known
        clear = shows if covered is None else shows & (covered < 0.2)
        if covered is not None:
            # Something moving fast is already over some of what was clear a frame ago.
            clear &= np.abs(now - laid - light).max(2) < 3 * (grain + 6)
        # The light may have changed since: the middle difference where the surface still shows is the light.
        sure = clear.sum() > 0.2 * shows.sum()
        if sure:
            light = light + np.clip(np.median((now - laid)[clear], axis=0) - light, -4, 4)
        r = max(3, round(width / 320))
        # A surface's own grain lands a pixel off here and there: each pixel is compared with the best of its
        # neighbours' values, so only something of another colour or pattern counts.
        kernel = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
        low, high = cv2.erode(laid, kernel) + light, cv2.dilate(laid, kernel) + light
        off = np.maximum(np.maximum(low - now, now - high), 0) * np.array([0.7, 1.6, 1.6], np.float32)
        far = np.sqrt((off**2).sum(2))
        far = cv2.GaussianBlur(far, (0, 0), r / 2)
        if sure:
            seen = float(np.median(far[clear]))
            grain = seen if covered is None else min(seen, grain * 1.3 + 0.5)
        plain = grain + 6
        rough = np.clip((far - plain) / (2.5 * plain), 0, 1)
        solid = (rough > 0.35).astype(np.uint8)
        solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((r, r), np.uint8))
        solid = cv2.morphologyEx(solid, cv2.MORPH_CLOSE, np.ones((6 * r + 1, 6 * r + 1), np.uint8))
        # Specks are the surface, and holes in something in front are still in front.
        count, labels, stats, _ = cv2.connectedComponentsWithStats(solid)
        for k in range(1, count):
            if stats[k, cv2.CC_STAT_AREA] < (width / 40) ** 2:
                solid[labels == k] = 0
        count, labels, stats, _ = cv2.connectedComponentsWithStats(1 - solid)
        for k in range(1, count):
            if stats[k, cv2.CC_STAT_AREA] < (width / 25) ** 2:
                solid[labels == k] = 1
        guide = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
        shape = solid.astype(np.float32)
        result[n] = _edged(shape, guide, max(4, width // 200), 1e-3) if solid.any() else shape
        known = (light, grain, result[n])
        if n == reference:
            calm = known
    return result


def _edged(rough, guide, r, eps):
    """The rough shape with its edge moved onto the picture's own edges (a guided filter)."""
    import cv2
    import numpy as np

    box = lambda x: cv2.blur(x, (2 * r + 1, 2 * r + 1))  # noqa: E731
    mean_i, mean_p = box(guide), box(rough)
    a = (box(guide * rough) - mean_i * mean_p) / (box(guide * guide) - mean_i * mean_i + eps)
    b = mean_p - a * mean_i
    return np.clip((box(a) * guide + box(b) - 0.5) * 2.5 + 0.5, 0, 1)
