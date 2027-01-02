"""The person's own footage is only read on Windows too, which copies, opens files and starts programs in ways of its own. Where this
is no Windows its ways are played: what Python tells there before it does each of them, and that it then goes past Python's open."""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from clipen import originals

WINDOWS = os.name == "nt"


def copied_by_windows(source, target, flags=0, progress=None):
    """_winapi.CopyFile2: told of by its own name, and nobody hears of a file that is opened."""
    try:
        sys.audit("_winapi.CopyFile2", source, target, flags)
    except OSError as error:
        error.winerror = None  # Every error of a file has one there.
        raise
    with mock.patch.object(originals, "_inside", types.SimpleNamespace(busy=True)):
        Path(target).write_bytes(Path(source).read_bytes())


class NothingOfClipensTouchesThemOnWindows(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.footage, self.other = self.root / "毛片 1", self.root / "clipen"
        for one in (self.footage / "第二天", self.other):
            one.mkdir(parents=True)
        self.film, self.new = self.footage / "IMG 0001.MOV", self.other / "new.mov"
        self.film.write_bytes(b"the only copy")
        (self.footage / "第二天" / "a.mov").write_bytes(b"another")
        self.new.write_bytes(b"something else")
        if not WINDOWS:
            ways = types.SimpleNamespace(CopyFile2=copied_by_windows, COPY_FILE_ALLOW_DECRYPTED_DESTINATION=8, COPY_FILE_COPY_SYMLINK=0x800, ERROR_PRIVILEGE_NOT_HELD=1314, ERROR_ACCESS_DENIED=5)
            self.enterContext(mock.patch.object(shutil, "_winapi", ways, create=True))
        originals.protect(self.footage)

    def as_clipen(self, code, **names):
        """Code run under the name of a part of Clipen's. line(): a program started as Windows starts it, by one line."""

        def line(*words):
            return sys.audit("subprocess.Popen", None, subprocess.list2cmdline([str(w) for w in words]), None, None)

        known = {"os": os, "shutil": shutil, "sqlite3": sqlite3, "sys": sys, "subprocess": subprocess, "line": line, "Path": Path, "film": self.film, "footage": self.footage, "other": self.other, "new": self.new}
        exec(compile(code, "part", "exec"), {"__name__": "clipen.some_part", **known, **names})  # noqa: S102

    def all_of_it(self):
        return {str(p.relative_to(self.footage)): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(self.footage.rglob("*")) if p.is_file()}

    def test_no_way_of_windows_changes_an_original(self):
        before = self.all_of_it()
        whole = self.other / "whole"
        (whole / "第二天").mkdir(parents=True)
        (whole / "第二天" / "a.mov").write_bytes(b"not it")
        for code in (
            "shutil.copy2(new, film)",
            "shutil.copy2(str(new), footage / '第二天' / 'a.mov')",
            "(other / film.name).write_bytes(b'x'); shutil.copy2(other / film.name, footage)",
            "line('ffmpeg', '-y', '-i', new, film)",
            "line(r'C:\\Program Files\\Clipen\\ffmpeg.exe', '-y', '-i', new, '-vf', 'drawtext=text=\"a b\"', film)",
            "line('ffmpeg.exe', '-y', '-i', new, f'file:{film}')",
            "line('cmd', '/c', 'del', film)",
            "line('robocopy', other, footage)",
            "sys.audit('_winapi.CreateFile', str(film), 0x40000000, 0, 3, 0)",
            "sys.audit('_winapi.CreateFile', str(film), 0x80000000, 0, 2, 0)",
            "sys.audit('_winapi.CreateFile', str(film), 0x80000000, 0, 3, 0x04000000)",
            "sqlite3.connect(film)",
            "sqlite3.connect(film.as_uri(), uri=True)",
        ):
            with self.subTest(code):
                try:
                    with self.assertRaises(originals.OriginalKept):
                        self.as_clipen(code)
                    self.assertEqual(self.all_of_it(), before)
                finally:
                    with mock.patch.object(originals, "_inside", types.SimpleNamespace(busy=True)):
                        self.film.write_bytes(b"the only copy")
                        before = self.all_of_it()
        # A whole folder goes file by file, and shutil tells of them together.
        with self.assertRaises((originals.OriginalKept, shutil.Error)):
            self.as_clipen("shutil.copytree(whole, footage, dirs_exist_ok=True)", whole=whole)
        self.assertEqual(self.all_of_it(), before)

    def test_other_ways_of_starting_a_program_are_seen_too(self):
        for code in (
            "sys.audit('os.posix_spawn', '/bin/rm', ['rm', str(film)], {})",
            "sys.audit('os.exec', '/bin/rm', ['rm', str(film)], None)",
            "sys.audit('os.spawn', 0, '/bin/rm', ['rm', str(film)], None)",
            "sys.audit('os.system', subprocess.list2cmdline(['rm', str(film)]))",
            "sys.audit('os.chflags', str(film), 2)",
        ):
            with self.subTest(code), self.assertRaises(originals.OriginalKept):
                self.as_clipen(code)

    def test_what_clipen_does_with_its_own_goes_on(self):
        before = self.all_of_it()
        self.as_clipen(
            "shutil.copy2(film, other / 'copy.mov'); shutil.copy2(new, other / 'copy.mov'); shutil.copytree(footage, other / 'all');"
            "line('ffmpeg', '-y', '-i', film, other / 'out.mp4'); line('ffmpeg', '-v', 'error', '-i', film, '-f', 'null', '-'); line('ffprobe', film);"
            "sys.audit('_winapi.CreateFile', str(film), 0x80000000, 1, 3, 0); sys.audit('_winapi.CreateFile', r'\\\\.\\pipe\\clipen', 0xC0000000, 0, 3, 0);"
            "sqlite3.connect(other / 'project.sqlite3').close(); sqlite3.connect(':memory:').close();"
            # A finished film beside the footage, which it may put there and take away again.
            "out = footage / 'Clipen 匯出'; out.mkdir(); shutil.copy2(new, out / 'film.mov'); shutil.copy2(new, out / 'film.mov'); (out / 'film.mov').unlink()"
        )
        self.assertEqual(self.all_of_it(), before)
        self.assertEqual((self.other / "copy.mov").read_bytes(), b"something else")

    def test_a_line_is_read_as_windows_reads_it(self):
        for words in (
            ["ffmpeg"], ["a b", "", "c"], ["C:\\毛片 1\\", "x"], ['say "hi"', 'back\\"slash', "two\\\\"], ["tab\there", "\\\\server\\share\\a b\\"], ["-vf", 'drawtext=text="\\"a\\\\"'],
        ):  # fmt: skip
            self.assertEqual(originals._words(subprocess.list2cmdline(words)), words)


if __name__ == "__main__":
    unittest.main()
