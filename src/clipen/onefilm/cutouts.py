"""Pictures with parts one can see through, and pictures that move without being a film: a sticker, a logo that draws itself, an
animation with nothing behind it. Each is put down once as files whatever makes a film can read: one that is solid, as every clip is,
and where parts of it are clear one that keeps them so. The file of the person is only read."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import threading
import uuid
from fractions import Fraction
from pathlib import Path

from clipen import on_disk

VERSION = 1
FASTEST = 50
# A small file can hold pictures without end: of one that is larger than this only the beginning is used.
MOST_FRAMES, MOST_POINTS = 3000, 3_000_000_000
LONG_SIDE = 2000  # how large a drawing without a size of its own is made
_LIGHT = 0.6
_guard, _making = threading.Lock(), {}


def ready(path, folder, told=None):
    """What a file is as a clip, with the files that stand in for it: {"path", "clear", "seconds", "rate", "width", "height", "cut",
    "behind", "still"}, or None where it needs none of that. told: what ffprobe says of its picture, for a film."""
    stat = os.stat(path)
    key = hashlib.sha256(json.dumps([VERSION, str(path), stat.st_size, stat.st_mtime_ns]).encode()).hexdigest()[:24]
    folder = Path(folder)
    about = folder / f"{key}.clear.json"
    with _guard:
        turn = _making.setdefault(str(about), threading.Lock())
    with turn:
        try:
            said = json.loads(about.read_text(encoding="utf-8"))
            if said is None or Path(said["path"]).is_file() and (not said["clear"] or Path(said["clear"]).is_file()):
                return said
        except (OSError, ValueError, KeyError):
            pass
        on_disk.folder(folder, mode=0o700)
        said = _film(path, folder / key, told) if told is not None else _drawing(path, folder / key) if Path(path).suffix.lower() == ".svg" else _moving(path, folder / key)
        part = about.with_name(f".{key}.{uuid.uuid4().hex[:8]}.part")
        part.write_text(json.dumps(said, ensure_ascii=False), encoding="utf-8")
        os.replace(part, about)
        return said


# A film with clear parts


def see_through(video):
    """Whether what ffprobe says of a picture has it see-through, and with which decoder: FFmpeg's own leaves out what is clear in .webm."""
    kind = video.get("codec_name")
    if kind in ("vp8", "vp9"):
        alpha = {k.lower(): v for k, v in (video.get("tags") or {}).items()}.get("alpha_mode")
        return ("libvpx" if kind == "vp8" else "libvpx-vp9") if str(alpha) == "1" else None
    shape = video.get("pix_fmt") or ""
    return "" if shape.startswith(("yuva", "gbrap", "rgba", "bgra", "argb", "abgr", "ya")) else None


MAY_BE_CLEAR = {".mov", ".webm", ".mkv", ".avi"}


def moment(path, second, width):
    """A film's picture at a moment with its clear parts (RGBA), or None where it can have none."""
    from PIL import Image

    from .footage import ffmpeg

    asked = [ffmpeg("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt,width,height:stream_tags", "-of", "json", str(path)]
    try:
        video = json.loads(subprocess.run(asked, capture_output=True, timeout=60).stdout)["streams"][0]
        if (decoder := see_through(video)) is None:
            return None
        high = max(2, round(width * int(video["height"]) / int(video["width"])))
        command = [ffmpeg(), "-v", "error", "-nostdin", *(["-c:v", decoder] if decoder else []), "-ss", f"{second:.3f}", "-i", str(path), "-map", "0:v:0", "-frames:v", "1"]
        raw = subprocess.run([*command, "-vf", f"scale={width}:{high}:in_color_matrix=bt709,format=rgba", "-f", "rawvideo", "-"], capture_output=True, timeout=60).stdout
        return Image.frombytes("RGBA", (width, high), raw) if len(raw) == width * high * 4 else None
    except (OSError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired):
        return None


def _film(path, base, video):
    from .footage import ffmpeg

    decoder = see_through(video)
    if decoder is None:
        return None
    before = ["-c:v", decoder] if decoder else []
    behind = _behind(_some(path, before, video))
    if behind is None:
        return None  # It could be clear and is so nowhere.
    solid = base.with_suffix(".solid.mp4")
    sound = ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "256k"]
    _run([ffmpeg(), "-v", "error", "-nostdin", "-y", *before, "-i", str(path), "-map", "0:v:0", *sound, "-vf", before_a_colour(behind) + _TO_FILM, *_SOLID], solid)
    return {"path": str(solid), "clear": str(path), "decoder": decoder, "behind": behind, "cut": False, "still": False}


_SOLID = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart"]
_TO_FILM = ",scale=trunc(iw/2)*2:trunc(ih/2)*2:out_color_matrix=bt709:out_range=tv,format=yuv420p"


def before_a_colour(behind):
    """The filter that has a see-through picture stand before one colour."""
    value = 255 if behind == "white" else 0
    return f"scale=in_color_matrix=bt709,format=rgba,split[own][all];[all]lutrgb=r={value}:g={value}:b={value}:a=255[back];[back][own]overlay=format=rgb,format=rgb24"


