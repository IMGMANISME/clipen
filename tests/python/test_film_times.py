"""The report's account of where a film's time went."""

import unittest
from datetime import datetime, timedelta
from unittest import mock

from clipen import film_times, trial


class FilmTimesTests(unittest.TestCase):
    def setUp(self):
        """What only a test version does is tried as one, whatever number this Clipen bears; each says itself where it is one that is out."""
        self.enterContext(mock.patch.object(trial, "TRIAL", True))

    def test_tools_and_the_ai_between_them_are_told_apart(self):
        began = datetime.fromisoformat("2026-12-24T10:00:00+00:00")
        at = lambda seconds: began + timedelta(seconds=seconds)
        run = {
            "created_at": began.isoformat(),
            "started_at": began.isoformat(),
            "completed_at": at(100).isoformat(),
            "provider": "antigravity",
            "state": "succeeded",
            "error_code": None,
            "preview_renders": 1,
            "usage_json": None,
        }
        code = "export const half = 1/2;"
        events = [
            ("tool_called", {"tool": "run_together"}, at(10)),
            ("tool_called", {"tool": "look_at_footage"}, at(11)),
            ("tool_completed", {"tool": "look_at_footage"}, at(19)),
            ("tool_completed", {"tool": "run_together"}, at(20)),
            ("tool_called", {"tool": "write_painting"}, at(50)),
            (
                "tool_completed",
                {"tool": "write_painting", "arguments": {"painting_id": "door", "files": {"piece.mjs": code}}},
                at(55),
            ),
            ("tool_called", {"tool": "place_painting"}, at(60)),
            ("tool_failed", {"tool": "place_painting", "error_code": "painting_comes_apart"}, at(65)),
        ]
        text = film_times.told(run, events)
        self.assertIn("01:40 in all: tools 00:20, the AI between them 01:20, 3 calls", text)
        self.assertIn("place_painting: 1 times, 5 s, 1 refused", text)
        self.assertIn("00:50 write_painting 5 30", text)
        self.assertIn("        look_at_footage 8", text)
        self.assertIn("half = 1÷2", text)

    def test_each_round_has_its_own_times_and_says_what_was_refused_and_what_was_waited_for(self):
        began = datetime.fromisoformat("2026-12-24T10:00:00+00:00")
        at = lambda seconds: began + timedelta(seconds=seconds)
        run = {
            "created_at": began.isoformat(),
            "started_at": at(4000).isoformat(),
            "completed_at": at(4100).isoformat(),
            "provider": "antigravity",
            "state": "succeeded",
            "error_code": None,
            "preview_renders": 1,
            "usage_json": None,
        }
        events = [
            ("run_started", {}, at(0)),
            ("tool_called", {"tool": "sample_source"}, at(10)),
            ("footage_waited", {"seconds": 240}, at(250)),
            ("tool_completed", {"tool": "sample_source"}, at(260)),
            ("run_finished", {}, at(300)),
            ("refinement_requested", {}, at(3900)),
            ("run_started", {}, at(4000)),
            ("tool_called", {"tool": "run_together"}, at(4010)),
            ("tool_called", {"tool": "write_painting"}, at(4010)),
            (
                "tool_failed",
                {
                    "tool": "write_painting",
                    "error_code": "painting_invalid",
                    "message": "why",
                    "arguments": {"files": {"p": "private words"}},
                },
                at(4010),
            ),
            ("tool_completed", {"tool": "run_together"}, at(4020)),
            ("run_finished", {}, at(4100)),
        ]
        text = film_times.told(run, events)
        self.assertIn("new film 2026-12-24T10:00: 05:00 in all: tools 00:10, the AI between them 00:50, 1 calls", text)
        self.assertIn("waited for the person to allow the footage 04:00", text)
        self.assertIn("change 2026-12-24T11:06: 01:40 in all: tools 00:10, the AI between them 01:30, 1 calls", text)
        self.assertIn("write_painting 0 refused: painting_invalid (why) sent {files: {p: text of 13}}", text)
        self.assertNotIn("private", text)

    def test_a_clipen_that_is_out_writes_down_what_failed_and_nothing_of_what_is_in_the_film(self):
        """Every kind of event it reads, with a word of the film wherever an AI, a person or a tool may have put one."""
        began, secret = datetime.fromisoformat("2026-12-24T10:00:00+00:00"), "外婆的生日"
        at = lambda seconds: began + timedelta(seconds=seconds)
        run = {
            "created_at": began.isoformat(), "started_at": began.isoformat(), "completed_at": at(100).isoformat(), "provider": "claude",
            "state": "failed", "error_code": "ai_limit", "preview_renders": 1, "usage_json": None,
        }  # fmt: skip
        row = {"why": secret, "said": secret, "what": secret, "their_words": secret, "at_seconds": 1.0}
        words = {
            "message": f"「{secret}」 {secret}", "error": secret, "why": secret, "asked": secret, "rows": [secret], "points": [row],
            "seen": {"story": secret, "feels": secret, "peak": row, "cards": [{"wrong": [secret], "says": secret}]}, "evidence": [row],
            "seems_to_be": secret, "settled": [row], "seconds": 3, "shots": 4, "new": 1, "gone": 1, "moved": 0, "trimmed": 0, "kind": "draw",
            "left": [secret], "captions": {"shown": 1, "left": [[1, 2, "unsure"]]}, "provider": "claude", "ended": "finished", "calls": 2, "refused": 1,
            "second_look": {"seconds": 2, "says": [secret], "why": f"ValueError('{secret}')"}, "in_the_background": [f"3 s: 1 shots made, 1 of 2 there; {secret}: broken"],
        }  # fmt: skip
        sent = {"painting_id": secret, "files": {"piece.mjs": secret}, "edits": [secret], "summary": secret, "item_id": secret, "about": {"says": secret}}
        events = [("run_started", {}, at(0))]
        for tool in ("record_story_plan", "write_painting", "place_painting", "draw", "read_production_skill", "keep_on_purpose", "finish_edit"):
            for end in ("tool_completed", "tool_failed"):
                events += [("tool_called", {"tool": tool}, at(1)), (end, {**words, "tool": tool, "arguments": sent, "error_code": "refused_here"}, at(2))]
        events += [(kind, {**words, "tool": "cut", **({"seconds": {"asked": 12}} if kind == "one_film_told" else {})}, at(3)) for kind in film_times._READ if not kind.startswith(("tool_", "run_")) and kind != "refinement_requested"]
        answers = [("draw", {"warnings": [secret]})]
        self.assertIn(secret, film_times.told(run, events, answers))
        with mock.patch.object(trial, "TRIAL", False):
            text = film_times.told(run, events, answers)
        self.assertNotIn(secret, text)
        for kept in ("failed ai_limit", "refused: refused_here\n", "painting 1: written 1 times", "1 of 2 there", "ValueError", "a check broke: cut"):
            self.assertIn(kept, text)


if __name__ == "__main__":
    unittest.main()
