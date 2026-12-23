"""Security-conscious Starlette application for the local Clipen workspace."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
import re
import secrets
import sys
import threading
import traceback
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

from clipen.analysis import (
    ASRSetupError,
    ManagedAnalysisRuntime,
    PreparationCoordinator,
    PreparationRepository,
)
from clipen.analysis.evidence_service import EvidenceService
from clipen.annotations import AnnotationRepository
from clipen.editing import EditAgentCoordinator
from clipen.i18n import english, speaking, tr
from clipen.media import InventoryCoordinator, MediaPreviewRepository
from clipen.projects import (
    DirectoryRole,
    ProjectError,
    ProjectWorkspace,
)
from clipen.projects.models import validate_request_id

_CSRF_HEADER = "x-clipen-csrf"
_LIVE_PAGE = re.compile(r"/api/projects/[^/]+/production/[^/]+/live/(page|caption|drafting)")
_INSTANCE_HEADER = "x-clipen-instance"
_SESSION_LIFETIME_SECONDS = 12 * 60 * 60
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


_ERROR_LOG_LIMIT = 5 * 1024 * 1024


def record_unexpected_error(method: str, path: str, error: BaseException, log: Path | None) -> None:
    """Print an unexpected error's traceback to the terminal and append it to the error log."""
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    text = f"[{stamp}] {method} {path}\n" + "".join(traceback.format_exception(type(error), error, error.__traceback__))
    try:
        sys.stderr.write(text)
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
    if log is None:
        return
    try:
        log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > _ERROR_LOG_LIMIT:
            log.replace(log.with_name(log.name + ".1"))
        with log.open("a", encoding="utf-8") as stream:
            stream.write(text + "\n")
    except OSError:
        pass