def _some(path, before, video):
    """A few of its pictures, small."""
    import numpy as np

    from .footage import ffmpeg

    wide = 160
    high = max(2, round(wide * int(video["height"]) / int(video["width"])))
    seconds = float(video.get("duration") or 0) or 2
    command = [ffmpeg(), "-v", "error", "-nostdin", *before, "-i", str(path), "-map", "0:v:0", "-vf", f"fps={min(8, 12 / seconds):.4f},scale={wide}:{high}:in_color_matrix=bt709,format=rgba"]
    raw = subprocess.run([*command, "-frames:v", "12", "-f", "rawvideo", "-"], capture_output=True, timeout=600).stdout
    each = wide * high * 4
    return np.frombuffer(raw[: len(raw) // each * each], np.uint8).reshape(-1, high, wide, 4)


def _behind(pictures):
    """What their clear parts are to stand before to be seen, or None where nothing is clear: white, or black where the rest is light."""
    import numpy as np

    if not len(pictures) or pictures[..., 3].min() > 250:
        return None
    seen = pictures[..., 3] > 127
    light = float((pictures[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32))[seen].mean()) / 255 if seen.any() else 0
    return "black" if light > _LIGHT else "white"


# A picture that moves


def _moving(path, base):
    """A GIF, or a WebP or PNG with several pictures in it; None for one that has only one."""
    import numpy as np

    from clipen.media import stills

    frames, spent = [], 0
    with stills.moving(path) as image:
        if image is None:
            return None
        most = min(MOST_FRAMES, max(1, MOST_POINTS // (image.width * image.height)))
        wide, high = image.width // 2 * 2 or 2, image.height // 2 * 2 or 2
        lengths, small = [], []
        for n, (picture, long) in enumerate(stills.pictures(image)):
            if n >= most:
                break
            lengths.append(long)
            if n % 7 == 0 and len(small) < 40:
                small.append(np.asarray(picture.resize((max(1, min(160, wide)), max(1, round(high * min(160, wide) / wide))))))
        cut = n >= most
        rate = _rate(lengths)
        behind = _behind(np.stack(small))
        count = max(1, min(MOST_FRAMES, round(sum(lengths) / 1000 * rate)))
        solid, clear = base.with_suffix(".solid.mp4"), base.with_suffix(".clear.mov")
        from .footage import ffmpeg

        command = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{wide}x{high}", "-r", str(rate), "-i", "-", "-an"]
        if behind:
            chain = f"split[one][two];[one]{before_a_colour(behind)}{_TO_FILM}[solid]"
            parts = [solid.with_name(f".{base.name}.{uuid.uuid4().hex[:8]}{s}") for s in (".mp4", ".mov")]
            command += ["-filter_complex", chain, "-map", "[solid]", *_SOLID, str(parts[0]), "-map", "[two]", "-c:v", "png", "-pix_fmt", "rgba", str(parts[1])]
        else:
            parts = [solid.with_name(f".{base.name}.{uuid.uuid4().hex[:8]}.mp4")]
            command += ["-vf", _TO_FILM[1:], *_SOLID, str(parts[0])]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            # Each is there for as long as it says, at a pace that does not change.
            ends = np.cumsum(lengths) / 1000
            pictures, at, raw = stills.pictures(image), -1, None
            for k in range(count):
                while at < 0 or at + 1 < len(ends) and ends[at] <= (k + 0.01) / rate:
                    raw, at = next(pictures)[0].crop((0, 0, wide, high)).tobytes(), at + 1
                process.stdin.write(raw)
            _, wrong = process.communicate()
        except BrokenPipeError:
            wrong = process.stderr.read()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
        if process.returncode:
            for part in parts:
                part.unlink(missing_ok=True)
            raise RuntimeError(f"an animation could not be read: {wrong.decode(errors='replace')[-300:]}")
        for part, target in zip(parts, (solid, clear)):
            os.replace(part, target)
    return {"path": str(solid), "clear": str(clear) if behind else "", "decoder": "", "behind": behind or "", "cut": cut, "still": False}


def _rate(lengths):
    """So many pictures a second that each of them is met."""
    step = math.gcd(*(max(1, round(v)) for v in lengths))
    return min(FASTEST, Fraction(1000, step)) if step < 500 else Fraction(4)


# A drawing


def _drawing(path, base):
    """An SVG drawn once, by itself, as a picture in a page that reaches nothing: what it says is never part of a page."""
    from clipen.media import stills

    picture = stills.read(path, clear=True)
    target = base.with_suffix(".drawn.png")
    part = target.with_name(f".{base.name}.{uuid.uuid4().hex[:8]}.png")
    picture.save(part, compress_level=1)
    os.replace(part, target)
    one = stills.told(target)
    return {"path": str(target), "clear": str(target) if one.clear else "", "decoder": "", "behind": "", "cut": False, "still": True}


def drawn(source, size):
    """An SVG's own text as a picture (RGBA) of this size. A browser shows it as it shows any picture: no script of it runs and nothing it
    names is fetched."""
    import base64
    import tempfile
    from types import SimpleNamespace

    from PIL import Image

    from clipen.media.stills import _DRAWING, NotRead

    from . import drawing, paper

    if len(source) > _DRAWING:
        raise NotRead("its drawing is too large")
    page = f'<img alt="" style="position:absolute;inset:0;width:100%;height:100%;object-fit:contain" src="data:image/svg+xml;base64,{base64.b64encode(source).decode()}">'
    with tempfile.TemporaryDirectory(prefix="clipen-drawing-") as work:
        sheets = drawing.Sheets(work, SimpleNamespace(style="", script=""), {}, 30, 1.0)
        folder = sheets.add(paper.Layer("drawing", page, 0, 1, {}, 0), size, 1)
        try:
            sheets.draw({0: {0}})
        except drawing.NotDrawn as error:
            raise NotRead(f"its drawing could not be made: {error}") from error
        if sheets.trouble:
            raise NotRead("its drawing cannot be read")
        with Image.open(folder / "00000.png") as image:
            return image.convert("RGBA")


def _run(command, target):
    part = target.with_name(f".{target.stem}.{uuid.uuid4().hex[:8]}{target.suffix}")
    done = subprocess.run([*command, str(part)], capture_output=True, timeout=1800)
    if done.returncode:
        part.unlink(missing_ok=True)
        raise RuntimeError(done.stderr.decode(errors="replace")[-300:])
    os.replace(part, target)
