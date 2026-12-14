"""Minimal MCP stdio adapter over Clipen's allowlisted editing tools."""

from __future__ import annotations

import base64
import json
import sys
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Mapping

from clipen.editing import EditAgentTools, ToolResult
from clipen.editing.production_catalog import AGENT_TOOLS
from clipen.editing.tool_receipts import TIMELINE_MUTATIONS
from clipen.projects import ProjectError

_MAX_MESSAGE_BYTES = 1024 * 1024
_MAX_IMAGE_BYTES = 96 * 1024
_MAX_IMAGE_SIZE = (640, 360)
_PROTOCOL_VERSION = "2025-06-18"


def _tool(
    name: str,
    description: str,
    properties: Mapping[str, object],
    required: tuple[str, ...] = (),
) -> dict[str, object]:
    schema: dict[str, object] = {
        "type": "object",
        "properties": dict(properties),
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return {"name": name, "description": description, "inputSchema": schema}


_TOOLS = (
    _tool(
        "get_edit_status",
        "Read the run state, bounded budget, and authoritative user-confirmed edit direction.",
        {},
    ),
    _tool(
        "search_media",
        "Search path-free candidate clips from the current approved material snapshot.",
        {
            "query": {"type": "string", "maxLength": 200},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            "offset": {"type": "integer", "minimum": 0, "maximum": 100000},
        },
    ),
    _tool(
        "inspect_clip",
        "Inspect one candidate's source-bound evidence and up to four local sample images.",
        {"candidate_id": {"type": "string"}},
        ("candidate_id",),
    ),
    _tool(
        "inspect_sequence",
        "Read the current immutable timeline revision: source ranges in seconds and each item's effects "
        "as effect id to parameters. Long films return an outline; then read parts with "
        "track (video, title or audio) and/or from_seconds/to_seconds.",
        {
            "track": {"type": "string", "enum": ["video", "title", "audio"]},
            "from_seconds": {"type": "number", "minimum": 0},
            "to_seconds": {"type": "number", "minimum": 0},
        },
    ),
    _tool(
        "replace_sequence",
        "Build the short style proof from precise in/out ranges inside approved candidates.",
        {
            "clips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "candidate_id": {"type": "string"},
                        "start_offset_seconds": {"type": "number", "minimum": 0},
                        "duration_seconds": {
                            "type": "number",
                            "minimum": 0.75,
                            "maximum": 30,
                        },
                    },
                    "required": [
                        "candidate_id",
                        "start_offset_seconds",
                        "duration_seconds",
                    ],
                    "additionalProperties": False,
                },
                "minItems": 1,
                "maxItems": 180,
            },
            "summary": {"type": "string", "maxLength": 500},
            "reprise_reason": {
                "type": "string",
                "minLength": 1,
                "maxLength": 500,
                "description": "Explicit editorial reason for intentionally repeating a source range as a cold open/callback. Without this, duplicate source ranges are rejected.",
            },
        },
        ("clips", "summary"),
    ),
    _tool(
        "set_clip_effect",
        "Set one semantic effect on an existing media clip; exporters map it safely. Give item_id and parameters "
        "for one clip, or clips for several clips that get the same effect (reframing a whole montage is one call "
        "and one revision).",
        {
            "item_id": {"type": "string"},
            "clips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"item_id": {"type": "string"}, "parameters": {"type": "object"}},
                    "required": ["item_id", "parameters"],
                    "additionalProperties": False,
                },
                "minItems": 1,
                "maxItems": 200,
            },
            "effect_id": {
                "type": "string",
                "enum": [
                    "video.punch_in",
                    "video.slow_push",
                    "video.reframe",
                    "video.speed_ramp",
                ],
            },
            "parameters": {
                "type": "object",
                "description": (
                    "Use {} for safe defaults, or exact numeric keys: "
                    "punch_in {scale,center_x,center_y}; slow_push "
                    "{scale_from,scale_to}; reframe {x,y}; speed_ramp {rate}. "
                    "Footage always fills the film's frame and the overflow is cropped; reframe "
                    "{x,y} picks what stays: x 0 keeps the left edge, 1 the right; y 0 the top, 1 the bottom."
                ),
                "properties": {
                    "scale": {"type": "number", "minimum": 1.01, "maximum": 2},
                    "center_x": {"type": "number", "minimum": 0, "maximum": 1},
                    "center_y": {"type": "number", "minimum": 0, "maximum": 1},
                    "scale_from": {"type": "number", "minimum": 1, "maximum": 2},
                    "scale_to": {"type": "number", "minimum": 1, "maximum": 2},
                    "x": {"type": "number", "minimum": 0, "maximum": 1},
                    "y": {"type": "number", "minimum": 0, "maximum": 1},
                    "rate": {"type": "number", "minimum": 0.25, "maximum": 4},
                },
                "additionalProperties": False,
            },
            "summary": {"type": "string", "maxLength": 500},
        },
        ("effect_id", "summary"),
    ),
    _tool("undo_revision", "Select the parent of the current immutable revision.", {}),
    _tool(
        "finish_edit",
        "Finish this bounded run and freeze its selected final revision, with the change report the person reads: "
        "summary (what this version is now, in plain words), changes (what you changed and why, as a viewer would put it), "
        "notes (one answer per review note the person sent: reference_id, outcome done/partly/not_done/kept, explanation) "
        "and not_done. Anything your tools can do is done before finishing, never left in not_done. not_done and a "
        "partly/not_done note need reason needs_you (detail: what the person must decide or supply) or cannot "
        "(detail: which tool limit stops it). Do not list limits that hold every time, such as not hearing audio.",
        {
            "summary": {"type": "string", "maxLength": 1000},
            "changes": {
                "type": "array",
                "minItems": 1,
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "properties": {
                        "what": {"type": "string", "maxLength": 200},
                        "why": {"type": "string", "maxLength": 300},
                    },
                    "required": ["what", "why"],
                    "additionalProperties": False,
                },
            },
            "notes": {
                "type": "array",
                "maxItems": 40,
                "items": {
                    "type": "object",
                    "properties": {
                        "reference_id": {"type": "string", "maxLength": 160},
                        "outcome": {"enum": ["done", "partly", "not_done", "kept"]},
                        "explanation": {"type": "string", "maxLength": 300},
                        "reason": {"enum": ["needs_you", "cannot"]},
                    },
                    "required": ["reference_id", "outcome", "explanation"],
                    "additionalProperties": False,
                },
            },
            "not_done": {
                "type": "array",
                "maxItems": 10,
                "items": {
                    "type": "object",
                    "properties": {
                        "what": {"type": "string", "maxLength": 200},
                        "reason": {"enum": ["needs_you", "cannot"]},
                        "detail": {"type": "string", "maxLength": 300},
                    },
                    "required": ["what", "reason", "detail"],
                    "additionalProperties": False,
                },
            },
        },
        ("summary", "changes"),
    ),
) + AGENT_TOOLS
_TOOL_NAMES = frozenset(entry["name"] for entry in _TOOLS)

