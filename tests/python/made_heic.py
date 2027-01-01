"""A .heic as a phone writes it, made here: tiles of HEVC on a grid, how it was held, its colours and when it was taken."""

import re
import struct
import subprocess


def _box(kind, *parts, full=None):
    data = (struct.pack(">I", full) if full is not None else b"") + b"".join(parts)
    return struct.pack(">I4s", 8 + len(data), kind) + data


def _tile(pixels, size):
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size}x{size}", "-i", "-", "-vf", "scale=out_color_matrix=bt601:out_range=full,format=yuv420p"]
        + ["-c:v", "libx265", "-x265-params", "log-level=none:keyint=1:range=full:colormatrix=smpte170m:crf=8", "-frames:v", "1", "-f", "hevc", "-"],
        input=pixels, capture_output=True, check=True,
    )  # fmt: skip
    parts = [p.rstrip(b"\0") for p in re.split(b"\0\0\1", done.stdout) if p.rstrip(b"\0")]
    kind = lambda p: p[0] >> 1 & 63
    heads = [p for p in parts if kind(p) in (32, 33, 34)]
    how = b"\1" + bytes(20) + b"\3" + bytes([len(heads)]) + b"".join(bytes([128 | kind(p)]) + struct.pack(">HH", 1, len(p)) + p for p in heads)
    return how, b"".join(struct.pack(">I", len(p)) + p for p in parts if kind(p) < 32)


def make(path, image, *, turn=0, icc=None, exif=None, tile=256):
    """image: as it lies in the file (RGB, Pillow). turn: quarter turns to the left that put it upright."""
    from PIL import Image

    across, down = -(-image.width // tile), -(-image.height // tile)
    whole = Image.new("RGB", (across * tile, down * tile))
    whole.paste(image)
    tiles = [_tile(whole.crop((x * tile, y * tile, (x + 1) * tile, (y + 1) * tile)).tobytes(), tile) for y in range(down) for x in range(across)]
    grid, count = struct.pack(">BBBBHH", 0, 0, down - 1, across - 1, image.width, image.height), len(tiles)
    infe = lambda n, kind: _box(b"infe", struct.pack(">HH4s", n, 0, kind), b"\0", full=2 << 24)
    items = [infe(n + 1, b"hvc1") for n in range(count)] + [infe(count + 1, b"grid")] + ([infe(count + 2, b"Exif")] if exif else [])
    ispe = lambda w, h: _box(b"ispe", struct.pack(">II", w, h), full=0)
    # One says how all the tiles are read where they are alike, as phones have it.
    hows = list(dict.fromkeys(how for how, _ in tiles))
    parts = [ispe(tile, tile), ispe(image.width, image.height), _box(b"irot", bytes([turn])), *(_box(b"hvcC", how) for how in hows)]
    if icc:
        parts.append(_box(b"colr", b"prof", icc))
    says = [struct.pack(">HB", n + 1, 2 + bool(icc)) + bytes([1, 128 | 4 + hows.index(how)]) + (bytes([len(parts)]) if icc else b"") for n, (how, _) in enumerate(tiles)]
    says.append(struct.pack(">HBBB", count + 1, 2, 2, 128 | 3))
    refs = [_box(b"dimg", struct.pack(f">HH{count}H", count + 1, count, *range(1, count + 1)))]
    if exif:
        refs.append(_box(b"cdsc", struct.pack(">HHH", count + 2, 1, count + 1)))
    kept = [data for _, data in tiles] + ([struct.pack(">I", 0) + exif] if exif else [])

    def about(begins):
        rows, at = [], begins
        for n, data in enumerate(kept):
            rows.append(struct.pack(">HHHHII", n + 1 if n < count else count + 2, 0, 0, 1, at, len(data)))
            at += len(data)
        rows.append(struct.pack(">HHHHII", count + 1, 1, 0, 1, 0, len(grid)))
        return _box(
            b"meta",
            _box(b"hdlr", bytes(4), b"pict", bytes(13), full=0),
            _box(b"pitm", struct.pack(">H", count + 1), full=0),
            _box(b"iinf", struct.pack(">H", len(items)), *items, full=0),
            _box(b"iref", *refs, full=0),
            _box(b"iprp", _box(b"ipco", *parts), _box(b"ipma", struct.pack(">I", len(says)), *says, full=0)),
            _box(b"idat", grid),
            _box(b"iloc", b"\x44\0", struct.pack(">H", len(rows)), *rows, full=1 << 24),
            full=0,
        )

    head = _box(b"ftyp", b"heic", bytes(4), b"mif1heic")
    begins = len(head) + len(about(0)) + 8
    path.write_bytes(head + about(begins) + _box(b"mdat", *kept))
    return path
