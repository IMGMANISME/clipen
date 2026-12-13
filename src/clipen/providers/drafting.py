"""The graphic a running AI is writing right now, before its tool call lands.

Some providers stream a tool call's arguments as the model writes them. Such a provider gives
`watch` a reader for its own event log, and the review page draws the design as it grows; a
provider without one reports nothing, and the page replays the saved design instead. It reads the
log the attempt already keeps, so watching costs no tokens. Kept in memory: it only means something
while Clipen runs.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Protocol

# The tools that write a graphic's page; their `html` argument is what is drawn as it grows.
DESIGN_TOOLS = frozenset({"add_custom_component", "update_custom_component"})
# How much of a log one read takes in, so a reader that fell behind catches up over a few reads.
_READ_BYTES = 8 * 1024 * 1024
# Longer than any design a tool accepts; past it, the rest of the call is not kept.
_MAX_ARGUMENTS = 2_100_000


class Reader(Protocol):
    """Turns a provider's event log lines into the design call being written."""

    def feed(self, event: dict) -> None: ...

    def current(self) -> dict | None:
        """{"tool", "call_id", "done", "arguments" (its JSON text so far)} or None."""


class _Watch:
    def __init__(self, events: Path, reader: Reader) -> None:
        self.events, self.reader, self.offset, self.rest = events, reader, 0, b""
        self.lock = threading.Lock()

    def read(self) -> dict | None:
        with self.lock:
            try:
                with self.events.open("rb") as log:
                    log.seek(self.offset)
                    chunk = log.read(_READ_BYTES)
            except OSError:
                return self.reader.current()
            self.offset += len(chunk)
            lines = (self.rest + chunk).split(b"\n")
            self.rest = lines.pop()
            for line in lines:
                try:
                    event = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if isinstance(event, dict):
                    self.reader.feed(event)
            return self.reader.current()


_lock = threading.Lock()
# Several designers can draw at once; the page shows the newest call any of them is writing.
_watches: dict[str, list[_Watch]] = {}


def watch(run_id: str, events: Path, reader: Reader | None) -> None:
    with _lock:
        if reader is not None:
            _watches.setdefault(run_id, []).append(_Watch(events, reader))


def forget(run_id: str, events: Path) -> None:
    with _lock:
        kept = [w for w in _watches.get(run_id, ()) if w.events != events]
        if kept:
            _watches[run_id] = kept
        else:
            _watches.pop(run_id, None)


def current(run_id: str) -> dict | None:
    """The design call the run's AI is writing or just wrote, with its arguments so far; None when
    its provider cannot show one, or nothing is being drawn."""
    with _lock:
        watched = list(_watches.get(run_id, ()))
    call = next((c for c in (w.read() for w in reversed(watched)) if c is not None), None)
    if call is None:
        return None
    return {**{k: v for k, v in call.items() if k != "arguments"}, "arguments": partial_arguments(call["arguments"])}


def streams(run_id: str) -> bool:
    """Whether the run's AI shows its designs as it writes them."""
    with _lock:
        return run_id in _watches


class ClaudeReader:
    """Claude Code with --include-partial-messages: a tool call opens a content block, its
    arguments arrive as input_json_delta pieces, and the block closes when the call is complete."""

    def __init__(self, server: str) -> None:
        self.prefix = f"mcp__{server}__"
        self.call: dict | None = None
        self.pieces: list[str] = []
        self.size = 0

    def feed(self, event: dict) -> None:
        if event.get("type") != "stream_event" or not isinstance(event.get("event"), dict):
            return
        inner = event["event"]
        kind = inner.get("type")
        if kind == "content_block_start":
            block = inner.get("content_block") or {}
            name = str(block.get("name", ""))
            if (
                block.get("type") == "tool_use"
                and name.startswith(self.prefix)
                and name[len(self.prefix) :] in DESIGN_TOOLS
            ):
                self.call = {"tool": name[len(self.prefix) :], "call_id": str(block.get("id", "")), "done": False}
                self.pieces, self.size = [], 0
        elif kind == "content_block_delta" and self.call is not None and not self.call["done"]:
            delta = inner.get("delta") or {}
            piece = delta.get("partial_json")
            if delta.get("type") == "input_json_delta" and isinstance(piece, str) and self.size < _MAX_ARGUMENTS:
                self.pieces.append(piece)
                self.size += len(piece)
        elif kind == "content_block_stop" and self.call is not None:
            self.call["done"] = True

    def current(self) -> dict | None:
        if self.call is None:
            return None
        if len(self.pieces) > 1:
            self.pieces = ["".join(self.pieces)]
        return {**self.call, "arguments": self.pieces[0] if self.pieces else ""}