# The same optional compare-and-swap guard applies to every independent tool.
# Tools strip it before domain argument validation; actual revision writes also
# check inside the SQLite transaction.
for _entry in _TOOLS:
    if _entry["name"] in TIMELINE_MUTATIONS:
        _entry["inputSchema"]["properties"]["expected_revision_id"] = {
            "type": "string",
            "pattern": "^editrev_[0-9a-f]{32}$",
            "description": "Current revision guard. A stale value fails without overwriting newer edits.",
        }
        _entry["inputSchema"]["properties"]["mutation_id"] = {
            "type": "string",
            "minLength": 1,
            "maxLength": 160,
            "description": "Unique operation key; reuse with identical arguments only when retrying the same operation.",
        }


class EditingMcpServer:
    """Handle MCP JSON-RPC without exposing a shell, resources, or arbitrary files."""

    def __init__(self, tools: EditAgentTools, names: frozenset[str] | None = None) -> None:
        self.tools = tools
        # A new film's turn sees only its own tools; None keeps every tool (revisions, tests).
        self.names = _TOOL_NAMES if names is None else _TOOL_NAMES & names

    def start(self) -> None:
        self.tools.activate()

    def handle(self, message: object) -> dict[str, object] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        identifier = message.get("id")
        method = message.get("method")
        if not isinstance(method, str):
            return self._error(identifier, -32600, "Invalid Request")
        if identifier is None:
            return None
        params = message.get("params", {})
        if method == "initialize":
            return self._result(
                identifier,
                {
                    "protocolVersion": _PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "clipen-editing", "version": "0.1.0"},
                    "instructions": (
                        "Start with get_edit_status. For skill_production read the frozen "
                        "SKILL.md through read_production_skill and explore authorized sources. "
                        "You decide the workflow; keep source media immutable and inspect results."
                    ),
                },
            )
        if method == "ping":
            return self._result(identifier, {})
        if method == "tools/list":
            entries = deepcopy([tool for tool in _TOOLS if tool["name"] in self.names])
            for entry in entries:
                if entry["name"] in TIMELINE_MUTATIONS:
                    # Rebind instead of extending: tools may share one required
                    # list, and duplicates make the schema invalid for strict providers.
                    required = entry["inputSchema"].get("required", [])
                    entry["inputSchema"]["required"] = required + [
                        k for k in ("expected_revision_id", "mutation_id") if k not in required
                    ]
            return self._result(identifier, {"tools": entries})
        if method == "tools/call":
            return self._call_tool(identifier, params)
        return self._error(identifier, -32601, "Method not found")

    def _call_tool(self, identifier: object, params: object) -> dict[str, object]:
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return self._error(identifier, -32602, "Invalid params")
        if params["name"] not in self.names:
            # Only listed tools reach Clipen, even if the model guesses another name.
            return self._error(identifier, -32602, "Unknown tool")
        arguments = params.get("arguments", {})
        try:
            result = self.tools.call(params["name"], arguments)
        except ProjectError as error:
            return self._result(
                identifier,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"error": error.code, "message": error.message},
                                ensure_ascii=False,
                            ),
                        }
                    ],
                    "isError": True,
                },
            )
        except (TypeError, ValueError) as error:
            return self._result(
                identifier,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"error": "agent_input_invalid", "message": str(error)},
                                ensure_ascii=False,
                            ),
                        }
                    ],
                    "isError": True,
                },
            )
        except Exception as error:
            # One failing tool must not end the server: the model would lose every tool for the rest of the turn.
            code = getattr(error, "code", None)
            return self._result(
                identifier,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "error": code if isinstance(code, str) else "tool_failed",
                                    "message": "這個工具執行失敗；請先用 get_edit_status 確認目前版本，再換個做法。",
                                },
                                ensure_ascii=False,
                            ),
                        }
                    ],
                    "isError": True,
                },
            )
        return self._result(identifier, self._content(result))

    @staticmethod
    def _content(result: ToolResult) -> dict[str, object]:
        content: list[dict[str, object]] = [{"type": "text", "text": json.dumps(result.payload, ensure_ascii=False)}]
        for path in result.images:
            encoded = _bounded_image(path)
            if encoded is None:
                continue
            data, mime = encoded
            content.append(
                {
                    "type": "image",
                    "data": base64.b64encode(data).decode("ascii"),
                    "mimeType": mime,
                }
            )
        return {"content": content, "isError": False}

    @staticmethod
    def _result(identifier: object, value: object) -> dict[str, object]:
        return {"jsonrpc": "2.0", "id": identifier, "result": value}

    @staticmethod
    def _error(identifier: object, code: int, message: str) -> dict[str, object]:
        return {
            "jsonrpc": "2.0",
            "id": identifier,
            "error": {"code": code, "message": message},
        }


