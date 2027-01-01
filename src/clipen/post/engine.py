"""Puts a film together from what the six tools were told: mark, speed, camera, join, look, draw."""

import functools
import json
import math
from pathlib import Path

import cv2
import numpy as np

from . import handheld
from .drawn import Drawn, Pages, layer
from .found import Clip, Mark
from .turns import Bend, Pieces, become
from .ways import Unclear, Way, Wrong, colour, moment, still, tagged, told

LUMA = np.float32([0.2126, 0.7152, 0.0722])


def linear(picture):
    return LIN[picture]


LIN = (np.arange(256, dtype=np.float32) / 255) ** 2.2
# From the square root of the light to what is shown, and back from what is shown to light: a table is many times quicker
# than a power, and steps this fine are far below what a picture of 256 steps can show.
_FINE = 8191
SHOWN = (np.arange(_FINE + 1, dtype=np.float32) / _FINE) ** (2 / 2.2)
LIGHT = (np.arange(_FINE + 1, dtype=np.float32) / _FINE) ** 2.2
# How many rows are worked on at a time: what is worked on stays near the processor.
ROWS = 60


def _rows(high):
    return [slice(a, min(high, a + ROWS)) for a in range(0, high, ROWS)]


def _to_light(shown):
    """What is shown, 0 to 1, as light."""
    return LIGHT[(np.clip(shown, 0, 1) * _FINE + 0.5).astype(np.int32)]


def _to_shown(light):
    """Light as it is shown, 0 to 1."""
    return SHOWN[(np.sqrt(np.clip(light, 0, 1)) * _FINE + 0.5).astype(np.int32)]


def _seen(light, n):
    """A picture as it is written: a little noise hides the steps between its 256 tones."""
    H, W = light.shape[:2]
    noise, out = np.random.default_rng(n).random((H, W, 1), np.float32), np.empty((H, W, 3), np.uint8)
    for a in _rows(H):
        # Half a tone up for rounding, half down for the noise.
        out[a] = np.clip(_to_shown(light[a]) * 255 + noise[a], 0, 255).astype(np.uint8)
    return out


def _around(mask, far):
    """The rows and columns where there is something, and as far around it; None when there is nothing."""
    down, across = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
    if not len(down):
        return None
    H, W = mask.shape
    return slice(max(0, down[0] - far), min(H, down[-1] + 1 + far)), slice(max(0, across[0] - far), min(W, across[-1] + 1 + far))


def _lum(picture):
    """How bright every place is, as one more dimension."""
    return cv2.transform(picture, LUMA[None, ::-1])[..., None]


def check(said, known, what):
    if unknown := sorted(set(said) - set(known)):
        near = {"color": "colour", "rotation": "turn", "rotate": "turn", "duration": "seconds", "fontsize": "size"}
        hint = "; ".join(f"{u} → {near[u]}" for u in unknown if u in near)
        raise Unclear(
            f"{what} does not know {', '.join(unknown)}{f' ({hint})' if hint else ''}. It takes: {', '.join(known)}", "not_known"
        )


CAMERA = ("zoom", "x", "y", "turn", "shake", "shake_speed", "steady", "hold", "hold_amount", "depth", "depth_of")
LOOK = (
    "dark",
    "exposure",
    "contrast",
    "saturation",
    "warmth",
    "tint",
    "fade",
    "shadows",
    "highlights",
    "split",
    "glow",
    "glow_size",
    "glow_colour",
    "soft",
    "rays",
    "rays_x",
    "rays_y",
    "vignette",
    "grain",
    "fringe",
    "sharp",
    "only",
    "except",
)
JOIN = (
    "after",
    "seconds",
    "zoom",
    "x",
    "y",
    "turn",
    "snap",
    "open",
    "of",
    "angle",
    "soft",
    "follow",
    "flash",
    "colour",
    "pieces",
    "bend",
    "to",
)
OPENS = ("cut", "fade", "sweep", "light", "inside", "behind", "passed", "pieces", "peel", "become")
DRAW = (
    "name",
    "on",
    "from",
    "seconds",
    "text",
    "line",
    "ring",
    "box",
    "path",
    "font",
    "weight",
    "size",
    "spacing",
    "leading",
    "align",
    "vertical",
    "x",
    "y",
    "scale",
    "turn",
    "opacity",
    "colour",
    "outline",
    "solid",
    "thick",
    "trim",
    "trim_from",
    "enter",
    "leave",
    "stick",
    "behind",
    "blend",
    "light",
    "glow",
    "shadow",
    "fill",
    "rough",
    "moved",
    "grown",
    "pages",
    "rate",
    "aspect",
    "of_footage",
)


def _one(value, what):
    """A number that does not change while the shot plays."""
    try:
        return float(still(value, what))
    except (TypeError, ValueError) as error:  # Unclear is one of them.
        raise Unclear(f"{what}: {_quoted(value)} does not go. It takes one number that stays the same all through the shot, such as 0.8", "not_a_number") from error


def _quoted(value):
    words = isinstance(value, list) and all(isinstance(v, str) for v in value)
    return f'"{", ".join(value) if words else told(value) if isinstance(value, list) else value}"'


# What a camera and a look are told in numbers that may go a way through time, with how far each goes; those that stand still; colours.
_MOVING = {"zoom": (1, 30), "x": (None, None), "y": (None, None), "turn": (None, None), "shake": (0, 1), "depth": (0, 2)}
_STANDING = {"camera": ("shake_speed", "steady", "hold_amount"), "look": ("glow_size",)}
_WORDS = ("hold", "depth_of", "only", "except", "shadows", "highlights", "glow_colour")


def unread(camera, look, seconds, name):
    """[what cannot be understood of a camera and a look, a line for each], before anything of it is drawn."""
    wrong = []

    def tried(what):
        try:
            what()
        except Unclear as error:
            wrong.append(Wrong.told(error, of=kind))

    for kind, said, known in (("camera", camera or {}, CAMERA), ("look", look or {}, LOOK)):
        tried(lambda: check(said, known, f"{name} {kind}"))
        for key, value in said.items():
            what = f"{name} {kind}.{key}"
            if key in _STANDING[kind]:
                tried(lambda: _one(value, what))
            elif key in known and key not in _WORDS and (isinstance(value, str) or isinstance(value, list) and any(isinstance(v, str) for v in value)):
                wrong.append(Wrong(f'{what}: {_quoted(value)} is not a number. Write one, or a way such as "1 -> 1.3"', "not_a_number", kind))
            elif key in _MOVING:
                tried(lambda: Way(value, seconds, what, *_MOVING[key]))
            elif kind == "look" and key in known and key not in ("only", "except"):
                before = len(wrong)
                tried(lambda: Look({key: value}, seconds, f"{name} look", None))
                wrong[before:] = [one if one.startswith(name) else Wrong.told(one, f"{what}: ") for one in wrong[before:]]
    return wrong