class AntigravityReader:
    """Antigravity CLI (`agy --output-format stream-json`): design tool calls arrive as step_update
    tool events targeting `call_mcp_tool` on the Clipen MCP server."""

    def __init__(self, server: str) -> None:
        self.server = server
        self.call: dict | None = None
        self.arguments = ""

    def feed(self, event: dict) -> None:
        if event.get("event") != "step_update" or not isinstance(event.get("step_update"), dict):
            return
        step = event["step_update"]
        if step.get("step_type") != "tool" or step.get("tool_name") != "call_mcp_tool":
            return
        info = step.get("tool_info")
        params = info.get("parameters") if isinstance(info, dict) else None
        if not isinstance(params, dict) or params.get("ServerName") != self.server:
            return
        tool_name = params.get("ToolName")
        if not isinstance(tool_name, str) or tool_name not in DESIGN_TOOLS:
            return
        encoded = json.dumps(params.get("Arguments") or {}, ensure_ascii=False)
        if len(encoded) > _MAX_ARGUMENTS:
            return
        self.call = {
            "tool": tool_name,
            "call_id": str(step.get("step_index", "")),
            "done": step.get("state") == "DONE",
        }
        self.arguments = encoded

    def current(self) -> dict | None:
        if self.call is None:
            return None
        return {**self.call, "arguments": self.arguments}


def partial_arguments(text: str) -> dict:
    """The top-level fields of a JSON object cut off part way: every complete value, and the string
    being written when it stopped (as far as it got)."""
    found: dict = {}
    size, at = len(text), _space(text, 0)
    if at >= size or text[at] != "{":
        return found
    at += 1
    while True:
        at = _space(text, at)
        while at < size and text[at] == ",":
            at = _space(text, at + 1)
        if at >= size or text[at] != '"':
            return found
        key, at, whole = _string(text, at)
        if not whole:
            return found
        at = _space(text, at)
        if at >= size or text[at] != ":":
            return found
        at = _space(text, at + 1)
        if at >= size:
            return found
        if text[at] == '"':
            value, at, whole = _string(text, at)
            found[key] = value
            if not whole:
                return found
            continue
        try:
            value, end = json.JSONDecoder().raw_decode(text, at)
        except ValueError:
            return found
        if end >= size:
            # A number at the very end may still be growing.
            return found
        found[key] = value
        at = end


def _space(text: str, at: int) -> int:
    while at < len(text) and text[at] in " \t\r\n":
        at += 1
    return at


def _string(text: str, at: int) -> tuple[str, int, bool]:
    """The JSON string opening at text[at]: its value, where it ends, and whether it was closed.
    An escape cut off at the end is left out."""
    index, size = at + 1, len(text)
    while index < size:
        char = text[index]
        if char == '"':
            return json.loads(text[at : index + 1]), index + 1, True
        if char == "\\":
            step = 6 if index + 1 < size and text[index + 1] == "u" else 2
            if index + step > size:
                break
            index += step
            continue
        index += 1
    raw = text[at + 1 : index]
    try:
        return json.loads('"' + raw + '"'), size, False
    except ValueError:
        return "", size, False
