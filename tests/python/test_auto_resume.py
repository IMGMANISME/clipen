from __future__ import annotations

import json
import sqlite3
import unittest
from contextlib import contextmanager
from dataclasses import dataclass, replace
from types import SimpleNamespace

from clipen.editing import one_film
from clipen.editing.auto_resume import (
    CHECK_SECONDS,
    GRACE_SECONDS,
    MIN_GAP_SECONDS,
    SETTLE_SECONDS,
    AutoResume,
    reset_time,
)
from clipen.projects import ProjectError

STOPPED = "2026-12-18T05:00:00+00:00"
T0 = 1797570000.0  # STOPPED as epoch seconds


@dataclass
class Run:
    run_id: str = "editrun_one"
    state: str = "failed"
    error_code: str | None = "provider_usage_limit"
    provider: str = "codex"
    completed_at: str | None = STOPPED


class Repository:
    def __init__(self):
        self.run, self.whole = Run(), True
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            "CREATE TABLE edit_agent_events (sequence INTEGER PRIMARY KEY, run_id TEXT, event_type TEXT, payload_json TEXT)"
        )
        self.projects = SimpleNamespace(
            list_projects=lambda: [SimpleNamespace(project_id="project_one")], connect=self._connect
        )

    @contextmanager
    def _connect(self, project_id):
        yield self.db

    def latest(self, project_id):
        return self.run

    def get(self, project_id, run_id):
        if run_id != self.run.run_id:
            raise ProjectError("edit_agent_not_found", "missing", status_code=404)
        return self.run

    def production_session(self, project_id, run_id):
        return {"intent": {}}

    def run_event(self, project_id, run_id, event_type):
        # A film one conversation made, unless a test says otherwise.
        return {} if event_type == one_film.EVENT and self.whole else None

    def record_run_event(self, project_id, run_id, event_type, payload):
        self.db.execute(
            "INSERT INTO edit_agent_events (run_id,event_type,payload_json) VALUES (?,?,?)",
            (run_id, event_type, json.dumps(payload)),
        )


class Coordinator:
    def __init__(self, provider="codex"):
        self.repository = Repository()
        self.repository.run.provider = provider
        self.provider = SimpleNamespace(provider_id=provider)
        self.resumed = []
        self.refuse = None

    def resume(self, project_id, run_id, consent):
        assert consent is True
        if self.refuse:
            raise ProjectError(self.refuse, "busy", status_code=409)
        self.resumed.append((project_id, run_id))
        self.repository.run = replace(self.repository.run, state="queued", error_code=None, completed_at=None)


def live(*windows, limited=True):
    return {"source": "live", "plan": "plus", "windows": list(windows), "limited": limited}


def window(used, resets_at, kind="five_hour"):
    return {"kind": kind, "minutes": 300, "used_percent": used, "resets_at": resets_at}


class ResetTimeTests(unittest.TestCase):
    def test_live_window_that_ran_out_gives_its_reset(self):
        self.assertEqual(
            reset_time(live(window(100, int(T0) + 3600), window(40, int(T0) + 90000)), T0), ("exact", int(T0) + 3600)
        )

    def test_every_full_window_must_come_back(self):
        quota = live(window(100, int(T0) + 3600), window(100, int(T0) + 90000, "weekly"))
        self.assertEqual(reset_time(quota, T0), ("exact", int(T0) + 90000))

    def test_usage_back_reads_ready(self):
        self.assertEqual(reset_time(live(window(20, int(T0) + 3600), limited=False), T0), ("ready", None))

    def test_no_time_or_no_reading_is_unknown(self):
        self.assertEqual(reset_time(live(window(100, None)), T0), ("unknown", None))
        self.assertEqual(reset_time(live(window(100, int(T0) - 10)), T0), ("unknown", None))
        self.assertEqual(reset_time(None, T0), ("unknown", None))
        self.assertEqual(reset_time(live(limited=False), T0), ("unknown", None))

    def test_claude_last_run_reset(self):
        quota = {"source": "last_run", "limited": True, "resets_at": int(T0) + 600, "windows": []}
        self.assertEqual(reset_time(quota, T0), ("exact", int(T0) + 600))
        self.assertEqual(reset_time({**quota, "limited": False}, T0), ("unknown", None))