def create_app(
    config: ControllerConfig,
    provider: ProviderStatus,
    authority: LocalSessionAuthority,
    workspace: ProjectWorkspace | None = None,
    inventories: InventoryCoordinator | None = None,
    preparations: PreparationCoordinator | None = None,
    preparation_repository: PreparationRepository | None = None,
    analysis_runtime: ManagedAnalysisRuntime | None = None,
    evidence_service: EvidenceService | None = None,
    annotations: AnnotationRepository | None = None,
    media_previews: MediaPreviewRepository | None = None,
    edit_agents: EditAgentCoordinator | None = None,
    provider_account=None,
    provider_model_root: Path | None = None,
    workspace_location: dict | None = None,
) -> ASGIApp:
    static_root = config.static_root.resolve(strict=True)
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
            max_age=_SESSION_LIFETIME_SECONDS,
            httponly=True,
            secure=False,
            samesite="strict",
            path="/",
        )
        return response

    async def status(request: Request) -> Response:
        headers = request.headers
        credentials = authority.authenticate(_cookie_value(headers, session_cookie))
        if credentials is None:
            return JSONResponse(
                {
                    "error": {
                        "code": "session_required",
                        "message": tr("請從 Clipen Terminal 重新開啟工作台。"),
                    }
                },
                status_code=401,
            )
        return JSONResponse(
            {
                "product": {"name": "Clipen", "workspace": "local"},
                "provider": {
                    "id": provider.provider_id,
                    "name": provider.name,
                    "state": provider.state.value,
                    "message": tr(provider.message),
                },
                "session": {"csrf_token": credentials.csrf_token},
            }
        )

    async def account(request: Request) -> Response:
        # Which model runs and how much quota is left; read-only, never calls a model.
        if authority.authenticate(_cookie_value(request.headers, session_cookie)) is None:
            return JSONResponse(
                {"error": {"code": "session_required", "message": tr("請從 Clipen Terminal 重新開啟工作台。")}},
                status_code=401,
            )
        details = (
            await run_in_threadpool(provider_account)
            if provider_account is not None
            else {"model": None, "quota": None}
        )
        return JSONResponse({"provider": {"id": provider.provider_id, "name": provider.name}, **details})

    async def model_selection_status(_: Request) -> Response:
        from clipen.providers.model_selection import model_selection_locked

        locked = provider_model_root is None or await run_in_threadpool(model_selection_locked, provider_model_root)
        return JSONResponse({"locked": locked})

    async def choose_model(request: Request) -> Response:
        from clipen.providers.model_selection import model_selection_locked, save_model, valid_model_id

        def busy_error() -> ProjectError:
            return ProjectError(
                "model_selection_locked",
                tr("AI 正在執行，完成後才能切換模型。", "Wait for the AI to finish before switching models."),
                status_code=409,
            )

        try:
            if provider_model_root is None or provider_account is None or provider.state is not ProviderState.READY:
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
            await run_in_threadpool(save_model, provider_model_root, provider.provider_id, model)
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
                {"error": {"code": "session_required", "message": tr("請從 Clipen Terminal 重新開啟工作台。")}},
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
                {"error": {"code": "session_required", "message": tr("請從 Clipen Terminal 重新開啟工作台。")}},
                status_code=401,
            )
        from clipen.updates import update_status

        return JSONResponse(await run_in_threadpool(update_status))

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

    def require_preparation_repository() -> PreparationRepository:
        repository = (
            analysis_runtime.repository
            if analysis_runtime is not None
            else preparations.repository
            if preparations is not None
            else preparation_repository
        )
        if repository is None:
            raise ProjectError(
                "analysis_unavailable",
                "Clipen 素材分析尚未準備完成。",
                status_code=503,
            )
        return repository

    def require_preparations() -> PreparationCoordinator:
        coordinator = analysis_runtime.coordinator() if analysis_runtime is not None else preparations
        if coordinator is None:
            raise ProjectError(
                "asr_setup_required",
                "本機語音辨識尚未安裝。",
                status_code=409,
            )
        return coordinator

    def require_analysis_runtime() -> ManagedAnalysisRuntime:
        if analysis_runtime is None:
            raise ProjectError(
                "asr_setup_unavailable",
                "這個 Clipen 工作台無法管理本機語音辨識。",
                status_code=503,
            )
        return analysis_runtime

    def require_annotations() -> AnnotationRepository:
        if annotations is None:
            raise ProjectError(
                "annotations_unavailable",
                "Clipen 素材標註尚未準備完成。",
                status_code=503,
            )
        return annotations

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
                    "message": tr("Clipen 內部發生錯誤，原因已寫進 Clipen 資料夾的 logs/server-errors.log。"),
                }
            },
            status_code=500,
        )

    async def project_error_response(error: ProjectError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message}},
            status_code=error.status_code,
        )

    async def asr_setup_error_response(error: ASRSetupError) -> JSONResponse:
        messages = {
            "asr_setup_busy": tr("本機語音辨識正在安裝或移除，請稍候。"),
            "asr_release_unsafe": tr("語音辨識安裝位置不安全，Clipen 沒有進行刪除。"),
            "asr_remove_failed": tr("無法移除本機語音辨識，毛片與分析成果沒有變動。"),
            "asr_pre_remove_failed": tr("無法先安全停止素材分析，語音辨識沒有被移除。"),
        }
        return JSONResponse(
            {
                "error": {
                    "code": error.code,
                    "message": messages.get(error.code, tr("Clipen 無法安全完成語音辨識設定。")),
                }
            },
            status_code=409,
        )

    async def list_projects(_: Request) -> Response:
        try:
            projects = await run_in_threadpool(require_workspace().list_projects)
            body = {"projects": [project.to_public() for project in projects]}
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
            return JSONResponse({"project": project.to_public()})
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

    async def annotation_status(request: Request) -> Response:
        try:
            try:
                stream_index = int(request.path_params["stream_index"])
            except (TypeError, ValueError) as error:
                raise ProjectError("annotation_not_found", "找不到這個素材。", status_code=404) from error
            result = await run_in_threadpool(
                require_annotations().get,
                request.path_params["project_id"],
                request.path_params["version_id"],
                stream_index,
            )
            return JSONResponse({"annotation": result})
        except ProjectError as error:
            return await project_error_response(error)

    async def save_annotation(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(
                payload,
                {
                    "request_id",
                    "version_id",
                    "stream_index",
                    "expected_material_revision",
                    "expected_transcript_revision",
                    "material",
                    "transcript",
                },
            )
            result = await run_in_threadpool(
                require_annotations().save,
                request.path_params["project_id"],
                payload["request_id"],
                payload["version_id"],
                payload["stream_index"],
                payload["expected_material_revision"],
                payload["expected_transcript_revision"],
                payload["material"],
                payload["transcript"],
            )
            return JSONResponse({"annotation": result})
        except ProjectError as error:
            return await project_error_response(error)

    async def preview_media(request: Request) -> Response:
        try:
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

    def drafting_query(request: Request) -> tuple[str | None, str | None, int | None]:
        # A saved graphic names its version and element; without them it is the one the AI is writing now.
        query = request.query_params
        revision_id, element_id = query.get("revision") or None, query.get("element") or None
        if (revision_id is None) != (element_id is None):
            raise ProjectError("drafting_invalid", "畫面效果設定格式不正確。", status_code=422)
        try:
            upto = int(query["upto"]) if query.get("upto") else None
        except ValueError as error:
            raise ProjectError("drafting_invalid", "畫面效果設定格式不正確。", status_code=422) from error
        return revision_id, element_id, upto

    async def workbench_drafting(request: Request) -> Response:
        # The graphic the AI is drawing: what the review page needs to show it growing.
        try:
            from clipen.editing.visual_preview import drafting_state

            revision_id, element_id, _ = drafting_query(request)
            state = await run_in_threadpool(
                drafting_state,
                require_edit_agents().repository,
                request.path_params["project_id"],
                request.path_params["run_id"],
                revision_id,
                element_id,
            )
            return JSONResponse(state)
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
            if request.path_params["part"] == "drafting":
                from clipen.editing.visual_preview import drafting_page

                revision_id, element_id, upto = drafting_query(request)
                page = await run_in_threadpool(
                    drafting_page, coordinator.repository, project, run, revision_id, element_id, upto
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
            return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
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

    async def production_editing_techniques(request: Request) -> Response:
        from clipen.skills import list_editing_techniques

        return JSONResponse({"techniques": list_editing_techniques()})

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

    async def production_template_sample(request: Request) -> Response:
        import hashlib
        from importlib.resources import files

        from clipen.skills import get_skill

        try:
            skill = get_skill(request.path_params["skill_id"])
            template = next(
                (t for t in skill["templates"] if t["template_id"] == request.path_params["template_id"]), None
            )
            if template is None:
                raise ProjectError("template_unavailable", "找不到模板示例。", status_code=404)
            path = files("clipen.skills").joinpath("builtin", template["sample_resource"])
            if hashlib.sha256(path.read_bytes()).hexdigest() != skill["samples"][template["sample_resource"]]["sha256"]:
                raise ProjectError("skill_asset_invalid", "模板示例未通過校驗。", status_code=409)
            return FileResponse(str(path), media_type="video/mp4", headers={"Cache-Control": "no-cache"})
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
                            )
                            if key in payload
                        }
                    ),
                },
                max_tool_calls=payload.get("max_tool_calls", 500),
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
            folder = await run_in_threadpool(require_workspace().picker.choose_folder, tr("選擇要匯入的 Skill 資料夾"))
            if folder is None:
                return Response(status_code=204)
            package = await run_in_threadpool(skill_library().import_folder, folder)
            return JSONResponse({"skill": package.summary()}, status_code=201)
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
                    {"music_asset_id", "expected_references_version", "editing_skill_ids", "scope"},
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
            elif operation == "frame":
                require_fields(payload, {"expected_revision_id", "frame"}, {"component", "slip", "without"})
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
                )
            elif operation == "render":
                require_fields(payload, {"expected_revision_id"})
                result = await run_in_threadpool(
                    coordinator.workbench_render, project, run, payload["expected_revision_id"]
                )
            elif operation == "export":
                require_fields(payload, set())
                result = await run_in_threadpool(
                    lambda: tools_for(coordinator.repository, project, run).production_call("export_edit", {}).payload
                )
            elif operation == "film_export":
                require_fields(payload, {"expected_revision_id", "short_side", "quality"})
                from clipen.editing import film_export
                from clipen.editing.workbench import idle

                run_state = await run_in_threadpool(idle, coordinator.repository, project, run)
                if run_state.current_revision_id != payload["expected_revision_id"]:
                    raise ProjectError("revision_conflict", "影片已更新，請重新讀取。", status_code=409)
                result = await run_in_threadpool(
                    film_export.start, coordinator.repository, project, run, payload["short_side"], payload["quality"]
                )
            elif operation == "film_export_cancel":
                require_fields(payload, set())
                from clipen.editing import film_export

                result = {"job": film_export.cancel(project, run)}
            elif operation == "style_skill_add":
                require_fields(payload, set())
                from clipen.editing.style_skill import add_to_library
                from clipen.editing.workbench import idle

                await run_in_threadpool(idle, coordinator.repository, project, run)
                result = await run_in_threadpool(add_to_library, coordinator.repository, project, run)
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

    async def production_music(request: Request) -> Response:
        from clipen.editing.music_choices import music_choices
        from clipen.editing.production_media import AgentAudioStore
        from clipen.editing.workbench import import_music

        coordinator = require_edit_agents()
        project = request.path_params["project_id"]
        directory = None
        try:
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
            if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif"}:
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
        """Sound files from the footage check, offered as music; POST copies one into the project's music."""
        from clipen.editing.workbench import footage_music, import_footage_music

        coordinator = require_edit_agents()
        project = request.path_params["project_id"]
        try:
            coordinator.repository.projects.get_project(project)
            if request.method == "GET":
                return JSONResponse({"files": await run_in_threadpool(footage_music, coordinator.repository, project)})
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

        coordinator = require_edit_agents()
        project = request.path_params["project_id"]
        try:
            coordinator.repository.projects.get_project(project)
            path = await run_in_threadpool(music_file, coordinator.repository, project, request.path_params["asset_id"])
            return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "audio/mpeg")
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
            if kind_for_name(name) not in {AssetKind.VIDEO, AssetKind.AUDIO}:
                raise ProjectError("footage_invalid", "只能加入影片或聲音檔。", status_code=422)
            folder = await run_in_threadpool(projects.added_footage_folder, project)
            # Never replace a file already added: a second "IMG_0001.MOV" becomes "IMG_0001 2.MOV".
            stem, suffix = Path(name).stem, Path(name).suffix
            target, n = folder / name, 2
            while target.exists():
                target, n = folder / f"{stem} {n}{suffix}", n + 1
            size = 0
            with target.open("xb") as output:
                target.chmod(0o600)
                async for chunk in request.stream():
                    size += len(chunk)
                    output.write(chunk)
            if not size:
                raise ProjectError("footage_invalid", "檔案是空的。", status_code=422)
            added, target = target.name, None
            return JSONResponse({"name": added, "size_bytes": size}, status_code=201)
        except ProjectError as error:
            return await project_error_response(error)
        finally:
            if target is not None:
                target.unlink(missing_ok=True)

    async def resume_production(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"consent"})
            run = await run_in_threadpool(
                require_edit_agents().resume,
                request.path_params["project_id"],
                request.path_params["run_id"],
                payload["consent"],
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
                    coordinator.repository.latest_run(project_id),
                    coordinator.repository.current_run(project_id),
                )
            )
            return JSONResponse(
                {
                    "latest": None if latest is None else latest.to_public(),
                    "current": None if current is None else current.to_public(),
                }
            )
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

    def require_evidence() -> EvidenceService:
        if evidence_service is None:
            raise ProjectError("evidence_unavailable", "請重新啟動 Clipen 以使用證據分析。", status_code=503)
        return evidence_service

    async def evidence_status(request: Request) -> Response:
        try:
            raw_offset = request.query_params.get("offset", "0")
            if not raw_offset.isascii() or not raw_offset.isdigit() or len(raw_offset) > 4:
                raise ProjectError("invalid_page", "頁碼不正確。", status_code=400)
            return JSONResponse(
                await run_in_threadpool(require_evidence().status, request.path_params["project_id"], int(raw_offset))
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def evidence_command(request: Request) -> Response:
        try:
            service = require_evidence()
            project_id = request.path_params["project_id"]
            action = request.path_params["action"]
            payload = await read_json(request)
            if action == "start":
                require_fields(payload, {"request_id", "expected_revision", "scope_id"})
                result = await run_in_threadpool(
                    service.start, project_id, payload["request_id"], payload["expected_revision"], payload["scope_id"]
                )
            elif action in {"cancel", "resume"}:
                require_fields(payload, {"run_id"})
                result = await run_in_threadpool(getattr(service, action), project_id, payload["run_id"])
            elif action == "observe":
                require_fields(payload, {"run_id", "request_id", "item_key", "consent"})
                result = await run_in_threadpool(
                    service.observe,
                    project_id,
                    payload["run_id"],
                    payload["request_id"],
                    payload["item_key"],
                    payload["consent"],
                )
            else:
                raise ProjectError("command_unknown", "找不到這個操作。", status_code=404)
            return JSONResponse(result, status_code=202)
        except ProjectError as error:
            return await project_error_response(error)

    async def evidence_image(request: Request) -> Response:
        try:

            def read_image():
                return (
                    require_evidence()
                    .image(
                        request.path_params["project_id"],
                        request.path_params["run_id"],
                        request.path_params["artifact_id"],
                    )
                    .read_bytes()
                )

            return Response(
                await run_in_threadpool(read_image),
                media_type="image/png",
                headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def analysis_status(request: Request) -> Response:
        try:
            repository = require_preparation_repository()
            project_id = request.path_params["project_id"]

            def read_status():
                latest = repository.latest_run(project_id)
                current = repository.current_run(project_id)
                try:
                    scope = repository.preflight(project_id).to_public()
                    blocked_reason = None
                except ProjectError as error:
                    if error.code not in {
                        "inventory_required",
                        "preparation_empty",
                        "root_unavailable",
                        "root_changed",
                    }:
                        raise
                    scope = None
                    blocked_reason = error.code
                return latest, current, scope, blocked_reason

            latest, current, scope, blocked_reason = await run_in_threadpool(read_status)
            runtime_status = (
                analysis_runtime.public_status()
                if analysis_runtime is not None
                else {
                    "state": "ready" if preparations is not None else "setup_required",
                    "phase": "ready" if preparations is not None else "not_installed",
                    "message": (
                        tr("本機語音辨識可用")
                        if preparations is not None
                        else tr("需要約 1.6 GB 空間安裝隔離的本機語音辨識環境與模型")
                    ),
                    "error_code": None,
                    "completed_units": 3 if preparations is not None else 0,
                    "total_units": 3,
                }
            )
            return JSONResponse(
                {
                    "runtime": runtime_status,
                    "scope": scope,
                    "blocked_reason": blocked_reason,
                    "latest": None if latest is None else latest.to_public(),
                    "current": None if current is None else current.to_public(),
                }
            )
        except ProjectError as error:
            return await project_error_response(error)

    async def analysis_results(request: Request) -> Response:
        try:
            trip_day = (
                None
                if request.query_params.get("trip_day") is None
                else _query_integer(request, "trip_day", 1, minimum=1, maximum=365)
            )
            results = await run_in_threadpool(
                require_preparation_repository().result_items,
                request.path_params["project_id"],
                request.path_params["run_id"],
                offset=_query_integer(request, "offset", 0, minimum=0, maximum=1_000_000),
                limit=_query_integer(request, "limit", 25, minimum=1, maximum=100),
                trip_day=trip_day,
                review_state=request.query_params.get("review_state", "all"),
                query=request.query_params.get("q", ""),
            )
            return JSONResponse({"results": results})
        except ProjectError as error:
            return await project_error_response(error)

    async def transcript_segments(request: Request) -> Response:
        try:
            transcript = await run_in_threadpool(
                require_preparation_repository().transcript_segments,
                request.path_params["project_id"],
                request.path_params["run_id"],
                request.path_params["version_id"],
                request.path_params["stream_index"],
                offset=_query_integer(request, "offset", 0, minimum=0, maximum=1_000_000),
                limit=_query_integer(request, "limit", 100, minimum=1, maximum=100),
            )
            return JSONResponse({"transcript": transcript})
        except ProjectError as error:
            return await project_error_response(error)

    async def remove_asr(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, set())
            runtime = require_analysis_runtime()
            await run_in_threadpool(runtime.remove)
            return JSONResponse({"runtime": runtime.public_status()})
        except ProjectError as error:
            return await project_error_response(error)
        except ASRSetupError as error:
            return await asr_setup_error_response(error)

    async def start_analysis(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(
                payload,
                {"request_id", "expected_revision", "scope_id"},
                {"language", "vocabulary"},
            )
            run = await run_in_threadpool(
                require_preparations().start,
                request.path_params["project_id"],
                payload["request_id"],
                payload["expected_revision"],
                payload["scope_id"],
                payload.get("language", "en" if english() else "zh"),
                payload.get("vocabulary", []),
            )
            return JSONResponse({"analysis": run.to_public()}, status_code=202)
        except ProjectError as error:
            return await project_error_response(error)

    async def cancel_analysis(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, set())
            run = await run_in_threadpool(
                require_preparations().cancel,
                request.path_params["project_id"],
                request.path_params["run_id"],
            )
            return JSONResponse({"analysis": run.to_public()})
        except ProjectError as error:
            return await project_error_response(error)

    async def resume_analysis(request: Request) -> Response:
        try:
            payload = await read_json(request)
            require_fields(payload, {"request_id"})
            run = await run_in_threadpool(
                require_preparations().resume,
                request.path_params["project_id"],
                request.path_params["run_id"],
                payload["request_id"],
            )
            return JSONResponse({"analysis": run.to_public()}, status_code=202)
        except ProjectError as error:
            return await project_error_response(error)

    async def analysis_events(request: Request) -> Response:
        try:
            repository = require_preparation_repository()
            project_id = request.path_params["project_id"]
            run_id = request.path_params["run_id"]
            raw_last = request.headers.get("last-event-id", "0")
            if not raw_last.isascii() or not raw_last.isdigit() or len(raw_last) > 20:
                raise ProjectError("event_cursor_invalid", "分析進度位置無效。", status_code=422)
            cursor = int(raw_last)
            await run_in_threadpool(repository.get_run, project_id, run_id)

            async def stream():
                nonlocal cursor
                idle = 0
                while idle < 50 and not await request.is_disconnected():
                    events = await run_in_threadpool(
                        lambda: repository.list_events(project_id, run_id, after_sequence=cursor)
                    )
                    if events:
                        idle = 0
                        for event in events:
                            cursor = int(event["sequence"])
                            data = json.dumps(
                                event,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                            )
                            yield f"id: {cursor}\ndata: {data}\n\n".encode("utf-8")
                    else:
                        idle += 1
                        if idle % 20 == 0:
                            yield b": keepalive\n\n"
                    run = await run_in_threadpool(repository.get_run, project_id, run_id)
                    if (
                        run.state.value
                        in {
                            "succeeded",
                            "failed",
                            "cancelled",
                            "interrupted",
                        }
                        and not events
                    ):
                        return
                    await asyncio.sleep(0.5)

            return StreamingResponse(
                stream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
            )
        except ProjectError as error:
            return await project_error_response(error)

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
                methods=["GET", "POST"],
            ),
            Route("/api/projects/{project_id}/production/music/{asset_id}/listen", production_music_listen),
            Route("/api/projects/{project_id}/footage", add_footage, methods=["POST"]),
            Route("/api/projects/{project_id}/production/{run_id}/workbench", production_workbench, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/replay", production_replay, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/film-export", film_export_status, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/live/{part}", workbench_live, methods=["GET"]),
            Route("/api/projects/{project_id}/production/{run_id}/live-cut", live_cut, methods=["POST"]),
            Route("/api/projects/{project_id}/production/{run_id}/drafting", workbench_drafting, methods=["GET"]),
            Route("/component-fonts/{name:path}", component_font, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/production/{run_id}/workbench/{operation}",
                production_workbench,
                methods=["POST"],
            ),
            Route("/api/production/prompts", production_prompt_history, methods=["GET"]),
            Route("/api/projects/{project_id}/production/prompts", production_prompt_history, methods=["POST"]),
            Route("/api/production/skills", production_skills, methods=["GET"]),
            Route("/api/production/editing-techniques", production_editing_techniques, methods=["GET"]),
            Route("/api/production/skill-library", skill_library_status, methods=["GET"]),
            Route("/api/production/skills/{skill_id}/document", skill_document, methods=["GET"]),
            Route("/api/production/skill-library/commands/import", import_skill, methods=["POST"]),
            Route("/api/production/skill-library/{skill_id}/commands/remove", remove_skill, methods=["POST"]),
            Route(
                "/api/production/skills/{skill_id}/styles/{style_id}/preview", production_style_preview, methods=["GET"]
            ),
            Route(
                "/api/production/skills/{skill_id}/templates/{template_id}/sample",
                production_template_sample,
                methods=["GET"],
            ),
            Route("/api/projects/{project_id}/production/commands/start", start_production, methods=["POST"]),
            Route("/api/session/connect", connect_local_browser, methods=["POST"]),
            Route("/api/instance/reopen", reopen_instance, methods=["POST"]),
            Route("/api/instance/stop", stop_instance, methods=["POST"]),
            Route("/api/status", status, methods=["GET"]),
            Route("/api/provider/account", account, methods=["GET"]),
            Route("/api/provider/model-selection", model_selection_status, methods=["GET"]),
            Route("/api/provider/commands/choose-model", choose_model, methods=["POST"]),
            Route("/api/system/power", power, methods=["GET"]),
            Route("/api/system/commands/screen-awake", choose_screen_awake, methods=["POST"]),
            Route("/api/system/updates", updates, methods=["GET"]),
            Route(
                "/api/system/commands/remove-asr",
                remove_asr,
                methods=["POST"],
            ),
            Route("/api/projects", list_projects, methods=["GET"]),
            Route("/api/projects/{project_id}", get_project, methods=["GET"]),
            Route("/api/commands/create-project", create_project, methods=["POST"]),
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
            Route("/api/projects/{project_id}/inventory/assets/{asset_id}/thumb", inventory_asset_thumb, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/preview/{render_id}/media",
                preview_render_media,
                methods=["GET", "HEAD"],
            ),
            Route(
                "/api/projects/{project_id}/annotations/{version_id}/{stream_index}",
                annotation_status,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/annotation/commands/save",
                save_annotation,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/media/{version_id}",
                preview_media,
                methods=["GET", "HEAD"],
            ),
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
            Route("/api/projects/{project_id}/evidence", evidence_status, methods=["GET"]),
            Route("/api/projects/{project_id}/evidence/commands/{action}", evidence_command, methods=["POST"]),
            Route("/api/projects/{project_id}/evidence/{run_id}/images/{artifact_id}", evidence_image, methods=["GET"]),
            Route(
                "/api/projects/{project_id}/analysis",
                analysis_status,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/analyses/{run_id}/results",
                analysis_results,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/analyses/{run_id}/items/{version_id}/{stream_index:int}/transcript",
                transcript_segments,
                methods=["GET"],
            ),
            Route(
                "/api/projects/{project_id}/commands/start-analysis",
                start_analysis,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/analyses/{run_id}/commands/cancel",
                cancel_analysis,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/analyses/{run_id}/commands/resume",
                resume_analysis,
                methods=["POST"],
            ),
            Route(
                "/api/projects/{project_id}/analyses/{run_id}/events",
                analysis_events,
                methods=["GET"],
            ),
            Mount("/", app=StaticFiles(directory=static_root, html=True), name="web"),
        ],
        exception_handlers={Exception: unexpected_error},
    )
    return LocalRequestGuard(
        _Speaking(app),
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
