"""Words and shapes: laid out, brought in, moved and taken away by the same ways as everything else."""

import functools
import random
import re
from pathlib import Path

import numpy as np
import skia

from . import edited
from .ways import Unclear, Way, ease

# Where each typeface's file is, by the name it goes by. Whoever starts the drawing fills this in.
FONTS = {}


def fonts(files):
    FONTS.clear()
    FONTS.update(files)
    for kept in (_face, _glyph, laid):
        kept.cache_clear()


@functools.lru_cache(maxsize=40)
def _face(name, weight):
    if name not in FONTS:
        raise Unclear(
            f'font "{name}" is not here. There are: {", ".join(sorted(FONTS))}. get_font fetches others by name'
        )
    import uharfbuzz as hb

    # Read here: on Windows the shaper cannot open a path with Chinese in it.
    face = hb.Face(hb.Blob(Path(FONTS[name]).read_bytes()))
    font = hb.Font(face)
    if any(axis.tag == "wght" for axis in face.axis_infos):
        font.set_variations({"wght": float(weight)})
    return font, face.upem


@functools.lru_cache(maxsize=1500)
def _glyph(name, weight, glyph):
    """A letter's outline at 100 to the em, y down. Taken from the shaper, so that every weight of a typeface is there."""
    import uharfbuzz as hb

    font, upem = _face(name, weight)
    k, path, take = 100 / upem, skia.Path(), hb.DrawFuncs()
    take.set_move_to_func(lambda x, y, _: path.moveTo(x * k, -y * k))
    take.set_line_to_func(lambda x, y, _: path.lineTo(x * k, -y * k))
    take.set_quadratic_to_func(lambda a, b, x, y, _: path.quadTo(a * k, -b * k, x * k, -y * k))
    take.set_cubic_to_func(lambda a, b, c, d, x, y, _: path.cubicTo(a * k, -b * k, c * k, -d * k, x * k, -y * k))
    take.set_close_path_func(lambda _: path.close())
    font.draw_glyph(glyph, take, None)
    # A letter built of overlapping strokes is one shape, or its outline would show them.
    whole = skia.Simplify(path)
    return whole if whole is not None and not whole.isEmpty() else path


def lacks(font, text):
    """The letters of a text that a typeface does not have."""
    shaper, _ = _face(font, 400)
    return [c for c in dict.fromkeys(text) if not c.isspace() and not shaper.get_nominal_glyph(ord(c))]


def complete(text):
    """The typefaces here that have every letter of a text."""
    return [name for name in FONTS if not lacks(name, text)]


def _without(font, text):
    others = complete(text)
    return f'font "{font}" has no {" ".join(lacks(font, text))}. ' + (
        f"These have all of it: {', '.join(others[:8])}"
        if others
        else "None that is here has all of it; get_font fetches others"
    )