class AutoResumeTests(unittest.TestCase):
    def watcher(self, quota, provider="codex", start=T0, on=True):
        self.now = start
        self.coordinator = Coordinator(provider)
        self.quota = quota
        watcher = AutoResume(self.coordinator, lambda: {"quota": self.quota}, clock=lambda: self.now)
        if on:
            watcher.set_enabled("project_one", "editrun_one", True)
        return watcher

    def test_off_until_the_person_turns_it_on(self):
        watcher = self.watcher(live(window(20, None), limited=False), start=T0 + SETTLE_SECONDS, on=False)
        self.assertFalse(watcher.plan("project_one")["enabled"])
        self.now += CHECK_SECONDS
        self.assertEqual(watcher.tick(), [])
        self.assertEqual(self.coordinator.resumed, [])
        self.assertTrue(watcher.set_enabled("project_one", "editrun_one", True)["enabled"])
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])

    def test_a_film_of_the_earlier_way_is_not_gone_on_with(self):
        watcher = self.watcher(live(window(20, None), limited=False), start=T0 + SETTLE_SECONDS)
        self.coordinator.repository.whole = False
        self.assertIsNone(watcher.plan("project_one"))
        self.assertEqual(watcher.tick(), [])

    def test_exact_reset_counts_down_then_continues_by_itself(self):
        reset = int(T0) + 3600
        watcher = self.watcher(live(window(100, reset)), start=T0 + SETTLE_SECONDS)
        plan = watcher.plan("project_one")
        self.assertEqual(
            {k: plan[k] for k in ("enabled", "exact", "resets_at", "resume_at", "next_check_at")},
            {
                "enabled": True,
                "exact": True,
                "resets_at": reset,
                "resume_at": reset + GRACE_SECONDS,
                "next_check_at": None,
            },
        )
        self.assertEqual(watcher.tick(), [])
        self.now = reset + GRACE_SECONDS
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])
        self.assertIsNone(watcher.plan("project_one"))  # the run is going again

    def test_no_reading_right_after_the_stop(self):
        # The cached reading may predate the stop, so the first look waits a moment.
        watcher = self.watcher(live(window(20, int(T0) + 3600), limited=False))
        plan = watcher.plan("project_one")
        self.assertEqual(plan["next_check_at"], int(T0 + SETTLE_SECONDS))
        self.assertEqual(watcher.tick(), [])
        self.now = T0 + SETTLE_SECONDS
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])

    def test_unknown_time_checks_again_instead_of_making_one_up(self):
        watcher = self.watcher(live(window(100, None)), start=T0 + SETTLE_SECONDS)
        plan = watcher.plan("project_one")
        self.assertFalse(plan["exact"])
        self.assertIsNone(plan["resets_at"])
        self.assertIsNone(plan["resume_at"])
        self.assertEqual(plan["next_check_at"], int(self.now + CHECK_SECONDS))
        self.assertEqual(plan["counting_from"], int(self.now))
        self.now += CHECK_SECONDS
        self.assertEqual(watcher.tick(), [])  # still out of usage
        self.quota = live(window(10, int(self.now) + 18000), limited=False)
        self.now += CHECK_SECONDS
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])

    def test_claude_without_a_time_tries_the_draft_again_later(self):
        watcher = self.watcher(None, provider="claude", start=T0 + SETTLE_SECONDS)
        plan = watcher.plan("project_one")
        self.assertEqual(plan["next_check_at"], int(self.now + CHECK_SECONDS))
        self.assertEqual(watcher.tick(), [])
        self.now += CHECK_SECONDS
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])

    def test_turned_off_it_waits_for_the_person(self):
        watcher = self.watcher(live(window(20, None), limited=False), start=T0 + SETTLE_SECONDS)
        self.assertFalse(watcher.set_enabled("project_one", "editrun_one", False)["enabled"])
        self.assertEqual(watcher.tick(), [])
        self.assertTrue(watcher.set_enabled("project_one", "editrun_one", True)["enabled"])
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])
        with self.assertRaises(ProjectError):
            watcher.set_enabled("project_one", "editrun_one", "yes")

    def test_another_stop_soon_after_waits_before_trying_again(self):
        watcher = self.watcher(live(window(20, None), limited=False), start=T0 + SETTLE_SECONDS)
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])
        # It ran out again a minute later.
        self.now += 60
        stopped = "2026-12-18T05:02:30+00:00"
        self.coordinator.repository.run = Run(completed_at=stopped)
        self.now = T0 + 150 + SETTLE_SECONDS
        self.assertEqual(watcher.tick(), [])
        self.now = T0 + SETTLE_SECONDS + MIN_GAP_SECONDS
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])

    def test_busy_coordinator_is_tried_on_a_later_pass(self):
        watcher = self.watcher(live(window(20, None), limited=False), start=T0 + SETTLE_SECONDS)
        self.coordinator.refuse = "edit_agent_busy"
        self.assertEqual(watcher.tick(), [])
        self.coordinator.refuse = None
        self.now += 20
        self.assertEqual(watcher.tick(), [])  # waits out the gap after its own try
        self.now = T0 + SETTLE_SECONDS + MIN_GAP_SECONDS
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])

    def test_other_stops_and_other_providers_are_left_alone(self):
        watcher = self.watcher(live(window(20, None), limited=False), start=T0 + SETTLE_SECONDS)
        self.coordinator.repository.run = Run(error_code="provider_timed_out")
        self.assertIsNone(watcher.plan("project_one"))
        self.coordinator.repository.run = Run(provider="claude")
        self.assertIsNone(watcher.plan("project_one"))
        self.assertEqual(watcher.tick(), [])

    def test_another_account_is_looked_at_at_once_and_is_not_spent_by_itself(self):
        class Account:
            who, quota = "one", live(window(100, int(T0) + 9000))

            def __call__(self):
                return {"quota": self.quota}

            def whose(self):
                return self.who

        account = Account()
        watcher = self.watcher(None, start=T0 + SETTLE_SECONDS)
        watcher.use("codex", account)
        watcher.set_enabled("project_one", "editrun_one", True)
        plan = watcher.plan("project_one")
        self.assertEqual((plan["enabled"], plan["resets_at"]), (True, int(T0) + 9000))
        # The person signs in to another account, which has some left: no countdown of the one before, and they press for it.
        account.who, account.quota = "two", live(window(3, int(T0) + 20000), limited=False)
        self.now += 5
        plan = watcher.plan("project_one")
        self.assertEqual((plan["enabled"], plan["resets_at"]), (False, None))
        self.now += CHECK_SECONDS
        self.assertEqual(watcher.tick(), [])
        self.assertTrue(watcher.set_enabled("project_one", "editrun_one", True)["enabled"])
        self.assertEqual(watcher.tick(), [("project_one", "editrun_one")])


if __name__ == "__main__":
    unittest.main()
