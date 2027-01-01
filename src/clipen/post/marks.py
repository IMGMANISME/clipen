"""Finding things in the footage: one person or thing, everybody, whatever comes through, a flat place, a spot, and how the
hand-held camera moves over it all. Found once and kept with the project; the drawing only reads what was found."""

from __future__ import annotations

import hashlib
import json
import time
from fractions import Fraction

import cv2
import numpy as np

from clipen import on_disk
from clipen.painting import eyes, store

from .found import picture as look
from .ways import Unclear

KINDS = {
    "subject": "one person or thing: cut out, and followed",
    "people": "everybody in the picture: cut out together, for their light; words cannot go behind them",
    "passing": "whatever comes through the picture (a train, a car, a crowd), told from a second when it is not there yet (empty_at): cut out, not followed",
    "surface": "a flat place (wall, ground, sign): four corners, followed in perspective",
    "point": "one spot, followed",
}
NAMES = ("kind", "box", "points", "at", "from", "to", "aspect", "empty_at", "fine", "holding")
WIDE = 960
LONGEST = 600
_VERSION = 12


def folder_of(recipe, identifier):
    return store.material_folder(recipe.renderer.media.projects, recipe.project_id, identifier)


def placed(recipe, item, kept):
    """A mark kept on a shot, as the engine reads it; found again when its files are gone."""
    folder = folder_of(recipe, kept["found"])
    if not (folder / "meta.json").is_file():
        find(recipe, item, {k: v for k, v in kept.items() if k != "fixes"})
    if kept.get("fixes"):
        folder = folder_of(recipe, mend(recipe, item, kept)[0])
    return {k: kept[k] for k in ("kind", "points", "aspect", "fine") if k in kept} | {"folder": str(folder)}


def scene(recipe, item, shot):
    """How the camera moves over the place while the shot lasts. The same for every length close to this one."""
    from clipen.rendering import pace

    span = item.source.span
    base = Fraction(span.time_base.numerator, span.time_base.denominator)
    used = float((int(span.end_pts) - int(span.start_pts)) * base) if pace.is_retimed(item) else shot["seconds"]
    a, b = shot["start"], shot["start"] + used
    a, b = max(0.0, np.floor(a * 2 - 0.5) / 2), np.ceil(b * 2 + 0.5) / 2
    kept = {"kind": "scene", "from": float(a), "to": float(b), "at": float((a + b) / 2)}
    kept["found"] = find(recipe, item, kept)[0]
    return placed(recipe, item, kept)


