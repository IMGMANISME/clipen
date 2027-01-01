"""What can be measured of words drawn into a picture: whether they can be read, whether what stands in front of them is
cut out cleanly, and whether something passes there that was not cut out at all."""

from __future__ import annotations

import cv2
import numpy as np

# Of the letters, what must be free of the things in front of them at the best moment for a stranger to read them.
SEEN = 0.72
# Of the place words lie on, what may be crossed by something that is not cut out before it is said.
CROSSED = 0.08
WIDE = 480


def _look(film, one, frame, steps):
    """One frame of the thing: what it covers, what is free of that, and what else moves there."""
    W, H = film.size
    t = frame / film.fps
    local = one.there(t - one.start)
    if local is None:
        return None
    if one.shot is None:
        cover = film._layer_over(one, t)
        return {"t": t, "cover": cover, "free": cover, "wide": _beyond(film, one, t), "moving": None}
    shot = one.shot
    q = t - shot.at
    cover = film._layer([one], q, None, W, H)[..., 3].astype(np.float32) / 255
    held = film._matte(shot, one.behind, q, shot.camera(q), W, H) if one.behind else np.zeros((H, W), np.float32)
    # Only over something flat that is known to lie there is whatever moves in front of the words for sure.
    flat = bool(one.stick) and one.stuck.kind == "surface" and cover.max() > 0.3
    moving = _moves(film, shot, q, steps) if flat else None
    return {
        "t": t,
        "cover": cover,
        "free": cover * (1 - held),
        "held": held,
        "wide": _beyond(film, one, q),
        "moving": moving,
    }


def _beyond(film, one, t):
    """Of all that is drawn, how much lies within the picture."""
    from clipen.post.drawn import layer

    W, H = film.size
    local = one.there(t - one.start)
    if local is None:
        return 1.0
    place, frame = film._place(one, t)
    out = np.array([[1, 0, W / 2], [0, 1, H / 2], [0, 0, 1.0]]) @ place
    all_ = layer([(one, local, out, frame)], 2 * W, 2 * H)[..., 3].astype(np.float32)
    return float(all_[H // 2 : H // 2 + H, W // 2 : W // 2 + W].sum() / max(1.0, all_.sum()))


def _moves(film, shot, t, steps):
    """What goes its own way in the footage at t, apart from how the camera moves, as it stands in the film's picture."""
    clip, W, H = shot.clip, film.size[0], film.size[1]
    n = round(shot.shown_at(t) * clip.rate)
    if n + steps >= clip.count:
        return None
    h = round(WIDE * clip.height / clip.width)
    a, b = (
        cv2.resize(cv2.cvtColor(clip.frame(k), cv2.COLOR_BGR2GRAY), (WIDE, h), interpolation=cv2.INTER_AREA)
        for k in (n, n + steps)
    )
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM).calc(a, b, None)
    y, x = np.mgrid[6:h:12, 6:WIDE:12]
    here = np.stack([x.ravel(), y.ravel()], 1).astype(np.float32)
    there = here + flow[y.ravel(), x.ravel()]
    M, _ = cv2.findHomography(here, there, cv2.RANSAC, 1.5)
    if M is None:
        return None
    yy, xx = np.mgrid[0:h, 0:WIDE].astype(np.float32)
    w = M[2, 0] * xx + M[2, 1] * yy + M[2, 2]
    stays = np.dstack(
        [(M[0, 0] * xx + M[0, 1] * yy + M[0, 2]) / w - xx, (M[1, 0] * xx + M[1, 1] * yy + M[1, 2]) / w - yy]
    )
    # Flat ground without grain gives no movement at all to go by; only what is seen to move is counted.
    own = (np.linalg.norm(flow - stays, axis=2) > 2.2).astype(np.uint8)
    own = cv2.morphologyEx(own, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)).astype(np.float32)
    picture = cv2.resize(clip.frame(n), (WIDE, h), interpolation=cv2.INTER_AREA)
    lay = shot.camera(t) @ np.diag([1 / WIDE, 1 / h, 1.0])
    colours = cv2.cvtColor(cv2.warpPerspective(picture, lay, (W, H)).astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    return cv2.warpPerspective(own, lay, (W, H)), colours, _somebody(picture, lay, W, H)


def _somebody(picture, lay, W, H):
    """How much each place looks like part of a person, as the film shows it."""
    from clipen.painting import silhouette

    h, w = picture.shape[:2]
    total = np.zeros((h, w), np.float32)
    for x in np.linspace(0, max(0, w - h), 3).astype(int):
        total[:, x : x + h] = np.maximum(
            total[:, x : x + h], silhouette._asked(picture, (int(x), 0, int(min(w, x + h)), h))
        )
    return cv2.warpPerspective(total, lay, (W, H))


def _crossed(one, looks, rate):
    """Something that goes over the place the words lie in, and is not among what hides them."""
    if not one.stick or one.stuck.kind != "surface":
        return {}
    k = np.ones((9, 9), np.uint8)
    times = []
    for v in looks:
        if v["moving"] is None:
            continue
        place = cv2.morphologyEx((v["cover"] > 0.4).astype(np.uint8), cv2.MORPH_CLOSE, k) > 0
        if place.sum() < 100:
            continue
        free = place & ~(cv2.dilate((v["held"] > 0.3).astype(np.uint8), np.ones((13, 13), np.uint8)) > 0)
        own, colours, person = v["moving"]
        # A shadow that crosses the ground is the ground, only darker.
        still = free & (own < 0.5)
        usual = np.median(colours[still if still.sum() > 50 else free], axis=0) if free.any() else np.zeros(3)
        shaded = (np.linalg.norm(colours[..., 1:] - usual[1:], axis=2) < 14) & (colours[..., 0] < usual[0] + 8)
        moves = (own > 0.5) & ~shaded
        # What only looks like somebody in a quick look counts where it moves as well: shadows look like people too.
        count, blobs = cv2.connectedComponents((person > 0.6).astype(np.uint8))
        some = [k for k in range(1, count) if moves[blobs == k].mean() > 0.2]
        crossing = moves | np.isin(blobs, some)
        if float((crossing & free).sum()) > CROSSED * place.sum():
            times.append(round(v["t"], 2))
    if len(times) < 2:
        return {}
    return {
        "passes_over_it": (
            f"At {', '.join(f'{t:g}' for t in times[:5])} s of the shot something that moves goes over the place it lies in and is not "
            "cut out, so the words lie on top of it. Look there: mark people (everybody) or passing and put it behind, or move it."
        )
    }
