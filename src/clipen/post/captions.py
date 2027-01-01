"""The film's captions, set the way words are drawn into the picture: the same numbers, the same movements.

A design is a few of the settings of ``drawn`` and what a line needs beside them; every line of the film is laid out with
it, broken where it has to be, and kept as one picture for each moment it looks different."""

from __future__ import annotations

import base64
import hashlib
import json
import math
from functools import lru_cache

import cv2
import numpy as np

from clipen import on_disk

from . import drawn
from .edited import FONT
from .ways import colour

# Signs that do not begin a line, and those that do not end one.
_NOT_FIRST, _NOT_LAST = set("，。、！？；：）」』】》〉…ー々,.!?;:)]}%"), set("（「『【《〈([{$")
_LETTERS = 14
# How tall a line is, of the picture, where the design does not say.
SIZE = 0.05
_VERSION = 1
# Tried first when a line has letters the design's own typeface lacks: plain ones.
_COMPLETE = ("Noto Sans TC", "Noto Sans JP", "Zen Maru Gothic", "Clipen Iansui")


def lines(text, font, weight, spacing, size, wide):
    """The words broken so that no line is wider than wide (in letters), and none is left with a letter or two."""

    def across(row):
        glyphs, boxes = drawn.laid(row, font, weight, spacing, 1.0, False, "left")
        return (boxes[0][2] - boxes[0][0]) / 100 if row.strip() else 0

    out = []
    for piece in text.split("\n"):
        piece = piece.strip()
        if not piece:
            continue
        whole = across(piece)
        count = max(1, math.ceil(whole / wide))
        while True:
            rows = _broken(piece, across, whole / count * 1.04 if count > 1 else wide, wide)
            if len(rows) <= count and all(across(r) <= wide * 1.001 for r in rows) or count > 6:
                break
            count += 1
        out += rows
    return out


def _broken(text, across, aim, most):
    rows, row = [], ""
    steps = _steps(text)
    for n, step in enumerate(steps):
        if row and across((row + step).rstrip()) > (aim if across(row.rstrip()) >= aim * 0.75 else most):
            rows.append(row.rstrip())
            row = step.lstrip()
        else:
            row += step
    return [*rows, row.rstrip()] if row.strip() else rows


def _steps(text):
    """The text in pieces that stay whole: a word, a number, one Chinese letter with the signs that belong to it."""
    steps, word = [], ""
    for c in text:
        wide = ord(c) > 0x2E80
        if c.isspace():
            steps.append(word + c)
            word = ""
        elif wide:
            if word and word[-1] not in _NOT_LAST:
                steps.append(word)
                word = ""
            if c in _NOT_FIRST and steps and not steps[-1].endswith(" "):
                steps[-1] += c
            elif c in _NOT_LAST:
                word += c
            else:
                steps.append(word + c)
                word = ""
        else:
            if c in _NOT_FIRST and not word and steps and not steps[-1].endswith(" "):
                steps[-1] += c
            else:
                word += c
    return [*steps, word] if word else steps


def _line(design, text, emphasis, duration, fps, W, H):
    said = design["drawn"]
    font, weight, size = said.get("font", FONT), float(said.get("weight", 400)), float(said.get("size", SIZE))
    spacing = float(said.get("spacing", 0))
    if drawn.lacks(font, text):
        # A line of what was really said must show: all of it in another typeface rather than none of it.
        font = next(
            (
                name
                for name in (*_COMPLETE, *drawn.complete(text))
                if name in drawn.FONTS and not drawn.lacks(name, text)
            ),
            font,
        )
    # A tall film is held in the hand: its words are measured by its shorter side.
    em = size * min(W, H * 1.0) if H > W else size * H
    rows = lines(text, font, weight, spacing, size, float(said.get("width", 0.84)) * W / em)
    words = "\n".join(rows) or " "
    # A tall film is watched where buttons cover its lowest fifth.
    y = float(said.get("y", 0.76 if H > W * 1.5 else 0.9))
    leading = float(said.get("leading", 1.3))
    letters = sum(not c.isspace() for c in words)
    one = {
        "text": words,
        "font": font,
        "weight": weight,
        "size": em / H,
        "spacing": spacing,
        "leading": leading,
        "x": float(said.get("x", 0.5)),
        "y": y - (len(rows) - 1) * leading * em / H / (1 if y > 0.6 else 2 if y > 0.4 else 1e9),
        "colour": said.get("colour", "#ffffff"),
        "outline": said.get("outline", 0),
        "opacity": said.get("opacity", 1),
    }
    if len(rows) > 1:
        # drawn sets lines around their middle; the last one stays where a single one stands.
        one["y"] += (len(rows) - 1) * leading * em / H / 2
    for name in ("enter", "leave"):
        if end := said.get(name):
            each = float(end.get("each", 0.045))
            one[name] = {**end, "each": each * min(1.0, _LETTERS / max(1, letters))}
    made = drawn.Drawn(one, duration / fps, fps, "captions")
    if emphasis and said.get("strong"):
        made.strong = _marked(words, emphasis), colour(said["strong"])
    return made