def find(recipe, item, said, follow=None):
    """(its identifier, what can be told of it). follow: the cutout model of this computer, as mark_footage has it."""
    kind = said["kind"]
    # Following tries points by chance: the same mark comes out the same every time.
    cv2.setRNGSeed(1)
    full = recipe.whole(item, width=1)
    # Footage with more frames than this shows the same thing: every other one is enough.
    rate = full.rate
    while rate > 31:
        rate /= 2
    wide, _ = recipe._native(item)
    clip = recipe.whole(item, width=min(wide, WIDE), rate=rate)
    length = float(clip.frames / rate)
    points = [[float(v) for v in p] for p in said.get("points") or ()]
    need = {"subject": 3, "surface": 4, "point": 1}.get(kind, 0)
    if len(points) < need or (kind == "surface" and len(points) != 4):
        raise Unclear(
            f"mark {kind}: needs {need} places as [x, y] shares of the picture"
            + (
                " in the order top left, top right, bottom right, bottom left"
                if kind == "surface"
                else ", or a box [x, y, width, height]"
            ), "not_given"
        )
    a, b = max(0.0, float(said.get("from", 0))), min(length, float(said.get("to", length)))
    at = float(said.get("at", a))
    if not a - 1e-6 <= at <= b + 1e-6:
        raise Unclear(f"mark: at {at:g} is not between from {a:g} and to {b:g}", "too_much")
    if b - a > LONGEST / float(rate):
        raise Unclear(
            f"mark: {b - a:.0f} s is more than needed. Give from and to: only the seconds of the footage the film shows", "too_much"
        )
    first, last = int(a * float(rate)), min(clip.frames - 1, int(b * float(rate)))
    marked = min(last, max(first, round(at * float(rate))))
    empty = said.get("empty_at")
    if kind == "passing":
        if empty is None:
            raise Unclear("mark passing: give empty_at, a second when it is not in the picture yet or no longer", "not_given")
        empty = round(float(empty) * float(rate))
        if not first <= empty <= last:
            raise Unclear("mark passing: empty_at must lie between from and to", "too_much")
    fine = float(said.get("fine", 0))
    if not 0 <= fine <= 1:
        raise Unclear("mark: fine goes from 0 to 1", "too_much")
    holding = [[[float(v) for v in p] for p in one] for one in said.get("holding") or ()] if kind == "subject" else []
    material = [_VERSION, clip.key, kind, points, first, last, marked, empty, follow and follow[0]]
    material += [holding] if holding else []
    identifier = said.get("found") or hashlib.sha256(json.dumps(material).encode()).hexdigest()[:32]
    folder = folder_of(recipe, identifier)
    recipe.footage.need(clip, range(first, last + 1))
    picture = lambda n: look(clip.path(n))
    if not (folder / "meta.json").is_file() or ("found" not in said and _unanswered(folder)):
        on_disk.folder(folder, mode=0o700)
        pictures = [picture(n) for n in range(first, last + 1)]
        way, told = _follow(kind, pictures, marked - first, points)
        if kind == "passing":
            made, more = _came(pictures, way, empty - first, _larger(recipe, item, clip, first, last))
            way = [np.eye(3)] * len(pictures)
        elif kind == "people":
            large = _larger(recipe, item, clip, first, last)
            rough = _everyone(pictures, large)
            # Somebody missed is worse than a little of the ground kept: words would lie over their feet.
            made, more = _finish(pictures, rough, large, False), {"by": "people"}
        elif kind == "subject":
            larger = _larger(recipe, item, clip, first, last)
            made, more = _subject(
                recipe, clip, (first, last, marked), pictures, way, points, holding, picture, follow, larger
            )
        else:
            made, more = [], {}
        if kind == "subject" and len(way) > 8:
            way = _calm(way, points)
        for n, one in enumerate(made):
            eyes.write(folder / f"{n:05d}.png", (one * 255).round().astype(np.uint8), (cv2.IMWRITE_PNG_COMPRESSION, 1))
        told |= {k: v for k, v in more.items() if k in ("by", "person", "unfit", "cutout")}
        for n, one in (more.get("doubts") or {}).items():
            small = cv2.resize(one.astype(np.uint8) * 255, (480, round(480 * one.shape[0] / one.shape[1])))
            eyes.write(folder / f"{n:05d}-doubt.png", small, (cv2.IMWRITE_PNG_COMPRESSION, 1))
        if made:
            from clipen.painting import silhouette

            # Whoever cut out one marked thing has already looked at how its edge holds.
            jumps = more["jumps"] if "jumps" in more else silhouette.bitten(silhouette.bites(pictures, made))
            told |= {"covers": round(float(np.mean([m.mean() for m in made])), 4), "edge_jumps": len(jumps)}
            told["jump_frames"] = [int(j) for j in jumps]
        store.write_json(
            folder / "meta.json",
            {
                "kind": kind,
                "rate": float(rate),
                "first": first,
                "way": [[round(float(v), 8) for v in (m / m[2, 2]).ravel()] for m in way],
                "told": told,
                "clip": {"folder": str(clip.folder), "first": first},
            },
        )
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    if fine:
        for k in range(len(meta["way"])):
            path = folder / f"{k:05d}-{round(fine * 100)}.png"
            if not path.is_file():
                whole = look(folder / f"{k:05d}.png", grey=True)
                sharp = _sharp(recipe, item, clip, first + k)
                eyes.write(path, _between(sharp, whole, fine), (cv2.IMWRITE_PNG_COMPRESSION, 1))
    seconds = lambda k: (first + k) / float(rate)
    return identifier, {
        **meta["told"],
        "frames": len(meta["way"]),
        "from": seconds(0),
        "to": seconds(len(meta["way"]) - 1),
    }


