"""A picture that stands still, whatever it is kept as: what it is, and itself, upright and in ordinary colours. Its file is only read."""

from __future__ import annotations

import io
import re
from contextlib import contextmanager
from dataclasses import dataclass

from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

from . import heif
from .heif import NotRead

# A phone's largest pictures have 200 million points, which is more than Pillow opens unasked.
Image.MAX_IMAGE_PIXELS = heif.MOST_POINTS
# What a file is called says nothing of what is in it: only these are opened, and none that starts another program.
Image.init()
_KINDS = ("JPEG", "PNG", "WEBP", "TIFF", "BMP", "GIF")
_ORIENTATION, _EXIF, _WHEN, _ZONE, _CHANGED = 0x0112, 0x8769, 0x9003, 0x9011, 0x0132
_LIGHT = 0.6


@dataclass(frozen=True)
class Still:
    width: int
    height: int
    kind: str
    taken: str = ""  # when, as a clip says when it was filmed
    clear: bool = False  # parts of it can be seen through
    moves: bool = False  # there are several pictures in it, one after another


def told(file) -> Still:
    """What a picture is, from the head of its file. file: opened for reading, or its path."""
    if not hasattr(file, "read"):
        with open(file, "rb") as opened:
            return told(opened)
    if heif.is_one(file):
        one = heif.told(file)
        return Still(*one.size, "hevc", _taken(heif.taken(one.exif)) if one.exif else "")
    if (size := drawing(file)) is not None:
        return Still(*size, "svg", clear=True)
    with _opened(file) as image:
        exif = image.getexif()
        size = image.size[::-1] if exif.get(_ORIENTATION) in (5, 6, 7, 8) else image.size
        return Still(*size, (image.format or "image").lower(), _taken(exif), _clear(image), bool(getattr(image, "is_animated", False)))


def read(path, width=None, clear=False):
    """The picture as it is looked at (RGB), no wider than asked for where it is given. clear: with its clear parts as they are (RGBA)."""
    with open(path, "rb") as file:
        if (size := drawing(file)) is not None:
            from clipen.onefilm.cutouts import drawn

            file.seek(0)
            return _plain(_smaller(drawn(file.read(_DRAWING + 1), size), width), None, clear)
        if heif.is_one(file):
            image, one = heif.picture(file)
            for what, by in one.turns:
                if what == "turn" and by:
                    image = image.transpose(
                        (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270)[by - 1]
                    )
                elif what == "mirror":
                    image = image.transpose(
                        Image.Transpose.FLIP_LEFT_RIGHT if by == "across" else Image.Transpose.FLIP_TOP_BOTTOM
                    )
            return _plain(_smaller(image, width), one.icc, clear)
        with _opened(file) as image:
            icc = image.info.get("icc_profile")
            if width and image.format in ("JPEG", "MPO") and image.mode in ("RGB", "L"):
                image.draft(
                    image.mode, (width, width) if image.getexif().get(_ORIENTATION) in (5, 6, 7, 8) else (width, 1)
                )
            try:
                upright = ImageOps.exif_transpose(image)
            except (OSError, SyntaxError, ValueError) as error:
                raise NotRead(f"its picture could not be read: {error}") from error
            return _plain(_smaller(_eight(upright), width), icc, clear)


def _clear(image):
    """Whether anything of a picture can be seen through: many are kept so that parts could be, and none is."""
    if not image.has_transparency_data:
        return False
    try:
        return image.convert("RGBA").getchannel("A").getextrema()[0] < 250
    except (OSError, SyntaxError, ValueError):
        return False


_DRAWING = 8_000_000
_SVG = re.compile(r"<svg\b((?:\"[^\"]*\"|'[^']*'|[^>\"'])*)>", re.I)
_SIDE = 2000  # how long the longer side of a drawing is made


def drawing(file):
    """The size an SVG is drawn in, or None for anything else. Nothing of it is followed or run here."""
    file.seek(0)
    head = file.read(65536)
    if b"<svg" not in head.lower() or head[:1] not in b"<\xef \n\r\t":
        return None
    found = _SVG.search(re.sub(r"<!--.*?-->", "", head.decode("utf-8", "replace"), flags=re.S))
    if found is None:
        raise NotRead("its drawing cannot be read")
    said = {k.lower(): v for k, _, v in re.findall(r"([\w:-]+)\s*=\s*(['\"])(.*?)\2", found[1], re.S)}
    box = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", said.get("viewbox", ""), re.I)]
    size = [float(m[1]) if (m := re.match(r"\s*(\d+(?:\.\d+)?)\s*(?:px|pt|mm|cm|in)?\s*$", said.get(k, ""))) else 0 for k in ("width", "height")]
    if not all(size):
        size = box[2:4] if len(box) == 4 and min(box[2:4]) > 0 else [300, 150]
    if min(size) <= 0 or max(size) / min(size) > 50:
        raise NotRead("its drawing has no size that can be shown")
    return tuple(max(2, round(v * _SIDE / max(size))) for v in size)


