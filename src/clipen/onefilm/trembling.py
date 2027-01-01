"""Whether the edge of what stands before words trembles when the film plays. Stills do not show it."""

from __future__ import annotations

import cv2
import numpy as np

WIDE, REACH = 960, 9
# By how much the soft rim of an outline may be wider or narrower than a moment before and after, in pixels of a picture
# this wide; how long a piece of it has to be so before it is seen, in shares of the width; and in how many of the frames.
# Outlines that people called clean and ones they saw flicker lie far on either side: none of the frames, and a quarter
# of them and more.
OFF, LONG, OFTEN = 2.2, 0.03, 0.2


def _rim(matte):
    """The places of an outline, and how wide its rim is there: where it is neither the thing nor what is behind it."""
    inside = (matte > 0.5).astype(np.uint8)
    far = cv2.distanceTransform(inside, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - inside, cv2.DIST_L2, 5)
    far = cv2.GaussianBlur(far, (0, 0), 2.0)
    away = [cv2.Sobel(far, cv2.CV_32F, 1, 0), cv2.Sobel(far, cv2.CV_32F, 0, 1)]
    H, W = matte.shape
    steps, places, wide = np.arange(-REACH, REACH + 1, dtype=np.float32), [np.zeros((0, 2), int)], [np.zeros(0, np.float32)]
    for c in cv2.findContours(inside, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        c = c[:, 0]
        c = c[(c[:, 0] > REACH) & (c[:, 1] > REACH) & (c[:, 0] < W - REACH) & (c[:, 1] < H - REACH)]
        if len(c) < 40:
            continue
        out = np.stack([one[c[:, 1], c[:, 0]] for one in away], 1)
        out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-3)
        x, y = ((c[:, k, None] - out[:, k, None] * steps).astype(np.float32) for k in (0, 1))
        # No more than 32,767 rows go through at once.
        parts = [slice(a, a + 30000) for a in range(0, len(c), 30000)]
        soft = np.concatenate([cv2.remap(matte, x[p], y[p], cv2.INTER_LINEAR) for p in parts])
        places.append(c)
        wide.append(((soft > 0.12) & (soft < 0.88)).sum(1).astype(np.float32))
    return np.concatenate(places), np.concatenate(wide)


def trembling(mattes, where):
    """The frames, counted from the first given, in which it does; none when it holds. where: masks, only there it counts."""
    high = round(WIDE * mattes[0].shape[0] / mattes[0].shape[1])
    fit = lambda one, how=cv2.INTER_AREA: cv2.resize(one, (WIDE, high), interpolation=how)
    rims = []
    for matte in mattes:
        places, wide = _rim(fit(np.asarray(matte, np.float32)))
        value, weight = np.zeros((high, WIDE), np.float32), np.zeros((high, WIDE), np.float32)
        value[places[:, 1], places[:, 0]], weight[places[:, 1], places[:, 0]] = wide, 1
        # Spread over what is near: the outline does not lie on the one before it.
        value, weight = cv2.blur(value, (31, 31)), cv2.blur(weight, (31, 31))
        rims.append((places, np.where(weight > 0.004, value / np.maximum(weight, 1e-6), np.nan)))
    bad = []
    for n, (places, own) in enumerate(rims):
        others = [rims[k][1] for k in range(max(0, n - 2), min(len(rims), n + 3)) if k != n]
        if not len(places) or len(others) < 2:
            continue
        x, y = places[:, 0], places[:, 1]
        there = cv2.dilate(fit(np.asarray(where[n], np.uint8), cv2.INTER_NEAREST), np.ones((9, 9), np.uint8)) > 0
        seen = np.stack([one[y, x] for one in others])
        known = (~np.isnan(seen)).sum(0) >= 2
        usual = np.nanmedian(np.where(known, seen, 0), axis=0)
        off = np.zeros((high, WIDE), np.uint8)
        off[y, x] = known & (np.abs(own[y, x] - usual) > OFF) & there[y, x]
        count, _, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(off, np.ones((5, 5), np.uint8)))
        if sum(max(s[2], s[3]) for s in stats[1:count] if max(s[2], s[3]) >= 14) > LONG * WIDE:
            bad.append(n)
    return bad if len(bad) >= 4 and len(bad) > OFTEN * len(mattes) else []
