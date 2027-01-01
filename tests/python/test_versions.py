"""People return to complete edits, not to each AI tool call."""

import json
import sqlite3
import unittest
from unittest import mock

from clipen.editing.round_cost import by_ai, of_film
from clipen.editing.versions import film_seconds, film_usage, versions


def database(events):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE edit_agent_events (run_id TEXT, sequence INTEGER, event_type TEXT, payload_json TEXT, created_at TEXT)"
    )
    for n, (kind, payload) in enumerate(events):
        db.execute(
            "INSERT INTO edit_agent_events VALUES (?,?,?,?,?)",
            ("run", n, kind, json.dumps(payload), f"2026-10-27T10:{n:02}:00+00:00"),
        )
    return db


class VersionTests(unittest.TestCase):
    def test_each_request_manual_edit_and_restore_is_one_version(self):
        db = database(
            [
                ("run_created", {}),
                *[("revision_created", {"revision_id": f"r{n}"}) for n in range(5)],
                ("run_finished", {}),
                ("refinement_requested", {"instruction": "換配樂", "base_revision_id": "r4"}),
                ("provider_switched", {"from": "codex", "to": "claude"}),
                ("revision_created", {"revision_id": "r5"}),
                ("revision_created", {"revision_id": "r6"}),
                ("provider_failed", {"error_code": "provider_usage_limit"}),
                ("run_resumed", {}),
                ("revision_created", {"revision_id": "r7"}),
                ("run_finished", {}),
                ("revision_created", {"revision_id": "r8"}),
                ("tool_completed", {"tool": "edit_text", "authority": "user"}),
                ("revision_created", {"revision_id": "r9"}),
                ("tool_completed", {"tool": "restore_revision", "authority": "user"}),
                ("refinement_requested", {"instruction": "再精修", "base_revision_id": "r9"}),
                ("provider_failed", {"error_code": "provider_timed_out"}),
            ]
        )
        listed = versions(db, "run", "claude")
        self.assertEqual(
            [(v["number"], v["revision_id"], v["label"]) for v in listed],
            [
                (5, "r9", "還原版本"),
                (4, "r8", "手動修改：文字與時間"),
                (3, "r7", "Claude 打磨完成"),
                (2, "r6", "Claude 未完成（額度不足時停下）"),
                (1, "r4", "Codex 製作完成"),
            ],
        )
        self.assertEqual(listed[2]["detail"], "換配樂")
        # A stop that changed nothing (the last refinement) adds no version.
        self.assertNotIn("超過時間", " ".join(v["label"] for v in listed))

    def test_a_continued_request_that_finishes_unchanged_makes_its_version_complete(self):
        db = database(
            [
                ("run_created", {}),
                ("revision_created", {"revision_id": "r0"}),
                ("run_finished", {}),
                ("refinement_requested", {"instruction": "改字型", "base_revision_id": "r0"}),
                ("revision_created", {"revision_id": "r1"}),
                ("provider_failed", {"error_code": "provider_usage_limit"}),
                # 繼續這份草稿: the AI finishes its checks without changing anything more.
                ("run_resumed", {}),
                ("run_finished", {"summary": "完成字型修改"}),
            ]
        )
        listed = versions(db, "run", "claude")
        self.assertEqual(
            [(v["revision_id"], v["kind"], v["label"]) for v in listed],
            [("r1", "ai_complete", "Claude 打磨完成"), ("r0", "ai_complete", "Claude 製作完成")],
        )
        self.assertEqual(listed[0]["detail"], "改字型")

    def test_each_ai_version_carries_the_tokens_it_used(self):
        use = lambda n: {"input_tokens": n * 10, "cached_input_tokens": n * 8, "output_tokens": n}
        db = database(
            [
                ("run_created", {}),
                ("revision_created", {"revision_id": "r0"}),
                ("revision_created", {"revision_id": "r1"}),
                # A stopped attempt reports its tokens before its version is listed...
                ("provider_failed", {"error_code": "provider_usage_limit", "usage": use(5)}),
                ("run_resumed", {}),
                ("revision_created", {"revision_id": "r2"}),
                ("run_finished", {}),
                # ...a finished one just after.
                ("provider_finished", {"usage": use(3)}),
                ("refinement_requested", {"instruction": "沒改到東西", "base_revision_id": "r2"}),
                ("provider_failed", {"error_code": "provider_timed_out", "usage": use(7)}),
                ("refinement_requested", {"instruction": "換配樂", "base_revision_id": "r2"}),
                ("revision_created", {"revision_id": "r3"}),
                ("run_finished", {}),
                ("provider_finished", {"usage": use(2)}),
                ("revision_created", {"revision_id": "r4"}),
                ("tool_completed", {"tool": "edit_component", "authority": "user"}),
            ]
        )
        listed = {v["revision_id"]: v.get("usage") for v in versions(db, "run", "claude")}
        self.assertEqual(listed, {"r1": use(5), "r2": use(3), "r3": use(2), "r4": None})
        # The film's total also counts the attempt that changed nothing.
        self.assertEqual(film_usage(db, "run"), use(17))

    def test_each_ai_version_carries_how_long_the_ai_worked(self):
        # Events are a minute apart; a resumed attempt adds to the version it finishes.
        db = database(
            [
                ("run_created", {}),
                ("run_started", {}),
                ("revision_created", {"revision_id": "r0"}),
                ("provider_failed", {"error_code": "provider_usage_limit"}),
                ("run_resumed", {}),
                ("run_started", {}),
                ("run_finished", {}),
                ("refinement_requested", {"instruction": "沒改到東西", "base_revision_id": "r0"}),
                ("run_started", {}),
                ("provider_failed", {"error_code": "provider_timed_out"}),
                ("refinement_requested", {"instruction": "換配樂", "base_revision_id": "r0"}),
                ("run_started", {}),
                ("machine_slept", {"seconds": 60}),
                ("revision_created", {"revision_id": "r1"}),
                ("run_finished", {}),
                ("revision_created", {"revision_id": "r2"}),
                ("tool_completed", {"tool": "edit_component", "authority": "user"}),
            ]
        )
        listed = {v["revision_id"]: v.get("work_seconds") for v in versions(db, "run", "claude")}
        # r0: 2 min, then 1 min after resuming; r1: 3 min less the minute asleep.
        self.assertEqual(listed, {"r0": 180, "r1": 120, "r2": None})
        # The film's total also counts the attempt that changed nothing.
        self.assertEqual(film_seconds(db, "run"), 360)

    def test_a_finished_film_counts_the_samples_made_on_its_way(self):
        db = database(
            [
                ("run_created", {}),
                ("revision_created", {"revision_id": "empty"}),
                ("run_started", {}),
                ("revision_created", {"revision_id": "r0"}),
                ("waiting_for_person", {"kind": "sample"}),
                ("sample_change_requested", {"change": "慢一點"}),
                ("run_started", {}),
                ("revision_created", {"revision_id": "r1"}),
                ("waiting_for_person", {"kind": "sample"}),
                ("sample_approved", {}),
                ("run_started", {}),
                ("revision_created", {"revision_id": "r2"}),
                ("run_finished", {}),
                ("refinement_requested", {"instruction": "換配樂", "base_revision_id": "r2"}),
                ("run_started", {}),
                ("revision_created", {"revision_id": "r3"}),
                ("run_finished", {}),
            ]
        )
        listed = {v["revision_id"]: v.get("work_seconds") for v in versions(db, "run", "claude")}
        self.assertEqual(listed, {"r0": 120, "r1": 120, "r2": 360, "r3": 120})
        self.assertEqual(film_seconds(db, "run"), 480)

    def test_each_ai_version_and_each_ai_carry_what_they_took_of_their_plan(self):
        quota = lambda five, week, resets=9000, **more: {"source": "live", "windows": [
            {"kind": "five_hour", "used_percent": five, "resets_at": resets}, {"kind": "weekly", "used_percent": week, "resets_at": 90000},
            # A limit one model has of its own is not the plan's.
            {"kind": "weekly", "used_percent": 90, "resets_at": 90000, "model": "fable"}], **more}  # fmt: skip
        told = lambda ai, before, after, attempt=None, **more: ("one_film_told", {"provider_id": ai, "at": {"ai_began": 0}, "ended": "finished", "quota_before": before, "quota_after": after, "attempt": attempt, **more})
        change = lambda n, *rest: [("refinement_requested", {"instruction": "x", "base_revision_id": f"r{n - 1}"}), *rest, ("run_started", {}), ("revision_created", {"revision_id": f"r{n}"})]
        db = database(
            [
                ("run_created", {}),
                ("run_started", {}),
                ("revision_created", {"revision_id": "r0"}),
                ("run_finished", {}),
                told("codex", quota(20, 5), quota(24, 5), "a"),
                ("quota_settled", {"attempt": "a", "quota": quota(26, 5)}),
                *change(1, ("provider_switched", {"from": "codex", "to": "claude"})),
                ("run_finished", {}),
                # Read only the moment it ended, by an earlier Clipen: at least that much, and nothing seen is nothing known.
                told("claude", quota(40, 7), quota(43, 7)),
                # Read a little early: what the last round came to is not counted once more.
                *change(2),
                ("run_finished", {}),
                told("claude", quota(41, 7), quota(50, 8), "b"),
                ("quota_settled", {"attempt": "b", "quota": quota(51, 8)}),
                # The five hours began anew meanwhile.
                *change(3),
                ("run_finished", {}),
                told("claude", quota(90, 8), quota(2, 9, 27000), "c"),
                ("quota_settled", {"attempt": "c", "quota": quota(3, 9, 27000)}),
                # Stopped before it changed anything: only in the total.
                ("refinement_requested", {"instruction": "x", "base_revision_id": "r3"}),
                ("run_started", {}),
                ("run_cancelled", {}),
                told("claude", quota(3, 9, 27000), quota(4, 9, 27000), "d", ended="provider_cancelled"),
                ("quota_settled", {"attempt": "d", "quota": quota(5, 9, 27000)}),
                # Figures that are not of now tell nothing.
                *change(4, ("provider_switched", {"from": "claude", "to": "codex"})),
                ("run_finished", {}),
                told("codex", quota(30, 5), quota(30, 5, source="earlier"), "e"),
                ("quota_settled", {"attempt": "e", "quota": None}),
                # Cut off with Clipen itself.
                *change(5),
                ("run_interrupted", {}),
            ]
        )
        listed = {v["revision_id"]: (v["by"], v["spent"]["used"], v["spent"]["least"]) for v in versions(db, "run", "codex")}
        self.assertEqual(
            listed,
            {
                "r0": ("codex", {"five_hour": 6, "weekly": 0}, False),
                "r1": ("claude", {"five_hour": 3, "weekly": None}, True),
                "r2": ("claude", {"five_hour": 8, "weekly": 1}, False),
                "r3": ("claude", {"five_hour": None, "weekly": 1}, False),
                "r4": ("codex", {"five_hour": None, "weekly": None}, False),
                "r5": ("codex", {}, False),
            },
        )
        codex, claude = by_ai(of_film(db, "run", "codex"))
        self.assertEqual((codex["rounds"], codex["used"]["five_hour"]), (3, {"percent": 6, "least": False, "missing": 2}))
        self.assertEqual((claude["rounds"], claude["used"]["five_hour"], claude["used"]["weekly"]["percent"]), (4, {"percent": 13, "least": True, "missing": 1}, 2))
        self.assertEqual(codex["seconds"] + claude["seconds"], film_seconds(db, "run"))

    def test_a_share_is_measured_as_finely_as_it_is_told_and_never_across_two_plans(self):
        from clipen.editing.round_cost import _between

        five = lambda used, plan="max", **more: {"source": "live", "plan": plan, "windows": [{"kind": "five_hour", "used_percent": used, "resets_at": None, **more}]}
        self.assertEqual(_between(five(42, exact=41.6), five(42, exact=42.1)), {"five_hour": 0.5})
        self.assertEqual(_between(five(4, "pro"), five(9, "max")), {"five_hour": None})

    def test_a_film_that_was_only_made_took_nothing_and_one_just_ended_is_read_again(self):
        made = ("one_film_told", {"provider_id": "codex", "at": {}, "ended": "finished", "attempt": "a"})
        ended = ("one_film_told", {"provider_id": "codex", "at": {"ai_began": 0}, "ended": "finished", "attempt": "b"})
        for told, now, expected in (made, "10:04", None), (ended, "10:04", True), (ended, "10:40", False):
            db = database([("run_created", {}), ("run_started", {}), ("revision_created", {"revision_id": "r0"}), ("run_finished", {}), told])
            with self.subTest(now=now), mock.patch("clipen.editing.round_cost.utc_now", lambda now=now: f"2026-10-27T{now}:30+00:00"):
                spent = versions(db, "run", "codex")[0]["spent"]
                self.assertEqual(spent and spent["waits"], expected)

    def test_a_round_found_cut_off_the_next_day_did_not_work_all_night(self):
        db = database([("run_created", {}), ("run_started", {}), ("tool_called", {}), ("run_interrupted", {})])
        db.execute("UPDATE edit_agent_events SET created_at='2026-10-28T09:00:00+00:00' WHERE event_type='run_interrupted'")
        self.assertEqual(film_seconds(db, "run"), 60)


if __name__ == "__main__":
    unittest.main()
