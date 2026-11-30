"""Installed Clipen command entry point."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence

from clipen import __version__
from clipen.controller import LocalSessionAuthority
from clipen.controller.server import ServerPaths, probe_claude, probe_codex, run_server
from clipen.provider_registry import PROVIDERS
from clipen.terminal import Terminal
from clipen.workspace import (
    WorkspaceError,
    inspect_workspace_projects,
    prepare_workspace,
)


def _repo_root() -> Path:
    configured = os.environ.pop("CLIPEN_REPO_ROOT", None)
    root = Path(configured) if configured else Path(__file__).resolve().parents[2]
    resolved = root.resolve(strict=True)
    if not (resolved / "apps" / "web" / "dist" / "index.html").is_file():
        raise RuntimeError("找不到 Clipen 操作介面，請重新安裝（npx @clipen/clipen-cli 或 ./clipen install）。")
    return resolved


def _data_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Clipen"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    return Path(xdg_data) / "clipen" if xdg_data else Path.home() / ".local" / "share" / "clipen"


def main(arguments: Sequence[str] | None = None) -> int:
    selected = list(sys.argv[1:] if arguments is None else arguments)
    if len(selected) != 1 or selected[0] not in PROVIDERS:
        Terminal(sys.stderr).error("用法：clipen " + "｜".join(PROVIDERS))
        return 2
    descriptor = PROVIDERS[selected[0]]
    # Resolved at call time so each probe stays a module attribute.
    probe = {"codex": probe_codex, "claude": probe_claude}[descriptor.provider_id]
    terminal = Terminal()
    try:
        repo_root = _repo_root()
        data_root = _data_root()
        workspace = prepare_workspace(Path.cwd())
        terminal.logo(f"v{__version__} · AI 剪輯工作台")
        terminal.intro(f"Clipen {__version__}")
        with terminal.spinner("正在啟動 Clipen") as spinner:
            inspection = inspect_workspace_projects(workspace)
            attempt_root = data_root / "provider-attempts"
            attempt_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            spinner.update(f"正在連接 {descriptor.display_name}")
            provider = probe(attempt_root)
            folder = str(workspace.root).replace(str(Path.home()), "~", 1)
            count = f"{inspection.project_count} 個作品" if inspection.project_count else "還沒有作品"
            spinner.done(f"{folder} {terminal.dim(f'· {count}')}")
        return run_server(
            ServerPaths(
                static_root=repo_root / "apps" / "web" / "dist",
                attempt_root=attempt_root,
                projects_root=workspace.projects_root,
                instance_root=data_root / "workspace-instances" / workspace.workspace_id,
                asr_requirements=repo_root / "requirements" / "asr-runtime.txt",
            ),
            provider,
            LocalSessionAuthority(),
        )
    except KeyboardInterrupt:
        terminal.write()
        terminal.write(f"{terminal.paint('90', '■')}  Clipen 已停止")
        return 130
    except (OSError, RuntimeError, ValueError, WorkspaceError) as error:
        Terminal(sys.stderr).error(f"Clipen 無法啟動：{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
