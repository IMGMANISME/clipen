"""The clips of a folder: what each is, its frames as files, and what is marked in them."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from clipen import on_disk
from clipen.media import stills, whence
from clipen.painting import EXACT
from clipen.painting.footage import BLOCK, true_rate
from clipen.rendering import hdr

SUFFIXES = {".mp4", ".mov", ".m4v", ".mts", ".m2ts", ".avi", ".mkv", ".webm"}
STILLS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".apng", ".svg"}
SMALL = 540  # the short side of a stand-in (editing/source_proxies.py)
_guard, _taking = threading.Lock(), {}
# However many shots are got ready at once, only so many clips are read at once: each reader holds many large pictures.
_READERS = threading.BoundedSemaphore(max(3, min(6, (os.cpu_count() or 4) - 2)))


def ffmpeg(name="ffmpeg"):
    import shutil

    return os.environ.get(f"CLIPEN_{name.upper()}") or shutil.which(name) or name


@dataclass(frozen=True)
class Source:
    name: str
    path: str
    seconds: float
    rate: Fraction
    width: int
    height: int
    transfer: str = ""
    full_range: bool = False
    sound: bool = False
    filmed: str = ""
    begins: float = 0.0  # how long after the file itself its picture begins, where that is more than a moment
    still: bool = False  # a photo: one picture that lasts as long as a shot wants it, so its seconds have no end
    origin: str = ""  # the person's own file, where another that was made of it is read in its place (cutouts.py)
    clear: str = ""  # a file of it whose clear parts are clear, where it has any
    decoder: str = ""  # what that file is read with, where FFmpeg's own way leaves out what is clear
    cut: bool = False  # only the beginning of it is used
    small: str = ""  # where its stand-in is or will be: small, quick to read, 30 frames a second, colours as the film's
    was: tuple | None = None  # (the path it was at, its bytes, when it was changed) of one that is away, or elsewhere now

    @property
    def file(self):
        """The person's own file."""
        return self.origin or self.path

    def standin(self):
        """The file of its stand-in, or None while it is not finished. What is told of it is written after it."""
        if self.begins:
            return None  # A stand-in is counted from its first picture.
        return self.small if self.small and os.path.isfile(self.small) and os.path.isfile(os.path.splitext(self.small)[0] + ".json") else None


@dataclass(frozen=True)
class Heard:
    """A file that is only listened to: a song, somebody who speaks, a sound."""

    name: str
    path: str
    seconds: float
    seems: str = "effect"  # music, voice or effect: told from its sound, or by the person
    by_person: bool = False
    loudest: float | None = None  # the second it is loudest at
    level: float | None = None  # how loud its loud parts are, in dB below full
    sound: bool = True


# What a sound is read with: only the file itself, and only what is a sound file. One that is a list of others has them left alone.
ONLY_SOUND = ("-protocol_whitelist", "file,pipe", "-format_whitelist", "mp3,wav,w64,aiff,flac,ogg,aac,mov,matroska,webm,caf")


def opened(path, begins, seconds):
    """(what FFmpeg is told of a file, the filter that comes first): its picture counted from a second of the file, just as its sound is.
    A stream of a camera (.mts) has no list of its pictures: asked for a moment in it FFmpeg begins too late there and tells the
    time wrong, so it is read from a little earlier, by the times that stand in it."""
    if Path(path).suffix.lower() in (".mts", ".m2ts", ".ts"):
        early = max(0.0, begins - 5)
        return ["-copyts", "-start_at_zero", "-ss", f"{early:.6f}", "-i", str(path)], f"trim=start={begins:.6f}:duration={seconds:.6f},setpts=PTS-{begins:.7f}/TB,"
    return ["-ss", f"{begins:.6f}", "-t", f"{seconds:.6f}", "-i", str(path)], ""


def quick():
    """What has a video's pictures read by the part of the computer that is made for it, where that is safe to ask for."""
    return ("-hwaccel", "videotoolbox") if sys.platform == "darwin" else ("-hwaccel", "auto") if os.name == "nt" else ()


_MADE = []


def _made_here():
    """Where what is made of a file is kept when nobody says where: as long as this program runs, and never beside the footage."""
    if not _MADE:
        _MADE.append(tempfile.TemporaryDirectory(prefix="clipen-cutouts-"))
    return Path(_MADE[0].name)


