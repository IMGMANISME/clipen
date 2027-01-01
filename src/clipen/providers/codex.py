"""A bounded, non-interactive Codex CLI adapter.

The adapter deliberately knows nothing about projects or source-media paths. A
Controller must first materialize the exact approved inputs into an isolated
attempt workspace.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from . import footage_guard, liveness
from .errors import (
    CancellationToken,
    ProviderAuthenticationError,
    ProviderCancelled,
    ProviderNetworkError,
    ProviderPermissionError,
    ProviderProtocolError,
    ProviderTimedOut,
    ProviderUnavailable,
    ProviderUsageLimitError,
    says_connection_lost,
    says_offline,
)
from .model_selection import asked_of, model_lock, selected_effort, selected_model
from .recovery import (
    AttemptReceiptError,
    AttemptReceiptStore,
    ProviderAttemptReceipt,
    ProviderAttemptState,
    ProviderUsage,
    sha256_bytes,
    sha256_file,
    utc_now,
)
from .windows import native_codex, terminate_tree

_MAX_PROMPT_BYTES = 1_000_000
_MAX_SCHEMA_BYTES = 1_000_000
# With tools of its own an attempt writes out every picture it was handed as well.
_MAX_CAPTURE_BYTES = 64 * 1024 * 1024
_MAX_RESULT_BYTES = 2_000_000
_POLL_INTERVAL_SECONDS = 0.05
# How long an AI's program may stay after the last of what it says.
_LINGERS_SECONDS = 10
_SAFE_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_PERMISSION_PROFILE = "clipen_attempt"
_WINDOWS = os.name == "nt"
_CONFINEMENT_MARKER = b"clipen-confinement-ok\n"
_CONFINEMENT_SCRIPT = """
if ! /bin/cat "$1" >/dev/null 2>&1; then exit 10; fi
if /bin/cat "$2" >/dev/null 2>&1; then exit 20; fi
if /bin/cat "$3" >/dev/null 2>&1; then exit 30; fi
/bin/echo clipen-confinement-ok
""".strip()
_SECRET_PATTERNS = (
    re.compile(rb"(?i)(authorization\s*:\s*bearer\s+)[^\s\"']+"),
    re.compile(rb"(?i)(api[_-]?key\s*[=:]\s*)[^\s\"']+"),
    re.compile(rb"\bsk-[A-Za-z0-9_-]{16,}\b"),
)
_ENVIRONMENT_ALLOWLIST = frozenset(
    {
        "ALL_PROXY",
        "CODEX_HOME",
        "HOME",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "LANG",
        "LC_ALL",
        "LOGNAME",
        "NO_PROXY",
        "PATH",
        "SHELL",
        "SSL_CERT_DIR",
        "SSL_CERT_FILE",
        "TMPDIR",
        "USER",
    }
)
# Windows programs, the AI CLIs included, need these to find the user's profile,
# their own settings and logins, and the system itself (Winsock fails without SYSTEMROOT).
_WINDOWS_ENVIRONMENT_ALLOWLIST = frozenset(
    {
        "APPDATA",
        "COMSPEC",
        "HOMEDRIVE",
        "HOMEPATH",
        "LOCALAPPDATA",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "USERDOMAIN",
        "USERNAME",
        "USERPROFILE",
        "WINDIR",
    }
)


def _bounded_identifier(value: str, field: str) -> None:
    if not isinstance(value, str) or _SAFE_IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{field} must be a safe bounded identifier")


def _inside(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def _isolated_workspace(path: Path) -> Path:
    if path.is_symlink():
        raise ValueError("attempt workspace cannot be a symbolic link")
    resolved = path.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("attempt workspace must be a directory")
    return resolved


def _workspace_file(path: Path, workspace: Path, field: str) -> Path:
    if path.is_symlink():
        raise ValueError(f"{field} cannot be a symbolic link")
    resolved = path.resolve(strict=True)
    if not resolved.is_file() or not _inside(resolved, workspace):
        raise ValueError(f"{field} must be a regular file inside the attempt workspace")
    return resolved


# Clipen ignores the user's Codex config so it cannot change tools, rules or
# approvals. Only the chosen model and reasoning effort carry over.
_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"})
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}")
_TABLE = re.compile(r"^\s*\[\s*([^\[\]]+?)\s*\]\s*(?:#.*)?$")
_STRING = re.compile(r"""^\s*([A-Za-z0-9_]+)\s*=\s*(?:"([^"\\]*)"|'([^']*)')\s*(?:#.*)?$""")


def codex_preferences(environment: Mapping[str, str] | None = None) -> tuple[str | None, str | None]:
    """The model and reasoning effort from the user's Codex config, honouring `profile`."""
    source = os.environ if environment is None else environment
    profile = user_home(source)
    home = source.get("CODEX_HOME") or (str(profile / ".codex") if profile else None)
    if not home:
        return None, None
    path = Path(home) / "config.toml"
    try:
        if path.is_symlink() and not path.resolve().is_file() or path.stat().st_size > 1024 * 1024:
            return None, None
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None, None
    tables: dict[str, dict[str, str]] = {"": {}}
    table = ""
    for line in lines:
        if header := _TABLE.match(line):
            table = header.group(1).replace('"', "").replace(" ", "")
            tables.setdefault(table, {})
        elif value := _STRING.match(line):
            tables[table][value.group(1)] = value.group(2) if value.group(2) is not None else value.group(3)
    chosen = (
        {**tables[""], **tables.get("profiles." + tables[""].get("profile", ""), {})}
        if tables[""].get("profile")
        else tables[""]
    )
    model, effort = chosen.get("model"), chosen.get("model_reasoning_effort")
    return (model if model and _MODEL.fullmatch(model) else None, effort if effort in _EFFORTS else None)


# Code mode hands a tool call back to the model after 10 s by default, and the model then
# re-asks with `wait`, re-sending the whole conversation each time: one 89 s mix check cost
# 29 waits. Letting `exec` itself wait up to 5 minutes keeps a slow Clipen tool to one call.
EXEC_YIELD_SETTING = "features.code_mode.default_exec_yield_time_ms=300000"
_EXEC_YIELD: dict[str, bool] = {}


