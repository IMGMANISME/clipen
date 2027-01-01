"""Model-free checks, process environment, and schema-bound adapter for the Antigravity CLI (`agy`)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Mapping

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from . import seen_pictures
from .codex import (
    _MAX_CAPTURE_BYTES,
    _MAX_RESULT_BYTES,
    _WINDOWS,
    SERVER,
    CodexAttempt,
    CodexAttemptResult,
    CodexExecAdapter,
    _decode_capture,
    _inside,
    _isolated_workspace,
    _load_output_schema,
    _provider_environment,
    _workspace_file,
    lighter,
    user_home,
)
from .errors import (
    ProviderAuthenticationError,
    ProviderNetworkError,
    ProviderPermissionError,
    ProviderPicturesUnseen,
    ProviderProtocolError,
    ProviderUnavailable,
    ProviderUsageLimitError,
    says_connection_lost,
    says_offline,
)
from .model_selection import offered, selected_model
from .recovery import ProviderUsage
from .windows import COMMAND_LINE_LIMIT, command_line_length

# Flags the bounded editing and exec attempts depend on.
REQUIRED_FLAGS = (
    "--print",
    "--output-format",
    "--json-schema",
    "--disable-slash-commands",
    "--settings",
    "--model",
    "--effort",
)
_PROBE_TIMEOUT_SECONDS = 25
_ANTIGRAVITY_ENVIRONMENT = frozenset({"GEMINI_API_KEY", "GOOGLE_API_KEY"})
_ANTIGRAVITY_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
_ANTIGRAVITY_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}")
_EFFORT_NAME = re.compile(r"(.+?)-(minimal|low|medium|high|x-?high|max)")
_HEAVY_NAME = re.compile(r"(.+)-(?:x-?high|high|max)")
# Deny every built-in mutating, shell, browser, network and orchestration tool during Clipen runs.
_DENY_EXEC_TOOLS = (
    "run_command(*)",
    "write_to_file(*)",
    "replace_file_content(*)",
    "multi_replace_file_content(*)",
    "sed_file(*)",
    "notebook_edit(*)",
    "notebook_execution(*)",
    "open_browser_url(*)",
    "browser_subagent(*)",
    "browser_click_element(*)",
    "browser_drag_pixel_to_pixel(*)",
    "browser_get_dom(*)",
    "browser_get_network_request(*)",
    "browser_input(*)",
    "browser_list_network_requests(*)",
    "browser_mouse_down(*)",
    "browser_mouse_up(*)",
    "browser_move_mouse(*)",
    "browser_press_key(*)",
    "browser_refresh_page(*)",
    "browser_resize_window(*)",
    "browser_scroll(*)",
    "browser_scroll_dom(*)",
    "browser_select_option(*)",
    "capture_browser_console_logs(*)",
    "capture_browser_screenshot(*)",
    "click_browser_pixel(*)",
    "execute_browser_javascript(*)",
    "list_browser_pages(*)",
    "read_browser_page(*)",
    "search_web(*)",
    "read_url_content(*)",
    "generate_image(*)",
    "invoke_subagent(*)",
    "define_subagent(*)",
    "run_workflow(*)",
    "schedule(*)",
)
# The same by the names its rules have had since: https://antigravity.google/docs/cli/permissions
_DENY_ACTIONS = ("command(*)", "unsandboxed(*)", "write_file(*)", "read_url(*)", "execute_url(*)")


def confined(workspace: Path, *, server: str | None = None, web_search: bool = False) -> str:
    """Its settings for one run (--settings). It reads in the folder it works in and nowhere else: left to itself it goes by its
    mode `auto`, in which it opens any file without asking. Asked for by name, what needs a yes is refused, since nobody is there."""
    allow = [f"read_file({workspace})", *([f"mcp({server}/*)"] if server else []), *(["search_web(*)"] if web_search else [])]
    settings = {
        "agentMode": "",
        "toolPermission": "request-review",
        "allowNonWorkspaceAccess": False,
        # Its search needs no page reading: Clipen reads the pages it names.
        "permissions": {"allow": allow, "deny": [*(t for t in _DENY_EXEC_TOOLS if not (web_search and t == "search_web(*)")), *_DENY_ACTIONS]},
    }
    return json.dumps(settings, ensure_ascii=True)


_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE.sub("", text).replace("\r", "\n")


def antigravity_preferences(environment: Mapping[str, str] | None = None) -> tuple[str | None, str | None]:
    """The `model` and `effort` from the user's Antigravity CLI settings, if any."""
    home = user_home(environment)
    if home is None:
        return None, None
    path = home / ".gemini" / "antigravity-cli" / "settings.json"
    try:
        if path.stat().st_size > 1024 * 1024:
            return None, None
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    if not isinstance(settings, dict):
        return None, None
    model = settings.get("model")
    effort = settings.get("effort") or settings.get("effortLevel")
    return (
        model if isinstance(model, str) and _ANTIGRAVITY_MODEL.fullmatch(model) else None,
        effort if effort in _ANTIGRAVITY_EFFORTS else None,
    )


