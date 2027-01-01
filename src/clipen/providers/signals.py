"""What an AI's program says of itself while it works: whether it thinks, writes, waits for a tool, or was turned away and tries
again. Read from its own stream as it comes, so the page can tell work from a halt; no AI is asked anything for it."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone

# Pieces of messages that arrive whole later: read here and not kept.
_PIECES = (b'"type":"stream_event"', b'"subtype":"thinking_tokens"')
_LONGEST = 160
# Codex says when it has to connect again and not when it has: it gives a try up in half this time, so one that holds this long holds.
_CONNECTED = 30


class Signals:
    """doing: "asking" (sent, nothing back yet), "thinking", "writing", "tool", "retrying", "over"."""

    def __init__(self):
        self._lock = threading.Lock()
        self.began = self.at = self.since = time.time()
        self._clock, self._ran = time.monotonic(), None
        self.doing, self.tool, self.said, self.ran = "asking", None, None, None
        self.retry, self.retries, self.limited = None, 0, 0
        self.windows, self.windows_at = None, None
        self.speaks = False  # Whether it tells of its thinking as it goes: one that does not is quiet for minutes and well.
        self.longest = self.quiet = 0.0  # The second leaves out the time it waits for a tool.
        self._usage, self._now = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}, {}

    def line(self, raw):
        """One line of the stream. Whether it is worth keeping."""
        try:
            event = json.loads(raw)
        except ValueError:
            return True
        if isinstance(event, dict):
            with self._lock:
                now = time.time()
                if self.doing != "tool":
                    self.quiet = max(self.quiet, now - self.at)
                self.longest, self.at = max(self.longest, now - self.at), now
                try:
                    (self._claude if event.get("type") in _CLAUDE else self._agy if "event" in event else self._codex)(event)
                except (AttributeError, KeyError, TypeError, ValueError):
                    pass  # A shape nobody knows: that there was a sign is all it tells.
        begins = raw[:200].replace(b" ", b"")
        return not any(piece in begins for piece in _PIECES)

    def ended(self):
        """Its program said the last it had to say."""
        with self._lock:
            self._ran = time.monotonic() - self._clock

    def over_for(self):
        """Seconds since it said that it is done; 0 while it is not."""
        with self._lock:
            return time.time() - self.at if self.doing == "over" else 0.0

    def _turn(self, doing, tool=None):
        if (doing, tool) != (self.doing, self.tool):
            self.doing, self.tool, self.since = doing, tool, self.at
        if doing != "retrying":
            self.retry = None

    def _claude(self, event):
        kind = event["type"]
        if kind == "stream_event":
            self._piece(event["event"])
        elif kind == "system":
            sub = event.get("subtype")
            if sub == "init":
                self.ran = event.get("model")
            elif sub == "status" and event.get("status") == "requesting":
                self._turn("asking")
            elif sub == "thinking_tokens":
                self.speaks = True
                self._turn("thinking")
            elif sub == "api_retry":
                self._turn("retrying")
                self.retries += 1
                limited = event.get("error_status") == 429 or event.get("error") == "rate_limit"
                self.limited += limited
                self.retry = {"attempt": event.get("attempt"), "most": event.get("max_retries"), "again_at": self.at + (event.get("retry_delay_ms") or 0) / 1000, "why": "limit" if limited else "busy" if event.get("error_status") in (529, 503) else "network"}
        elif kind == "assistant":
            message = event.get("message") or {}
            self._spent(message.get("usage"))
            for block in message.get("content") or ():
                if block.get("type") == "tool_use":
                    self._turn("tool", str(block.get("name", "")).rsplit("__", 1)[-1])
                elif block.get("type") == "text":
                    self._say(block.get("text"))
        elif kind == "user":
            self._turn("asking")
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            if isinstance(info.get("unifiedWindows"), dict):
                self.windows, self.windows_at = info["unifiedWindows"], self.at
        elif kind == "result":
            self._turn("over")

    def _piece(self, one):
        kind = one.get("type")
        if kind == "message_start":
            self.speaks = True
            self._close()
            self._now = dict((one.get("message") or {}).get("usage") or {})
            self._turn("thinking")
        elif kind == "content_block_start":
            self._turn("thinking" if "thinking" in (one.get("content_block") or {}).get("type", "") else "writing")
        elif kind == "message_delta":
            self._now |= {k: v for k, v in (one.get("usage") or {}).items() if v is not None}
        elif kind == "message_stop":
            self._close()

    def _spent(self, usage):
        # Without the pieces every message says what it took; with them it was counted there.
        if usage and not self.speaks:
            self._close()
            self._now = dict(usage)

    def _close(self):
        now, self._now = self._now, {}
        for k, v in _counted(now).items():
            self._usage[k] += v

    def _codex(self, event):
        kind, item = event.get("type", ""), event.get("item") or {}
        if kind == "error":
            text = str(event.get("message", ""))
            if "econnect" in text or "retry" in text.lower():
                self._turn("retrying")
                self.retries += 1
                which = re.search(r"(\d+)/(\d+)", text)
                self.retry = {"attempt": int(which[1]) if which else None, "most": int(which[2]) if which else None, "again_at": None, "why": "limit" if "limit" in text.lower() or "429" in text else "network"}
        elif kind == "turn.started":
            self._turn("thinking")
        elif kind in ("item.started", "item.updated") and item.get("type") in ("mcp_tool_call", "command_execution", "web_search"):
            self._turn("tool", item.get("tool") or item.get("type"))
        elif kind == "item.completed":
            if item.get("type") == "agent_message":
                self._say(item.get("text"))
            self._turn("thinking")
        elif kind in ("turn.completed", "turn.failed"):
            if isinstance(event.get("usage"), dict):
                self._usage = {k: int(event["usage"].get(k) or 0) for k in self._usage}
            self._turn("over")

    def _agy(self, event):
        step = event.get("step_update")
        if isinstance(step, dict):
            info = step.get("tool_info") if isinstance(step.get("tool_info"), dict) else {}
            going = step.get("step_type") == "tool" and step.get("state") == "ACTIVE" and "output" not in info
            self._turn("tool" if going else "thinking", ((info.get("parameters") or {}).get("ToolName") or step.get("tool_name")) if going else None)
        elif event.get("event") == "result":
            self._turn("over")
        else:
            self._turn("thinking")

    def _say(self, text):
        """What it says to the person between its steps, which it means to be read; never what it thinks."""
        text = " ".join(str(text or "").split())
        if text and not text.startswith(("{", "[")):
            self.said = text[:_LONGEST]

    def now(self):
        """For the page: what it does, since when, and when it last gave a sign."""
        with self._lock:
            if self.doing == "retrying" and self.retry and not self.retry["again_at"] and time.time() - self.at > _CONNECTED:
                self._turn("thinking")
            return {
                "doing": self.doing,
                "since": _iso(self.since),
                "at": _iso(self.at),
                "speaks": self.speaks,
                **({"tool": self.tool} if self.tool else {}),
                **({"said": self.said} if self.said else {}),
                **({"retry": {**self.retry, "again_at": _iso(self.retry["again_at"])}} if self.retry else {}),
            }

    def told(self):
        """For the record of a round, also one that was cut off."""
        with self._lock:
            quiet = max(self.longest, time.time() - self.at if self.doing != "over" else 0)
            silent = max(self.quiet, time.time() - self.at if self.doing not in ("over", "tool") else 0)
            usage = {k: v + _counted(self._now).get(k, 0) for k, v in self._usage.items()}
            return {
                "last_sign": _iso(self.at),
                "was": self.doing,
                "longest_without_a_sign": round(quiet),
                "longest_silence": round(silent, 1),
                # Of its program alone: the seconds since 1970 it was started at, and how long it ran.
                "ran_from": round(self.began, 2),
                "ran_for": round(time.monotonic() - self._clock if self._ran is None else self._ran, 2),
                "retries": self.retries,
                "turned_away_for_the_limit": self.limited,
                **({"usage": usage} if any(usage.values()) else {}),
                **({"ran": self.ran} if self.ran else {}),
                **({"windows": self.windows, "windows_at": _iso(self.windows_at)} if self.windows else {}),
            }


_CLAUDE = {"system", "assistant", "user", "result", "stream_event", "rate_limit_event"}


def _counted(usage):
    """What one of Claude's messages took, as a run counts it."""
    if not usage:
        return {}
    read = int(usage.get("cache_read_input_tokens") or 0)
    return {
        "input_tokens": int(usage.get("input_tokens") or 0) + int(usage.get("cache_creation_input_tokens") or 0) + read,
        "cached_input_tokens": read,
        "output_tokens": int(usage.get("output_tokens") or 0),
    }


def _iso(at):
    return None if at is None else datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="milliseconds")
