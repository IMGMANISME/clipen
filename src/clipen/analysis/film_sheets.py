"""Pictures of a finished film laid out for an AI to read: every shot, every doubtful join, and the words up close.

An AI sees no moving picture, so what it can learn from a film is decided by which stills it is handed and how they
are labelled. The times on them are the measured ones, so what it says about a picture can be set beside a number.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from clipen.projects import ProjectError

# The one-off question takes eight pictures and 8 MB in all.
MOST_SHEETS = 8
_BUDGET = 7 * 1024 * 1024
_WIDE = 1480
_MOST_SHOTS = 56
_LABEL = 18


def _stills(path, fps, times, side, folder, cancel):
    """One small picture for each time, read in a single pass: {frame number: file}."""
    frames = sorted({max(0, round(t * fps)) for t in times})
    found, folder = {}, Path(tempfile.mkdtemp(dir=folder))
    # A film of many shots asks for hundreds of moments; one filter line holds only so many.
    for start in range(0, len(frames), 120):
        group = frames[start : start + 120]
        chosen = "+".join(f"eq(n\\,{n})" for n in group)
        size = f"scale='if(gte(iw,ih),{side},-2)':'if(gte(iw,ih),-2,{side})':flags=area,setsar=1"
        command = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-an"]
        command += ["-vf", f"fps={fps:.6f},select='{chosen}',{size}", "-fps_mode", "passthrough", "-q:v", "3"]
        subprocess.run([*command, str(folder / f"s{start}-%05d.jpg")], capture_output=True, timeout=900, check=False)
        if cancel is not None and cancel.is_set():
            raise ProjectError("reference_cancelled", "已停止。", status_code=409)
        made = sorted(folder.glob(f"s{start}-*.jpg"))
        # The last frames asked for may lie past the end of the film.
        found.update(zip(group, made))
    if not found:
        raise ProjectError("reference_film_invalid", "這個檔案沒有可以看的影片，請換一支影片檔。", status_code=422)
    return found


def _nearest(stills, fps, at):
    return stills[min(stills, key=lambda n: abs(n - at * fps))]


def _font(size=13):
    from PIL import ImageFont

    return ImageFont.load_default(size=size)


def _page(rows, columns, tile, per_group):
    """Groups of stills under one label each: rows is [(label, [files])]."""
    from PIL import Image, ImageDraw

    wide, high = tile
    group = per_group * (wide + 3) + 9
    lines = -(-len(rows) // columns)
    page = Image.new("RGB", (columns * group, lines * (high + _LABEL + 8)), "white")
    draw, font = ImageDraw.Draw(page), _font()
    for n, (label, files) in enumerate(rows):
        left, top = (n % columns) * group, (n // columns) * (high + _LABEL + 8)
        draw.text((left + 2, top + 1), label, fill="black", font=font)
        for k, file in enumerate(files):
            with Image.open(file) as still:
                page.paste(still.convert("RGB").resize((wide, high)), (left + k * (wide + 3), top + _LABEL))
    return page


def _pages(rows, tile, per_group, most, high=1080):
    columns = max(1, _WIDE // (per_group * (tile[0] + 3) + 9))
    each = max(1, high // (tile[1] + _LABEL + 8)) * columns
    return [_page(rows[a : a + each], columns, tile, per_group) for a in range(0, len(rows), each)][:most]


def _spread(items, most):
    """Evenly picked, first and last always in."""
    if len(items) <= most:
        return list(items)
    return [items[round(k * (len(items) - 1) / (most - 1))] for k in range(most)]


def doubtful(told: dict) -> list[dict]:
    """The joins a measure alone cannot settle, for the eye to say."""
    return [j for j in told["joins"] if j["kind"] == "slow" or j.get("maybe_same_shot")]


def study_sheets(path: Path, told: dict, folder: Path, cancel=None) -> list[dict]:
    """The pictures the AI learns from: [{path, shows}], as PNG files in the folder."""
    fps, film = told["film"]["fps"], told["film"]["seconds"]
    upright = told["film"]["height"] > told["film"]["width"]
    ratio = told["film"]["height"] / told["film"]["width"]
    shots = _spread(told["shots"], _MOST_SHOTS)
    joins = _spread(doubtful(told), 24)
    end = lambda s: s["from"] + s["seconds"]
    inside = lambda s: [s["from"] + s["seconds"] * k for k in (0.08, 0.5, 0.92)]
    near = [-0.4, -0.15, 0, 0.15, 0.4]
    # Words change inside a long shot, so a long one is looked at every second and a half.
    closer = []
    for shot in told["shots"]:
        count = max(1, min(8, round(shot["seconds"] / 1.5)))
        closer += [(shot, shot["from"] + shot["seconds"] * (k + 0.5) / count) for k in range(count)]
    closer = _spread(closer, 24)
    times = [t for s in shots for t in inside(s)] + [j["at"] + d for j in joins for d in near] + [t for _, t in closer]
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        small = _stills(path, fps, [min(max(t, 0), film - 1 / fps) for t in times], 480, scratch, cancel)
        pick = lambda t: _nearest(small, fps, min(max(t, 0), film - 1 / fps))
        tile = (118, round(118 * ratio)) if upright else (236, round(236 * ratio))
        rows = [(f"#{s['shot']}  {s['from']:.1f}-{end(s):.1f} s", [pick(t) for t in inside(s)]) for s in shots]
        pages = [(p, "each shot near its start, in its middle and near its end") for p in _pages(rows, tile, 3, 4)]
        if joins:
            said = lambda j: "slow join?" if j["kind"] == "slow" else f"same shot before and after? x{j['size_after']}"
            tile = (90, round(90 * ratio)) if upright else (138, round(138 * ratio))
            rows = [(f"{j['at']:.2f} s  {said(j)}", [pick(j["at"] + d) for d in near]) for j in joins]
            shows = "doubtful joins, from 0.4 s before to 0.4 s after"
            pages += [(p, shows) for p in _pages(rows, tile, 5, 1)]
        tile = (270, round(270 * ratio)) if upright else (480, round(480 * ratio))
        rows = [(f"#{s['shot']}  {t:.1f} s", [pick(t)]) for s, t in closer]
        shows = "larger stills, for words, drawn things and framing"
        pages += [(p, shows) for p in _pages(rows, tile, 1, MOST_SHEETS - len(pages))]
    each, made = _BUDGET // len(pages), []
    for number, (page, shows) in enumerate(pages, 1):
        target = folder / f"sheet-{number}.png"
        while True:
            # 256 colours keep words and shapes at a third of the size.
            page.quantize(256).save(target, optimize=False)
            if target.stat().st_size <= min(each, 1_900_000):
                break
            page = page.resize((page.width * 4 // 5, page.height * 4 // 5))
        made.append({"path": target, "shows": shows})
    return made


def _seen(picture) -> float:
    """How much there is to be seen in a picture: neither dark, nor blown out, nor blurred."""
    import numpy as np

    grey = np.asarray(picture.convert("L"), dtype=np.float32)
    lit = float(((grey > 20) & (grey < 240)).mean())
    lines = grey[1:-1, 1:-1] * 4 - grey[:-2, 1:-1] - grey[2:, 1:-1] - grey[1:-1, :-2] - grey[1:-1, 2:]
    return lit**2 * float(grey.std()) ** 0.5 * float(lines.var()) ** 0.5


def to_show(path: Path, fps: float, shots, folder: Path, cancel=None, side=960, most=6) -> tuple[list[bytes], int]:
    """(pictures a film can be known by, in its order; which of them says most): one from the middle of a shot, the clearest few."""
    from PIL import Image

    end = shots[-1]["from"] + shots[-1]["seconds"] - 1 / fps
    middles = [min(s["from"] + s["seconds"] / 2, end) for s in _spread(shots, 2 * most)]
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        found = []
        for _, file in sorted(_stills(path, fps, middles, side, scratch, cancel).items()):
            with Image.open(file) as picture:
                found.append((_seen(picture), file.read_bytes(), picture.convert("RGB").resize((32, 32))))
    kept = []
    for n in sorted(range(len(found)), key=lambda n: found[n][0], reverse=True):
        # A film that comes back to a scene is not known any better by a second picture of it.
        if len(kept) < most and not any(_alike(found[n][2], found[k][2]) for k in kept):
            kept.append(n)
    order = sorted(kept)
    return [found[n][1] for n in order], order.index(kept[0])


def _alike(one, other) -> bool:
    from PIL import ImageChops, ImageStat

    return max(ImageStat.Stat(ImageChops.difference(one, other)).mean) < 8


def overview(path: Path, told: dict, target: Path, cancel=None, most=20) -> Path:
    """One picture of the whole film, a still for each shot in order: small enough to lay beside another film's."""
    fps, film = told["film"]["fps"], told["film"]["seconds"]
    ratio = told["film"]["height"] / told["film"]["width"]
    shots = _spread(told["shots"], most)
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        middles = [min(s["from"] + s["seconds"] / 2, film - 1 / fps) for s in shots]
        stills = _stills(path, fps, middles, 320, scratch, cancel)
        wide = 180 if ratio <= 1 else 90
        rows = [(f"#{s['shot']} {s['seconds']:.1f}s", [_nearest(stills, fps, t)]) for s, t in zip(shots, middles)]
        columns = 5 if ratio <= 1 else 10
        _page(rows, columns, (wide, round(wide * ratio)), 1).save(target, quality=86)
    return target
