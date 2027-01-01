"""The footage and what is marked in it, as the drawing of the frames reads them: from files that are already there."""

import functools
import json
from pathlib import Path

import cv2
import numpy as np


def picture(path, grey=False):
    """A picture file, or None when there is none. OpenCV itself cannot open a path with Chinese in it on Windows."""
    try:
        data = np.fromfile(str(path), np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE if grey else cv2.IMREAD_COLOR)


@functools.lru_cache(maxsize=4)
def _places(w, h):
    return np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))


class Clip:
    """A shot's whole footage: its frames at any second, counted from the footage's own beginning."""

    def __init__(self, name, said, quick=False):
        self.name, self.folder, self.quick = name, Path(said["folder"]), quick
        self.rate, self.count = float(said["rate"]), int(said["frames"])
        self.width, self.height = said["width"], said["height"]
        self.seconds = (self.count - 1) / self.rate

    @functools.lru_cache(maxsize=10)
    def frame(self, n):
        n = max(0, min(self.count - 1, int(n)))
        found = picture(self.folder / f"{n + 1:05d}.jpg")
        if found is None:
            raise FileNotFoundError(f"frame {n} of {self.name}")
        return found

    @functools.lru_cache(maxsize=6)
    def pair(self, n):
        """How everything moved from one frame to the next and back, and where that cannot be told."""
        a, b = self.frame(n), self.frame(n + 1)
        # A small working picture does not show how finely the movement was found.
        w = 480 if self.quick else 640
        h = round(w * a.shape[0] / a.shape[1])
        small = [cv2.resize(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY), (w, h), interpolation=cv2.INTER_AREA) for p in (a, b)]
        find = cv2.DISOpticalFlow_create(
            cv2.DISOPTICAL_FLOW_PRESET_FAST if self.quick else cv2.DISOPTICAL_FLOW_PRESET_MEDIUM
        )
        full = lambda f: cv2.resize(f, (a.shape[1], a.shape[0])) * np.float32([a.shape[1] / w, a.shape[0] / h])
        there, back = find.calc(small[0], small[1], None), find.calc(small[1], small[0], None)
        x, y = _places(w, h)
        returned = cv2.remap(
            back, x + there[..., 0], y + there[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        off = np.linalg.norm(there + returned, axis=2)
        unsure = (off > np.maximum(1.5, 0.15 * np.linalg.norm(there, axis=2))).astype(np.float32)
        return full(there), full(back), cv2.resize(cv2.GaussianBlur(unsure, (0, 0), 3), (a.shape[1], a.shape[0]))

    def between(self, at):
        """The picture at a place between two frames, worked out from how everything moved."""
        n = int(np.floor(at))
        p = float(at) - n
        if p < 0.08 or n + 1 >= self.count:
            return self.frame(n)
        if p > 0.92:
            return self.frame(n + 1)
        a, b = self.frame(n), self.frame(n + 1)
        there, back, unsure = self.pair(n)
        x, y = _places(*a.shape[1::-1])
        moved = lambda one, flow, k: cv2.remap(
            one, x - k * flow[..., 0], y - k * flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        good = cv2.addWeighted(moved(a, there, p), 1 - p, moved(b, back, 1 - p), p, 0)
        # Where it cannot be told how something moved, the nearer frame is shown.
        lost = unsure > 0.02
        if lost.any():
            k, near = unsure[lost][:, None], (a if p < 0.5 else b)[lost]
            good[lost] = (good[lost] * (1 - k) + near * k + 0.5).astype(np.uint8)
        return good

    def shown(self, second, speed, film_rate):
        """What the shutter sees: one moment, or all that went past it when the footage runs fast. No speed: as filmed,
        so every picture is one of the footage's own."""
        at = min(max(0.0, second * self.rate), self.count - 1.001)
        if speed is None:
            return self.frame(int(at + 0.01))
        passed = abs(speed) * self.rate / film_rate * 0.5
        if passed < 1.0:
            return self.between(at)
        # Few moments far apart show the same thing several times over; many close together run into one another.
        n = min(13, int(np.ceil(passed * 3)) + 1)
        many = [self.between(min(max(0.0, at + passed * (k / (n - 1) - 0.5)), self.count - 1.001)) for k in range(n)]
        return (sum(m.astype(np.float32) for m in many) / n).astype(np.uint8)


class Mark:
    """Something found in the footage: where it goes (for following) and its outline (for standing in front)."""

    def __init__(self, name, said):
        self.name, self.kind, self.folder = name, said["kind"], Path(said["folder"])
        self.points, self.aspect, self.fine = said.get("points") or [], said.get("aspect"), float(said.get("fine", 0))
        meta = json.loads((self.folder / "meta.json").read_text(encoding="utf-8"))
        self.rate, self.first, self.told = float(meta["rate"]), meta["first"], meta.get("told") or {}
        self.way = [np.array(m, float).reshape(3, 3) for m in meta["way"]]

    @functools.lru_cache(maxsize=6)
    def outline(self, k):
        """The outline at one of the mark's own frames (see place)."""
        k = max(0, min(len(self.way) - 1, k))
        if self.kind not in ("subject", "people", "passing"):
            return None
        fine = picture(self.folder / f"{k:05d}-{round(self.fine * 100)}.png", grey=True) if self.fine else None
        return picture(self.folder / f"{k:05d}.png", grey=True) if fine is None else fine

    def place(self, second):
        """The mark's own (fractional) frame at a second of the footage."""
        return min(max(0.0, second * self.rate - self.first), len(self.way) - 1.0)

    def matrix(self, second):
        """Where the mark is at a second of the footage, against where it was marked; in shares of the picture."""
        x = self.place(second)
        n = min(int(x), len(self.way) - 2) if len(self.way) > 1 else 0
        p = x - n
        return self.way[n] if len(self.way) == 1 else self.way[n] * (1 - p) + self.way[n + 1] * p