@functools.lru_cache(maxsize=60)
def laid(text, font, weight, spacing, leading, vertical, align):
    """Glyphs with their places, in ems of 100: [(path, x, y, advance, letter, word, line)], and the lines' boxes."""
    import uharfbuzz as hb

    shaper, upem = _face(font, weight)
    out, boxes, letter, word = [], [], 0, 0
    lines = text.split("\n")
    high = min(100.0, shaper.get_font_extents("ltr").ascender * 100 / upem)
    capital = shaper.get_glyph_extents(shaper.get_nominal_glyph(ord("H")) or 0)
    cap = capital.y_bearing * 100 / upem if capital and capital.y_bearing else 70.0
    wide_script = any(ord(c) > 0x2E80 for c in text)
    middle = 38.0 if wide_script else cap / 2
    for row, line in enumerate(lines):
        if vertical:
            y = 0.0
            for c in line:
                g = shaper.get_nominal_glyph(ord(c))
                if not g:
                    raise Unclear(_without(font, text))
                bounds = _glyph(font, weight, g).getBounds()
                out.append(
                    [_glyph(font, weight, g), -row * 100 * leading - bounds.centerX(), y + 88, 100, letter, word, row]
                )
                letter += 1
                y += 100 * (1 + spacing)
            boxes.append([-row * 100 * leading - 55, 0, -row * 100 * leading + 55, y])
            word += 1
            continue
        buffer = hb.Buffer()
        buffer.add_str(line)
        buffer.guess_segment_properties()
        hb.shape(shaper, buffer, {"kern": True, "liga": False})
        x, placed = 0.0, []
        for info, at in zip(buffer.glyph_infos, buffer.glyph_positions):
            c = line[info.cluster]
            if not info.codepoint and not c.isspace():
                raise Unclear(_without(font, text))
            if c.isspace():
                word += 1
            else:
                placed.append(
                    [
                        _glyph(font, weight, info.codepoint),
                        x + at.x_offset * 100 / upem,
                        row * 100 * leading,
                        at.x_advance * 100 / upem,
                        letter,
                        word,
                        row,
                    ]
                )
                letter += 1
            x += at.x_advance * 100 / upem + 100 * spacing
        word += 1
        x -= 100 * spacing
        shift = {"left": 0, "center": -x / 2, "right": -x}[align]
        for g in placed:
            g[1] += shift
        out += placed
        boxes.append([shift, row * 100 * leading - high, shift + x, row * 100 * leading + 26])
    if vertical:
        total = max(b[3] for b in boxes)
        lift = -total / 2
        side = (len(lines) - 1) * 50 * leading
        out = [(p, x + side, y + lift, a, *r) for p, x, y, a, *r in out]
        boxes = [[a + side, b + lift, c + side, d + lift] for a, b, c, d in boxes]
    else:
        lift = middle - (len(lines) - 1) * 50 * leading
        out = [(p, x, y + lift, a, *r) for p, x, y, a, *r in out]
        boxes = [[a, b + lift, c, d + lift] for a, b, c, d in boxes]
    return out, boxes


ARRIVE = {
    "by",
    "seconds",
    "each",
    "order",
    "ease",
    "clip",
    "x",
    "y",
    "scale",
    "turn",
    "blur",
    "opacity",
    "spacing",
    "wide",
}
SHAPES = ("line", "ring", "box", "path")


