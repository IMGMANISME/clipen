"""Installed Clipen command entry point."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence

from clipen import __version__, places
from clipen.controller import LocalSessionAuthority
from clipen.controller.server import (
    DETACHED,
    ServerPaths,
    probe_antigravity,
    probe_claude,
    probe_codex,
    run_server,
)
from clipen.i18n import speaking, system_language, tr
from clipen.local_models import upgrade as local_models
from clipen.provider_registry import PROVIDERS
from clipen.providers.attempt_cleanup import sweep_now_and_then as sweep_attempts_now_and_then
from clipen.running import READY_PREFIX, answers, other_ai, read_record, ready_line, stop_all
from clipen.terminal import Terminal
from clipen.updates import start_update_check, update_notice
from clipen.workspace import (
    WorkspaceError,
    inspect_workspace_projects,
    other_workspaces,
    prepare_workspace,
    remember_workspace,
)


def _repo_root() -> Path:
    configured = os.environ.pop("CLIPEN_REPO_ROOT", None)
    root = Path(configured) if configured else Path(__file__).resolve().parents[2]
    resolved = root.resolve(strict=True)
    if not (resolved / "apps" / "web" / "dist" / "index.html").is_file():
        raise RuntimeError(
            tr("找不到 Clipen 的操作介面，", "The Clipen interface is missing. ") + places.again()
        )
    return resolved


def _data_root() -> Path:
    return places.data_root()


def main(arguments: Sequence[str] | None = None) -> int:
    # The terminal and the page's first look speak the Mac's language, or the one chosen with `clipen language`.
    with speaking(system_language()):
        return _main(arguments)


# How long `--detach` waits for Clipen to be serving before it says where to look.
DETACH_WAIT_SECONDS = 180


def _main(arguments: Sequence[str] | None) -> int:
    selected = list(sys.argv[1:] if arguments is None else arguments)
    if selected in (["--version"], ["-v"]):
        print(__version__)
        return 0
    if selected == ["stop"]:
        return _stop()
    if places.desktop_app() and len(selected) == 3 and selected[0] in ("desktop-move", "desktop-forget"):
        from clipen.projects.moving import main as move

        return move(selected)
    if selected[:1] == ["models"]:
        from clipen.local_models.upgrade import main as models

        return models(selected[1:], _data_root(), _repo_root() / "requirements" / "asr-runtime.txt")
    detach = selected[1:] == ["--detach"]
    if len(selected) not in (1, 2) or selected[0] not in PROVIDERS or (len(selected) == 2 and not detach):
        Terminal(sys.stderr).error(tr("用法：clipen ", "Usage: clipen ") + tr("｜", " | ").join([*PROVIDERS, "stop"]))
        return 2
    if detach:
        return _detach(selected[0])
    if os.environ.get(DETACHED):
        # A detached Clipen is closed by `clipen stop` with the Ctrl+C signal, even if its starter ignored it.
        signal.signal(signal.SIGINT, signal.default_int_handler)
    descriptor = PROVIDERS[selected[0]]
    # Resolved at call time so each probe stays a module attribute.
    probe = {"codex": probe_codex, "claude": probe_claude, "antigravity": probe_antigravity}[descriptor.provider_id]
    terminal = Terminal()
    try:
        repo_root = _repo_root()
        data_root = _data_root()
        workspace = prepare_workspace(Path.cwd())
        newer = None if places.desktop_app() else start_update_check()
        terminal.logo(tr(f"v{__version__} · AI 剪輯工作台", f"v{__version__} · AI video editing studio"))
        terminal.intro(f"Clipen {__version__}")
        with terminal.spinner(tr("正在啟動 Clipen", "Starting Clipen")) as spinner:
            inspection = inspect_workspace_projects(workspace)
            instance_root = data_root / "workspace-instances" / workspace.workspace_id
            remember_workspace(instance_root, workspace)
            attempt_root = data_root / "provider-attempts"
            attempt_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            sweep_attempts_now_and_then(attempt_root)
            local_models.tidy(data_root)
            if not places.desktop_app():
                # The app has looked there itself.
                os.environ["PATH"] = places.with_usual_program_folders(os.environ.get("PATH", ""))
            spinner.update(tr(f"正在連接 {descriptor.display_name}", f"Connecting to {descriptor.display_name}"))
            provider = probe(attempt_root)
            folder = str(workspace.root).replace(str(Path.home()), "~", 1)
            count = (
                tr(
                    f"{inspection.project_count} 個作品",
                    f"{inspection.project_count} {'project' if inspection.project_count == 1 else 'projects'}",
                )
                if inspection.project_count
                else tr("還沒有作品", "no projects yet")
            )
            spinner.done(f"{folder} {terminal.dim(f'· {count}')}")
        # Projects belong to the folder Clipen starts from; say so when other folders hold some.
        if inspection.left_alone:
            n = len(inspection.left_alone)
            terminal.warn(tr(f"{n} 個作品無法讀取。檔案未更動，其他作品可正常使用", f"{n} {'project' if n == 1 else 'projects'} cannot be read. No files were changed, and the others work as usual"))
        for other in other_workspaces(data_root, workspace.root)[:3]:
            place = other["path"].replace(str(Path.home()), "~", 1)
            terminal.write(
                terminal.dim(
                    tr(
                        f"   另一個資料位置也有 {other['project_count']} 個作品：{place}（在那個資料夾啟動 Clipen 才會看到）",
                        f"   {other['project_count']} more projects are in {place} (start Clipen from that folder to see them)",
                    )
                )
            )
        if not places.desktop_app():
            update_notice(terminal, newer)
            if newer_models := local_models.notice(data_root):
                terminal.write(terminal.dim(f"   {newer_models}"))
        return run_server(
            ServerPaths(
                static_root=repo_root / "apps" / "web" / "dist",
                attempt_root=attempt_root,
                projects_root=workspace.projects_root,
                instance_root=instance_root,
                asr_requirements=repo_root / "requirements" / "asr-runtime.txt",
            ),
            provider,
            LocalSessionAuthority(),
            # The desktop app shows Clipen in its own window; everywhere else the browser opens.
            **({"browser_open": lambda _: True} if places.desktop_app() else {}),
        )
    except KeyboardInterrupt:
        terminal.write()
        terminal.write(
            tr(f"{terminal.paint('90', '■')}  Clipen 已停止", f"{terminal.paint('90', '■')}  Clipen stopped")
        )
        return 130
    except (OSError, RuntimeError, ValueError, WorkspaceError) as error:
        Terminal(sys.stderr).error(tr(f"Clipen 無法啟動：{error}", f"Clipen could not start: {error}"))
        return 1


def _detach(provider_id: str) -> int:
    """Start Clipen on its own, so it keeps running after the terminal (or the AI's shell) closes.

    The same command runs again in a new session with no terminal and its output in a log; this one waits
    until that Clipen is serving, prints the line an AI reads, and exits."""
    terminal = Terminal()
    try:
        repo_root = _repo_root()
        data_root = _data_root()
        workspace = prepare_workspace(Path.cwd())
        instance_root = data_root / "workspace-instances" / workspace.workspace_id
        record = read_record(instance_root / ".controller.json")
        if record is not None and answers(record["port"], record["secret"]):
            url = f"http://localhost:{record['port']}"
            terminal.step(tr("Clipen 已在執行", "Clipen is already running"))
            note = other_ai(record["provider"], provider_id)
            if note:
                terminal.warn(note)
            terminal.write(ready_line(url, record["provider"], record["state"], requested=provider_id))
            return 0
        logs = data_root / "logs"
        logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        log_path = logs / f"clipen-{workspace.workspace_id}.log"
        descriptor = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            process = _start_detached(
                [sys.executable, *(["-X", "utf8"] if places.WINDOWS else []), "-m", "clipen.cli", provider_id],
                descriptor,
                {**os.environ, "CLIPEN_REPO_ROOT": str(repo_root), DETACHED: "1"},
            )
        finally:
            os.close(descriptor)
    except (OSError, RuntimeError, ValueError, WorkspaceError) as error:
        Terminal(sys.stderr).error(tr(f"Clipen 無法啟動：{error}", f"Clipen could not start: {error}"))
        return 1
    deadline = time.monotonic() + DETACH_WAIT_SECONDS
    with terminal.spinner(tr("正在背景啟動 Clipen", "Starting Clipen in the background")) as spinner:
        while True:
            ready = _ready_in(log_path)
            if ready is not None:
                spinner.done(
                    tr(
                        "Clipen 已在背景執行，關掉終端機也會繼續；輸入 clipen stop 關閉",
                        "Clipen is running in the background and keeps going after the terminal closes; type clipen stop to quit",
                    )
                )
                break
            if process.poll() is not None:
                spinner.done(tr("Clipen 沒有啟動", "Clipen did not start"))
                tail = _tail(log_path)
                Terminal(sys.stderr).error(
                    tr(f"Clipen 無法啟動，紀錄在 {log_path}", f"Clipen could not start; the log is {log_path}")
                    + (f"\n{tail}" if tail else "")
                )
                return 1
            if time.monotonic() > deadline:
                spinner.done(tr("Clipen 還在啟動", "Clipen is still starting"))
                Terminal(sys.stderr).error(
                    tr(
                        f"等了 {DETACH_WAIT_SECONDS} 秒還沒開好；它仍在背景啟動，進度在 {log_path}",
                        f"Not open after {DETACH_WAIT_SECONDS} seconds; it is still starting in the background, see {log_path}",
                    )
                )
                return 1
            time.sleep(0.25)
    terminal.write(terminal.dim(tr(f"   紀錄：{log_path}", f"   Log: {log_path}")))
    terminal.write(ready)
    return 0


def _start_detached(command: list[str], log: int, environment: dict[str, str]) -> subprocess.Popen:
    """The same command with no terminal of its own, so it outlives the one that started it.

    On a Mac, a new session. On Windows, a new process group (Ctrl+C in this terminal does not reach it)
    with a hidden console of its own (closing this terminal does not close it, and the programs it starts
    open no windows). It also leaves the job this terminal or an AI's shell may run in, which would otherwise
    end it once that shell's command returns; where the job does not allow that, it stays in it."""
    options: dict = {
        "cwd": Path.cwd(),
        "stdin": subprocess.DEVNULL,
        "stdout": log,
        "stderr": subprocess.STDOUT,
        "env": environment,
    }
    if not places.WINDOWS:
        return subprocess.Popen(command, start_new_session=True, **options)
    group, no_window, breakaway = 0x00000200, 0x08000000, 0x01000000
    try:
        return subprocess.Popen(command, creationflags=group | no_window | breakaway, **options)
    except PermissionError:
        return subprocess.Popen(command, creationflags=group | no_window, **options)


def _ready_in(log_path: Path) -> str | None:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return next((line for line in text.splitlines() if line.startswith(READY_PREFIX + " ")), None)


def _tail(log_path: Path, lines: int = 12) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(line for line in text.splitlines()[-lines:] if line.strip())


def _stop() -> int:
    return stop_all(_data_root(), Terminal())


if __name__ == "__main__":
    raise SystemExit(main())
