"""The page's way to have a style learnt from a finished film, and to see how near a film came to it."""

from __future__ import annotations

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from clipen.editing.style_study import LARGEST_BYTES, StyleStudies
from clipen.projects import ProjectError


def reference_film_routes(studies, read_json, require_fields, error_response, repository) -> list[Route]:
    """studies() is this computer's StyleStudies, repository() its films; the rest is how every route here answers."""

    def answering(work):
        async def answer(request: Request) -> Response:
            try:
                return await work(request)
            except ProjectError as error:
                return await error_response(error)

        return answer

    async def listed(_: Request) -> Response:
        return JSONResponse({"films": await run_in_threadpool(studies().list)})

    async def receive(request: Request) -> Response:
        """The film comes from the page's own file picker, straight to Clipen on this computer."""
        store: StyleStudies = studies()
        filename, wish = request.query_params.get("filename", ""), request.query_params.get("wish", "")
        study_id, target = await run_in_threadpool(store.receive, filename)
        kept = False
        try:
            size = 0
            with target.open("xb") as output:
                target.chmod(0o600)
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > LARGEST_BYTES:
                        raise ProjectError("body_too_large", "參考片上限為 4 GB。", status_code=413)
                    await run_in_threadpool(output.write, chunk)
            if not size:
                raise ProjectError("reference_film_invalid", "這個影片檔是空的。", status_code=422)
            state = await run_in_threadpool(store.begin, study_id, filename, wish)
            kept = True
            return JSONResponse({"film": state}, status_code=201)
        finally:
            if not kept:
                await run_in_threadpool(store.drop, study_id)

    async def one(request: Request) -> Response:
        return JSONResponse({"film": await run_in_threadpool(studies().get, request.path_params["study_id"])})

    async def command(request: Request) -> Response:
        store, study_id = studies(), request.path_params["study_id"]
        payload, name = await read_json(request), request.path_params["name"]
        if name == "save":
            require_fields(payload, {"learned", "follow", "picture"})
            said = payload["learned"], payload["follow"], payload["picture"]
            return JSONResponse({"film": await run_in_threadpool(store.save, study_id, *said)})
        require_fields(payload, set())
        if name == "retry":
            return JSONResponse({"film": await run_in_threadpool(store.retry, study_id)})
        if name == "cancel":
            return JSONResponse({"film": await run_in_threadpool(store.cancel, study_id)})
        if name == "remove":
            await run_in_threadpool(store.remove, study_id)
            return JSONResponse({"removed": study_id})
        raise ProjectError("command_invalid", "這次操作缺少必要資料。", status_code=404)

    async def likeness(request: Request) -> Response:
        from clipen.editing.style_match import for_page

        found = await run_in_threadpool(
            for_page, repository(), request.path_params["project_id"], request.path_params["run_id"]
        )
        return JSONResponse(found)

    return [
        Route("/api/production/reference-films", answering(listed), methods=["GET"]),
        Route("/api/production/reference-films", answering(receive), methods=["POST"]),
        Route("/api/production/reference-films/{study_id}", answering(one), methods=["GET"]),
        Route("/api/production/reference-films/{study_id}/commands/{name}", answering(command), methods=["POST"]),
        Route("/api/projects/{project_id}/production/{run_id}/like-reference", answering(likeness), methods=["GET"]),
    ]