class Shot:
    def __init__(self, film, n, said):
        check(
            said, ("clip", "start", "seconds", "speed", "camera", "look", "name", "marks", "mosaic", "at", "hand"), f"shot {n}"
        )
        if said.get("clip") not in film.clips:
            raise Unclear(f'shot {n}: clip "{said.get("clip")}" is not one of {", ".join(film.clips)}', "no_such_clip")
        self.film, self.n, self.said, self.clip = film, n, said, film.clips[said["clip"]]
        self.seconds, self.start = float(said["seconds"]), float(said.get("start", 0))
        self.name = said.get("name") or f"shot {n}"
        self.marks = {k: Mark(k, v) for k, v in (said.get("marks") or {}).items()}
        self.mosaic = said.get("mosaic") or []
        self.speed = Way(said.get("speed", 1), self.seconds, f"{self.name} speed")
        # Played as filmed, every picture is one of the footage's own.
        self.as_filmed = self.speed.still and self.speed(0) == 1
        steps = 400
        pace = np.array([self.speed(self.seconds * k / steps) for k in range(steps + 1)])
        self.gone = np.r_[0, np.cumsum((pace[1:] + pace[:-1]) / 2)] * self.seconds / steps
        camera = said.get("camera") or {}
        tagged("camera", check, camera, CAMERA, f"{self.name} camera")
        way = lambda k, d, low=None, high=None: tagged(
            "camera", Way, camera.get(k, d), self.seconds, f"{self.name} camera.{k}", low, high
        )
        self.zoom, self.x, self.y, self.turn = way("zoom", 1, 1, 30), way("x", 0.5), way("y", 0.5), way("turn", 0)
        one = lambda k, d: _one(camera.get(k, d), f"{self.name} camera.{k}")
        self.shake, self.shake_speed = way("shake", 0, 0, 1), one("shake_speed", 1)
        self.steady = one("steady", 0)
        # How the hand moved (handheld.py). A film made before that was told is steadied and held as it was then.
        self.hand = said.get("hand")
        self.hold, self.hold_amount = camera.get("hold"), one("hold_amount", 1)
        self.depth, self.depth_of = way("depth", 0, 0, 2), camera.get("depth_of")
        if self.hold:
            tagged("camera", film.mark, self, self.hold, "camera.hold")
        if not self.depth.still or self.depth(0):
            if not self.depth_of or tagged("camera", film.mark, self, self.depth_of, "camera.depth_of").kind not in (
                "subject",
                "people",
                "passing",
            ):
                raise Unclear(
                    f"{self.name} camera.depth needs depth_of: the name of a subject or people mark that comes nearer", "not_given", "camera"
                )
        self.look = tagged("look", Look, said.get("look") or {}, self.seconds, f"{self.name} look", film, self)
        self.room = 1.0

    def second(self, t):
        """The clip's second at the shot's second t; before its start and after its end it goes on at the same speed."""
        if t < 0:
            return self.start + t * self.speed(0)
        if t > self.seconds:
            return self.start + self.gone[-1] + (t - self.seconds) * self.speed(self.seconds)
        return self.start + float(np.interp(t, np.linspace(0, self.seconds, len(self.gone)), self.gone))

    def shown_at(self, t):
        """The second of the footage on screen; as filmed, that of the frame that is shown."""
        second = min(max(0.0, self.second(t)), self.clip.seconds)
        return math.floor(second * self.clip.rate + 0.01) / self.clip.rate if self.as_filmed else second

    @functools.cached_property
    def fit(self):
        W, H = self.film.size
        k = max(W / self.clip.width, H / self.clip.height)
        return self.clip.width * k, self.clip.height * k

    def _settle(self, t):
        """What keeps the place, or the held thing, where it was: a matrix on the clip's picture, in shares."""
        pw, ph = self.fit
        S = np.diag([pw, ph, 1.0])
        out = np.eye(3)
        if self.steady and self.hand:
            dx, dy, ds, da = self._off(t)
            out = _similar(dx * pw, dy * pw, math.exp(ds), da, pw / 2, ph / 2)
        elif self.steady:
            now, calm = self._path(t)
            dx, dy, ds, da = (calm - now) * self.steady
            out = _similar(dx, dy, math.exp(ds), da, now[0], now[1]) @ out
        if self.hold:
            mark = self.film.mark(self, self.hold)
            c = np.array(
                [np.mean([p[0] for p in mark.points] or [0.5]), np.mean([p[1] for p in mark.points] or [0.5]), 1.0]
            )
            here, first = (
                S @ mark.matrix(self.shown_at(q)) @ np.linalg.inv(S) for q in (max(0, min(self.seconds, t)), 0)
            )
            p = S @ c
            a, b = here @ p, first @ p
            if self.hand:
                here, first = _around_it(here, p), _around_it(first, p)
            a, b = a[:2] / a[2], b[:2] / b[2]
            size = lambda m: math.log(max(1e-6, abs(np.linalg.det(m[:2, :2])) ** 0.5))
            twist = lambda m: math.atan2(m[1, 0], m[0, 0])
            g = self.hold_amount
            out = _similar(
                (b[0] - a[0]) * g,
                (b[1] - a[1]) * g,
                math.exp((size(first) - size(here)) * g),
                (twist(first) - twist(here)) * g,
                a[0],
                a[1],
            )
        return np.linalg.inv(S) @ out @ S

    @functools.cached_property
    def moved(self):
        """(the hand's own way over the shot, the calm one that is shown, how far it is followed), 30 rows a second: across and
        down in shares of the width, size, turn."""
        told = json.loads(Path(self.hand).read_text(encoding="utf-8"))
        steps = np.array(told["steps"] or [[0.0] * 5])
        way = np.vstack([np.zeros(4), np.cumsum(steps[:, :4], axis=0)])
        n = max(8, round(self.seconds * 30))
        at = np.array([self.shown_at(self.seconds * k / n) * told["rate"] - told["first"] for k in range(n + 1)])
        rows = np.stack([np.interp(at, np.arange(len(way)), way[:, c]) for c in range(4)], 1)
        if "left" in told:
            # Of nothing but the hand's trembling (handheld.trembling): without it the camera goes on as it went.
            return rows - rows.mean(0), np.zeros_like(rows), 1.0
        a, b = int(max(0, at.min())), int(min(len(steps), at.max() + 1))
        sure = handheld.sure(float(np.median(steps[a : max(a + 1, b), 4])))
        return rows, handheld.calmed(rows, n / self.seconds, float(self.gone[-1]) / self.seconds), sure

    def _off(self, t):
        """How far the picture is moved at t so that the hand is calm."""
        rows, calm, sure = self.moved
        x = min(max(0.0, t / self.seconds), 1) * (len(rows) - 1)
        n = min(int(x), len(rows) - 2)
        p = x - n
        return ((calm - rows)[n] * (1 - p) + (calm - rows)[n + 1] * p) * self.steady * sure

    @functools.cached_property
    def _ways(self):
        """The hand-held camera's own way over the shot and a calm one, as shift, size and turn."""
        mark = self.film.mark(self, "scene")
        pw, ph = self.fit
        S = np.diag([pw, ph, 1.0])
        rows = []
        n = max(8, round(self.seconds * 30))
        for k in range(n + 1):
            m = S @ mark.matrix(self.shown_at(self.seconds * k / n)) @ np.linalg.inv(S)
            p = m @ [pw / 2, ph / 2, 1]
            rows.append(
                [
                    p[0] / p[2],
                    p[1] / p[2],
                    math.log(abs(np.linalg.det(m[:2, :2] / m[2, 2])) ** 0.5),
                    math.atan2(m[1, 0], m[0, 0]),
                ]
            )
        rows = np.array(rows)
        x = np.linspace(-1, 1, n + 1)
        calm = np.stack([np.polyval(np.polyfit(x, c, 3), x) for c in rows.T], 1)
        return rows, calm

    def _path(self, t):
        rows, calm = self._ways
        x = min(max(0.0, t / self.seconds), 1) * (len(rows) - 1)
        n = min(int(x), len(rows) - 2)
        p = x - n
        return rows[n] * (1 - p) + rows[n + 1] * p, calm[n] * (1 - p) + calm[n + 1] * p

    def _shaken(self, t):
        a = self.shake(max(0, min(self.seconds, t)))
        if not a:
            return 0.0, 0.0, 0.0
        f = self.shake_speed
        wave = lambda seed: (
            sum(
                math.sin(2 * math.pi * f * w * t + seed * 9.7 * (i + 1)) / (i + 1.2)
                for i, w in enumerate((0.9, 2.1, 4.3))
            )
            / 1.6
        )
        return a * 0.03 * wave(1), a * 0.03 * wave(2), a * 1.6 * wave(3)

    def camera(self, t, room=None):
        """From the clip's picture (in shares) to the film's (in pixels), as the camera stands at t."""
        W, H = self.film.size
        pw, ph = self.fit
        q = max(0.0, min(self.seconds, t))
        dx, dy, da = self._shaken(t)
        turn = math.radians(self.turn(q) + da)
        c, s = abs(math.cos(turn)), abs(math.sin(turn))
        need = max((c * W + s * H) / pw, (s * W + c * H) / ph)
        shaking = 1 + 0.075 * max(k[1][0] for k in self.shake.keys)
        zoom = max(self.zoom(q) * (self.room if room is None else room) * shaking, need)
        hx, hy = (c * W + s * H) / zoom / 2 / pw, (s * W + c * H) / zoom / 2 / ph
        x = min(max(self.x(q) + dx / zoom, hx), 1 - hx) if hx < 0.5 else 0.5
        y = min(max(self.y(q) + dy / zoom, hy), 1 - hy) if hy < 0.5 else 0.5
        cs, sn = math.cos(turn) * zoom, math.sin(turn) * zoom
        A = np.array([[cs, -sn, W / 2], [sn, cs, H / 2], [0, 0, 1.0]]) @ np.array(
            [[pw, 0, -x * pw], [0, ph, -y * ph], [0, 0, 1.0]]
        )
        return A @ self._settle(t) if self.steady or self.hold else A

    def make_room(self):
        """Just as much closer as it takes for the steadied picture never to show its edge."""
        if not (self.steady or self.hold):
            return
        W, H = self.film.size
        corners = np.array([[0, 0, 1], [W, 0, 1], [W, H, 1], [0, H, 1.0]]).T

        def inside(room):
            for k in range(25):
                q = np.linalg.inv(self.camera(self.seconds * k / 24, room)) @ corners
                q = q[:2] / q[2]
                if q.min() < -0.002 or q.max() > 1.002:
                    return False
            return True

        room = 1.0
        while not inside(room) and room < 2.5:
            room *= 1.02
        self.room = room
        if room >= 2.5:
            raise Unclear(
                f"{self.name}: holding or steadying this much would need the picture more than 2.5 times closer. Lower steady or hold_amount, or shorten the shot", "too_close", "camera"
            )


def _around_it(m, p):
    """What a matrix does right around a place: with depth in it, a corner far away is stretched and turned otherwise."""
    x, y, w = m @ p
    return np.array([[(m[r, c] - (x, y)[r] / w * m[2, c]) / w for c in range(2)] for r in range(2)])


def _similar(dx, dy, scale, turn, cx, cy):
    c, s = math.cos(turn) * scale, math.sin(turn) * scale
    return np.array([[c, -s, cx - c * cx + s * cy + dx], [s, c, cy - s * cx - c * cy + dy], [0, 0, 1.0]])


