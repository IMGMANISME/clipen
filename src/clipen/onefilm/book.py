"""What there is in the footage, measured before an AI is asked: pictures of every clip, what moves, what is heard."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from clipen import on_disk
from clipen.post.crew import gently
from clipen.rendering import hdr

from .footage import _turn, ffmpeg, quick

LOOKS, WIDE = 4, 320  # looks a second, and how wide they are
PAGE, COLUMNS = 1440, 6
TILES = COLUMNS * 10  # pictures on a page
MOST = 330  # pictures of all clips together
EACH = 1.6  # a picture for about every so many seconds of a clip
SPARSE = 2.5  # pictures of a clip further apart than this many seconds are too few to know it by
_VERSION = 3
_SECOND = re.compile(rb"pts_time:\s*(-?[\d.]+)")


def measure(source, base, known=None):
    """One clip: what was measured is kept in BASE.look.json and its pictures, side by side, in BASE.look.jpg. known(source):
    what somebody knows of it already: {"loud": how loud every half second is}. Who comes while it is being measured gets what
    is found then."""
    with _turn(f"look of {base}"):
        return _measure(source, base, known)


def _measure(source, base, known):
    about, strip = Path(f"{base}.look.json"), Path(f"{base}.look.jpg")
    stat = Path(source.path).stat()
    mark = [_VERSION, stat.st_size, stat.st_mtime_ns]
    try:
        told = json.loads(about.read_text(encoding="utf-8"))
        if told["mark"] == mark and on_disk.there(strip):
            return told | {"strip": str(strip)}
    except (OSError, ValueError, KeyError):
        pass
    on_disk.folder(about.parent)
    looks, at = _looks(source) if not source.still else _look(source)
    if not len(looks):
        raise ValueError(f"{source.path}: no picture could be read")
    grey = [cv2.cvtColor(p, cv2.COLOR_BGR2GRAY) for p in looks]
    moves, sharp = [0.0], [float(cv2.Laplacian(g, cv2.CV_32F).var()) for g in grey]
    for n in range(1, len(grey)):
        # Pictures further apart differ more, though not by as much as they are further apart.
        apart = max(1.0, (at[n] - at[n - 1]) * LOOKS)
        moves.append(float(np.abs(grey[n].astype(np.int16) - grey[n - 1]).mean()) / 255 * 100 / apart**0.5)
    kept = _worth_seeing(at, sharp, source.seconds) if not source.still else [0]
    loud = (known(source) or {}).get("loud") if known else None
    told = {
        "mark": mark,
        "times": [round(at[n], 3) for n in kept],
        "at": [round(t, 2) for t in at],
        "movement": [round(v, 1) for v in moves],
        "light": round(float(np.mean([g.mean() for g in grey])) / 255, 2),
        "loud": loud if loud is not None else _loud(source) if source.sound else [],
    }
    on_disk.write(strip, cv2.imencode(".jpg", np.hstack([looks[n] for n in kept]), (cv2.IMWRITE_JPEG_QUALITY, 90))[1].tobytes())
    on_disk.write(about, json.dumps(told, ensure_ascii=False))
    return told | {"strip": str(strip)}


def _beside(command, longest):
    """Runs it, and has it stand back for the film: what of the footage is not measured yet, nobody waits for."""
    process = gently(subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE), 15)
    try:
        said, wrong = process.communicate(timeout=longest)
    except BaseException:
        process.kill()
        process.wait()
        raise
    return subprocess.CompletedProcess(command, process.returncode, said, wrong)


def _looks(source):
    """(small pictures of a clip, the second of each): several a second of its stand-in where there is one, else of the
    original only the pictures that stand by themselves in the file, which are read many times as quickly as all of it."""
    if source.height > source.width:
        wide, high = max(2, round(WIDE * source.width / source.height / 2) * 2), WIDE
    else:
        wide, high = WIDE, max(2, round(WIDE * source.height / source.width / 2) * 2)
    small = source.standin()
    shown = f"scale={wide}:{high}:flags=area" + ("" if small else hdr.to_sdr(source.transfer, full_range=source.full_range)) + ",format=bgr24"

    def read(before, filters):
        command = [ffmpeg(), "-nostdin", "-nostats", *before, "-i", small or source.path, "-map", "0:v:0", "-an", "-vf", f"{filters}{shown},showinfo=checksum=0"]
        done = _beside([*command, "-fps_mode", "passthrough", "-f", "rawvideo", "-"], 900)
        pictures = np.frombuffer(done.stdout[: len(done.stdout) // (wide * high * 3) * wide * high * 3], np.uint8).reshape(-1, high, wide, 3)
        times = [max(0.0, float(t)) for t in _SECOND.findall(done.stderr)][: len(pictures)]
        return (pictures[: len(times)], times) if times else (pictures[:0], [])

    steady = f"fps={LOOKS}:start_time=0,"
    if small:
        looks, times = read([], steady)
        if times:
            return looks, times
        small = None
    looks, times = read(["-discard:v", "nokey", "-skip_frame", "nokey"], "")
    gaps = [b - a for a, b in zip([0.0, *times], [*times, source.seconds])]
    if times and max(gaps) <= SPARSE:
        return looks, times
    # Few pictures stand by themselves here: every one has to be read.
    for fast in dict.fromkeys((quick(), ())):
        looks, times = read([*fast], steady)
        if times:
            return looks, times
    return looks, times


def _look(source):
    """The one picture of a photo, as _looks gives those of a clip."""
    from clipen.media import stills

    share = WIDE / max(source.width, source.height)
    wide, high = (max(2, round(v * share)) for v in (source.width, source.height))
    picture = np.asarray(stills.read(source.path, wide).resize((wide, high)))
    return picture[None, :, :, ::-1], [0.0]


def _count(seconds):
    if seconds == math.inf:
        return 1
    return int(min(10, max(3, math.ceil(seconds / EACH))))


def _worth_seeing(at, sharp, seconds):
    """Which looks to show: spread over a clip, each the clearest one near its place."""
    count = _count(seconds)
    end = max(seconds, at[-1])
    found = []
    for k in range(count):
        middle, reach = (k + 0.5) / count * end, min(0.3, end / count / 2)
        near = [n for n, t in enumerate(at) if abs(t - middle) <= reach] or [min(range(len(at)), key=lambda n: abs(at[n] - middle))]
        best = max(near, key=lambda n: sharp[n])
        if not found or best > found[-1]:
            found.append(best)
    return found


def _loud(source):
    """How loud every half second is, in dB."""
    raw = _beside([ffmpeg(), "-v", "error", "-nostdin", "-i", source.path, "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], 600).stdout
    samples = np.frombuffer(raw[: len(raw) // 2 * 2], np.int16).astype(np.float32) / 32768
    return [round(float(20 * np.log10(max(1e-5, np.sqrt((samples[k : k + 4000] ** 2).mean()))))) for k in range(0, len(samples), 4000)]


def _sudden(loud):
    """Seconds where something is suddenly heard."""
    return [round(k / 2, 1) for k in range(1, len(loud)) if loud[k] - loud[k - 1] >= 12 and loud[k] > -35][:4]


def of(clips, folder, cancel=None, known=None, songs=None, progress=None, base=None, each=None):
    """The book of all clips: {"clips": {name: told}, "songs": {name: told}}. base(source): where what is measured of a clip is
    kept, so that whatever was measured when the footage came is there; without it, in the folder. each(name, told): told of
    every clip as soon as it is measured."""
    done, lock = [0], threading.Lock()

    def one(source):
        if cancel is not None and cancel.is_set():
            raise ValueError("called off")
        try:
            told = measure(source, base(source) if base else Path(folder) / source.name, known)
        except Exception as error:  # noqa: BLE001 - one clip that cannot be read is no reason to know nothing of the others
            told = {"times": [], "at": [], "movement": [0.0], "light": 0.5, "loud": [], "unreadable": str(error)[:200]}
        with lock:
            done[0] += 1
            if each:
                each(source.name, told)
            if progress:
                progress(done[0], len(clips))
        return told

    with ThreadPoolExecutor(max(4, min(8, (os.cpu_count() or 4) - 2))) as pool:
        listening = [(name, pool.submit(song, path)) for name, path in (songs or {}).items()]
        told = dict(zip(clips, pool.map(one, clips.values())))
        return {"clips": told, "songs": {name: one.result() for name, one in listening}}


def song(path):
    """A song's beats, and where it gets louder or softer."""
    from clipen.finishing.audio import measure_audio

    with open(path, "rb") as file:
        told = measure_audio(file.fileno(), 0, threading.Event())
    return {k: told[k] for k in ("bpm", "beats_seconds", "offbeats_seconds", "sections", "analyzed_seconds") if k in told}


