"""The user's global library of imported skill packages.

Layout under the Clipen data root::

    skills/<skill_id>/<content-hash-16>/...   immutable imported copy
    skills/<skill_id>/current.json            the version offered for new work
    skills/<skill_id>/card/                   the picture and the title a person sees of it (card.py)
    skills/.trash/<uuid>/                     removed skills, never followed

Importing validates the source, copies only accepted files into staging,
validates the copy again and publishes it atomically. Production sessions
freeze the package content, so removing or replacing a skill never changes
existing work.
"""

from __future__ import annotations

import errno
import json
import os
import shutil
import tempfile
import threading
import uuid
from dataclasses import replace
from pathlib import Path

from clipen import errorlog
from clipen.projects import ProjectError

from .card import MOST_BROUGHT, PICTURE, SAID, Card, drawn_anew, title_of
from .one_file import file_name, packed, unpack
from .package import MAX_NAME, SKILL_ID, SkillPackage, _read_regular, invalid, load_package, under

_POINTER = "current.json"
_STAGING = ".staging"
_TRASH = ".trash"


class SkillLibrary:
    def __init__(self, root: Path, design: dict[str, object], reserved: frozenset[str]) -> None:
        self.root = Path(root)
        self.design = design
        self.reserved = reserved
        self._lock = threading.Lock()

    def _ensure_root(self) -> Path:
        if self.root.is_symlink():
            raise ProjectError("storage_unsafe", "樣板庫路徑不安全。", status_code=409)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        return self.root.resolve(strict=True)

    def _skill_dir(self, skill_id: str) -> Path:
        if not isinstance(skill_id, str) or not SKILL_ID.fullmatch(skill_id):
            raise ProjectError("skill_not_found", "找不到這個剪輯樣板。", status_code=404)
        return self._ensure_root() / skill_id

    def _current(self, skill_id: str) -> Path | None:
        directory = self._skill_dir(skill_id)
        pointer = directory / _POINTER
        if directory.is_symlink() or pointer.is_symlink() or not pointer.is_file():
            return None
        try:
            version_dir = json.loads(pointer.read_text(encoding="utf-8"))["version_dir"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        candidate = directory / str(version_dir)
        if "/" in str(version_dir) or candidate.is_symlink() or not candidate.is_dir():
            return None
        return candidate

    def has(self, skill_id: str) -> bool:
        return self._current(skill_id) is not None

    def load(self, skill_id: str) -> SkillPackage:
        version = self._current(skill_id)
        if version is None:
            raise ProjectError("skill_not_found", "找不到這個剪輯樣板。", status_code=404)
        package = load_package(version, self.design, self.reserved)
        if package.skill_id != skill_id or not version.name == package.content_hash[:16]:
            raise ProjectError(
                "skill_package_changed", "樣板庫裡的這個樣板 內容已被修改，請重新匯入。", status_code=409
            )
        return package

    def list(self) -> list[dict[str, object]]:
        """Every importable skill, reporting damaged ones instead of hiding them."""
        root = self._ensure_root()
        entries = []
        for directory in sorted(root.iterdir()):
            if directory.name.startswith(".") or directory.is_symlink() or not directory.is_dir():
                continue
            if not SKILL_ID.fullmatch(directory.name) or self._current(directory.name) is None:
                continue
            try:
                entries.append({"state": "ready", **self.load(directory.name).summary()})
            except ProjectError as error:
                entries.append({"state": "invalid", "skill_id": directory.name, "error": error.message})
        return entries

    def import_folder(
        self, source: Path, pictures: Card | None = None, title: str | None = None, picture: str | None = None
    ) -> SkillPackage:
        """What Clipen wrote itself: the template that has its id is replaced by it. pictures: those it may be shown with, by the
        title and the picture given; without them it is shown as it was before."""
        package = self._put(load_package(source, self.design, self.reserved))
        if pictures is not None:
            self._shown(package, lambda card: card.take(pictures, title, picture))
        return package

    def take_in(self, source: Path) -> tuple[SkillPackage, bool]:
        """A template from a folder the person picked, which anybody may have written: (it, whether it was there already).

        Only its text comes in, and the picture and the title that lie beside it. It never takes the place of another: it goes by an
        id made of what it holds, so the same one is there once however often it is picked and whatever it is called here, and a
        name that is taken gets a number."""
        try:
            package = load_package(source, self.design, self.reserved, pictures=False)
            if package.binding.get("kind") == "editing":
                raise invalid("這是剪輯 Skill，不是樣板，這裡還不能匯入。", "skill_not_a_template")
            title, picture, bad = _beside(source)
            package = replace(package, ignored=(*package.ignored, *bad))
            own = package.style_hash[:8]
            own = (
                package.skill_id
                if package.skill_id.endswith(f"-{own}")
                else f"{package.skill_id[:55].rstrip('-')}-{own}"
            )
            names = set()
            for entry in self.list():
                if entry["state"] != "ready":
                    continue
                there = self.load(entry["skill_id"])
                if there.style_hash == package.style_hash:
                    if picture and not self.card(there.skill_id).there:
                        self._shown(there, lambda card: card.write(picture=card.add(picture)[0]))
                    return replace(there, ignored=package.ignored), True
                names.add(self.title(there))
            wanted = title or package.name
            name, number = wanted, 2
            while name in names:
                name, number = f"{wanted[: MAX_NAME - 6].rstrip()} {number}", number + 1
            brought = self._put(under(package, own))
            called = name if name != package.name else None
            # A damaged one that is made good keeps what the person made of it.
            if (called or picture) and not self.card(own).there:
                self._shown(
                    brought, lambda card: card.write(title=called, picture=card.add(picture)[0] if picture else None)
                )
            return replace(brought, ignored=package.ignored), False
        except OSError as error:
            errorlog.note("a template could not be brought in", error)
            if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", None)):
                raise invalid("磁碟空間不夠，清出一點再試一次。", "disk_full") from None
            raise invalid("讀不到這個樣板，請確認它還在、可以打開，再試一次。", "skill_folder_unreadable") from None

    def take_in_file(self, data: bytes) -> tuple[SkillPackage, bool]:
        """The same for one that was handed on as a file (one_file.py)."""
        with tempfile.TemporaryDirectory(prefix="clipen-template-") as scratch:
            folder = Path(scratch) / "template"
            folder.mkdir()
            try:
                left = unpack(data, folder)
            except OSError as error:
                errorlog.note("a template file could not be unpacked", error)
                raise invalid("磁碟空間不夠，清出一點再試一次。", "disk_full") from None
            package, there = self.take_in(folder)
            return replace(package, ignored=(*package.ignored, *("",) * left)), there

    # What a person sees of one

    def card(self, skill_id: str) -> Card:
        return Card(self._skill_dir(skill_id))

    def title(self, package: SkillPackage) -> str:
        return self.card(package.skill_id).read()["title"] or package.name

    def show(self, skill_id: str, title: object, picture: str | None) -> dict:
        """Another title, another picture or none, for one that is there; the style stays what it is."""
        package, title = self.load(skill_id), title_of(title)
        with self._lock:
            return self.card(skill_id).write(title=title if title != package.name else None, picture=picture)

    def handed_on(self, skill_id: str, title: object, picture: str | None) -> tuple[str, bytes]:
        """(the name of the file, what is in it)"""
        package, title = self.load(skill_id), title_of(title)
        shown = self.card(skill_id).path(picture).read_bytes() if picture is not None else None
        texts = {name: data for name, data in package.files().items() if name in package.resources}
        return file_name(title), packed(texts, title, shown)

    def _shown(self, package: SkillPackage, does) -> None:
        """The template is there with or without what it is shown by."""
        try:
            with self._lock:
                does(self.card(package.skill_id))
        except OSError as error:
            errorlog.note("the picture of a template", error)

    def _put(self, package: SkillPackage) -> SkillPackage:
        with self._lock:
            root = self._ensure_root()
            staging = root / _STAGING / uuid.uuid4().hex
            staging.mkdir(mode=0o700, parents=True)
            try:
                for relative, data in package.files().items():
                    target = staging / relative
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    descriptor = os.open(
                        target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
                    )
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(data)
                # Re-validate what was written; the source may change during the copy.
                copied = load_package(staging, self.design, self.reserved)
                if copied.content_hash != package.content_hash or copied.skill_id != package.skill_id:
                    raise ProjectError(
                        "skill_package_changed", "匯入期間 樣板內容有變動，請重新匯入。", status_code=409
                    )
                directory = self._skill_dir(package.skill_id)
                directory.mkdir(mode=0o700, exist_ok=True)
                version_dir = directory / package.content_hash[:16]
                if version_dir.exists() and not self._whole(version_dir, package):
                    # The copy that is there was damaged: this one takes its place.
                    trash = root / _TRASH
                    trash.mkdir(mode=0o700, exist_ok=True)
                    os.replace(version_dir, trash / f"{package.skill_id}-{uuid.uuid4().hex}")
                if not version_dir.exists():
                    os.replace(staging, version_dir)
                pointer = directory / f".{_POINTER}.{uuid.uuid4().hex}"
                pointer.write_text(
                    json.dumps({"version_dir": version_dir.name, "version": package.version}, ensure_ascii=False),
                    encoding="utf-8",
                )
                os.replace(pointer, directory / _POINTER)
            finally:
                if staging.exists():
                    shutil.rmtree(staging)
        # The copy holds only accepted files; report what the source had skipped.
        return replace(copied, ignored=package.ignored)

    def _whole(self, folder: Path, package: SkillPackage) -> bool:
        try:
            return load_package(folder, self.design, self.reserved).content_hash == package.content_hash
        except (ProjectError, OSError):
            return False

    def remove(self, skill_id: str) -> None:
        """Hide a skill from new work; frozen sessions keep their own copy."""
        with self._lock:
            directory = self._skill_dir(skill_id)
            if directory.is_symlink() or not directory.is_dir():
                raise ProjectError("skill_not_found", "找不到這個剪輯樣板。", status_code=404)
            trash = self._ensure_root() / _TRASH
            trash.mkdir(mode=0o700, exist_ok=True)
            # Only managed paths under the library root are ever moved.
            os.replace(directory, trash / f"{skill_id}-{uuid.uuid4().hex}")


def _beside(source: Path) -> tuple[str | None, bytes | None, tuple[str, ...]]:
    """(the title that came with a template, its picture drawn anew, what of the two could not be read)"""
    title, picture, bad = None, None, []
    for name, most in ((SAID, 4096), (PICTURE, MOST_BROUGHT)):
        if not (source / name).is_file():
            continue
        try:
            data = _read_regular(source / name, most, name)
            if name == PICTURE:
                picture = drawn_anew(data)
            else:
                title = title_of(json.loads(data)["title"])
        except (ProjectError, ValueError, KeyError, TypeError, RecursionError):
            bad.append(name)
    return title, picture, tuple(bad)
