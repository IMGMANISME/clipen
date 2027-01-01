"""What a finished film shows about how it was cut, read from the file alone.

A film someone else made has no timeline, so this measures the picture and the sound: where one shot becomes
the next, how long shots last, how still the camera is, how empty the picture is, and when the music comes in. The
film Clipen made is measured the same way when the two are set side by side, so an error falls on both alike.

These are facts. What they mean, and which of them make the style, is for the AI and the person to say; the code
judges nothing. Nothing leaves this computer here.
"""

from __future__ import annotations

import json
import subprocess
from collections import deque
from pathlib import Path

import numpy as np

from clipen.projects import ProjectError

LONGEST_SECONDS = 15 * 60
_LONG_SIDE = 256
# Frames on each side of a moment that a slow join is looked for across: about a third of a second.
_REACH = 9
_SMALL = (32, 18)


def _probe(path: Path) -> tuple[int, int, float, float, bool]:
    asked = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    try:
        told = json.loads(asked.stdout)
        picture = next(s for s in told["streams"] if s["codec_type"] == "video")
        top, bottom = (int(v) for v in picture["avg_frame_rate"].split("/"))
        wide, high = int(picture["width"]), int(picture["height"])
        turned = any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in picture.get("side_data_list", []))
        seconds = float(told["format"]["duration"])
        if not (top and bottom and wide and high and seconds > 0):
            raise ValueError
    except (KeyError, StopIteration, TypeError, ValueError, ZeroDivisionError):
        raise ProjectError(
            "reference_film_invalid", "這個檔案沒有可以看的影片，請換一支影片檔。", status_code=422
        ) from None
    if turned:
        wide, high = high, wide
    return wide, high, top / bottom, seconds, any(s["codec_type"] == "audio" for s in told["streams"])