def _bounded_image(path: Path) -> tuple[bytes, str] | None:
    """Encode a model-readable thumbnail without modifying the evidence artifact."""

    try:
        from PIL import Image

        with Image.open(path) as source:
            image = source.convert("RGB")
            for size in (_MAX_IMAGE_SIZE, (480, 270), (320, 180)):
                image.thumbnail(size, Image.Resampling.LANCZOS)
                for quality in (76, 60, 44):
                    output = BytesIO()
                    image.save(output, "JPEG", quality=quality, optimize=True)
                    data = output.getvalue()
                    if len(data) <= _MAX_IMAGE_BYTES:
                        return data, "image/jpeg"
            return None
    except (ImportError, OSError, ValueError):
        try:
            if path.stat().st_size > _MAX_IMAGE_BYTES:
                return None
            data = path.read_bytes()
        except OSError:
            return None
        suffix = path.suffix.lower()
        mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else "image/png"
        return data, mime


def run_stdio(
    server: EditingMcpServer,
    source: BinaryIO | None = None,
    destination: BinaryIO | None = None,
) -> int:
    """Serve newline-delimited MCP messages with a strict input bound."""

    input_stream = source or sys.stdin.buffer
    output_stream = destination or sys.stdout.buffer
    server.start()
    for raw in input_stream:
        if len(raw) > _MAX_MESSAGE_BYTES:
            response = server._error(None, -32600, "Message too large")
        else:
            try:
                message = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError):
                response = server._error(None, -32700, "Parse error")
            else:
                try:
                    response = server.handle(message)
                except Exception:
                    # Never end the server over one message: the model would lose every tool for the turn.
                    identifier = message.get("id") if isinstance(message, dict) else None
                    response = server._error(identifier, -32603, "Internal error")
        if response is not None:
            output_stream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            output_stream.flush()
    return 0
