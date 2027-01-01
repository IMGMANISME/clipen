"""Every AI change comes with an account the person can read: what changed, why, and each note answered."""

import unittest

from test_versions import database

from clipen.editing.versions import versions

CHANGE = {"what": "開場縮短 3 秒", "why": "你說開場太慢"}


class ChangeReportTests(unittest.TestCase):
    def test_the_history_shows_the_report_next_to_the_notes_it_answers(self):
        report = {
            "changes": [CHANGE],
            "notes": [{"reference_id": "n1", "outcome": "partly", "explanation": "只剪了一點", "reason": "cannot"}],
            "not_done": [{"what": "片尾店名", "reason": "needs_you", "detail": "請告訴我店名"}],
        }
        db = database(
            [
                ("run_created", {}),
                ("revision_created", {"revision_id": "r0"}),
                ("run_finished", {"summary": "第一版"}),
                (
                    "refinement_requested",
                    {
                        "instruction": "開場快一點",
                        "base_revision_id": "r0",
                        "references": {"items": [{"reference_id": "n1", "kind": "change", "note": "開場太慢"}]},
                    },
                ),
                ("revision_created", {"revision_id": "r1"}),
                ("run_finished", {"summary": "開場變快了", "report": report}),
            ]
        )
        newest, first = versions(db, "run", "claude")
        self.assertEqual(newest["report"]["summary"], "開場變快了")
        self.assertEqual(
            newest["report"]["notes"][0] | {},
            {
                "reference_id": "n1",
                "outcome": "partly",
                "explanation": "只剪了一點",
                "reason": "cannot",
                "reason_label": "Clipen 目前做不到",
                "outcome_label": "部分處理",
                "kind": "change",
                "note": "開場太慢",
            },
        )
        self.assertEqual(newest["report"]["not_done"][0]["reason_label"], "需要你決定或提供")
        # Reports from before reasons were required still list their plain lines.
        old = versions(
            database(
                [
                    ("run_created", {}),
                    ("revision_created", {"revision_id": "r0"}),
                    (
                        "run_finished",
                        {"summary": "s", "report": {"changes": [CHANGE], "notes": [], "not_done": ["配樂"]}},
                    ),
                ]
            ),
            "run",
            "claude",
        )
        self.assertEqual(
            old[0]["report"]["not_done"], [{"what": "配樂", "reason": None, "reason_label": "", "detail": ""}]
        )
        # Older versions finished before reports existed still show their summary.
        self.assertEqual((first["report"]["summary"], first["report"]["changes"]), ("第一版", []))


if __name__ == "__main__":
    unittest.main()