def lines(clips, book):
    """A line for every clip: what it is, when it was filmed, where most happens, what is said."""
    quiet = [v for t in book["clips"].values() for v in t.get("loud") or ()]
    out = []
    for name, source in clips.items():
        told = book["clips"][name]
        moves = told["movement"][1:] or [0]
        most = max(range(len(moves)), key=lambda k: moves[k])
        when = (told["at"][most + 1] if len(told["at"]) > most + 1 else 0) if told.get("at") else 0
        parts = [f"{name} {'photo' if source.still else f'{source.seconds:.1f}s'} {source.width}x{source.height}"]
        if told.get("unreadable"):
            out.append(parts[0] + " · cannot be read; leave it out")
            continue
        if source.filmed:
            parts.append(source.filmed[5:16].replace("T", " "))
        level = float(np.mean(moves))
        if not source.still:
            parts.append("hardly moves" if level < 1.2 else f"moves most around {when:.1f}s" if moves[most] > 1.8 * level else "moves throughout" if level > 5 else "moves a little")
        if source.clear:
            parts.append("see-through where it is empty")
        if source.origin and not source.still:
            parts.append("an animation" + (", of which only this much is used" if source.cut else ""))
        if told["light"] < 0.2:
            parts.append("dark")
        if sudden := _sudden(told["loud"]):
            parts.append("sudden sound at " + ", ".join(f"{s:g}" for s in sudden))
        elif told["loud"] and quiet and max(told["loud"]) < np.median(quiet) - 12:
            parts.append("quiet")
        out.append(" · ".join(parts))
        out += said("", told.get("speech") or ())
    return out


