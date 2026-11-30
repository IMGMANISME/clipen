import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from clipen.providers import liveness


class ProviderLivenessTest(unittest.TestCase):
    def test_last_output_follows_the_running_attempts_event_file(self):
        with tempfile.TemporaryDirectory() as directory:
            events = Path(directory) / "events.jsonl"
            events.write_bytes(b"")
            os.utime(events, (1_800_000_000, 1_800_000_000))
            self.assertIsNone(liveness.last_output("run-live"))
            liveness.watch("run-live", events)
            try:
                written = datetime.fromisoformat(liveness.last_output("run-live"))
                self.assertEqual(written.timestamp(), 1_800_000_000)
                # A finished earlier attempt never unregisters the attempt that replaced it.
                liveness.forget("run-live", Path(directory) / "older.jsonl")
                self.assertIsNotNone(liveness.last_output("run-live"))
            finally:
                liveness.forget("run-live", events)
            self.assertIsNone(liveness.last_output("run-live"))

    def test_a_vanished_event_file_reads_as_no_output(self):
        liveness.watch("run-gone", Path("/nonexistent/events.jsonl"))
        try:
            self.assertIsNone(liveness.last_output("run-gone"))
        finally:
            liveness.forget("run-gone", Path("/nonexistent/events.jsonl"))


if __name__ == "__main__":
    unittest.main()
