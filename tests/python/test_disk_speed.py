"""A slow disk is told of with the number that was measured, never where that is not sure, and not any longer than it is slow."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from clipen import first_come
from clipen.media import disk_speed
from clipen.media.discovery import MediaDiscovery
from clipen.media.models import InventoryRoot
from clipen.projects import DirectoryRole

MB = 1024 * 1024


class DiskSpeedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        for name in "abcd":
            with (self.folder / f"{name}.mov").open("wb") as file:
                file.truncate(40 * MB)
        self.root = InventoryRoot(DirectoryRole.SOURCE, str(self.folder), self.folder.stat().st_dev, self.folder.stat().st_ino, "now")
        self.files = [(self.root, one) for one in MediaDiscovery().scan(self.root)]
        self.speeds, self.cancel = disk_speed.DiskSpeeds(), threading.Event()

    def look(self, *speeds, cable=True, busy=False):
        said = iter(speeds)
        with mock.patch.object(disk_speed, "_read", lambda *_: next(said, speeds[-1])), mock.patch.object(disk_speed, "on_a_cable", lambda _: cable):
            self.speeds.look("p", self.files, self.cancel, busy)
        return self.speeds.slow("p")

    def test_what_is_read_is_real(self):
        self.assertGreater(disk_speed.measured(self.files, self.cancel), 0)
        self.assertIsNone(disk_speed.measured(self.files[:1], self.cancel))

    def test_a_disk_behind_a_slow_cable_is_told_of_with_its_number(self):
        self.assertEqual(self.look(41.0, 42.0, 43.0, 44.0, 42.4), 42.4)

    def test_an_ordinary_hard_disk_the_computers_own_and_one_that_is_busy_are_not(self):
        self.assertIsNone(self.look(95.0, 110.0, 120.0, 20.0))
        self.assertIsNone(self.look(40.0, cable=False))
        self.assertIsNone(self.look(40.0, busy=True))
        # It seemed slow for a moment, and a longer look says otherwise.
        self.assertIsNone(self.look(40.0, 40.0, 40.0, 40.0, 130.0))

    def test_what_comes_from_memory_says_nothing_of_the_disk(self):
        self.assertEqual(self.look(5000.0, 41.0, 9000.0, 43.0, 42.0), 42.0)

    def test_it_is_gone_once_the_disk_is_quick(self):
        self.look(42.0)
        with mock.patch.object(disk_speed, "_read", lambda *_: 40.0):
            self.assertEqual(self.speeds.once_more("p"), 42.0)
        with mock.patch.object(disk_speed, "_read", lambda *_: 900.0):
            self.assertIsNone(self.speeds.once_more("p"))
        self.assertIsNone(self.speeds.slow("p"))


class FirstComeTests(unittest.TestCase):
    def test_what_is_only_prepared_waits_for_whoever_is_waited_for_but_not_for_ever(self):
        over, passed = threading.Event(), threading.Event()
        with mock.patch.object(first_come, "_AFTER", 0.05):
            with first_come.somebody_waits():
                thread = threading.Thread(target=lambda: (first_come.stand_back(over), passed.set()))
                thread.start()
                self.assertFalse(passed.wait(0.3))
                first_come.stand_back(over, longest=0.1)
            self.assertTrue(passed.wait(2))
            thread.join()


if __name__ == "__main__":
    unittest.main()