def exec_yield_config(binary: str | Path, environment: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The long `exec` wait, kept only when this Codex knows the setting (older ones refuse to start)."""
    key = str(binary)
    if key not in _EXEC_YIELD:
        try:
            known = (
                subprocess.run(
                    (key, "-c", EXEC_YIELD_SETTING, "features", "list"),
                    env=_provider_environment(environment),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=20,
                    check=False,
                ).returncode
                == 0
            )
        except (OSError, subprocess.SubprocessError):
            known = False
        _EXEC_YIELD[key] = known
    return ("-c", EXEC_YIELD_SETTING) if _EXEC_YIELD[key] else ()


# Web search alone: what the AI could run or reach otherwise is switched off. Kept only as far as this Codex knows them.
_WEB_SEARCH_SETTINGS = ('web_search="live"',)
_SEARCH_ONLY_SETTINGS = ("features.shell_tool=false", "features.apps=false")
# Codex searches the web unless told not to; an edit works from the project alone.
_NO_WEB_SEARCH_SETTINGS = ('web_search="disabled"',)
# A question with everything in it: nothing to run, no other AI to start and wait for, nowhere to look things up. Codex offers all
# of that unless told not to, and an AI that takes it up answers minutes later.
_QUESTION_SETTINGS = (*_SEARCH_ONLY_SETTINGS, *_NO_WEB_SEARCH_SETTINGS, "agents.enabled=false", "features.sleep_tool=false")
_KNOWN_SETTINGS: dict[tuple[str, str], bool] = {}


def known_settings(
    binary: str | Path, settings: tuple[str, ...], environment: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """The `-c` overrides among these that this Codex understands (with --strict-config others stop it)."""

    def understood(*some) -> bool | None:
        """None: it did not answer at all."""
        try:
            command = (str(binary), *(part for one in some for part in ("-c", one)), "features", "list")
            quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            return subprocess.run(command, env=_provider_environment(environment), timeout=20, check=False, **quiet).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return None

    key = lambda setting: (str(binary), setting)
    if new := [one for one in settings if key(one) not in _KNOWN_SETTINGS]:
        # Most often it knows them all, and is asked once.
        every = understood(*new)
        for one in new:
            _KNOWN_SETTINGS[key(one)] = bool(every if every or every is None or len(new) == 1 else understood(one))
    return tuple(part for one in settings if _KNOWN_SETTINGS[key(one)] for part in ("-c", one))


def no_web_search(binary: str | Path, environment: Mapping[str, str] | None = None) -> tuple[str, ...]:
    return known_settings(binary, _NO_WEB_SEARCH_SETTINGS, environment)


def lighter(arguments: tuple[str, ...]) -> tuple[str, ...]:
    """The same model at medium effort at most: looking things up needs no long thought, and costs less of the quota."""
    heavy = {"high", "xhigh", "max", "ultra"}
    made = []
    for before, value in zip((None, *arguments), arguments):
        name, _, set_to = value.partition("=")
        if before == "--effort" and value in heavy:
            value = "medium"
        elif name == "model_reasoning_effort" and set_to.strip('"') in heavy:
            value = f'{name}="medium"'
        made.append(value)
    return tuple(made)


def model_config(
    binary: str | Path,
    environment: Mapping[str, str] | None = None,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> tuple[str, ...]:
    """`-c` overrides for the user's model and effort, kept only when this account supports them. model and effort:
    those chosen in Clipen, which go before the ones in Codex's own settings."""
    configured, own_effort = codex_preferences(environment)
    preferences = (model or configured, own_effort)
    if preferences == (None, None) and not effort:
        return ()
    from .account import available_models, resolve_codex_model

    models = available_models(binary, environment or os.environ)
    resolved = resolve_codex_model(preferences, models, effort)
    applied_model = model or (resolved["id"] if resolved and resolved["apply_model"] else None)
    applied_effort = (
        resolved["effort"]
        if resolved and resolved["apply_effort"] and (model is None or resolved["id"] == model)
        # It could be had when it was chosen; a list that does not come now is no reason to drop it unsaid.
        else (effort if not models else None)
    )
    return (
        *(("-c", f"model={json.dumps(applied_model)}") if applied_model else ()),
        *(("-c", f"model_reasoning_effort={json.dumps(applied_effort)}") if applied_effort else ()),
    )


def user_home(source: Mapping[str, str] | None = None) -> Path | None:
    """The user's home folder: HOME, or on Windows, where HOME is usually unset, USERPROFILE."""
    environment = os.environ if source is None else source
    home = environment.get("HOME") or (environment.get("USERPROFILE") if _WINDOWS else None)
    return Path(home) if home else None


def _provider_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    inherited = os.environ if source is None else source
    if _WINDOWS:
        # Windows variable names ignore case.
        allowed = _ENVIRONMENT_ALLOWLIST | _WINDOWS_ENVIRONMENT_ALLOWLIST
        environment = {key: value for key, value in inherited.items() if key.upper() in allowed}
    else:
        environment = {key: value for key, value in inherited.items() if key in _ENVIRONMENT_ALLOWLIST}
    environment["CLICOLOR"] = "0"
    environment["NO_COLOR"] = "1"
    return environment


def _decode_capture(value: bytes, field: str, limit: int = _MAX_CAPTURE_BYTES) -> str:
    if len(value) > limit:
        raise ProviderProtocolError(f"Codex {field} exceeded the capture limit")
    try:
        return value.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ProviderProtocolError(f"Codex {field} was not valid UTF-8") from error


def _load_output_schema(path: Path) -> dict[str, object]:
    if path.stat().st_size > _MAX_SCHEMA_BYTES:
        raise ValueError("output_schema must be at most 1,000,000 bytes")
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("output_schema must contain valid UTF-8 JSON") from error
    if not isinstance(parsed, dict):
        raise ValueError("output_schema must contain a JSON object")
    try:
        Draft202012Validator.check_schema(parsed)
    except SchemaError as error:
        raise ValueError("output_schema must be a valid JSON Schema 2020-12 document") from error
    return parsed


def _toml_string(value: str) -> str:
    """Encode a string using the TOML-compatible JSON basic-string subset."""

    return json.dumps(value, ensure_ascii=True)


def _windows_shell_environment(environment: Mapping[str, str] | None = None) -> str:
    source = os.environ if environment is None else environment
    system_root = source.get("SYSTEMROOT") or r"C:\Windows"
    system32 = f"{system_root}\\System32"
    variables = {
        "PATH": f"{system32};{system_root};{system32}\\WindowsPowerShell\\v1.0",
        "SystemRoot": system_root,
        "ComSpec": f"{system32}\\cmd.exe",
        "PATHEXT": ".COM;.EXE;.BAT;.CMD",
        "LANG": "C",
    }
    return "{" + ",".join(f"{key}={_toml_string(value)}" for key, value in variables.items()) + "}"


def _permission_config(
    workspace: Path,
    temp_root: Path | None = None,
    windows_sandbox: str | None = None,
) -> tuple[str, ...]:
    workspace_key = _toml_string(str(workspace))
    if windows_sandbox is not None:
        # The mxc sandbox reads nothing outside :minimal and the workspace unless allowed, and it
        # cannot start when a denied folder holds a file another program has open, which the
        # Windows temp folders nearly always do. So nothing is denied by name there; the canary
        # still checks that a file in the temp folder stays unreadable.
        denied_roots: set[str] = set()
    else:
        denied_roots = {"/private/tmp/**", "/tmp/**", "/var/tmp/**"}
        if temp_root is not None:
            denied_roots.add(f"{temp_root}/**")
    filesystem_entries = [
        f'{_toml_string(":minimal")}="read"',
        f'{_toml_string(":workspace_roots")}="read"',
    ]
    filesystem_entries.extend(f'{_toml_string(path)}="deny"' for path in sorted(denied_roots))
    # Clipen ignores the user's Codex config, so on Windows it names the sandbox itself.
    sandbox = ("-c", f"windows.sandbox={_toml_string(windows_sandbox)}") if windows_sandbox is not None else ()
    shell = _windows_shell_environment() if windows_sandbox is not None else '{PATH="/usr/bin:/bin",LANG="C"}'
    return (
        *sandbox,
        "-c",
        f"default_permissions={_toml_string(_PERMISSION_PROFILE)}",
        "-c",
        f'permissions.{_PERMISSION_PROFILE}.description="Clipen isolated AI attempt"',
        "-c",
        f"permissions.{_PERMISSION_PROFILE}.workspace_roots={{{workspace_key}=true}}",
        "-c",
        f"permissions.{_PERMISSION_PROFILE}.filesystem={{{','.join(filesystem_entries)}}}",
        "-c",
        f"permissions.{_PERMISSION_PROFILE}.network.enabled=false",
        "-c",
        'shell_environment_policy.inherit="none"',
        "-c",
        f"shell_environment_policy.set={shell}",
    )


# Codex's Windows sandboxes that Clipen uses. Only mxc keeps every file outside the attempt
# unreadable: "elevated" requires read access to the whole disk (`:root`) and "unelevated"
# cannot deny reads at all, so Clipen never uses either. mxc needs Windows 11 24H2/25H2 or
# later with a recent update, and no setup.
WINDOWS_SANDBOXES = ("mxc",)
_WINDOWS_SANDBOX: dict[str, str | None] = {}
_WINDOWS_SANDBOX_LOCK = threading.Lock()


def _windows_canary(binary: Path, environment: Mapping[str, str], attempt_root: Path, sandbox: str) -> bool:
    """Read three files through Codex's Windows sandbox: only the one inside the attempt may be readable."""
    system_root = environment.get("SYSTEMROOT") or os.environ.get("SYSTEMROOT") or r"C:\Windows"
    findstr = str(Path(system_root) / "System32" / "findstr.exe")
    try:
        with (
            tempfile.TemporaryDirectory(prefix=".permission-probe-", dir=attempt_root) as probe_directory,
            tempfile.TemporaryDirectory(prefix="clipen-denied-") as denied_directory,
        ):
            probe_root = Path(probe_directory)
            workspace = probe_root / "attempt"
            probe_home = probe_root / "codex-home"
            workspace.mkdir(mode=0o700)
            probe_home.mkdir(mode=0o700)
            files = {
                "inside": workspace / "inside.txt",
                "outside": probe_root / "outside.txt",
                "temp": Path(denied_directory) / "temp.txt",
            }
            for name, path in files.items():
                path.write_text(f"{name}-canary\n", encoding="utf-8")
            # mxc needs no state, so the canary runs against an empty Codex home.
            run_environment = {**environment, "CODEX_HOME": str(probe_home)}
            readable = {}
            for name, path in files.items():
                completed = subprocess.run(
                    (
                        str(binary),
                        "sandbox",
                        *_permission_config(workspace, Path(tempfile.gettempdir()).resolve(), sandbox),
                        "--permission-profile",
                        _PERMISSION_PROFILE,
                        "--cd",
                        str(workspace),
                        "--",
                        findstr,
                        "/C:canary",
                        str(path),
                    ),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=run_environment,
                    check=False,
                    timeout=30,
                )
                readable[name] = f"{name}-canary".encode() in completed.stdout
                if name == "inside" and not readable[name]:
                    return False
    except (OSError, subprocess.TimeoutExpired):
        return False
    return readable["inside"] and not readable["outside"] and not readable["temp"]


def windows_sandbox(
    binary: Path,
    environment: Mapping[str, str],
    attempt_root: Path,
    *,
    refresh: bool = False,
) -> str | None:
    """The first Windows sandbox that passes Clipen's canary, remembered for this Codex binary."""
    if not _WINDOWS:
        return None
    key = str(binary)
    with _WINDOWS_SANDBOX_LOCK:
        if not refresh and key in _WINDOWS_SANDBOX:
            return _WINDOWS_SANDBOX[key]
        chosen = None
        for sandbox in WINDOWS_SANDBOXES:
            if _windows_canary(binary, environment, attempt_root, sandbox):
                chosen = sandbox
                break
        _WINDOWS_SANDBOX[key] = chosen
        return chosen


def confining_windows_sandbox(binary: Path, environment: Mapping[str, str], attempt_root: Path) -> str | None:
    """None off Windows; on Windows the sandbox to name, or a refusal when none confines."""
    if not _WINDOWS:
        return None
    chosen = windows_sandbox(binary, environment, attempt_root)
    if chosen is None:
        raise ProviderPermissionError("Codex could not confine this attempt on Windows")
    return chosen


@dataclass(frozen=True)
class CodexCapabilities:
    """CLI features Clipen requires before offering Codex in the UI."""

    ephemeral_sessions: bool
    isolated_user_config: bool
    isolated_rules: bool
    granular_permissions: bool
    json_events: bool
    output_schema: bool
    output_file: bool

    @property
    def supports_bounded_attempts(self) -> bool:
        return all(
            (
                self.ephemeral_sessions,
                self.isolated_user_config,
                self.isolated_rules,
                self.granular_permissions,
                self.json_events,
                self.output_schema,
                self.output_file,
            )
        )


@dataclass(frozen=True)
class CodexProbeResult:
    """Read-only availability snapshot; probing never invokes a model."""

    version: str
    authenticated: bool
    capabilities: CodexCapabilities
    confinement_verified: bool

    @property
    def available(self) -> bool:
        return self.authenticated and self.capabilities.supports_bounded_attempts and self.confinement_verified


@dataclass(frozen=True)
class CodexAttempt:
    attempt_id: str
    workspace: Path
    output_schema: Path
    prompt: str
    timeout_seconds: float = 300.0
    images: tuple[Path, ...] = ()
    # The one thing an attempt may have beyond its inputs: the AI's own web search. Still no project, no files.
    web_search: bool = False
    # A small question with a plain answer: at most the medium effort of the same model, whatever is set.
    light: bool = False
    # The command line of one local MCP server, and the names of its tools: what this attempt may use, and nothing else.
    # Its answers are what those tools were given; there is no other answer, and output_schema is not sent.
    server: tuple[str, ...] = ()
    server_tools: tuple[str, ...] = ()
    # How long one of those tools may take.
    server_seconds: int = 120

    def __post_init__(self) -> None:
        _bounded_identifier(self.attempt_id, "attempt_id")
        workspace = _isolated_workspace(self.workspace)
        schema = _workspace_file(self.output_schema, workspace, "output_schema")
        _load_output_schema(schema)
        prompt_bytes = self.prompt.encode("utf-8")
        if not self.prompt.strip() or len(prompt_bytes) > _MAX_PROMPT_BYTES:
            raise ValueError("prompt must be non-empty and at most 1,000,000 UTF-8 bytes")
        if not 0 < self.timeout_seconds <= 3600:
            raise ValueError("timeout_seconds must be between zero and 3600")
        self.image_identity()

    def image_identity(self) -> list[dict[str, str]]:
        if type(self.images) is not tuple or len(self.images) > 8:
            raise ValueError("at most eight immutable image inputs are allowed")
        identity = []
        total = 0
        for image in self.images:
            path = _workspace_file(image, self.workspace.resolve(), "image")
            info = path.stat()
            total += info.st_size
            if info.st_nlink != 1 or info.st_size > 2 * 1024**2 or total > 8 * 1024**2:
                raise ValueError("image input exceeds bounds or is hardlinked")
            with path.open("rb") as source:
                if source.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise ValueError("image input must be a PNG snapshot")
            identity.append(
                {"name": str(path.relative_to(self.workspace.resolve())), "sha256": sha256_file(path, 2 * 1024**2)}
            )
        return identity

    def input_hash(self) -> str:
        if not self.images:
            return sha256_bytes(self.prompt.encode("utf-8"))
        return sha256_bytes(
            json.dumps({"prompt": self.prompt, "images": self.image_identity()}, sort_keys=True).encode("utf-8")
        )


# How an attempt's own server is called wherever a name is wanted.
SERVER = "clipen"


def _one_server(attempt: CodexAttempt) -> tuple[str, ...]:
    """Codex settings for the one server of an attempt, as an edit has them (codex_editing.py)."""
    command, *args = attempt.server
    settings = (
        f"command={_toml_string(command)}",
        f"args={json.dumps(args, ensure_ascii=True)}",
        "required=true",
        f"tool_timeout_sec={attempt.server_seconds}",
        'default_tools_approval_mode="approve"',
        f"enabled_tools={json.dumps(list(attempt.server_tools))}",
    )
    return tuple(part for one in settings for part in ("-c", f"mcp_servers.{SERVER}.{one}"))


@dataclass(frozen=True)
class CodexAttemptResult:
    attempt_id: str
    payload: dict[str, object]
    event_types: tuple[str, ...]
    elapsed_seconds: float | None
    usage: ProviderUsage | None = None


@dataclass(frozen=True)
class CodexReconciliation:
    attempt_id: str
    state: ProviderAttemptState
    result: CodexAttemptResult | None
    reason: str


def _heard(stream, kept, signals) -> None:
    """Reads what an AI's program says as it comes: what it is doing is known at once, and what is worth keeping is kept."""
    with stream:
        for line in stream:
            try:
                if signals.line(line):
                    kept.write(line)
                    kept.flush()
            except ValueError:
                return  # The file was closed: the attempt is over.
        signals.ended()


class CodexExecAdapter:
    """Run one ephemeral Codex attempt without loading project configuration."""

    provider_id = "codex"
    asked: dict[str, str | None] | None = None
    display_name = "Codex"
    # An attempt may be given one local server of tools (CodexAttempt.server).
    takes_tools = True

    def __init__(
        self,
        attempt_root: Path,
        binary: str | Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self._attempt_root = _isolated_workspace(attempt_root)
        selected = str(binary) if binary is not None else shutil.which("codex")
        if not selected:
            raise ProviderUnavailable("Codex CLI is not installed or not on PATH")
        candidate = Path(selected).resolve(strict=True)
        if _WINDOWS:
            candidate = native_codex(candidate)
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            raise ProviderUnavailable("Codex CLI is not an executable regular file")
        self._binary = candidate
        self._environment = _provider_environment(environment)

    @property
    def binary(self) -> Path:
        return self._binary

    def version(self) -> str:
        completed = self._probe_command("--version")
        if completed.returncode != 0:
            raise ProviderUnavailable("Codex CLI version probe failed")
        version = _decode_capture(completed.stdout, "version output", 256).strip()
        if not version or len(version) > 256:
            raise ProviderProtocolError("Codex CLI returned an invalid version string")
        return version

    def capabilities(self) -> CodexCapabilities:
        exec_help = self._probe_command("exec", "--help")
        sandbox_help = self._probe_command("sandbox", "--help")
        if exec_help.returncode != 0 or sandbox_help.returncode != 0:
            raise ProviderUnavailable("Codex CLI capability probe failed")
        help_text = _decode_capture(exec_help.stdout, "exec help")
        sandbox_help_text = _decode_capture(sandbox_help.stdout, "sandbox help")
        return CodexCapabilities(
            ephemeral_sessions="--ephemeral" in help_text,
            isolated_user_config="--ignore-user-config" in help_text,
            isolated_rules="--ignore-rules" in help_text,
            granular_permissions=(
                "--config" in help_text
                and "--strict-config" in help_text
                and "--permission-profile" in sandbox_help_text
            ),
            json_events="--json" in help_text,
            output_schema="--output-schema" in help_text,
            output_file="--output-last-message" in help_text,
        )

    def probe(self) -> CodexProbeResult:
        """Check the local CLI, auth, and contract without contacting a model."""

        version = self.version()
        capabilities = self.capabilities()
        login = self._probe_command("login", "status")
        confinement_verified = False
        if login.returncode == 0 and capabilities.granular_permissions:
            confinement_verified = self._verify_confinement()
        return CodexProbeResult(
            version=version,
            authenticated=login.returncode == 0,
            capabilities=capabilities,
            confinement_verified=confinement_verified,
        )

    def _verify_confinement(self) -> bool:
        """Run a model-free canary under the exact filesystem permission profile."""

        if _WINDOWS:
            return windows_sandbox(self._binary, self._environment, self._attempt_root, refresh=True) is not None
        try:
            with (
                tempfile.TemporaryDirectory(prefix=".permission-probe-", dir=self._attempt_root) as probe_directory,
                tempfile.TemporaryDirectory(prefix="clipen-denied-") as denied_directory,
            ):
                probe_root = Path(probe_directory)
                workspace = probe_root / "attempt"
                probe_home = probe_root / "codex-home"
                workspace.mkdir(mode=0o700)
                probe_home.mkdir(mode=0o700)
                inside = workspace / "inside.txt"
                outside = probe_root / "outside.txt"
                temp_outside = Path(denied_directory) / "outside.txt"
                inside.write_text("inside-canary", encoding="utf-8")
                outside.write_text("outside-canary", encoding="utf-8")
                temp_outside.write_text("temp-canary", encoding="utf-8")
                command = (
                    str(self._binary),
                    "sandbox",
                    *_permission_config(workspace, Path(tempfile.gettempdir()).resolve()),
                    "--permission-profile",
                    _PERMISSION_PROFILE,
                    "--cd",
                    str(workspace),
                    "--",
                    "/bin/sh",
                    "-c",
                    _CONFINEMENT_SCRIPT,
                    "clipen-canary",
                    str(inside),
                    str(outside),
                    str(temp_outside),
                )
                completed = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env={**self._environment, "CODEX_HOME": str(probe_home)},
                    check=False,
                    timeout=15,
                )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return completed.returncode == 0 and completed.stdout == _CONFINEMENT_MARKER

    def _probe_command(self, *arguments: str) -> subprocess.CompletedProcess[bytes]:
        try:
            completed = subprocess.run(
                [str(self._binary), *arguments],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self._environment,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ProviderUnavailable("Codex CLI probe could not complete") from error
        if len(completed.stdout) > _MAX_CAPTURE_BYTES or len(completed.stderr) > _MAX_CAPTURE_BYTES:
            raise ProviderProtocolError("Codex CLI probe output exceeded the capture limit")
        return completed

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
        return (
            str(self._binary),
            "--ask-for-approval",
            "never",
            *_permission_config(
                workspace,
                Path(tempfile.gettempdir()).resolve(),
                confining_windows_sandbox(self._binary, self._environment, self._attempt_root),
            ),
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--strict-config",
            "--skip-git-repo-check",
            "--color",
            "never",
            "--json",
            *(self._alone_with(attempt) if attempt.server else ("--output-schema", str(schema))),
            "--output-last-message",
            str(resolved_output),
            *(part for image in attempt.images for part in ("--image", str(image.resolve()))),
            *self._model_and_web(attempt),
            "--cd",
            str(workspace),
            "-",
        )

    def _alone_with(self, attempt: CodexAttempt) -> tuple[str, ...]:
        """The attempt's own server and nothing else, waited for in one call as an edit waits (codex_editing.py)."""
        return (*_one_server(attempt), *exec_yield_config(self._binary, self._environment), *no_web_search(self._binary, self._environment))

    def _model_and_web(self, attempt: CodexAttempt) -> tuple[str, ...]:
        root = self._attempt_root
        model = model_config(self._binary, self._environment, model=selected_model(root, "codex"), effort=selected_effort(root, "codex"))
        if not attempt.web_search:
            alone = known_settings(self._binary, _QUESTION_SETTINGS, self._environment)
            return (*alone, *(lighter(model) if attempt.light else model))
        search = known_settings(self._binary, _WEB_SEARCH_SETTINGS, self._environment)
        if not search:
            raise ProviderUnavailable("this Codex cannot search the web")
        return (
            *search,
            *known_settings(self._binary, _SEARCH_ONLY_SETTINGS, self._environment),
            *lighter(model),
        )

    def execute(
        self,
        attempt: CodexAttempt,
        cancel_token: CancellationToken | None = None,
    ) -> CodexAttemptResult:
        with model_lock(self._attempt_root):
            return self._execute(attempt, cancel_token)

    def _execute(self, attempt: CodexAttempt, cancel_token: CancellationToken | None) -> CodexAttemptResult:
        if cancel_token is not None and cancel_token.is_set():
            raise ProviderCancelled(f"Codex attempt {attempt.attempt_id} was cancelled")
        workspace = _isolated_workspace(attempt.workspace)
        output_path = workspace / f"provider-output-{attempt.attempt_id}.json"
        events_path = workspace / f"provider-events-{attempt.attempt_id}.jsonl"
        diagnostics_path = workspace / f"provider-diagnostics-{attempt.attempt_id}.log"
        store = AttemptReceiptStore(workspace, attempt.attempt_id)
        if store.path.exists() or store.path.is_symlink():
            raise ProviderProtocolError("Codex attempt already has a receipt; reconcile it instead of rerunning")
        for artifact in (output_path, events_path, diagnostics_path):
            if artifact.exists() or artifact.is_symlink():
                raise ProviderProtocolError("Codex attempt artifact already exists")
        prompt_hash = attempt.input_hash()
        schema_hash = sha256_file(attempt.output_schema, _MAX_SCHEMA_BYTES)
        receipt = ProviderAttemptReceipt(
            attempt_id=attempt.attempt_id,
            state=ProviderAttemptState.PREPARED,
            prompt_sha256=prompt_hash,
            schema_sha256=schema_hash,
        )
        store.write(receipt)

        def record_started(pid: int) -> None:
            nonlocal receipt
            receipt = replace(
                receipt,
                state=ProviderAttemptState.RUNNING,
                started_at=utc_now(),
                pid=pid,
            )
            store.write(receipt)

        command = self.command(attempt, output_path)
        if attempt.server:
            # What made the film was started with this, whatever is chosen or set afterwards.
            self.asked = asked_of(command)
        started = time.monotonic()
        returncode: int | None = None
        try:
            stdout, stderr, returncode = self._run_bounded(
                command,
                attempt,
                workspace,
                cancel_token,
                events_path,
                diagnostics_path,
                record_started,
            )
            self._sanitize_persisted_artifacts(events_path, diagnostics_path, attempt.prompt)
            stdout = self._read_artifact(events_path, _MAX_CAPTURE_BYTES)
            stderr = self._read_artifact(diagnostics_path, _MAX_CAPTURE_BYTES)
            self._raise_for_failed_turn(stdout)
            if returncode != 0:
                self._raise_for_exit(returncode, stderr)
            result = self._result(attempt, output_path, stdout)
            if attempt.input_hash() != prompt_hash:
                raise ProviderProtocolError("approved image snapshots changed during the attempt")
            receipt = replace(
                receipt,
                state=ProviderAttemptState.SUCCEEDED,
                finished_at=utc_now(),
                return_code=returncode,
                output_sha256=sha256_file(output_path, _MAX_RESULT_BYTES),
                events_sha256=sha256_file(events_path, _MAX_CAPTURE_BYTES),
                diagnostics_sha256=sha256_file(diagnostics_path, _MAX_CAPTURE_BYTES),
                usage=result.usage,
            )
            store.write(receipt)
            return replace(result, elapsed_seconds=time.monotonic() - started)
        except Exception as error:
            self._sanitize_persisted_artifacts(events_path, diagnostics_path, attempt.prompt)
            state, error_code = self._failure_receipt(error)
            receipt = replace(
                receipt,
                state=state,
                finished_at=utc_now(),
                return_code=returncode,
                output_sha256=self._optional_artifact_hash(output_path, _MAX_RESULT_BYTES),
                events_sha256=self._optional_artifact_hash(events_path, _MAX_CAPTURE_BYTES),
                diagnostics_sha256=self._optional_artifact_hash(diagnostics_path, _MAX_CAPTURE_BYTES),
                usage=self._optional_usage(events_path),
                error_code=error_code,
            )
            try:
                store.write(receipt)
            except AttemptReceiptError as receipt_error:
                raise ProviderProtocolError(
                    "Codex attempt failed and its terminal receipt could not be saved"
                ) from receipt_error
            raise

    def reconcile(self, attempt: CodexAttempt) -> CodexReconciliation:
        workspace = _isolated_workspace(attempt.workspace)
        store = AttemptReceiptStore(workspace, attempt.attempt_id)
        try:
            receipt = store.read()
        except AttemptReceiptError:
            return CodexReconciliation(
                attempt.attempt_id,
                ProviderAttemptState.UNKNOWN,
                None,
                "receipt_unavailable",
            )
        try:
            if (
                receipt.attempt_id != attempt.attempt_id
                or receipt.prompt_sha256 != attempt.input_hash()
                or receipt.schema_sha256 != sha256_file(attempt.output_schema, _MAX_SCHEMA_BYTES)
            ):
                raise AttemptReceiptError("attempt identity does not match its receipt")
            output_path = workspace / f"provider-output-{attempt.attempt_id}.json"
            events_path = workspace / f"provider-events-{attempt.attempt_id}.jsonl"
            if receipt.state in {
                ProviderAttemptState.SUCCEEDED,
                ProviderAttemptState.RUNNING,
            }:
                stdout = self._read_artifact(events_path, _MAX_CAPTURE_BYTES)
                result = self._result(attempt, output_path, stdout)
                output_hash = sha256_file(output_path, _MAX_RESULT_BYTES)
                events_hash = sha256_file(events_path, _MAX_CAPTURE_BYTES)
                if receipt.state is ProviderAttemptState.SUCCEEDED:
                    if receipt.output_sha256 != output_hash or receipt.events_sha256 != events_hash:
                        raise AttemptReceiptError("terminal provider artifacts changed")
                    self._verify_recorded_hash(
                        workspace / f"provider-diagnostics-{attempt.attempt_id}.log",
                        receipt.diagnostics_sha256,
                        _MAX_CAPTURE_BYTES,
                    )
                else:
                    diagnostics_path = workspace / (f"provider-diagnostics-{attempt.attempt_id}.log")
                    receipt = replace(
                        receipt,
                        state=ProviderAttemptState.SUCCEEDED,
                        finished_at=utc_now(),
                        return_code=0,
                        output_sha256=output_hash,
                        events_sha256=events_hash,
                        diagnostics_sha256=self._optional_artifact_hash(diagnostics_path, _MAX_CAPTURE_BYTES),
                        usage=result.usage,
                        error_code=None,
                    )
                    store.write(receipt)
                return CodexReconciliation(
                    attempt.attempt_id,
                    ProviderAttemptState.SUCCEEDED,
                    result,
                    "terminal_artifacts_verified",
                )
            if receipt.state is ProviderAttemptState.PREPARED:
                interrupted = replace(
                    receipt,
                    state=ProviderAttemptState.INTERRUPTED,
                    finished_at=utc_now(),
                    error_code="launch_interrupted",
                )
                store.write(interrupted)
                return CodexReconciliation(
                    attempt.attempt_id,
                    ProviderAttemptState.INTERRUPTED,
                    None,
                    "launch_interrupted",
                )
            self._verify_recorded_hash(
                workspace / f"provider-output-{attempt.attempt_id}.json",
                receipt.output_sha256,
                _MAX_RESULT_BYTES,
            )
            self._verify_recorded_hash(
                workspace / f"provider-events-{attempt.attempt_id}.jsonl",
                receipt.events_sha256,
                _MAX_CAPTURE_BYTES,
            )
            self._verify_recorded_hash(
                workspace / f"provider-diagnostics-{attempt.attempt_id}.log",
                receipt.diagnostics_sha256,
                _MAX_CAPTURE_BYTES,
            )
            return CodexReconciliation(
                attempt.attempt_id,
                receipt.state,
                None,
                receipt.error_code or "terminal_receipt_verified",
            )
        except (AttemptReceiptError, OSError, ValueError, ProviderProtocolError):
            return CodexReconciliation(
                attempt.attempt_id,
                ProviderAttemptState.UNKNOWN,
                None,
                "terminal_state_unverified",
            )

    def _result(self, attempt: CodexAttempt, output_path: Path, stdout: bytes) -> CodexAttemptResult:
        if not attempt.server:
            return self._validated_result(attempt, output_path, stdout)
        if output_path.is_symlink():
            raise ProviderProtocolError("provider result path is unsafe")
        if not output_path.exists():
            output_path.write_text("{}", encoding="utf-8")
        types, usage = self._events_and_usage(stdout)
        return CodexAttemptResult(attempt.attempt_id, {}, types, None, usage)

    def _validated_result(self, attempt: CodexAttempt, output_path: Path, stdout: bytes) -> CodexAttemptResult:
        if not output_path.is_file() or output_path.is_symlink():
            raise ProviderProtocolError("Codex did not create the expected result file")
        if output_path.stat().st_size > _MAX_RESULT_BYTES:
            raise ProviderProtocolError("Codex result exceeded the size limit")
        try:
            payload = json.loads(output_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ProviderProtocolError("Codex result was not valid UTF-8 JSON") from error
        if not isinstance(payload, dict):
            raise ProviderProtocolError("Codex result must be a JSON object")
        schema = _load_output_schema(
            _workspace_file(
                attempt.output_schema,
                _isolated_workspace(attempt.workspace),
                "output_schema",
            )
        )
        try:
            Draft202012Validator(schema).validate(payload)
        except ValidationError as error:
            raise ProviderProtocolError("Codex result did not match the output schema") from error
        event_types, usage = self._events_and_usage(stdout)
        if "turn.completed" not in event_types:
            raise ProviderProtocolError("Codex event stream did not report a completed turn")
        return CodexAttemptResult(
            attempt_id=attempt.attempt_id,
            payload=payload,
            event_types=event_types,
            elapsed_seconds=None,
            usage=usage,
        )

    @staticmethod
    def _raise_for_failed_turn(stdout: bytes, *, limit: int = _MAX_CAPTURE_BYTES) -> None:
        """CLI failures can be reported only in JSONL while stderr stays empty."""
        events = []
        for line in _decode_capture(stdout, "JSONL stream", limit).splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue  # Normal protocol validation follows.
            if isinstance(event, dict):
                events.append(event)
        terminal = next((e for e in reversed(events) if e.get("type") in {"turn.completed", "turn.failed"}), None)
        if terminal is not None and terminal.get("type") == "turn.completed":
            return
        messages = []
        for event in events:
            if event.get("type") not in {"error", "turn.failed"}:
                continue
            detail = event.get("error", event)
            message = detail.get("message") if isinstance(detail, dict) else detail
            if isinstance(message, str):
                messages.append(message)
        if messages:
            CodexExecAdapter._raise_for_exit(1, "\n".join(messages).encode("utf-8"))
        if terminal is not None:
            raise ProviderProtocolError("Codex reported a failed turn without a diagnostic")

    @staticmethod
    def _raise_for_exit(returncode: int, stderr: bytes) -> None:
        diagnostic = _decode_capture(stderr, "stderr").lower()
        if says_offline(diagnostic):
            raise ProviderNetworkError("Codex could not reach its service")
        if any(marker in diagnostic for marker in ("not logged in", "unauthorized", "login required")):
            raise ProviderAuthenticationError("Codex login is missing or no longer valid")
        if any(marker in diagnostic for marker in ("usage limit", "rate limit", "quota", "credits")):
            raise ProviderUsageLimitError("Codex account usage limit prevented this attempt")
        if says_connection_lost(diagnostic):
            raise ProviderNetworkError("Codex could not reach its service")
        if any(marker in diagnostic for marker in ("sandbox", "operation not permitted", "permission")):
            raise ProviderPermissionError("Codex permission confinement failed")
        raise ProviderProtocolError(f"Codex attempt exited with code {returncode}")

    def _stdin_payload(self, attempt: CodexAttempt) -> bytes:
        """Codex reads the prompt from stdin and images from --image flags."""
        return attempt.prompt.encode("utf-8")

    def _run_bounded(
        self,
        command: tuple[str, ...],
        attempt: CodexAttempt,
        workspace: Path,
        cancel_token: CancellationToken | None,
        events_path: Path,
        diagnostics_path: Path,
        record_started,
    ) -> tuple[bytes, bytes, int]:
        deadline = time.monotonic() + attempt.timeout_seconds
        with tempfile.TemporaryFile() as prompt_stream:
            prompt_stream.write(self._stdin_payload(attempt))
            prompt_stream.seek(0)
            stdout_descriptor = os.open(events_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                stderr_descriptor = os.open(diagnostics_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except Exception:
                os.close(stdout_descriptor)
                raise
            with (
                os.fdopen(stdout_descriptor, "wb") as stdout_stream,
                os.fdopen(stderr_descriptor, "wb") as stderr_stream,
            ):
                try:
                    process = subprocess.Popen(
                        footage_guard.around(self.provider_id, command),
                        cwd=workspace,
                        env=self._environment,
                        stdin=prompt_stream,
                        stdout=subprocess.PIPE,
                        stderr=stderr_stream,
                        start_new_session=os.name == "posix",
                    )
                except OSError as error:
                    raise ProviderUnavailable("Codex CLI could not be launched") from error
                record_started(process.pid)
                signals = liveness.listen(events_path)
                hearing = threading.Thread(target=_heard, args=(process.stdout, stdout_stream, signals), name="clipen-ai-stream", daemon=True)
                hearing.start()

                answered = False
                while process.poll() is None:
                    if not attempt.server and signals.over_for() > _LINGERS_SECONDS:
                        # It has said its last word and does not leave: what it answered is there, and nobody waits for its door.
                        answered = True
                        self._terminate(process)
                        break
                    if cancel_token is not None and cancel_token.is_set():
                        self._terminate(process)
                        raise ProviderCancelled(f"Codex attempt {attempt.attempt_id} was cancelled")
                    if time.monotonic() >= deadline:
                        self._terminate(process)
                        raise ProviderTimedOut(f"Codex attempt {attempt.attempt_id} exceeded its timeout")
                    if (
                        os.fstat(stdout_stream.fileno()).st_size > _MAX_CAPTURE_BYTES
                        or os.fstat(stderr_stream.fileno()).st_size > _MAX_CAPTURE_BYTES
                    ):
                        self._terminate(process)
                        raise ProviderProtocolError("Codex diagnostic output exceeded the capture limit")
                    time.sleep(_POLL_INTERVAL_SECONDS)

                # What it said last is still on its way; a program it left behind may hold the pipe open for ever.
                hearing.join(10)
                stderr_stream.flush()
            stdout = self._read_artifact(events_path, _MAX_CAPTURE_BYTES)
            stderr = self._read_artifact(diagnostics_path, _MAX_CAPTURE_BYTES)
            return stdout, stderr, 0 if answered else process.returncode

    @staticmethod
    def _events_and_usage(
        stdout: bytes,
        *,
        limit: int = _MAX_CAPTURE_BYTES,
    ) -> tuple[tuple[str, ...], ProviderUsage | None]:
        event_types: list[str] = []
        usage: ProviderUsage | None = None
        lines = _decode_capture(stdout, "JSONL stream", limit).splitlines()
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as error:
                raise ProviderProtocolError("Codex JSONL stream contained invalid JSON") from error
            if not isinstance(event, dict):
                raise ProviderProtocolError("Codex JSONL events must be objects")
            event_type = event.get("type")
            if isinstance(event_type, str) and event_type:
                event_types.append(event_type)
            candidate_usage = event.get("usage")
            if event_type in {"turn.completed", "turn.failed"} and isinstance(candidate_usage, dict):
                try:
                    usage = ProviderUsage(
                        input_tokens=candidate_usage["input_tokens"],
                        cached_input_tokens=candidate_usage.get("cached_input_tokens", 0),
                        output_tokens=candidate_usage["output_tokens"],
                    )
                except (KeyError, TypeError, ValueError) as error:
                    raise ProviderProtocolError("Codex usage data was malformed") from error
        return tuple(event_types), usage

    @classmethod
    def _optional_usage(cls, path: Path) -> ProviderUsage | None:
        try:
            _, usage = cls._events_and_usage(cls._read_artifact(path, _MAX_CAPTURE_BYTES))
            return usage
        except (OSError, ProviderProtocolError):
            return None

    @staticmethod
    def _read_artifact(path: Path, limit: int) -> bytes:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            raise ProviderProtocolError("Codex attempt artifact is missing or oversized")
        value = path.read_bytes()
        if len(value) > limit:
            raise ProviderProtocolError("Codex attempt artifact exceeded its size limit")
        return value

    @staticmethod
    def _optional_artifact_hash(path: Path, limit: int) -> str | None:
        try:
            return sha256_file(path, limit)
        except (AttemptReceiptError, OSError):
            return None

    @staticmethod
    def _sanitize_persisted_artifacts(events_path: Path, diagnostics_path: Path, prompt: str) -> None:
        prompt_bytes = prompt.encode("utf-8")
        for path in (events_path, diagnostics_path):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                value = path.read_bytes()
            except OSError:
                continue
            sanitized = value.replace(prompt_bytes, b"[REDACTED_PROMPT]")
            for pattern in _SECRET_PATTERNS:
                if pattern.groups:
                    sanitized = pattern.sub(rb"\1[REDACTED_SECRET]", sanitized)
                else:
                    sanitized = pattern.sub(b"[REDACTED_SECRET]", sanitized)
            if sanitized == value:
                continue
            temporary = path.with_name(f".{path.name}.redacted-{uuid.uuid4().hex}")
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(sanitized)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, path)
                os.chmod(path, 0o600)
            finally:
                if temporary.exists() and not temporary.is_symlink():
                    temporary.unlink()

    @staticmethod
    def _verify_recorded_hash(path: Path, expected: str | None, limit: int) -> None:
        if expected is None:
            return
        if sha256_file(path, limit) != expected:
            raise AttemptReceiptError("provider artifact changed after receipt")

    @staticmethod
    def _failure_receipt(
        error: Exception,
    ) -> tuple[ProviderAttemptState, str]:
        if isinstance(error, ProviderCancelled):
            return ProviderAttemptState.CANCELLED, "cancelled"
        if isinstance(error, ProviderTimedOut):
            return ProviderAttemptState.TIMED_OUT, "timed_out"
        if isinstance(error, ProviderAuthenticationError):
            return ProviderAttemptState.FAILED, "authentication"
        if isinstance(error, ProviderUsageLimitError):
            return ProviderAttemptState.FAILED, "usage_limit"
        if isinstance(error, ProviderNetworkError):
            return ProviderAttemptState.FAILED, "network"
        if isinstance(error, ProviderPermissionError):
            return ProviderAttemptState.FAILED, "permission"
        if isinstance(error, ProviderUnavailable):
            return ProviderAttemptState.FAILED, "unavailable"
        return ProviderAttemptState.FAILED, "protocol"

    def _terminate(self, process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        if os.name != "posix":
            terminate_tree(process.pid, self._environment)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            process.wait(timeout=2)
            return
        except PermissionError:
            process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                process.kill()
            process.wait(timeout=2)
