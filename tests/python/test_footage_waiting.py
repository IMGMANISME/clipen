"""Footage that waits for the person to let Clipen read the disk."""

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from clipen.media import waiting
from clipen.projects import ProjectError


class FootageWaitingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.file = self.folder / "one.mp4"
        self.file.write_bytes(b"x")
        for patch in (
            mock.patch.object(waiting, "_SOON_SECONDS", 0.1),
            mock.patch.object(waiting, "_open_folders", set()),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def opened(self, open_file, **more):
        return waiting.opened(
            open_file, project_id="p", project_folder=self.folder, footage_folder="/Volumes/x", always=True, **more
        )

    def test_a_wait_is_shown_while_it_lasts_and_told_once_it_is_over(self):
        allowed, told = threading.Event(), []

        def slow():
            allowed.wait(10)
            return os.open(self.file, os.O_RDONLY)

        with mock.patch.object(waiting, "waited", lambda project, seconds: told.append((project, seconds))):
            made = []
            workers = [threading.Thread(target=lambda: made.append(self.opened(slow))) for _ in range(2)]
            [w.start() for w in workers]
            waiter = threading.Event()
            for _ in range(60):
                if waiting.is_waiting(self.folder):
                    break
                waiter.wait(0.05)
            self.assertTrue(waiting.is_waiting(self.folder))
            allowed.set()
            [w.join(5) for w in workers]
        self.assertFalse(waiting.is_waiting(self.folder))
        self.assertEqual(len(made), 2)
        self.assertEqual([p for p, _ in told], ["p"])
        [os.close(f) for f in made]
        # From here on the disk is known to open.
        with mock.patch.object(waiting.threading, "Thread", side_effect=AssertionError):
            os.close(self.opened(lambda: os.open(self.file, os.O_RDONLY)))

    def test_a_wait_that_is_too_long_or_stopped_is_given_back_and_leaves_nothing_open(self):
        allowed, closed = threading.Event(), threading.Event()

        def slow():
            allowed.wait(10)
            return os.open(self.file, os.O_RDONLY)

        with self.assertRaises(ProjectError) as caught:
            self.opened(slow, longest=0.5)
        self.assertEqual(caught.exception.code, "footage_waiting")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(ProjectError) as caught:
            self.opened(slow, cancel=cancel, longest=None)
        self.assertEqual(caught.exception.code, "user_cancelled")
        self.assertFalse(waiting.is_waiting(self.folder))
        real = os.close
        with mock.patch.object(waiting.os, "close", side_effect=lambda f: (real(f), closed.set())):
            allowed.set()
            self.assertTrue(closed.wait(5))

    def test_a_file_that_is_missing_says_so_as_before(self):
        with self.assertRaises(FileNotFoundError):
            self.opened(lambda: os.open(self.folder / "none.mp4", os.O_RDONLY))


if __name__ == "__main__":
    unittest.main()
