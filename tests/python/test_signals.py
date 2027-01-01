"""What an AI's program says of itself while it works, read from streams as Claude Code, Codex and Antigravity write them."""

import json
import unittest
from pathlib import Path
from unittest import mock

from clipen.providers import liveness, signals


class SignalsTests(unittest.TestCase):
    def setUp(self):
        self.time = 1000.0
        patch = mock.patch.object(signals.time, "time", lambda: self.time)
        patch.start()
        self.addCleanup(patch.stop)
        self.signals = signals.Signals()

    def say(self, *events, after=1.0):
        kept = []
        for event in events:
            self.time += after
            kept.append(self.signals.line(json.dumps(event).encode() + b"\n"))
        return kept

    def test_claude_thinks_writes_and_waits_for_a_tool(self):
        piece = lambda **one: {"type": "stream_event", "event": one}
        start = piece(type="message_start", message={"usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 1}})
        self.assertEqual(self.say({"type": "system", "subtype": "init", "model": "one"}, {"type": "system", "subtype": "status", "status": "requesting"}), [True, True])
        self.assertEqual(self.signals.now()["doing"], "asking")
        # The pieces of a message are read and not kept: the whole message comes after them.
        self.assertEqual(self.say(start, piece(type="content_block_start", content_block={"type": "thinking"}), {"type": "system", "subtype": "thinking_tokens"}), [False, False, False])
        self.assertEqual((self.signals.now()["doing"], self.signals.now()["speaks"]), ("thinking", True))
        since = self.signals.now()["since"]
        self.say(piece(type="ping"), after=60)
        self.assertEqual(self.signals.now()["since"], since)
        self.say(piece(type="content_block_start", content_block={"type": "tool_use"}), piece(type="message_delta", usage={"output_tokens": 70}), piece(type="message_stop"))
        self.assertEqual(self.signals.now()["doing"], "writing")
        self.assertEqual(self.say({"type": "assistant", "message": {"usage": {"input_tokens": 5}, "content": [{"type": "text", "text": "先看第六顆。"}, {"type": "tool_use", "name": "mcp__clipen__look_closer"}]}}), [True])
        now = self.signals.now()
        self.assertEqual((now["doing"], now["tool"], now["said"]), ("tool", "look_closer", "先看第六顆。"))
        self.say({"type": "user", "message": {}})
        self.assertEqual(self.signals.now()["doing"], "asking")
        # Cut off in the middle of its next message: what that took so far is counted.
        self.say(start)
        told = self.signals.told()
        self.assertEqual(told["usage"], {"input_tokens": 200, "cached_input_tokens": 180, "output_tokens": 71})
        self.assertEqual((told["longest_without_a_sign"], told["ran"]), (60, "one"))

    def test_what_it_thinks_is_never_told(self):
        self.say({"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "secret"}]}}, {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "secret"}}},
                 {"type": "item.completed", "item": {"type": "reasoning", "text": "secret"}})  # fmt: skip
        self.assertNotIn("secret", json.dumps([self.signals.now(), self.signals.told()]))

    def test_turned_away_for_the_limit_and_tried_again(self):
        retry = lambda status, name: {"type": "system", "subtype": "api_retry", "attempt": 2, "max_retries": 10, "retry_delay_ms": 30_000, "error_status": status, "error": name}
        self.say(retry(429, "rate_limit"))
        now = self.signals.now()
        self.assertEqual((now["doing"], now["retry"]["why"], now["retry"]["attempt"], now["retry"]["most"]), ("retrying", "limit", 2, 10))
        self.assertTrue(now["retry"]["again_at"])
        self.say(retry(529, "overloaded"))
        self.assertEqual(self.signals.now()["retry"]["why"], "busy")
        self.say(retry(None, "unknown"))
        self.assertEqual(self.signals.now()["retry"]["why"], "network")
        self.say({"type": "stream_event", "event": {"type": "message_start", "message": {}}})
        self.assertNotIn("retry", self.signals.now())
        self.assertEqual((self.signals.told()["retries"], self.signals.told()["turned_away_for_the_limit"]), (3, 1))

    def test_the_windows_it_tells_after_an_answer_are_kept(self):
        windows = {"five_hour": {"utilization": 0.23, "resetsAt": 5}}
        self.say({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": windows}})
        self.assertEqual(self.signals.told()["windows"], windows)

    def test_codex(self):
        self.say({"type": "thread.started"}, {"type": "turn.started"})
        self.assertEqual((self.signals.now()["doing"], self.signals.now()["speaks"]), ("thinking", False))
        self.say({"type": "item.started", "item": {"type": "mcp_tool_call", "server": "clipen", "tool": "change_film"}})
        self.assertEqual((self.signals.now()["doing"], self.signals.now()["tool"]), ("tool", "change_film"))
        self.say({"type": "item.completed", "item": {"type": "mcp_tool_call", "tool": "change_film"}}, {"type": "item.completed", "item": {"type": "agent_message", "text": "改好了\n兩顆"}})
        self.assertEqual((self.signals.now()["doing"], self.signals.now()["said"]), ("thinking", "改好了 兩顆"))
        self.say({"type": "error", "message": "Reconnecting... 1/5"})
        self.assertEqual((self.signals.now()["retry"]["why"], self.signals.now()["retry"]["attempt"]), ("network", 1))
        # It never says that it is connected again: when no other try follows for a while, it is.
        self.time += 31
        self.assertEqual(self.signals.now()["doing"], "thinking")
        self.assertEqual(self.signals.told()["retries"], 1)
        self.say({"type": "turn.completed", "usage": {"input_tokens": 7, "cached_input_tokens": 3, "output_tokens": 2}})
        self.assertEqual((self.signals.now()["doing"], self.signals.told()["usage"]["input_tokens"]), ("over", 7))

    def test_antigravity(self):
        step = lambda state: {"event": "step_update", "step_update": {"state": state, "step_type": "tool", "tool_name": "call_mcp_tool", "tool_info": {"parameters": {"ToolName": "look_closer"}}}}
        self.say(step("ACTIVE"))
        self.assertEqual((self.signals.now()["doing"], self.signals.now()["tool"]), ("tool", "look_closer"))
        self.say(step("DONE"))
        self.assertEqual(self.signals.now()["doing"], "thinking")

    def test_a_line_nobody_knows_is_a_sign_all_the_same(self):
        self.time += 5
        self.assertTrue(self.signals.line(b"not json\n"))
        self.say({"type": "system", "subtype": "api_retry", "retry_delay_ms": "soon"}, {"type": "something.new"}, ["list"])
        self.assertEqual(self.signals.at, 1007.0)

    def test_how_long_its_program_ran_stands_still_once_it_has_ended(self):
        first = self.signals.told()["ran_for"]
        self.assertGreaterEqual(self.signals.told()["ran_for"], first)
        with mock.patch.object(signals.time, "monotonic", return_value=self.signals._clock + 2.5):
            self.signals.ended()
        with mock.patch.object(signals.time, "monotonic", return_value=self.signals._clock + 60):
            self.assertEqual(self.signals.told()["ran_for"], 2.5)
        self.assertEqual(self.signals.told()["ran_from"], round(self.signals.began, 2))

    def test_it_is_asked_for_by_the_run(self):
        events = Path("/nowhere/events.jsonl")
        self.assertIsNone(liveness.now("run"))
        liveness.watch("run", events)
        self.assertIsNone(liveness.now("run"))
        heard = liveness.listen(events)
        heard.line(b'{"type": "turn.started"}')
        self.assertEqual(liveness.now("run")["doing"], "thinking")
        self.assertIsNotNone(liveness.last_output("run"))
        liveness.forget("run", events)
        self.assertIsNone(liveness.now("run"))


if __name__ == "__main__":
    unittest.main()
