"""Security-conscious Starlette application for the local Clipen workspace."""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import re
import secrets
import shutil
import tempfile
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from clipen import beside, errorlog, trial, trouble
from clipen.editing import EditAgentCoordinator
from clipen.editing.agent_repository import FILM_TOOL_CALLS
from clipen.i18n import speaking, tr
from clipen.media import InventoryCoordinator, MediaPreviewRepository
from clipen.problem_report import how
from clipen.projects import (
    DirectoryRole,
    ProjectError,
    ProjectWorkspace,
)
from clipen.projects.models import validate_request_id
from clipen.provider_registry import PROVIDERS
from clipen.usage_features import Watching

from .music_finds import music_find_routes
from .reference_films import reference_film_routes
from .template_cards import brought, template_card_routes

_CSRF_HEADER = "x-clipen-csrf"
_LIVE_PAGE = re.compile(r"/api/projects/[^/]+/production/[^/]+/live/(page|caption)")
_INSTANCE_HEADER = "x-clipen-instance"
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MAX_JSON_BODY_BYTES = 64 * 1024


class ProviderState(str, Enum):
    READY = "ready"
    LOGIN_REQUIRED = "login_required"
    UNSUPPORTED = "unsupported"
    CONFINEMENT_FAILED = "confinement_failed"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class ProviderStatus:
    name: str
    state: ProviderState
    message: str
    provider_id: str = "codex"

    def __post_init__(self) -> None:
        from clipen.provider_registry import get_provider

        get_provider(self.provider_id)
        if not self.name.strip() or len(self.name) > 80:
            raise ValueError("provider name must be non-empty and bounded")
        if not self.message.strip() or len(self.message) > 240:
            raise ValueError("provider message must be non-empty and bounded")


@dataclass(frozen=True)
class ControllerConfig:
    static_root: Path
    origin: str = "http://localhost:4200"
    allowed_hosts: tuple[str, ...] = ("localhost:4200", "127.0.0.1:4200")
    instance_secret: str | None = None
    # Closes Clipen as Ctrl+C would, for `clipen stop`: Windows cannot send another console's
    # process a Ctrl+C, so the request comes over the instance's own secret-guarded endpoint.
    request_stop: Callable[[], None] | None = field(default=None, compare=False)
    # Where an unexpected server error's traceback is kept, besides the terminal.
    error_log: Path | None = None

    def __post_init__(self) -> None:
        root = self.static_root.resolve(strict=True)
        if not root.is_dir() or not (root / "index.html").is_file():
            raise ValueError("static_root must contain the Clipen production bundle")
        if not self.origin.startswith("http://localhost:"):
            raise ValueError("Clipen origin must use localhost over HTTP")
        if not self.allowed_hosts:
            raise ValueError("at least one local Host value is required")
        if self.instance_secret is not None and len(self.instance_secret) < 32:
            raise ValueError("controller instance secret is too short")


@dataclass(frozen=True)
class SessionCredentials:
    session_token: str
    csrf_token: str


class LocalSessionAuthority:
    """One-process browser sessions created only by the local same-origin UI."""

    def __init__(self) -> None:
        self._credentials: SessionCredentials | None = None
        self._session_digest: bytes | None = None
        self._lock = threading.Lock()

    def connect_local_browser(self) -> SessionCredentials:
        """Authorize a same-origin browser page served by this loopback process."""
        with self._lock:
            return self._credentials_locked()

    def authenticate(self, candidate: str | None) -> SessionCredentials | None:
        with self._lock:
            if not candidate or self._credentials is None or self._session_digest is None:
                return None
            if secrets.compare_digest(self._digest(candidate), self._session_digest):
                return self._credentials
            return None

    def _credentials_locked(self) -> SessionCredentials:
        if self._credentials is None:
            credentials = SessionCredentials(
                session_token=secrets.token_urlsafe(32),
                csrf_token=secrets.token_urlsafe(32),
            )
            self._credentials = credentials
            self._session_digest = self._digest(credentials.session_token)
        return self._credentials

    @staticmethod
    def _digest(value: str) -> bytes:
        return hashlib.sha256(value.encode("utf-8")).digest()


def _session_cookie(origin: str) -> str:
    """Cookies ignore ports, so each Clipen open at once (one per workspace) needs its own name, or opening one signs the other out."""
    return "clipen_session_" + origin.rsplit(":", 1)[-1]


def _cookie_value(headers: Headers, name: str) -> str | None:
    cookie = SimpleCookie()
    try:
        cookie.load(headers.get("cookie", ""))
    except Exception:
        return None
    morsel = cookie.get(name)
    return morsel.value if morsel is not None else None


def _media_range(value: str | None, size: int) -> tuple[int, int]:
    if size <= 0:
        raise ValueError("empty media cannot be ranged")
    if value is None:
        return 0, size - 1
    if not value.startswith("bytes=") or "," in value:
        raise ValueError("only one byte range is supported")
    raw_start, separator, raw_end = value[6:].partition("-")
    if not separator:
        raise ValueError("invalid byte range")
    try:
        if raw_start:
            start = int(raw_start)
            end = size - 1 if not raw_end else int(raw_end)
        else:
            suffix = int(raw_end)
            if suffix <= 0:
                raise ValueError("invalid suffix range")
            start = max(0, size - suffix)
            end = size - 1
    except (TypeError, ValueError) as error:
        raise ValueError("invalid byte range") from error
    if start < 0 or end < start or start >= size:
        raise ValueError("unsatisfiable byte range")
    return start, min(end, size - 1)


class LocalRequestGuard:
    """Reject DNS rebinding, cross-site mutations, and missing CSRF before routing."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        authority: LocalSessionAuthority,
        origin: str,
        allowed_hosts: tuple[str, ...],
    ) -> None:
        self.app = app
        self.authority = authority
        self.origin = origin
        self.allowed_hosts = frozenset(host.lower() for host in allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if headers.get("host", "").lower() not in self.allowed_hosts:
            await self._reject(scope, receive, send, 400, "invalid_host")
            return

        supplied_origin = headers.get("origin")
        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        # A live design runs in a sealed frame with no origin; it may only fetch the fonts Clipen carries.
        if path.startswith("/component-fonts/") and method == "GET" and supplied_origin == "null":
            await self.app(scope, receive, self._secure_send(scope, send))
            return
        if supplied_origin is not None and supplied_origin != self.origin:
            await self._reject(scope, receive, send, 403, "invalid_origin")
            return

        credentials = None
        if path.startswith("/api/") and path not in {
            "/api/health",
            "/api/session/connect",
            "/api/instance/reopen",
            "/api/instance/stop",
        }:
            credentials = self.authority.authenticate(_cookie_value(headers, _session_cookie(self.origin)))
            if credentials is None:
                await self._reject(scope, receive, send, 401, "session_required")
                return
        if method in _MUTATING_METHODS and path not in {"/api/instance/reopen", "/api/instance/stop"}:
            if supplied_origin != self.origin or headers.get("sec-fetch-site") != "same-origin":
                await self._reject(scope, receive, send, 403, "cross_site_request")
                return
            if path != "/api/session/connect":
                csrf = headers.get(_CSRF_HEADER)
                if credentials is None or csrf is None or not secrets.compare_digest(csrf, credentials.csrf_token):
                    await self._reject(scope, receive, send, 403, "csrf_failed")
                    return

        await self.app(scope, receive, self._secure_send(scope, send))

    def _secure_send(self, scope: Scope, send: Send) -> Send:
        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["content-security-policy"] = (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    # Pictures of what a release changed come from clipen.app, the only outside origin.
                    "img-src 'self' data: blob: https://clipen.app https://www.clipen.app; media-src 'self' blob:; "
                    "connect-src 'self'; object-src 'none'; base-uri 'none'; "
                    "frame-ancestors 'none'; form-action 'self'"
                )
                headers["x-content-type-options"] = "nosniff"
                headers["x-frame-options"] = "DENY"
                headers["referrer-policy"] = "no-referrer"
                headers["cross-origin-opener-policy"] = "same-origin"
                headers["cross-origin-resource-policy"] = "same-origin"
                headers["permissions-policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
                path = str(scope.get("path", ""))
                if _LIVE_PAGE.fullmatch(path.split("?", 1)[0]):
                    # The design an AI wrote runs sealed: no origin, no network, nothing but Clipen's fonts,
                    # inside Clipen's own page only.
                    headers["content-security-policy"] = (
                        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                        f"font-src {self.origin}; img-src data: blob:; base-uri 'none'; form-action 'none'; "
                        "frame-ancestors 'self'; sandbox allow-scripts"
                    )
                    headers["x-frame-options"] = "SAMEORIGIN"
                elif path.startswith("/component-fonts/"):
                    headers["cross-origin-resource-policy"] = "cross-origin"
                if path.startswith("/api/") or path in {"", "/", "/index.html"}:
                    headers["cache-control"] = "no-store"
                elif path.startswith("/assets/"):
                    headers["cache-control"] = "public, max-age=31536000, immutable"
            await send(message)

        return wrapped

    async def _reject(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        status_code: int,
        code: str,
    ) -> None:
        response = JSONResponse(
            {"error": {"code": code, "message": tr("無法驗證本機工作台連線。")}},
            status_code=status_code,
        )
        await response(scope, receive, self._secure_send(scope, send))


def record_unexpected_error(method: str, path: str, error: BaseException, log: Path | None) -> None:
    """Append an unexpected error's traceback to the error log, and say in the terminal that there was one (errorlog.printed)."""
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    text = f"[{stamp}] {method} {path}\n" + "".join(traceback.format_exception(type(error), error, error.__traceback__))
    errorlog.printed(text)
    errorlog.append(text, log)
    errorlog.tell(error, text)


@dataclass
class AskedOnce:
    """The AI in use, for one question that needs no film: a song to look for, a style to put into words."""

    attempt_root: Path
    adapter_factory: Callable
    usable: Callable[[], bool] = lambda: True

    def ask(self):
        return self.adapter_factory(self.attempt_root)