def named_effort(model: str | None) -> str | None:
    """How hard a model thinks, where its name says so: "-high" of gemini-4-neon-high."""
    found = _EFFORT_NAME.fullmatch(model or "")
    return found[2].replace("x-high", "xhigh") if found else None


def effort_names(model: str | None, models: list[str]) -> dict[str, str]:
    """{effort: the model of that name} for the one model that is had under several names, from least to most."""
    this = _EFFORT_NAME.fullmatch(model or "")
    if not this:
        return {}
    same = {named_effort(m): m for m in models if (one := _EFFORT_NAME.fullmatch(m)) and one[1] == this[1]}
    return {effort: same[effort] for effort in offered(same)}


def model_arguments(environment: Mapping[str, str] | None = None, *, model: str | None = None) -> tuple[str, ...]:
    configured, effort = antigravity_preferences(environment)
    if named_effort(model):
        # Chosen in Clipen under a name that says how hard it thinks; a setting of another day does not go against it.
        effort = None
    model = model or configured
    return (*(("--model", model) if model else ()), *(("--effort", effort) if effort else ()))


def print_argument(prompt: str, rest: tuple[str, ...], prompt_file: Path) -> str:
    """`--print=<prompt>`, or on Windows, when the command line would pass its 32,767-character
    limit, a short instruction to read the prompt from a file in the attempt workspace."""
    argument = f"--print={prompt}"
    # One argument has a limit elsewhere too (128 KB on Linux); a turn's instructions can come near it.
    if len(argument.encode()) < 120_000 and (
        not _WINDOWS or command_line_length((*rest, argument)) <= COMMAND_LINE_LIMIT
    ):
        return argument
    prompt_file.write_text(prompt, encoding="utf-8")
    return (
        f"--print=Your complete instructions are in the file {prompt_file}. "
        "Read the whole file with view_file before anything else, then follow it exactly."
    )


def antigravity_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    inherited = os.environ if source is None else source
    environment = _provider_environment(inherited)
    environment.update({key: value for key, value in inherited.items() if key in _ANTIGRAVITY_ENVIRONMENT})
    return environment


def parse_models_output(raw: str) -> list[dict[str, str]]:
    """Parse `agy models` stdout (`<id>  <Display Name>` per line) into model descriptors."""
    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in _strip_ansi(raw).splitlines():
        stripped = line.strip()
        if not stripped or "Fetching available models" in stripped:
            continue
        parts = re.split(r"\t+|\s{2,}", stripped, maxsplit=1)
        model_id = parts[0].strip()
        if not model_id or not _ANTIGRAVITY_MODEL.fullmatch(model_id) or model_id in seen:
            continue
        seen.add(model_id)
        name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else model_id
        models.append({"id": model_id, "name": name})
    return models


def _parse_iso_epoch(value: object) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(value) if value > 0 else None
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    epoch = round(parsed.timestamp())
    return epoch if epoch > 0 else None


def parse_usage_json(raw: str) -> dict | None:
    """Parse `agy usage --json` output into raw quota groups."""
    cleaned = _strip_ansi(raw).strip()
    start = cleaned.find("{")
    if start < 0:
        return None
    try:
        payload = json.loads(cleaned[start:])
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or payload.get("status") != "SUCCESS":
        return None
    command = payload.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return None
    return {"groups": groups}


