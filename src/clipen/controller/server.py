"""Single-instance Uvicorn lifecycle for the local Clipen workspace."""

from __future__ import annotations

import asyncio
import errno
import http.client
import json
import os
import secrets
import signal
import socket
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import uvicorn

from clipen import file_lock, places
from clipen.analysis import (
    ArtifactStore,
    ASRSetupManager,
    ManagedAnalysisRuntime,
    PreparationRepository,
)
from clipen.analysis.evidence_service import EvidenceService
from clipen.annotations import AnnotationRepository
from clipen.editing import EditAgentCoordinator, EditAgentRepository
from clipen.editing.source_proxies import SourceProxies
from clipen.i18n import tr
from clipen.media import InventoryCoordinator, InventoryRepository, MediaPreviewRepository
from clipen.projects import ProjectWorkspace
from clipen.provider_registry import exec_adapter_factory
from clipen.providers import CodexExecAdapter, ProviderUnavailable
from clipen.providers.antigravity import AntigravityCliAdapter
from clipen.providers.claude import ClaudeCliAdapter
from clipen.rendering import PreviewRenderRepository
from clipen.running import other_ai, read_record, ready_line
from clipen.terminal import Terminal, display_width
from clipen.terminal import interactive as terminal_interactive

from .app import (
    ControllerConfig,
    LocalSessionAuthority,
    ProviderState,
    ProviderStatus,
    create_app,
)

HOST = "127.0.0.1"
PRIMARY_PORT = 4200
# How long closing Clipen waits for responses still being sent, such as a film the page is playing.
GRACEFUL_SHUTDOWN_SECONDS = 5
_INSTANCE_SCHEMA = 1
# Set on a Clipen started with --detach, which runs on with no terminal and is closed with `clipen stop`.
DETACHED = "CLIPEN_DETACHED"


class PortUnavailable(RuntimeError):
    """No loopback listener could be allocated for the local Clipen UI."""


@dataclass(frozen=True)
class ExistingController:
    public_url: str
    provider: str | None = None
    state: str | None = None