def _marked(words, emphasis):
    """Which letters, counted without the spaces, belong to a word that is stressed."""
    plain = [(n, c) for n, c in enumerate(words) if not c.isspace()]
    text = "".join(c for _, c in plain)
    found = set()
    for word in emphasis:
        word = "".join(str(word).split())
        at = text.find(word) if word else -1
        while at >= 0:
            found.update(range(at, at + len(word)))
            at = text.find(word, at + len(word))
    return found


def picture(design, text, emphasis, duration, fps, W, H, n):
    """One frame of a line, see-through, as blue, green, red and cover."""
    said, one = design["drawn"], _line(design, text, emphasis, duration, fps, W, H)
    whole = drawn.layer([(one, (n + 0.5) / fps, None, (W, H))], W, H)
    em = one.size(0) * H
    out = np.zeros((H, W, 4), np.uint8)
    x, y, w, h = cv2.boundingRect(whole[..., 3])
    if not w or not h:
        return out
    m = round(em * 0.6) + 2
    part = np.s_[max(0, y - m) : y + h + m, max(0, x - m) : x + w + m]
    out[part] = _edged(whole[part].astype(np.float32) / 255, said, em)
    return out


def _edged(made, said, em):
    cover = made[..., 3]
    H, W = cover.shape
    under, tint = np.zeros((H, W), np.float32), np.zeros(3, np.float32)
    if shadow := float(said.get("shadow", 0)):
        soft = cv2.GaussianBlur(cover, (0, 0), max(0.8, em * 0.12))
        under = (
            np.clip(np.maximum(soft * 1.6, cv2.GaussianBlur(cover, (0, 0), max(0.6, em * 0.04)) * 1.2), 0, 1) * shadow
        )
    colour_in, cover_all = made[..., :3], cover
    if edge := float(said.get("edge", 0)):
        r = max(1, round(edge * em))
        wide = cv2.dilate(cover, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        wide = cv2.GaussianBlur(wide, (0, 0), 0.6)
        c = np.float32(colour(said.get("edge_colour", "#101014")))
        colour_in = made[..., :3] + c * (wide * (1 - cover))[..., None]
        cover_all = cover + wide * (1 - cover)
    whole = cover_all + under * (1 - cover_all)
    rgb = (colour_in + tint * (under * (1 - cover_all))[..., None]) / np.maximum(whole, 1e-4)[..., None]
    out = np.dstack([rgb[..., ::-1], whole])
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)


# As pictures on disk, where the film is put together from them


def page(design, text, emphasis, delivery):
    """What stands for a line where a page of a free design would."""
    return {
        "component_id": "custom",
        "caption": {"design": design, "text": text, "emphasis": list(emphasis or ())},
        "x": 0,
        "y": 0,
    }


def is_line(profile):
    return "caption" in profile and "design" in (profile.get("caption") or {})


def frames(timeline, item, profile, wanted):
    from clipen.rendering import custom_components

    from .recipe import fonts

    line = profile["caption"]
    design, fps = line["design"], timeline.frame_rate.numerator / timeline.frame_rate.denominator
    duration, W, H = item.duration_frames, timeline.width, timeline.height
    key = hashlib.sha256(
        json.dumps([_VERSION, "line", line, fps, duration, W, H], sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:32]
    folder = custom_components.cache_root() / key
    paths = {n: folder / f"f{n:05d}.png" for n in sorted({min(max(0, int(n)), duration - 1) for n in wanted})}
    custom_components._use(folder)
    missing = [n for n, path in paths.items() if not path.is_file()]
    if missing:
        import os
        import threading

        on_disk.folder(folder)
        with _guard():
            drawn.fonts(_faces(json.dumps(fonts(), sort_keys=True)))
            for n in missing:
                _, data = cv2.imencode(
                    ".png",
                    picture(design, line["text"], line["emphasis"], duration, fps, W, H, n),
                    (cv2.IMWRITE_PNG_COMPRESSION, 1),
                )
                partial = paths[n].with_suffix(f".{threading.get_ident()}.part")
                partial.write_bytes(data.tobytes())
                os.replace(partial, paths[n])
    return paths


@lru_cache(maxsize=1)
def _guard():
    import threading

    return threading.RLock()


@lru_cache(maxsize=2)
def _faces(text):
    return json.loads(text)


def live(timeline, item, profile):
    """The same pictures as a page the browser can play, for a person changing the words."""
    from clipen.rendering import custom_components

    design, duration = profile["caption"]["design"], item.duration_frames
    turns = [custom_components.caption_frame(design, duration, n) for n in range(duration)]
    paths = frames(timeline, item, profile, turns)
    pictures = {
        n: "data:image/png;base64," + base64.b64encode(paths[n].read_bytes()).decode() for n in sorted(set(turns))
    }
    html = (
        "<style>html,body{margin:0;background:transparent}img{position:absolute;inset:0;width:100%;height:100%}</style>"
        f"<img alt='' id='it'><script>const all={json.dumps(pictures)},turns={json.dumps(turns)},it=document.getElementById('it');"
        "window.clipenFrame=async(n)=>{it.src=all[turns[Math.max(0,Math.min(turns.length-1,n))]];try{await it.decode()}catch{}}</script>"
    )
    return {"component_id": "custom", "html": html, "look": None, "x": 0, "y": 0}