def quota_for_model(usage_data: dict | None, model_id: str | None) -> dict | None:
    """Turn parsed `agy usage --json` groups into Clipen's live quota structure for the active model."""
    if not isinstance(usage_data, dict):
        return None
    groups = usage_data.get("groups")
    if not isinstance(groups, list) or not groups:
        return None
    # A group that names the model's own maker (claude, gpt, gemini or one that comes later) is the one.
    maker = re.match(r"[a-z]{3,}", (model_id or "").lower())
    selected = next(
        (g for g in groups if maker and isinstance(g, dict) and maker[0] in str(g.get("name") or "").lower()), None
    )
    wants_third_party = bool(maker and maker[0] != "gemini")
    for group in groups if selected is None else ():
        if not isinstance(group, dict):
            continue
        name = str(group.get("name") or "").lower()
        ids = [str(b.get("id") or "") for b in group.get("buckets") or () if isinstance(b, dict)]
        is_third_party = "claude" in name or "gpt" in name or any(one.startswith("3p-") for one in ids)
        if is_third_party == wants_third_party:
            selected = group
            break
    if len(groups) == 1:
        selected = groups[0]
    elif maker is None:
        selected = None  # The plan holds several, and nothing says which of them is drawn on.
    buckets = selected.get("buckets") if isinstance(selected, dict) else None
    if not isinstance(buckets, list):
        return None
    from .account import percent

    windows: list[dict] = []
    by_window = {}
    for bucket in buckets:
        if not isinstance(bucket, dict):
            continue
        frac = bucket.get("remaining_fraction")
        if not isinstance(frac, (int, float)) or isinstance(frac, bool):
            continue
        clamped = max(0.0, min(1.0, float(frac)))
        resets_at = _parse_iso_epoch(bucket.get("reset_time"))
        win = bucket.get("window")
        kind = "five_hour" if win == "5h" else "weekly" if win == "weekly" else "other"
        # A group has one limit of each length, which its models share (gemini-5h); should it tell of more, that one counts, and
        # else the one with the least left.
        shared = re.fullmatch(r"(gemini|3p)-(5h|weekly)", str(bucket.get("id") or "")) is not None
        if kind not in by_window or (shared, -clamped) > by_window[kind][0]:
            by_window[kind] = (shared, -clamped), {"kind": kind, **percent((1.0 - clamped) * 100), "resets_at": resets_at}
    # Show 5-hour limit first (primary pill), then weekly limit, matching Codex's order.
    for kind in ("five_hour", "weekly", "other"):
        if kind in by_window:
            windows.append(by_window[kind][1])
    if not windows:
        return None
    return {"source": "live", "plan": None, "windows": windows, "limited": any(left == 0 for (_, left), _ in by_window.values())}


def _short_diagnostic(diagnostic: str) -> str | None:
    """Extract a concise, human-readable failure reason from Antigravity diagnostics."""
    for line in diagnostic.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        marker = "AGY_ERROR:"
        if marker in stripped:
            raw_json = stripped.split(marker, 1)[1].strip()
            try:
                payload = json.loads(raw_json)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                for key in ("short_error", "error", "message"):
                    value = payload.get(key)
                    if isinstance(value, str) and value.strip():
                        return " ".join(value.split())[:200]
    for line in diagnostic.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("error:"):
            stripped = stripped[6:].strip()
        if stripped:
            return " ".join(stripped.split())[:200]
    return None


def raise_for_antigravity_failure(returncode: int, diagnostic: str) -> None:
    text = diagnostic.lower()
    if says_offline(text):
        raise ProviderNetworkError("Antigravity could not reach its service")
    if any(
        marker in text
        for marker in (
            "not logged in",
            "unauthenticated",
            "authentication",
            "invalid api key",
            "login required",
            "please log in",
            "oauth",
            "401",
        )
    ):
        raise ProviderAuthenticationError("Antigravity login is missing or no longer valid")
    if any(
        marker in text
        for marker in (
            "usage limit",
            "rate limit",
            "rate_limit",
            "quota",
            "resource_exhausted",
            "limit reached",
            "429",
        )
    ):
        raise ProviderUsageLimitError("Antigravity account usage limit prevented this attempt")
    if says_connection_lost(text):
        raise ProviderNetworkError("Antigravity could not reach its service")
    if "permission denied" in text or "operation not permitted" in text:
        raise ProviderPermissionError("Antigravity permission confinement failed")
    detail = _short_diagnostic(diagnostic)
    if detail:
        raise ProviderProtocolError(detail)
    raise ProviderProtocolError(f"Antigravity attempt exited with code {returncode}")


@dataclass(frozen=True, slots=True)
class AntigravityProbeResult:
    version: str
    authenticated: bool
    missing_flags: tuple[str, ...]

    @property
    def supports_bounded_attempts(self) -> bool:
        return not self.missing_flags

    @property
    def available(self) -> bool:
        return self.authenticated and self.supports_bounded_attempts