class _InstanceLease:
    def __init__(self, lock_file, registry_path: Path, secret: str) -> None:
        self._lock_file = lock_file
        self.registry_path = registry_path
        self.secret = secret

    @classmethod
    def acquire(cls, root: Path) -> "_InstanceLease | None":
        lock_path = root / ".controller.lock"
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(lock_path, flags, 0o600)
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o600)
        lock_file = os.fdopen(descriptor, "r+b")
        try:
            if not file_lock.lock(lock_file.fileno(), blocking=False):
                lock_file.close()
                return None
        except BaseException:
            lock_file.close()
            raise
        return cls(lock_file, root / ".controller.json", secrets.token_urlsafe(32))

    def publish(self, port: int, provider: ProviderStatus | None = None) -> None:
        # The process and its AI let `clipen stop` and a second launch act on this controller and say how it is.
        extra = {"pid": os.getpid()}
        if provider is not None:
            extra.update(provider=provider.provider_id, state=provider.state.value)
        payload = json.dumps(
            {"schema": _INSTANCE_SCHEMA, "port": port, "secret": self.secret, **extra},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        temporary = self.registry_path.with_name(f".{self.registry_path.name}.tmp-{os.getpid()}-{secrets.token_hex(4)}")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(temporary, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as output:
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
            os.close(descriptor)
            descriptor = -1
            os.replace(temporary, self.registry_path)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            temporary.unlink(missing_ok=True)

    def close(self) -> None:
        try:
            record = _read_instance_record(self.registry_path)
            if record is not None and record[1] == self.secret:
                self.registry_path.unlink(missing_ok=True)
        finally:
            try:
                file_lock.unlock(self._lock_file.fileno())
            finally:
                self._lock_file.close()


def _workspace_location(paths: "ServerPaths") -> dict | None:
    """Which folder's projects this Clipen shows, and other folders it was started from that hold projects."""
    if paths.projects_root is None:
        return None
    from clipen.workspace import other_workspaces

    root = paths.projects_root.parent.parent
    return {"path": str(root), "others": other_workspaces(paths.attempt_root.parent, root)}


@dataclass(frozen=True)
class ServerPaths:
    static_root: Path
    attempt_root: Path
    projects_root: Path | None = None
    instance_root: Path | None = None
    asr_requirements: Path | None = None

    def prepare(self) -> None:
        if not self.static_root.resolve(strict=True).is_dir():
            raise ValueError("Clipen UI production bundle is missing")
        data_root = self.attempt_root.parent
        data_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if data_root.is_symlink():
            raise ValueError("Clipen data root cannot be a symbolic link")
        data_root.chmod(0o700)
        self.attempt_root.mkdir(mode=0o700, exist_ok=True)
        if self.attempt_root.is_symlink():
            raise ValueError("provider attempt root cannot be a symbolic link")
        self.attempt_root.chmod(0o700)
        if self.projects_root is not None and self.projects_root.is_symlink():
            raise ValueError("projects root cannot be a symbolic link")
        if self.instance_root is not None:
            self.instance_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.instance_root.is_symlink() or not self.instance_root.is_dir():
                raise ValueError("instance root cannot be a symbolic link")
            self.instance_root.chmod(0o700)
        if self.asr_requirements is not None and not self.asr_requirements.resolve(strict=True).is_file():
            raise ValueError("ASR runtime requirements are missing")


def provider_account(provider_id: str, attempt_root: Path, ttl: float = 60.0) -> Callable[[], dict]:
    """A cached, read-only lookup of the running model and remaining quota."""
    from clipen.providers.account import antigravity_account, claude_account, codex_account
    from clipen.providers.model_selection import CLAUDE_MODELS, selected_model

    lock, cache = threading.Lock(), {}

    def lookup(selection: str | None) -> dict:
        if provider_id == "claude":
            from clipen.providers.claude import claude_environment

            return {
                **claude_account(attempt_root, claude_environment(), model_override=selection),
                "models": [{"id": model, "name": name} for model, name in CLAUDE_MODELS.items()],
            }
        if provider_id == "antigravity":
            try:
                cli = AntigravityCliAdapter()
            except ProviderUnavailable:
                return {"model": None, "quota": None}
            return antigravity_account(cli.binary, cli.environment, model_override=selection, include_models=True)
        if provider_id != "codex":
            return {"model": None, "quota": None}
        try:
            adapter = CodexExecAdapter(attempt_root)
        except ProviderUnavailable:
            return {"model": None, "quota": None}
        return codex_account(adapter.binary, adapter._environment, model_override=selection, include_models=True)

    def cached() -> dict:
        selection = selected_model(attempt_root, provider_id)
        if provider_id == "claude":
            return {**lookup(selection), "selected_model": selection}
        with lock:
            if cache and cache["selection"] == selection and time.monotonic() - cache["at"] < ttl:
                return cache["value"]
            value = {**lookup(selection), "selected_model": selection}
            cache.update(at=time.monotonic(), value=value, selection=selection)
            return value

    return cached


# Codex can keep Clipen's attempts away from other files on Windows only with its mxc sandbox,
# which needs Windows 11 24H2/25H2 or later with recent updates.
_WINDOWS_CODEX_SANDBOX_MESSAGE = (
    "Codex 安全檢查未通過：Codex 在 Windows 上需要 Windows 11 24H2 以上並裝好最新更新，才能把 AI 限制在這次的工作資料夾裡"
)


def probe_codex(attempt_root: Path) -> ProviderStatus:
    try:
        adapter = CodexExecAdapter(attempt_root)
        result = adapter.probe()
    except ProviderUnavailable:
        return ProviderStatus("Codex", ProviderState.UNAVAILABLE, "找不到可用的 Codex CLI")
    except Exception:
        return ProviderStatus("Codex", ProviderState.UNAVAILABLE, "Codex 檢查無法完成")

    if not result.authenticated:
        return ProviderStatus("Codex", ProviderState.LOGIN_REQUIRED, "需要先完成 Codex 登入")
    if not result.capabilities.supports_bounded_attempts:
        return ProviderStatus("Codex", ProviderState.UNSUPPORTED, "Codex 版本需要更新")
    if not result.confinement_verified:
        if os.name == "nt":
            return ProviderStatus("Codex", ProviderState.CONFINEMENT_FAILED, _WINDOWS_CODEX_SANDBOX_MESSAGE)
        return ProviderStatus("Codex", ProviderState.CONFINEMENT_FAILED, "Codex 安全檢查未通過")
    return ProviderStatus("Codex", ProviderState.READY, "AI 已連接，可以開始使用")


def probe_claude(attempt_root: Path) -> ProviderStatus:
    del attempt_root  # Claude attempts are confined by tool allowlists, not a sandbox canary.
    try:
        result = ClaudeCliAdapter().probe()
    except ProviderUnavailable:
        return ProviderStatus("Claude", ProviderState.UNAVAILABLE, "找不到可用的 Claude Code CLI", "claude")
    except Exception:
        return ProviderStatus("Claude", ProviderState.UNAVAILABLE, "Claude Code 檢查無法完成", "claude")
    if not result.authenticated:
        return ProviderStatus("Claude", ProviderState.LOGIN_REQUIRED, "需要先完成 Claude Code 登入", "claude")
    if not result.supports_bounded_attempts:
        return ProviderStatus("Claude", ProviderState.UNSUPPORTED, "Claude Code 版本需要更新", "claude")
    return ProviderStatus("Claude", ProviderState.READY, "AI 已連接，可以開始使用", "claude")


def probe_antigravity(attempt_root: Path) -> ProviderStatus:
    del attempt_root  # Antigravity attempts are confined by per-session permission deny rules.
    try:
        result = AntigravityCliAdapter().probe()
    except ProviderUnavailable:
        return ProviderStatus(
            "Antigravity", ProviderState.UNAVAILABLE, "找不到可用的 Antigravity CLI（agy）", "antigravity"
        )
    except Exception:
        return ProviderStatus("Antigravity", ProviderState.UNAVAILABLE, "Antigravity 檢查無法完成", "antigravity")
    if not result.authenticated:
        return ProviderStatus("Antigravity", ProviderState.LOGIN_REQUIRED, "需要先完成 Antigravity 登入", "antigravity")
    if not result.supports_bounded_attempts:
        return ProviderStatus("Antigravity", ProviderState.UNSUPPORTED, "Antigravity CLI 版本需要更新", "antigravity")
    return ProviderStatus("Antigravity", ProviderState.READY, "AI 已連接，可以開始使用", "antigravity")


def _bind_socket(
    preferred_port: int = PRIMARY_PORT,
) -> tuple[socket.socket, int]:
    # Keep the socket open through Uvicorn startup so another process cannot
    # claim the selected port between discovery and serving requests.
    for port in (preferred_port, 0):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((HOST, port))
            listener.listen(2048)
            return listener, listener.getsockname()[1]
        except OSError as error:
            listener.close()
            if port == 0 or error.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise PortUnavailable(
                    tr("無法取得可用的本機連線埠，請稍後再試", "No local port is free; try again shortly")
                ) from error
    raise AssertionError("port allocation must return a listener or raise")


def _read_instance_record(path: Path) -> tuple[int, str] | None:
    record = read_record(path)
    return None if record is None else (record["port"], record["secret"])


def _request_reopen(port: int, secret: str) -> ExistingController | None:
    connection = http.client.HTTPConnection(HOST, port, timeout=0.5)
    try:
        connection.request(
            "POST",
            "/api/instance/reopen",
            body=b"",
            headers={
                "Host": f"localhost:{port}",
                "X-Clipen-Instance": secret,
                "Content-Length": "0",
            },
        )
        response = connection.getresponse()
        body = response.read(4097)
        if response.status != 200 or len(body) > 4096:
            return None
        value = json.loads(body.decode("utf-8"))
        if not isinstance(value, dict) or value.get("running") is not True:
            return None
        public_url = f"http://localhost:{port}"
        return ExistingController(public_url)
    except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError):
        return None
    finally:
        connection.close()


def _find_existing_controller(registry_path: Path) -> ExistingController | None:
    for _ in range(20):
        record = read_record(registry_path)
        if record is not None:
            existing = _request_reopen(record["port"], record["secret"])
            if existing is not None:
                return ExistingController(existing.public_url, record["provider"], record["state"])
        time.sleep(0.05)
    return None


def _print_ui_url(url: str, *, first_connection: bool = False) -> None:
    terminal = Terminal()
    if first_connection:
        terminal.warn(
            tr(
                f"瀏覽器沒有自動開啟，請點這個網址\n{terminal.link(url)}",
                f"The browser did not open by itself; click this address\n{terminal.link(url)}",
            )
        )
    else:
        terminal.info(tr(f"網址  {terminal.link(url)}", f"Address  {terminal.link(url)}"))


def _announce(provider: ProviderStatus, public_url: str, *, opened: bool, interactive: bool) -> None:
    """The one panel the person sees once Clipen is serving: where to go next and how to stop."""
    terminal = Terminal()
    bar = terminal.paint("90", "│")
    if provider.state is ProviderState.READY:
        ai = f"{provider.name} {terminal.paint('32', tr('● 已連接', '● connected'))}"
    else:
        ai = f"{provider.name} {terminal.paint('33', f'▲ {tr(provider.message)}')}"
    title = (
        tr("Clipen 已在瀏覽器開啟，接下來請在瀏覽器操作", "Clipen is open in your browser; carry on there")
        if opened
        else tr("Clipen 已啟動，請點下面的網址開啟", "Clipen is running; click the address below to open it")
    )
    terminal.write(bar)
    terminal.write(f"{terminal.paint('32', '◆')}  {terminal.bold(title)}")
    terminal.write(bar)
    rows = ((tr("網址", "Address"), terminal.link(public_url)), ("AI", ai))
    width = max(display_width(name) for name, _ in rows)
    for name, value in rows:
        terminal.write(f"{bar}  {terminal.dim(name + ' ' * (width - display_width(name)))}  {value}")
    keys = (
        tr("Enter 重新開啟網頁 · Ctrl+C 關閉 Clipen", "Enter reopens the page · Ctrl+C quits Clipen")
        if interactive
        else tr("輸入 clipen stop 關閉 Clipen", "Type clipen stop to quit Clipen")
        if os.environ.get(DETACHED)
        else tr("Ctrl+C 關閉 Clipen", "Ctrl+C quits Clipen")
    )
    terminal.outro(terminal.dim(keys))
    # Read by an AI that started Clipen for the person; a person at a terminal does not need it.
    if not terminal.live:
        terminal.write(ready_line(public_url, provider.provider_id, provider.state.value))


def _terminal_reopen_loop(
    public_url: str,
    browser_open: Callable[[str], bool],
    should_stop: Callable[[], bool],
) -> None:
    while not should_stop():
        try:
            line = sys.stdin.readline()
        except (OSError, UnicodeError):
            return
        if line == "" or should_stop():
            return
        try:
            opened = browser_open(public_url)
        except Exception:
            opened = False
        if not opened:
            _print_ui_url(public_url, first_connection=True)


def _quiet_dropped_connections(loop: asyncio.AbstractEventLoop) -> None:
    """On Windows, a browser that drops a connection (closing a tab, a video seeking) makes asyncio's Proactor
    loop print "Exception in callback _ProactorBasePipeTransport._call_connection_lost" with ConnectionResetError
    [WinError 10054] as it tidies up: harmless, but dozens of lines in the log. Only that one is left out; every
    other error is reported as before."""

    def handle(loop: asyncio.AbstractEventLoop, context: dict) -> None:
        if isinstance(context.get("exception"), ConnectionResetError) and "_call_connection_lost" in repr(
            context.get("handle") or context.get("message") or ""
        ):
            return
        loop.default_exception_handler(context)

    if places.WINDOWS:
        loop.set_exception_handler(handle)


async def _serve(
    paths: ServerPaths,
    provider: ProviderStatus,
    authority: LocalSessionAuthority,
    *,
    browser_open: Callable[[str], bool],
    lease: _InstanceLease,
) -> None:
    _quiet_dropped_connections(asyncio.get_running_loop())
    listener, port = _bind_socket()
    public_url = f"http://localhost:{port}"
    inventories = None
    preparation_repository = None
    analysis_runtime = None
    evidence_service = None
    annotations = None
    media_previews = None
    edit_agents = None
    auto_resume = None
    proxies = None
    account = provider_account(provider.provider_id, paths.attempt_root)
    try:
        lease.publish(port, provider)
        workspace = ProjectWorkspace(paths.projects_root) if paths.projects_root is not None else None
        if workspace is not None:
            annotations = AnnotationRepository(workspace.repository)
            media_previews = MediaPreviewRepository(workspace.repository)
            speech_setup = (
                ASRSetupManager(paths.attempt_root.parent, paths.asr_requirements)
                if paths.asr_requirements is not None
                else None
            )
            # Speech in the footage is recognised in the background when local recognition is installed.
            proxies = SourceProxies(
                workspace.repository, media_previews, speech_setup.runtime_binding if speech_setup else None
            )
            edit_agent_repository = EditAgentRepository(workspace.repository)
            # Every schema-bound AI step uses the provider Clipen was started with.
            exec_adapter = exec_adapter_factory(provider.provider_id)
            if provider.state is ProviderState.READY:
                edit_agents = EditAgentCoordinator(
                    edit_agent_repository,
                    paths.attempt_root,
                    provider_id=provider.provider_id,
                    on_run=proxies.request,
                    local_runtime=(paths.attempt_root.parent, paths.asr_requirements)
                    if paths.asr_requirements
                    else None,
                )
                edit_agents.recover()
                from clipen.editing.auto_resume import AutoResume

                auto_resume = AutoResume(edit_agents, account)
                edit_agents.auto_resume = auto_resume
                auto_resume.start()
            else:
                for project in workspace.repository.list_projects():
                    edit_agent_repository.interrupt_incomplete(project.project_id)
            repository = InventoryRepository(workspace.repository)
            inventories = InventoryCoordinator(repository, on_published=proxies.request)
            inventories.recover_incomplete(project.project_id for project in workspace.repository.list_projects())
            evidence_service = EvidenceService(
                workspace.repository,
                paths.attempt_root if provider.state is ProviderState.READY else None,
                adapter_factory=exec_adapter,
            )
            evidence_service.recover()
            preparation_repository = PreparationRepository(workspace.repository)
            # A film left rendering when Clipen last stopped has no process behind it any more; left
            # as running, the page would wait on it forever and newer saves would never render.
            renders = PreviewRenderRepository(workspace.repository)
            for project in workspace.repository.list_projects():
                preparation_repository.interrupt_incomplete(project.project_id)
                renders.interrupt_incomplete(project.project_id)
            if paths.asr_requirements is not None:
                analysis_runtime = ManagedAnalysisRuntime(
                    preparation_repository,
                    ArtifactStore(workspace.repository),
                    speech_setup,
                )
        app = create_app(
            ControllerConfig(
                paths.static_root,
                origin=public_url,
                allowed_hosts=(f"localhost:{port}", f"127.0.0.1:{port}"),
                instance_secret=lease.secret,
                request_stop=lambda: setattr(server, "should_exit", True),
                # Clipen keeps its attempts and its logs side by side in its own folder.
                error_log=paths.attempt_root.parent / "logs" / "server-errors.log",
            ),
            provider,
            authority,
            workspace,
            inventories,
            preparation_repository=preparation_repository,
            analysis_runtime=analysis_runtime,
            evidence_service=evidence_service,
            annotations=annotations,
            media_previews=media_previews,
            edit_agents=edit_agents,
            provider_account=account,
            provider_model_root=paths.attempt_root,
            workspace_location=_workspace_location(paths),
        )
        config = uvicorn.Config(
            app,
            host=HOST,
            port=port,
            log_level="critical",
            access_log=False,
            server_header=False,
            date_header=False,
            lifespan="off",
            # A page still playing a film holds its response open; without a limit, closing Clipen waits for
            # it forever. Past this, the open responses are dropped and Clipen closes its work.
            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
        )
        server = uvicorn.Server(config)

        async def announce_when_started() -> None:
            while not server.started and not server.should_exit:
                await asyncio.sleep(0.02)
            if server.started:
                interactive = terminal_interactive(sys.stdin)
                try:
                    opened = browser_open(public_url)
                except Exception:
                    opened = False
                _announce(provider, public_url, opened=opened, interactive=interactive)
                if interactive:
                    threading.Thread(
                        target=_terminal_reopen_loop,
                        args=(
                            public_url,
                            browser_open,
                            lambda: server.should_exit,
                        ),
                        name="clipen-terminal-reopen",
                        daemon=True,
                    ).start()

        announcement = asyncio.create_task(announce_when_started())
        previous_hup = None
        if hasattr(signal, "SIGHUP"):
            previous_hup = signal.getsignal(signal.SIGHUP)
            signal.signal(signal.SIGHUP, lambda *_: setattr(server, "should_exit", True))
        try:
            await server.serve(sockets=[listener])
        finally:
            server.should_exit = True
            await announcement
            if hasattr(signal, "SIGHUP") and previous_hup is not None:
                signal.signal(signal.SIGHUP, previous_hup)
    finally:
        if auto_resume is not None:
            auto_resume.close()
        if edit_agents is not None:
            edit_agents.close()
        if evidence_service is not None:
            evidence_service.close()
        if analysis_runtime is not None:
            analysis_runtime.close()
        if inventories is not None:
            inventories.close()
        if proxies is not None:
            proxies.close()
        listener.close()


def _reserve_controller_file_descriptors() -> None:
    """Allow media files, worker pipes and browser sockets to coexist on macOS."""
    if sys.platform != "darwin":
        return
    import resource

    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = 4096 if hard == resource.RLIM_INFINITY else min(4096, hard)
        if soft != resource.RLIM_INFINITY and soft < target:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    except (ValueError, OSError):
        # The host may enforce a lower ceiling than the reported hard limit.
        pass


def run_server(
    paths: ServerPaths,
    provider: ProviderStatus,
    authority: LocalSessionAuthority,
    *,
    browser_open: Callable[[str], bool] = webbrowser.open,
) -> int:
    paths.prepare()
    from clipen.skills import configure_library

    # Custom skills live beside other Clipen data and are shared by all workspaces.
    configure_library(paths.attempt_root.parent / "skills")
    instance_root = paths.instance_root or paths.attempt_root.parent
    lease = _InstanceLease.acquire(instance_root)
    if lease is None:
        existing = _find_existing_controller(instance_root / ".controller.json")
        if existing is None:
            Terminal().error(
                tr(
                    "Clipen 無法連接正在啟動的本機工作台。請稍後再試。",
                    "Clipen cannot reach the instance that is starting. Try again shortly.",
                )
            )
            return 1
        Terminal().step(
            tr("Clipen 已在執行，已幫你重新開啟網頁", "Clipen is already running; reopened the page for you")
        )
        note = other_ai(existing.provider, provider.provider_id)
        if note:
            Terminal().warn(note)
        _print_ui_url(existing.public_url)
        if not Terminal().live:
            Terminal().write(
                ready_line(existing.public_url, existing.provider, existing.state, requested=provider.provider_id)
            )
        try:
            opened = browser_open(existing.public_url)
        except Exception:
            opened = False
        if not opened:
            _print_ui_url(existing.public_url, first_connection=True)
        return 0
    try:
        _reserve_controller_file_descriptors()
        asyncio.run(
            _serve(
                paths,
                provider,
                authority,
                browser_open=browser_open,
                lease=lease,
            )
        )
    except PortUnavailable as error:
        Terminal().error(tr(f"Clipen 無法啟動：{error}", f"Clipen could not start: {error}"))
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        lease.close()
    terminal = Terminal()
    terminal.write()
    terminal.write(tr(f"{terminal.paint('90', '■')}  Clipen 已停止", f"{terminal.paint('90', '■')}  Clipen stopped"))
    return 0
