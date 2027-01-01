"""Single-instance Uvicorn lifecycle for the local Clipen workspace."""

from __future__ import annotations

import asyncio
import errno
import http.client
import json
import os
import re
import secrets
import signal
import socket
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import uvicorn

from clipen import beside as aside
from clipen import errorlog, file_lock, film_times, originals, places, usage_data
from clipen.analysis import ASRSetupManager
from clipen.editing import EditAgentCoordinator, EditAgentRepository
from clipen.editing.source_proxies import SourceProxies
from clipen.i18n import tr
from clipen.media import InventoryCoordinator, InventoryRepository, MediaPreviewRepository
from clipen.projects import ProjectWorkspace
from clipen.provider_registry import PROVIDERS, exec_adapter_factory
from clipen.providers import CodexExecAdapter, ProviderUnavailable
from clipen.providers.antigravity import AntigravityCliAdapter
from clipen.providers.claude import ClaudeCliAdapter
from clipen.providers.model_selection import selected_effort, selected_model
from clipen.rendering import PreviewRenderRepository
from clipen.rendering.scratch import sweep, sweep_4k
from clipen.running import other_ai, read_record, ready_line
from clipen.terminal import Terminal, display_width
from clipen.terminal import interactive as terminal_interactive

from .app import (
    AskedOnce,
    ControllerConfig,
    LocalSessionAuthority,
    ProviderState,
    ProviderStatus,
    create_app,
)
from .standing import Standing, next_step

HOST = "127.0.0.1"
PRIMARY_PORT = 4200
# How long closing Clipen waits for responses still being sent, such as a film the page is playing.
GRACEFUL_SHUTDOWN_SECONDS = 5
_INSTANCE_SCHEMA = 1
# Set on a Clipen started with --detach, which runs on with no terminal and is closed with `clipen stop`.
DETACHED = "CLIPEN_DETACHED"
# Set by the desktop app when a model was picked along with another AI; empty for that AI's own setting.
APP_MODEL = "CLIPEN_APP_MODEL"
# The port the desktop app keeps for itself, so it never competes with a Clipen started in a terminal for 4200 and
# what the page keeps in the window's storage, which belongs to one address, is still there next time.
APP_PORT = "CLIPEN_APP_PORT"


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


def _hold_the_projects(projects_root: Path | None):
    """The projects of a folder are worked on by one Clipen at a time: the app and the one from npm keep their own things apart, so
    neither sees the other. What holds them, or False while another does. A disk that knows no locks holds nobody back."""
    if projects_root is None or not projects_root.is_dir():
        return None
    held = None
    try:
        held = open(projects_root.parent / ".open.lock", "ab")
        if file_lock.lock(held.fileno(), blocking=False):
            return held
    except OSError:
        if held is not None:
            held.close()
        return None
    held.close()
    return False


def _workspace_location(paths: "ServerPaths") -> dict | None:
    """Which folder's projects this Clipen shows, and other folders it was started from that hold projects."""
    if paths.projects_root is None:
        return None
    from clipen.workspace import other_workspaces

    root = paths.projects_root.parent.parent
    return {"path": str(root), "others": other_workspaces(paths.attempt_root.parent, root)}


def _importer(workspace: ProjectWorkspace | None, paths: "ServerPaths"):
    """Only the desktop app imports: npm's Clipen opens a project in the folder it was started from."""
    if workspace is None or not places.desktop_app():
        return None
    from clipen.projects.importing import ProjectImporter

    return ProjectImporter(workspace.repository, paths.attempt_root.parent)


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
        originals.own(data_root)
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


