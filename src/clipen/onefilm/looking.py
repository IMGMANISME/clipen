"""What the AI is shown: clips up close, with lines to read places off, and the film it made, with what was measured in it."""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from . import paper
from .book import PAGE, laid
from .faces import lacking
from .trembling import trembling


def ruled(picture):
    """Lines at every tenth of the picture, for saying where something is."""
    out = picture.copy()
    h, w = out.shape[:2]
    for k in range(1, 10):
        x, y = round(w * k / 10), round(h * k / 10)
        for a, b in (((x, 0), (x, h)), ((0, y), (w, y))):
            cv2.line(out, a, b, (0, 0, 0), 1)
            cv2.line(out, tuple(np.add(a, 1)), tuple(np.add(b, 1)), (255, 255, 255), 1)
        for text, at in ((f".{k}", (x + 2, 11)), (f".{k}", (2, y - 2))):
            cv2.putText(out, text, at, cv2.FONT_HERSHEY_SIMPLEX, 0.36, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(out, text, at, cv2.FONT_HERSHEY_SIMPLEX, 0.36, (80, 255, 255), 1, cv2.LINE_AA)
    return out


def closer(shelf, asked, folder):
    """asked: [(clip, from, to, how many)]. Pages of larger pictures with lines on them."""
    tiles = []
    tall = all(shelf.clips[c].height > shelf.clips[c].width for c, *_ in asked)
    columns = 5 if tall else 3
    wide = PAGE // columns

    def one(row):
        clip, a, b, count = row
        source = shelf.clips[clip]
        frames = shelf.whole(source, width=min(source.width, wide if tall or source.width >= source.height else wide * 9 / 16), look=True)
        if source.still:
            shelf.need(frames, [0], few=True)
            return [(clip, None, ruled(cv2.imdecode(np.fromfile(str(frames.path(0)), np.uint8), cv2.IMREAD_COLOR)), True)]
        a, b = max(0.0, a), min(source.seconds - 0.05, b)
        times = [a + (b - a) * (k / (count - 1) if count > 1 else 0.5) for k in range(count)]
        places = [min(frames.frames - 1, int(t * float(frames.rate) + 0.01)) for t in times]
        shelf.need(frames, places, few=True)
        return [(clip, t, ruled(cv2.imdecode(np.fromfile(str(frames.path(n)), np.uint8), cv2.IMREAD_COLOR)), k == 0) for k, (t, n) in enumerate(zip(times, places))]

    with ThreadPoolExecutor(6) as pool:
        for some in pool.map(one, asked):
            tiles += some
    return laid(tiles, Path(folder), columns, ratio=16 / 9 if tall else 9 / 16)


def moments(film, most=96):
    """The seconds of the film worth seeing: into, in and out of every shot, every change, every layer once it stands."""
    wanted = set()
    for n, shot in enumerate(film.shots):
        a, b = shot.at, shot.at + shot.seconds
        inside = max(1, round(shot.seconds / 0.9))
        wanted |= {round(a + (b - a) * (k + 0.5) / inside, 3) for k in range(inside)}
        if shot.join:
            half = shot.join.get("seconds", 0.6) / 2
            wanted |= {round(a + half * k, 3) for k in (-0.45, 0, 0.45)}
        for layer in shot.layers:
            long = layer.seconds or shot.seconds - layer.start
            wanted.add(round(a + layer.start + min(long * 0.6, max(0.0, long - 0.1)), 3))
    for layer in film.over:
        long = layer.seconds or film.seconds - layer.start
        wanted.add(round(layer.start + long * 0.6, 3))
    frames = sorted({min(round(film.seconds * film.fps) - 1, max(0, round(t * film.fps))) for t in wanted})
    # Two pictures a tenth of a second apart outside a join say the same.
    kept = []
    joins = [(s.at - s.join.get("seconds", 0.6) / 2, s.at + s.join.get("seconds", 0.6) / 2) for s in film.shots if s.join]
    for f in frames:
        t = f / film.fps
        if kept and f - kept[-1] < 0.25 * film.fps and not any(a <= t <= b for a, b in joins):
            continue
        kept.append(f)
    while len(kept) > most:
        kept = kept[::2] if len(kept) > 2 * most else [f for k, f in enumerate(kept) if k % 4 != 3]
    return kept


def shown(maker, made, folder, frames=None, columns=None):
    """(pages of the film's pictures, what was measured to be off, what of it is broken: {shot or "": lines})"""
    film = made.film
    frames = frames or moments(film)
    only = {maker.where(made, f)[0] for f in frames}
    tiles, before = [], None
    pictures = {}
    clear = {}
    with ThreadPoolExecutor(2) as pool:
        # Edges are measured over every frame while the pictures are made.
        edges = pool.submit(_behind, maker, made, only)
        for f, picture in zip(frames, maker.frames(made, frames)):
            n, k = maker.where(made, f)
            _stands_out(made, n, k / film.fps, picture, clear)
            tiles.append((film.shots[n].name, f / film.fps, picture.copy(), n != before))
            pictures[f] = float(picture.mean())
            before = n
        tall = film.height > film.width
        pages = laid(tiles, Path(folder), columns or (6 if tall else 4), ratio=16 / 9 if tall else 9 / 16, most=1500)
        told, trembles = edges.result()
    of = {l.name: film.shots[n].name if n is not None else "" for _, l, n, *_ in made.layers}
    own = {l.name for _, l, *_ in made.layers if l.said.get("type")}
    broken = [(of.get(t.split(":")[0], ""), f"the page says of {t}") for t in made.trouble]
    dark = [f for f, light in pictures.items() if light < 3]
    broken += [(film.shots[maker.where(made, f)[0]].name, f"black at {f / film.fps:.1f} s") for f in dark[:8]]
    broken += words(maker, made)
    broken += [(of.get(name, ""), f'"{name}" 「{text[:14]}」 sinks into what is behind it: it differs from it by {by:.0f} of 255. Another tone or a calmer place') for (name, text), by in clear.items() if by < SINKS and name not in own]
    broken += trembles
    quiet = [("", line) for line in _quiet(film, maker.book.get("songs") or {})]
    found = {}
    for shot, line in [*broken, *quiet]:
        found.setdefault(shot, []).append(line)
    return pages, [*made.notes, *(line for _, line in broken), *_marks(made), *told, *_again(film, maker.clips), *(line for _, line in quiet)], found


SINKS = 26


def _stands_out(made, n, t, picture, clear):
    """How much each word differs from what is right around it, at the moment it does so most."""
    from clipen.post.drawn import layer

    piece, (H, W) = made.films[n], picture.shape[:2]
    names = [r["name"] for r in made.said[n]["shots"]]
    own = piece.shots[names.index(made.film.shots[n].name)]
    numbers = {made.sheets.layers[number]["folder"]: number for number, *_ in made.layers}
    colours = picture.astype(np.float32)
    for one in [*(d for d in piece.drawn if d.shot is own), *piece.over]:
        local = one.there(t - one.start)
        if local is None or not (rows := made.sheets.said(numbers[one.folder]).get(f"{int(local * one.rate + 0.5):05d}.png")):
            continue
        place, frame = piece._place(one, t)
        cover = layer([(one, local, place, frame)], W, H)[..., 3]
        for text, x, y, w, h, _, see, *_ in rows:
            if see < 0.85:
                continue
            box = np.array([[x, y, 1], [x + w, y, 1], [x + w, y + h, 1], [x, y + h, 1]]) * [frame[0], frame[1], 1]
            at = (place @ box.T)[:2] / (place @ box.T)[2]
            r = max(3, round(0.008 * W))
            (l, u), (e, d) = np.floor(at.min(1)).astype(int) - 2 * r, np.ceil(at.max(1)).astype(int) + 2 * r
            l, u, e, d = max(0, l), max(0, u), min(W, e), min(H, d)
            if e - l < 8 or d - u < 8:
                continue
            lies, there = cover[u:d, l:e], colours[u:d, l:e]
            ink = lies > 178
            around = (cv2.dilate(ink.astype(np.uint8), np.ones((2 * r + 1,) * 2, np.uint8)) > 0) & (lies < 13)
            if ink.sum() < 30 or around.sum() < 30:
                continue
            k = (4 * r + 1,) * 2
            base = cv2.blur(np.where(around[..., None], there, 0), k) / np.maximum(cv2.blur(around.astype(np.float32), k), 1e-3)[..., None]
            by = float(np.median(np.sqrt(((there - base) ** 2).mean(axis=2))[ink]))
            clear[one.name, text] = max(clear.get((one.name, text), 0), by)


def words(maker, made):
    """Words that leave the picture, are too small to read, or stand too short, by what the page measured."""
    film, found, seen, faces = made.film, [], defaultdict(list), {}
    where = {str(made.sheets.layers[number]["folder"]): (number, layer, n, first, count) for number, layer, n, first, count in made.layers}
    for number, *_ in where.values():
        for file, rows in made.sheets.said(number).items():
            for text, x, y, w, h, high, see, family, *_ in rows:
                seen[number, text].append((int(Path(file).stem), x, y, w, h, high, see))
                faces[number, text] = family
    for (number, text), rows in seen.items():
        _, layer, n, first, count = next(v for v in where.values() if v[0] == number)
        clear = [r for r in rows if r[6] > 0.85]
        # What the person set by hand is theirs: they see it, and are told where it leaves the picture.
        if not clear or layer.said.get("type"):
            continue
        name = f'"{layer.name}" 「{text[:14]}」'
        shot = film.shots[n].name if n is not None else ""
        family, lacks = lacking(faces[number, text], text)
        if lacks:
            found.append((shot, f'{name}: the font "{family}" has no {lacks}; another font stands in for them'))
        stuck = layer.said.get("stick")
        k, x, y, w, h, high, _ = clear[len(clear) // 2]
        at = (first + k) / film.fps
        # The box of a line is higher than its letters.
        if not stuck and (x < -0.005 or y < -0.14 * h or x + w > 1.005 or y + h > 1 + 0.14 * h):
            found.append((shot, f"{name} runs out of the picture at {at:.1f} s ({max(0, -x) + max(0, x + w - 1):.2f} of its width, {max(0, -y) + max(0, y + h - 1):.2f} of its height)"))
        if not layer.said.get("flat") and high * (film.height / min(film.width, film.height)) < 0.021:
            found.append((shot, f"{name} is {high * film.height:.0f} px high of {film.height}: too small to read on a phone"))
    return found[:14]


def _marks(made):
    found = []
    for (n, name), facts in made.facts.items():
        if facts.get("frames") and facts.get("lost", 0) > 0.12 * facts["frames"]:
            found.append(f'{made.film.shots[n].name}: "{name}" was lost in {100 * facts["lost"] / facts["frames"]:.0f}% of its frames; what follows it stands still there')
    return found


def _behind(maker, made, only):
    """(what can be told of what stands behind somebody or lies on something, where an edge trembles: (shot, line))"""
    jobs = [(layer, n, first, count) for _, layer, n, first, count in made.layers if n in only]
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(lambda j: _one_behind(maker, made, *j), jobs))
    return [line for told, _ in rows for line in told], [one for _, some in rows for one in some]


def _one_behind(maker, made, layer, n, first, count):
    from clipen.editing import post_checks
    from clipen.post.engine import Film

    film, rate, told, name = made.film, made.film.fps, [], made.film.shots[n].name
    if not (layer.said.get("behind") or layer.said.get("flat")):
        return [], []
    # Its own, since what a film keeps at hand is not made for several at once.
    piece = Film(made.said[n], made.scale)
    one = next((d for d in piece.drawn if d.name == layer.name and (d.behind or layer.said.get("flat"))), None)
    begins = round(film.shots[n].at * rate)
    frames = [f for f in range(first, first + count) if f - begins < round(film.shots[n].seconds * rate)]
    if one is None or len(frames) < 7:
        return [], []
    # Its frames are here already where there are several of them; the others are drawn as they are asked for.
    maker.ready(made, frames, False)
    what = f'{name}, "{layer.name}"'
    looks = [v for f in frames[:: max(1, len(frames) // 8)] if (v := post_checks._look(piece, one, f - begins, 2)) is not None]
    if over := post_checks._crossed(one, looks, rate):
        at = over["passes_over_it"].split(" s of the shot")[0].removeprefix("At ")
        told.append(f"{what}: at {at} s of the shot something passes over the place it lies on, and it lies on top of it. Look there; a freer place, or another second")
    if not one.behind:
        return told, []
    most = max((float(v["cover"].sum()) for v in looks), default=0)
    full = [v for v in looks if v["cover"].sum() > 0.6 * most > 12]
    if full:
        share = max(float(v["free"].sum() / v["cover"].sum()) for v in full)
        if share < post_checks.SEEN:
            told.append(f"{what}: whatever stands in front leaves never more than {share:.0%} of it free; can it still be read?")
    shot, (W, H) = one.shot, piece.size
    fronts, covers = [], []
    for f in frames:
        t = (f - begins) / rate
        fronts.append(piece._matte(shot, one.behind, t, shot.camera(t), W, H))
        covers.append(piece._layer([one], t, None, W, H)[..., 3] > 100)
    if bad := trembling(fronts, covers):
        at = f"{(frames[bad[0]] - begins) / rate:.1f} to {(frames[bad[-1]] - begins) / rate:.1f} s of the shot"
        return told, [(name, f"{what}: from {at} the edge of who stands in front of it trembles when the film plays. This shot is not one to cut somebody out of: put it where it covers nobody")]
    return told, []


def _again(film, clips):
    """The same stretch of footage twice, or the same photo."""
    used, found = [], []
    for shot in film.shots:
        clip = shot.said.get("clip")
        if not clip:
            continue
        a = float(shot.said.get("from", 0))
        for other, c, x, y in used:
            if c == clip and clips[clip].still:
                found.append(f"{other} and {shot.name} show the same photo {clip}")
            elif c == clip and a < y - 0.2 and a + shot.seconds > x + 0.2:
                found.append(f"{other} and {shot.name} show the same seconds of {clip}")
        used.append((shot.name, clip, a, a + shot.seconds))
    return found


def _quiet(film, songs):
    """Where nothing is heard although there is a song: one that is shorter than the film ends before it."""
    heard = [(s.at, s.at + s.seconds) for s in film.shots if paper.number(s.said.get("sound", 0), "sound", 0, 4)]
    for said in film.music:
        at, long = float(said.get("at", 0)), float((songs.get(said.get("song")) or {}).get("analyzed_seconds") or 1e9)
        heard.append((at, min(float(said.get("to", film.seconds)), at + max(0, long - float(said.get("from", 0))))))
    found, until = [], 0.0
    for a, b in [*sorted(heard), (film.seconds, film.seconds)]:
        if songs and a > until + 1:
            found.append(f"nothing is heard from {until:.1f} to {a:.1f} s")
        until = max(until, b)
    if found and film.music:
        found[-1] += ". A song that ends too soon can go on with a second <music> that begins on one of its beats"
    return found
