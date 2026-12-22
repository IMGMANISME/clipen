"""One-shot Antigravity CLI (`agy`) agent runner bound to a single Clipen MCP edit session."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Mapping

from .antigravity import (
    _DENY_EXEC_TOOLS,
    _result_payload,
    _stream_events,
    antigravity_environment,
    model_arguments,
    print_argument,
    raise_for_antigravity_failure,
    raise_for_failed_result,
    stream_event_types,
    stream_usage,
)
from .codex import _decode_capture
from .drafting import AntigravityReader
from .editing_agent import _MAX_CAPTURE_BYTES, _PRODUCTION_PROMPT, BoundedEditingAgent, mcp_server_arguments
from .model_selection import selected_model
from .recovery import ProviderUsage

MCP_SERVER = "clipen"


class AntigravityEditingAgent(BoundedEditingAgent):
    """Launch `agy --print=...` bound to a per-attempt Clipen stdio MCP server."""

    provider_id = "antigravity"
    display_name = "Antigravity"
    executable = "agy"

    def provider_environment(self, source: Mapping[str, str] | None) -> dict[str, str]:
        return antigravity_environment(source)

    def command(
        self,
        project_id: str,
        run_id: str,
        workspace: Path,
        output_path: Path,
    ) -> tuple[str, ...]:
        del output_path
        # Bind the per-run Clipen MCP server inside this isolated attempt workspace only.
        agents_dir = workspace / ".agents"
        agents_dir.mkdir(mode=0o700, exist_ok=True)
        mcp_config = {
            "mcpServers": {
                MCP_SERVER: {
                    "command": str(self.python),
                    "args": list(
                        mcp_server_arguments(
                            self.projects_root,
                            project_id,
                            run_id,
                            self.local_runtime,
                            getattr(self, "_language", "zh-TW"),
                            getattr(self, "_effects", ()),
                            phase=getattr(self, "_phase", None),
                        )
                    ),
                }
            }
        }
        (agents_dir / "mcp_config.json").write_text(json.dumps(mcp_config, ensure_ascii=True), encoding="utf-8")
        settings = {
            "permissions": {
                "allow": [f"mcp({MCP_SERVER}/*)"],
                "deny": list(_DENY_EXEC_TOOLS),
            }
        }
        prompt = getattr(self, "_prompt", _PRODUCTION_PROMPT)
        rest = (
            "--output-format",
            "stream-json",
            "--disable-slash-commands",
            "--settings",
            json.dumps(settings, ensure_ascii=True),
            *model_arguments(self.environment, model=selected_model(self.attempt_root, "antigravity")),
        )
        prompt_file = agents_dir / f"prompt-{uuid.uuid4().hex}.md"
        return (str(self.binary), print_argument(prompt, (str(self.binary), *rest), prompt_file), *rest)

    def drafting_reader(self) -> AntigravityReader:
        return AntigravityReader(MCP_SERVER)

    def events_and_usage(self, stdout: bytes) -> tuple[tuple[str, ...], ProviderUsage | None]:
        events = _stream_events(stdout, _MAX_CAPTURE_BYTES)
        return stream_event_types(events), stream_usage(events)

    def closing_message(self, stdout: bytes, final_message: Path) -> str | None:
        del final_message
        result = _result_payload(_stream_events(stdout, _MAX_CAPTURE_BYTES))
        value = None if result is None else result.get("response")
        return value if isinstance(value, str) else None

    def raise_for_failure(self, stdout: bytes, stderr: bytes, returncode: int) -> None:
        events = _stream_events(stdout, _MAX_CAPTURE_BYTES)
        diagnostic = _decode_capture(stderr, "stderr", _MAX_CAPTURE_BYTES)
        if _result_payload(events) is None:
            raise_for_antigravity_failure(returncode, diagnostic)
        raise_for_failed_result(events, diagnostic)
        if returncode != 0:
            raise_for_antigravity_failure(returncode, diagnostic)