def create_app(
    config: ControllerConfig,
    provider: ProviderStatus,
    authority: LocalSessionAuthority,
    workspace: ProjectWorkspace | None = None,
    inventories: InventoryCoordinator | None = None,
    asked_once: AskedOnce | None = None,
    media_previews: MediaPreviewRepository | None = None,
    edit_agents: EditAgentCoordinator | None = None,
    provider_account=None,
    provider_model_root: Path | None = None,
    workspace_location: dict | None = None,
    importer=None,
    provider_choices=None,
    switch_ai=None,
    standing=None,
    prepare_footage=None,
) -> ASGIApp:
    static_root = config.static_root.resolve(strict=True)
    # Projects opened since Clipen started: their footage is looked after once.
    opened_projects: set[str] = set()
    session_cookie = _session_cookie(config.origin)

    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    async def connect_local_browser(_: Request) -> Response:
        return session_response(authority.connect_local_browser())

    def session_response(credentials: SessionCredentials) -> Response:
        response = JSONResponse({"connected": True})
        response.set_cookie(
            session_cookie,
            credentials.session_token,
            # No lifetime of its own: the token is worth nothing once this process ends, and a page left open
            # for days, as an export or a long edit runs, keeps working until then.
            httponly=True,
            secure=False,
            samesite="strict",
            path="/",
        )
        return response

    def ai() -> ProviderStatus:
        """The AI in use, as it stood when it was last looked at."""
        return provider if standing is None else standing.now

    def described(status: ProviderStatus) -> dict:
        from .standing import next_step

        return {
            "id": status.provider_id,
            "name": status.name,
            "state": status.state.value,
            "message": tr(status.message),
            "next": next_step(status),
        }

    async def status(request: Request) -> Response:
        headers = request.headers
        credentials = authority.authenticate(_cookie_value(headers, session_cookie))
        if credentials is None:
            return JSONResponse(
                {
                    "error": {
                        "code": "session_required",
                        "message": tr("和 Clipen 的連線斷了，請重新載入這個畫面。"),
                    }
                },
                status_code=401,
            )
        return JSONResponse(
            {
                "product": {"name": "Clipen", "workspace": "local", "trial": trial.TRIAL},
                "provider": described(ai()),
                "session": {"csrf_token": credentials.csrf_token},
            }
        )

    async def look_at_ai(request: Request) -> Response:
        """Whether the AI can be used now: asked while the page shows that something is missing, and with `surely`
        when the person presses for it or an AI has just said that nobody is signed in."""
        try:
            payload = await read_json(request)
            require_fields(payload, {"surely"})
            if standing is not None:
                await run_in_threadpool(standing.look, surely=payload["surely"] is True)
            return JSONResponse({"provider": described(ai())})
        except ProjectError as error:
            return await project_error_response(error)

    async def account(request: Request) -> Response:
        # Which model runs and how much quota is left; read-only, never calls a model.
        if authority.authenticate(_cookie_value(request.headers, session_cookie)) is None:
            return JSONResponse(
                {"error": {"code": "session_required", "message": tr("和 Clipen 的連線斷了，請重新載入這個畫面。")}},
                status_code=401,
            )
        details = (
            await run_in_threadpool(getattr(provider_account, "now", provider_account), **({"again": True} if hasattr(provider_account, "now") and request.query_params.get("again") == "1" else {}))
            if provider_account is not None
            else {"model": None, "quota": None}
        )
        return JSONResponse({"provider": {"id": ai().provider_id, "name": ai().name}, **details})

    async def provider_choice(request: Request) -> Response:
        # The desktop app's window offers every AI; elsewhere Clipen keeps to the one it was started with.
        if authority.authenticate(_cookie_value(request.headers, session_cookie)) is None:
            return JSONResponse(
                {"error": {"code": "session_required", "message": tr("和 Clipen 的連線斷了，請重新載入這個畫面。")}},
                status_code=401,
            )
        provider_id = request.path_params["provider_id"]
        if provider_choices is None or provider_id not in PROVIDERS:
            return JSONResponse({"error": {"code": "not_found", "message": "Not found"}}, status_code=404)
        return JSONResponse(await run_in_threadpool(provider_choices, provider_id))

    async def change_ai(request: Request) -> Response:
        """The desktop app's list of AIs: another one from now on, with the page as it is. switched false: only a
        fresh start of Clipen can bring it, and nothing was changed."""
        from clipen.providers.model_selection import valid_model_id

        nonlocal provider, provider_account
        try:
            if switch_ai is None:
                raise ProjectError("not_found", "Not found", status_code=404)
            payload = await read_json(request)
            require_fields(payload, {"provider", "model"})
            if payload["provider"] not in PROVIDERS:
                raise ProjectError("provider_invalid", tr("沒有這個 AI。", "There is no such AI."), status_code=400)
            if payload["model"] is not None and not valid_model_id(payload["model"]):
                raise ProjectError("model_invalid", tr("模型名稱無效。", "Invalid model name."), status_code=400)
            changed = await run_in_threadpool(switch_ai, payload["provider"], payload["model"])
            if changed is not None:
                provider, provider_account = changed
            return JSONResponse({"switched": changed is not None})
        except ProjectError as error:
            return await project_error_response(error)
        except BlockingIOError:
            return JSONResponse({"switched": False})

    async def model_selection_status(_: Request) -> Response:
        from clipen.providers.model_selection import model_selection_locked

        locked = provider_model_root is None or await run_in_threadpool(model_selection_locked, provider_model_root)
        return JSONResponse({"locked": locked})

    async def work_status(_: Request) -> Response:
        # What closing Clipen now would cut short: an AI at work, or a film being exported.
        from clipen.editing.film_export import exporting
        from clipen.providers.model_selection import model_selection_locked

        editing = provider_model_root is not None and await run_in_threadpool(
            model_selection_locked, provider_model_root
        )
        return JSONResponse({"editing": editing, "exporting": exporting()})

    async def last_export(_: Request) -> Response:
        # For the desktop app's menu: the newest film exported from any project here, or the folder it was in.
        from clipen.editing.film_export import newest

        return JSONResponse(await run_in_threadpool(newest, require_workspace().repository))

    async def choose_effort(request: Request) -> Response:
        """How hard the AI thinks from the next start on; null is what its own settings say."""
        from clipen.providers.model_selection import save_effort, save_model

        busy = ProjectError(
            "model_selection_locked",
            tr("AI 正在執行，完成後才能換強度。", "Wait for the AI to finish before changing how hard it thinks."),
            status_code=409,
        )
        try:
            if provider_model_root is None or provider_account is None or ai().state is not ProviderState.READY:
                raise ProjectError(
                    "provider_unavailable", tr("AI 尚未準備就緒。", "The AI provider is not ready."), status_code=503
                )
            payload = await read_json(request)
            require_fields(payload, {"effort"})
            effort = payload["effort"]
            details = await run_in_threadpool(provider_account)
            named = details.get("effort_models")
            if effort is None and named is None:
                await run_in_threadpool(save_effort, provider_model_root, ai().provider_id, None)
            elif not isinstance(effort, str) or effort not in details.get("efforts", ()):
                raise ProjectError(
                    "effort_unavailable",
                    tr("這個模型不能選這個強度。", "This model does not have that level."),
                    status_code=400,
                )
            elif named is not None:
                await run_in_threadpool(save_model, provider_model_root, ai().provider_id, named[effort])
            else:
                await run_in_threadpool(save_effort, provider_model_root, ai().provider_id, effort)
            return Response(status_code=204)
        except ProjectError as error:
            return await project_error_response(error)
        except BlockingIOError:
            return await project_error_response(busy)
        except OSError:
            return await project_error_response(
                ProjectError(
                    "model_save_failed",
                    tr("無法儲存強度。", "Could not save the level."),
                    status_code=500,
                )
            )

    async def choose_model(request: Request) -> Response:
        from clipen.providers.model_selection import model_selection_locked, save_model, valid_model_id

        def busy_error() -> ProjectError:
            return ProjectError(
                "model_selection_locked",
                tr("AI 正在執行，完成後才能切換模型。", "Wait for the AI to finish before switching models."),
                status_code=409,
            )

        try:
            if provider_model_root is None or provider_account is None or ai().state is not ProviderState.READY:
                raise ProjectError(
                    "provider_unavailable", tr("AI 尚未準備就緒。", "The AI provider is not ready."), status_code=503
                )
            if await run_in_threadpool(model_selection_locked, provider_model_root):
                raise busy_error()
            payload = await read_json(request)
            require_fields(payload, {"model"})
            model = payload["model"]
            if model is not None:
                if not valid_model_id(model):
                    raise ProjectError("model_invalid", tr("模型名稱無效。", "Invalid model name."), status_code=400)
                details = await run_in_threadpool(provider_account)
                if not any(entry["id"] == model for entry in details.get("models", [])):
                    raise ProjectError(
                        "model_unavailable",
                        tr("目前無法選用這個模型。", "This model is currently unavailable."),
                        status_code=400,
                    )
            await run_in_threadpool(save_model, provider_model_root, ai().provider_id, model)
            return Response(status_code=204)
        except ProjectError as error:
            return await project_error_response(error)
        except BlockingIOError:
            return await project_error_response(busy_error())
        except OSError:
            return await project_error_response(
                ProjectError(
                    "model_save_failed",
                    tr("無法儲存模型選擇。", "Could not save the model selection."),
                    status_code=500,
                )
            )

    async def power(request: Request) -> Response:
        # Lets the UI warn before production: on battery a closed lid still sleeps the Mac.
        if authority.authenticate(_cookie_value(request.headers, session_cookie)) is None:
            return JSONResponse(
                {"error": {"code": "session_required", "message": tr("和 Clipen 的連線斷了，請重新載入這個畫面。")}},
                status_code=401,
            )
        from clipen.power import power_status, screen_choice, screen_kept_on

        status = await run_in_threadpool(power_status)
        return JSONResponse(
            {**status, "screen_awake": await run_in_threadpool(screen_choice), "screen_kept_on": screen_kept_on()}
        )

    async def choose_screen_awake(request: Request) -> Response:
        # When the screen stays on while Clipen works: plugged in, always, or as the system decides.
        from clipen.power import SCREEN_CHOICES, save_screen_choice

        try:
            payload = await read_json(request)
            require_fields(payload, {"screen_awake"})
            if payload["screen_awake"] not in SCREEN_CHOICES:
                raise ProjectError("setting_invalid", tr("設定值無效。", "Invalid setting."), status_code=400)
            await run_in_threadpool(save_screen_choice, payload["screen_awake"])
            return Response(status_code=204)
        except ProjectError as error:
            return await project_error_response(error)
        except OSError:
            return await project_error_response(
                ProjectError(
                    "setting_save_failed", tr("無法儲存設定。", "Could not save the setting."), status_code=500
                )
            )

    async def updates(request: Request) -> Response:
        # A newer Clipen and what this one changed, read from npm and clipen.app.
        if authority.authenticate(_cookie_value(request.headers, session_cookie)) is None:
            return JSONResponse(
                {"error": {"code": "session_required", "message": tr("和 Clipen 的連線斷了，請重新載入這個畫面。")}},
                status_code=401,
            )
        from clipen.updates import update_status

        return JSONResponse(await run_in_threadpool(update_status))

    async def usage_data(request: Request) -> Response:
        # What Clipen sends its makers: whether it is on, whether the person was told, and every record as it is sent.
        from clipen.usage_data import current

        kept = current()
        if kept is None:
            return JSONResponse({"available": False})
        zone = request.query_params.get("zone", "")
        zone = zone if re.fullmatch(r"[A-Za-z0-9_+/-]{1,64}", zone) else None
        return JSONResponse(await run_in_threadpool(kept.status, zone))

    async def choose_usage_data(request: Request) -> Response:
        from clipen.usage_data import current

        try:
            payload = await read_json(request)
            require_fields(payload, {"on"})
            kept = current()
            if not isinstance(payload["on"], bool) or kept is None:
                raise ProjectError("setting_invalid", tr("設定值無效。", "Invalid setting."), status_code=400)
            await run_in_threadpool(kept.choose, payload["on"])
            return JSONResponse(await run_in_threadpool(kept.status))
        except ProjectError as error:
            return await project_error_response(error)
        except OSError:
            return await project_error_response(
                ProjectError(
                    "setting_save_failed", tr("無法儲存設定。", "Could not save the setting."), status_code=500
                )
            )

    page_errors: list[float] = []

    async def page_error(request: Request) -> Response:
        """An error in the page itself goes into the same log, and nowhere else: without this it leaves no trace."""
        try:
            payload = await read_json(request)
            require_fields(payload, {"message", "stack"})
            now = time.monotonic()
            page_errors[:] = [at for at in page_errors if now - at < 600]
            if len(page_errors) < 20 and all(isinstance(payload[name], str) for name in ("message", "stack")):
                page_errors.append(now)
                await run_in_threadpool(errorlog.note, "the page: " + payload["message"][:500], None, payload["stack"][:4000])
            return JSONResponse({"noted": True})
        except ProjectError as error:
            return await project_error_response(error)

    async def told_of_features(request: Request) -> Response:
        # What the page shows and only the page knows of; dropped at once where nothing is collected.
        from clipen import usage_data

        try:
            payload = await read_json(request)
            require_fields(payload, {"seen", "used"})
            for told, names in ((usage_data.seen, payload["seen"]), (usage_data.used, payload["used"])):
                if not isinstance(names, list) or len(names) > 40 or not all(isinstance(name, str) for name in names):
                    raise ProjectError("command_invalid", "這次操作缺少必要資料。", status_code=422)
                if names:
                    told(*names)
            return JSONResponse({"noted": True})
        except ProjectError as error:
            return await project_error_response(error)

    async def change_usage_data(request: Request) -> Response:
        # A new code, or everything that was ever sent deleted.
        from clipen.usage_data import current

        try:
            require_fields(await read_json(request), set())
            kept, what = current(), request.path_params["what"]
            if kept is None or what not in ("new-code", "forget"):
                raise ProjectError("setting_invalid", tr("設定值無效。", "Invalid setting."), status_code=400)
            await run_in_threadpool(kept.new_code if what == "new-code" else kept.forget)
            return JSONResponse(await run_in_threadpool(kept.status))
        except ProjectError as error:
            return await project_error_response(error)
        except OSError:
            return await project_error_response(
                ProjectError(
                    "setting_save_failed", tr("無法儲存設定。", "Could not save the setting."), status_code=500
                )
            )

    async def reopen_instance(request: Request) -> Response:
        supplied = request.headers.get(_INSTANCE_HEADER)
        expected = config.instance_secret
        if expected is None or supplied is None or not secrets.compare_digest(supplied, expected):
            return JSONResponse(
                {"error": {"code": "instance_invalid", "message": tr("找不到 Clipen instance。")}},
                status_code=404,
            )
        return JSONResponse({"running": True})

    async def stop_instance(request: Request) -> Response:
        supplied = request.headers.get(_INSTANCE_HEADER)
        expected = config.instance_secret
        if (
            expected is None
            or supplied is None
            or not secrets.compare_digest(supplied, expected)
            or config.request_stop is None
        ):
            return JSONResponse(
                {"error": {"code": "instance_invalid", "message": tr("找不到 Clipen instance。")}},
                status_code=404,
            )
        config.request_stop()
        return JSONResponse({"stopping": True})

    async def read_json(request: Request) -> dict[str, object]:
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
        if content_type != "application/json":
            raise ProjectError(
                "content_type_invalid",
                "Clipen 只接受 JSON 操作資料。",
                status_code=415,
            )
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > _MAX_JSON_BODY_BYTES:
                raise ProjectError("body_too_large", "這次操作的資料過大。", status_code=413)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ProjectError("json_invalid", "無法讀取這次操作的資料。", status_code=400) from error
        if not isinstance(payload, dict):
            raise ProjectError("json_invalid", "操作資料必須是 JSON object。", status_code=400)
        return payload

    def require_workspace() -> ProjectWorkspace:
        if workspace is None:
            raise ProjectError(
                "workspace_unavailable",
                "Clipen 作品工作台尚未準備完成。",
                status_code=503,
            )
        return workspace

    def require_inventories() -> InventoryCoordinator:
        if inventories is None:
            raise ProjectError(
                "inventory_unavailable",
                "Clipen 素材檢查尚未準備完成。",
                status_code=503,
            )
        return inventories

    def require_media_previews() -> MediaPreviewRepository:
        if media_previews is None:
            raise ProjectError(
                "media_preview_unavailable",
                "Clipen 素材播放器尚未準備完成。",
                status_code=503,
            )
        return media_previews

    def require_edit_agents() -> EditAgentCoordinator:
        if edit_agents is None:
            raise ProjectError(
                "edit_agent_unavailable",
                "AI 剪輯工具尚未準備完成。",
                status_code=503,
            )
        return edit_agents

    def require_fields(payload: dict[str, object], required: set[str], optional: set[str] | None = None) -> None:
        allowed = required | (optional or set())
        if not required.issubset(payload) or not set(payload).issubset(allowed):
            raise ProjectError("command_invalid", "這次操作缺少必要資料。", status_code=422)

    def parse_role(value: object) -> DirectoryRole:
        try:
            return DirectoryRole(value)
        except (TypeError, ValueError) as error:
            raise ProjectError("role_invalid", "資料夾用途無效。", status_code=422) from error

    async def unexpected_error(request: Request, error: Exception) -> Response:
        """Any error no route expected: the page gets a reason it can show, and the traceback is kept."""
        record_unexpected_error(request.method, request.url.path, error, config.error_log)
        return JSONResponse(
            {
                "error": {
                    "code": "internal_error",
                    "message": tr(
                        f"Clipen 內部發生錯誤，可以再試一次。還是不行的話，{how()}，把紀錄整理給我們。",
                        f"Something went wrong inside Clipen. Try again; if it happens again, {how()} to put the log together for us.",
                    ),
                }
            },
            status_code=500,
        )

    told_already: dict[str, float] = {}

    async def project_error_response(error: ProjectError) -> JSONResponse:
        # What Clipen could not do is in its log too, with what was behind it; a page that asks every few seconds writes it once a minute.
        if error.status_code >= 500 and time.monotonic() - told_already.get(error.code, -60) >= 60:
            told_already[error.code] = time.monotonic()
            await run_in_threadpool(errorlog.note, f"answered {error.status_code} {error.code}", error)
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message}},
            status_code=error.status_code,
        )

    async def list_projects(_: Request) -> Response:
        try:
            projects, unreadable = await run_in_threadpool(require_workspace().read_projects)
            # Those that are damaged are told beside the others, which open as ever.
            body = {"projects": [project.to_public() for project in projects], "unreadable": unreadable}
            # Where these projects live, and other folders Clipen was started from that hold projects,
            # so an empty list from the wrong folder never looks like lost work.
            if workspace_location is not None:
                body["workspace"] = workspace_location
            return JSONResponse(body)
        except ProjectError as error:
            return await project_error_response(error)

    async def get_project(request: Request) -> Response:
        try:
            project = await run_in_threadpool(
                require_workspace().project_with_standing, request.path_params["project_id"]
            )
            if prepare_footage is not None and project.project_id not in opened_projects:
                opened_projects.add(project.project_id)
                await run_in_threadpool(prepare_footage, project.project_id)
            return JSONResponse({"project": project.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    def require_importer():
        if importer is None:
            raise ProjectError("import_unavailable", "這個版本不能匯入作品。", status_code=404)
        return importer

    async def find_imports(request: Request) -> Response:
        """Projects the desktop app can import: those npm's Clipen noted, or those in a folder the person picks in
        the native dialog. The page is given a token for each and never sends a path."""
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "choose"})
            validate_request_id(payload["request_id"])
            finder = require_importer()
            if payload["choose"] is not True:
                found = await run_in_threadpool(finder.known)
            else:
                prompt = tr("選擇以前啟動 Clipen 的資料夾", "Choose the folder Clipen was started in")
                folder = await run_in_threadpool(require_workspace().picker.choose_folder, prompt)
                if folder is None:
                    return Response(status_code=204)
                found = await run_in_threadpool(finder.below, folder)
            return JSONResponse(
                {
                    "projects": [item.to_public() for item in found],
                    "free_bytes": await run_in_threadpool(finder.free_bytes),
                    "place": finder.place(),
                }
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def import_project(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "token"})
            validate_request_id(payload["request_id"])
            project_id = await run_in_threadpool(require_importer().bring, payload["token"])
            return JSONResponse({"project_id": project_id}, status_code=201)
        except ProjectError as error:
            return await project_error_response(error)

    async def tidy_import(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "token"})
            validate_request_id(payload["request_id"])
            return JSONResponse({"freed_bytes": await run_in_threadpool(require_importer().tidy, payload["token"])})
        except ProjectError as error:
            return await project_error_response(error)

    async def project_sizes(request: Request) -> Response:
        from clipen.bootstrap import clipen_data_root
        from clipen.projects.tidying import ProjectTidier

        try:
            return JSONResponse(await run_in_threadpool(ProjectTidier(require_workspace().repository, clipen_data_root()).sizes))
        except ProjectError as error:
            return await project_error_response(error)

    async def tidy_project(request: Request) -> Response:
        from clipen.projects.tidying import ProjectTidier

        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id"})
            validate_request_id(payload["request_id"])
            tidier = ProjectTidier(require_workspace().repository)
            freed = await run_in_threadpool(tidier.tidy, request.path_params["project_id"])
            return JSONResponse({"freed_bytes": freed})
        except ProjectError as error:
            return await project_error_response(error)

    async def tidy_beside_projects(request: Request) -> Response:
        # What Clipen keeps outside of the projects and makes again.
        from clipen.bootstrap import clipen_data_root
        from clipen.projects.tidying import ProjectTidier

        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id"})
            validate_request_id(payload["request_id"])
            tidier = ProjectTidier(require_workspace().repository, clipen_data_root())
            return JSONResponse({"freed_bytes": await run_in_threadpool(tidier.tidy_beside)})
        except ProjectError as error:
            return await project_error_response(error)

    async def create_project(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "name"})
            project = await run_in_threadpool(
                require_workspace().create_project,
                payload["request_id"],
                payload["name"],
            )
            return JSONResponse({"project": project.to_public()}, status_code=201)
        except ProjectError as error:
            return await project_error_response(error)

    async def update_details(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "expected_revision", "name", "brief"})
            project = await run_in_threadpool(
                require_workspace().update_details,
                request.path_params["project_id"],
                payload["request_id"],
                payload["expected_revision"],
                payload["name"],
                payload["brief"],
            )
            return JSONResponse({"project": project.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    async def select_directory(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "role"})
            selection = await run_in_threadpool(
                require_workspace().select_directory,
                payload["request_id"],
                parse_role(payload["role"]),
            )
            if selection is None:
                return Response(status_code=204)
            return JSONResponse({"selection": selection})
        except ProjectError as error:
            return await project_error_response(error)

    async def close_picker(request: Request) -> Response:
        """The person called off picking a folder on the page: the system's own window goes too."""
        try:
            require_fields(await read_json(request), set())
            await run_in_threadpool(require_workspace().close_picker)
            return Response(status_code=204)
        except ProjectError as error:
            return await project_error_response(error)

    async def leave_checks(project_id: str) -> None:
        """A check of the folder the project had before is over the moment it has another, or none."""
        if inventories is not None:
            inventories.disks.forget(project_id)
            await run_in_threadpool(inventories.leave, project_id)

    async def set_directory(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(
                payload,
                {
                    "request_id",
                    "expected_revision",
                    "role",
                    "selection_token",
                },
            )
            project = await run_in_threadpool(
                require_workspace().set_directory,
                request.path_params["project_id"],
                payload["request_id"],
                payload["expected_revision"],
                parse_role(payload["role"]),
                payload["selection_token"],
            )
            await leave_checks(request.path_params["project_id"])
            return JSONResponse({"project": project.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    async def remove_directory(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "expected_revision", "role"})
            project = await run_in_threadpool(
                require_workspace().remove_directory,
                request.path_params["project_id"],
                payload["request_id"],
                payload["expected_revision"],
                parse_role(payload["role"]),
            )
            await leave_checks(request.path_params["project_id"])
            return JSONResponse({"project": project.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    async def delete_project(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(
                payload,
                {
                    "request_id",
                    "expected_revision",
                    "confirmation_name",
                },
            )
            project_id = await run_in_threadpool(
                require_workspace().delete_project,
                request.path_params["project_id"],
                payload["request_id"],
                payload["expected_revision"],
                payload["confirmation_name"],
            )
            return JSONResponse({"deleted_project_id": project_id})
        except ProjectError as error:
            return await project_error_response(error)

    async def preview_media(request: Request) -> Response:
        """The person's own file, only ever read. With small=1, for a look in passing, its small stand-in where there is one."""
        try:
            if request.query_params.get("small") == "1":
                from clipen.editing.source_proxies import small_copy

                small = await run_in_threadpool(
                    small_copy, require_workspace().repository, request.path_params["project_id"], request.path_params["version_id"]
                )
                if small is not None:
                    return FileResponse(small, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})
            preview = await run_in_threadpool(
                require_media_previews().open,
                request.path_params["project_id"],
                request.path_params["version_id"],
            )
            range_header = request.headers.get("range")
            try:
                start, end = _media_range(range_header, preview.size)
            except ValueError:
                preview.close()
                return Response(
                    status_code=416,
                    headers={"Content-Range": f"bytes */{preview.size}"},
                )
            partial = range_header is not None
            headers = {
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
                "Cache-Control": "private, no-store",
            }
            if partial:
                headers["Content-Range"] = f"bytes {start}-{end}/{preview.size}"
            if request.method == "HEAD":
                preview.close()
                return Response(
                    status_code=206 if partial else 200,
                    media_type=preview.media_type,
                    headers=headers,
                )
            return StreamingResponse(
                preview.chunks(start, end),
                status_code=206 if partial else 200,
                media_type=preview.media_type,
                headers=headers,
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def preview_render_media(request: Request) -> Response:
        # Finished films are rendered by AI production and played or downloaded from here.
        try:
            from clipen.rendering import PreviewRenderRepository

            path = await run_in_threadpool(
                PreviewRenderRepository(require_workspace().repository).media_path,
                request.path_params["project_id"],
                request.path_params["render_id"],
            )
            return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})
        except ProjectError as error:
            return await project_error_response(error)

    async def ai_doing(request: Request) -> Response:
        """What the AI is at right now, asked for often while it works."""
        from clipen.editing import doing

        try:
            of = require_edit_agents().repository, request.path_params["project_id"], request.path_params["run_id"]
            if element := request.query_params.get("element"):
                return JSONResponse(await run_in_threadpool(doing.stands, *of, element[:400]), headers={"Cache-Control": "no-store"})
            after = request.query_params.get("after", "0")
            if not after.isdecimal() or len(after) > 12:
                raise ProjectError("command_invalid", "指令格式不正確。", status_code=422)
            told = await run_in_threadpool(doing.doing, *of, int(after))
            return JSONResponse(told, headers={"Cache-Control": "no-store"})
        except ProjectError as error:
            return await project_error_response(error)

    async def shot_piece(request: Request) -> Response:
        """A shot of a change that is there already, to be seen in its place before the film is made."""
        from clipen.editing import doing

        try:
            path = await run_in_threadpool(doing.piece, require_edit_agents().repository, request.path_params["project_id"], request.path_params["run_id"], request.path_params["name"])
            return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, max-age=3600"})
        except ProjectError as error:
            return await project_error_response(error)

    async def workbench_live(request: Request) -> Response:
        # A free design playing in the person's browser, and the cut it plays over.
        try:
            from clipen.editing.visual_preview import kept_cut, live_page

            coordinator = require_edit_agents()
            project, run = request.path_params["project_id"], request.path_params["run_id"]
            revision = request.query_params.get("revision", "")
            if request.path_params["part"] == "cut":
                path = await run_in_threadpool(kept_cut, coordinator.repository, project, run, revision)
                return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})
            if request.path_params["part"] == "caption":
                from clipen.editing.visual_preview import caption_page

                item = request.query_params.get("item", "")
                draft = None
                if request.query_params.get("draft"):
                    try:
                        padded = request.query_params["draft"]
                        draft = json.loads(base64.urlsafe_b64decode(padded + "=" * (-len(padded) % 4)))
                    except (ValueError, UnicodeDecodeError) as error:
                        raise ProjectError("caption_text_invalid", "字幕設定格式不正確。", status_code=422) from error
                page = await run_in_threadpool(
                    caption_page, coordinator.repository, project, run, revision, item, draft
                )
                return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
            if request.path_params["part"] != "page":
                raise ProjectError("not_found", "找不到這個項目。", status_code=404)
            try:
                padded = request.query_params.get("draft", "")
                draft = json.loads(base64.urlsafe_b64decode(padded + "=" * (-len(padded) % 4)))
            except (ValueError, UnicodeDecodeError) as error:
                raise ProjectError("component_invalid", "畫面效果設定格式不正確。", status_code=422) from error
            page = await run_in_threadpool(live_page, coordinator.repository, project, run, revision, draft)
            return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
        except ProjectError as error:
            return await project_error_response(error)

    async def component_font(request: Request) -> Response:
        # The fonts Clipen carries, for a live design in its sealed frame (which has no origin of its own).
        from importlib.resources import files

        from clipen.rendering.custom_render import FONTS

        name = request.path_params["name"]
        if name.startswith("fetched/"):
            from clipen.rendering.fetched_fonts import root

            base = root().resolve()
            path = (base / name[len("fetched/") :]).resolve()
            if not (path.is_relative_to(base) and path.is_file() and path.suffix.lower() in {".ttf", ".otf"}):
                return Response(status_code=404)
        elif name in FONTS:
            path = Path(str(files("clipen.rendering").joinpath("fonts", name)))
        else:
            return Response(status_code=404)
        return FileResponse(
            path, media_type="font/ttf", headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=86400"}
        )

    async def project_cover(request: Request) -> Response:
        # A still cut from the project's own footage for its card on the home page.
        try:
            from clipen.rendering import ProjectCoverRepository

            path = await run_in_threadpool(
                ProjectCoverRepository(require_workspace().repository).cover,
                request.path_params["project_id"],
            )
            # Read whole: a newer still may take this file's place before it is sent.
            picture = await run_in_threadpool(path.read_bytes)
            return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
        except FileNotFoundError:
            return JSONResponse(
                {"error": {"code": "cover_unavailable", "message": "這個作品的封面正在更新。"}}, status_code=404
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def inventory_asset_thumb(request: Request) -> Response:
        # A cached small thumbnail for one clip or photo in the footage bin.
        try:
            from clipen.rendering import ProjectCoverRepository

            path = await run_in_threadpool(
                ProjectCoverRepository(require_workspace().repository).asset_thumb,
                request.path_params["project_id"],
                request.path_params["asset_id"],
            )
            return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
        except ProjectError as error:
            return await project_error_response(error)

    async def footage_still(request: Request) -> Response:
        # A still of one clip at a moment in it, shown while the AI works.
        try:
            from clipen.rendering import ProjectCoverRepository

            try:
                at = float(request.query_params.get("at", "1"))
                width = int(request.query_params.get("w", "960"))
            except ValueError:
                raise ProjectError("command_invalid", "at 和 w 必須是數字。", status_code=422) from None
            path = await run_in_threadpool(
                ProjectCoverRepository(require_workspace().repository).footage_still,
                request.path_params["project_id"],
                request.path_params["version_id"],
                at,
                width,
            )
            picture = await run_in_threadpool(path.read_bytes)
            return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
        except FileNotFoundError:
            return JSONResponse(
                {"error": {"code": "cover_unavailable", "message": "這張畫面正在更新。"}}, status_code=404
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def edit_agent_status(request: Request) -> Response:
        try:
            result = await run_in_threadpool(
                require_edit_agents().status,
                request.path_params["project_id"],
            )
            return JSONResponse(result)
        except ProjectError as error:
            return await project_error_response(error)

    async def edit_agent_export(request: Request) -> Response:
        try:
            path = await run_in_threadpool(
                require_edit_agents().export_path,
                request.path_params["project_id"],
                request.path_params["run_id"],
                request.path_params["revision_id"],
            )
            return FileResponse(path, media_type="application/json", filename=path.name)
        except ProjectError as error:
            return await project_error_response(error)

    async def production_skills(request: Request) -> Response:
        from clipen.skills import list_skills

        return JSONResponse({"skills": list_skills()})

    async def production_style_preview(request: Request) -> Response:
        import base64

        from clipen.skills import get_skill
        from clipen.skills.visual_styles import public_styles

        try:
            skill = get_skill(request.path_params["skill_id"])
            identifier = request.path_params["style_id"]
            style = next(
                (s for s in public_styles(skill) if s["visual_style_id"] == identifier and "preview_resource" in s),
                None,
            )
            if style is None:
                raise ProjectError("visual_style_unavailable", "找不到這套畫面風格。", status_code=404)
            asset = skill["assets"][style["preview_resource"]]
            return Response(
                base64.b64decode(asset["data"], validate=True),
                media_type="image/png",
                headers={"Cache-Control": "no-cache"},
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def start_production(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(
                payload,
                {"request_id", "consent", "skill_id", "intent"},
                {
                    "max_tool_calls",
                    "max_preview_renders",
                    "visual_style_id",
                    "font_style_id",
                    "target_duration_seconds",
                    "music_asset_id",
                    "template_id",
                    "aspect_ratio",
                    "editing_skill_ids",
                    "review_sample",
                    "captions",
                    "caption_language",
                    "no_music",
                    "brief_overruled",
                },
            )
            run = await run_in_threadpool(
                require_edit_agents().start,
                request.path_params["project_id"],
                payload["request_id"],
                payload["consent"],
                production={
                    "skill_id": payload["skill_id"],
                    "intent": payload["intent"],
                    **(
                        {
                            key: payload[key]
                            for key in (
                                "visual_style_id",
                                "font_style_id",
                                "target_duration_seconds",
                                "music_asset_id",
                                "template_id",
                                "aspect_ratio",
                                "editing_skill_ids",
                                "captions",
                                "caption_language",
                                "no_music",
                                "brief_overruled",
                            )
                            if key in payload
                        }
                    ),
                },
                max_tool_calls=payload.get("max_tool_calls", FILM_TOOL_CALLS),
                max_preview_renders=payload.get("max_preview_renders", 8),
            )
            return JSONResponse({"run": run.to_public()}, status_code=202)
        except (TypeError, ValueError) as error:
            return await project_error_response(ProjectError("command_invalid", str(error), status_code=422))
        except ProjectError as error:
            return await project_error_response(error)

    async def skill_document(request: Request) -> Response:
        """Read-only text of a skill and the skills it extends, for review in the UI."""
        from clipen.skills import get_skill

        try:
            skill = await run_in_threadpool(get_skill, request.path_params["skill_id"])
            chain = [
                {
                    **{k: entry[k] for k in ("skill_id", "version", "source")},
                    "content": skill["resources"][entry["resource"]],
                    "references": sorted(
                        k
                        for k in skill["resources"]
                        if k.startswith(entry["resource"].rsplit("/", 1)[0] + "/") and k != entry["resource"]
                    ),
                }
                for entry in skill["skill_chain"]
            ]
            return JSONResponse({"skill_id": skill["skill_id"], "name": skill["name"], "chain": chain})
        except ProjectError as error:
            return await project_error_response(error)

    async def skill_library_status(_: Request) -> Response:
        from clipen.skills import skill_library

        try:
            return JSONResponse({"skills": await run_in_threadpool(skill_library().list)})
        except ProjectError as error:
            return await project_error_response(error)

    async def import_skill(request: Request) -> Response:
        """Import a folder the user picks in the native dialog; the browser never sends a path."""
        from clipen.skills import skill_library

        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id"})
            validate_request_id(payload["request_id"])
            folder = await run_in_threadpool(require_workspace().picker.choose_folder, tr("選擇樣板的資料夾"))
            if folder is None:
                return Response(status_code=204)
            package, there = await run_in_threadpool(skill_library().take_in, folder)
            return JSONResponse(brought(package, there), status_code=200 if there else 201)
        except ProjectError as error:
            return await project_error_response(error)

    async def skill_version(_: Request) -> Response:
        """Which built-in Skills new films are started with: Clipen's own, or a small update file over them."""
        from clipen.skills.catalog import updates

        try:
            return JSONResponse(await run_in_threadpool(updates().status))
        except ProjectError as error:
            return await project_error_response(error)

    async def update_skills(request: Request) -> Response:
        """A Skill update the person picked or dropped here; checked whole before anything is used."""
        from clipen.skills.catalog import updates
        from clipen.skills.updates import MOST_BYTES

        try:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > MOST_BYTES:
                    break
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                text = ""
            return JSONResponse(await run_in_threadpool(updates().apply, text), status_code=201)
        except ProjectError as error:
            return await project_error_response(error)

    async def use_skills(request: Request) -> Response:
        from clipen.skills.catalog import updates

        try:
            payload = await read_json(request)
            require_fields(payload, {"which"})
            return JSONResponse(await run_in_threadpool(updates().use, payload["which"]))
        except ProjectError as error:
            return await project_error_response(error)

    async def remove_skill(request: Request) -> Response:
        from clipen.skills import skill_library

        try:
            require_fields(await read_json(request), set())
            await run_in_threadpool(skill_library().remove, request.path_params["skill_id"])
            return JSONResponse({"removed": request.path_params["skill_id"]})
        except ProjectError as error:
            return await project_error_response(error)

    async def production_prompt_history(request: Request) -> Response:
        try:
            from clipen.editing.prompt_history import history, save

            repository = require_edit_agents().repository
            if request.method == "GET":
                offset = int(request.query_params.get("offset", "0"))
                limit = int(request.query_params.get("limit", "30"))
                if not 0 <= offset <= 100000 or not 1 <= limit <= 100:
                    raise ValueError(tr("分頁參數無效。"))
                return JSONResponse(
                    await run_in_threadpool(history, repository, request.query_params.get("project_id"), offset, limit)
                )
            payload = await read_json(request)
            require_fields(payload, {"request_id", "kind", "text"})
            return JSONResponse(
                await run_in_threadpool(
                    save,
                    repository,
                    request.path_params["project_id"],
                    payload["request_id"],
                    payload["kind"],
                    payload["text"],
                ),
                status_code=201,
            )
        except ProjectError as error:
            return await project_error_response(error)
        except (TypeError, ValueError) as error:
            return await project_error_response(ProjectError("prompt_invalid", str(error), status_code=422))

    async def production_workbench(request: Request) -> Response:
        try:
            from clipen.editing.workbench import state, tools_for

            coordinator = require_edit_agents()
            project = request.path_params["project_id"]
            run = request.path_params["run_id"]
            if request.method == "GET":
                return JSONResponse(await run_in_threadpool(state, coordinator.repository, project, run))
            payload = await read_json(request)
            operation = request.path_params["operation"]
            if operation == "edit":
                require_fields(payload, {"tool", "arguments", "expected_revision_id", "mutation_id"})
                if not isinstance(payload["arguments"], dict):
                    raise ProjectError("command_invalid", "編輯參數必須是物件。", status_code=422)
                result = await run_in_threadpool(
                    coordinator.workbench_edit,
                    project,
                    run,
                    payload["tool"],
                    payload["arguments"],
                    payload["expected_revision_id"],
                    payload["mutation_id"],
                )
            elif operation == "refine":
                require_fields(
                    payload,
                    {"request_id", "expected_revision_id", "instruction", "consent"},
                    {"music_asset_id", "expected_references_version", "editing_skill_ids", "scope", "draw_again"},
                )
                result = {
                    "run": (
                        await run_in_threadpool(
                            coordinator.refine,
                            project,
                            run,
                            payload["request_id"],
                            payload["expected_revision_id"],
                            payload["instruction"],
                            payload["consent"],
                            payload.get("music_asset_id"),
                            payload.get("expected_references_version"),
                            payload.get("editing_skill_ids"),
                            payload.get("scope"),
                            payload.get("draw_again") is True,
                        )
                    ).to_public()
                }
            elif operation == "reference":
                require_fields(
                    payload, {"expected_revision_id", "expected_version", "mutation_id"}, {"reference", "delete_id"}
                )
                from clipen.editing.refinement_references import update

                result = await run_in_threadpool(
                    update,
                    coordinator.repository,
                    project,
                    run,
                    payload["expected_revision_id"],
                    payload["expected_version"],
                    payload["mutation_id"],
                    payload.get("reference"),
                    payload.get("delete_id"),
                )
            elif operation == "caption_language":
                from clipen.editing import film_elements

                require_fields(payload, {"expected_revision_id", "request_id", "show"})
                result = await run_in_threadpool(
                    film_elements.caption_language,
                    coordinator.repository,
                    project,
                    run,
                    payload["expected_revision_id"],
                    payload["request_id"],
                    payload["show"],
                )
                beside.note(
                    "captions",
                    f"turned to {'what was spoken' if payload['show'] == 'spoken' else 'the language of the request'} by the person",
                )
            elif operation == "shots_again":
                from clipen.editing import film_elements

                require_fields(payload, {"expected_revision_id", "request_id"})
                result = await run_in_threadpool(
                    film_elements.again,
                    coordinator.repository,
                    project,
                    run,
                    payload["expected_revision_id"],
                    payload["request_id"],
                )
            elif operation in ("caption_write", "caption_leave_out"):
                from clipen.editing import film_elements, one_film

                if operation == "caption_write":
                    require_fields(payload, {"expected_revision_id", "request_id", "place", "words"})
                    result = await run_in_threadpool(
                        film_elements.caption,
                        coordinator.repository,
                        project,
                        run,
                        payload["expected_revision_id"],
                        payload["request_id"],
                        payload["place"],
                        payload["words"],
                    )
                else:
                    require_fields(payload, {"place", "off"})
                    if (
                        not isinstance(payload["place"], str)
                        or len(payload["place"]) > 80
                        or not isinstance(payload["off"], bool)
                    ):
                        raise ProjectError("command_invalid", "找不到這個標記。", status_code=422)
                    await run_in_threadpool(
                        one_film.leave_out, coordinator.repository.projects, project, payload["place"], payload["off"]
                    )
                    result = {"place": payload["place"], "off": payload["off"]}
            elif operation in ("element", "elements_move", "elements_edit", "elements_back", "sound", "elements_moving", "elements_stop"):
                from clipen.editing import film_elements

                if operation == "element":
                    require_fields(payload, {"expected_revision_id", "element"}, {"frame", "style"})
                    result = await run_in_threadpool(
                        film_elements.look,
                        coordinator.repository,
                        project,
                        run,
                        payload["expected_revision_id"],
                        payload["element"],
                        payload.get("frame"),
                        payload.get("style"),
                    )
                elif operation == "elements_move":
                    require_fields(payload, {"expected_revision_id", "request_id", "moves"})
                    result = await run_in_threadpool(
                        film_elements.move,
                        coordinator.repository,
                        project,
                        run,
                        payload["expected_revision_id"],
                        payload["request_id"],
                        payload["moves"],
                    )
                elif operation == "elements_edit":
                    require_fields(payload, {"expected_revision_id", "request_id", "changes"})
                    result = await run_in_threadpool(
                        film_elements.edit,
                        coordinator.repository,
                        project,
                        run,
                        payload["expected_revision_id"],
                        payload["request_id"],
                        payload["changes"],
                    )
                elif operation == "sound":
                    require_fields(payload, {"expected_revision_id", "request_id", "element", "said"})
                    result = await run_in_threadpool(
                        film_elements.sound,
                        coordinator.repository,
                        project,
                        run,
                        payload["expected_revision_id"],
                        payload["request_id"],
                        payload["element"],
                        payload["said"],
                    )
                else:
                    require_fields(payload, set())
                    result = {"elements_stop": film_elements.cancel, "elements_back": film_elements.back}.get(operation, film_elements.state)(run)
            elif operation == "frame":
                require_fields(payload, {"expected_revision_id", "frame"}, {"component", "slip", "without", "join"})
                from clipen.editing.visual_preview import frame

                result = await run_in_threadpool(
                    frame,
                    coordinator.repository,
                    project,
                    run,
                    payload["expected_revision_id"],
                    payload["frame"],
                    payload.get("component"),
                    payload.get("slip"),
                    payload.get("without"),
                    payload.get("join"),
                )
            elif operation == "render":
                require_fields(payload, {"expected_revision_id"})
                result = await run_in_threadpool(
                    coordinator.workbench_render, project, run, payload["expected_revision_id"]
                )
            elif operation == "render_cancel":
                require_fields(payload, set())
                result = await run_in_threadpool(coordinator.cancel_workbench_render, project, run)
            elif operation == "export":
                require_fields(payload, set())
                result = await run_in_threadpool(
                    lambda: tools_for(coordinator.repository, project, run).export_edit().payload
                )
            elif operation == "film_export":
                require_fields(payload, {"expected_revision_id", "short_side", "quality"})
                from clipen.editing import film_export, one_film
                from clipen.editing.workbench import idle

                if (one_film.OWN_WORK.get(run) or {}).get("step") == "make":
                    # The person has seen an unfinished version; what they want is the film it becomes.
                    waiting = (
                        film_export.start_when_made,
                        coordinator.repository,
                        project,
                        run,
                        payload["short_side"],
                        payload["quality"],
                    )
                    return JSONResponse(await run_in_threadpool(*waiting))
                run_state = await run_in_threadpool(idle, coordinator.repository, project, run)
                if run_state.current_revision_id != payload["expected_revision_id"]:
                    raise ProjectError("revision_conflict", "影片已更新，請重新讀取。", status_code=409)
                result = await run_in_threadpool(
                    film_export.start, coordinator.repository, project, run, payload["short_side"], payload["quality"]
                )
            elif operation == "film_export_place":
                # A folder picked in the system's own dialog, or back to beside the footage; never a path from the page.
                require_fields(payload, {"choose"})
                from clipen.editing import film_export

                folder = None
                if payload["choose"] is True:
                    prompt = tr("選擇影片要存在哪裡", "Choose where to save the film")
                    folder = await run_in_threadpool(require_workspace().picker.choose_folder, prompt)
                    if folder is None:
                        return Response(status_code=204)
                result = await run_in_threadpool(film_export.choose_place, coordinator.repository, project, folder)
            elif operation == "film_export_clear":
                require_fields(payload, set())
                from clipen.editing import film_export

                await run_in_threadpool(film_export.clear_4k, coordinator.repository, project, run)
                result = {"cleared": True}
            elif operation == "film_export_cancel":
                require_fields(payload, set())
                from clipen.editing import film_export

                result = {"job": film_export.cancel(project, run)}
                if result["job"] is None:
                    await run_in_threadpool(film_export.forget_cut_short, coordinator.repository, project, run)
            elif operation in ("cover", "cover_set", "cover_write", "cover_stop"):
                require_fields(payload, {"expected_revision_id"}, {"set"} if operation == "cover_set" else set())
                from clipen.editing import cover

                film = (coordinator.repository, project, run, payload["expected_revision_id"])
                if operation == "cover_set":
                    await run_in_threadpool(cover.choose, *film, payload.get("set"))
                elif operation == "cover_write":
                    await run_in_threadpool(cover.write, *film, asked_ai)
                elif operation == "cover_stop":
                    cover.stop(run)
                result = await run_in_threadpool(cover.look, *film)
            elif operation in ("film_style", "film_style_write", "film_style_stop"):
                require_fields(payload, set())
                styles = require_film_styles()
                result = await run_in_threadpool(
                    {"film_style": styles.state, "film_style_write": styles.begin, "film_style_stop": styles.cancel}[
                        operation
                    ],
                    project,
                    run,
                )
            elif operation == "film_style_save":
                require_fields(payload, {"title", "picture"})
                result = await run_in_threadpool(
                    require_film_styles().add_to_library, project, run, payload["title"], payload["picture"]
                )
                beside.note("editing style", "kept in the library")
            elif operation == "style_skill_add":
                require_fields(payload, set(), {"likes", "avoid"})
                from clipen.editing.style_skill import add_to_library
                from clipen.editing.workbench import idle

                await run_in_threadpool(idle, coordinator.repository, project, run)
                from clipen.editing.whole_file import film_file

                timeline = coordinator.repository.current_revision(project, run).timeline
                if film_file(coordinator.repository.projects, project, timeline) is not None:
                    raise ProjectError(
                        "command_invalid",
                        tr(
                            "這支片的剪輯風格還不能存成樣板，下一版會補上。",
                            "This film's editing style cannot be saved as a template yet; the next version can.",
                        ),
                        status_code=409,
                    )
                result = await run_in_threadpool(
                    add_to_library, coordinator.repository, project, run, payload if payload else None
                )
            elif operation == "film_export_reveal":
                require_fields(payload, set())
                from clipen.editing import film_export

                await run_in_threadpool(film_export.reveal_last, project, run)
                result = {}
            elif operation == "resolve":
                require_fields(payload, set())
                from clipen.editing.resolve_export import export_resolve, reveal
                from clipen.editing.workbench import idle

                await run_in_threadpool(idle, coordinator.repository, project, run)
                result = await run_in_threadpool(export_resolve, coordinator.repository, project, run)
                await run_in_threadpool(reveal, Path(result["fcpxml"]))
            else:
                raise ProjectError("command_invalid", "不支援這個編輯操作。", status_code=404)
            return JSONResponse(result)
        except ProjectError as error:
            return await project_error_response(error)
        except (TypeError, ValueError) as error:
            return await project_error_response(ProjectError("command_invalid", str(error), status_code=422))

    async def earlier_version(request: Request) -> Response:
        # One version of the film as its timeline had it, to be watched beside its own picture.
        try:
            from clipen.editing.workbench import earlier

            named = (request.path_params[name] for name in ("project_id", "run_id", "revision_id"))
            return JSONResponse(await run_in_threadpool(earlier, require_edit_agents().repository, *named))
        except ProjectError as error:
            return await project_error_response(error)

    async def earlier_version_film(request: Request) -> Response:
        # The film of an earlier version that was let go of to make room: how far making it again is, and beginning or stopping that.
        try:
            from clipen.editing import earlier_film

            project_id, run_id, revision_id = (request.path_params[name] for name in ("project_id", "run_id", "revision_id"))
            repository = require_edit_agents().repository
            if request.method == "GET":
                return JSONResponse(await run_in_threadpool(earlier_film.state, repository, project_id, run_id, revision_id))
            payload = await read_json(request)
            require_fields(payload, {"request_id", "stop"})
            validate_request_id(payload["request_id"])
            if payload["stop"] is True:
                await run_in_threadpool(earlier_film.stop, project_id, revision_id)
                return JSONResponse({"state": "gone", "progress": 0.0, "preview_url": None})
            return JSONResponse(await run_in_threadpool(earlier_film.make, repository, project_id, run_id, revision_id))
        except ProjectError as error:
            return await project_error_response(error)

    async def film_export_status(request: Request) -> Response:
        # The sizes this film can be exported at, and the export under way or last finished.
        try:
            from clipen.editing.film_export import options

            return JSONResponse(
                await run_in_threadpool(
                    options,
                    require_edit_agents().repository,
                    request.path_params["project_id"],
                    request.path_params["run_id"],
                    2160 if request.query_params.get("side") == "2160" else None,
                    request.query_params.get("quality", "best"),
                )
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def live_cut(request: Request) -> Response:
        # Whether the cut a live design plays over is ready; without one, it is made in the background.
        try:
            from clipen.editing.visual_preview import prepare_cut

            revision = (await read_json(request)).get("revision")
            if not isinstance(revision, str):
                raise ProjectError("live_cut_invalid", "缺少影片版本。", status_code=422)
            return JSONResponse(
                await run_in_threadpool(
                    prepare_cut,
                    require_edit_agents().repository,
                    request.path_params["project_id"],
                    request.path_params["run_id"],
                    revision,
                )
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def production_replay(request: Request) -> Response:
        # The AI's saved steps, for watching the edit take shape.
        try:
            from clipen.editing.workbench import replay

            coordinator = require_edit_agents()
            after = request.query_params.get("after", "-1")
            if not after.lstrip("-").isdigit():
                raise ProjectError("command_invalid", "after 必須是整數。", status_code=422)
            return JSONResponse(
                await run_in_threadpool(
                    replay,
                    coordinator.repository,
                    request.path_params["project_id"],
                    request.path_params["run_id"],
                    int(after),
                )
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def nothing_drawn(request: Request) -> Response:
        # The page still asks what an AI of the earlier flow is drawing; no AI draws that way any more.
        return JSONResponse({"sketches": []} if request.url.path.endswith("/sketches") else {"streams": False})

    async def production_music(request: Request) -> Response:
        from clipen.editing.music_choices import music_choices
        from clipen.editing.production_media import AgentAudioStore
        from clipen.editing.workbench import import_music

        project = request.path_params["project_id"]
        directory = None
        try:
            coordinator = require_edit_agents()
            # Resolve and authorize the project before creating any upload data.
            coordinator.repository.projects.get_project(project)
            store = AgentAudioStore(coordinator.repository.projects, project)
            if request.method == "GET":
                return JSONResponse({"assets": music_choices(store)})
            latest = coordinator.repository.latest(project)
            if latest and latest.state in {"queued", "running"}:
                raise ProjectError("edit_agent_busy", "請先停止 AI 製作，再上傳配樂。", status_code=409)
            name = request.query_params.get("filename", "")
            if not name or len(name) > 160 or "/" in name or "\\" in name or "\x00" in name:
                raise ProjectError("music_invalid", "音樂檔名無效。", status_code=422)
            suffix = Path(name).suffix.lower()
            if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".aif"}:
                raise ProjectError(
                    "music_invalid", "請選擇 MP3、WAV、M4A、AAC、FLAC、OGG 或 AIFF 音樂檔。", status_code=422
                )
            directory = store.directory / ("upload-" + secrets.token_hex(16))
            directory.mkdir(mode=0o700)
            path = directory / ("music" + suffix)
            size = 0
            with path.open("xb") as output:
                path.chmod(0o600)
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > 128 * 1024 * 1024:
                        raise ProjectError("body_too_large", "音樂檔上限為 128 MB。", status_code=413)
                    output.write(chunk)
            if not size:
                raise ProjectError("music_invalid", "音樂檔是空的。", status_code=422)
            asset = await run_in_threadpool(import_music, coordinator.repository, project, path, name)
            directory = None
            return JSONResponse({"asset": asset}, status_code=201)
        except ProjectError as error:
            return await project_error_response(error)
        finally:
            if directory is not None:
                import shutil

                shutil.rmtree(directory)

    async def production_footage_music(request: Request) -> Response:
        """Sound files from the footage check, each with what it seems to be; POST copies one into the project's music, PATCH takes
        down what the person says one is."""
        from clipen.editing.workbench import footage_sounds, import_footage_music, say_what_sounds

        project = request.path_params["project_id"]
        try:
            coordinator = require_edit_agents()
            coordinator.repository.projects.get_project(project)
            if request.method == "GET":
                return JSONResponse({"files": await run_in_threadpool(footage_sounds, coordinator.repository, project)})
            if request.method == "PATCH":
                payload = await read_json(request)
                require_fields(payload, {"version_id", "kind"})
                files = await run_in_threadpool(
                    say_what_sounds, coordinator.repository, project, payload["version_id"], payload["kind"]
                )
                return JSONResponse({"files": files})
            latest = coordinator.repository.latest(project)
            if latest and latest.state in {"queued", "running"}:
                raise ProjectError("edit_agent_busy", "請先停止 AI 製作，再換配樂。", status_code=409)
            payload = await read_json(request)
            require_fields(payload, {"version_id"})
            asset = await run_in_threadpool(
                import_footage_music, coordinator.repository, project, payload["version_id"]
            )
            return JSONResponse({"asset": asset}, status_code=201)
        except ProjectError as error:
            return await project_error_response(error)

    async def production_music_listen(request: Request) -> Response:
        """One stored music track, so the person can hear it before choosing it."""
        from clipen.editing.workbench import music_file

        project = request.path_params["project_id"]
        try:
            coordinator = require_edit_agents()
            coordinator.repository.projects.get_project(project)
            path = await run_in_threadpool(music_file, coordinator.repository, project, request.path_params["asset_id"])
            return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "audio/mpeg")
        except ProjectError as error:
            return await project_error_response(error)

    async def own_brand(request: Request) -> Response:
        """The person's own typefaces and colours, there for every film. POST adds a typeface, PATCH sets the colours, DELETE takes a
        typeface out."""
        from clipen.rendering import own_brand as brand

        try:
            if request.method == "PATCH":
                payload = await read_json(request)
                require_fields(payload, {"colours"})
                try:
                    await run_in_threadpool(brand.set_colours, payload["colours"])
                except ValueError as error:
                    raise ProjectError("setting_invalid", tr("設定值無效。", "Invalid setting."), status_code=400) from error
            elif request.method == "DELETE":
                await run_in_threadpool(brand.remove, request.query_params.get("id", ""))
            elif request.method == "POST":
                name = Path(request.query_params.get("filename", "").replace("\\", "/")).name[:120]
                with tempfile.TemporaryDirectory(prefix="clipen-font-") as folder:
                    target, size = Path(folder) / f"font{Path(name).suffix.lower()[:5]}", 0
                    with target.open("xb") as output:
                        async for chunk in request.stream():
                            if (size := size + len(chunk)) > brand.MOST_BYTES:
                                break
                            output.write(chunk)
                    try:
                        if size > brand.MOST_BYTES or target.suffix not in brand.SUFFIXES:
                            raise brand.NotAFont(name)
                        await run_in_threadpool(brand.add, target)
                    except brand.NotAFont as error:
                        raise ProjectError(
                            "font_unreadable",
                            tr(f"「{name}」讀不出字型。可以放 TTF、OTF、TTC。", f"“{name}” is not a font Clipen can read. TTF, OTF and TTC work."),
                            status_code=422,
                        ) from error
            return JSONResponse(await run_in_threadpool(brand.public))
        except ProjectError as error:
            return await project_error_response(error)

    async def own_font(request: Request) -> Response:
        """One of the person's typefaces, as it was written anew when it was added: its name on the page is set in it."""
        from clipen.rendering import own_brand as brand

        path = await run_in_threadpool(brand.file_of, request.path_params["font_id"])
        if path is None:
            return JSONResponse({"error": {"code": "font_missing", "message": tr("找不到這個字型。", "This typeface is not there.")}}, status_code=404)
        return FileResponse(path, media_type="font/otf" if path.suffix == ".otf" else "font/ttf", headers={"Cache-Control": "private, max-age=86400"})

    async def project_brand(request: Request) -> Response:
        """Whether this film is made with the person's own typefaces and colours."""
        from clipen.rendering import own_brand as brand

        project = request.path_params["project_id"]
        try:
            projects = require_workspace().repository
            projects.get_project(project)
            if request.method == "PATCH":
                payload = await read_json(request)
                require_fields(payload, {"used"})
                await run_in_threadpool(brand.use_in, projects, project, payload["used"] is True)
            return JSONResponse(await run_in_threadpool(brand.public, projects, project))
        except ProjectError as error:
            return await project_error_response(error)

    async def add_footage(request: Request) -> Response:
        """One file added to the project's footage, from any folder or dropped on the page: copied into the
        project's own added-footage folder, ready for the next footage check."""
        from clipen.media.discovery import kind_for_name
        from clipen.media.models import AssetKind

        project = request.path_params["project_id"]
        target = None
        try:
            projects = require_workspace().repository
            projects.get_project(project)
            with projects.connect(project) as db:
                if db.execute(
                    "SELECT 1 FROM inventory_runs WHERE state IN ('queued','running','cancelling')"
                ).fetchone():
                    raise ProjectError("inventory_busy", "素材正在檢查，等檢查完成再加入。", status_code=409)
            name = request.query_params.get("filename", "")
            if not name or len(name) > 200 or "/" in name or "\\" in name or "\x00" in name or name.startswith("."):
                raise ProjectError("footage_invalid", "檔名無效。", status_code=422)
            if kind_for_name(name) not in {AssetKind.VIDEO, AssetKind.AUDIO, AssetKind.IMAGE}:
                raise ProjectError("footage_invalid", "只能加入影片、照片或聲音檔。", status_code=422)
            folder = await run_in_threadpool(projects.added_footage_folder, project)
            # Never replace a file already added: a second "IMG_0001.MOV" becomes "IMG_0001 2.MOV".
            stem, suffix = Path(name).stem, Path(name).suffix
            target, n = folder / name, 2
            while target.exists():
                target, n = folder / f"{stem} {n}{suffix}", n + 1
            size, final = 0, target
            coming = request.headers.get("content-length", "")
            if coming.isdigit() and shutil.disk_usage(folder).free < int(coming) + 512 * 1024 * 1024:
                raise ProjectError("disk_full", "磁碟空間不足，無法加入這個檔案。釋出空間後再試一次。", status_code=507)
            # Under a name the footage check passes over until all of it is there: one cut short never passes for the clip.
            target = folder / f".{uuid.uuid4().hex}.part"
            with target.open("xb") as output:
                target.chmod(0o600)
                async for chunk in request.stream():
                    size += len(chunk)
                    await run_in_threadpool(output.write, chunk)
            if not size:
                raise ProjectError("footage_invalid", "檔案是空的。", status_code=422)
            target.rename(final)
            target = None
            return JSONResponse({"name": final.name, "size_bytes": size}, status_code=201)
        except ProjectError as error:
            return await project_error_response(error)
        except OSError as error:
            stood = trouble.said(require_workspace().repository.root, error)
            if stood is None:
                raise
            return await project_error_response(stood)
        finally:
            if target is not None:
                target.unlink(missing_ok=True)

    async def resume_production(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"consent"}, {"provider"})
            run = await run_in_threadpool(
                require_edit_agents().resume,
                request.path_params["project_id"],
                request.path_params["run_id"],
                payload["consent"],
                payload.get("provider"),
            )
            return JSONResponse({"run": run.to_public()}, status_code=202)
        except ProjectError as error:
            return await project_error_response(error)

    async def auto_resume_production(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"enabled"})
            watcher = require_edit_agents().auto_resume
            if watcher is None:
                raise ProjectError("auto_resume_unavailable", "這次啟動沒有開啟自動繼續。", status_code=409)
            plan = await run_in_threadpool(
                watcher.set_enabled,
                request.path_params["project_id"],
                request.path_params["run_id"],
                payload["enabled"],
            )
            return JSONResponse({"auto_resume": plan})
        except ProjectError as error:
            return await project_error_response(error)

    async def cancel_edit_agent(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, set())
            run = await run_in_threadpool(
                require_edit_agents().cancel,
                request.path_params["project_id"],
                request.path_params["run_id"],
            )
            return JSONResponse({"run": run.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    async def inventory_status(request: Request) -> Response:
        try:
            coordinator = require_inventories()
            project_id = request.path_params["project_id"]
            latest, current = await run_in_threadpool(
                lambda: (
                    coordinator.repository.latest_here(project_id),
                    coordinator.repository.current_run(project_id),
                )
            )
            return JSONResponse(
                {
                    "latest": None if latest is None else latest.to_public() | ({} if latest.completed_at is not None or (found := coordinator.found(latest.run_id)) is None else {"found": found}),
                    "current": None if current is None else current.to_public(),
                    "slow_disk": coordinator.disks.slow(project_id),
                }
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def disk_speed(request: Request) -> Response:
        """Asked now and then while the page says that the disk is slow: once it is not, neither does the page."""
        try:
            return JSONResponse({"slow_disk": await run_in_threadpool(require_inventories().disks.once_more, request.path_params["project_id"])})
        except ProjectError as error:
            return await project_error_response(error)

    async def inventory_items(request: Request) -> Response:
        try:
            coordinator = require_inventories()
            offset = _query_integer(request, "offset", 0, minimum=0, maximum=1_000_000)
            limit = _query_integer(request, "limit", 100, minimum=1, maximum=200)
            project_id = request.path_params["project_id"]
            run_id = request.path_params["run_id"]
            run, page = await run_in_threadpool(
                lambda: (
                    coordinator.repository.get_run(project_id, run_id),
                    coordinator.repository.list_items(project_id, run_id, offset=offset, limit=limit),
                )
            )
            return JSONResponse({"inventory": run.to_public(), **page.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    async def start_inventory(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id", "expected_revision"})
            run = await run_in_threadpool(
                require_inventories().start,
                request.path_params["project_id"],
                payload["request_id"],
                payload["expected_revision"],
            )
            return JSONResponse({"inventory": run.to_public()}, status_code=202)
        except ProjectError as error:
            return await project_error_response(error)

    async def cancel_inventory(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, set())
            run = await run_in_threadpool(
                require_inventories().cancel,
                request.path_params["project_id"],
                request.path_params["run_id"],
            )
            return JSONResponse({"inventory": run.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    style_studies = None
    music_finds = None

    def require_music_finds():
        nonlocal music_finds
        if music_finds is None:
            from clipen.editing.music_finds import MusicFinds
            from clipen.editing.music_scout import MusicScout

            def scout():
                """Whichever AI is in use at the moment; None when none is ready."""
                if asked_once is None or not asked_once.usable():
                    return None
                return MusicScout(asked_once.ask, getattr(asked_once.adapter_factory, "display_name", "AI"))

            music_finds = MusicFinds(require_edit_agents().repository.projects, scout=scout)
        return music_finds

    def require_style_studies():
        """Learning a style asks the same AI as looking at footage does, whichever that is at the moment."""
        nonlocal style_studies
        if style_studies is None:
            from clipen.editing.style_study import FOLDER, StyleStudies
            from clipen.skills import skill_library

            style_studies = StyleStudies(
                skill_library().root.parent / FOLDER,
                asked_ai,
                skill_library,
            )
        return style_studies

    film_styles = None

    def require_film_styles():
        """What writes down the style of a finished film: the AI in use at the moment, asked once."""
        nonlocal film_styles
        if film_styles is None:
            from clipen.editing.film_style import FilmStyles
            from clipen.skills import skill_library

            film_styles = FilmStyles(
                require_edit_agents().repository, asked_ai, skill_library
            )
        return film_styles

    def asked_ai():
        """Whichever AI is in use, about to be asked; or the words for why it cannot be."""
        if asked_once is None:
            raise ProjectError("ai_unavailable", "請重新啟動 Clipen，才能請 AI 看。", status_code=503)
        if standing is not None:
            standing.need()
        return asked_once.ask()

    app = Starlette(
        debug=False,
        routes=[
            Route("/api/health", health, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/edit-agent/{run_id}/exports/{revision_id}",
                edit_agent_export,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/production/commands/resume/{run_id}", resume_production, methods=["POST"]
            ),
            Route(
                "/api/projects/{project_id}/production/commands/auto-resume/{run_id}",
                auto_resume_production,
                methods=["POST"],
            ),
            Route("/api/projects/{project_id}/production/music", production_music, methods=["GET", "POST"]),
            Route(
                "/api/projects/{project_id}/production/music/footage",
                production_footage_music,
                methods=["GET", "POST", "PATCH"],
            ),
            Route("/api/projects/{project_id}/production/music/{asset_id}/listen", production_music_listen),
            Route("/api/projects/{project_id}/footage", add_footage, methods=["POST"]),
            Route("/api/projects/{project_id}/commands/tidy", tidy_project, methods=["POST"]),
            Route("/api/projects/{project_id}/production/{run_id}/workbench", production_workbench, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/replay", production_replay, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/sketches", nothing_drawn, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/film-export", film_export_status, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/version/{revision_id}", earlier_version, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/version/{revision_id}/film", earlier_version_film, methods=["GET", "POST"]),
            Route("/api/projects/{project_id}/production/{run_id}/live/{part}", workbench_live, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/live-cut", live_cut, methods=["POST"]),
            Route("/api/projects/{project_id}/production/{run_id}/doing", ai_doing, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/piece/{name}", shot_piece, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/drafting", nothing_drawn, methods=["GET"]),
            Route("/component-fonts/{name:path}", component_font, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/production/{run_id}/workbench/{operation}",
                production_workbench,
                methods=["POST"],
            ),
            Route("/api/production/prompts", production_prompt_history, methods=["GET"]),
            Route("/api/projects/{project_id}/production/prompts", production_prompt_history, methods=["POST"]),
            Route("/api/production/skills", production_skills, methods=["GET"]),
            Route("/api/production/skill-library", skill_library_status, methods=["GET"]),
            Route("/api/production/skill-version", skill_version, methods=["GET"]),
            Route("/api/production/skill-version", update_skills, methods=["POST"]),
            Route("/api/production/skill-version/commands/use", use_skills, methods=["POST"]),
            *music_find_routes(
                require_music_finds,
                read_json,
                require_fields,
                project_error_response,
                lambda project: require_edit_agents().repository.latest(project),
            ),
            *reference_film_routes(
                require_style_studies,
                read_json,
                require_fields,
                project_error_response,
                lambda: require_edit_agents().repository,
            ),
            *template_card_routes(require_film_styles, require_style_studies, read_json, require_fields, project_error_response),
            Route("/api/production/skills/{skill_id}/document", skill_document, methods=["GET"]),
            Route("/api/production/skill-library/commands/import", import_skill, methods=["POST"]),
            Route("/api/production/skill-library/{skill_id}/commands/remove", remove_skill, methods=["POST"]),
            Route(
                "/api/production/skills/{skill_id}/styles/{style_id}/preview", production_style_preview, methods=["GET"]
            ),
            Route("/api/projects/{project_id}/production/commands/start", start_production, methods=["POST"]),
            Route("/api/imports/commands/find", find_imports, methods=["POST"]),
            Route("/api/imports/commands/bring", import_project, methods=["POST"]),
            Route("/api/imports/commands/tidy", tidy_import, methods=["POST"]),
            Route("/api/session/connect", connect_local_browser, methods=["POST"]),
            Route("/api/instance/reopen", reopen_instance, methods=["POST"]),
            Route("/api/instance/stop", stop_instance, methods=["POST"]),
            Route("/api/status", status, methods=["GET"]),
            Route("/api/provider/account", account, methods=["GET"]),
            Route("/api/provider/choices/{provider_id}", provider_choice, methods=["GET"]),
            Route("/api/provider/model-selection", model_selection_status, methods=["GET"]),
            Route("/api/system/work", work_status),
            Route("/api/system/project-sizes", project_sizes),
            Route("/api/system/commands/tidy", tidy_beside_projects, methods=["POST"]),
            Route("/api/system/last-export", last_export),
            Route("/api/provider/commands/choose-model", choose_model, methods=["POST"]),
            Route("/api/provider/commands/choose-effort", choose_effort, methods=["POST"]),
            Route("/api/provider/commands/switch", change_ai, methods=["POST"]),
            Route("/api/provider/commands/look", look_at_ai, methods=["POST"]),
            Route("/api/system/power", power, methods=["GET"]),
            Route("/api/system/commands/screen-awake", choose_screen_awake, methods=["POST"]),
            Route("/api/system/updates", updates, methods=["GET"]),
            Route("/api/system/usage-data", usage_data, methods=["GET"]),
            Route("/api/brand/fonts/{font_id}", own_font, methods=["GET"]),
            Route("/api/brand", own_brand, methods=["GET", "POST", "PATCH", "DELETE"]),
            Route("/api/projects/{project_id}/brand", project_brand, methods=["GET", "PATCH"]),
            Route("/api/system/commands/usage-data", choose_usage_data, methods=["POST"]),
            Route("/api/system/commands/usage-data/{what}", change_usage_data, methods=["POST"]),
            Route("/api/system/usage-data/features", told_of_features, methods=["POST"]),
            Route("/api/system/page-error", page_error, methods=["POST"]),
            Route("/api/projects", list_projects, methods=["GET"]),
            Route("/api/projects/{project_id}", get_project, methods=["GET"]),
            Route("/api/commands/create-project", create_project, methods=["POST"]),
            Route("/api/system/commands/close-directory-picker", close_picker, methods=["POST"]),
            Route(
                "/api/system/commands/select-directory",
                select_directory,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/commands/update-details",
                update_details,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/commands/set-directory",
                set_directory,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/commands/remove-directory",
                remove_directory,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/commands/delete",
                delete_project,
                methods=["POST"],
            ),
            Route("/api/projects/{project_id}/cover", project_cover, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/inventory/assets/{asset_id}/thumb", inventory_asset_thumb, methods=["GET"]
            ),
            Route(
                "/api/projects/{project_id}/preview/{render_id}/media",
                preview_render_media,
                methods=["GET", "HEAD"],
            ),
            Route(
                "/api/projects/{project_id}/media/{version_id}",
                preview_media,
                methods=["GET", "HEAD"],
            ),
            Route("/api/projects/{project_id}/media/{version_id}/still", footage_still, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/edit-agent",
                edit_agent_status,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/edit-agent/{run_id}/commands/cancel",
                cancel_edit_agent,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/inventory",
                inventory_status,
                methods=["GET"],
            ),
            Route("/api/projects/{project_id}/inventory/disk-speed", disk_speed, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/inventories/{run_id}",
                inventory_items,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/commands/start-inventory",
                start_inventory,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/inventories/{run_id}/commands/cancel",
                cancel_inventory,
                methods=["POST"],
            ),
            Mount("/", app=StaticFiles(directory=static_root, html=True), name="web"),
        ],
        exception_handlers={Exception: unexpected_error},
    )
    return LocalRequestGuard(
        _Speaking(Watching(app)),
        authority=authority,
        origin=config.origin,
        allowed_hosts=config.allowed_hosts,
    )


class _Speaking:
    """Answer each request in the language its page names, so messages and labels match the page."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        asked = next((value.decode("latin-1") for name, value in scope["headers"] if name == b"x-clipen-locale"), None)
        if asked is None:
            # EventSource cannot set headers; the page then names its language in the address.
            asked = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("lang", [None])[0]
        with speaking(asked):
            await self.app(scope, receive, send)


def _query_integer(
    request: Request,
    name: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    raw = request.query_params.get(name)
    if raw is None:
        return default
    if not raw.isascii() or not raw.isdigit() or len(raw) > 10:
        raise ProjectError("pagination_invalid", "素材清單頁碼無效。", status_code=422)
    value = int(raw)
    if not minimum <= value <= maximum:
        raise ProjectError("pagination_invalid", "素材清單頁碼無效。", status_code=422)
    return value
