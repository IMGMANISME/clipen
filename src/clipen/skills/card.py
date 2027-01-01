"""What a person sees of one of their templates where they choose one: a picture of the film it came from, and a title.

It lies beside the template and is no part of it: an AI that cuts by the template is given neither, and another title or no picture
leaves the style what it is. Whatever comes in as a picture is drawn anew, small, with nothing of its file but the points."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import uuid
from pathlib import Path

from clipen.projects import ProjectError

from .package import MAX_NAME, invalid, shown

# As they lie in a template's folder and in the file it is handed on as.
PICTURE, SAID = "picture.jpg", "card.json"
FOLDER = "card"
WIDEST, MOST_KEPT = 960, 12
# What may be handed in: a photo from a phone, or the picture in somebody's file, which was made small before it was put there.
MOST_BYTES, MOST_BROUGHT, MOST_POINTS = 40 * 1024 * 1024, 2 * 1024 * 1024, 4_000_000
_NAME = re.compile(r"[0-9a-f]{16}\.jpg")


def drawn_anew(data: bytes) -> bytes:
    """The picture out of somebody's template file. Only a JPEG no larger than Clipen writes itself is opened at all."""
    from PIL import Image

    try:
        if len(data) > MOST_BROUGHT:
            raise ValueError("it is too large")
        with Image.open(io.BytesIO(data), formats=("JPEG",)) as image:
            if image.width * image.height > MOST_POINTS or min(image.size) < 16:
                raise ValueError("it has an odd size")
            return _written(image.convert("RGB"))
    except Exception as error:  # noqa: BLE001 - whatever is wrong with it, it is no picture that comes in
        raise invalid("這張圖讀不出來，請換一張。", "picture_unreadable") from error


def taken_from(path: Path) -> bytes:
    """A photo or a picture the person picks on their own computer, however it is kept."""
    from clipen.media import stills

    try:
        with path.open("rb") as file:
            if path.stat().st_size > MOST_BYTES or stills.drawing(file) is not None:
                raise ValueError("it is too large, or a drawing")
        if min(stills.told(path).width, stills.told(path).height) < 16:
            raise ValueError("it has an odd size")
        return _written(stills.read(path, 2 * WIDEST))
    except Exception as error:  # noqa: BLE001
        raise invalid("這張圖讀不出來，請換一張。", "picture_unreadable") from error


def _written(image) -> bytes:
    from PIL import Image

    image.thumbnail((WIDEST, WIDEST), Image.Resampling.LANCZOS)
    # Nothing goes along that came with it: where it was taken, with what, or what somebody wrote into it.
    bare = Image.frombytes("RGB", image.size, image.tobytes())
    bare.save(out := io.BytesIO(), "JPEG", quality=84)
    return out.getvalue()


def title_of(value: object) -> str:
    title = " ".join(shown(value, 2000).split()) if isinstance(value, str) else ""
    if not 1 <= len(title) <= MAX_NAME:
        raise invalid(f"標題要有字，最多 {MAX_NAME} 個字。", "title_invalid")
    return title


class Card:
    """title: what it is called where that is not the name the template has of itself. picture: the one that is shown, or None.
    pictures: those there are to choose from, in their order."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder) / FOLDER

    def _read(self) -> dict | None:
        try:
            said = json.loads((self.folder / SAID).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return said if isinstance(said, dict) else None

    @property
    def there(self) -> bool:
        return self._read() is not None

    def read(self) -> dict:
        said = self._read() or {}
        pictures = [
            n
            for n in said.get("pictures") or ()
            if isinstance(n, str) and _NAME.fullmatch(n) and (self.folder / n).is_file()
        ]
        title, picture = said.get("title"), said.get("picture")
        return {
            "title": title if isinstance(title, str) and title else None,
            "picture": picture if picture in pictures else None,
            "pictures": pictures,
        }

    def path(self, name: str) -> Path:
        if name not in self.read()["pictures"]:
            raise ProjectError("picture_not_found", "找不到這張圖。", status_code=404)
        return self.folder / name

    def write(self, **said) -> dict:
        """What is given takes the place of what was there; a picture nobody can choose any more is thrown away."""
        now = {**self.read(), **said}
        if now["picture"] is not None and now["picture"] not in now["pictures"]:
            raise ProjectError("picture_not_found", "找不到這張圖。", status_code=404)
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        staging = self.folder / f".{SAID}.{uuid.uuid4().hex}"
        staging.write_text(json.dumps(now, ensure_ascii=False), encoding="utf-8")
        os.replace(staging, self.folder / SAID)
        for old in self.folder.glob("*.jpg"):
            if old.name not in now["pictures"]:
                try:
                    old.unlink()
                except OSError:
                    pass  # A page still shows it, on Windows; the next one written clears it.
        return now

    def add(self, *pictures: bytes) -> list[str]:
        """Puts them with those there are to choose from; their names."""
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        names = []
        for data in pictures:
            names.append(name := hashlib.sha256(data).hexdigest()[:16] + ".jpg")
            if not (target := self.folder / name).is_file():
                staging = self.folder / f".{uuid.uuid4().hex}"
                staging.write_bytes(data)
                os.replace(staging, target)
        now = self.read()
        both = [*now["pictures"], *dict.fromkeys(n for n in names if n not in now["pictures"])]
        while len(both) > MOST_KEPT:
            both.remove(next(n for n in both if n != now["picture"] and n not in names))
        self.write(pictures=both)
        return names

    def looks_like(self, data: bytes, within=1.5) -> list[str]:
        """Those of its pictures in which a person would see the same as in this; a larger within, about the same."""
        from PIL import Image, ImageChops, ImageStat

        small = lambda file: Image.open(file).convert("RGB").resize((64, 64))
        given = small(io.BytesIO(data))
        apart = lambda name: max(ImageStat.Stat(ImageChops.difference(given, small(self.folder / name))).mean)
        return [name for name in self.read()["pictures"] if apart(name) < within]

    def take(self, other: Card, title: str | None, picture: str | None) -> None:
        """All the pictures of another, one of them shown."""
        theirs = other.read()["pictures"]
        if picture is not None:
            other.path(picture)
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in theirs:
            shutil.copyfile(other.folder / name, self.folder / name)
        self.write(title=title, picture=picture, pictures=theirs)