class Look:
    def __init__(self, said, length, what, film, shot=None):
        check(said, LOOK, what)
        self.said, self.on = said, bool(said)
        names = (
            "dark",
            "exposure",
            "contrast",
            "saturation",
            "warmth",
            "tint",
            "fade",
            "split",
            "glow",
            "soft",
            "rays",
            "vignette",
            "grain",
            "fringe",
            "sharp",
        )
        default = {"contrast": 0, "saturation": 1}
        self.ways = {
            k: Way(
                said.get(k, default.get(k, 0)),
                length,
                f"{what}.{k}",
                0
                if k
                in (
                    "dark",
                    "saturation",
                    "fade",
                    "split",
                    "glow",
                    "soft",
                    "rays",
                    "vignette",
                    "grain",
                    "fringe",
                    "sharp",
                )
                else None,
                {"exposure": 4, "contrast": 1, "saturation": 3, "warmth": 1, "tint": 1, "glow": 2, "rays": 2}.get(
                    k, 1.0 if k not in ("exposure",) else 4
                ),
            )
            for k in names
        }
        self.point = Way(said.get("rays_x", 0.5), length, what), Way(said.get("rays_y", 0.2), length, what)
        self.glow_size = _one(said.get("glow_size", 0.5), f"{what}.glow_size")
        self.colours = {
            k: Way(said.get(k, d), length, f"{what}.{k}")
            for k, d in (("shadows", "#808080"), ("highlights", "#808080"), ("glow_colour", "#ffb070"))
        }
        self.region = said.get("only") or said.get("except")
        if self.region:
            if shot is None:
                raise Unclear(f"{what}: only/except go with a mark in one shot; give them in that shot's look", "wrong_place")
            for r in np.atleast_1d(self.region):
                film.outlined(shot, r, f"{what}.only/except")

    def apply(self, picture, t, seed, mask=None):
        if not self.on:
            return picture
        v = {k: w(t) for k, w in self.ways.items()}
        H, W = picture.shape[:2]
        out = picture
        if v["soft"]:
            out = _disc(out, v["soft"] * 0.03 * H)
        if v["fringe"]:
            k = v["fringe"] * 0.012
            grid = lambda s: np.float32([[1 + s, 0, -s * W / 2], [0, 1 + s, -s * H / 2]])
            red = cv2.warpAffine(out[..., 2], grid(k), (W, H), borderMode=cv2.BORDER_REPLICATE)
            blue = cv2.warpAffine(out[..., 0], grid(-k), (W, H), borderMode=cv2.BORDER_REPLICATE)
            out = np.dstack([blue, out[..., 1], red])
        out = out * (1 - v["dark"]) ** 2.2 if v["dark"] else out
        gain = 2 ** v["exposure"] * np.float32(
            [
                1 - 0.22 * v["warmth"] + 0.04 * v["tint"],
                1 + 0.01 * v["warmth"] - 0.12 * v["tint"],
                1 + 0.18 * v["warmth"] + 0.05 * v["tint"],
            ]
        )
        out = out * gain
        if v["rays"]:
            out = out + _rays(out, self.point[0](t), self.point[1](t)) * v["rays"]
        if v["glow"]:
            colour = np.float32(self.colours["glow_colour"].many(t)[::-1]) ** 2.2
            out = (
                out
                + _glow(out, self.glow_size) * (0.35 * np.float32([1, 1, 1]) + 0.65 * colour / colour.max()) * v["glow"]
            )
        # From here on as the eye sees it, a few rows at a time.
        if v["split"]:
            low, high = (np.float32(self.colours[k].many(t)[::-1]) - 0.5 for k in ("shadows", "highlights"))
            low, high = low - low @ LUMA[::-1], high - high @ LUMA[::-1]
        edge = _corners(W, H) * v["vignette"] if v["vignette"] else None
        grain = _grain(W, H, seed) if v["grain"] else None
        made, reach = np.empty((H, W, 3), np.float32), math.ceil(4 * H / 900) + 1 if v["sharp"] else 0
        for a in _rows(H):
            # Sharpening looks at the rows next to its own as well.
            above, below = min(reach, a.start), min(reach, H - a.stop)
            s = np.sqrt(np.maximum(out[a.start - above : a.stop + below], 0)).astype(np.float32)
            if v["contrast"]:
                c = v["contrast"]
                lum = _lum(s)
                bent = lum + c * 0.9 * (lum - 0.46) * np.clip(1 - np.abs(lum - 0.46) / 0.9, 0, 1) * (1 if c > 0 else 0.8)
                s *= np.clip(bent, 0.0, None) / np.maximum(lum, 1e-3)
            bright = s > 0.86
            if bright.any():
                s[bright] = 0.86 + 0.14 * (1 - np.exp((0.86 - s[bright]) / 0.1))
            lum = _lum(s)
            if v["saturation"] != 1:
                s = lum + (s - lum) * v["saturation"]
            if v["split"]:
                s = s + v["split"] * 0.7 * (low * (1 - lum) ** 2 * np.minimum(1, lum * 6 + 0.25) + high * lum * np.sqrt(np.maximum(lum, 0)))
            if v["fade"]:
                s = s * (1 - 0.16 * v["fade"]) + 0.075 * v["fade"]
            if v["sharp"]:
                s = s + (s - cv2.GaussianBlur(s, (0, 0), H / 900)) * v["sharp"] * 1.4
                s, lum = (x[above : len(x) - below] for x in (s, lum))
            if edge is not None:
                s = s * (1 - edge[a])
            if grain is not None:
                lum = np.clip(lum, 0, 1)
                s = s + grain[a] * v["grain"] * 0.05 * min(1, H / 720) * (0.35 + np.sqrt(lum) * (1.25 - lum))
            made[a] = np.square(np.maximum(s, 0))
        out = made
        if mask is not None:
            m = mask if self.said.get("only") else 1 - mask
            out = picture * (1 - m[..., None]) + out * m[..., None]
        return out.astype(np.float32)


@functools.lru_cache(maxsize=4)
def _corners(W, H):
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.hypot((x / W - 0.5) * 1.5, (y / H - 0.5) * 1.35)
    return (np.clip((r - 0.28) / 0.75, 0, 1) ** 1.8)[..., None]


@functools.lru_cache(maxsize=2)
def _grain_page(W, H):
    k = max(1.0, H / 720)
    r = np.random.default_rng(5)
    one = r.standard_normal((round(H / k) + 80, round(W / k) + 80, 1)).astype(np.float32)
    one = one * 0.8 + r.standard_normal((*one.shape[:2], 3)).astype(np.float32) * 0.25
    one = cv2.GaussianBlur(one, (0, 0), 0.62)
    return cv2.resize(one / one.std(), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)


def _grain(W, H, seed):
    page = _grain_page(W, H)
    r = np.random.default_rng(seed)
    y, x = r.integers(0, page.shape[0] - H + 1), r.integers(0, page.shape[1] - W + 1)
    one = page[y : y + H, x : x + W]
    return one[:, ::-1] if seed % 2 else one


