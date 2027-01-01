"""The page's way to look for songs, hear them and take one, before a film is made."""

from __future__ import annotations

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from clipen.projects import ProjectError

_TYPES = {
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
}


def music_find_routes(finds, read_json, require_fields, error_response, latest_run) -> list[Route]:
    """finds() is this computer's MusicFinds; latest_run(project_id) is the project's last film, if any."""

    def answering(work):
        async def answer(request: Request) -> Response:
            try:
                return await work(request, request.path_params["project_id"])
            except ProjectError as error:
                return await error_response(error)

        return answer

    async def found(_: Request, project: str) -> Response:
        return JSONResponse({"finds": await run_in_threadpool(finds().state, project)})

    async def start(request: Request, project: str) -> Response:
        payload = await read_json(request)
        require_fields(payload, {"feeling", "tags"}, {"seconds"})
        state = await run_in_threadpool(
            finds().start, project, payload["feeling"], payload["tags"], payload.get("seconds")
        )
        return JSONResponse({"finds": state}, status_code=201)

    async def command(request: Request, project: str) -> Response:
        payload, name = await read_json(request), request.path_params["name"]
        if name == "choose":
            require_fields(payload, {"catalog_id"})
            run = latest_run(project)
            if run and run.state in {"queued", "running"}:
                raise ProjectError("edit_agent_busy", "請先停止 AI 製作，再換配樂。", status_code=409)
            asset = await run_in_threadpool(finds().choose, project, payload["catalog_id"])
            return JSONResponse({"asset": asset}, status_code=201)
        require_fields(payload, set())
        if name not in {"more", "cancel"}:
            raise ProjectError("command_invalid", "這次操作缺少必要資料。", status_code=404)
        return JSONResponse({"finds": await run_in_threadpool(getattr(finds(), name), project)})

    async def listen(request: Request, project: str) -> Response:
        path = await run_in_threadpool(finds().file, project, request.path_params["catalog_id"])
        return FileResponse(path, media_type=_TYPES.get(path.suffix.lower(), "application/octet-stream"))

    root = "/api/projects/{project_id}/production/music/finds"
    return [
        Route(root, answering(found), methods=["GET"]),
        Route(root, answering(start), methods=["POST"]),
        Route(root + "/commands/{name}", answering(command), methods=["POST"]),
        Route(root + "/{catalog_id}/listen", answering(listen), methods=["GET"]),
    ]
