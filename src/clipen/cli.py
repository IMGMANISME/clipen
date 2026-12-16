"""Installed Clipen command entry point."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence

from clipen import __version__
from clipen.controller import LocalSessionAuthority
from clipen.controller.server import ServerPaths, probe_antigravity, probe_claude, probe_codex, run_server
from clipen.i18n import speaking, system_language, tr
from clipen.provider_registry import PROVIDERS
from clipen.providers.attempt_cleanup import sweep_now_and_then as sweep_attempts_now_and_then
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
            tr(
                "找不到 Clipen 操作介面，請重新安裝（npx @clipen/clipen-cli 或 ./clipen install）。",
                "The Clipen interface is missing. Install again (npx @clipen/clipen-cli or ./clipen install).",
            )
        )
    return resolved


def _data_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Clipen"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    return Path(xdg_data) / "clipen" if xdg_data else Path.home() / ".local" / "share" / "clipen"


def main(arguments: Sequence[str] | None = None) -> int:
    # The terminal and the page's first look speak the Mac's language, or the one chosen with `clipen language`.
    with speaking(system_language()):
        return _main(arguments)


def _main(arguments: Sequence[str] | None) -> int:
    selected = list(sys.argv[1:] if arguments is None else arguments)
    if len(selected) != 1 or selected[0] not in PROVIDERS:
        Terminal(sys.stderr).error(tr("用法：clipen ", "Usage: clipen ") + tr("｜", " | ").join(PROVIDERS))
        return 2
    descriptor = PROVIDERS[selected[0]]
    # Resolved at call time so each probe stays a module attribute.
    probe = {"codex": probe_codex, "claude": probe_claude, "antigravity": probe_antigravity}[descriptor.provider_id]
    terminal = Terminal()
    try:
        repo_root = _repo_root()
        data_root = _data_root()
        workspace = prepare_workspace(Path.cwd())
        newer = start_update_check()
        terminal.logo(tr(f"v{__version__} · AI 剪輯工作台", f"v{__version__} · AI video editing studio"))
        terminal.intro(f"Clipen {__version__}")
        with terminal.spinner(tr("正在啟動 Clipen", "Starting Clipen")) as spinner:
            inspection = inspect_workspace_projects(workspace)
            instance_root = data_root / "workspace-instances" / workspace.workspace_id
            remember_workspace(instance_root, workspace)
            attempt_root = data_root / "provider-attempts"
            attempt_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            sweep_attempts_now_and_then(attempt_root)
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
        update_notice(terminal, newer)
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


if __name__ == "__main__":
    raise SystemExit(main())
