import json
import tempfile
import unittest
from pathlib import Path

from clipen.providers import drafting
from clipen.providers.claude import _stream_events
from clipen.providers.drafting import ClaudeReader, partial_arguments


def piece(kind, **fields):
    return {"type": "stream_event", "event": {"type": kind, **fields}}


def start(name, call_id="t1"):
    return piece(
        "content_block_start", index=1, content_block={"type": "tool_use", "id": call_id, "name": name, "input": {}}
    )


def delta(text):
    return piece("content_block_delta", index=1, delta={"type": "input_json_delta", "partial_json": text})


class PartialArgumentsTests(unittest.TestCase):
    def test_reads_whole_values_and_the_string_being_written(self):
        text = json.dumps(
            {"element_id": "e1", "start_offset_frames": 12, "html": '<p class="a">晴空塔\n'}, ensure_ascii=False
        )
        self.assertEqual(partial_arguments(text)["html"], '<p class="a">晴空塔\n')
        cut = text[: text.index("晴") + 2]
        self.assertEqual(
            partial_arguments(cut), {"element_id": "e1", "start_offset_frames": 12, "html": '<p class="a">晴空'}
        )

    def test_never_guesses_a_value_still_being_written(self):
        self.assertEqual(partial_arguments('{"a": 12'), {})
        self.assertEqual(partial_arguments('{"a": 12, "b": tr'), {"a": 12})
        self.assertEqual(partial_arguments('{"ht'), {})
        self.assertEqual(partial_arguments(""), {})
        # An escape cut in half is left out until it is whole.
        self.assertEqual(partial_arguments('{"html": "a\\'), {"html": "a"})
        self.assertEqual(partial_arguments('{"html": "a\\u66'), {"html": "a"})
        self.assertEqual(partial_arguments('{"html": "a\\u6674'), {"html": "a晴"})


class ClaudeReaderTests(unittest.TestCase):
    def test_follows_the_design_call_being_written(self):
        reader = ClaudeReader("clipen")
        self.assertIsNone(reader.current())
        reader.feed(start("mcp__clipen__inspect_clip"))
        self.assertIsNone(reader.current())
        reader.feed(start("mcp__clipen__add_custom_component"))
        reader.feed(delta('{"name": "小標", '))
        reader.feed(delta('"html": "<p>hi'))
        self.assertEqual(
            reader.current(),
            {
                "tool": "add_custom_component",
                "call_id": "t1",
                "done": False,
                "arguments": '{"name": "小標", "html": "<p>hi',
            },
        )
        reader.feed(delta('"}'))
        reader.feed(piece("content_block_stop", index=1))
        self.assertTrue(reader.current()["done"])
        # Later calls that draw nothing leave the finished design in place until the next one starts.
        reader.feed(start("mcp__clipen__get_edit_status", "t2"))
        self.assertEqual(reader.current()["call_id"], "t1")
        reader.feed(start("mcp__clipen__update_custom_component", "t3"))
        self.assertEqual((reader.current()["call_id"], reader.current()["arguments"]), ("t3", ""))

    def test_reads_the_attempts_log_as_it_grows(self):
        with tempfile.TemporaryDirectory() as folder:
            events = Path(folder) / "events.jsonl"
            lines = [json.dumps(e) for e in (start("mcp__clipen__add_custom_component"), delta('{"html": "<b>a'))]
            events.write_text(lines[0] + "\n" + lines[1][:20])
            drafting.watch("run", events, ClaudeReader("clipen"))
            try:
                self.assertEqual(drafting.current("run")["arguments"], {})
                with events.open("a") as log:
                    log.write(lines[1][20:] + "\n")
                self.assertEqual(drafting.current("run")["arguments"], {"html": "<b>a"})
                self.assertTrue(drafting.streams("run"))
            finally:
                drafting.forget("run", events)
            self.assertIsNone(drafting.current("run"))
            self.assertFalse(drafting.streams("run"))

    def test_a_provider_without_a_reader_shows_nothing(self):
        drafting.watch("run", Path("unused"), None)
        self.assertIsNone(drafting.current("run"))
        self.assertFalse(drafting.streams("run"))

    def test_the_finished_events_skip_the_pieces(self):
        stdout = "\n".join(
            json.dumps(e) for e in (start("mcp__clipen__add_custom_component"), {"type": "result"})
        ).encode()
        self.assertEqual(_stream_events(stdout), [{"type": "result"}])


if __name__ == "__main__":
    unittest.main()
