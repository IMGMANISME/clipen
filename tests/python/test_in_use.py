"""What Windows refuses because somebody has a file open is tried again for a moment, and only that, and only there. Windows is played:
its refusals carry its number."""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from clipen import in_use, on_disk, originals
from clipen.onefilm.job import Job
from clipen.providers import recovery


def refused(number=32):
    error = PermissionError(13, "The process cannot access the file because it is being used by another process")
    error.winerror = number
    return error


class Held:
    """Files that somebody has open, for so long; nobody replaces or removes them meanwhile."""

    def __init__(self, *paths, seconds=0.25, number=32):
        self.paths, self.until, self.number, self.asked = {str(p) for p in paths}, time.monotonic() + seconds, number, 0

    def over(self, does):
        def go(*arguments, **more):
            if {os.fspath(a) for a in arguments if isinstance(a, (str, os.PathLike))} & self.paths:
                self.asked += 1
                if time.monotonic() < self.until:
                    raise refused(self.number)
            return does(*arguments, **more)

        return go


class InUseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.film, self.part = self.root / "film.html", self.root / "film.part"
        self.film.write_text("the first")
        self.part.write_text("the second")

    def windows(self, held):
        """Clipen as it starts there, over a system that refuses what is held."""
        names = ("replace", "rename", "unlink", "remove", "rmdir")
        for name in names:
            self.enterContext(mock.patch.object(os, name, held.over(getattr(os, name))))
        self.enterContext(mock.patch.object(in_use, "WINDOWS", True))
        in_use.settle()

    def test_what_somebody_reads_for_a_moment_is_replaced_after_it(self):
        for number in (5, 32, 33):
            with self.subTest(number):
                self.windows(held := Held(self.film, number=number))
                on_disk.write(self.film, f"new {number}")
                self.assertEqual(self.film.read_text(), f"new {number}")
                self.assertGreater(held.asked, 1)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["film.html", "film.part"])

    def test_pathlib_and_shutil_wait_too(self):
        folder = self.root / "old"
        folder.mkdir()
        (folder / "a.png").write_text("a")
        self.windows(Held(self.film, folder / "a.png"))
        self.part.replace(self.film)
        self.film.unlink()
        shutil.rmtree(folder)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_what_stays_open_is_told_after_about_a_second(self):
        self.windows(Held(self.film, seconds=60))
        began = time.monotonic()
        with self.assertRaises(PermissionError):
            self.part.replace(self.film)
        self.assertLess(time.monotonic() - began, 3)
        self.assertEqual((self.film.read_text(), self.part.read_text()), ("the first", "the second"))

    def test_nobody_waits_for_anything_else(self):
        self.windows(held := Held())
        del held
        with mock.patch.object(in_use.time, "sleep", side_effect=AssertionError("waited")):
            with self.assertRaises(FileNotFoundError):
                (self.root / "nothing").unlink()
            with self.assertRaises(OSError):
                os.rmdir(self.root)
            originals.protect(self.root)
            self.addCleanup(originals._kept.clear)
            # The footage is refused at once, and by whom it was asked is seen past the waiting.
            with self.assertRaises(originals.OriginalKept):
                exec(compile("film.unlink()", "part", "exec"), {"__name__": "clipen.some_part", "film": self.film})  # noqa: S102
            self.part.unlink()  # Not Clipen's own code: nothing is refused.

    def test_it_is_settled_once_and_not_on_a_mac(self):
        self.windows(Held())
        once = os.replace
        in_use.settle()
        self.assertIs(os.replace, once)
        with mock.patch.object(in_use, "WINDOWS", False), mock.patch.object(os, "replace", plain := lambda *_: None):
            in_use.settle()
            self.assertIs(os.replace, plain)

    def test_the_tools_and_clipen_read_what_the_other_is_writing(self):
        job, real, asked = Job.__new__(Job), Path.read_text, []
        job.folder = self.root

        def opened(path, *arguments, **more):
            asked.append(path)
            if len(asked) < 3:
                raise PermissionError(13, "Permission denied")
            return real(path, *arguments, **more)

        with mock.patch.object(in_use, "WINDOWS", True), mock.patch.object(Path, "read_text", opened):
            self.assertEqual(job.read("film.html"), "the first")
        self.assertEqual(len(asked), 3)
        self.assertEqual(job.read("nothing"), "")


class AReceiptOnWindows(unittest.TestCase):
    def test_that_an_ai_was_asked_is_written_down_where_no_folder_can_be_opened(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        real = os.open

        def opened(path, *arguments, **more):
            if os.path.isdir(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *arguments, **more)

        receipt = recovery.ProviderAttemptReceipt("film_1", recovery.ProviderAttemptState.PREPARED, "a" * 64, "b" * 64)
        with mock.patch.object(recovery, "WINDOWS", True, create=True), mock.patch.object(os, "open", opened):
            recovery.AttemptReceiptStore(root, "film_1").write(receipt)
        self.assertEqual(recovery.AttemptReceiptStore(root, "film_1").read(), receipt)

    def test_on_a_mac_the_folder_is_written_through_as_before(self):
        root, through = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve(), []
        real = os.fsync
        with mock.patch.object(recovery, "WINDOWS", False, create=True), mock.patch.object(os, "fsync", lambda number: (through.append(os.path.isdir(f"/dev/fd/{number}")), real(number))[1]):
            recovery.AttemptReceiptStore(root, "film_1").write(recovery.ProviderAttemptReceipt("film_1", recovery.ProviderAttemptState.PREPARED, "a" * 64, "b" * 64))
        if os.name == "posix":
            self.assertEqual(len(through), 2)


if __name__ == "__main__":
    unittest.main()
