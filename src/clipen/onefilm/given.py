"""What somebody else's drawing may have of a film (outside.py): the frames of its clips, its sheets, and Clipen's typefaces.

Everything is found from folders that were opened before anybody else had a say, name by name and through no link. This runs in the
program that draws, which starts anew for every job: it needs nothing but Python itself."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

PAGE, CARRIED = Path(__file__).with_name("page"), str(Path(__file__).parents[1] / "rendering" / "fonts")
_KEY, _FRAME, _SHEET = re.compile(r"[0-9a-f]{24}"), re.compile(r"\d{5,}\.jpg"), re.compile(r"(?:plain-)?\d{5,}\.png|part-\d{5,}-\d+\.png")
_FACE = re.compile(r"[^/\\]+\.(?:ttf|otf|woff2)", re.I)
_LARGEST = 64 * 1024 * 1024
HERE = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


def _folder(root, parts):
    """The folder these names lead to from an open one, itself open; no name on the way may be a link."""
    at = os.dup(root)
    for name in parts:
        try:
            deeper = os.open(name, HERE, dir_fd=at)
        finally:
            os.close(at)
        at = deeper
    return at


def _read(root, parts, alone=True):
    """What is in a file below an open folder, or None. alone: not if it is known under another name elsewhere as well."""
    try:
        folder = _folder(root, parts[:-1])
    except OSError:
        return None
    try:
        file = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return None
    finally:
        os.close(folder)
    with os.fdopen(file, "rb") as stream:
        info = os.fstat(file)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LARGEST or (alone and info.st_nlink != 1):
            return None
        return stream.read()


class Given:
    """A job somebody else left in the folder of a film, as far as it is of that film; the place onefilm/browser.py works in."""

    def __init__(self, name, film, faces, root, kept):
        """name: the job's folder among the film's sheets. film, faces: those folders. root, kept: the same, open."""
        self.name, self.film, self.faces, self.root, self.kept = name, film, faces, root, kept
        self.text = _read(root, ("sheets", name, "job.json"))
        if self.text is None:
            raise ValueError("there is no job")

    def _below(self, path, folder):
        """The names that lead from a folder to a path, as it is written; None where it leads elsewhere."""
        path = str(path)
        parts = path[len(folder) + 1 :].split("/") if path.startswith(folder + "/") else []
        return parts if parts and not {"", ".", ".."} & set(parts) else None

    def _face(self, path):
        """What is in one of Clipen's typefaces: those it carries lie in one folder, a fetched one in a folder of its own."""
        if (parts := self._below(path, CARRIED)) and len(parts) == 1 and _FACE.fullmatch(parts[0]):
            root = os.open(CARRIED, HERE)
            try:
                return _read(root, parts, alone=False)
            finally:
                os.close(root)
        if self.kept is not None and (parts := self._below(path, self.faces)) and len(parts) == 2 and _FACE.fullmatch(parts[1]):
            return _read(self.kept, parts)
        return None

    def _sheet(self, path):
        parts = self._below(path, self.film) or []
        if len(parts) != 3 or parts[0] != "sheets" or not _KEY.fullmatch(parts[1]) or not _SHEET.fullmatch(parts[2]):
            raise ValueError("a picture is wanted that is none of this film")
        return parts

    def job(self):
        job = json.loads(self.text)
        for one in job["wanted"]:
            self._sheet(one["file"])
            one["layer"], one["second"] = int(one["layer"]), float(one["second"])
        return job

    def read(self, address, path):
        """What is at an address of the page (browser.file_for found the path in the job); None where the film has no such thing."""
        if address in ("index.html", "page.js"):
            return (PAGE / address).read_bytes()
        if address == "job.json":
            return self.text
        if address.startswith("font/"):
            return self._face(path)
        parts = self._below(path, self.film) or []
        if len(parts) == 3 and parts[0] == "frames" and _KEY.fullmatch(parts[1]) and _FRAME.fullmatch(parts[2]):
            return _read(self.root, parts)
        return None

    def _put(self, parts, data):
        folder = _folder(self.root, parts[:-1])
        part = f"{parts[-1]}.part"
        try:
            _gone(part, folder)
            with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder), "wb") as stream:
                stream.write(data)
            os.replace(part, parts[-1], src_dir_fd=folder, dst_dir_fd=folder)
        finally:
            os.close(folder)

    def keep(self, file, data):
        self._put(self._sheet(file), data)

    def same(self, file, other):
        """A picture that looks as another one did: a second name of it."""
        parts, before = self._sheet(file), self._sheet(other)
        folder, there = _folder(self.root, parts[:-1]), _folder(self.root, before[:-1])
        try:
            _gone(f"{parts[-1]}.part", folder)
            os.link(before[-1], f"{parts[-1]}.part", src_dir_fd=there, dst_dir_fd=folder, follow_symlinks=False)
            os.replace(f"{parts[-1]}.part", parts[-1], src_dir_fd=folder, dst_dir_fd=folder)
        except OSError:
            if (data := _read(self.root, before, alone=False)) is None:
                raise
            self._put(parts, data)
        finally:
            os.close(folder)
            os.close(there)

    def done(self):
        folder = _folder(self.root, ("sheets", self.name))
        try:
            with os.fdopen(os.open("done.txt", os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600, dir_fd=folder), "a") as stream:
                stream.write(".")
        finally:
            os.close(folder)

    def answer(self, result):
        self._put(("sheets", self.name, "result.json"), json.dumps(result).encode())


def _gone(name, folder):
    try:
        os.unlink(name, dir_fd=folder)
    except FileNotFoundError:
        pass