def provider_account(provider_id: str, attempt_root: Path, ttl: float = 60.0) -> Callable[..., dict]:
    """A cached, read-only lookup of the running model and remaining quota. The page asks with wait=False: it is told what was seen last at
    once, with when that was, while it is looked up again beside it ("refreshing")."""
    from clipen.editing.production_media import atomic_json
    from clipen.providers import whose
    from clipen.providers.account import antigravity_account, claude_account, codex_account, forget

    lock, cache, looking = threading.Lock(), {}, threading.Lock()
    seen_last = attempt_root / f"account-{provider_id}.json"

    def lookup(selection: str | None, effort: str | None) -> dict:
        if provider_id == "claude":
            from clipen.providers.claude import (
                claude_environment,
                claude_preferences,
                effort_choices,
                listed_instead,
                model_choices,
                own_model,
                without_versions,
            )
            from clipen.providers.model_selection import nearest, replace_model, replaced, save_effort

            environment = claude_environment()
            try:
                binary = ClaudeCliAdapter().binary
            except (ProviderUnavailable, OSError):
                binary = None
            own = claude_preferences(environment)[0]
            models = model_choices(None, environment)
            if without_versions(models):
                # Its list could not be read just now: what was read last stands.
                models = ((cache.get("value") or _seen(seen_last) or {}).get("models")) or models
            elif selection and not any(m["id"] == selection for m in models):
                # Chosen by its full name in an earlier Clipen, or gone since: the newest of its family, else Claude Code's own setting.
                try:
                    instead = listed_instead(selection, models)
                    replace_model(attempt_root, "claude", selection, instead)
                    selection = instead
                except (BlockingIOError, OSError):
                    pass  # An AI is at work with it. It is looked at again afterwards.
            now = own_model(None, environment)
            running = next((m for m in models if m["id"] == (selection or own)), None) or next((m for m in models if not selection and m["name"] == now), {})
            with ThreadPoolExecutor(1) as beside_it:
                who = beside_it.submit(whose.of_claude, ClaudeCliAdapter(binary, environment)) if binary else None
                told = claude_account(attempt_root, environment, model_override=selection, effort_override=effort, binary=binary)
            if told["model"] and running and running["name"] != running.get("family"):
                # `opus` alone says no version: the one it stands for now is shown.
                told["model"]["name"] = running["name"]
            elif not told["model"] and now:
                told["model"] = {"id": own or "default", "name": now, "effort": effort, "source": "default", "unavailable": None}
            efforts = running.get("efforts")
            efforts = effort_choices(None, environment) if efforts is None else efforts
            if effort and efforts and effort not in efforts:
                try:
                    save_effort(attempt_root, "claude", effort := nearest(effort, efforts))
                    if told["model"]:
                        told["model"]["effort"] = effort
                except (BlockingIOError, OSError):
                    pass
            was = replaced(attempt_root, "claude")
            return {
                **told,
                "whose": who and who.result(),
                "selected_model": selection,
                "selected_effort": effort,
                "efforts": efforts,
                "models": models,
                # The version Claude Code's own setting comes to.
                "own_model": now,
                **({"replaced": {"from": was["from"], "to": next((m["name"] for m in models if m["id"] == was["to"]), was["to"])}} if was and was["to"] == selection else {}),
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
        return codex_account(
            adapter.binary, adapter._environment, model_override=selection, effort_override=effort, include_models=True
        )

    def looked_up(chosen) -> dict:
        began = time.monotonic()
        value = {"selected_model": chosen[0], "selected_effort": chosen[1], **lookup(*chosen)}
        who, last, left = whose.number(attempt_root, provider_id, value.pop("whose", None)), cache.get("whose"), _whose(seen_last)
        other = bool(who and (last or left) and who != (last or left))
        if other:
            # Another account was signed in outside Clipen: nothing that is known of the one before is said of this one.
            cache.clear()
            if left != who:
                forget(attempt_root)
                value |= {k: v for k, v in lookup(*chosen).items() if k != "whose"}
        chosen = value["selected_model"], value["selected_effort"]
        read = value.get("quota") or {}
        came = f"read, {len(read.get('windows') or ())} windows" if read.get("source") == "live" and read.get("windows") else f"not read{', what the last run said is shown' if read else ''}"
        if provider_id == "claude" and read.get("source") != "live":
            from clipen.providers.account import claude_why

            came += f" ({claude_why()})"
        aside.note(f"quota of {provider_id}", f"{time.monotonic() - began:.1f} s, {came}")
        now, quota = int(time.time()), value.get("quota")
        if quota and quota.get("source") == "live":
            # A window that is over by now tells of the one before: how much of the new one is used is not known from it.
            value["quota"] = {"observed_at": now, **quota, "windows": [w for w in quota.get("windows") or () if not w.get("resets_at") or w["resets_at"] > now]}
        elif quota and quota.get("source") == "earlier" and quota.get("windows"):
            pass  # The AI's own program says these are from earlier, and from when.
        elif not other and (before := (cache.get("value") or _seen(seen_last) or {}).get("quota")) and before.get("windows"):
            # It could not be read just now: what was seen before stays, as what it is.
            windows = [w for w in before["windows"] if not w.get("resets_at") or w["resets_at"] > now]
            if windows and not (quota or {}).get("limited"):
                value["quota"] = {**before, "source": "earlier", "windows": windows}
        cache.update(at=time.monotonic(), value=value, chosen=chosen, whose=who or last or left)
        try:
            atomic_json(seen_last, {"chosen": list(chosen), "value": value, "whose": cache["whose"]})
        except OSError:
            pass  # It is only what the next start shows first.
        return value

    def beside(chosen):
        try:
            with lock:
                looked_up(chosen)
        except Exception as error:  # noqa: BLE001 - the page goes on with what was seen last
            errorlog.note("what is left of a plan", error)
        finally:
            looking.release()

    def begun_anew(value):
        """One of its windows is over since it was read."""
        return any(w.get("resets_at") and w["resets_at"] <= time.time() for w in (value.get("quota") or {}).get("windows") or ())

    def cached(wait=True, again=False) -> dict:
        if cache and cache["at"] <= _SIGNED_OUT.get(provider_id, 0.0):
            cache.clear()  # It is of somebody who signed out: the next one may be another.
        chosen = selected_model(attempt_root, provider_id), selected_effort(attempt_root, provider_id)
        if not wait:
            fresh = cache.get("chosen") == chosen and time.monotonic() - cache["at"] < (min(ttl, 5.0) if again else ttl) and not begun_anew(cache["value"])
            known = cache["value"] if cache.get("chosen") == chosen else _seen(seen_last, chosen)
            if fresh:
                return known
            if known:
                if looking.acquire(blocking=False):
                    threading.Thread(target=beside, args=(chosen,), name="clipen-account", daemon=True).start()
                quota = known.get("quota")
                old = quota and quota.get("source") == "live" and time.time() - (quota.get("observed_at") or 0) > 3 * ttl
                return {**known, "refreshing": True, **({"quota": {**quota, "source": "earlier"}} if old else {})}
        with lock:
            if cache and cache["chosen"] == chosen and time.monotonic() - cache["at"] < ttl and not begun_anew(cache["value"]):
                return cache["value"]
            return looked_up(chosen)

    # again: the person comes back from where they may have signed in to another account.
    cached.now = lambda again=False: cached(wait=False, again=again)
    # Which account its program was signed in to when it was last asked, by a number of Clipen's own (whose.py); None where that is not told.
    cached.whose = lambda: cache.get("whose")
    return cached


def _whose(path: Path) -> str | None:
    try:
        said = json.loads(path.read_text(encoding="utf-8")).get("whose") if path.is_file() and not path.is_symlink() else None
        return said if isinstance(said, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def _seen(path: Path, chosen=None) -> dict | None:
    """What an earlier Clipen saw of an account, for the same model where chosen is given."""
    try:
        if path.is_symlink() or path.stat().st_size > 64 * 1024:
            return None
        kept = json.loads(path.read_text(encoding="utf-8"))
        return kept["value"] if isinstance(kept["value"], dict) and (chosen is None or kept["chosen"] == list(chosen)) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def provider_choices(attempt_root: Path) -> Callable[[str], dict]:
    """For the desktop app, which changes AI from its window: whether an AI can be used and, when it can, its models
    and quota as the running one's are read. No model is called and no other Clipen is started."""
    from clipen.provider_registry import get_provider

    accounts = {provider_id: provider_account(provider_id, attempt_root) for provider_id in PROVIDERS}

    def lookup(provider_id: str) -> dict:
        name = get_provider(provider_id).display_name
        status = _probe(provider_id, attempt_root)
        details = accounts[provider_id].now() if status.state is ProviderState.READY else {"model": None, "quota": None}
        return {
            "provider": {
                "id": provider_id,
                "name": name,
                "state": status.state.value,
                "message": tr(status.message),
            },
            **details,
        }

    return lookup


def _take_app_model(provider_id: str, attempt_root: Path) -> None:
    """The model picked together with this AI in the desktop app's window. It is saved here, by the new AI's own
    server, because the one before may still have been editing when it was picked."""
    from clipen.providers.model_selection import save_model, valid_model_id

    model = os.environ.pop(APP_MODEL, None)
    if model is None or not places.desktop_app() or (model and not valid_model_id(model)):
        return
    try:
        save_model(attempt_root, provider_id, model or None)
    except OSError:
        pass  # The AI starts with the model it had; the window shows which.


# Codex can keep Clipen's attempts away from other files on Windows only with its mxc sandbox,
# which needs Windows 11 24H2/25H2 or later with recent updates.
_WINDOWS_CODEX_SANDBOX_MESSAGE = "Codex 安全檢查未通過：Codex 在 Windows 上需要 Windows 11 24H2 以上並裝好最新更新，才能把 AI 限制在這次的工作資料夾裡"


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


# {AI: when it was last seen with nobody signed in to it}
_SIGNED_OUT: dict[str, float] = {}


def _probe(provider_id: str, attempt_root: Path) -> ProviderStatus:
    # Resolved at call time so each probe stays a module attribute.
    status = {"codex": probe_codex, "claude": probe_claude, "antigravity": probe_antigravity}[provider_id](attempt_root)
    if status.state is ProviderState.LOGIN_REQUIRED:
        _SIGNED_OUT[provider_id] = time.monotonic()
        from clipen.providers.account import forget

        forget(attempt_root)
        try:
            (attempt_root / f"account-{provider_id}.json").unlink(missing_ok=True)
        except OSError:
            pass
    return status


def _app_port() -> int:
    asked = os.environ.pop(APP_PORT, "")
    if not places.desktop_app():
        return PRIMARY_PORT
    return int(asked) if re.fullmatch(r"[1-9]\d{3,4}", asked) and int(asked) < 65536 else 0


def _bind_socket(
    preferred_port: int | None = None,
) -> tuple[socket.socket, int]:
    if preferred_port is None:
        preferred_port = _app_port()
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
    for sentence in re.split(r"(?<=。)|(?<=\.) (?=[A-Z])", next_step(provider)):
        if sentence:
            terminal.write(f"{bar}  {' ' * width}  {terminal.dim(sentence)}")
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


def _stop_when_app_closes(stop: Callable[[], None]) -> None:
    """The desktop app holds this process's standard input open for as long as it runs. When that ends, because
    the app closed or crashed, Clipen closes its work as Ctrl+C would, so no hidden Clipen is ever left behind.

    The pipe moves off descriptor 0 first: a program Clipen starts (ffmpeg, nvidia-smi) may otherwise inherit it,
    and on Windows would wait for this read before it could even start."""
    pipe = os.dup(0)
    os.set_inheritable(pipe, False)
    empty = os.open(os.devnull, os.O_RDONLY)
    os.dup2(empty, 0)
    os.close(empty)

    def watch() -> None:
        from clipen import app_window

        rest = b""
        try:
            while more := os.read(pipe, 65536):
                *lines, rest = (rest + more).split(b"\n")
                for line in lines:
                    app_window.said(line)
        except OSError:
            pass
        app_window.closed()
        stop()

    threading.Thread(target=watch, name="clipen-app-closed", daemon=True).start()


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
    asked_once = None
    media_previews = None
    edit_agents = None
    auto_resume = None
    proxies = None
    _take_app_model(provider.provider_id, paths.attempt_root)
    account = provider_account(provider.provider_id, paths.attempt_root)

    def told(status: ProviderStatus) -> None:
        try:
            lease.publish(port, status)
        except OSError:
            pass  # Only what `clipen` says of a Clipen already running; the page asks this one.

    standing = Standing(provider, lambda provider_id: _probe(provider_id, paths.attempt_root), told)
    try:
        lease.publish(port, provider)
        workspace = ProjectWorkspace(paths.projects_root) if paths.projects_root is not None else None
        if workspace is not None:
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
            # With or without an AI that can be used: watching, editing by hand and exporting need none.
            runtime = (paths.attempt_root.parent, paths.asr_requirements) if paths.asr_requirements else None

            edit_agents = EditAgentCoordinator(
                edit_agent_repository,
                paths.attempt_root,
                provider_id=provider.provider_id,
                local_runtime=runtime,
            )
            edit_agents.need_ai = standing.need
            edit_agents.recover()
            from clipen.editing.auto_resume import AutoResume

            auto_resume = AutoResume(edit_agents, account)
            edit_agents.auto_resume = auto_resume
            auto_resume.start()
            repository = InventoryRepository(workspace.repository)
            inventories = InventoryCoordinator(repository, on_published=proxies.request)
            inventories.recover_incomplete(project.project_id for project in workspace.repository.list_projects())
            asked_once = AskedOnce(paths.attempt_root, exec_adapter_factory(provider.provider_id), standing.ready)
            # A film left rendering when Clipen last stopped has no process behind it any more; left
            # as running, the page would wait on it forever and newer saves would never render.
            renders = PreviewRenderRepository(workspace.repository)
            for project in workspace.repository.list_projects():
                renders.interrupt_incomplete(project.project_id)
                sweep(workspace.repository.root / project.project_id, nothing_renders=True)
                sweep_4k(workspace.repository.root / project.project_id)

        def switch_ai(provider_id: str, model: str | None):
            """Everything that asks an AI asks this one from now on, without closing anything: (its state, how its
            model and quota are read), or None where only a fresh start will do. Nothing changes unless all of it can."""
            nonlocal account
            from clipen.providers.model_selection import _write_model, model_lock

            if edit_agents is None or asked_once is None or auto_resume is None:
                return None
            status = _probe(provider_id, paths.attempt_root)
            if status.state is not ProviderState.READY:
                return None
            theirs, adapter = provider_account(provider_id, paths.attempt_root), exec_adapter_factory(provider_id)
            # Held by every AI at work: raises BlockingIOError while one is, and keeps the next one waiting.
            with model_lock(paths.attempt_root, exclusive=True):
                edit_agents.use(provider_id)
                asked_once.adapter_factory = adapter
                auto_resume.use(provider_id, theirs)
                account = theirs
                standing.use(status)
                try:
                    _write_model(paths.attempt_root, provider_id, model)
                    lease.publish(port, status)
                except OSError:
                    pass  # The AI keeps the model it had; the window shows which.
            return status, theirs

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
            asked_once=asked_once,
            media_previews=media_previews,
            edit_agents=edit_agents,
            provider_account=account,
            provider_model_root=paths.attempt_root,
            prepare_footage=proxies.before_a_film if proxies is not None else None,
            workspace_location=_workspace_location(paths),
            importer=_importer(workspace, paths),
            provider_choices=provider_choices(paths.attempt_root) if places.desktop_app() else None,
            switch_ai=switch_ai if places.desktop_app() else None,
            standing=standing,
        )
        usage_data.opened(provider.provider_id, provider.state.value)
        if os.environ.get("CLIPEN_PAINTER"):
            # The AI's own processes start without this program's environment; they find the app's drawing here.
            from clipen.painting.drawing import painter, remember_painter

            remember_painter(painter())
            from clipen.painting import quiet

            threading.Thread(target=quiet.settle, name="clipen-quiet-painter", daemon=True).start()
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

        if places.desktop_app():
            _stop_when_app_closes(lambda: setattr(server, "should_exit", True))
        announcement = asyncio.create_task(announce_when_started())
        # Its terminal's window closed, or told to end by the system: it closes as it does with Ctrl+C. uvicorn hands a SIGTERM on once it has
        # stopped, which would end the process there, with the AI's own processes and what was not yet written down left as they are.
        endings = [getattr(signal, name) for name in ("SIGHUP", "SIGTERM") if hasattr(signal, name)]
        before = [(one, signal.signal(one, lambda *_: setattr(server, "should_exit", True))) for one in endings]
        try:
            await server.serve(sockets=[listener])
        finally:
            server.should_exit = True
            await announcement
            for one, handler in before:
                signal.signal(one, handler if handler is not None else signal.SIG_DFL)
    finally:
        from clipen.editing import earlier_film, other_language
        from clipen.editing.film_export import close as stop_exports

        other_language.close()
        earlier_film.close()
        stop_exports()
        if auto_resume is not None:
            auto_resume.close()
        if edit_agents is not None:
            edit_agents.close()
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
    errorlog.keep_in(paths.attempt_root.parent / "logs" / "server-errors.log")
    aside.keep_in(paths.attempt_root.parent / "logs" / "beside-films.log")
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
    projects = _hold_the_projects(paths.projects_root)
    if projects is False:
        lease.close()
        Terminal().error(
            tr(
                "Clipen 無法啟動：這個資料夾的作品正由另一個 Clipen 開著（App 版或 npm 版）。請關閉另一個後再開啟。",
                "Clipen could not start: another Clipen (the app or the npm version) has this folder's projects open. Close it, then open this one.",
            )
        )
        return 1
    if paths.projects_root is not None:
        film_times.keep(paths.projects_root, paths.attempt_root.parent / "logs" / "film-times.log")
    usage_data.begin(paths.attempt_root.parent, paths.projects_root)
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
        usage_data.end()
        if projects is not None:
            projects.close()
        lease.close()
    terminal = Terminal()
    terminal.write()
    terminal.write(tr(f"{terminal.paint('90', '■')}  Clipen 已停止", f"{terminal.paint('90', '■')}  Clipen stopped"))
    return 0