class AntigravityCliAdapter:
    """Inspect the local Antigravity CLI (`agy`) without contacting a model."""

    def __init__(self, binary: str | Path | None = None, environment: Mapping[str, str] | None = None) -> None:
        selected = str(binary) if binary is not None else shutil.which("agy")
        if not selected:
            raise ProviderUnavailable("Antigravity CLI (`agy`) is not installed or not on PATH")
        candidate = Path(selected).resolve(strict=True)
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            raise ProviderUnavailable("Antigravity CLI is not an executable regular file")
        self.binary = candidate
        self.environment = antigravity_environment(environment)

    def _probe_command(
        self, *arguments: str, timeout: float = _PROBE_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                (str(self.binary), *arguments),
                env=self.environment,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ProviderUnavailable("Antigravity CLI probe failed") from error

    def version(self) -> str:
        completed = self._probe_command("--version")
        if completed.returncode != 0:
            raise ProviderUnavailable("Antigravity CLI version probe failed")
        version = _strip_ansi(_decode_capture(completed.stdout, "version output", 256)).strip()
        if not version:
            raise ProviderProtocolError("Antigravity CLI returned an invalid version string")
        return version

    def missing_flags(self) -> tuple[str, ...]:
        completed = self._probe_command("--help")
        if completed.returncode != 0:
            raise ProviderUnavailable("Antigravity CLI capability probe failed")
        help_text = _decode_capture(completed.stdout + completed.stderr, "help output")
        return tuple(flag for flag in REQUIRED_FLAGS if flag not in help_text)

    def usage_data(self, timeout: float = _PROBE_TIMEOUT_SECONDS) -> dict | None:
        completed = self._probe_command("usage", "--json", timeout=timeout)
        if completed.returncode != 0:
            return None
        try:
            raw = _decode_capture(completed.stdout, "usage output", 256 * 1024)
        except ProviderProtocolError:
            return None
        return parse_usage_json(raw)

    def models(self, timeout: float = _PROBE_TIMEOUT_SECONDS) -> list[dict[str, str]]:
        completed = self._probe_command("models", timeout=timeout)
        if completed.returncode != 0:
            return []
        try:
            raw = _decode_capture(completed.stdout, "models output", 256 * 1024)
        except ProviderProtocolError:
            return []
        return parse_models_output(raw)

    def authenticated(self) -> bool:
        if self.environment.get("GEMINI_API_KEY") or self.environment.get("GOOGLE_API_KEY"):
            return True
        return self.usage_data() is not None

    def probe(self) -> AntigravityProbeResult:
        return AntigravityProbeResult(self.version(), self.authenticated(), self.missing_flags())


def signed_in_quietly(binary: str | Path, environment: Mapping[str, str] | None = None) -> bool:
    """Whether the program itself says it is signed in, without asking its maker's service. An older one cannot say: then no."""
    try:
        cli = AntigravityCliAdapter(binary, environment)
        if not re.search(r"^\s*login\b", _decode_capture(cli._probe_command("--help").stdout, "help output"), re.MULTILINE):
            return False
        return cli._probe_command("login", "--status").returncode == 0
    except (OSError, ProviderUnavailable, ProviderProtocolError):
        return False


def _stream_events(stdout: bytes, limit: int = _MAX_CAPTURE_BYTES) -> list[dict]:
    if len(stdout) > limit:
        raise ProviderProtocolError("Antigravity stream-json output exceeded the capture limit")
    events: list[dict] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped or not stripped.startswith(b"{"):
            continue
        try:
            event = json.loads(stripped)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ProviderProtocolError("Antigravity stream contained invalid JSON") from error
        if not isinstance(event, dict):
            raise ProviderProtocolError("Antigravity stream events must be objects")
        # Strip large tool outputs so memory stays bounded on long multi-preview runs.
        if event.get("event") == "step_update" and isinstance(event.get("step_update"), dict):
            step = event["step_update"]
            if step.get("step_type") == "tool" and isinstance(step.get("tool_info"), dict):
                info = step["tool_info"]
                slim = {k: v for k, v in info.items() if k != "output"}
                event = {**event, "step_update": {**step, "tool_info": slim}}
        events.append(event)
    return events


def stream_event_types(events: list[dict]) -> tuple[str, ...]:
    types: list[str] = []
    for event in events:
        kind = event.get("event")
        if not isinstance(kind, str) or not kind:
            continue
        if kind == "step_update" and isinstance(event.get("step_update"), dict):
            step_type = event["step_update"].get("step_type")
            types.append(f"{kind}.{step_type}" if isinstance(step_type, str) and step_type else kind)
        elif kind == "result" and isinstance(event.get("result"), dict):
            status = event["result"].get("status")
            types.append(f"{kind}.{status}" if isinstance(status, str) and status else kind)
        else:
            types.append(kind)
    return tuple(types)


def _result_payload(events: list[dict]) -> dict | None:
    for event in reversed(events):
        if event.get("event") == "result" and isinstance(event.get("result"), dict):
            return event["result"]
    return None


def stream_usage(events: list[dict]) -> ProviderUsage | None:
    """Antigravity reports non-cached input_tokens and cache_read_tokens separately."""
    result = _result_payload(events)
    reported = None if result is None else result.get("usage")
    if not isinstance(reported, dict):
        return None
    try:
        fresh = int(reported.get("input_tokens", 0))
        cached = int(reported.get("cache_read_tokens", 0))
        output = int(reported.get("output_tokens", 0)) + int(reported.get("thinking_tokens", 0))
        return ProviderUsage(
            input_tokens=fresh + cached,
            cached_input_tokens=cached,
            output_tokens=output,
        )
    except (TypeError, ValueError) as error:
        raise ProviderProtocolError("Antigravity usage data was malformed") from error


def raise_for_failed_result(events: list[dict], diagnostic: str = "") -> None:
    result = _result_payload(events)
    if result is None or result.get("status") == "SUCCESS":
        return
    message = "\n".join(str(part) for part in (result.get("error"), result.get("response"), diagnostic) if part)
    raise_for_antigravity_failure(1, message)


class AntigravityExecAdapter(CodexExecAdapter):
    """Run one schema-bound Antigravity attempt with the same receipts and validation as Codex."""

    provider_id = "antigravity"
    display_name = "Antigravity"

    def __init__(
        self,
        attempt_root: Path,
        binary: str | Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self._attempt_root = _isolated_workspace(attempt_root)
        cli = AntigravityCliAdapter(binary, environment)
        self._cli = cli
        self._binary = cli.binary
        self._environment = cli.environment

    def version(self) -> str:
        return self._cli.version()

    def probe(self) -> AntigravityProbeResult:
        """Check the local CLI and login without contacting a model."""
        return self._cli.probe()

    def command(self, attempt: CodexAttempt, output_path: Path) -> tuple[str, ...]:
        workspace = _isolated_workspace(attempt.workspace)
        if workspace == self._attempt_root or not _inside(workspace, self._attempt_root):
            raise ValueError("attempt workspace must be a child of the managed attempt root")
        schema = _workspace_file(attempt.output_schema, workspace, "output_schema")
        if output_path.is_symlink():
            raise ValueError("provider output cannot be a symbolic link")
        resolved_output = output_path.resolve(strict=False)
        if not _inside(resolved_output, workspace) or resolved_output.exists():
            raise ValueError("provider output must be a new file inside the attempt workspace")
        prompt = attempt.prompt
        if attempt.images:
            images = [_workspace_file(image, workspace, "image") for image in attempt.images]
            pages = seen_pictures.numbered(images, attempt.attempt_id, workspace)
            prompt = f"{prompt}\n\n{seen_pictures.instructions(pages)}"
        if attempt.server:
            # Read from the attempt's own folder, as an edit's is (antigravity_editing.py).
            folder = workspace / ".agents"
            folder.mkdir(mode=0o700, exist_ok=True)
            server = {"command": attempt.server[0], "args": list(attempt.server[1:])}
            (folder / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {SERVER: server}}, ensure_ascii=True), encoding="utf-8"
            )
        answer = _load_output_schema(schema)
        if attempt.images:
            answer = seen_pictures.asked(answer, len(attempt.images))
        rest = (
            "--output-format",
            "stream-json",
            *(() if attempt.server else ("--json-schema", json.dumps(answer, ensure_ascii=True))),
            "--disable-slash-commands",
            "--settings",
            confined(workspace, server=SERVER if attempt.server else None, web_search=attempt.web_search),
            *self._model(attempt),
        )
        prompt_file = workspace / f"provider-prompt-{attempt.attempt_id}.md"
        return (str(self._binary), print_argument(prompt, (str(self._binary), *rest), prompt_file), *rest)

    def _model(self, attempt: CodexAttempt) -> tuple[str, ...]:
        chosen = model_arguments(self._environment, model=selected_model(self._attempt_root, "antigravity"))
        if not (attempt.web_search or attempt.light):
            return chosen
        # Here how hard a model thinks is mostly part of its name: "-xhigh" and "-medium" are the same one.
        made, named = list(lighter(chosen)), _HEAVY_NAME.fullmatch(chosen[1]) if chosen[:1] == ("--model",) else None
        if named and (same := f"{named[1]}-medium") in self._known_models():
            made[1] = same
        return tuple(made)

    def _known_models(self) -> frozenset[str]:
        if getattr(self, "_models_seen", None) is None:
            try:
                rows = AntigravityCliAdapter(self._binary, self._environment).models()
            except Exception:  # noqa: BLE001 - without the list the model stays as it was chosen
                return frozenset()
            self._models_seen = frozenset(row["id"] for row in rows)
        return self._models_seen

    def execute(self, attempt: CodexAttempt, cancel_token=None) -> CodexAttemptResult:
        """Asked once more when it answered without having seen every picture: such an answer is about something else."""
        try:
            return super().execute(attempt, cancel_token)
        except ProviderPicturesUnseen as unseen:
            missed = ", ".join(map(str, unseen.pages))
            again = replace(
                attempt,
                attempt_id=f"{attempt.attempt_id[:100]}-again",
                prompt=f"{attempt.prompt}\n\nAn earlier answer was thrown away: it was given without page {missed} of the "
                f"{unseen.count} images having been seen. Open every image.",
            )
            return super().execute(again, cancel_token)

    def _stdin_payload(self, attempt: CodexAttempt) -> bytes:
        del attempt
        return b""

    @staticmethod
    def _events_and_usage(
        stdout: bytes, *, limit: int = _MAX_CAPTURE_BYTES
    ) -> tuple[tuple[str, ...], ProviderUsage | None]:
        events = _stream_events(stdout, limit)
        return stream_event_types(events), stream_usage(events)

    @staticmethod
    def _raise_for_failed_turn(stdout: bytes, *, limit: int = _MAX_CAPTURE_BYTES) -> None:
        try:
            events = _stream_events(stdout, limit)
        except ProviderProtocolError:
            return
        raise_for_failed_result(events)

    @staticmethod
    def _raise_for_exit(returncode: int, stderr: bytes) -> None:
        raise_for_antigravity_failure(returncode, _decode_capture(stderr, "stderr"))

    def _validated_result(self, attempt: CodexAttempt, output_path: Path, stdout: bytes) -> CodexAttemptResult:
        events = _stream_events(stdout)
        result = _result_payload(events)
        if result is None or result.get("status") != "SUCCESS":
            raise ProviderProtocolError("Antigravity stream did not report a successful result")
        if output_path.is_symlink():
            raise ProviderProtocolError("Antigravity result path is unsafe")
        if not output_path.exists():
            payload = result.get("structured_output")
            if payload is None and isinstance(result.get("response"), str):
                try:
                    payload = json.loads(result["response"])
                except json.JSONDecodeError:
                    payload = None
            if attempt.images and isinstance(payload, dict):
                payload = seen_pictures.check(payload, attempt.attempt_id, len(attempt.images))
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            if len(encoded) > _MAX_RESULT_BYTES:
                raise ProviderProtocolError("Antigravity result exceeded the size limit")
            descriptor = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
        if output_path.stat().st_size > _MAX_RESULT_BYTES:
            raise ProviderProtocolError("Antigravity result exceeded the size limit")
        try:
            payload = json.loads(output_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ProviderProtocolError("Antigravity result was not valid UTF-8 JSON") from error
        if not isinstance(payload, dict):
            raise ProviderProtocolError("Antigravity result must be a JSON object")
        schema = _load_output_schema(
            _workspace_file(attempt.output_schema, _isolated_workspace(attempt.workspace), "output_schema")
        )
        try:
            Draft202012Validator(schema).validate(payload)
        except ValidationError as error:
            raise ProviderProtocolError("Antigravity result did not match the output schema") from error
        return CodexAttemptResult(attempt.attempt_id, payload, stream_event_types(events), None, stream_usage(events))
