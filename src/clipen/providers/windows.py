"""What the AI CLIs need on Windows that POSIX gives for free.

Windows has no process groups to signal, so stopping an AI CLI also has to stop the
helpers it started (its sandbox, Clipen's MCP server). And one command line holds at
most 32,767 characters, far less than a long prompt passed as an argument.
"""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Mapping

# CreateProcess refuses longer command lines; keep a margin for quoting.
COMMAND_LINE_LIMIT = 30_000

_CODEX_TARGETS = {
    "AMD64": ("x86_64-pc-windows-msvc", "@openai/codex-win32-x64"),
    "X86_64": ("x86_64-pc-windows-msvc", "@openai/codex-win32-x64"),
    "ARM64": ("aarch64-pc-windows-msvc", "@openai/codex-win32-arm64"),
    "AARCH64": ("aarch64-pc-windows-msvc", "@openai/codex-win32-arm64"),
}
_SCRIPT_SUFFIXES = frozenset({"", ".cmd", ".bat", ".ps1"})


def command_line_length(command: tuple[str, ...]) -> int:
    return len(subprocess.list2cmdline(command))


def native_codex(selected: Path, machine: str | None = None) -> Path:
    """The real codex.exe behind npm's `codex.cmd` shim.

    npm's shim runs `node codex.js`, which starts codex.exe. A batch file re-parses its
    arguments through cmd.exe, which breaks Clipen's quoted JSON and TOML settings, so
    Clipen starts codex.exe itself. Anything that is already an .exe is kept.
    """
    if selected.suffix.lower() not in _SCRIPT_SUFFIXES:
        return selected
    target = _CODEX_TARGETS.get((machine or platform.machine()).upper())
    if target is None:
        return selected
    triple, package = target
    prefix = selected.parent
    package_root = prefix / "node_modules" / "@openai" / "codex"
    relative = Path("vendor") / triple / "bin" / "codex.exe"
    for candidate in (
        package_root / "node_modules" / Path(*package.split("/")) / relative,
        prefix / "node_modules" / Path(*package.split("/")) / relative,
        package_root / relative,
    ):
        if candidate.is_file():
            return candidate
    return selected


def terminate_tree(pid: int, environment: Mapping[str, str] | None = None) -> None:
    """Stop a process and every process it started."""
    source = os.environ if environment is None else environment
    system_root = source.get("SYSTEMROOT") or r"C:\Windows"
    taskkill = Path(system_root) / "System32" / "taskkill.exe"
    try:
        subprocess.run(
            (str(taskkill), "/PID", str(pid), "/T", "/F"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
