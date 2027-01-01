"""The layers of a film as see-through pictures: the AI's HTML, shown in a sealed page at the moments that are asked for."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clipen import on_disk
from clipen.painting import quiet
from clipen.post.crew import gently, memory

from . import letters, paper, recolour

PAGE = Path(__file__).with_name("page")
SILENCE, HUNG = 120, 30
# Of what a layer shows, the share that has to be elsewhere a frame later for the shutter to be seen in it.
QUICK, OPEN, MOMENTS, FEW = 0.3, 0.5, 11, 4
_FOOTAGE = re.compile(r"""<footage\b((?:"[^"]*"|'[^']*'|[^>"'])*?)/?>(?:\s*</footage\s*>)?""", re.I)


# The socket of the Clipen that draws for these tools (outside.py); None in a process that draws itself.
ROOM = None


class NotDrawn(RuntimeError):
    """why: the kind of it, one of ways.WHY, which is only counted."""

    def __init__(self, text, why="not_drawn"):
        super().__init__(text)
        self.faults = [(why, "layer")]


class _Hung(Exception):
    pass


def painter():
    """The command of the app's own program, or None: then the browser Clipen draws its other graphics with."""
    from clipen.painting.drawing import painter as the_app

    value = os.environ.get("CLIPEN_FILM_PAINTER")
    return json.loads(value) if value else the_app()


def fonts():
    from clipen.painting.drawing import fonts as known

    return {k: Path(v) for k, v in known().items()}


_guard, _turns = threading.Lock(), {}
# So many pages draw at once, whichever shots and layers they draw.
PAGES = max(1, min(5, (os.cpu_count() or 2) // 2))
_PAGES = threading.BoundedSemaphore(PAGES)


def _turn(folder):
    with _guard:
        return _turns.setdefault(str(folder), threading.RLock())


class Sheets:
    """Draws the frames of layers and keeps them under what they were made of."""

    def __init__(self, folder, film, clips, rate, scale, cancel=None):
        """clips: {name: {key, folder, rate, frames}} of the footage played inside layers."""
        self.folder, self.film, self.clips, self.rate, self.scale = Path(folder), film, clips, rate, scale
        self.cancel, self.beside, self.slowly, self.room = cancel or threading.Event(), False, False, None
        self.shared_trouble, self.layers, self._writing = [], [], threading.Lock()
        self.shared = hashlib.sha256(
            json.dumps([film.style, film.script, _drawn_by(), scale, rate], default=str).encode()
        ).hexdigest()

    def add(self, layer, size, seconds, own=None):
        """The folder its pictures go to. own: (clip, the second of it at every frame) of the picture of its shot."""
        html = recolour.over(_FOOTAGE.sub(r"<clip-footage\1></clip-footage>", layer.html), layer.said.get("colours"), layer.said.get("tells"))
        html = letters.over(html, layer.said.get("type"), layer.said.get("only"))
        # What a person did to it since it was designed. The last is how long it was then, where it lasts longer or shorter now.
        by_hand = {k: layer.said[k] for k in ("move", "scale", "designed") if layer.said.get(k) and (k != "designed" or abs(layer.said[k] - seconds) > 1e-3)}
        move, more = by_hand.pop("move", None), json.dumps(by_hand) if by_hand else ""
        # What is clear in a clip was filled in before it was kept so.
        clear = sorted({name for name, *_ in paper.footage_in(layer.html) if (self.clips.get(name) or {}).get("clear")} | ({own[0]} if own and (self.clips.get(own[0]) or {}).get("clear") else set()))
        key = hashlib.sha256(f"{self.shared} {layer.name} {html} {size} {seconds:.4f}{own or ''}{move or ''}{clear or ''}{more}".encode()).hexdigest()[:24]
        self.layers.append({"name": layer.name, "html": html, "width": size[0], "height": size[1], "seconds": seconds, "own": own, "move": move, **by_hand, "folder": self.folder / key})
        on_disk.folder(self.layers[-1]["folder"])
        return self.layers[-1]["folder"]

    def draw(self, wanted, blurred=False):
        """wanted: {number of the layer: its frames}. blurred: what moves quickly is seen as a camera would see it."""
        # A layer is drawn by one at a time: what the first has drawn the second does not draw again.
        turns = [_turn(self.layers[n]["folder"]) for n in sorted(wanted, key=lambda n: str(self.layers[n]["folder"]))]
        for one in turns:
            one.acquire()
        try:
            self._draw(wanted, blurred)
        finally:
            for one in turns:
                one.release()

    def _draw(self, wanted, blurred):
        jobs = [
            (n, k / self.rate, self.layers[n]["folder"] / f"{k:05d}.png")
            for n in sorted(wanted)
            for k in sorted(wanted[n])
            if not on_disk.there(self.layers[n]["folder"] / f"{k:05d}.png")
        ]
        if blurred:
            # Every frame first as it stands, then those that are quick once more, at several moments of one exposure.
            plain = [(n, t, f.with_name(f"plain-{f.name}")) for n, t, f in jobs]
            self._side_by_side([j for j in plain if not on_disk.there(j[2])])
            parts = {}
            for n in sorted(wanted):
                where, frames = self.layers[n]["folder"], sorted(wanted[n])
                quick = {k: by for k, by in self._quick(where, frames).items() if not on_disk.there(where / f"{k:05d}.png")}
                # What never rests was drawn to be seen moving; it needs less than what comes in once and quickly.
                most = MOMENTS if len(quick) < 0.6 * len(frames) or len(frames) < 12 else FEW
                for k, by in quick.items():
                    count = max(FEW, round(most * min(1, by)))
                    parts[n, k] = [
                        (n, max(0.0, k + ((m + 0.5) / count - 0.5) * OPEN) / self.rate, where / f"part-{k:05d}-{m}.png") for m in range(count)
                    ]
            self._side_by_side([p for some in parts.values() for p in some])
            # Each holds two pictures of the page's size while it works.
            with ThreadPoolExecutor(max(4, min(8, os.cpu_count() or 4)) if self.scale <= 1 else max(1, min(4, int((memory() or 16) / 8)))) as pool:
                list(pool.map(lambda one: _together([f for *_, f in one[1]], self.layers[one[0][0]]["folder"] / f"{one[0][1]:05d}.png"), parts.items()))
            for _, _, f in jobs:
                kept = f.with_name(f"plain-{f.name}")
                if kept.is_file():
                    kept.unlink() if f.is_file() else os.replace(kept, f)
        else:
            self._side_by_side(jobs)

    def _quick(self, where, frames):
        """{frame: how much of what it shows is elsewhere a frame earlier or later, where that is much}"""
        import cv2
        import numpy as np

        def small(k):
            path = where / f"plain-{k:05d}.png"
            path = path if path.is_file() else where / f"{k:05d}.png"
            one = as_drawn(path)
            one = cv2.resize(one, (240, max(2, round(240 * one.shape[0] / one.shape[1]))), interpolation=cv2.INTER_AREA).astype(np.float32)
            return one[..., :3] * one[..., 3:] / 255

        def file(k):
            path = where / f"plain-{k:05d}.png"
            return os.stat(path if path.is_file() else where / f"{k:05d}.png").st_ino or -k

        # Frames in which nothing moved are one file under several names.
        same = {k: file(k) for k in frames}
        first = {one: k for k, one in reversed(same.items())}
        with ThreadPoolExecutor(4) as pool:
            seen = dict(zip(first, pool.map(small, first.values())))
        looks = {k: seen[one] for k, one in same.items()}
        found = {}
        for k in frames:
            if k - 1 in looks and same[k] != same[k - 1]:
                a, b = looks[k - 1], looks[k]
                by = float(np.abs(a - b).sum() / max(1.0, a.sum(), b.sum()))
                if by > QUICK:
                    found |= {n: max(found.get(n, 0), by) for n in (k - 1, k)}
        return found

    def _side_by_side(self, jobs):
        """Several pages at once where there is much to draw; a layer stays with one page, in the order of its time."""
        if not jobs:
            return
        hands = 1 if self.slowly else min(PAGES, 1 + len(jobs) // 40)
        rows = [[] for _ in range(hands)]
        for n in sorted({j[0] for j in jobs}, key=lambda n: -sum(j[0] == n for j in jobs)):
            min(rows, key=len).extend(sorted(j for j in jobs if j[0] == n))
        failed = []

        def work(row):
            try:
                self._run(row)
            except Exception as error:  # noqa: BLE001 - told below, by whoever waits for all of them
                failed.append(error)

        threads = [threading.Thread(target=work, args=(row,)) for row in rows if row]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if failed:
            raise failed[0]

    def _run(self, jobs):
        with _PAGES:
            try:
                return self._on_a_page(jobs, HUNG)
            except _Hung:
                # Not every silence is a loop that does not end: a browser can stop answering. Another one is given longer.
                return self._on_a_page(jobs, SILENCE)

    def _on_a_page(self, jobs, patience, again=False):
        used = sorted({j[0] for j in jobs})
        command = painter()
        asks = ROOM if command is None else None
        # Whoever draws for these tools looks for the job among the film's own things and nowhere else.
        where = {"prefix": "clipen-film-"} if asks is None else {"prefix": ".drawing-", "dir": self.folder}
        with tempfile.TemporaryDirectory(**where, ignore_cleanup_errors=True) as temporary:
            folder = Path(temporary).resolve() if asks is None else Path(temporary)
            files = {name: str(PAGE / name) for name in ("index.html", "page.js")} | {"job.json": str(folder / "job.json")}
            named = {}
            for n, (family, path) in enumerate(fonts().items()):
                files[f"font/{n}{path.suffix}"] = str(path)
                named[family] = f"font/{n}{path.suffix}"
            job = {
                "layers": [{k: v for k, v in self.layers[n].items() if k != "folder"} for n in used],
                "wanted": [{"layer": used.index(n), "second": round(t, 6), "file": str(f)} for n, t, f in jobs],
                "style": self.film.style + _elsewhere(self.layers[n] for n in used),
                "script": self.film.script,
                "clips": {k: {"key": v["key"], "rate": v["rate"], "frames": v["frames"], **({"clear": True} if v.get("clear") else {})} for k, v in self.clips.items()},
                "fonts": named,
                "scale": self.scale,
                **({"larger": (PAGE / "larger.js").read_text(encoding="utf-8")} if self.scale > 1 else {}),
                "rate": self.rate,
                "files": files,
                "folders": {f"clip/{v['key']}/": v["folder"] for v in self.clips.values()},
            }
            (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
            room = None if again or asks is not None else self.room or quiet.room()
            command = [*command, "--clipen-film", str(folder)] if command else [sys.executable, "-m", "clipen.onefilm.browser", str(folder)]
            environment = {**os.environ}
            environment.pop("ELECTRON_RUN_AS_NODE", None)
            with open(folder / "errors.txt", "wb") as errors:
                try:
                    process = quiet.Asked(asks or room, folder, self.beside) if asks is not None or room else None
                except OSError as error:
                    if asks is not None:
                        raise NotDrawn(f"Clipen draws the layers and does not answer any more ({error}); nothing of the film itself is wrong", "not_ours") from error
                    process = room = None  # The app was closed meanwhile.
                if process is None:
                    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, env=environment)
                    if self.beside:
                        gently(process)
                heard, before = time.monotonic(), -1
                try:
                    while process.poll() is None and not (folder / "result.json").is_file():
                        if self.cancel.is_set():
                            raise NotDrawn("called off")
                        done = (folder / "done.txt").stat().st_size if (folder / "done.txt").is_file() else 0
                        if done != before:
                            heard, before = time.monotonic(), done
                        if time.monotonic() - heard > patience:
                            if patience < SILENCE:
                                raise _Hung
                            name = self.layers[jobs[min(max(0, before), len(jobs) - 1)][0]]["name"]
                            raise NotDrawn(f'layer "{name}": one frame took more than {SILENCE} s; look for a loop that does not end', "too_slow")
                        time.sleep(0.03)
                    try:
                        process.wait(5)
                    except subprocess.TimeoutExpired:
                        pass
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
            try:
                answer = json.loads((folder / "result.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                if room and not self.room and not again:
                    quiet.gave_up(room)
                    return self._on_a_page(jobs, patience, again=True)
                tail = quiet.why(process) or (folder / "errors.txt").read_text(errors="replace")[-400:]
                answer = {"error": f"the page ended without an answer {tail}"}
            if answer.get("error"):
                raise NotDrawn(answer["error"])
            with self._writing:
                for n in used:
                    # Kept beside the pictures: they are not drawn again, and what was found of them still holds.
                    name, folder = self.layers[n]["name"], self.layers[n]["folder"]
                    told = _told(folder)
                    told["trouble"] = sorted({*told["trouble"], *(t for t in answer["trouble"] if t.startswith(f"{name}: "))})
                    told["said"] |= {Path(f).name: rows for f, rows in answer["said"].items() if Path(f).parent == folder and not Path(f).name.startswith("part")}
                    part = folder / "told.part"
                    part.write_text(json.dumps(told, ensure_ascii=False), encoding="utf-8")
                    part.replace(folder / "told.json")
                self.shared_trouble += [t for t in answer["trouble"] if t.startswith("script: ") and t not in self.shared_trouble]

    @property
    def trouble(self):
        return [*self.shared_trouble, *dict.fromkeys(t for one in self.layers for t in _told(one["folder"])["trouble"])]

    def said(self, n):
        """{file name: rows} of the words the page found in a layer's pictures."""
        return {k.removeprefix("plain-"): v for k, v in _told(self.layers[n]["folder"])["said"].items()}


_DESIGNED = re.search(r"  /\*\* The second of its design.*?\n  };\n\n", (PAGE / "page.js").read_text(encoding="utf-8"), re.S)[0]

# What the page only tells of the words changes no picture: a film made before it told so keeps all that was drawn.
_ONLY_TOLD = {
    # Nor does what only a layer that lasts longer or shorter than it was designed to makes any difference to, or one that is asked for its colours.
    "layer.designed ?? layer.seconds, layer.width": "layer.seconds, layer.width",
    "() => f(own, own / (layer.designed ?? layer.seconds))": "() => f(t, t / layer.seconds)",
    "const own = designed(layer, t); now = own * 1000;": "now = t * 1000;",
    "s.setCurrentTime(own);": "s.setCurrentTime(t);",
    "    if (layer.el.clipenTells) found.push(...layer.el.clipenTells());\n": "",
    _DESIGNED: "",
    # Nor does a name more that a page has not got.
    "'webkitRTCPeerConnection', ": "",
    # So does what is only there for a film drawn larger than it is laid out.
    "    if (job.larger) document.body.append(Object.assign(document.createElement('script'), { textContent: job.larger }));\n": "",
    "    window.clipenLarger?.(layer.el);\n": "",
    # And what only a clip that is played over and over, or has clear parts, makes any difference to.
    " loop: !['0', 'false', 'no', null].includes(el.getAttribute('loop')),": "",
    "(f.loop ? (t * f.speed) % Math.max(1 / f.clip.rate, f.clip.frames / f.clip.rate - f.from) : t * f.speed)": "t * f.speed",
    ".${f.clip.clear ? 'png' : 'jpg'}`": ".jpg`",
    ", style.webkitTextFillColor, style.fontWeight, parseFloat(style.fontSize), own.closest('[data-part]')?.dataset.part ?? null": "", "(layer.el.querySelector('[data-part]') ? 400 : 40)": "40"}


def _drawn_by():
    said = (PAGE / "page.js").read_text()
    for now, before in _ONLY_TOLD.items():
        said = said.replace(now, before)
    return said


def _elsewhere(layers):
    """The style that puts whole layers where somebody moved them, as large as they made them: they come in and go out on the same way, further on."""
    rows = [(k, one.get("move") or (0, 0), one.get("scale")) for k, one in enumerate(layers, 1) if one.get("move") or one.get("scale")]
    # It is drawn larger, not enlarged.
    size = lambda by: f"scale:{by[0]:g}!important;transform-origin:{f'{by[1]:g}px {by[2]:g}px' if len(by) > 1 else '50% 50%'}!important;" if by else ""
    # A layer ends where the picture does. One that is moved ends there too, not where its own edge has gone.
    return "".join(f"\n:nth-child({k} of .clipen-layer){{translate:{x:g}px {y:g}px!important;{size(by)}overflow:visible;contain:layout style}}" for k, (x, y), by in rows)


def _told(folder):
    try:
        return json.loads((folder / "told.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"said": {}, "trouble": []}


def as_drawn(path):
    """What was drawn, with how much of it lies over the film. A drawing that fills all of it with nothing clear is kept without that."""
    import cv2
    import numpy as np

    one = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    if one is None or one.ndim == 3 and one.shape[-1] == 4:
        return one
    return cv2.cvtColor(one, cv2.COLOR_GRAY2BGRA if one.ndim == 2 else cv2.COLOR_BGR2BGRA)


def _together(files, target):
    """One exposure of several moments."""
    import cv2
    import numpy as np

    total, size = None, None
    for f in files:
        one = as_drawn(f)
        f.unlink()
        if total is None:
            size, total = one.shape[:2], np.zeros((*one.shape[:2], 4), np.float32)
        x, y, w, h = cv2.boundingRect(one[..., 3])
        if not w:
            continue
        # Only where there is something: most layers fill a small part of the picture.
        there = one[y : y + h, x : x + w].astype(np.float32)
        cover = cv2.merge([there[..., 3]] * 3)
        total[y : y + h, x : x + w] += cv2.merge([*cv2.split(there[..., :3] * cover / 255), there[..., 3]])
    out = np.zeros((*size, 4), np.uint8)
    x, y, w, h = cv2.boundingRect((total[..., 3] > 0).astype(np.uint8))
    if w:
        some = total[y : y + h, x : x + w] / len(files)
        cover = cv2.merge([some[..., 3]] * 3)
        colour = np.ascontiguousarray(some[..., :3]) * 255 / np.maximum(cover, 1e-3)
        out[y : y + h, x : x + w] = cv2.merge([*cv2.split(colour), some[..., 3]]).clip(0, 255).round().astype(np.uint8)
    on_disk.write(target, cv2.imencode(".png", out, (cv2.IMWRITE_PNG_COMPRESSION, 1))[1].tobytes())