def _whole_move(flow, high, wide):
    """The one move of the whole picture that most of it agrees on: (x, y, size, turn, share that agrees)."""
    import cv2

    step = 12
    y, x = np.mgrid[step // 2 : high : step, step // 2 : wide : step]
    here = np.stack([x.ravel(), y.ravel()], 1).astype(np.float32)
    there = here + flow[y.ravel(), x.ravel()]
    cv2.setRNGSeed(7)
    found, agree = cv2.estimateAffinePartial2D(here, there, method=cv2.RANSAC, ransacReprojThreshold=0.6)
    if found is None:
        return None
    centre = found @ np.array([wide / 2, high / 2, 1.0])
    size = float(np.hypot(found[0, 0], found[1, 0]))
    turn = float(np.degrees(np.arctan2(found[1, 0], found[0, 0])))
    share = float(np.mean(agree))
    return float(centre[0] - wide / 2), float(centre[1] - high / 2), size, turn, share, found


def _same(one, other) -> float:
    one, other = one - one.mean(), other - other.mean()
    return float((one * other).sum() / np.sqrt((one * one).sum() * (other * other).sum() + 1e-6))


def _bigger(before, after) -> tuple[float, float]:
    """How alike two pictures are once one is slid and sized over the other: (likeness, size of the second)."""
    import cv2

    high, wide = before.shape

    def sized(picture, by):
        turn = cv2.getRotationMatrix2D((wide / 2, high / 2), 0, by)
        return cv2.warpAffine(picture, turn, (wide, high), borderMode=cv2.BORDER_REPLICATE)

    def slid(one, other):
        one, other = one - one.mean(), other - other.mean()
        across = np.fft.irfft2(np.conj(np.fft.rfft2(one)) * np.fft.rfft2(other), s=one.shape)
        return float(across.max() / np.sqrt((one * one).sum() * (other * other).sum() + 1e-6))

    before, after = before.astype(np.float32), after.astype(np.float32)
    tries = [(slid(sized(before, by), after), by) for by in np.arange(1, 1.52, 0.05)]
    tries += [(slid(before, sized(after, by)), 1 / by) for by in np.arange(1.05, 1.52, 0.05)]
    likeness, by = max(tries)
    return round(likeness, 2), round(float(by), 2)


def _detail(gray):
    """How much is going on in each part of the picture: the spread of light in every tile."""
    import cv2

    light = gray.astype(np.float32)
    mean = cv2.blur(light, (9, 9))
    return np.sqrt(np.maximum(cv2.blur(light * light, (9, 9)) - mean * mean, 0))


def _read(path, wide, high, fps, seconds, cancel, progress):
    """Every frame once, keeping only what the rest of the module needs."""
    import cv2

    if wide >= high:
        w, h = _LONG_SIDE, max(2, round(_LONG_SIDE * high / wide / 2) * 2)
    else:
        w, h = max(2, round(_LONG_SIDE * wide / high / 2) * 2), _LONG_SIDE
    small = _SMALL if w >= h else _SMALL[::-1]
    size = w * h * 3
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-an"]
    command += ["-vf", f"scale={w}:{h}:flags=area,setsar=1", "-fps_mode", "cfr", "-r", f"{fps:.6f}"]
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    rows, looks, colours, pairs, details = [], [], [], {}, []
    recent, before = deque(maxlen=5), None
    process = subprocess.Popen(
        [*command, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    try:
        while len(raw := process.stdout.read(size)) == size:
            if cancel is not None and cancel.is_set():
                raise ProjectError("reference_cancelled", "已停止。", status_code=409)
            n = len(rows)
            colour = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            gray = cv2.cvtColor(colour, cv2.COLOR_BGR2GRAY)
            looks.append(cv2.resize(gray, small, interpolation=cv2.INTER_AREA).astype(np.float32))
            hist = cv2.calcHist([colour], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3).ravel()
            colours.append((hist / hist.sum()).astype(np.float32))
            row = {"left": 0.0, "moved": None, "changed": 0.0, "flow": 0.0}
            if before is not None:
                went = flow.calc(before, gray, None)
                row["flow"] = float(np.percentile(np.hypot(went[..., 0], went[..., 1]), 60)) / w * 100
                move = _whole_move(went, h, w)
                plain = float(cv2.absdiff(before, gray).mean())
                row["changed"] = plain
                if move is not None and move[4] >= 0.35:
                    carried = cv2.warpAffine(before, move[5], (w, h), borderMode=cv2.BORDER_REPLICATE)
                    row["left"] = min(plain, float(cv2.absdiff(carried, gray).mean()))
                    row["moved"] = move[:5]
                else:
                    row["left"] = plain
                # Only a frame that could be a cut is worth keeping whole.
                if row["left"] > 6 and row["left"] > 3 * float(np.median(recent or [0])) + 2:
                    pairs[n] = (before, gray)
                recent.append(row["left"])
            if n % max(1, round(fps / 2)) == 0:
                details.append((n, gray.copy(), colour[::2, ::2].copy()))
            rows.append(row)
            before = gray
            if n % 60 == 0 and progress is not None:
                progress(min(0.99, n / max(1.0, seconds * fps)))
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
    if len(rows) < 2:
        raise ProjectError("reference_film_invalid", "這個檔案沒有可以看的影片，請換一支影片檔。", status_code=422)
    return rows, looks, colours, pairs, details, (w, h)


def _joins(rows, looks, colours, pairs, fps):
    """Where one shot becomes the next: at one frame, or slowly."""
    left, count = np.array([r["left"] for r in rows]), len(rows)
    cuts = []
    for n in range(1, count):
        near = np.r_[left[max(1, n - 5) : n], left[n + 1 : n + 6]]
        if (
            len(near) > 1
            and left[n] > 6
            and left[n] > 3 * np.median(near) + 2
            and left[n] > 1.6 * np.sort(near)[-2]
            and left[n] == left[max(1, n - 3) : n + 4].max()
        ):
            cuts.append(n)
    apart = np.zeros(count)
    for n in range(_REACH, count - _REACH):
        apart[n] = min(
            1 - _same(looks[n - a], looks[n + b]) + 1 - np.minimum(colours[n - a], colours[n + b]).sum()
            for a in (_REACH - 5, _REACH)
            for b in (_REACH - 5, _REACH)
        )
    found = []
    for n in cuts:
        join = {"frame": n, "kind": "cut"}
        if n in pairs:
            likeness, size = _bigger(*pairs[n])
            if likeness >= 0.6:
                join |= {"maybe_same_shot": True, "size_after": size}
        found.append(join)
    for n in range(_REACH, count - _REACH):
        if apart[n] > 0.7 and apart[n] == apart[max(0, n - 10) : n + 11].max():
            if not any(abs(n - c) <= _REACH + 3 for c in cuts):
                found.append({"frame": n, "kind": "slow"})
    found.sort(key=lambda j: j["frame"])
    return [j | {"at": round(j["frame"] / fps, 2)} for j in found]


def _camera(rows, start, end, fps, wide):
    """How the camera carries itself through one shot, in % of the picture's width."""
    inside = rows[start + 2 : end - 1] if end - start > 6 else rows[start + 1 : end]
    moves = [r["moved"] for r in inside if r["moved"] is not None and r["moved"][4] >= 0.4]
    if len(moves) < max(4, 0.4 * len(inside)):
        return None
    across = np.array([[m[0], m[1]] for m in moves]) / wide * 100
    travel = across.sum(0)
    speed = np.hypot(*across.T)
    # What is left after a third of a second is smoothed out is the hand holding the camera, not where it goes.
    window = max(3, round(fps / 3)) | 1
    path = np.cumsum(across, 0)
    if len(path) > window:
        pad = np.pad(path, ((window // 2, window // 2), (0, 0)), mode="edge")
        smooth = np.stack([np.convolve(pad[:, k], np.ones(window) / window, "valid") for k in (0, 1)], 1)
        inner = slice(window // 2, len(path) - window // 2)
        shake = float(np.sqrt(((path - smooth)[inner] ** 2).sum(1).mean()))
    else:
        shake = 0.0
    return {
        "speed": round(float(np.median(speed)) * fps, 1),
        "travel": [round(float(travel[0]), 1), round(float(travel[1]), 1)],
        "shake": round(shake, 3),
        "grows": round(float(np.prod([m[2] for m in moves])), 2),
    }


def _air(gray):
    """How much of the picture has nothing going on in it: all of it, and its upper third."""
    quiet = _detail(gray) < 6
    return float(quiet.mean()), float(quiet[: gray.shape[0] // 3].mean())


def _held(details, size):
    """The words or mark that stay in one place over changing pictures: its box as shares of the picture, or None."""
    import cv2

    if len(details) < 4:
        return None
    wide, high = size
    edges = []
    for _, gray, _ in details[:: max(1, len(details) // 120)]:
        light = gray.astype(np.float32)
        edges.append(np.stack([cv2.Sobel(light, cv2.CV_32F, 1, 0), cv2.Sobel(light, cv2.CV_32F, 0, 1)], -1))
    # An edge that is there in the middle frame of all of them, facing the same way, belongs to no one shot.
    steady = np.hypot(*np.moveaxis(np.median(np.stack(edges), 0), -1, 0))
    mask = cv2.morphologyEx((steady > 60).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 15), np.uint8))
    _, _, found, _ = cv2.connectedComponentsWithStats(mask)
    marks = [b for b in found[1:] if b[4] > 20 and b[2] < 0.9 * wide and b[3] < 0.5 * high]
    if not marks:
        return None
    x, y, w, h, _ = max(marks, key=lambda b: b[4])
    return {k: round(float(v), 3) for k, v in zip("xywh", (x / wide, y / high, w / wide, h / high))}


def _behind(gray, box):
    """How much of the picture right around a box is plain, so that words there are easy to read."""
    high, wide = gray.shape
    x, y, w, h = box["x"] * wide, box["y"] * high, box["w"] * wide, box["h"] * high
    more = max(6, 0.8 * h)
    area = np.zeros(gray.shape, bool)
    area[max(0, int(y - more)) : int(y + h + more) + 1, max(0, int(x - more)) : int(x + w + more) + 1] = True
    # The words themselves are left out, with the edge the measuring window sees around them.
    area[max(0, int(y - 4)) : int(y + h + 4) + 1, max(0, int(x - 4)) : int(x + w + 4) + 1] = False
    return float((_detail(gray)[area] < 6).mean()) if area.any() else 1.0


def _long_line(gray):
    """How far the one line that crosses most of the picture leans, in degrees; None where nothing does."""
    import cv2

    lines = cv2.createLineSegmentDetector().detect(gray)[0]
    best = None
    for x1, y1, x2, y2 in lines[:, 0] if lines is not None else ():
        long = float(np.hypot(x2 - x1, y2 - y1)) / gray.shape[1]
        lean = (float(np.degrees(np.arctan2(y2 - y1, x2 - x1))) + 90) % 180 - 90
        if long >= 0.6 and abs(lean) < 10 and (best is None or long > best[0]):
            best = (long, lean)
    return None if best is None else round(best[1], 1)


def _leans(grays):
    """The same over a shot: told only when a good part of its pictures show such a line."""
    grays = grays[:: max(1, len(grays) // 8)]
    found = [lean for gray in grays if (lean := _long_line(gray)) is not None]
    return round(float(np.median(found)), 1) if len(found) * 3 >= len(grays) and found else None


def _tone(colour):
    flat = colour.reshape(-1, 3).astype(np.float32)
    light = flat @ np.array([0.114, 0.587, 0.299], np.float32)
    return {
        "light": round(float(np.median(light))),
        "dark_end": round(float(np.percentile(light, 2))),
        "bright_end": round(float(np.percentile(light, 98))),
        "colourful": round(float((flat.max(1) - flat.min(1)).mean())),
        "warm": round(float((flat[:, 2] - flat[:, 0]).mean())),
    }


def _shots(rows, joins, details, fps, size, words):
    ends = [0, *(j["frame"] for j in joins), len(rows)]
    shots = []
    for number, (a, b) in enumerate(zip(ends, ends[1:]), 1):
        middle = min(details, key=lambda d: abs(d[0] - (a + b) / 2))
        inside = [d for d in details if a + 2 <= d[0] < b - 2] or [middle]
        air = np.median([_air(d[1]) for d in inside], axis=0)
        # Frames that repeat the one before are footage slowed down without new frames made.
        steps = np.array([r["changed"] for r in rows[a + 2 : b - 1]])
        still = float((steps < 0.25 * np.median(steps) + 0.05).mean()) if len(steps) > 8 else 0.0
        shots.append(
            {
                "shot": number,
                "from": round(a / fps, 2),
                "seconds": round((b - a) / fps, 2),
                "camera": _camera(rows, a, b, fps, size[0]),
                "moves": round(float(np.median([r["flow"] for r in rows[a + 1 : b]] or [0])) * fps, 1),
                "leans": _leans([d[1] for d in inside]),
                "empty": round(float(air[0]), 2),
                "empty_top": round(float(air[1]), 2),
                **(
                    {"clean_behind_words": round(float(np.median([_behind(d[1], words) for d in inside])), 2)}
                    if words
                    else {}
                ),
                "repeats": round(still, 2) if 0.2 < still < 0.8 else 0,
                **_tone(np.concatenate([d[2].reshape(-1, 3) for d in inside[:8]])),
            }
        )
    return shots


def _sound(path, joins):
    """Loudness, where the sound falls silent or comes in, and whether cuts sit on the song's beats."""
    rate = 8000
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(rate)]
        + ["-f", "s16le", "-"],
        capture_output=True,
        timeout=600,
        check=False,
    ).stdout
    heard = np.frombuffer(raw[: len(raw) // 2 * 2], np.int16).astype(np.float32) / 32768
    if len(heard) < rate:
        return None
    hop = rate // 20
    loud = heard[: len(heard) // hop * hop].reshape(-1, hop)
    level = 20 * np.log10(np.sqrt((loud * loud).mean(1)) + 1e-3)
    usual = float(np.percentile(level, 75))
    told = {"usual_db": round(usual, 1), "silences": [], "comes_in": []}
    quiet, at = level < min(-45, usual - 22), None
    for n, still in enumerate([*quiet, False]):
        if still and at is None:
            at = n
        elif not still and at is not None:
            if (n - at) * hop / rate >= 0.25 and at > 0 and n < len(quiet):
                told["silences"].append({"from": round(at * hop / rate, 2), "to": round(n * hop / rate, 2)})
            at = None
    # A second that is much louder than the one before it: a song or an effect coming in.
    span = 20
    for n in range(span, len(level) - span):
        rise = float(np.median(level[n : n + span]) - np.median(level[n - span // 2 : n]))
        if rise >= 9 and level[n] - level[n - 1] >= 3:
            when = round(n * hop / rate, 2)
            if not told["comes_in"] or when - told["comes_in"][-1]["at"] > 1:
                told["comes_in"].append({"at": when, "louder_db": round(rise, 1)})
    told["silences"], told["comes_in"] = told["silences"][:12], told["comes_in"][:12]
    # A long quiet beginning hides the song's pulse: listen from where the song comes in.
    begin = max(told["comes_in"], key=lambda c: c["louder_db"])["at"] if told["comes_in"] else 0.0
    begin = begin if begin < 0.6 * len(heard) / rate else 0.0
    cuts = np.array([j["at"] for j in joins if j["kind"] == "cut"])
    if song := _beat_of(heard[int(begin * rate) :], rate, cuts - begin):
        told["beat"] = song
    return told


def _beat_of(heard, rate, cuts):
    """The song's beat, and how steadily the cuts keep one place in it beside how steadily any others would.

    Read in stretches of up to 40 s, since a long film changes songs. One steady grid is laid over what starts to
    sound; the same song counted twice as fast or slow is tried too, and paid for in the chance that is told. Only
    steadiness counts: a beat may be heard a few frames late here, and by the editor.
    """
    hop, window = rate // 100, 512
    if len(heard) < 5 * rate:
        return None
    draw, found = np.random.default_rng(7), []
    for start in range(0, len(heard), 40 * rate):
        part = heard[start : start + 40 * rate]
        if len(part) < 5 * rate:
            continue
        frames = np.lib.stride_tricks.sliding_window_view(part, window)[::hop] * np.hanning(window)
        strength = np.log1p(100 * np.abs(np.fft.rfft(frames, axis=1)))
        begins = np.maximum(np.diff(strength, axis=0), 0).sum(1)
        begins = np.maximum(begins - np.convolve(begins, np.ones(21) / 21, "same"), 0)
        if begins.std() < 1e-3:
            continue
        soft = np.convolve(begins, [0.25, 0.6, 1, 0.6, 0.25], "same")
        grids = []
        for bpm in np.arange(60, 180, 0.1):
            period = 6000 / bpm
            at = np.arange(0, period, 1.5)
            where = (at[:, None] + np.arange(int(len(soft) / period) - 1) * period).round().astype(int)
            fits = soft[np.minimum(where, len(soft) - 1)].mean(1)
            # People tap somewhere near 110 a minute; a slower or faster count has to fit better.
            grids.append((fits.max() * np.exp(-0.5 * (np.log2(bpm / 110) / 0.7) ** 2), bpm, fits.max()))
        best = max(grids)
        clear = best[2] / soft.mean()
        if clear < 1.8:
            continue
        inside = cuts[(cuts > start / rate) & (cuts < (start + len(part)) / rate)]
        told = {"bpm": round(float(best[1]), 1), "seconds": len(part) / rate}
        if len(inside) >= 4:
            tried = []
            for by in (1, 0.5, 2, 2 / 3, 1.5):
                # The count itself has to be one the song bears out, never one only the cuts would like.
                near = [g for g in grids if abs(g[1] - best[1] * by) < 1]
                if not near or max(near, key=lambda g: g[2])[2] < 0.5 * best[2]:
                    continue
                period = 60 / max(near, key=lambda g: g[2])[1]
                turn = np.exp(2j * np.pi * inside / period)
                mine = np.abs(np.angle(turn / turn.mean())).mean()
                luck = np.exp(2j * np.pi * draw.uniform(0, 1, (2000, len(inside))))
                luck = np.abs(np.angle(luck / luck.mean(1, keepdims=True))).mean(1)
                chance = float((luck <= mine).mean())
                tried.append((chance, period, mine / (2 * np.pi) * period, luck.mean() / (2 * np.pi) * period))
            chance, period, off, usual = (float(v) for v in min(tried))
            told |= {
                "bpm": round(60 / period, 1),
                "cuts": len(inside),
                "off_seconds": round(off, 3),
                "by_chance_seconds": round(float(usual), 3),
                "chance_of_this": round(min(1.0, chance * len(tried)), 3),
                "beats_between_cuts": round(float(np.median(np.diff(inside))) / period, 1),
            }
        found.append(told)
    if not found:
        return None
    # The stretch with the most cuts speaks for the film.
    return max(found, key=lambda f: (f.get("cuts", 0), f["seconds"])) | {"stretches": len(found)}


def measure(path: Path, cancel=None, progress=None) -> dict:
    """Everything this module can say about one film."""
    path = Path(path)
    wide, high, fps, seconds, sounding = _probe(path)
    if seconds > LONGEST_SECONDS:
        raise ProjectError("reference_film_long", "參考片最長 15 分鐘，請換一支短一點的。", status_code=422)
    if seconds < 3:
        raise ProjectError("reference_film_short", "參考片太短，看不出剪法，請換一支 3 秒以上的。", status_code=422)
    fps = min(fps, 60.0)
    rows, looks, colours, pairs, details, size = _read(path, wide, high, fps, seconds, cancel, progress)
    joins = _joins(rows, looks, colours, pairs, fps)
    words = _held(details, size) if len(joins) > 1 else None
    shots = _shots(rows, joins, details, fps, size, words)
    told = {
        "film": {"seconds": round(len(rows) / fps, 2), "width": wide, "height": high, "fps": round(fps, 3)},
        # Words or a mark that stay put over every shot; words that come and go are for the eye to find.
        "held_words": words,
        "joins": [{k: v for k, v in j.items() if k != "frame"} for j in joins],
        "shots": shots,
        "sound": _sound(path, joins) if sounding else None,
    }
    return told | summed(told)


def summed(told: dict) -> dict:
    """The film in a few numbers, from its shots and joins."""
    shots, joins, film = told["shots"], told["joins"], told["film"]["seconds"]
    lengths = np.array([s["seconds"] for s in shots])
    read = [s["camera"] for s in shots if s["camera"]]
    middle = lambda values, places=2: round(float(np.median(values)), places)
    said = {
        "pace": {
            "shots": len(shots),
            "straight_cuts": sum(j["kind"] == "cut" for j in joins),
            "slow_joins": sum(j["kind"] == "slow" for j in joins),
            "usual_seconds": middle(lengths),
            "most_between": [round(float(np.percentile(lengths, q)), 2) for q in (15, 85)],
            "longest_seconds": round(float(lengths.max()), 2),
            "first_seconds": round(float(lengths[0]), 2),
            "first_share": round(float(lengths[0] / film), 3),
            "last_seconds": round(float(lengths[-1]), 2),
        },
        "camera": {
            "usual_moves": middle([s["moves"] for s in shots], 1),
            "first_moves": shots[0]["moves"],
            "usual_shake": middle([c["shake"] for c in read], 3) if read else None,
        },
        "picture": {
            key: middle([s[key] for s in shots])
            for key in ("empty", "empty_top", "light", "dark_end", "bright_end", "colourful", "warm")
        },
    }
    if told.get("held_words"):
        behind = [s["clean_behind_words"] for s in shots if "clean_behind_words" in s]
        said["held_words"] = told["held_words"] | {
            "clean_behind": middle(behind) if behind else None,
            "shots_not_clean": sum(b < 0.4 for b in behind),
        }
    return said


def without(told: dict, times) -> dict:
    """The same film once a slow join somebody looked at turned out to be none: the two shots are one."""
    drop = {round(float(t), 2) for t in times}
    joins, shots = [], [dict(told["shots"][0])]
    for join, shot in zip(told["joins"], told["shots"][1:]):
        if join["kind"] == "slow" and any(abs(join["at"] - t) <= 0.05 for t in drop):
            before = shots.pop()
            kept = before if before["seconds"] >= shot["seconds"] else shot
            both = round(before["seconds"] + shot["seconds"], 2)
            shots.append({**kept, "shot": before["shot"], "from": before["from"], "seconds": both})
        else:
            joins.append(join)
            shots.append(dict(shot))
    for number, shot in enumerate(shots, 1):
        shot["shot"] = number
    told = {**told, "joins": joins, "shots": shots}
    return told | summed(told)