def _glow(picture, size):
    """Light that spills over from what is bright, near and far."""
    H, W = picture.shape[:2]
    small = cv2.resize(picture, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    lum = small.max(2, keepdims=True)
    small = np.minimum(small * np.clip((lum - 0.45) / 0.45, 0, 1), 3.0)
    total = 0
    for share, weight in ((0.006, 0.5), (0.02, 0.32), (0.06, 0.22)):
        total = total + cv2.GaussianBlur(small, (0, 0), max(0.6, share * (0.4 + 1.2 * size) * H / 4 * 2)) * weight
    return cv2.resize(total, (W, H), interpolation=cv2.INTER_LINEAR)


def _rays(picture, x, y):
    H, W = picture.shape[:2]
    w, h = W // 4, H // 4
    small = cv2.resize(picture, (w, h), interpolation=cv2.INTER_AREA)
    small = np.minimum(small * np.clip((small.max(2, keepdims=True) - 0.55) / 0.35, 0, 1), 2.0)
    for k in range(5):
        s = 1 + 0.55 / 2 ** (k + 1)
        M = np.float32([[s, 0, x * w * (1 - s)], [0, s, y * h * (1 - s)]])
        small = 0.5 * small + 0.5 * cv2.warpAffine(small, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
    return cv2.resize(cv2.GaussianBlur(small, (0, 0), 1.5), (W, H)) * 0.7


def _disc(picture, r):
    if r < 0.6:
        return picture
    k = min(1.0, 7 / r) if r > 7 else 1.0
    H, W = picture.shape[:2]
    small = cv2.resize(picture, (round(W * k), round(H * k)), interpolation=cv2.INTER_AREA) if k < 1 else picture
    n = int(math.ceil(r * k))
    y, x = np.mgrid[-n : n + 1, -n : n + 1]
    disc = np.clip(r * k + 0.5 - np.hypot(x, y), 0, 1).astype(np.float32)
    small = cv2.filter2D(small, -1, disc / disc.sum(), borderType=cv2.BORDER_REFLECT)
    return cv2.resize(small, (W, H), interpolation=cv2.INTER_CUBIC) if k < 1 else small


class Join:
    def __init__(self, film, said):
        check(said, JOIN, "join")
        self.after = int(said["after"])
        self.what = f"join after {film.shots[min(self.after, len(film.shots) - 1)].name}"
        if not 0 <= self.after < len(film.shots) - 1:
            raise Unclear(f"{self.what}: there is no shot {self.after + 1} to join to", "no_such_shot")
        self.seconds = float(said.get("seconds", 0.6))
        self.said, self.open, self.of = said, said.get("open", "cut"), said.get("of")
        if self.open not in OPENS:
            raise Unclear(f'{self.what}: open is one of {", ".join(OPENS)}, not "{self.open}"', "not_known")
        short = min(film.shots[self.after].seconds, film.shots[self.after + 1].seconds)
        if not 0.1 <= self.seconds <= short * 1.3:
            raise Unclear(
                f"{self.what}: {self.seconds:g} s does not fit between shots of which one is {short:.2f} s; give 0.1 to {short * 1.3:.2f}", "too_much"
            )
        self.zoom, self.x, self.y, self.turn = (
            float(said.get("zoom", 1)),
            float(said.get("x", 0)),
            float(said.get("y", 0)),
            float(said.get("turn", 0)),
        )
        if self.zoom <= 0:
            raise Unclear(f"{self.what}: zoom is how many times closer it has come: above 1 goes in, below 1 goes out", "too_much")
        self.moves = self.zoom != 1 or self.x or self.y or self.turn
        self.bend = Bend(said.get("bend") or {}, f"{self.what}: bend")
        self.pieces = None
        if self.open == "pieces":
            self.pieces = Pieces(said.get("pieces") or {}, f"{self.what}: pieces")
        elif said.get("pieces"):
            raise Unclear(f"{self.what}: pieces go with open pieces", "not_together")
        if self.open == "cut" and not self.moves and not self.bend.moves:
            raise Unclear(
                f"{self.what}: with open cut and no zoom, x, y, turn or bend nothing would be seen. Give it a movement, or another open", "nothing_to_see"
            )
        self.snap, self.soft, self.angle = (
            float(said.get("snap", 0.5)),
            float(said.get("soft", 0.15)),
            float(said.get("angle", 0)),
        )
        self.follow = float(said.get("follow", 1 if self.open in ("cut", "fade", "sweep", "light", "become") else 0.12))
        self.flash = float(said.get("flash", 0))
        self.colour = said.get("colour")
        if self.colour is not None:
            colour(self.colour)
            if self.open != "fade":
                raise Unclear(
                    f"{self.what}: colour goes with open fade: the picture goes to that colour and comes back out of it", "not_together"
                )
        if self.open in ("inside", "behind", "passed"):
            if not self.of:
                raise Unclear(
                    f"{self.what}: open {self.open} needs of: the name of a mark or of something drawn in shot {self.after}", "not_given"
                )
            film.outlined(film.shots[self.after], self.of, f"{self.what}.of", drawn=True)
        self.to = said.get("to")
        if self.open == "become":
            if not self.of or not self.to:
                raise Unclear(
                    f"{self.what}: open become needs of, a mark or something drawn in shot {self.after}, and to, one in shot {self.after + 1}", "not_given"
                )
            film.outlined(film.shots[self.after], self.of, f"{self.what}.of", drawn=True)
            film.outlined(film.shots[self.after + 1], self.to, f"{self.what}.to", drawn=True)
        elif self.to:
            raise Unclear(f"{self.what}: to goes with open become", "not_together")

    def way(self, u):
        """0 to 1 over the join, gathering speed and losing it again; the more snap the more of it happens at the cut."""
        k = 1.6 + 4.4 * self.snap
        return 0.5 * (2 * u) ** k if u < 0.5 else 1 - 0.5 * (2 - 2 * u) ** k

    def carry(self, e, W, H, centre):
        c, s = math.cos(math.radians(self.turn * e)), math.sin(math.radians(self.turn * e))
        z = self.zoom**e
        cx, cy = centre
        # What it goes in on comes to the middle on the way.
        tx, ty = (W / 2 - cx) * (e if self.zoom != 1 else 0), (H / 2 - cy) * (e if self.zoom != 1 else 0)
        return np.array(
            [
                [c * z, -s * z, cx + tx - z * (c * cx - s * cy) - self.x * W * e],
                [s * z, c * z, cy + ty - z * (s * cx + c * cy) - self.y * H * e],
                [0, 0, 1.0],
            ]
        )


class Film:
    def __init__(self, said, scale=1.0):
        check(said, ("size", "fps", "clips", "shots", "joins", "draw", "look", "seconds", "begins"), "film")
        W, H = said["size"]
        self.size = (round(W * scale / 2) * 2, round(H * scale / 2) * 2)
        self.fps, self.said = float(said["fps"]), said
        # Where in the whole film this piece of it stands, for what changes over the whole of it.
        self.begins = float(said.get("begins", 0))
        self.clips = {k: Clip(k, v, quick=scale < 1) for k, v in said["clips"].items()}
        self.shots, at = [], 0.0
        for n, s in enumerate(said["shots"]):
            shot = Shot(self, n, s)
            shot.at = float(s.get("at", at))
            at = shot.at + shot.seconds
            self.shots.append(shot)
        self.seconds = float(said.get("seconds", at))
        self.drawn, self.over = [], []
        for n, d in enumerate(said.get("draw") or []):
            one = self._drawn(n, d)
            (self.drawn if one.shot else self.over).append(one)
        for shot in self.shots:
            shot.make_room()
        self.joins, self.wipers, self.places = {}, {}, {}
        for j in said.get("joins") or []:
            join = tagged("join", Join, self, j)
            self.joins[join.after] = join
        ends = sorted(
            (
                (self.shots[j.after + 1].at - j.seconds / 2, self.shots[j.after + 1].at + j.seconds / 2, j)
                for j in self.joins.values()
            ),
            key=lambda e: e[0],
        )
        for a, b in zip(ends, ends[1:]):
            if b[0] < a[1] - 1e-6:
                raise Unclear(f"{a[2].what} is not over when the {b[2].what} begins. Make one of them shorter", "not_together", "join")
        self.look = tagged("look", Look, said.get("look") or {}, self.seconds, "film look", self)

    def mark(self, shot, name, what="mark"):
        if name not in shot.marks:
            here = ", ".join(k for k in shot.marks if k != "scene")
            raise Unclear(
                f'{what}: there is no mark "{name}" in {shot.name}. There {"are: " + here if here else "is none yet: use mark first, on this shot"}', "no_such_mark"
            )
        return shot.marks[name]

    def outlined(self, shot, name, what, drawn=False):
        if drawn and any(d.name == name and d.shot is shot for d in self.drawn):
            return name
        mark = self.mark(shot, name, what)
        if mark.kind not in ("subject", "people", "passing"):
            raise Unclear(
                f'{what}: "{name}" is a {mark.kind}, which has no outline. Mark it as subject, people or passing', "wrong_kind"
            )
        return mark

    def _drawn(self, n, said):
        name = said.get("name") or f"draw{n}"
        check(said, DRAW, name)
        on = said.get("on")
        shot = self.shots[on] if on is not None else None
        whole = shot.seconds if shot else self.seconds
        start = moment(said.get("from", 0), whole, f"{name}.from")
        length = float(said.get("seconds", whole - start))
        one = Pages(said, length, name) if "pages" in said else Drawn(said, length, self.fps, name)
        one.shot, one.start, one.stick = shot, start, said.get("stick")
        # There from the first moment of its shot, or up to its last: it is also there while the shot is still coming or
        # already going.
        one.before = shot is not None and start <= 1e-6 and not said.get("enter")
        one.after = shot is not None and start + length >= whole - 0.5 / self.fps and not said.get("leave")
        if shot is None and (one.stick or said.get("behind") or said.get("fill")):
            raise Unclear(f"{name}: stick, behind and fill need the shot it is in: give shot", "not_given")
        one.behind = [self.outlined(shot, b, f"{name}.behind") for b in np.atleast_1d(said.get("behind") or [])]
        if one.stick and one.stick != "footage":
            one.stuck = self.mark(shot, one.stick, f"{name}.stick")
        way = lambda k, low, high: Way(said.get(k, 0), length, f"{name}.{k}", low, high)
        one.blend, one.light, one.glow, one.shadow = (
            way("blend", 0, 1),
            way("light", 0, 3),
            way("glow", 0, 2),
            way("shadow", 0, 1),
        )
        one.moved = said.get("moved") or [0, 0]
        one.fill = said.get("fill")
        if one.fill:
            check(one.fill, ("clip", "start", "speed", "zoom", "x", "y", "exposure"), f"{name}.fill")
            one.inner = Shot(
                self,
                on,
                {
                    "name": f"what fills {name}",
                    "clip": one.fill.get("clip"),
                    "start": one.fill.get("start", 0),
                    "speed": one.fill.get("speed", 1),
                    "seconds": length,
                    "camera": {k: one.fill[k] for k in ("zoom", "x", "y") if k in one.fill},
                    "look": {"exposure": one.fill.get("exposure", 0)},
                },
            )
        return one

    def footage(self, frames):
        """Which of its frames each clip has to have for these frames of the film: {clip: {frame, …}}."""
        found = {name: set() for name in self.clips}

        def shot(one, t):
            speed = abs(one.speed(max(0.0, min(one.seconds, t))))
            at, wide = one.shown_at(t) * one.clip.rate, 1 + 0.5 * speed * one.clip.rate / self.fps / 2
            if one.as_filmed:
                # One of its own pictures and none beside it (Clip.shown): of footage with more of them the others are not read.
                found[one.clip.name].add(int(min(max(0.0, at), max(0, one.clip.count - 1.001)) + 0.01))
            else:
                found[one.clip.name].update(range(max(0, int(at - wide)), min(one.clip.count, int(at + wide) + 3)))
            for d in self.drawn:
                if d.shot is one and d.fill and (local := d.there(t - d.start)) is not None:
                    shot(d.inner, local)

        for n in frames:
            for one, t in self._seen(n / self.fps):
                shot(one, t)
        return found

    def _seen(self, t):
        """The shots a moment of the film is made of, each with its own second."""
        for join in self.joins.values():
            a, b = self.shots[join.after], self.shots[join.after + 1]
            if abs(t - b.at) < join.seconds / 2:
                return [(a, t - a.at), (b, t - b.at)]
        one = self._shot_at(t)
        return [(one, t - one.at)]

    def _shot_at(self, t):
        return next((s for s in reversed(self.shots) if t >= s.at - 1e-6), self.shots[0])

    # One frame

    def _layer_over(self, d, t):
        W, H = self.size
        return (
            layer([(d, d.there(t - d.start) or 0.0, self._place(d, t)[0], (W, H))], W, H)[..., 3].astype(np.float32)
            / 255
        )

    def bounds(self, name, n):
        """The part of frame n a drawn thing takes up, as shares [x, y, width, height]; None when it is not in it."""
        d = next((d for d in (*self.drawn, *self.over) if d.name == name), None)
        t = n / self.fps
        if d is not None and d.shot is not None:
            t -= d.shot.at
        local = None if d is None else d.there(t - d.start)
        if local is None:
            return None
        # Seen as it stands, not where it is still coming in from; small is enough, with room beyond the frame.
        k = 480 / max(self.size)
        W, H = (round(v * k) for v in self.size)
        place, frame = self._place(d, t)
        beyond = np.array([[0.5 * k, 0, W / 4], [0, 0.5 * k, H / 4], [0, 0, 1.0]])
        cover = layer([(d, local, beyond @ place, frame)], W, H)[..., 3]
        x, y, w, h = cv2.boundingRect((cover > 20).astype(np.uint8))
        if not w or not h:
            return None
        return [(x / W - 0.25) * 2, (y / H - 0.25) * 2, w / W * 2, h / H * 2]

    def _over(self, picture, d, local, t, W, H):
        quick = 5 if d.moving(local, 1 / self.fps) else 1
        times = [((k + 0.5) / quick - 0.5) * 0.5 for k in range(quick)]
        layers = [
            layer([(d, d.there(t - d.start + s / self.fps) or 0.0, self._place(d, t)[0], (W, H))], W, H) for s in times
        ]
        made = sum(one.astype(np.float32) for one in layers) / len(times) / 255
        tint = (made[..., 2::-1] / np.maximum(made[..., 3:], 1e-4)).clip(0, 1) ** 2.2
        return _laid(picture, tint, made[..., 3:], d, local, H)

    def frame(self, n):
        t, (W, H) = n / self.fps, self.size
        for join in self.joins.values():
            a, b = self.shots[join.after], self.shots[join.after + 1]
            middle = b.at
            if abs(t - middle) < join.seconds / 2:
                made = self._joined(join, a, b, t, (t - middle) / join.seconds + 0.5, n)
                break
        else:
            shot = self._shot_at(t)
            made = self._shot(shot, t - shot.at, n)[0]
        for d in self.over:
            if (local := d.there(t - d.start)) is not None:
                made = self._over(made, d, local, t, W, H)
        made = self.look.apply(made, t + self.begins, n)
        return _seen(made, n)

    def _joined(self, join, a, b, t, u, n):
        W, H = self.size
        centre = (W / 2, H / 2)
        if join.of and join.zoom != 1 and join.open not in ("passed", "become"):
            centre = self._centre(join, a, t - a.at)
        du = 1 / self.fps / join.seconds
        out = lambda s: join.carry(join.way(min(1, max(0, u + s * du))), W, H, centre)
        whole = np.linalg.inv(join.carry(1, W, H, (W / 2, H / 2)))
        rest = lambda s: join.carry(join.way(min(1, max(0, u + s * du))), W, H, (W / 2, H / 2)) @ whole
        part = lambda s: _share(rest(s), join.follow, W, H)
        flash = join.flash * math.exp(-(((u - 0.5) / 0.13) ** 2))
        # Bent the most where it changes, flat at both ends.
        e = join.way(u)
        bent = lambda *pictures: join.bend.lay(pictures, 2 * min(e, 1 - e), 0.9 * u, join.angle)  # noqa: E731
        if join.open == "become":
            out, part = self._one_place(join, a, b, t, u, out, part)
            first, one = self._shot(a, t - a.at, n, out, join.of)
            second, two = self._shot(b, t - b.at, n, part, join.to)
            if one is None or two is None:
                # One of them is not there: a plain change in the same movement.
                m = _step(np.float32((u - 0.35) / 0.3))
                return first * (1 - m) + second * m
            first, one, second, two = bent(first, one, second, two)
            made = become(first, one, second, two, u, join.soft, _signed)
            return made * (1 + 1.6 * flash) + 0.25 * flash
        if join.open == "cut":
            top, under = ((a, out), (b, part)) if u < 0.5 else ((b, part), (a, out))
            # Where one picture ends the other lies beside it, as on one strip.
            cover = self._cover(top[1])
            one = self._shot(top[0], t - top[0].at, n, top[1])[0]
            if (join.x or join.y) and cover.min() < 0.999:
                one = one * cover + self._shot(under[0], t - under[0].at, n, under[1])[0] * (1 - cover)
            one = bent(one)[0]
            return one * (1 + 1.6 * flash) + 0.25 * flash
        want = join.of if join.open in ("inside", "behind") else None
        first, alpha = self._shot(a, t - a.at, n, out, want)
        second = self._shot(b, t - b.at, n, part)[0]
        first, alpha, second = bent(first, alpha, second)
        soft = max(0.01, join.soft)
        if join.pieces is not None or join.open == "peel":
            made = self._taken_off(join, first, second, u)
            return made * (1 + 1.6 * flash) + 0.25 * flash
        # What it goes through may be gone before the cut, as when somebody shortens a word: then one picture gives way to the other.
        through = join.open if want is None or alpha is not None else "gone"
        if join.open == "fade":
            if join.colour is None:
                m = np.float32(u)
            else:
                # Out to the colour, and out of it again; the eye sees it even only when it is mixed as the eye sees.
                over = np.float32(colour(join.colour)[::-1])
                one, k = (first, min(1.0, 2 * u)) if u < 0.5 else (second, min(1.0, 2 - 2 * u))
                return (np.clip(one, 0, None) ** (1 / 2.2) * (1 - k) + over * k) ** 2.2
            return (np.sqrt(np.clip(first, 0, None)) * (1 - m) + np.sqrt(np.clip(second, 0, None)) * m) ** 2
        if through == "gone":
            m = _step(np.float32((u - 0.35) / 0.3))
        elif join.open == "sweep":
            y, x = np.mgrid[0:H, 0:W].astype(np.float32)
            r = math.radians(join.angle)
            d = (x / W - 0.5) * math.cos(r) + (y / H - 0.5) * math.sin(r)
            reach = 0.5 * (abs(math.cos(r)) + abs(math.sin(r)))
            edge = -reach - soft + (2 * reach + 2 * soft) * join.way(u)
            m = _step((edge - d) / soft + 0.5)
        elif join.open == "light":
            lum = np.sqrt(np.clip(first @ LUMA[::-1], 0, 1))
            k = 2 * round(H / 240) + 1
            # The softer it is asked, the less the lights keep a rim of their own.
            lum = cv2.GaussianBlur(
                cv2.erode(lum, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))), (0, 0), H / 300 * (1 + 5 * soft)
            )
            m = _step((join.way(u) * (1 + 2 * soft) - (1 - lum) - soft) / soft / 2 + 0.5)
        elif join.open == "inside":
            # One edge the whole way: out from the middle of the thing to its outline, along with it, then over everything.
            far = _signed(alpha)
            into, over = float(max(1.0, far.max())), float(max(1.0, -far.min()))
            s = 1.5 * H / 1080 + soft * 0.05 * H
            at = (
                into - (into + 0) * float(_step(np.float32(u / 0.42))) + s / 2
                if u < 0.42
                else -(over + s) * float(_step(np.float32((u - 0.62) / 0.38)))
                if u > 0.62
                else 0.0
            )
            m = _step((far - at) / s + 0.5) * (alpha if at >= 0 else 1)
        elif join.open == "behind":
            first = _own(first, alpha, H)
            m = np.maximum(
                (1 - alpha) * _step(np.float32(u / max(0.05, join.soft * 2))), _step(np.float32((u - 0.65) / 0.35))
            )
        else:
            m = self._passed(join, a, t, u, out)
        m = m[..., None] if np.ndim(m) == 2 else m
        return (first * (1 - m) + second * m) * (1 + 1.6 * flash) + 0.25 * flash

    def _taken_off(self, join, first, second, u):
        """The one picture gone from over the other, in pieces or as a sheet; blurred as far as it moves in a picture's time."""
        du = 1 / self.fps / join.seconds
        # Quick changes are seen at several moments of one exposure.
        many = 3 if join.way(min(1, u + du / 2)) - join.way(max(0, u - du / 2)) > 0.05 else 1
        made = 0
        for k in range(many):
            at = min(1.0, max(0.0, u + ((k + 0.5) / many - 0.5) * 0.5 * du))
            if join.pieces is None:
                made = made + join.bend.peel(first, second, join.way(at), join.angle)
            elif join.pieces.arrive:
                made = made + join.pieces.lay(second, first, 1 - at, join.way, join.angle, first)
            else:
                under = second if not join.pieces.over else second * 0.05
                made = made + join.pieces.lay(first, under, at, join.way, join.angle, second)
        return made / many

    def _one_place(self, join, a, b, t, u, out, part):
        """How both shots move so that the thing in the one and the thing in the other are in one place, as large as each
        other, all the way from where the first stands to where the second does."""
        W, H = self.size
        if join.after not in self.places:
            half, spans = np.diag([0.5, 0.5, 1]), []
            for shot, name in ((a, join.of), (b, join.to)):
                rows = []
                for q in np.linspace(-0.5, 0.5, 9):
                    second = min(shot.seconds, max(0.0, b.at + q * join.seconds - shot.at))
                    seen = (self._thing(join, shot, second, half, W // 2, H // 2, name) > 0.5).astype(np.uint8)
                    x, y, w, h = cv2.boundingRect(seen)
                    if w > 2 and h > 2:
                        rows.append((q + 0.5, (x + w / 2) * 2, (y + h / 2) * 2, math.log(2 * math.sqrt(w * h))))
                if not rows:
                    spans.append(None)
                    continue
                # Its own steady way through the join: what an edge does from picture to picture must not shake everything.
                rows = np.array(rows)
                spans.append([np.polyfit(rows[:, 0], rows[:, k], 1 if len(rows) > 3 else 0) for k in (1, 2, 3)])
            self.places[join.after] = spans
        spans = self.places[join.after]
        if None in spans:
            return out, part

        def way(which, carry):
            def at(s):
                v = min(1.0, max(0.0, u + s / self.fps / join.seconds))
                here, there = ([np.polyval(p, v) for p in span] for span in spans)
                e = join.way(v)
                x, y, z = (p * (1 - e) + q * e for p, q in zip(here, there))
                own = here if which == 0 else there
                k = math.exp(z - own[2])
                return carry(s) @ np.array([[k, 0, x - k * own[0]], [0, k, y - k * own[1]], [0, 0, 1.0]])

            return at

        return way(0, out), way(1, part)

    def _blocks(self, shot, picture, t, carry):
        """What was asked not to be seen, in blocks, wherever the camera or a join takes it."""
        W, H = self.size
        q = max(0.0, min(shot.seconds - 0.5 / self.fps, t)) * self.fps
        for m in shot.mosaic:
            if not m["start"] - 0.5 <= q < m["start"] + m["frames"]:
                continue
            k = max(2.0, m["block"] * H)
            small = cv2.resize(picture, (max(1, round(W / k)), max(1, round(H / k))), interpolation=cv2.INTER_AREA)
            blocks = cv2.resize(small, (W, H), interpolation=cv2.INTER_NEAREST)
            x, y, w, h = m["box"]
            place = np.zeros((H, W), np.float32)
            cv2.rectangle(place, (int(x * W), int(y * H)), (math.ceil((x + w) * W), math.ceil((y + h) * H)), 1.0, -1)
            if carry:
                edge = [cv2.warpPerspective(place, carry(s), (W, H)) for s in (-0.25, 0.0, 0.25)]
                place = np.maximum.reduce(edge)
            picture = np.where(place[..., None] > 0.01, blocks, picture)
        return picture

    def _cover(self, carry):
        """Where the frame, moved like this while the shutter is open, still is."""
        W, H = self.size
        w, h = W // 4, H // 4
        full, small, total = np.full((H // 4, W // 4), 255, np.uint8), np.diag([0.25, 0.25, 1.0]), 0
        for k in range(17):
            M = small @ carry((k / 16 - 0.5) * 0.5) @ np.linalg.inv(small)
            total = total + cv2.warpPerspective(full, M, (w, h)).astype(np.float32)
        return cv2.resize(total / 17 / 255, (W, H), interpolation=cv2.INTER_LINEAR)[..., None]

    def _centre(self, join, a, t):
        """The middle of what the join goes in on, where it stands in the film's picture when the join begins."""
        W, H = self.size
        t0 = a.seconds - join.seconds / 2
        for d in self.drawn:
            if d.name == join.of:
                box = cv2.boundingRect((self._layer([d], t0, None, W, H)[..., 3] > 100).astype(np.uint8))
                # A letter with a hole is gone in on where there is most of it.
                cover = self._layer([d], t0, None, W, H)[..., 3]
                return _heart(cover > 100) if box[2] else (W / 2, H / 2)
        mark = a.marks[join.of]
        outline = mark.outline(round(mark.place(a.shown_at(t0))))
        h, w = outline.shape
        x, y = _heart(outline > 127)
        p = a.camera(t0) @ [x / w, y / h, 1]
        return p[0] / p[2], p[1] / p[2]

    def _passed(self, join, a, t, u, out):
        """All that the thing has gone over since the join began shows the next shot, and so does the thing at the end."""
        W, H = self.size
        w, h = W // 2, H // 2
        wiper = self._wiper(join, a, w, h)
        if wiper is not None:
            return self._wiped(wiper, join, a, t, u, out)
        t0, total, before = a.seconds - join.seconds / 2, np.zeros((h, w), np.float32), None
        steps = max(1, round(u * join.seconds * self.fps))
        half = np.diag([0.5, 0.5, 1])
        for k in range(steps + 1):
            now = self._thing(join, a, t0 + u * join.seconds * k / steps, half, w, h)
            total = np.maximum(total, now)
            # A pole flies past in two or three pictures: it went over what lies between them too.
            if before is not None:
                total = np.maximum(total, _swept(before, now))
            before = now
        gone = np.clip(total - now, 0, 1)
        gone = cv2.GaussianBlur(cv2.morphologyEx(gone, cv2.MORPH_CLOSE, np.ones((9, 9))), (0, 0), 0.6 + join.soft * 6)
        gone = cv2.resize(np.minimum(gone, 1 - now), (W, H))
        if join.moves:
            # The first shot goes its way in the meantime, and what was wiped goes with it.
            gone = cv2.warpPerspective(gone, out(0.0), (W, H), borderValue=1.0)
        return np.maximum(gone, _step(np.float32((u - 0.85) / 0.15)))

    def _wiper(self, join, a, w, h):
        """Of a thing as good as the picture is high, or wide, that crosses it: the line behind which it has all been wiped,
        for moments of the join. None for smaller things, which wipe only what they go over."""
        if join.after in self.wipers:
            return self.wipers[join.after]
        count = int(min(90, max(4, round(join.seconds * self.fps))))
        t0, half = a.seconds - join.seconds / 2, np.diag([0.5, 0.5, 1])
        looks = [self._thing(join, a, t0 + join.seconds * k / count, half, w, h) > 0.5 for k in range(count + 1)]
        there = [k for k, m in enumerate(looks) if m.sum() > 0.002 * w * h]
        found = None
        if len(there) > 1:
            y, x = np.mgrid[0:h, 0:w].astype(np.float32)
            middle = lambda m: np.array([x[m].mean() / w, y[m].mean() / h])
            way = middle(looks[there[-1]]) - middle(looks[there[0]])
            turned = abs(way[1]) > abs(way[0])
            back = way[1 if turned else 0] < 0
            told = [_towards(looks[k], turned, back) for k in there]
            if np.median([m.any(1).mean() for m in told]) > 0.6 and max(abs(way)) > 0.2:
                lines = [_behind(m) for m in told]
                found = turned, back, count, _onward(there, lines, count, told[0].shape[1])
        self.wipers[join.after] = found
        return found

    def _wiped(self, wiper, join, a, t, u, out):
        """One edge along the back of what crosses the picture, from side to side: nothing of the first shot is left behind."""
        W, H = self.size
        turned, back, count, lines = wiper
        slope, at = (np.interp(u * count, np.arange(count + 1), lines[:, k]) for k in (0, 1))
        high, wide = (W // 2, H // 2) if turned else (H // 2, W // 2)
        # It was in the picture already when the join began: the edge comes after it from the side, and catches up.
        begun = lines[0, 0] * high / 2 + lines[0, 1]
        if begun > 0:
            at -= begun * (1 - float(_step(np.float32(u / 0.35))))
        y, x = np.mgrid[0:high, 0:wide].astype(np.float32)
        far = slope * y + at - x
        gone = _step(far / (1.5 + join.soft * wide * 0.3) + 0.5)
        # Its back is not quite straight; well behind the line there is nothing of it.
        now = _towards(self._thing(join, a, t, np.diag([0.5, 0.5, 1]), W // 2, H // 2), turned, back)
        gone = np.minimum(gone, np.maximum(1 - now, _step(far / (0.04 * wide) - 0.5)))
        gone = cv2.resize(np.ascontiguousarray(_towards(gone, turned, back, undo=True)), (W, H))
        if join.moves:
            gone = cv2.warpPerspective(gone, out(0.0), (W, H), borderValue=1.0)
        return np.maximum(gone, _step(np.float32((u - 0.85) / 0.15)))

    def _thing(self, join, a, t, matrix, w, h, name=None):
        """Where what a join goes by is at a moment: a mark, or something drawn."""
        name = name or join.of
        for d in self.drawn:
            if d.name == name and d.shot is a:
                cover = self._layer([d], t, None, *self.size)[..., 3].astype(np.float32) / 255
                return cv2.resize(cover, (w, h), interpolation=cv2.INTER_AREA)
        return self._matte(a, [a.marks[name]], t, matrix @ a.camera(t), w, h)

    def _matte(self, shot, marks, t, matrix, W, H):
        """The outlines of marks together, as they stand in the film's picture."""
        total = np.zeros((H, W), np.float32)
        at = shot.shown_at(t)
        for mark in marks:
            for n, share in _near(mark.place(at)):
                o = mark.outline(n)
                M = matrix @ np.diag([1 / o.shape[1], 1 / o.shape[0], 1])
                one = (
                    cv2.warpPerspective(o, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(
                        np.float32
                    )
                    / 255
                )
                total = np.maximum(total, one) if share == 1 else total + one * share
        return np.clip(total, 0, 1)


    def _place(self, d, t):
        """What is laid over the picture, stuck to it: from its own frame to the film's, and that frame's size."""
        W, H = self.size
        dx, dy = d.moved
        moved = np.array([[1, 0, dx * W], [0, 1, dy * H], [0, 0, 1.0]])
        if not d.stick:
            return moved, (W, H)
        shot = d.shot
        camera = shot.camera(t)
        if of := d.said.get("of_footage"):
            # Laid out over the footage's own picture as it is at that second, and going along from there.
            size = H * shot.clip.width / shot.clip.height, H
            goes = np.eye(3) if d.stick == "footage" else d.stuck.matrix(shot.shown_at(t)) @ np.linalg.inv(d.stuck.matrix(float(of)))
            return moved @ camera @ goes @ np.diag([1 / size[0], 1 / size[1], 1.0]), size
        mark = d.stuck
        inside = lambda q: mark.matrix(shot.shown_at(q))
        if mark.kind == "surface":
            tl, tr, br, bl = (np.array(p) * [shot.clip.width, shot.clip.height] for p in mark.points)
            wide, high = (
                (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2,
                (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2,
            )
            size = (H * (d.said.get("aspect") or mark.aspect or wide / max(1, high)), H)
            lay = cv2.getPerspectiveTransform(
                np.float32([[0, 0], [size[0], 0], size, [0, H]]), np.float32(mark.points)
            ).astype(float)
            return moved @ camera @ inside(t) @ lay, size
        t0 = max(0.0, min(shot.seconds, d.start))
        first = shot.camera(t0) @ inside(t0)
        return moved @ camera @ inside(t) @ np.linalg.inv(first), (W, H)

    def _layer(self, things, t, carry, W, H, move=0.0):
        rows = []
        for d in things:
            q = d.there(t - d.start + move / self.fps)
            if q is not None:
                place, frame = self._place(d, t + move / self.fps)
                rows.append((d, q, (carry(move) if carry else np.eye(3)) @ place, frame))
        return layer(rows, W, H)

    def _shot(self, shot, t, n, carry=None, want=None):
        W, H = self.size
        lift = np.diag([1.0, 1.0, 1.0])
        stand = lambda s: (carry(s) if carry else lift) @ shot.camera(t + s / self.fps)
        speed = shot.speed(max(0, min(shot.seconds, t)))
        source = shot.clip.shown(shot.shown_at(t), None if shot.as_filmed else speed, self.fps)
        h, w = source.shape[:2]
        size = np.diag([1 / w, 1 / h, 1.0])
        corners = np.array([[0, 0, 1], [W, 0, 1], [W, H, 1], [0, H, 1], [W / 2, H / 2, 1.0]]).T
        a, b = (stand(s) for s in (-0.25, 0.25))
        q = a @ np.linalg.inv(b) @ corners
        far = float(np.linalg.norm(q[:2] / q[2] - corners[:2], axis=0).max()) * 1080 / min(W, H)
        many = int(min(28, max(1, math.ceil(far / 5))))
        places = [0.0] if many == 1 else [((k + 0.5) / many - 0.5) * 0.5 for k in range(many)]
        lit = linear(source)
        flag = cv2.INTER_CUBIC if many == 1 else cv2.INTER_LINEAR
        shrink = 1 / max(1e-6, abs(np.linalg.det(((stand(0) @ size) / (stand(0) @ size)[2, 2])[:2, :2])) ** 0.5)
        if shrink > 1.7:
            k = 1 / shrink
            lit = cv2.resize(lit, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            size = np.diag([1 / lit.shape[1], 1 / lit.shape[0], 1.0])
        put = lambda picture, M: cv2.warpPerspective(
            picture, M @ size, (W, H), flags=flag, borderMode=cv2.BORDER_REFLECT_101
        )
        base = sum(put(lit, stand(s)) for s in places) / len(places)
        base = np.clip(base, 0, None)
        # An outline blurs with the picture it belongs to; sharp, a rim of the old place would stay around what is cut out.
        open_for = places if many <= 12 else [((k + 0.5) / 12 - 0.5) * 0.5 for k in range(12)]
        matte = lambda marks, move=lift: (
            sum(self._matte(shot, marks, t, stand(s) @ move, W, H) for s in open_for) / len(open_for)
        )
        if carry:
            cover = self._cover(carry)
            if cover.min() < 0.999:
                # Beyond its edge there is no picture. What stands in for it stays out of focus, so that nobody looks there.
                q = 8
                away = cv2.GaussianBlur(
                    cv2.resize(base, (W // q, H // q), interpolation=cv2.INTER_AREA), (0, 0), H / q * 0.05
                )
                cover = cv2.GaussianBlur(
                    cv2.erode(cover[..., 0] if cover.ndim == 3 else cover, np.ones((9, 9))), (0, 0), H * 0.02
                )[..., None]
                base = base * cover + cv2.resize(away, (W, H), interpolation=cv2.INTER_CUBIC) * (1 - cover)
        if shot.mosaic:
            base = self._blocks(shot, base, t, carry)
        nearer = shot.depth(max(0, min(shot.seconds, t))) if shot.depth_of else 0
        if nearer:
            mark = shot.marks[shot.depth_of]
            c = mark.matrix(shot.shown_at(t)) @ [
                np.mean([p[0] for p in mark.points] or [0.5]),
                max([p[1] for p in mark.points] or [1.0]),
                1,
            ]
            grow = np.array(
                [[1 + nearer, 0, -nearer * c[0] / c[2]], [0, 1 + nearer, -nearer * c[1] / c[2]], [0, 0, 1.0]]
            )
            m = matte([mark], grow)[..., None]
            base = base * (1 - m) + sum(put(lit, stand(s) @ grow) for s in places) / len(places) * m
            shot_grow = grow
        else:
            shot_grow = None
        if shot.look.on:
            mask = matte([shot.marks[r] for r in np.atleast_1d(shot.look.region)]) if shot.look.region else None
            base = shot.look.apply(base, max(0, min(shot.seconds, t)), n, mask)
        alpha = None
        if want in shot.marks:
            alpha = matte([shot.marks[want]], shot_grow if shot_grow is not None and want == shot.depth_of else lift)
        for d in self.drawn:
            local = d.there(t - d.start)
            if d.shot is not shot or local is None:
                continue
            quick = 9 if d.moving(local, 1 / self.fps) else 1
            times = places if many >= quick else [((k + 0.5) / quick - 0.5) * 0.5 for k in range(quick)]
            made = sum(self._layer([d], t, carry, W, H, s).astype(np.float32) for s in times) / len(times) / 255
            cover = made[..., 3:]
            if want == d.name:
                alpha = made[..., 3].copy()
            if d.behind:
                hidden = (
                    1
                    - matte(
                        d.behind,
                        shot_grow if shot_grow is not None and any(b.name == shot.depth_of for b in d.behind) else lift,
                    )[..., None]
                )
                # Where something new comes to lie behind it, its edge must not still carry the light of the old place.
                if cover.max() > 0.02 and (there := _around((cover[..., 0] > 0) & (hidden[..., 0] < 1), round(H * 0.075))):
                    clean = _own(base[there], 1 - hidden[there][..., 0], H)
                    base = base.copy()
                    base[there] += (clean - base[there]) * cover[there] * (1 - hidden[there])
                cover = cover * hidden
                if want == d.name:
                    # Whoever stands before it stands before what is seen through it as well.
                    alpha = alpha * hidden[..., 0]
            colour = np.zeros((H, W, 3), np.float32)
            there = _around(made[..., 3] > 0, 1)
            if d.fill:
                colour = self._shot(d.inner, local, n, carry)[0]
            elif there:
                colour[there] = _to_light(made[there][..., 2::-1] / np.maximum(made[there][..., 3:], 1e-4))
                if d.behind and cover.max() > 0.02:
                    colour = _near_it(colour, base, 1 - hidden[..., 0], H, n, there)
            else:
                continue
            base = _laid(base, colour, cover, d, local, H)
        return np.asarray(base, np.float32), alpha


def _signed(alpha):
    """How far inside an outline (above 0) or outside it every place is, in pixels."""
    h, w = alpha.shape
    small = (cv2.resize(alpha, (w // 2, h // 2)) > 0.5).astype(np.uint8)
    if not small.any():
        return np.full((h, w), -1.0, np.float32)
    d = cv2.distanceTransform(small, cv2.DIST_L2, 5) - (
        cv2.distanceTransform(1 - small, cv2.DIST_L2, 5) if not small.all() else 0
    )
    return cv2.resize(cv2.GaussianBlur(d.astype(np.float32), (0, 0), h / 400), (w, h)) * 2


def _near_it(colour, base, alpha, H, n, there):
    """What lies behind somebody, close to them: a little of their shade falls on it, and it has the grain of the picture
    they are in. Clean and evenly lit beside them, it looks pasted on however well they are cut out."""
    small = cv2.resize(alpha, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), max(0.5, 9 * H / 720 / 4))
    lift = np.float32([[1, 0, 3 * H / 720], [0, 1, 4 * H / 720]])
    shade = cv2.warpAffine(
        cv2.resize(small, alpha.shape[::-1]), lift, alpha.shape[::-1], borderMode=cv2.BORDER_REPLICATE
    )
    light = cv2.resize(base @ LUMA[::-1], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_NEAREST).astype(np.float32)
    seen = _to_shown(light)
    much = min(0.012, 1.4 * float(np.median(np.abs(seen - cv2.GaussianBlur(seen, (0, 0), 1)))))
    grain = np.random.default_rng(n).normal(0, 1, (alpha.shape[0], alpha.shape[1])).astype(np.float32)
    grain = cv2.GaussianBlur(grain, (0, 0), max(0.4, 0.8 * H / 720))
    grain *= much / max(1e-6, float(grain.std()))
    # there: where the thing is; nothing else of it is seen.
    shown = np.zeros_like(colour)
    shown[there] = _to_light(_to_shown(colour[there]) + grain[there][..., None]) * (1 - 0.3 * shade[there][..., None])
    return shown


def _own(picture, alpha, H):
    """At its edge a thing cut out keeps its own colour, not that of the place it stood before."""
    # What it has just inside its edge says what colours it can have there: lighter or darker than all of them is the
    # light of the old place. Everything between is its own, a seam, a shoe, a strand of hair, and stays as it is.
    ring = lambda much: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(1, round(much * H / 720)) + 1,) * 2)
    deep = (cv2.erode(alpha, ring(2.5)) > 0.97)[..., None]
    calm = cv2.GaussianBlur(picture, (0, 0), max(0.4, 0.8 * H / 720)).astype(np.float32)
    high = cv2.dilate(np.where(deep, calm, -1).astype(np.float32), ring(6))
    low = -cv2.dilate(np.where(deep, -calm, -999).astype(np.float32), ring(6))
    told = high[..., :1] >= 0
    held = np.where(told, np.clip(picture, np.minimum(low, high), np.maximum(low, high)), picture)
    held = np.where(deep, picture, held)
    if (alpha[~told[..., 0]] > 0.02).any():
        # Blurred far in a fast movement, or thin all over: from the nearest that is known.
        held = np.where(told, held, _filled(picture, alpha, H))
    return held


def _filled(picture, alpha, H):
    """A picture whose every place takes the colour of the nearest that is surely the thing's."""
    # A bright place shines a little way over the edge of what stands before it, so its own colour is taken from further in.
    k = 2 * max(1, round(4.0 * H / 1080)) + 1
    sure = _step((cv2.erode(alpha, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))) - 0.9) / 0.09)[..., None]
    own = picture
    # From the nearest that is known; what blurs far in a fast movement is reached from further away.
    for q, s in ((16, 9.0), (8, 6.0), (4, 6.0), (2, 4.0), (1, 4.0)):
        small = np.dstack([picture * sure, sure]).astype(np.float32)
        size = alpha.shape[::-1]
        small = cv2.resize(small, (size[0] // q, size[1] // q), interpolation=cv2.INTER_AREA) if q > 1 else small
        near = cv2.GaussianBlur(small, (0, 0), max(1.0, s * H / 1080))
        near = cv2.resize(near, size, interpolation=cv2.INTER_LINEAR) if q > 1 else near
        known = _step(near[..., 3:] / 0.08)
        own = near[..., :3] / np.maximum(near[..., 3:], 1e-3) * known + own * (1 - known)
    return picture * sure + own * (1 - sure)


def _laid(base, colour, cover, d, t, H):
    """What is drawn, laid on the picture: taking on its light and grain (blend), or giving light itself (light)."""
    blend, light, glow, shadow = d.blend(t), d.light(t), d.glow(t), d.shadow(t)
    if not (shadow or glow or light or blend):
        # Nothing of it reaches further than it lies itself.
        there = _around(cover[..., 0] > 0, 0)
        if there is None:
            return base
        out = np.array(base, np.float32)
        out[there] += (colour[there] - out[there]) * cover[there]
        return out
    if shadow:
        far = cv2.GaussianBlur(cover, (0, 0), 0.02 * H)
        base = base * (1 - 0.55 * shadow * (far if far.ndim == 3 else far[..., None]))
    if blend:
        lum = np.maximum(_lum(np.asarray(base, np.float32))[..., 0], 0)
        small = cv2.resize(lum, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        around = cv2.resize(cv2.GaussianBlur(small, (0, 0), 0.05 * H), lum.shape[::-1])
        whole = float((lum * cover[..., 0]).sum() / max(1.0, cover.sum()))
        # The light that falls there, and how rough the ground is: the paint takes on both.
        there = _around(cover[..., 0] > 0, 0)
        if there is not None:
            fall = np.clip(around[there] / max(0.02, whole), 0.3, 2.2) ** 0.9
            rough = np.clip((lum[there] + 0.02) / (around[there] + 0.02), 0.25, 2.2) ** 0.8
            lit = np.clip((fall * rough) * min(1.6, 0.35 + 1.5 * whole**0.5), 0, 2.0)[..., None]
            colour = np.array(colour, np.float32)
            colour[there] *= 1 - blend + lit * blend
        cover = cover * (1 - 0.1 * blend)
    out = base * (1 - cover * (1 - min(1.0, light) * 0.85)) + colour * cover * (1 + 1.4 * light)
    if glow or light:
        bright = cv2.resize(colour * cover, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        far = sum(cv2.GaussianBlur(bright, (0, 0), s * H / 4) * w for s, w in ((0.008, 0.6), (0.03, 0.45), (0.09, 0.4)))
        out = out + cv2.resize(far, (base.shape[1], base.shape[0])) * (glow + 0.5 * light) * 0.8
    return out


def _heart(mask):
    """Where there is most of a thing: of places as good as equal the one nearest its middle, the same at any size."""
    far = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    y, x = np.nonzero(far >= 0.85 * far.max())
    sides = cv2.boundingRect(mask.astype(np.uint8))
    middle = sides[0] + sides[2] / 2, sides[1] + sides[3] / 2
    k = int(((x - middle[0]) ** 2 + (y - middle[1]) ** 2).argmin())
    return float(x[k]), float(y[k])


def _towards(mask, turned, back, undo=False):
    """A picture turned so that what crosses it goes to the right, or turned back."""
    if undo:
        mask = mask[:, ::-1] if back else mask
        return mask.T if turned else mask
    mask = mask.T if turned else mask
    return mask[:, ::-1] if back else mask


def _behind(mask):
    """The straight line along the back of a thing that goes to the right: (slope, where it is at the top)."""
    rows = np.flatnonzero(mask.any(1))
    edge = mask[rows].argmax(1).astype(np.float32)
    # What still touches the side it comes from has nothing behind it yet.
    if (edge < 2).mean() > 0.5:
        return None
    keep = np.ones(len(rows), bool)
    for _ in range(3):
        slope, at = np.polyfit(rows[keep], edge[keep], 1) if keep.sum() > 8 else (0.0, float(np.median(edge)))
        off = np.abs(slope * rows + at - edge)
        keep = off <= max(2.0, 1.5 * float(np.median(off)))
    return float(np.clip(slope, -1.0, 1.0)), float(at)


def _onward(there, lines, count, wide):
    """That line for every moment, also before it can be seen and after the thing is lost sight of."""
    known = [(k, one) for k, one in zip(there, lines) if one is not None]
    if not known:
        return np.array([[0.0, -1.0]] * (count + 1))
    slope = float(np.median([one[0] for _, one in known]))
    # Where it was followed no further its outline stands still; it went on all the same.
    while len(known) > 3 and abs(known[-1][1][1] - known[-2][1][1]) < 0.3:
        known.pop()
    while len(known) > 3 and abs(known[0][1][1] - known[1][1][1]) < 0.3:
        known.pop(0)
    moments = np.array([k for k, _ in known], np.float32)
    at = np.maximum.accumulate(np.array([one[1] for _, one in known], np.float32))
    told = np.interp(np.arange(count + 1), moments, at)
    first, last = int(moments[0]), int(moments[-1])
    if first > 0:
        # Before it is first seen whole it came at the same pace.
        pace = max(
            0.5, float(at[min(4, len(at) - 1)] - at[0]) / max(1.0, float(moments[min(4, len(at) - 1)] - moments[0]))
        )
        told[:first] = at[0] - pace * np.arange(first, 0, -1)
    if last < count and len(known) > 1:
        reach = min(4, len(known) - 1)
        pace = max(0.5, float(at[-1] - at[-1 - reach]) / max(1.0, float(moments[-1] - moments[-1 - reach])))
        told[last:] = at[-1] + pace * np.arange(count + 1 - last)
    return np.stack([np.full(count + 1, slope), told], 1)


def _swept(one, other):
    """All that lies between where a thing was and where it is, each of its pieces with the one nearest to it."""
    pieces = lambda m: [
        c
        for c in cv2.findContours((m > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        if cv2.contourArea(c) > 4
    ]  # noqa: E731
    made, there = np.zeros_like(one), pieces(other)
    middle = lambda c: c.reshape(-1, 2).mean(0)  # noqa: E731
    for c in pieces(one):
        if there:
            near = min(
                there,
                key=lambda o: float(
                    np.linalg.norm(middle(o) - middle(c)) + abs(cv2.contourArea(o) - cv2.contourArea(c)) ** 0.5
                ),
            )
            cv2.fillConvexPoly(made, cv2.convexHull(np.concatenate([c, near])), 1.0)
    return made


def _step(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _near(at):
    n, p = int(at), at - int(at)
    return [(n, 1)] if p < 0.08 else [(n + 1, 1)] if p > 0.92 else [(n, 1 - p), (n + 1, p)]


def _share(M, k, W, H):
    """Only so much of a movement of the picture around its middle."""
    if k == 1:
        return M
    s, a = abs(np.linalg.det(M[:2, :2])) ** 0.5, math.atan2(M[1, 0], M[0, 0])
    p = M @ [W / 2, H / 2, 1]
    return _similar((p[0] - W / 2) * k, (p[1] - H / 2) * k, s**k, a * k, W / 2, H / 2)
