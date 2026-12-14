"""One speech model loaded at a time across Clipen's processes, with the AI first."""

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from clipen.analysis.model_turn import ModelTurn


class Cancelled(Exception):
    pass


def _until(check, seconds=5):
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.02)


class ModelTurnTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name) / "turn"

    def tearDown(self):
        self.temporary.cleanup()

    def acquire_later(self, turn):
        thread = threading.Thread(target=turn.acquire, args=(None, Cancelled), daemon=True)
        thread.start()
        return thread

    def test_background_work_hands_the_model_to_the_ai_and_waits_for_it(self):
        background, ai = ModelTurn(self.folder, background=True), ModelTurn(self.folder)
        background.acquire(None, Cancelled)
        self.assertFalse(background.ai_waiting())
        waiting = self.acquire_later(ai)
        # The background holder sees the AI waiting and lets go between pieces of audio.
        _until(background.ai_waiting)
        self.assertFalse(ai.held)
        background.release()
        waiting.join(5)
        self.assertTrue(ai.held)
        self.assertFalse(background.ai_waiting())
        # Now the background waits, and the idle AI model is let go because someone waits.
        again = self.acquire_later(background)
        _until(ai.waiting)
        self.assertFalse(background.held)
        ai.release()
        again.join(5)
        self.assertTrue(background.held)
        background.release()

    def test_background_does_not_take_a_free_turn_while_the_ai_waits(self):
        (self.folder / "waiting").mkdir(parents=True)
        marker = self.folder / "waiting" / f"fg-{os.getpid()}-abc"
        marker.touch()
        background = ModelTurn(self.folder, background=True)
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        with self.assertRaises(Cancelled):
            background.acquire(cancel, Cancelled)
        self.assertFalse(background.held)
        # A marker left by a process that has stopped is cleared and does not block.
        marker.rename(self.folder / "waiting" / "fg-999999-abc")
        background.acquire(None, Cancelled)
        self.assertTrue(background.held)
        self.assertEqual(list((self.folder / "waiting").iterdir()), [])
        background.release()


if __name__ == "__main__":
    unittest.main()
