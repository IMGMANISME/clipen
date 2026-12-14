"""Old provider attempts are removed so they do not fill the disk; running ones and settings stay."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen.providers import attempt_cleanup

HOUR = 3600
DAY = 24 * HOUR


class AttemptCleanupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = time.time()
        self.count = 0

    def attempt(self, prefix, size, unused_for):
        self.count += 1
        folder = self.root / f"{prefix}{self.count:032x}"
        (folder / "logs").mkdir(parents=True)
        events = folder / "logs" / "events.jsonl"
        events.write_bytes(b"x" * size)
        used = self.now - unused_for
        for path in (events, folder / "logs", folder):
            os.utime(path, (used, used))
        return folder

    def test_long_unused_attempts_go_and_settings_stay(self):
        stale_edit = self.attempt("agent-", 10, 15 * DAY)
        stale_look = self.attempt("obs_", 10, 15 * DAY)
        recent = self.attempt("agent-", 10, 3 * DAY)
        settings = self.root / "model-selection.json"
        settings.write_text("{}")
        os.utime(settings, (self.now - 90 * DAY,) * 2)
        attempt_cleanup.sweep_attempts(self.root, self.now)
        self.assertFalse(stale_edit.exists())
        self.assertFalse(stale_look.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(settings.exists())

    def test_oldest_attempts_go_until_the_folder_fits(self):
        oldest = self.attempt("agent-", 600, 5 * DAY)
        older = self.attempt("agent-", 600, 4 * DAY)
        newer = self.attempt("agent-", 600, 2 * DAY)
        with patch.object(attempt_cleanup, "ATTEMPTS_LIMIT_BYTES", 1300):
            self.assertEqual(attempt_cleanup.sweep_attempts(self.root, self.now), 600)
        self.assertFalse(oldest.exists())
        self.assertTrue(older.exists())
        self.assertTrue(newer.exists())

    def test_an_attempt_still_being_written_is_kept(self):
        running = self.attempt("agent-", 600, 3 * DAY)
        os.utime(running / "logs" / "events.jsonl", (self.now - 60,) * 2)
        with patch.object(attempt_cleanup, "ATTEMPTS_LIMIT_BYTES", 100):
            self.assertEqual(attempt_cleanup.sweep_attempts(self.root, self.now), 0)
        self.assertTrue(running.exists())

    def test_a_missing_folder_frees_nothing(self):
        self.assertEqual(attempt_cleanup.sweep_attempts(self.root / "missing", self.now), 0)


if __name__ == "__main__":
    unittest.main()
