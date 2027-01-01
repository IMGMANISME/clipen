"""A film made whole, made once more in 4K for an export: from the same document, laid out as it was, every shot anew from the
footage itself at twice the size. No AI is asked, and neither the finished 1080p film nor the footage is written to.

A shot is kept as soon as it is there, so an export that was stopped goes on where it was. One that cannot be made this large, or
comes out as another picture than the film the person has watched, is taken from that film and enlarged, and it is said which."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import weakref
from pathlib import Path

import numpy as np

from clipen import errorlog
from clipen.onefilm import paper
from clipen.onefilm.footage import ffmpeg
from clipen.onefilm.job import Job
from clipen.onefilm.making import COLOURS, Maker
from clipen.post.crew import hands
from clipen.post.ways import Unclear, Way
from clipen.projects import ProjectError

from . import one_film
from .production_media import atomic_json
from .whole_file import film_file

SHORT = 2160
# A shot is real 4K where nine points of ten come from the footage; what the camera moves in on a little is still that.
REAL = 0.9
# How a shot is kept, and with it the finished film: the shots are joined without being encoded again.
CODE = {
    "best": ["-c:v", "libx264", "-preset", "fast", "-crf", "17", "-bf", "2", "-video_track_timescale", "90000"],
    "high": ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-bf", "2", "-video_track_timescale", "90000"],
}
# Against the bytes of the same film at 1080p: (least, usual, most), measured.
SIZES = {"best": (1.2, 1.9, 2.8), "high": (0.8, 1.2, 1.9)}
# What stands on the disk besides the shots while they are made: the frames and layers of those under way.
UNDER_WAY = 700_000_000
# A shot whose picture is this far from the film's own (0 to 1, 1: the same) is another picture.
SAME = 0.6


class Film:
    """What a version is made of, or None where it is not a film made whole."""

    @classmethod
    def of(cls, projects, project_id, run_id, timeline):
        known = one_film.known_of(projects, project_id, timeline)
        folder = projects.root / project_id / "agent-production" / run_id / "onefilm"
        # One whose shots are still being made ("bare") is another version once they are.
        if known is None or known.get("bare") is not None or not (folder / "job.json").is_file():
            return None
        try:
            return cls(projects, project_id, folder, known, timeline)
        except (OSError, ValueError, KeyError, Unclear) as error:
            errorlog.note("whether a film can be made in 4K", error)
            return None

    def __init__(self, projects, project_id, folder, known, timeline):
        self.projects, self.folder, self.known, self.job = projects, folder, known, Job(folder)
        self.place = folder / "in-4k"
        self.text = known["html"].read_text(encoding="utf-8")
        self.film = paper.parse(self.text, {k: s.seconds for k, s in self.job.clips.items()})
        self.project_id, self.timeline = project_id, timeline
        self.finished = film_file(projects, project_id, timeline)
        self.scale = SHORT / min(self.film.width, self.film.height)

    @property
    def size(self):
        return tuple(round(v * self.scale / 2) * 2 for v in (self.film.width, self.film.height))

    def missing(self):
        """The footage the film is made of that is not where it was: [file name]."""
        used = {s.said.get("clip") for s in self.film.shots}
        used |= {name for s in self.film.shots for l in s.layers for name, *_ in paper.footage_in(l.html)}
        used |= {name for l in self.film.over for name, *_ in paper.footage_in(l.html)}
        paths = [Path(self.job.clips[name].path) for name in sorted(n for n in used if n) if name in self.job.clips]
        return [p.name for p in paths if not p.is_file()]

    def used(self):
        """The clips its shots are cut from."""
        return [self.job.clips[name] for name in dict.fromkeys(s.said.get("clip") for s in self.film.shots) if name in self.job.clips]

    def tidy(self, quality):
        """The film is saved: only its own shots stay, for a week, so that after a small change only what became different is made."""
        wanted = {path.name for path in self.places(quality).values()}
        for path in self.place.iterdir():
            if path.is_dir() and path.name != "pieces":
                shutil.rmtree(path, ignore_errors=True)
        for path in (self.place / "pieces").glob("*"):
            if path.name not in wanted:
                path.unlink(missing_ok=True)

    def shares(self):
        """How many of the points of a 4K picture each shot has from its footage (1: all of them), as far as the document tells; what is
        steadied is shown a little closer still (told of the shots as they are made). None: there is no footage in it, all is drawn."""
        rows = []
        for shot in self.film.shots:
            source = self.job.clips.get(shot.said.get("clip"))
            if source is None:
                rows.append(None)
                continue
            zoom = Way(paper.settings(shot.said.get("camera"), "camera").get("zoom", 1), shot.seconds, "zoom", 1, 30)
            rows.append(share((source.width, source.height), self.size, [zoom(shot.seconds * (k + 0.5) / 12) for k in range(12)]))
        return rows

    def drawn_small(self):
        """The shots with something on a canvas: that is enlarged, wherever its shot comes from."""
        on = lambda layer: re.search(r"<canvas\b|OffscreenCanvas|createElement\(\s*['\"]canvas", layer.html) is not None
        return [n for n, s in enumerate(self.film.shots, 1) if any(map(on, s.layers))] + ([0] if any(map(on, self.film.over)) else [])

    def maker(self, cancel, quality="best"):
        """Whoever makes it, just as the version was made."""
        self.place.mkdir(exist_ok=True)
        before = self.job.maker(cancel)
        maker = _Maker(self.place, before.clips, before.songs, cancel, before.cutter, before.rough, before.book)
        maker.sounds = before.sounds
        maker.found, maker.larger, maker.code, maker.beside = self.folder, self.scale, CODE[quality], True
        return one_film.as_it_was(maker, self.job, self.known, self.text)

    def places(self, quality):
        """What is kept of an earlier try: (the file of each shot that is there by its number, how many frames it has)."""
        try:
            said = json.loads((self.place / "shots.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        rows = {}
        for n, key in enumerate(self.keys(quality)):
            if (name := said.get(key)) and (self.place / "pieces" / name).is_file():
                rows[n] = self.place / "pieces" / name
        return rows

    def keys(self, quality):
        """What each shot is made of, told from the document alone: the same shot of a later version is not made again."""
        shots, film = self.film.shots, self.film
        words = lambda layer: [layer.name, layer.html, layer.start, layer.seconds, layer.said]
        rows = []
        for n, shot in enumerate(shots):
            a, b = shot.at, shot.at + shot.seconds
            near = shots[max(0, n - 1) : n + 2]
            said = [[s.said, s.marks, s.seconds, s.join, [words(l) for l in s.layers], sorted(steadied for steadied in self.known.get("steadied_before") or ())] for s in near]
            over = [[words(l), round(l.start - a, 4)] for l in film.over if l.start < b and (l.seconds is None or l.start + l.seconds > a)]
            clips = [[c.path, *(lambda i: (i.st_size, i.st_mtime))(os.stat(c.path))] for s in near if (c := self.job.clips.get(s.said.get("clip"))) and os.path.isfile(c.path)]
            spoken = [one for one in self.known.get("spoken") or () if one[0] < b and one[1] > a]
            whole = [film.style, film.script, film.look, film.captions and [film.captions.get("html"), spoken], self.size, film.fps, CODE[quality], self.known.get("steadying"), version()]
            rows.append(hashlib.sha256(json.dumps([n - max(0, n - 1), said, over, clips, whole, round(a, 3) if Maker._changes(film) else 0], sort_keys=True, default=str).encode()).hexdigest()[:24])
        return rows


def version():
    from clipen import __version__

    return __version__


def share(source, size, zooms):
    """How many of the points of a picture come from the footage, on the whole, where 1 is every one of them."""
    fit = max(size[0] / source[0], size[1] / source[1])
    return round(sum(min(1.0, 1 / (fit * max(z, 1e-6))) for z in zooms) / len(zooms), 3)


class _Maker(Maker):
    """Gives back the frames and layers of a shot as soon as it is made: in 4K they are several times as large as the shot."""

    def __init__(self, *said):
        super().__init__(*said)
        self._guard, self._under_way, self._over = threading.Lock(), {}, {}
        self.there = set()
        self.shares = {}  # {number of a shot: how much of it comes from the footage, as it is shown in the end}

    def using(self, made, jobs, pages):
        n = next(k for k, film in enumerate(made.films) if film is not None)
        files = {clip.folder: [clip.path(k) for k in some] for clip, some in jobs}
        files |= {made.sheets.layers[number]["folder"]: None for number in pages}
        with self._guard:
            self._under_way[n] = files
        if name := made.film.shots[n].said.get("clip"):
            shown, source = made.films[n].shots[n - self._near(made.film, n)[0]], self.clips[name]
            spots = [abs(np.linalg.det(shown.camera(shown.seconds * (k + 0.5) / 12)[:2, :2])) / (source.width * source.height) for k in range(12)]
            self.shares[n] = round(sum(min(1.0, s**-0.5) for s in spots) / len(spots), 3)

    def these(self, film, numbers, made_one):
        """The shots of these numbers, each as it is there. What is wrong with those that are not."""
        wrong = []
        for last in (False, True):
            left = [n for n in numbers if n not in self.there]
            if not left or self.cancel.is_set():
                break
            try:
                wrong = self.one_by_one(film, self.cancel.is_set, (), made_one, left)[2]
            except Exception as error:  # noqa: BLE001 - the others are tried once more, and what is still missing is said
                if self.cancel.is_set():
                    break
                errorlog.note("shots in 4K", error, getattr(error, "details", ""))
                wrong = [str(error)]
        return wrong

    def made_one(self, n):
        """Only what no shot under way still needs goes; what one that is still to come needs is read once more."""
        with self._guard:
            for folder, files in self._under_way.pop(n, {}).items():
                self._over[folder] = None if files is None else {*(self._over.get(folder) or ()), *files}
            free = {folder: files for folder, files in self._over.items() if not any(folder in others for others in self._under_way.values())}
            for folder, files in free.items():
                del self._over[folder]
                for file in folder.glob("*.png") if files is None else files:
                    file.unlink(missing_ok=True)


# Making it


def make(film, target, quality, cancel, told=lambda **_: None, weights=None):
    """The film in 4K as one file. told: what is known of it as it goes on. weights: how much work a frame of each shot is against
    the others, where that was tried out: a film often begins with what has the most drawn in it. What came of every shot:
    {"shots": how many, "real": [their numbers], "enlarged": [...], "taken": [those out of the 1080p film], "drawn_small": [...]}"""
    if away := film.missing():
        raise ProjectError("footage_missing", footage_away(away), status_code=409)
    if film.finished is None:
        film.finished = film_file(film.projects, film.project_id, film.timeline, cancel, again=True)
    film.finished = one_film.in_time(film.projects, film.project_id, film.finished, cancel)
    maker, shots = film.maker(cancel, quality), film.film.shots
    keys, files, shares = film.keys(quality), film.places(quality), film.shares()
    known = _read(film.place / "shots.json")
    known["shares"] = {k: v for k, v in (known.get("shares") or {}).items() if k in keys}
    begun, frames = time.monotonic(), [round(s.seconds * film.film.fps) for s in shots]
    weights = weights if weights and len(weights) == len(shots) else [1.0] * len(shots)
    todo = [n for n in range(len(shots)) if n not in files]
    kept_frames = sum(frames[n] * weights[n] for n in files)

    def work(done):
        """The frames that are there, each as the work it was: the shots are drawn one after another."""
        some = 0.0
        for n in todo:
            some += min(done, frames[n]) * weights[n]
            done -= frames[n]
            if done <= 0:
                break
        return some

    told(done=len(files), of=len(shots), frames=kept_frames, all_frames=sum(f * w for f, w in zip(frames, weights)), seconds=0.0)
    count = threading.Lock()

    def one(n, path):
        maker.made_one(n)
        maker.there.add(n)
        with count:
            files[n] = path
            known[keys[n]] = path.name
            if n in maker.shares:
                known["shares"][keys[n]] = maker.shares[n]
            atomic_json(film.place / "shots.json", known)
            told(done=len(files), of=len(shots))

    maker.told_of = lambda done, _: told(frames=kept_frames + work(done), seconds=time.monotonic() - begun)
    # The shots that are there already are left out: they are not even got ready.
    wrong = maker.these(film.film, todo, one)
    if cancel.is_set():
        raise ProjectError("user_cancelled", "已取消匯出。", status_code=409)
    if missing := film.missing():
        raise ProjectError("footage_missing", footage_away(missing), status_code=409)
    if shutil.disk_usage(film.place).free < 50_000_000:
        raise ProjectError("export_no_space", "磁碟空間不足，無法儲存影片。釋出空間或換一個位置後，再匯出一次。", status_code=409)
    if not files:
        errorlog.note("a film that was not made in 4K", None, "\n".join(wrong)[:600])
        raise ProjectError("not_made_in_4k", "這支片做不出 4K，1080p 仍然能匯出。可以再試一次；還是不行的話，請用選單裡的「回報問題」。", status_code=409)
    if wrong:
        errorlog.note("shots of a film that were not made in 4K", None, "\n".join(wrong)[:600])
    told(stage="checking")
    starts = [round(s.at * film.film.fps) for s in shots] + [round(film.film.seconds * film.film.fps)]
    taken, looked = [], dict(known.get("same") or {})
    for n in range(len(shots)):
        if cancel.is_set():
            raise ProjectError("user_cancelled", "已取消匯出。", status_code=409)
        if n in files and keys[n] not in looked:
            looked[keys[n]] = alike(film.finished, starts[n], files[n], starts[n + 1] - starts[n], film.film.fps)
        if n not in files or looked[keys[n]] < SAME:
            if n in files:
                errorlog.note("a shot came out in 4K as another picture", None, f"{shots[n].name}: {looked[keys[n]]}")
            files[n] = enlarged(film, n, starts, quality, cancel)
            taken.append(n)
    atomic_json(film.place / "shots.json", known | {"same": {k: v for k, v in looked.items() if k in keys}})
    told(stage="joining")
    joined([files[n] for n in range(len(shots))], film.finished, target, film.place, cancel)
    shares = [known["shares"].get(keys[n], was) for n, was in enumerate(shares)]
    small = film.drawn_small()
    rows = [n for n in real(shares, small) if n - 1 not in taken]
    return {"shots": len(shots), "real": rows, "taken": [n + 1 for n in taken], "drawn_small": [n for n in small if n]}  # fmt: skip


def alike(before, start, after, count, fps):
    """How much a shot in 4K looks like the same shot of the film that was watched: the least of a few moments, 0 to 1. A frame's
    own noise and the finer detail do not count, only what is there and where."""
    import cv2

    least = 1.0
    for k in sorted({round(count * share) for share in (0.15, 0.5, 0.85)}):
        k, both = min(count - 1, k), []
        for path, frame in ((before, start + k), (after, k)):
            done = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-ss", f"{max(0, frame - 0.25) / fps:.5f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=480:-2:flags=area,format=gray", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=120)
            one = cv2.imdecode(np.frombuffer(done.stdout, np.uint8), cv2.IMREAD_GRAYSCALE) if done.stdout else None
            if one is None:
                return 1.0  # What cannot be looked at is not said to be wrong.
            both.append(one.astype(np.float32))
        a, b = both
        if a.shape != b.shape:
            b = cv2.resize(b, a.shape[::-1])
        soft = lambda v: cv2.GaussianBlur(v, (0, 0), 2)
        ma, mb = soft(a), soft(b)
        saa, sbb, sab = soft(a * a) - ma * ma, soft(b * b) - mb * mb, soft(a * b) - ma * mb
        near = (2 * ma * mb + 40) * (2 * sab + 120) / ((ma * ma + mb * mb + 40) * (saa + sbb + 120))
        # By patches: a drawing that is missing changes a small part of the picture, and all of that.
        tiles = cv2.resize(near, (12, 12), interpolation=cv2.INTER_AREA)
        least = min(least, float(tiles.min()))
    return round(least, 3)


def enlarged(film, n, starts, quality, cancel):
    """A shot out of the film as it was watched, as large as the others."""
    size, count, fps = film.size, starts[n + 1] - starts[n], film.film.fps
    path = film.place / "pieces" / f"taken-{hashlib.sha256(json.dumps([str(film.finished), starts[n], count, size, CODE[quality]]).encode()).hexdigest()[:24]}.mp4"
    if path.is_file():
        return path
    path.parent.mkdir(exist_ok=True)
    part = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.part.mp4")
    command = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-ss", f"{max(0, starts[n] - 0.25) / fps:.5f}", "-i", str(film.finished), "-an", "-frames:v", str(count)]
    command += ["-vf", f"scale={size[0]}:{size[1]}:flags=lanczos,setsar=1,setpts=N/{fps:g}/TB", "-r", f"{fps:g}", *CODE[quality], "-pix_fmt", "yuv420p", *COLOURS, str(part)]
    try:
        _run(command, cancel)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return path


def joined(pieces, sound, target, place, cancel):
    """The shots one after another with the sound of the film as it was watched; neither is encoded again."""
    with tempfile.TemporaryDirectory(prefix=".join-", dir=place) as work:
        names = []
        for n, piece in enumerate(pieces):
            one = Path(work) / f"{n:04d}.mp4"
            try:
                os.link(piece, one)
            except OSError:
                shutil.copyfile(piece, one)
            names.append(one.name)
        rows = Path(work) / "pieces.txt"
        rows.write_text("".join(f"file '{name}'\n" for name in names), encoding="utf-8")
        command = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(rows), "-i", str(sound)]
        _run([*command, "-map", "0:v", "-map", "1:a?", "-c", "copy", "-movflags", "+faststart", str(target)], cancel)


def _run(command, cancel):
    from clipen.finishing.audio import run_process

    run_process(command, cancel, timeout=3600)


# Before it begins


def real(shares, small=()):
    """The numbers of the shots that are real 4K. small: those with something drawn that is enlarged; it counts where there is no footage."""
    return [n for n, has in enumerate(shares, 1) if (n not in small if has is None else has >= REAL)]


def kept_bytes(film):
    try:
        return sum(p.stat().st_size for p in (film.place / "pieces").glob("*.mp4"))
    except OSError:
        return 0


def forget(projects, project_id, run_id):
    stop_looking(5)
    shutil.rmtree(projects.root / project_id / "agent-production" / run_id / "onefilm" / "in-4k", ignore_errors=True)


def footage_away(names):
    from clipen.i18n import tr

    few = names[:2]
    return tr(
        f"4K 要從原本的毛片重算，但找不到{'、'.join(f'「{n}」' for n in few)}{f'等 {len(names)} 支' if len(names) > 2 else ''}。請接上放毛片的磁碟再試；1080p 不用毛片，現在就能匯出。",
        f"4K is made from the footage itself, and {', '.join(f'“{n}”' for n in few)}{f' and {len(names) - 2} more' if len(names) > 2 else ''} cannot be found. Connect the disk your footage is on and try again; 1080p does not need it and can be exported now.",
    )


def needs(film, quality):
    """(bytes the film may take: least, usual, most; the most that stands on the projects' disk while it is made, itself included)"""
    there = film.finished.stat().st_size if film.finished and film.finished.is_file() else 0
    if not there:
        there = 3_000_000 * film.film.seconds
    share = min(film.size) / SHORT
    low, usual, most = (round(there * part * share * share) for part in SIZES[quality])
    kept_already = sum(path.stat().st_size for path in film.places(quality).values())
    return (low, usual, most), max(most, 2 * most - kept_already) + UNDER_WAY


_guard = threading.Lock()
_at_work: weakref.WeakSet = weakref.WeakSet()  # Who finds out how long; also one that was told to end and has not yet.
_looks: dict = {}  # {(run, version, how): how long it will take, being found out or known}


def looked(film, key, begin=True):
    """How long it will take, tried out on a few frames beside the dialog: {"seconds": (least, most)}, {"measuring": True}, or {} where that
    could not be told."""
    with _guard:
        if (one := _looks.get(key)) is not None:
            one["seen"] = time.monotonic()
            return {k: v for k, v in one.items() if k in ("seconds", "measuring")}
        if not begin:
            return {}
        while len(_looks) > 8:
            _looks.pop(next(iter(_looks)))
        one = _looks[key] = {"measuring": True, "seen": time.monotonic(), "cancel": threading.Event()}
        thread = threading.Thread(target=_try_out, args=(film, one), name="clipen-4k-time", daemon=True)
        _at_work.add(thread)
        thread.start()
    return {"measuring": True}


def tried_out(key):
    """What was found out of a film before: ((least, most) seconds or None, the work each of its shots is or None)."""
    with _guard:
        one = _looks.get(key) or {}
        return one.get("seconds"), one.get("weights")


def stop_looking(wait_seconds=0):
    """End it. With seconds: come back when nothing writes to the project any more, or they are over."""
    with _guard:
        rows = [k for k, one in _looks.items() if one.get("measuring")]
        for key in rows:
            _looks.pop(key)["cancel"].set()
        threads = list(_at_work)
    until = time.monotonic() + wait_seconds
    for thread in threads if wait_seconds else ():
        thread.join(max(0.0, until - time.monotonic()))


def _try_out(film, one):
    over = threading.Event()

    def away():
        while not over.wait(1):
            if time.monotonic() - one["seen"] > 15:
                one["cancel"].set()

    threading.Thread(target=away, daemon=True).start()
    try:
        found = _tried(film, one["cancel"])
    except Exception as error:  # noqa: BLE001 - only the time is not told
        found = None
        if not one["cancel"].is_set():
            errorlog.note("how long a film takes in 4K", error)
    over.set()
    with _guard:
        one.pop("measuring", None)
        if found:
            one["seconds"], one["weights"] = found
        elif one["cancel"].is_set():
            for key in [k for k, v in _looks.items() if v is one]:
                _looks.pop(key)


FEW = 4


def _tried(film, cancel):
    """(least, most) seconds, from a few frames of up to three shots: the one with the most drawn in it, the one with the least, one between."""
    shots, there = film.film.shots, film.places("best") or film.places("high")
    left = [n for n in range(len(shots)) if n not in there]
    if not left:
        return (5, 60), None
    much = lambda n: len(shots[n].layers) + (shots[n].join is not None) + bool(shots[n].marks)
    order = sorted(left, key=much)
    some = list(dict.fromkeys((order[-1], order[0], order[len(order) // 2])))
    maker, costs = film.maker(cancel), {}
    maker.made_one = lambda n: None
    for n in some:
        try:
            made = maker.prepare(film.film, False, n)
        except Unclear:
            continue
        begins, count = round(shots[n].at * film.film.fps), round(shots[n].seconds * film.film.fps)
        frames = [begins + min(count - 1, count // 2 + k) for k in range(min(FEW, count))]
        maker.took = {}
        at = time.monotonic()
        maker.ready(made, frames, True)
        got = (time.monotonic() - at) / len(frames)
        maker.slowly, stamps = True, []
        for _ in maker.frames(made, frames, blurred=True, there=True):
            stamps.append(time.monotonic())
        maker.slowly = False
        # The first one waits for the process that draws it.
        draws = (stamps[-1] - stamps[0]) / max(1, len(stamps) - 1) if len(stamps) > 1 else 1.0
        costs[much(n)] = (got, draws)
        if cancel.is_set():
            return None
    if not costs:
        return None
    # A shot costs as much as the one tried that has most like it drawn in it.
    cost = lambda n: costs[min(costs, key=lambda k: abs(k - much(n)))]
    W, H = film.size
    side = hands(W * H)
    frames = lambda n: round(shots[n].seconds * film.film.fps)
    drawing = sum(frames(n) * cost(n)[1] for n in left) / side
    # Got ready for a whole shot at once, a frame takes about a third of what it does for these few.
    getting = sum(frames(n) * cost(n)[0] for n in left) / 3
    usual = (max(drawing, getting) + 0.25 * min(drawing, getting) + 3 * len(left) ** 0.5) * _pace()
    heavy = max(cost(n)[1] for n in left)
    return (round(usual * 0.75), round(usual * 1.5)), [round(cost(n)[1] / heavy, 3) if n in left else 1.0 for n in range(len(shots))]


def _pace(actual=None, told=None):
    """How much longer it took on this computer than was told, kept from the last films. actual, told: seconds of one that is over."""
    from clipen.i18n import read_settings, save_setting

    try:
        was = min(3.0, max(0.4, float(read_settings().get("pace_4k") or 1)))
        if actual and told:
            save_setting("pace_4k", round(min(3.0, max(0.4, was * (actual / told) ** 0.7)), 2))
        return was
    except (OSError, ValueError, TypeError):
        return 1.0


def _read(path):
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        return said if isinstance(said, dict) else {}
    except (OSError, ValueError):
        return {}