class Drawn:
    def __init__(self, said, length, fps, name):
        self.name, self.said, self.length = name, said, length
        self.is_text = "text" in said
        kinds = [k for k in SHAPES if k in said]
        if self.is_text + len(kinds) != 1:
            raise Unclear(f"{name}: give exactly one of text, {', '.join(SHAPES)}")
        self.shape = kinds[0] if kinds else None
        way = lambda k, d, low=None, high=None: Way(said.get(k, d), length, f"{name}.{k}", low, high)
        self.x, self.y = way("x", 0.5 if self.is_text else 0.0), way("y", 0.5 if self.is_text else 0.0)
        self.scale, self.turn, self.opacity = way("scale", 1, 0), way("turn", 0), way("opacity", 1, 0, 1)
        self.grown = float(said.get("grown", 1))
        self.size, self.spacing = way("size", 0.1, 0.005, 6), way("spacing", 0, -0.4, 4)
        self.colour, self.trim, self.trim_from = (
            way("colour", "#f6f1e7"),
            way("trim", 1, 0, 1),
            way("trim_from", 0, 0, 1),
        )
        self.thick, self.rough = way("thick", 0.004, 0, 0.5), way("rough", 0, 0, 1)
        self.outline = float(said.get("outline", 0))
        self.solid = bool(said.get("solid", not self.shape or self.shape == "box" and "thick" not in said))
        self.font, self.weight = said.get("font", edited.FONT), float(said.get("weight", 400))
        self.leading, self.align = float(said.get("leading", 1.15)), said.get("align", "center")
        if not 1 <= self.weight <= 1000:
            raise Unclear(f"{name}: weight goes from 100 (thin) to 900 (black)")
        if self.align not in ("left", "center", "right"):
            raise Unclear(f'{name}: align is left, center or right, not "{self.align}"')
        self.vertical = bool(said.get("vertical"))
        self.ends = [self._arrive(said.get(k), k) for k in ("enter", "leave")]
        if self.is_text:
            laid(said["text"], self.font, self.weight, 0.0, self.leading, self.vertical, self.align)

    def _arrive(self, said, which):
        if not said:
            return None
        if unknown := set(said) - ARRIVE:
            raise Unclear(
                f"{self.name}.{which}: {', '.join(sorted(unknown))} is not known. It takes {', '.join(sorted(ARRIVE))}"
            )
        by = said.get("by", "whole")
        if by not in ("whole", "letter", "word", "line", "draw"):
            raise Unclear(f'{self.name}.{which}.by is whole, letter, word, line or draw, not "{by}"')
        ease(said.get("ease", "out"), 0.5)
        moves = {k: float(said[k]) for k in ("x", "y", "scale", "turn", "blur", "spacing", "wide") if k in said}
        plain = not said.get("clip") and by != "draw"
        opacity = float(said.get("opacity", 0 if plain else 1))
        if opacity >= 1 and not moves and by != "draw":
            raise Unclear(
                f"{self.name}.{which}: nothing would be seen to happen. Give it x, y, scale, turn, blur or opacity to come from"
            )
        return {
            "by": by,
            "seconds": max(0.01, float(said.get("seconds", 0.6))),
            "each": float(said.get("each", 0.045)),
            "order": said.get("order", "forward"),
            "ease": said.get("ease", "out" if which == "enter" else "in"),
            "clip": bool(said.get("clip")),
            "opacity": opacity,
            **moves,
        }

    def _unit(self, end, letter, word, line, counts):
        by = end["by"]
        k, n = {"letter": (letter, counts[0]), "word": (word, counts[1]), "line": (line, counts[2])}.get(by, (0, 1))
        if end["order"] == "back":
            k = n - 1 - k
        elif end["order"] == "middle":
            k = abs(k - (n - 1) / 2)
        elif end["order"] == "random":
            order = list(range(n))
            random.Random(7 + n).shuffle(order)
            k = order[k]
        return k, n

    def _here(self, t, letter, word, line, counts):
        """How far away from its place a letter still is, or is again: [(share of the way left, end)]."""
        found = []
        for which, end in enumerate(self.ends):
            if not end:
                continue
            k, n = self._unit(end, letter, word, line, counts)
            if which == 0:
                p = (t - k * end["each"]) / end["seconds"]
                left = 1 - ease(end["ease"], p)
            else:
                last = self.length - end["seconds"] - (n - 1 if end["order"] != "middle" else (n - 1) / 2) * end["each"]
                left = ease(end["ease"], (t - last - k * end["each"]) / end["seconds"])
            if left:
                found.append((left, end))
        return found

    def there(self, t):
        """Its own second at t, or None when it is not there."""
        if (t < -1e-6 and not getattr(self, "before", False)) or (
            t > self.length - 1e-6 and not getattr(self, "after", False)
        ):
            return None
        return min(max(0.0, t), self.length)

    def moving(self, t, dt):
        """Whether anything of it moves by itself around t."""
        return any(
            end
            for end in self.ends
            if end and (t < end["seconds"] + 60 * end["each"] or t > self.length - end["seconds"] - 60 * end["each"])
        )

    def paint(self, canvas, t, frame):
        """Draws it at its own second t on a frame of this many pixels, through whatever the canvas is set to."""
        W, H = frame
        if not 0 <= t <= self.length + 1e-6:
            return
        r, g, b = self.colour.many(t)[:3]
        opacity = self.opacity(t)
        colour = lambda a: skia.Color4f(float(r), float(g), float(b), float(max(0, min(1, a))))
        canvas.save()
        if self.is_text:
            em = self.size(t) * H / 100
            canvas.translate(self.x(t) * W, self.y(t) * H)
            canvas.rotate(self.turn(t))
            k = self.scale(t) * self.grown * em
            canvas.scale(k, k)
            glyphs, boxes = laid(
                self.said["text"],
                self.font,
                self.weight,
                round(self.spacing(t), 4),
                self.leading,
                self.vertical,
                self.align,
            )
            counts = (
                (max(g[4] for g in glyphs) + 1, max(g[5] for g in glyphs) + 1, max(g[6] for g in glyphs) + 1)
                if glyphs
                else (1, 1, 1)
            )
            stressed, other = getattr(self, "strong", None) or ((), None)
            ink = lambda letter, a: (
                skia.Color4f(*map(float, other), float(max(0, min(1, a)))) if letter in stressed else colour(a)
            )
            for path, x, y, advance, letter, word, line in glyphs:
                away = self._here(t, letter, word, line, counts)
                a, blur, drawn = opacity, 0.0, None
                canvas.save()
                for left, end in away:
                    if end["clip"]:
                        l, top, rr, bottom = boxes[line]
                        canvas.clipRect(
                            skia.Rect.MakeLTRB(l - 40, top - 6, rr + 40, bottom + 4), skia.ClipOp.kIntersect, True
                        )
                cx, cy = x + advance / 2, y - 36
                canvas.translate(cx, cy)
                for left, end in away:
                    whole = end["by"] == "whole"
                    canvas.translate(
                        100 * left * end.get("x", 0) + (cx * left * end.get("wide", 0)), 100 * left * end.get("y", 0)
                    )
                    if end.get("turn"):
                        canvas.rotate(left * end["turn"])
                    if "scale" in end:
                        s = 1 + (end["scale"] - 1) * left
                        if whole:
                            canvas.translate(cx * (s - 1), cy * (s - 1))
                        canvas.scale(max(1e-3, s), max(1e-3, s))
                    a *= 1 + (end["opacity"] - 1) * left
                    blur += 100 * left * end.get("blur", 0)
                    if end["by"] == "draw":
                        drawn = 1 - left
                canvas.translate(-cx, -cy)
                paint = skia.Paint(AntiAlias=True)
                if edge := self.rough(t):
                    paint.setPathEffect(skia.DiscretePathEffect.Make(2.6, 1.5 * edge, 11 + letter))
                if blur > 0.3:
                    paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
                canvas.translate(x, y)
                if self.outline or drawn is not None:
                    paint.setStyle(skia.Paint.kStroke_Style)
                    paint.setStrokeWidth(100 * (self.outline or 0.012))
                    paint.setStrokeJoin(skia.Paint.kRound_Join)
                    paint.setColor4f(ink(letter, a))
                    if drawn is not None and drawn < 0.999:
                        _part(paint, 0, max(1e-4, drawn))
                    canvas.drawPath(path, paint)
                if not self.outline:
                    paint = skia.Paint(
                        AntiAlias=True, Color4f=ink(letter, a * (1 if drawn is None else max(0, drawn * 2 - 1)))
                    )
                    if edge:
                        paint.setPathEffect(skia.DiscretePathEffect.Make(2.6, 1.5 * edge, 11 + letter))
                    if blur > 0.3:
                        paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
                    canvas.drawPath(path, paint)
                canvas.restore()
            canvas.restore()
            return
        path = self._path(W, H, t)
        bounds = path.computeTightBounds()
        cx, cy = bounds.centerX(), bounds.centerY()
        canvas.translate(self.x(t) * W, self.y(t) * H)
        a, first, last, blur = opacity, self.trim_from(t), self.trim(t), 0.0
        s, turn, dx, dy = self.scale(t) * self.grown, self.turn(t), 0.0, 0.0
        for left, end in self._here(t, 0, 0, 0, (1, 1, 1)):
            dx, dy = dx + left * end.get("x", 0) * H, dy + left * end.get("y", 0) * H
            s *= 1 + (end.get("scale", 1) - 1) * left
            turn += left * end.get("turn", 0)
            a *= 1 + (end["opacity"] - 1) * left
            blur += left * end.get("blur", 0) * H
            if end["by"] == "draw":
                if end is self.ends[0]:
                    last = min(last, 1 - left)
                else:
                    first = max(first, left)
        canvas.translate(cx + dx, cy + dy)
        canvas.rotate(turn)
        canvas.scale(max(1e-3, s), max(1e-3, s))
        canvas.translate(-cx, -cy)
        paint = skia.Paint(AntiAlias=True, Color4f=colour(a))
        if blur > 0.5:
            paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
        if not self.solid:
            paint.setStyle(skia.Paint.kStroke_Style)
            paint.setStrokeWidth(max(0.6, self.thick(t) * H))
            paint.setStrokeCap(skia.Paint.kButt_Cap if self.shape == "box" else skia.Paint.kRound_Cap)
            if first > 0 or last < 1:
                if last - first < 1e-4:
                    canvas.restore()
                    return
                _part(paint, first, last)
        canvas.drawPath(path, paint)
        canvas.restore()

    def _path(self, W, H, t):
        said, path = self.said[self.shape], skia.Path()
        if self.shape == "line":
            points = [(x * W, y * H) for x, y in (said["points"] if isinstance(said, dict) else said)]
            if len(points) < 2:
                raise Unclear(f"{self.name}: a line needs at least two points")
            path.moveTo(*points[0])
            if isinstance(said, dict) and said.get("curve") and len(points) > 2:
                full = [points[0], *points, points[-1]]
                for a, b, c, d in zip(full, full[1:], full[2:], full[3:]):
                    path.cubicTo(
                        b[0] + (c[0] - a[0]) / 6,
                        b[1] + (c[1] - a[1]) / 6,
                        c[0] - (d[0] - b[0]) / 6,
                        c[1] - (d[1] - b[1]) / 6,
                        *c,
                    )
            else:
                for p in points[1:]:
                    path.lineTo(*p)
        elif self.shape == "ring":
            x, y = said["at"]
            radius = said["radius"] * H
            path.addArc(skia.Rect.MakeLTRB(x * W - radius, y * H - radius, x * W + radius, y * H + radius), -90, 359.99)
            path.close() if self.solid else None
        elif self.shape == "box":
            x, y = said["at"]
            w, h, q = said["width"] * W, said["height"] * H, said.get("round", 0) * H
            path.addRoundRect(skia.Rect.MakeXYWH(x * W - w / 2, y * H - h / 2, w, h), q, q)
        else:
            path = _svg(said["d"], self.name)
            box = path.getBounds()
            k = said["size"] * H / max(box.width(), box.height())
            x, y = said["at"]
            path.transform(
                skia.Matrix().setTranslate(-box.centerX(), -box.centerY()).postScale(k, k).postTranslate(x * W, y * H)
            )
        return path


