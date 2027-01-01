"""Finding things in a shot's footage, for a painting to work with: where a marked place goes, its outline in every
frame, what passes in front of a surface, and which way everything moves."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from clipen.projects import ProjectError

from . import eyes

# Followed on pictures this wide; positions are shares of the picture, so they hold at any size.
WIDTH = 960
KINDS = ("surface", "thing", "line", "point", "scene")


def small(timeline, width=WIDTH):
    return width, round(width * timeline.height / timeline.width / 2) * 2


def moved(matrix, points):
    p = np.c_[np.array(points, float), np.ones(len(points))] @ np.asarray(matrix).T
    return p[:, :2] / p[:, 2:]


def _outlines(footage, clip, span_, matrices, points, edges, picture, follow, larger=None):
    """The outline marked in one frame, found again in every other, and how its edge came out: ([picture], facts).
    larger(k) gives a frame as large as its edge is wanted; False when there is none larger."""
    from . import silhouette

    first, last, reference = span_
    pictures = [picture(n) for n in range(first, last + 1)]
    h, w = pictures[0].shape[:2]

    def carried(matrix):
        solid = np.zeros((h, w), np.uint8)
        if matrix is not None:
            cv2.fillPoly(solid, [np.round(moved(matrix, points) * [w, h] * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
        return solid

    solids = [carried(m) for m in matrices]
    if not edges:
        return solids, {"by": "outline"}
    marked = reference - first
    film = footage.timeline
    size = small(film, min(1920, max(w, film.width)))
    if larger is None and size[0] > w:
        fine = footage.clip(clip.item, *size)
        footage.need(fine, range(first, last + 1))
        larger = lambda k: eyes.read(fine.path(first + k))
    person = silhouette.person_in(pictures[marked], solids[marked])

    def ways():
        """Whoever can say where it is, the surest first: (who, a rough shape for every frame)."""
        seen = lambda look: silhouette.followed(look, pictures, solids, marked)
        if person > 0.7:
            yield "person", seen(silhouette.likely)
            return
        if silhouette.is_one_thing(pictures[marked], solids[marked]):
            yield "thing", seen(silhouette.the_thing)
        if follow and (found := _followed(follow[1], clip, span_, solids)) is not None:
            yield "model", found
        yield "colours", _side_by_side(lambda p, s: _by_colour(p, s, edges), pictures, solids)

    best = None
    for by, rough in ways():
        made = silhouette.finished(pictures, rough, larger or None, apart=by == "person")
        steps = silhouette.bites(pictures, made)
        jumps, much = silhouette.bitten(steps), sum(much for much, _ in steps)
        if best is None or much < best[0]:
            best = (much, made, {"by": by, "person": round(person, 2), "jumps": jumps})
        if not jumps:
            break
    _, made, told = best
    return [(m * 255).round().astype(np.uint8) for m in made], told


def _side_by_side(work, *lists):
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(work, *lists))


def _by_colour(p, solid, edges):
    """The outline moved to where the colours change, within edges of the picture's width."""
    h, w = p.shape[:2]
    if not solid.any():
        return solid.astype(np.float32)
    half = lambda x: cv2.resize(x, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    less, low = half(p), half(solid)
    r = max(1, round(edges * w / 2))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    inside, outside = cv2.erode(low, k) > 127, cv2.dilate(low, k) < 128
    if inside.sum() <= 50 or outside.sum() <= 50:
        return solid.astype(np.float32) / 255
    maybe = np.where(low > 127, cv2.GC_PR_FGD, cv2.GC_PR_BGD)
    s = np.where(inside, cv2.GC_FGD, np.where(outside, cv2.GC_BGD, maybe)).astype(np.uint8)
    cv2.grabCut(less, s, None, np.zeros((1, 65)), np.zeros((1, 65)), 2, cv2.GC_INIT_WITH_MASK)
    rough = cv2.GaussianBlur(((s == 1) | (s == 3)).astype(np.float32), (0, 0), 1.0)
    return cv2.resize(rough, (w, h), interpolation=cv2.INTER_LINEAR)


def _followed(follow, clip, span_, solids):
    """The marked thing as the cutout model finds it, from the marked frame outwards; the outline where it is lost.
    None when the model finds something else, or cannot run."""
    first, last, reference = span_
    shapes = {}
    for order in (range(reference, last + 1), range(reference, first - 1, -1)):
        if len(order) < 2 and shapes:
            continue
        try:
            found = follow([clip.path(n) for n in order], solids[reference - first])
        except ProjectError:
            return None
        shapes.update({n: a for n, a in zip(order, found) if n not in shapes and a is not None})
    marked, seen = solids[reference - first] > 127, shapes.get(reference)
    if seen is None or float(((seen > 0.5) & marked).sum()) < 0.6 * max(marked.sum(), (seen > 0.5).sum()):
        return None
    return [
        shapes[first + k] if first + k in shapes else solid.astype(np.float32) / 255 for k, solid in enumerate(solids)
    ]
