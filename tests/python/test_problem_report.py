"""`clipen report`: what an npm install has in place of the app's "Report a problem"."""

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen import errorlog, film_times, places, problem_report, trial
from clipen.usage_data import UsageData

REPO = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "needs Node, as npm does")
class ProblemReportTest(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.home = Path(held.name).resolve()
        (self.home / "Downloads").mkdir()
        self.data = self.home / "Clipen"
        (self.data / "logs").mkdir(parents=True)
        self.said = io.StringIO()
        for patch in (mock.patch.object(Path, "home", return_value=self.home), mock.patch.object(Path, "cwd", return_value=self.home)):
            patch.start()
            self.addCleanup(patch.stop)

    def made(self):
        return [p.read_text(encoding="utf-8") for p in (self.home / "Downloads").glob("*.txt")]

    def test_the_logs_are_put_together_with_folders_taken_out(self):
        (self.data / "logs" / "server-errors.log").write_text(
            f"[2026-12-29T10:00:00+00:00] OSError: cannot read {self.home}/我的毛片/IMG_1.mov\n", encoding="utf-8"
        )
        (self.data / "logs" / "bootstrap-chromium.log").write_text("no route to host\n", encoding="utf-8")
        self.assertEqual(problem_report.write(REPO, self.data, [], self.said), 0)
        (text,) = self.made()
        self.assertIn("(npm)", text)
        self.assertIn("cannot read", text)
        self.assertIn("no route to host", text)
        self.assertNotIn("我的毛片", text)
        self.assertNotIn(str(self.home), text)
        self.assertIn(problem_report.PAGE, self.said.getvalue())

    def test_a_clipen_that_is_out_reports_nothing_of_what_is_in_a_film(self):
        logs = self.data / "logs"
        (logs / "server-errors.log").write_text("[2026-12-29T10:00:00+00:00] ProjectError: 「外婆的生日」放不下\n  KeyError: 'shots'\n", encoding="utf-8")
        whole = "film 2026-12-29T10:00  claude  succeeded\n  the plan, new film:\n    about: 外婆的生日\n"
        brief = f"{film_times.WITHOUT_FILMS}\n\nfilm 2026-12-29T10:00  claude  failed ai_limit\n    seconds: asked 12\n"
        for out, log, there, not_there in ((False, whole, ["外婆的生日", "the plan"], []), (True, whole, ["放不下", "KeyError: 'shots'"], ["外婆", "the plan"]), (True, brief, ["ai_limit", "asked 12"], ["外婆"])):
            with self.subTest(out=out, log=log[:8]), mock.patch.object(trial, "TRIAL", not out):
                (logs / "film-times.log").write_text(log, encoding="utf-8")
                self.assertEqual(problem_report.write(REPO, self.data, [], self.said), 0)
                (text,) = self.made()
                for words in there:
                    self.assertIn(words, text)
                for words in not_there:
                    self.assertNotIn(words, text)
        self.assertIn(film_times.WITHOUT_FILMS, (REPO / "desktop/app/report.cjs").read_text(encoding="utf-8"))

    def test_nothing_of_usage_data_is_in_it(self):
        """The code its records go by stands only in its own file, so a report cannot be laid beside them by it."""
        usage = UsageData(self.data, destination={"url": "http://127.0.0.1:9/", "notice": 1, "name": "Test"}, where=lambda zone: True)
        self.addCleanup(usage.close)
        usage.choose(True)
        run = "editrun_" + "b" * 32
        usage._exported(run, {"seconds": 1})
        usage.send()  # Nobody is there: what goes wrong is written down as well.
        errorlog.append("[2026-12-31T10:00:00+00:00] usage data: TimeoutError\n", self.data / "logs" / "server-errors.log")
        (record,) = usage.status()["waiting"]
        self.assertEqual(problem_report.write(REPO, self.data, [], self.said), 0)
        (text,) = self.made()
        self.assertIn("usage data: TimeoutError", text)
        for secret in (usage._state["code"], usage._state["key"], usage._film(run), json.loads(record)["id"]):
            self.assertNotIn(secret, text)

    def test_without_node_the_person_is_told_where_the_logs_are(self):
        with mock.patch.object(problem_report.shutil, "which", return_value=None):
            self.assertEqual(problem_report.write(REPO, self.data, [], self.said), 1)
        self.assertIn(str(self.data / "logs"), self.said.getvalue())
        self.assertEqual(self.made(), [])

    def test_a_message_sends_people_where_there_is_something(self):
        self.assertIn("clipen report", problem_report.how())
        with mock.patch.object(places, "desktop_app", return_value=True):
            self.assertNotIn("clipen report", problem_report.how())

    def test_the_page_is_the_apps_own(self):
        self.assertIn(problem_report.PAGE, (REPO / "desktop/app/report.cjs").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
