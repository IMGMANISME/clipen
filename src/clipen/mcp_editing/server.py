"""Minimal MCP stdio server over a list of tools: what is listed can be called, and nothing else."""

from __future__ import annotations

import base64
import json
import sys
from copy import deepcopy
from io import BytesIO
from typing import BinaryIO, Mapping, Sequence

from clipen.projects import ProjectError

_MAX_MESSAGE_BYTES = 1024 * 1024
_PICTURE_BYTES = 400 * 1024
_PROTOCOL_VERSION = "2025-06-18"


def _with_types(schema: object) -> None:
    """A choice of words says that it is text: some AIs' programs drop a field whose type is not written out."""
    if isinstance(schema, dict):
        if isinstance(schema.get("enum"), list) and "type" not in schema:
            if all(isinstance(value, str) for value in schema["enum"]):
                schema["type"] = "string"
        for value in schema.values():
            _with_types(value)
    elif isinstance(schema, list):
        for value in schema:
            _with_types(value)


class EditingMcpServer:
    """Handle MCP JSON-RPC without exposing a shell, resources, or arbitrary files."""

    def __init__(self, tools, listed: Sequence[Mapping[str, object]], name: str, instructions: str) -> None:
        """tools.activate() is called once; tools.call(name, arguments) answers with a payload and pictures (ToolResult)."""
        self.tools = tools
        self.name, self.instructions = name, instructions
        self.listed = deepcopy(list(listed))
        for entry in self.listed:
            _with_types(entry["inputSchema"])
        self.names = frozenset(entry["name"] for entry in self.listed)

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
                    "serverInfo": {"name": self.name, "version": "0.1.0"},
                    "instructions": self.instructions,
                },
            )
        if method == "ping":
            return self._result(identifier, {})
        if method == "tools/list":
            return self._result(identifier, {"tools": self.listed})
        if method == "tools/call":
            return self._call_tool(identifier, params)
        return self._error(identifier, -32601, "Method not found")

    def _call_tool(self, identifier: object, params: object) -> dict[str, object]:
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return self._error(identifier, -32602, "Invalid params")
        if params["name"] not in self.names:
            # Only listed tools reach Clipen, even if the model guesses another name.
            return self._error(identifier, -32602, "Unknown tool")
        try:
            result = self.tools.call(params["name"], params.get("arguments", {}))
        except ProjectError as error:
            return self._refused(identifier, error.code, error.message)
        except (TypeError, ValueError) as error:
            return self._refused(identifier, "agent_input_invalid", str(error))
        except Exception as error:
            # One failing tool must not end the server: the model would lose every tool for the rest of the turn.
            code = getattr(error, "code", None)
            return self._refused(
                identifier, code if isinstance(code, str) else "tool_failed", "這個工具執行失敗；換個做法再試。"
            )
        return self._result(identifier, self._content(result))

    def _refused(self, identifier: object, code: str, message: str) -> dict[str, object]:
        text = json.dumps({"error": code, "message": message}, ensure_ascii=False)
        return self._result(identifier, {"content": [{"type": "text", "text": text}], "isError": True})

    @staticmethod
    def _content(result) -> dict[str, object]:
        """The pictures are pages of many small ones, so they come as large as they were made."""
        from PIL import Image

        # No spaces between JSON tokens: every tool result stays in the turn's context.
        text = json.dumps(result.payload, ensure_ascii=False, separators=(",", ":"))
        content: list[dict[str, object]] = [{"type": "text", "text": text}]
        for path in result.images:
            with Image.open(path) as source:
                page = source.convert("RGB")
            for quality in (84, 70, 55, 40):
                output = BytesIO()
                page.save(output, "JPEG", quality=quality, optimize=True)
                if output.tell() <= _PICTURE_BYTES:
                    break
            data = base64.b64encode(output.getvalue()).decode("ascii")
            content.append({"type": "image", "data": data, "mimeType": "image/jpeg"})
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