def mend(recipe, item, kept):
    """(identifier, what can be told) of an outline with the places put right that were said to be wrong. Each is outlined
    in one frame and goes along with what moves there; the rest of the outline stays as it was found."""
    from clipen.painting import silhouette

    fixes = kept["fixes"]
    material = json.dumps([_VERSION, "mended", kept["found"], fixes], sort_keys=True)
    identifier = hashlib.sha256(material.encode()).hexdigest()[:32]
    base, folder = folder_of(recipe, kept["found"]), folder_of(recipe, identifier)
    meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
    seconds = lambda k: (meta["first"] + k) / meta["rate"]
    count = len(meta["way"])
    if not (folder / "meta.json").is_file():
        clip = recipe.whole(
            item, width=min(recipe._native(item)[0], WIDE), rate=Fraction(meta["rate"]).limit_denominator(100000)
        )
        recipe.footage.need(clip, range(meta["first"], meta["first"] + count))
        pictures = [look(clip.path(meta["first"] + k)) for k in range(count)]
        shapes = [look(base / f"{k:05d}.png", grey=True).astype(np.float32) / 255 for k in range(count)]
        before = shapes
        frame = lambda second: min(count - 1, max(0, round(second * meta["rate"]) - meta["first"]))
        for one in fixes:
            shapes = silhouette.mended(
                pictures,
                shapes,
                one["points"],
                frame(one["at"]),
                one["how"] == "add",
                frame(one.get("from", seconds(0))),
                frame(one.get("to", seconds(count - 1))),
            )
        on_disk.folder(folder, mode=0o700)
        for k, shape in enumerate(shapes):
            eyes.write(
                folder / f"{k:05d}.png", (shape * 255).round().astype(np.uint8), (cv2.IMWRITE_PNG_COMPRESSION, 1)
            )
        for k in range(count):
            if (doubt := look(base / f"{k:05d}-doubt.png", grey=True)) is None:
                continue
            # What was put right by hand is no longer in doubt.
            fit = lambda one: cv2.resize(one, doubt.shape[1::-1], interpolation=cv2.INTER_AREA)
            changed = (np.abs(fit(shapes[k]) - fit(before[k])) > 0.4).astype(np.uint8)
            doubt[cv2.dilate(changed, np.ones((13, 13), np.uint8)) > 0] = 0
            eyes.write(folder / f"{k:05d}-doubt.png", doubt, (cv2.IMWRITE_PNG_COMPRESSION, 1))
        small = [cv2.resize(s, pictures[0].shape[1::-1], interpolation=cv2.INTER_AREA) for s in shapes]
        jumps = silhouette.bitten(silhouette.bites(pictures, small))
        told = {
            **meta["told"],
            "covers": round(float(np.mean([s.mean() for s in small])), 4),
            "edge_jumps": len(jumps),
            "jump_frames": [int(j) for j in jumps],
        }
        store.write_json(folder / "meta.json", {**meta, "told": told})
    told = json.loads((folder / "meta.json").read_text(encoding="utf-8"))["told"]
    return identifier, {**told, "frames": count, "from": seconds(0), "to": seconds(count - 1)}


def _unanswered(folder):
    """Whether the cutout model failed here the last time, and may do better when it is asked again."""
    return json.loads((folder / "meta.json").read_text(encoding="utf-8"))["told"].get("unfit") == ["no_answer"]