@contextmanager
def moving(path):
    """A picture file with several pictures in it, opened, or None where it has only one."""
    with open(path, "rb") as file:
        if heif.is_one(file) or drawing(file) is not None:
            yield None
            return
        with _opened(file) as image:
            yield image if getattr(image, "is_animated", False) else None


def pictures(image):
    """(each picture of it as RGBA, how many thousandths of a second it is there), from the first. One that says next to nothing is
    there a tenth of a second, as browsers have it."""
    n = 0
    while True:
        try:
            image.seek(n)
            one = image.convert("RGBA")
        except EOFError:
            return
        except (OSError, SyntaxError, ValueError):
            if n:
                return  # It breaks off here: what came before is there.
            raise
        long = image.info.get("duration") or 0
        yield one, long if long > 10 else 100
        n += 1


def _opened(file):
    file.seek(0)
    try:
        return Image.open(file, formats=_KINDS)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise NotRead(f"it is no picture that can be read: {error}") from error


def _eight(image):
    """With 256 steps a colour, and its clear parts told as such."""
    if image.mode.startswith("I") or image.mode == "F":
        import numpy as np

        deep = np.asarray(image, dtype=np.float32)
        most = 1.0 if image.mode == "F" and deep.max(initial=0) <= 1 else 65535.0
        return Image.fromarray((deep.clip(0, most) / most * 255 + 0.5).astype(np.uint8))
    if image.has_transparency_data:
        return image.convert("RGBA")
    return image if image.mode in ("RGB", "L", "CMYK", "LAB") else image.convert("RGB")


def _smaller(image, width):
    if not width or width >= image.width:
        return image
    return image.resize(
        (width, max(1, round(image.height * width / image.width))), Image.Resampling.LANCZOS, reducing_gap=3.0
    )


def _plain(image, icc, see_through=False):
    """In the colours of an ordinary screen. What is clear in it stands before white, or before black where the rest of it is light, unless
    it is wanted as it is."""
    clear = image.getchannel("A") if image.mode == "RGBA" else None
    if clear is not None:
        image = image.convert("RGB")
    if icc:
        try:
            image = ImageCms.profileToProfile(
                image,
                ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                _screen(),
                outputMode="RGB",
                renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                flags=ImageCms.Flags.BLACKPOINTCOMPENSATION,
            )
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # What it says of its colours cannot be read: they are taken as they stand.
    image = image.convert("RGB")
    if see_through:
        image.putalpha(clear if clear is not None else 255)
        return image
    if clear is None or clear.getextrema()[0] == 255:
        return image
    behind = Image.new("RGB", image.size, _behind(image, clear))
    behind.paste(image, mask=clear)
    return behind


def _behind(image, clear):
    """What a picture's clear parts stand before so that the rest is seen: white, or black where the rest is light."""
    from PIL import ImageStat

    seen = clear.point(lambda v: 255 if v > 127 else 0)
    light = ImageStat.Stat(image.convert("L"), seen).mean[0] / 255 if seen.getextrema()[1] else 0
    return "black" if light > _LIGHT else "white"


def card(image, width):
    """A picture with clear parts (RGBA) in the middle of a small lying one that is all of one colour; as it is where nothing is clear."""
    clear = image.getchannel("A")
    if clear.getextrema()[0] > 250:
        return image.convert("RGB")
    plain, high = image.convert("RGB"), round(width * 9 / 16)
    by = min(width * 0.84 / image.width, high * 0.84 / image.height)
    size = max(1, round(image.width * by)), max(1, round(image.height * by))
    out = Image.new("RGB", (width, high), _behind(plain, clear))
    small = image.resize(size, Image.Resampling.LANCZOS)
    out.paste(small, ((width - size[0]) // 2, (high - size[1]) // 2), small)
    return out


def _screen():
    return ImageCms.createProfile("sRGB")


def _taken(exif):
    try:
        own = exif.get_ifd(_EXIF)
        when, zone = str(own.get(_WHEN) or exif.get(_CHANGED) or ""), str(own.get(_ZONE) or "")
    except Exception:  # noqa: BLE001 - a picture is one all the same when what stands beside it is broken
        return ""
    found = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d:\d\d:\d\d)", when)
    zone = re.match(r"[+-]\d\d:\d\d", zone.strip("\0 "))
    return f"{found[1]}-{found[2]}-{found[3]}T{found[4]}{zone[0] if zone else ''}" if found else ""
