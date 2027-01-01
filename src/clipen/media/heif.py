"""The picture of a phone's .heic. FFmpeg puts the tiles of one together only since 8.1 and Pillow reads none, so where they are is read
from the file itself, and they are given to FFmpeg as the plain HEVC they are, which every build can read."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
from dataclasses import dataclass, field

from clipen.rendering import hdr

_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"mif1", b"msf1"}
_MATRICES = {1: "bt709", 5: "bt601", 6: "bt601", 9: "bt2020"}
_TRANSFERS = {16: hdr.PQ, 18: hdr.HLG}
_MOST_ABOUT = 64 << 20  # what is told of a picture in the file is never this long
_MOST_TILES = 4096
MOST_POINTS = 300_000_000  # a phone's largest pictures have 200 million


class NotRead(ValueError):
    """A file that is no picture this can read."""


def is_one(file) -> bool:
    file.seek(0)
    head = file.read(64)
    if head[4:8] != b"ftyp":
        return False
    size = min(len(head), int.from_bytes(head[:4], "big"))
    return bool({head[8:12], *(head[k : k + 4] for k in range(16, size, 4))} & _BRANDS)


@dataclass
class Picture:
    """What the file says of its first picture, before how it was held."""

    width: int
    height: int
    turns: list  # ("turn", quarter turns to the left) and ("mirror", "across" or "down"), in the order they are done
    across: int  # tiles beside each other
    tiles: list  # [(what says how to read it, [(from, how long) in the file or bytes])]
    tile: tuple  # the size of one
    icc: bytes | None = None
    colours: tuple | None = None  # (transfer, matrix, full range)
    exif: bytes | None = field(default=None, repr=False)

    @property
    def size(self):
        """As it is looked at."""
        turned = sum(by for what, by in self.turns if what == "turn") % 2
        return (self.height, self.width) if turned else (self.width, self.height)


def _boxes(data, at=0, end=None):
    end = len(data) if end is None else end
    while at + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, at)
        head = 8
        if size == 1:
            size, head = struct.unpack_from(">Q", data, at + 8)[0], 16
        size = size or end - at
        if size < head or at + size > end:
            raise NotRead("a part of the file is cut off")
        yield kind, data[at + head : at + size]
        at += size


class _Reads:
    def __init__(self, data):
        self.data, self.at = data, 0

    def __call__(self, size):
        if self.at + size > len(self.data):
            raise NotRead("a part of the file is cut off")
        self.at += size
        return int.from_bytes(self.data[self.at - size : self.at], "big")


def _about(file):
    """The part of the file that tells what is in it."""
    file.seek(0, os.SEEK_END)
    end, at = file.tell(), 0
    while at + 8 <= end:
        file.seek(at)
        head = file.read(16)
        size, long = int.from_bytes(head[:4], "big"), 8
        if size == 1:
            size, long = int.from_bytes(head[8:16], "big"), 16
        size = size or end - at
        if size < long:
            break
        if head[4:8] == b"meta":
            if size > _MOST_ABOUT:
                break
            file.seek(at + long + 4)
            return dict(_boxes(file.read(size - long - 4)))
        at += size
    raise NotRead("it does not say what is in it")


def _places(data):
    """{item: (whether it lies in what tells of the file, [(from, how long)])}"""
    read = _Reads(data)
    version = read(4) >> 24
    sizes = read(2)
    offset, length, base, index = sizes >> 12, sizes >> 8 & 15, sizes >> 4 & 15, sizes & 15 if version else 0
    found = {}
    for _ in range(read(2 if version < 2 else 4)):
        item = read(2 if version < 2 else 4)
        inside = read(2) & 15 if version else 0
        read(2)
        begins, rows = read(base), []
        for _ in range(read(2)):
            read(index)
            rows.append((begins + read(offset), read(length)))
        found[item] = (inside, rows)
    return found


def _kinds(data):
    read = _Reads(data)
    read(2 if not read(4) >> 24 else 4)
    found = {}
    for kind, one in _boxes(data, read.at):
        if kind == b"infe" and one[0] >= 2:
            told = _Reads(one)
            item = told(2 if told(4) >> 24 == 2 else 4)
            told(2)
            found[item] = told(4).to_bytes(4, "big")
    return found


def _made_of(data):
    """{(what for, item): the items it is made of or speaks of}"""
    wide = 4 if data[0] else 2
    found = {}
    for kind, one in _boxes(data, 4):
        read = _Reads(one)
        item = read(wide)
        found[kind, item] = [read(wide) for _ in range(read(2))]
    return found


def _properties(data):
    """{item: [(kind, what it says)] in the order they hold}"""
    parts = dict(_boxes(data))
    every = list(_boxes(parts[b"ipco"]))
    read = _Reads(parts[b"ipma"])
    told = read(4)
    found = {}
    for _ in range(read(4)):
        item = read(4 if told >> 24 else 2)
        rows = [read(2) & 0x7FFF if told & 1 else read(1) & 0x7F for _ in range(read(1))]
        found[item] = [every[n - 1] for n in rows if 0 < n <= len(every)]
    return found


def told(file) -> Picture:
    """What the file says of its picture. Nothing of the picture itself is read."""
    try:
        about = _about(file)
        first = _Reads(about[b"pitm"])
        item = first(4 if first(4) >> 24 else 2)
        kinds, places, properties = _kinds(about[b"iinf"]), _places(about[b"iloc"]), _properties(about[b"iprp"])
        made = _made_of(about[b"iref"]) if b"iref" in about else {}
        own = properties[item]
        size = lambda rows: struct.unpack(">II", dict(rows)[b"ispe"][4:12])

        def where(one):
            inside, rows = places[one]
            if inside > 1:
                raise NotRead("its parts lie where they cannot be found")
            return [about[b"idat"][a : a + n] for a, n in rows] if inside else rows

        wide, high = size(own)
        if kinds[item] == b"grid":
            grid = _Reads(_joined(file, where(item)))
            flags = grid(2) & 1
            down, across = grid(1) + 1, grid(1) + 1
            wide, high = grid(4 if flags else 2), grid(4 if flags else 2)
            tiles = made[b"dimg", item]
            if len(tiles) != down * across or len(tiles) > _MOST_TILES:
                raise NotRead("some of its tiles are missing")
        else:
            across, tiles = 1, [item]
        if any(kinds[one] not in (b"hvc1", b"hev1") for one in tiles):
            raise NotRead("its picture is kept in a way that cannot be read")
        tile = size(properties[tiles[0]])
        if not 0 < wide * high <= MOST_POINTS or not 0 < tile[0] * tile[1] * len(tiles) <= 2 * MOST_POINTS:
            raise NotRead("it is larger than any picture that can be shown")
        picture = Picture(wide, high, [], across, [(dict(properties[one])[b"hvcC"], where(one)) for one in tiles], tile)
        for kind, says in own:
            if kind == b"irot":
                picture.turns.append(("turn", says[0] & 3))
            elif kind == b"imir":
                picture.turns.append(("mirror", "across" if says[0] & 1 else "down"))
        for kind, says in [*own, *properties[tiles[0]]]:
            if kind == b"colr" and says[:4] in (b"prof", b"rICC"):
                picture.icc = picture.icc or says[4:]
            elif kind == b"colr" and says[:4] == b"nclx" and picture.colours is None:
                _, transfer, matrix, full = struct.unpack_from(">HHHB", says, 4)
                picture.colours = (_TRANSFERS.get(transfer), _MATRICES.get(matrix), bool(full & 128))
        for (what, one), of in made.items():
            if what == b"cdsc" and item in of and kinds.get(one) == b"Exif":
                raw = _joined(file, where(one), 1 << 20)
                picture.exif = raw[4 + int.from_bytes(raw[:4], "big") :]
        return picture
    except NotRead:
        raise
    except (KeyError, IndexError, ValueError, struct.error) as error:
        raise NotRead(f"it cannot be read: {error!r}") from error


def _joined(file, rows, most=256 << 20):
    found, left = [], most
    for one in rows:
        if isinstance(one, tuple):
            file.seek(one[0])
            if one[1] > left:
                raise NotRead("a part of it is far too long")
            one = file.read(one[1])
        left -= len(one)
        found.append(one)
    return b"".join(found)


def _stream(how, data):
    """One tile as plain HEVC: what says how to read it and then its picture, each part with the mark it begins with."""
    parts, read = [], _Reads(how)
    read.at = 21
    wide = (read(1) & 3) + 1
    for _ in range(read(1)):
        read(1)
        for _ in range(read(2)):
            size = read(2)
            parts.append(how[read.at : read.at + size])
            read(size)
    read = _Reads(data)
    while read.at + wide < len(data):
        size = read(wide)
        parts.append(data[read.at : read.at + size])
        read(size)
    return b"".join(b"\0\0\0\1" + part for part in parts)


def picture(file):
    """(the picture as it was filmed, as Pillow has it; what the file says of it). How it was held is not seen to yet."""
    from PIL import Image

    one = told(file)
    transfer, matrix, full = one.colours or (None, None, False)
    seen = f"in_color_matrix={matrix}:in_range={'full' if full else 'limited'}:" if matrix else ""
    wide, high = one.tile
    if transfer:
        filters = f"null{hdr.to_sdr(transfer, full_range=full)},scale=in_color_matrix=bt709:in_range=limited:flags=accurate_rnd+full_chroma_int+bicubic"
    else:
        filters = f"scale={seen}flags=accurate_rnd+full_chroma_int+bicubic"
    program = os.environ.get("CLIPEN_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
    command = [
        program,
        "-v",
        "error",
        "-nostdin",
        "-f",
        "hevc",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        f"{filters},format=rgb24",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-",
    ]
    streams = b"".join(_stream(how, _joined(file, rows)) for how, rows in one.tiles)
    done = subprocess.run(command, input=streams, capture_output=True, timeout=120)
    each = wide * high * 3
    if len(done.stdout) != each * len(one.tiles):
        raise NotRead(f"its picture could not be read: {done.stderr.decode(errors='replace')[-200:]}")
    whole, pixels = Image.new("RGB", (one.width, one.height)), memoryview(done.stdout)
    for n in range(len(one.tiles)):
        whole.paste(
            Image.frombuffer("RGB", one.tile, pixels[n * each : (n + 1) * each], "raw", "RGB", 0, 1),
            (n % one.across * wide, n // one.across * high),
        )
    return whole, one


def taken(exif: bytes):
    from PIL import Image

    found = Image.Exif()
    found.load(exif if exif.startswith(b"Exif") else b"Exif\0\0" + exif)
    return found


__all__ = ["NotRead", "Picture", "is_one", "picture", "taken", "told"]