def said(name, rows):
    return [f"{name:3}{a:.1f}-{b:.1f}s 「{text}」" + (" (unsure)" if more and more[0] else "") for a, b, text, *more in rows]


def songs_told(book):
    out = []
    for name, told in book["songs"].items():
        beats = told.get("beats_seconds") or []
        out.append(f"song {name}: {told.get('analyzed_seconds', 0):.0f}s, {told.get('bpm') or '?'} BPM")
        if beats:
            out.append("   beats: " + " ".join(f"{b:.2f}" for b in beats[:260]))
        for s in told.get("sections") or ():
            out.append(f"   {s['start']:.1f}-{s['end']:.1f}s: {-s['below_loud_db']:.0f} dB from its loudest")
    return out


SEEMS = {"music": "music", "voice": "somebody speaks", "effect": "a sound"}


def sounds_told(sounds, book, songs=()):
    """A line for every sound file of the person's: what it is, how long, where it is loudest, what is said in it."""
    out = []
    for name, one in sounds.items():
        parts = [f"sound {name}: {one.seconds:.1f}s", SEEMS[one.seems] + ("" if one.by_person else " as far as can be measured")]
        if one.seems == "effect" and one.loudest is not None:
            parts.append(f"loudest at {one.loudest:g}s")
        if one.level is not None:
            parts.append(f"{one.level:g} dB")
        if one.seems == "music" and name in songs:
            parts.append("its beats are told with the songs")
        out.append(" · ".join(parts))
        out += said("", book["sounds"][name].get("speech") or ())
    return out