@functools.lru_cache(maxsize=40)
def _svg_steps(d):
    return re.findall(r"[MLHVCSQTAZmlhvcsqtaz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", d)


def _svg(d, name):
    """An SVG path's own words as a path."""
    path, steps, i, now = skia.Path(), _svg_steps(d), 0, None
    many = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
    bend = None
    try:
        while i < len(steps):
            if steps[i].isalpha():
                now, i = steps[i], i + 1
            n = many[now.upper()]
            v, i = [float(x) for x in steps[i : i + n]], i + n
            if len(v) < n:
                raise ValueError("ends in the middle")
            last = path.getPoint(path.countPoints() - 1) if path.countPoints() else skia.Point(0, 0)
            ox, oy = (last.x(), last.y()) if now.islower() else (0, 0)
            up = now.upper()
            if up == "Z":
                path.close()
                bend = None
                continue
            if up == "A":
                size = skia.Path.ArcSize.kLarge_ArcSize if v[3] else skia.Path.ArcSize.kSmall_ArcSize
                path.arcTo(
                    v[0],
                    v[1],
                    v[2],
                    size,
                    skia.PathDirection.kCW if v[4] else skia.PathDirection.kCCW,
                    v[5] + ox,
                    v[6] + oy,
                )
                bend = None
                continue
            if up == "H":
                v = [v[0] + ox, last.y()]
            elif up == "V":
                v = [last.x(), v[0] + oy]
            else:
                v = [a + (oy if k % 2 else ox) for k, a in enumerate(v)]
            if up in "ST":
                first = (2 * last.x() - bend[0], 2 * last.y() - bend[1]) if bend else (last.x(), last.y())
                v = [*first, *v]
            {2: path.moveTo if up == "M" else path.lineTo, 4: path.quadTo, 6: path.cubicTo}[len(v)](*v)
            bend = v[-4:-2] if len(v) > 2 else None
            if up == "M":
                now = "l" if now == "m" else "L"
    except (ValueError, KeyError, AttributeError) as error:
        raise Unclear(f"{name}: path.d is not an SVG path ({error})") from error
    if path.countPoints() < 2:
        raise Unclear(f"{name}: path.d draws nothing")
    return path