def probe(path, name, made=None):
    """What a file is as a clip, or None when it holds no picture that can be read. made: the folder for what has to be made of it."""
    from . import cutouts

    if Path(path).suffix.lower() in STILLS:
        try:
            one = stills.told(path)
            if one.moves or one.kind == "svg":
                said = cutouts.ready(path, made or _made_here())
                if said is not None and not said["still"]:
                    return _instead(probe(said["path"], name), path, said)
                if said is not None:
                    one = stills.told(said["path"])
                    return Source(name, said["path"], math.inf, Fraction(1), one.width, one.height, still=True, origin=str(path), clear=said["clear"])
        except (stills.NotRead, OSError, RuntimeError, ValueError):
            return None
        return Source(name, str(path), math.inf, Fraction(1), one.width, one.height, filmed=one.taken, still=True, clear=str(path) if one.clear else "")
    done = subprocess.run(
        [ffmpeg("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True,
        timeout=60,
    )
    try:
        told = json.loads(done.stdout or b"{}")
    except ValueError:
        return None
    streams = told.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    if video is None:
        return None
    seconds = float(video.get("duration") or (told.get("format") or {}).get("duration") or 0)
    rate = Fraction(video.get("avg_frame_rate") or "0/1") if not str(video.get("avg_frame_rate", "")).endswith("/0") else Fraction(0)
    if seconds < 0.2 or not rate:
        return None
    if cutouts.see_through(video) is not None:
        try:
            said = cutouts.ready(path, made or _made_here(), video)
        except (OSError, RuntimeError, ValueError):
            said = None  # As it was before anybody looked for what is clear in it.
        if said is not None:
            return _instead(probe(said["path"], name), path, said)
    turned = next((abs(int(float(d["rotation"]))) for d in video.get("side_data_list") or () if "rotation" in d), 0) % 180
    wide, high = (int(video["height"]), int(video["width"])) if turned == 90 else (int(video["width"]), int(video["height"]))
    tags = {**((told.get("format") or {}).get("tags") or {}), **(video.get("tags") or {})}
    late = float(video.get("start_time") or 0) - float((told.get("format") or {}).get("start_time") or 0)
    return Source(
        *(name, str(path), seconds + (late if late > 0.02 else 0), true_rate(float(rate)), wide, high),
        transfer=video.get("color_transfer") or "",
        full_range=video.get("color_range") == "pc",
        sound=any(s.get("codec_type") == "audio" for s in streams),
        begins=round(late, 6) if late > 0.02 else 0.0,
        filmed=tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time") or "",
    )


def _instead(source, path, said):
    """A clip whose own file is another's stand-in, told of as that one."""
    return source and replace(source, origin=str(path), clear=said["clear"], decoder=said["decoder"], cut=said["cut"])


def sources(folder):
    """Every clip of a folder in the order it was filmed, named c1, c2, …"""
    files = sorted(p for p in Path(folder).resolve().rglob("*") if p.suffix.lower() in SUFFIXES | STILLS and not p.name.startswith("."))
    return of(files)


def of(files, names=None, made=None):
    """These files as clips in the order they were filmed. names: {file: the name it had before}; new ones count on. made: as probe takes it."""
    names = {str(k): v for k, v in (names or {}).items()}
    with ThreadPoolExecutor(8) as pool:
        found = [s for s in pool.map(lambda p: probe(p, p.name, made), files) if s is not None]
    found.sort(key=lambda s: (s.filmed or "9", s.file))
    count, clips = max((int(n[1:]) for n in names.values()), default=0), {}
    for one in sorted(found, key=lambda s: int(names[s.file][1:]) if s.file in names else len(names) + 10**6):
        if (name := names.get(one.file)) is None:
            count += 1
            name = f"c{count}"
        clips[name] = replace(one, name=name)
    return clips


@dataclass(frozen=True)
class Frames:
    """A clip's frames at a size and a rate, as files that are taken out when they are asked for."""

    source: Source
    rate: Fraction
    width: int
    height: int
    folder: Path
    key: str
    file: str  # what the frames are read from: the clip, or its stand-in
    look: bool = False
    clear: bool = False  # with its clear parts as they are

    @property
    def frames(self):
        if self.source.still:
            return 1
        if self.source.origin:
            return max(1, round(self.source.seconds * self.rate))  # Made here, every one of its pictures is there.
        return max(1, math.floor(self.source.seconds * self.rate - Fraction(1, 100)))

    def path(self, n):
        return self.folder / f"{n + 1:05d}.{'png' if self.clear else 'jpg'}"


def _picked(only, start):
    """The filter that lets only these frames through, counted from start."""
    if len(only) < 2 or only[-1] - only[0] == len(only) - 1:
        return ""
    parts, k = [], 0
    while k < len(only):
        # Mostly every second or every third one, so that is said as such.
        step, last = only[k + 1] - only[k] if k + 1 < len(only) else 1, k
        while last + 1 < len(only) and only[last + 1] - only[last] == step:
            last += 1
        a, b = only[k] - start, only[last] - start
        parts.append(f"eq(n,{a})" if a == b else f"between(n,{a},{b})*not(mod(n-{a},{step}))")
        k = last + 1
    return "select='" + "+".join(parts) + "',"


def _turn(key):
    with _guard:
        return _taking.setdefault(key, threading.Lock())


class Shelf:
    """Where the frames of a film's clips and what is found in them are kept. It answers to what clipen.post.marks asks of
    a recipe, so things are found here just as they are for a film with a timeline."""

    project_id = "film"

    def __init__(self, folder, clips, size, cancel=None, cutter=None, found=None):
        """found: where what is found in the clips is kept, when that is not beside their frames."""
        self.found = Path(found or folder) / "found"
        self.folder, self.clips, self.cancel = Path(folder), clips, cancel or threading.Event()
        self.timeline = SimpleNamespace(width=size[0], height=size[1])
        self.footage = self
        self.renderer = SimpleNamespace(media=SimpleNamespace(projects=SimpleNamespace(root=self.found)))
        self.cutter = cutter
        self.sizes = {}  # {(file, rate): the sizes its frames were asked for in}

    def whole(self, source, *, width, rate=None, look=False, clear=False):
        """look: only to be looked at, so the clip's stand-in does where it is large enough. clear: with its clear parts as they are."""
        look = look and not clear
        rate = rate or source.rate
        width = max(2, round(width / 2) * 2)
        height = max(2, round(width * source.height / source.width / 2) * 2)
        if source.was:
            # What was taken out of it before is known by what it was then, and does without the file.
            path, size, (whole, rest) = source.was[0], source.was[1], divmod(source.was[2], 10**9)
            changed = whole + 1e-9 * rest
        else:
            stat = os.stat(source.path)
            path, size, changed = source.path, stat.st_size, stat.st_mtime
        small = source.standin() if look and min(width, height) <= SMALL else None
        said = [1, path, size, changed, str(rate), width, height, *(["small"] if small else ["look"] if look else []), *(["begins"] if source.begins or Path(source.path).suffix.lower() in (".mts", ".m2ts") else []), *(["clear"] if clear else [])]
        key = hashlib.sha256(json.dumps(said).encode()).hexdigest()[:24]
        clip = Frames(source, Fraction(rate), width, height, self.folder / "frames" / key, key, source.clear if clear else small or source.path, look, clear)
        self.sizes.setdefault((clip.file, clip.rate), set()).add(clip)
        return clip

    def _native(self, source):
        return source.width, source.height

    def need(self, clip, wanted, few=False, all_told=False):
        """Takes out the wanted frames that are not there yet. few: only these, for a look at some moments; else those
        around them as well, which whoever plays the shot wants next, unless all that are wanted are told at once."""
        if clip.source is None:
            return
        with _turn(clip.key):
            on_disk.folder(clip.folder)
            if clip.look:
                self._shrink(clip, wanted)
            missing = [n for n in sorted(set(wanted)) if 0 <= n < clip.frames and not on_disk.there(clip.path(n))]
            runs = []
            if all_told:
                for n in missing:
                    if runs and n - runs[-1][-1] <= BLOCK:
                        runs[-1].append(n)
                    else:
                        runs.append([n])
                with ThreadPoolExecutor(4) as pool:
                    list(pool.map(lambda some: self._take(clip, some[0], some[-1] + 1, some), runs))
                return
            for a, b in ((n, n + 1) for n in missing) if few else ((k * BLOCK, min(clip.frames, (k + 1) * BLOCK)) for k in sorted({n // BLOCK for n in missing})):
                if runs and a - runs[-1][1] <= (BLOCK // 4 if few else 0):
                    runs[-1][1] = b
                else:
                    runs.append([a, b])
            if len(runs) < 2:
                for a, b in runs:
                    self._take(clip, a, b)
                return
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(lambda run: self._take(clip, *run), runs))

    def _shrink(self, clip, wanted):
        """Frames that are there already in a larger size are made smaller, which is many times quicker than reading the
        clip again. Only for a look: they are not quite what reading the clip gives, and what is followed in some of one
        kind and some of the other goes elsewhere."""
        import cv2
        import numpy as np

        for larger in tuple(self.sizes.get((clip.file, clip.rate), ())):
            if larger.width <= clip.width:
                continue
            for n in wanted:
                if 0 <= n < clip.frames and not on_disk.there(clip.path(n)) and on_disk.there(larger.path(n)):
                    one = cv2.imdecode(np.fromfile(str(larger.path(n)), np.uint8), cv2.IMREAD_COLOR)
                    one = cv2.resize(one, (clip.width, clip.height), interpolation=cv2.INTER_AREA)
                    on_disk.write(clip.path(n), cv2.imencode(".jpg", one, (cv2.IMWRITE_JPEG_QUALITY, 95))[1].tobytes())

    def _take(self, clip, start, end, only=None):
        """The frames from start up to end; only: these of them."""
        if not os.path.isfile(clip.file):
            raise whence.away(clip.file)
        if clip.source.still:
            with _READERS:
                image = stills.read(clip.file, clip.width, clear=clip.clear)
            part = clip.path(0).with_suffix(".part")
            image.resize((clip.width, clip.height)).save(part, *(("PNG",) if clip.clear else ("JPEG",)), **({"compress_level": 1} if clip.clear else {"quality": 97, "subsampling": 0}))
            os.replace(part, clip.path(0))
            return
        only = only or range(start, end)
        at = (start - Fraction(1, 2)) / clip.rate
        begins = max(Fraction(0), at)
        told, filters = opened(clip.file, float(begins), float((end - start + 2) / clip.rate))
        # What is before the first picture shows that one: it is not moved to where the file begins, or its sound would come late.
        filters += (f"setpts=PTS+{float(begins - at):.7f}/TB," if begins > at else "") + f"fps={clip.rate.numerator}/{clip.rate.denominator}:start_time=0:round=down,{_picked(only, start)}scale={clip.width}:{clip.height}:flags=lanczos"
        if clip.clear:
            # Made smaller by what is seen of it only: a colour nobody sees does not come out at its edges.
            filters = filters.replace(f"scale={clip.width}:{clip.height}:flags=lanczos", f"scale=in_color_matrix=bt709,format=gbrap,premultiply=inplace=1,scale={clip.width}:{clip.height}:flags=lanczos,unpremultiply=inplace=1,format=rgba")
        elif clip.file == clip.source.path:
            filters += hdr.to_sdr(clip.source.transfer, full_range=clip.source.full_range)
        filters += "" if clip.clear else f",scale=in_color_matrix=bt709:out_color_matrix=bt601:out_range=full:{EXACT},format=yuvj420p,setparams=colorspace=smpte170m"
        for fast in dict.fromkeys((quick(), ()) if not clip.clear else ((("-c:v", clip.source.decoder) if clip.source.decoder else ()),)):
            if self.cancel.is_set():
                raise RuntimeError("called off")
            with _READERS, tempfile.TemporaryDirectory(prefix=".take-", dir=clip.folder.parent) as work:
                command = [ffmpeg(), "-v", "error", "-nostdin", "-y", *fast, *told, "-map", "0:v:0", "-an"]
                command += ["-vf", filters, "-fps_mode", "passthrough", "-frames:v", str(len(only)), *(("-compression_level", "1") if clip.clear else ("-q:v", "2")), "-start_number", "1"]
                done = subprocess.run([*command, str(Path(work) / f"%05d{clip.path(0).suffix}")], capture_output=True, timeout=900)
                on_disk.taken_out(Path(work).glob(f"*{clip.path(0).suffix}"), done.stderr)
                last = None
                for k, n in enumerate(only, 1):
                    one = Path(work) / f"{k:05d}{clip.path(0).suffix}"
                    if one.is_file():
                        os.replace(one, clip.path(n))
                        last = clip.path(n)
                    elif last is not None:
                        # Footage that ends a little early holds its last frame.
                        on_disk.write(clip.path(n), last.read_bytes())
            if last is not None:
                return
        raise RuntimeError(f"{clip.source.name}: no picture could be read at {float(at):.1f} s: {done.stderr.decode(errors='replace')[-300:]}")

    def blank(self, colour, size, seconds):
        """A clip that is one colour, for a shot that is only drawn."""
        import cv2
        import numpy as np

        from clipen.post.ways import colour as read

        key = hashlib.sha256(f"plain {colour} {size}".encode()).hexdigest()[:24]
        folder = self.folder / "frames" / key
        on_disk.folder(folder)
        one = folder / "00001.jpg"
        if not on_disk.there(one):
            page = np.empty((size[1], size[0], 3), np.uint8)
            page[:] = np.round(np.asarray(read(colour)[::-1]) * 255)
            on_disk.write(one, cv2.imencode(".jpg", page, [cv2.IMWRITE_JPEG_QUALITY, 97])[1].tobytes())
        return key, {"folder": str(folder), "rate": 1.0, "frames": 1, "width": size[0], "height": size[1]}

    # What is marked

    def mark(self, source, said):
        """(as the engine reads it, what can be told of it)"""
        from clipen.post import marks

        if said["kind"] not in marks.KINDS:
            raise marks.Unclear(f"mark kind is one of {', '.join(marks.KINDS)}, not {said['kind']}", "not_known")
        said = {**said, "at": said.get("at", said["from"])}
        # Two that want the same thing found wait for one another; what is found once is kept.
        with _turn(json.dumps([source.path, said], sort_keys=True, default=str)):
            found, facts = marks.find(self, source, said, self.cutter)
        return marks.placed(self, source, {**said, "found": found}), facts

    def trembling(self, source, start, used):
        """The same of nothing but the hand's trembling, for a camera that goes along with what it films (handheld.trembling)."""
        return self.hand(source, start, used, True)

    def hand(self, source, start, used, trembling=False):
        """The file that says how the hand-held camera moves while a shot lasts (clipen.post.handheld)."""
        from clipen.editing.production_media import atomic_json
        from clipen.post import handheld
        from clipen.post.found import picture

        a, b = max(0.0, math.floor(start * 2 - 0.5) / 2), min(source.seconds, math.ceil((start + used) * 2 + 0.5) / 2)
        rate = source.rate
        while rate > 31:
            rate /= 2
        clip = self.whole(source, width=min(source.width, 960), rate=rate)
        first, last = int(a * float(rate)), min(clip.frames - 1, int(b * float(rate)))
        name = hashlib.sha256(json.dumps([handheld.VERSION, clip.key, first, last, *(["trembling"] if trembling else [])]).encode()).hexdigest()[:32]
        where = self.found / f"hand-{name}.json"
        with _turn(name):
            if not where.is_file():
                self.need(clip, range(first, last + 1))
                pictures = [picture(clip.path(n)) for n in range(first, last + 1)]
                found = handheld.trembling(pictures, rate) if trembling else {"steps": handheld.steps(pictures)}
                on_disk.folder(where.parent)
                atomic_json(where, {"rate": float(rate), "first": first, **found})
        return where

    def scene(self, source, start, used):
        """(how the hand-held camera moves while a shot lasts, what can be told of it)"""
        from clipen.post import marks

        a, b = max(0.0, math.floor(start * 2 - 0.5) / 2), min(source.seconds, math.ceil((start + used) * 2 + 0.5) / 2)
        said = {"kind": "scene", "from": a, "to": b, "at": (a + b) / 2}
        with _turn(json.dumps([source.path, said], sort_keys=True, default=str)):
            found, facts = marks.find(self, source, said)
        return marks.placed(self, source, {**said, "found": found}), facts

    def place(self, kept, by_hand, source):
        """The scene of a clip as marks.find has it, checked by how the hand moved: laid on one wall, or on somebody who fills the picture, it
        would carry along what is meant to stay in its place."""
        import numpy as np

        from clipen.editing.production_media import atomic_json
        from clipen.post import handheld

        known, hand = Path(kept["folder"]), json.loads(Path(by_hand).read_text(encoding="utf-8"))
        meta = json.loads((known / "meta.json").read_text(encoding="utf-8"))
        steps = np.array(hand["steps"])
        if not len(steps) or len(meta["way"]) != len(steps) + 1 or handheld.sure(float(np.median(steps[:, 4]))) < 0.5:
            return kept
        found = np.array(meta["way"]).reshape(-1, 3, 3)
        still = int(np.argmin([np.abs(m - np.eye(3)).sum() for m in found]))
        ways = handheld.places(steps, still, source.height / source.width)
        spots = np.array([[0.5, 0.5, 1], [0.2, 0.2, 1], [0.8, 0.2, 1], [0.8, 0.8, 1], [0.2, 0.8, 1]]).T
        at = lambda m: (m @ spots)[:2] / (m @ spots)[2]
        if max(float(np.abs(at(a) - at(b)).max()) for a, b in zip(found, ways)) < 0.02:
            return kept
        where = known.with_name(f"{known.name}-hand")
        if not (where / "meta.json").is_file():
            on_disk.folder(where)
            atomic_json(where / "meta.json", {**meta, "way": [[round(float(v), 8) for v in m.ravel()] for m in ways]})
        return {**kept, "folder": str(where)}
