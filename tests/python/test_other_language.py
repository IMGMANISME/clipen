"""The captions in the language that is not shown are drawn ahead, slowly, and give way to whatever is wanted."""

import threading
import time
import unittest
from unittest import mock

from test_one_film import DONE
from test_one_film import OneFilmTests as Films

from clipen.editing import film_elements, other_language
from clipen.editing.workbench import state


class OtherLanguageTests(Films):
    """Only what is named here is run of the class it takes its films from."""

    def setUp(self):
        super().setUp()
        for one in (mock.patch.object(other_language, "_QUIET_SECONDS", 1), mock.patch.object(other_language, "_ROOM", 0)):
            one.start()
            self.addCleanup(one.stop)
        self.addCleanup(other_language.close)

    def translated(self):
        self.heard([[0.1, 0.9, "This is so good", False, "en"]])
        run = self.start(("see_footage", {}), ("write_film", {"film": self.TALKS}), ("change_film", {"add": '<say clip="c1" at="0.5">這也太好吃</say>', "look": False}), DONE)
        self.assertEqual(run.state, "succeeded")
        return run

    def pieces(self, run):
        return {p.name for p in (film_elements.folder_of(self.repository, self.project, run.run_id) / "pieces").glob("*.mp4") if ".part" not in p.name}

    def over(self, run, longest=240):
        until = time.monotonic() + longest
        while (job := other_language._jobs.get(run.run_id)) and job.thread.is_alive() and time.monotonic() < until:
            time.sleep(0.1)

    def test_the_other_language_is_there_when_it_is_asked_for(self):
        run = self.translated()
        before = self.pieces(run)
        self.assertTrue(state(self.repository, self.project, run.run_id)["caption_language"]["both"])
        self.over(run)
        ahead = self.pieces(run)
        self.assertEqual(len(ahead - before), 1)
        now = self.repository.current_revision(self.project, run.run_id).revision_id
        film_elements.caption_language(self.repository, self.project, run.run_id, now, "a" * 32, "spoken", wait=True)
        self.assertEqual(state(self.repository, self.project, run.run_id)["caption_language"]["shown"], "spoken")
        self.assertEqual(self.pieces(run), ahead)

    def test_it_gives_way_and_goes_on_later(self):
        run, wanted, drawing = self.translated(), threading.Event(), threading.Event()

        def drawn(repository, project_id, run_id, cancel):
            drawing.set()
            return (0, 1) if cancel.wait(3) else (1, 0)

        with mock.patch.object(other_language, "_draw", drawn), mock.patch.object(other_language, "_wanted_elsewhere", lambda *_: wanted.is_set()):
            state(self.repository, self.project, run.run_id)
            self.assertTrue(drawing.wait(10))
            job = other_language._jobs[run.run_id]
            wanted.set()
            self.assertTrue(job.calling.wait(2))
            drawing.clear()
            self.assertFalse(drawing.wait(2))
            wanted.clear()
            self.assertTrue(drawing.wait(10))
            began = time.monotonic()
            other_language.give_way(run.run_id)
            self.assertLess(time.monotonic() - began, 2)
            self.assertFalse(job.thread.is_alive())

    def test_on_a_battery_nothing_is_drawn(self):
        run = self.translated()
        with mock.patch("clipen.power.power_status", lambda: {"on_battery": True, "percent": 80}), mock.patch.object(other_language, "_draw", side_effect=AssertionError):
            state(self.repository, self.project, run.run_id)
            time.sleep(3)
            self.assertTrue(other_language._jobs[run.run_id].thread.is_alive())
            other_language.close()


for name in [n for n in dir(Films) if n.startswith("test_")]:
    setattr(OtherLanguageTests, name, None)  # They are run where they are written.
del Films


if __name__ == "__main__":
    unittest.main()