def _subject(recipe, clip, span, pictures, way, points, holding, picture, follow, larger):
    """One person or thing and what they hold, cut out: by the cutout model where this shot is one to do it in, and as
    well as it goes for everything but standing before words where it is not."""
    from clipen.painting import lead, materials, silhouette

    first, last, marked = span
    h, w = pictures[0].shape[:2]

    def carried(ways, outline):
        drawn = []
        for m in ways:
            q = np.c_[np.array(outline, float), np.ones(len(outline))] @ np.asarray(m).T
            solid = np.zeros((h, w), np.uint8)
            cv2.fillPoly(solid, [np.round(q[:, :2] / q[:, 2:] * [w, h] * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
            drawn.append(solid)
        return drawn

    old_way = lambda ways, outline: materials._outlines(
        recipe.footage, clip, span, ways, outline, 0.012, picture, follow, larger or False
    )
    solids, at = carried(way, points), marked - first
    held = [(outline, _follow("subject", pictures, at, outline)[0]) for outline in holding]
    person = silhouette.person_in(pictures[at], solids[at])
    if person > 0.7:
        rough, more = silhouette.followed(silhouette.likely, pictures, solids, at), {"by": "person"}
        made = None
    else:
        made, more = old_way(way, points)
        made = [m.astype(np.float32) / 255 for m in made]
        rough = [m if m.shape == (h, w) else cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA) for m in made]
    more = {"person": round(person, 2), **more, "unfit": lead.unfit(pictures, rough)}
    if not (follow and len(follow) > 2):
        more["unfit"] = ["no_model", *more["unfit"]]
    if not more["unfit"]:
        size = pictures[0].shape[1::-1] if larger is None else larger(0).shape[1::-1]
        files = recipe.footage

        def ask(asked):
            from clipen.projects import ProjectError

            fine = clip if larger is None else larger.clip
            files.need(fine, [first + n for n, _, _ in asked])
            rows = [{"picture": str(fine.path(first + n)), **said, "again": body} for n, said, body in asked]
            began = time.monotonic()
            try:
                answers = follow[2](rows)
            except ProjectError as error:
                if error.code == "user_cancelled":
                    raise
                # Kept for the report a person sends: nobody else sees why it did not answer.
                why = str(getattr(error, "details", None) or "").strip().splitlines()[-1:]
                more["cutout"] = " ".join([f"no answer: {error.code}", *why])[:300]
                return None
            more["cutout"] = f"{len(rows)} questions answered in {time.monotonic() - began:.1f} s by {follow[0]}"
            return answers

        cut = lead.outlines(
            pictures, rough, [carried(ways, one) for one, ways in held], ask, size, larger, person=person > 0.7
        )
        if cut is not None:
            return cut[0], {**more, "by": "lead", "doubts": cut[1]}
        more["unfit"] = ["no_answer"]
    if made is None:
        made = silhouette.finished(pictures, rough, larger, apart=True)
    for outline, ways in held:
        made = [np.maximum(a, b.astype(np.float32) / 255) for a, b in zip(made, old_way(ways, outline)[0])]
    return made, {k: v for k, v in more.items() if k != "jumps"}


def _larger(recipe, item, clip, first, last):
    """The same frames as large as an outline's edge is wanted, or None when the footage has no more."""
    wide, _ = recipe._native(item)
    size = min(wide, 1920, max(clip.width, recipe.timeline.width))
    if size <= clip.width:
        return None
    fine = recipe.whole(item, width=size, rate=clip.rate)
    recipe.footage.need(fine, range(first, last + 1))
    larger = lambda k: look(fine.path(first + k))
    larger.clip = fine
    return larger


def _sharp(recipe, item, clip, n):
    wide, _ = recipe._native(item)
    fine = recipe.whole(item, width=min(wide, 1920), rate=clip.rate)
    recipe.footage.need(fine, [n])
    return look(fine.path(n))


def _follow(kind, pictures, marked, points):
    """Where the marked place goes, as matrices in shares of the picture."""
    from clipen.editing import tracking

    if kind == "people":
        return [np.eye(3)] * len(pictures), {}
    grey = [cv2.cvtColor(p, cv2.COLOR_BGR2GRAY) for p in pictures]
    h, w = grey[0].shape
    size = np.diag([w, h, 1.0])
    how = {"subject": "thing", "passing": "scene"}.get(kind, kind)
    try:
        ways = tracking.follow(grey, marked, how, [] if how == "scene" else [list(p) for p in points])
    except tracking.Lost as error:
        raise Unclear(
            f"mark: could not be followed ({error}). Mark it at a second where it is clear, or a shorter from/to", "not_followed"
        ) from error
    shares = [None if m is None else np.linalg.inv(size) @ np.asarray(m) @ size for m in ways]
    lost = sum(m is None for m in shares)
    keep = next(m for m in shares[marked:] + shares if m is not None)
    for k in range(len(shares)):
        if shares[k] is None:
            shares[k] = shares[k - 1] if k and shares[k - 1] is not None else keep
    return shares, {"lost": lost}


def _finish(pictures, rough, larger, apart):
    from clipen.painting import silhouette

    return silhouette.finished(pictures, rough, larger, apart=apart)


def _came(pictures, shares, n, larger):
    """What is there now and was not there at empty_at, the hand-held camera's own movement taken off."""
    h, w = pictures[0].shape[:2]
    size = np.diag([w, h, 1.0])
    plate, base = pictures[n], shares[n]
    lab = lambda p: cv2.cvtColor(cv2.GaussianBlur(p, (0, 0), 1.2).astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    rough = []
    for p, m in zip(pictures, shares):
        laid = cv2.warpPerspective(
            plate, size @ m @ np.linalg.inv(base) @ np.linalg.inv(size), (w, h), borderMode=cv2.BORDER_REPLICATE
        )
        now, then = lab(p), lab(laid)
        off = np.full((h, w), 1e9, np.float32)
        for dx in (-3, 0, 3):
            for dy in (-3, 0, 3):
                off = np.minimum(off, np.linalg.norm(now - np.roll(then, (dy, dx), (0, 1)), axis=2))
        one = (cv2.GaussianBlur(off, (0, 0), 2.0) > 9).astype(np.uint8)
        one = cv2.morphologyEx(one, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        k = max(9, w // 40)
        one = cv2.morphologyEx(one, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        found, _ = cv2.findContours(one, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        solid = np.zeros((h, w), np.uint8)
        big = [c for c in found if cv2.contourArea(c) > 0.004 * w * h]
        cv2.drawContours(solid, big, -1, 255, -1)
        rough.append(cv2.GaussianBlur(solid.astype(np.float32) / 255, (0, 0), 1.0))
    return _finish(pictures, rough, larger, False), {"by": "what came in"}


def _medians(rows, wide):
    """The middle value of so many rows around each, the first and last repeated beyond the ends."""
    k = wide // 2
    laid = np.pad(rows, ((k, k), (0, 0)), mode="edge")
    return np.median(np.stack([laid[n : n + len(rows)] for n in range(wide)]), axis=0)


def _smooth(rows, wide):
    """Each row put on the parabola that fits the rows around it best (Savitzky and Golay)."""
    k, out = wide // 2, np.empty_like(rows)
    for n in range(len(rows)):
        a = min(max(0, n - k), max(0, len(rows) - wide))
        x = np.arange(a, min(len(rows), a + wide)) - n
        out[n] = np.linalg.lstsq(
            np.stack([np.ones(len(x)), x, x**2], 1).astype(float), rows[a : a + len(x)], rcond=None
        )[0][0]
    return out


def _calm(ways, points):
    """Where a thing goes, without the trembling of finding it anew in every frame: no thing of any weight jumps to and fro within a tenth of a second."""
    c = np.array([*np.mean(points, axis=0), 1.0])
    parts = []
    for m in ways:
        m = m / m[2, 2]
        p = m @ c
        parts.append([p[0] / p[2], p[1] / p[2], *m[:2, :2].ravel()])
    parts = np.array(parts)
    mid = _medians(parts, 7)
    off = np.abs(parts - mid)
    limit = np.maximum(3 * 1.4826 * np.median(off, axis=0), [0.002, 0.002, 0.01, 0.01, 0.01, 0.01])
    parts = np.where(off > limit, mid, parts)
    parts = _smooth(parts, 9)
    out = []
    for x, y, a, b, d, e in parts:
        out.append(np.array([[a, b, x - a * c[0] - b * c[1]], [d, e, y - d * c[0] - e * c[1]], [0, 0, 1.0]]))
    return out


def _between(picture, outline, much):
    """The outline without what of the place shows between the thing's own parts."""
    h, w = picture.shape[:2]
    a = cv2.resize(outline, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
    p = picture.astype(np.float32) / 255
    k = 4
    small = lambda q: cv2.resize(q, (w // k, h // k), interpolation=cv2.INTER_AREA)
    s = max(h, w) / k * 0.02
    out = small((1 - a) ** 4)
    out = cv2.erode(out, np.ones((3, 3), np.uint8))
    # The place, carried on inward from around the thing.
    place, sure = np.zeros((*out.shape, 3), np.float32), np.zeros(out.shape, np.float32)
    for wide in (s, 2.5 * s, 7 * s):
        m = cv2.GaussianBlur(out, (0, 0), wide)
        c = cv2.GaussianBlur(small(p) * out[..., None], (0, 0), wide) / np.maximum(m, 1e-4)[..., None]
        new = np.clip(m / 0.03, 0, 1) * (1 - sure)
        place, sure = place + c * new[..., None], sure + new
    place /= np.maximum(sure, 1e-3)[..., None]
    # The thing's own colour: what in it is least like the place.
    off = np.linalg.norm(small(p) - place, axis=2)
    own = small(a) * off**3 + 1e-9
    thing = (
        cv2.GaussianBlur(small(p) * own[..., None], (0, 0), 1.6 * s) / cv2.GaussianBlur(own, (0, 0), 1.6 * s)[..., None]
    )
    place, thing = (cv2.resize(q, (w, h)) for q in (place, thing))
    way = thing - place
    far = (way**2).sum(2)
    like = ((p - place) * way).sum(2) / np.maximum(far, 1e-4)
    like = np.clip((like - 0.12) / 0.6, 0, 1)
    told_apart = np.clip((np.sqrt(far) - 0.12) / 0.15, 0, 1) * much
    return (a * (1 - told_apart + told_apart * like) * 255).round().astype(np.uint8)


def _everyone(pictures, larger=None):
    """People anywhere in the picture, near and far. Looked at from afar the small ones in the back are not seen, and words
    would lie over their feet; so every part is also looked at closely. That tells where somebody is, not yet where they
    end: a look has its own sides, and cuts a leg off. Everybody found is then looked at once more by themselves."""
    from clipen.painting import silhouette

    h, w = pictures[0].shape[:2]
    side = min(h, w)

    def parts(share, lap):
        s = round(side * share)
        down = np.linspace(0, h - s, max(1, round(h / s * lap))).astype(int)
        across = np.linspace(0, w - s, max(2, round(w / s * lap))).astype(int)
        return [(int(x), int(y), int(x) + s, int(y) + s) for y in down for x in across]

    def soft(box, much):
        x0, y0, x1, y1 = box
        return np.outer(np.hanning(y1 - y0 + 2)[1:-1], np.hanning(x1 - x0 + 2)[1:-1]).astype(np.float32) ** much

    far = [(0, 0, w, h), *parts(1.0, 1.6), *parts(0.6, 1.8)]
    near = [*parts(0.45, 1.6), *parts(0.3, 1.6)]

    def there(n):
        total, weight = np.zeros((h, w), np.float32), np.full((h, w), 1e-3, np.float32)
        for box in far:
            x0, y0, x1, y1 = box
            much = (soft(box, 0.5) + 0.02) * (w / (x1 - x0))
            total[y0:y1, x0:x1] += much * silhouette._asked(pictures[n], box)
            weight[y0:y1, x0:x1] += much
        total /= weight
        first, second = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
        for box in near:
            x0, y0, x1, y1 = box
            one = silhouette._asked(pictures[n], box)
            sure = np.clip((one - 0.25) / 0.5, 0, 1) * np.clip(soft(box, 0.3) * 1.6, 0, 1)
            a, b = first[y0:y1, x0:x1], second[y0:y1, x0:x1]
            second[y0:y1, x0:x1] = np.maximum(b, np.minimum(a, sure))
            first[y0:y1, x0:x1] = np.maximum(a, sure)
        # What only one of the close looks takes for somebody is as often a shadow or a post.
        return np.maximum(total, np.clip(second * 1.25, 0, 1))

    every = lambda step: sorted({*range(0, len(pictures), step), len(pictures) - 1})
    keys = every(3)
    rough = silhouette.between(pictures, silhouette.borne_out(pictures, {n: there(n) for n in every(6)}))
    made = {}
    for n in keys:
        shape, fine = rough[n], larger(n) if larger else None
        for _ in range(2):
            shape = silhouette.each_body(pictures[n], shape, fine)
        made[n] = shape
    return silhouette.between(pictures, silhouette.borne_out(pictures, made, bodies=True))
