"""An AI's program that thinks for long, says nothing, is turned away for the limit or loses its line: what is known of it while it
runs and what is kept of it afterwards. The program is a stand-in that writes the stream Claude Code writes."""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from clipen.providers import CodexAttempt, liveness
from clipen.providers.claude import ClaudeExecAdapter
from clipen.providers.errors import ProviderCancelled

STAND_IN = """#!/usr/bin/python3
import json, sys, time
if "--help" in sys.argv:
    print("--include-partial-messages")
    sys.exit()
open({seen!r}, "w").write(json.dumps(sys.argv[1:]))
sys.stdin.read()
for wait, event in json.loads({events!r}):
    time.sleep(wait)
    print(json.dumps(event), flush=True)
sys.exit({ends})
"""
PIECE = lambda **one: {"type": "stream_event", "event": one}
START = PIECE(type="message_start", message={"usage": {"input_tokens": 100, "output_tokens": 1}})
THINK = PIECE(type="content_block_start", content_block={"type": "thinking"})
PING = PIECE(type="ping")
RESULT = {"type": "result", "subtype": "success", "is_error": False, "result": "", "structured_output": {}, "usage": {"input_tokens": 100, "output_tokens": 9}}


@unittest.skipIf(os.name == "nt", "the stand-in is a script")
class AliveTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()

    def run_with(self, events, look, ends=0, cancel_after=None):
        """Runs it, and looks at it (look: [(seconds, what is asked of what is known then)]). (what came, its error, the events kept)"""
        program = self.root / "claude"
        program.write_text(STAND_IN.format(seen=str(self.root / "seen"), events=json.dumps(events), ends=ends))
        program.chmod(0o755)
        workspace = self.root / "attempts/film_1"
        workspace.mkdir(parents=True)
        schema = workspace / "schema.json"
        schema.write_text('{"type": "object", "properties": {}, "additionalProperties": false}')
        adapter = ClaudeExecAdapter(self.root / "attempts", program, {"PATH": "/usr/bin:/bin", "HOME": str(self.root)})
        kept, token, seen, failed = workspace / "provider-events-film_1.jsonl", threading.Event(), [], []
        liveness.watch("run", kept)
        self.addCleanup(liveness.forget, "run", kept)

        def go():
            try:
                adapter.execute(CodexAttempt("film_1", workspace, schema, "x", timeout_seconds=30, server=("true",), server_tools=("look_closer",), server_seconds=5), token)
            except RuntimeError as error:
                failed.append(error)

        thread, began = threading.Thread(target=go), time.monotonic()
        thread.start()
        while liveness.now("run") is None and time.monotonic() - began < 10:
            time.sleep(0.01)
        began = time.monotonic()
        for at in look:
            time.sleep(max(0, began + at - time.monotonic()))
            seen.append(liveness.now("run"))
        if cancel_after is not None:
            time.sleep(max(0, began + cancel_after - time.monotonic()))
            token.set()
        thread.join(30)
        return seen, failed, [json.loads(line) for line in kept.read_text().splitlines()]

    def test_one_that_thinks_for_long_gives_signs_all_the_while(self):
        seen, failed, kept = self.run_with([[0, START], [0, THINK], *[[0.3, PING]] * 6, [0, RESULT]], [0.8, 1.6])
        self.assertEqual(failed, [])
        self.assertEqual([one["doing"] for one in seen], ["thinking", "thinking"])
        # Since when it thinks stays; when it last gave a sign goes on.
        self.assertEqual(seen[0]["since"], seen[1]["since"])
        self.assertGreater(seen[1]["at"], seen[0]["at"])
        self.assertTrue(seen[1]["speaks"])
        # What only tells how it goes is not kept: a film of an hour would fill its log with it.
        self.assertEqual([one["type"] for one in kept], ["result"])
        self.assertIn("--include-partial-messages", json.loads((self.root / "seen").read_text()))

    def test_one_that_says_nothing_is_told_from_one_that_thinks(self):
        seen, failed, _ = self.run_with([[0, START], [0, THINK], [2, RESULT]], [0.5, 1.5])
        self.assertEqual(seen[0]["at"], seen[1]["at"])
        self.assertEqual(failed, [])
        self.assertGreaterEqual(liveness.told("run")["longest_without_a_sign"], 2)

    def test_one_turned_away_for_the_limit_says_so_and_goes_on(self):
        retry = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "retry_delay_ms": 900, "error_status": 429, "error": "rate_limit"}
        seen, failed, _ = self.run_with([[0, retry], [0.9, START], [0, THINK], [0.8, RESULT]], [0.4, 1.4])
        self.assertEqual((seen[0]["doing"], seen[0]["retry"]["why"]), ("retrying", "limit"))
        self.assertEqual((seen[1]["doing"], "retry" in seen[1]), ("thinking", False))
        self.assertEqual((failed, liveness.told("run")["retries"]), ([], 1))

    def test_one_whose_line_is_cut_fails_and_what_it_took_is_known(self):
        _, failed, _ = self.run_with([[0, START], [0, PIECE(type="message_delta", usage={"output_tokens": 40})]], [], ends=1)
        self.assertEqual(len(failed), 1)
        self.assertEqual(liveness.told("run")["usage"], {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 40})

    def test_one_that_is_stopped_leaves_what_it_took(self):
        began = time.monotonic()
        _, failed, _ = self.run_with([[0, START], [0, THINK], [20, RESULT]], [0.3], cancel_after=0.5)
        self.assertIsInstance(failed[0], ProviderCancelled)
        self.assertLess(time.monotonic() - began, 8)
        told = liveness.told("run")
        self.assertEqual((told["usage"]["input_tokens"], told["was"]), (100, "thinking"))

    def test_another_ai_of_the_same_film_is_known_only_while_it_runs(self):
        kept, key = self.root / "second.jsonl", liveness.beside("run", "second")
        self.assertIsNone(liveness.now(key))
        with self.assertRaises(RuntimeError), liveness.watched(key, kept):
            liveness.listen(kept)
            self.assertIsNotNone(liveness.now(key))
            self.assertIsNone(liveness.now("run"))
            raise RuntimeError
        self.assertIsNone(liveness.now(key))


if __name__ == "__main__":
    unittest.main()