def shown(clips):
    """{clip: how many of its pictures are shown}, told from how long the clips are: the more footage, the fewer of each."""
    return {name: len(some) for name, some in _within({name: _count(source.seconds) for name, source in clips.items()}, MOST).items()}


def pages(clips, book, folder, most=None):
    """These clips on as few pages as they fit on, each picture with its clip and second; upright ones on pages of their own.
    most: {clip: how many of its pictures}."""
    counts = {name: len(book["clips"][name]["times"]) for name in clips}
    files, kept = [], {name: _spread(counts[name], (most or {}).get(name, counts[name])) for name in clips}
    for tall in (False, True):
        tiles = [
            (name if not source.still else f"{name} photo", None if source.still else book["clips"][name]["times"][n], (book["clips"][name]["strip"], n, len(book["clips"][name]["times"])), n == kept[name][0])
            for name, source in clips.items()
            if (source.height > source.width) == tall
            for n in kept[name]
        ]
        files += laid(tiles, Path(folder) / ("pages-tall" if tall else "pages"), *((9, 16 / 9) if tall else (COLUMNS, 9 / 16)))
    return files


def _within(counts, most):
    """Which pictures of every clip are shown when all of them would be too many: fewer of the long ones, never none."""
    each = max(counts.values(), default=1)
    while each > 1 and sum(min(each, c) for c in counts.values()) > most:
        each -= 1
    return {name: _spread(c, each) for name, c in counts.items()}


def _spread(count, most):
    some = max(0, min(most, count))
    return [round((k + 0.5) * count / some - 0.5) for k in range(some)]


def laid(tiles, folder, columns, ratio=9 / 16, most=1440):
    """[(label, second, picture or (strip, which of it, of how many), first of its kind)] on pages of rows; the files of the pages."""
    on_disk.folder(folder)
    wide = PAGE // columns
    high = round(wide * ratio)
    rows = max(1, most // high)
    files, strips = [], {}

    def picture_of(one):
        if isinstance(one, np.ndarray):
            return one
        path, n, count = one
        if path not in strips:
            strips[path] = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
        each = strips[path].shape[1] // count
        return strips[path][:, n * each : (n + 1) * each]

    for start in range(0, len(tiles), rows * columns):
        some = tiles[start : start + rows * columns]
        sheet = np.full((math.ceil(len(some) / columns) * high, PAGE, 3), 24, np.uint8)
        for k, (label, t, picture, first) in enumerate(some):
            x, y = k % columns * wide, k // columns * high
            one = picture_of(picture)
            scale = min(wide / one.shape[1], high / one.shape[0])
            one = cv2.resize(one, (round(one.shape[1] * scale), round(one.shape[0] * scale)), interpolation=cv2.INTER_AREA)
            px, py = x + (wide - one.shape[1]) // 2, y + (high - one.shape[0]) // 2
            sheet[py : py + one.shape[0], px : px + one.shape[1]] = one
            text = f"{label} {t:.1f}" if t is not None else str(label)
            size = 0.42 if columns >= 6 else 0.55
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, size, 1)
            cv2.rectangle(sheet, (x, y), (x + tw + 6, y + th + 7), (0, 0, 0), -1)
            cv2.putText(sheet, text, (x + 3, y + th + 3), cv2.FONT_HERSHEY_SIMPLEX, size, (90, 220, 255) if first else (240, 240, 240), 1, cv2.LINE_AA)
            if first:
                cv2.line(sheet, (x, y), (x, y + high), (80, 80, 255), 2)
        path = folder / f"{len(files) + 1:02d}.jpg"
        on_disk.write(path, cv2.imencode(".jpg", sheet, (cv2.IMWRITE_JPEG_QUALITY, 82))[1].tobytes())
        files.append(path)
    return files