class Pages(Drawn):
    """What was drawn elsewhere, a see-through picture for every frame: files 00000.png and on, rate of them a second."""

    def __init__(self, said, length, name):
        self.name, self.said, self.length = name, said, length
        self.is_text, self.shape, self.ends = False, None, [None, None]
        self.folder, self.rate, self.rough = Path(said["pages"]), float(said["rate"]), lambda t: 0

    def moving(self, t, dt):
        # Its own movement is in its pictures already.
        return False

    @functools.lru_cache(maxsize=4)
    def _picture(self, n):
        return skia.Image.MakeFromEncoded(skia.Data.MakeFromFileName(str(self.folder / f"{n:05d}.png")))

    def paint(self, canvas, t, frame):
        # What is not there was found to be empty when it was drawn.
        if (picture := self._picture(int(t * self.rate + 0.5))) is not None:
            canvas.drawImageRect(
                picture,
                skia.Rect.MakeWH(picture.width(), picture.height()),
                skia.Rect.MakeWH(*[float(v) for v in frame]),
                skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear),
            )


def layer(things, W, H):
    """[(Drawn, its second, 3x3 matrix, frame)] on one see-through picture: (colour, cover) as floats."""
    surface = np.zeros((H, W, 4), np.uint8)
    canvas = skia.Canvas(surface, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)
    for one, t, matrix, frame in things:
        canvas.save()
        if matrix is not None:
            canvas.concat(skia.Matrix.MakeAll(*[float(v) for v in np.asarray(matrix).ravel()]))
        uneven = one.rough(t)
        if uneven:
            canvas.saveLayer()
        one.paint(canvas, t, frame)
        if uneven:
            canvas.drawPaint(_dry(uneven, frame[1]))
            canvas.restore()
        canvas.restore()
    del canvas
    return surface


def _dry(much, H):
    """Takes away from what was drawn as dry ink leaves out the paper: the same places all the time it is there."""
    noise = skia.PerlinNoiseShader.MakeFractalNoise(90 / H, 260 / H, 4, 7.0)
    # How much is left is told by one of the noise's own channels; the more uneven, the more falls below the line.
    k = 7.0
    keep = skia.ColorFilters.Matrix(
        [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, k, 0, 0, 0, 0.5 - k * (0.16 + 0.32 * much)]
    )
    return skia.Paint(Shader=noise.makeWithColorFilter(keep), BlendMode=skia.BlendMode.kDstIn)


def _part(paint, first, last):
    """Only a part of a line. What is as good as all of it gives no effect at all."""
    effect = skia.TrimPathEffect.Make(first, last)
    if effect is not None:
        paint.setPathEffect(effect)
