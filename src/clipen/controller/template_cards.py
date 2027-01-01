"""What the page shows of the person's templates, and how one is handed on and brought in as a file: a picture, a title, the style.

The same ways lead to a template in the library, to the style of a film that is not in it yet, and to what is learnt from one."""

from __future__ import annotations

import tempfile
from pathlib import Path
from urllib.parse import quote

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from clipen.projects import ProjectError
from clipen.skills import card, one_file, skill_library


class _OfLibrary:
    def __init__(self, params):
        self.skill_id, self.library = params["skill_id"], skill_library()

    def card(self):
        self.library.load(self.skill_id)
        return self.library.card(self.skill_id)

    def shown(self):
        package = self.library.load(self.skill_id)
        return self.library.card(self.skill_id).read() | {"title": self.library.title(package)}

    def handed_on(self, title, picture):
        return self.library.handed_on(self.skill_id, title, picture)


class _OfFilm:
    def __init__(self, params, styles):
        self.key, self.styles = (params["project_id"], params["run_id"]), styles

    def card(self):
        return self.styles.card(*self.key)

    def shown(self):
        return self.styles.shown(*self.key)

    def handed_on(self, title, picture):
        return self.styles.handed_on(*self.key, title, picture)


class _OfStudy:
    def __init__(self, params, studies):
        self.study_id, self.studies = params["study_id"], studies

    def card(self):
        return self.studies.card(self.study_id)

    def shown(self):
        return self.studies.shown(self.study_id)


async def _body(request: Request, most: int) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > most:
            break  # Said to be too large by whoever reads it.
    return bytes(body)


def template_card_routes(styles, studies, read_json, require_fields, error_response) -> list[Route]:
    """styles() writes down the styles of films, studies() learns those of others; the rest is how every route here answers."""

    def answering(work):
        async def answer(request: Request) -> Response:
            try:
                place = (
                    _OfLibrary(request.path_params)
                    if "skill_id" in request.path_params
                    else _OfFilm(request.path_params, styles())
                    if "run_id" in request.path_params
                    else _OfStudy(request.path_params, studies())
                    if "study_id" in request.path_params
                    else None
                )
                return await work(request, place)
            except ProjectError as error:
                return await error_response(error)

        return answer

    async def shown(_: Request, place) -> Response:
        return JSONResponse({"card": await run_in_threadpool(place.shown)})

    async def picture(request: Request, place) -> Response:
        read = lambda: place.card().path(request.path_params["name"]).read_bytes()
        # It goes by what is in it, so it never changes under its name.
        headers = {"Cache-Control": "private, max-age=31536000, immutable"}
        return Response(await run_in_threadpool(read), media_type="image/jpeg", headers=headers)

    async def add_picture(request: Request, place) -> Response:
        body = await _body(request, card.MOST_BYTES)

        def add():
            with tempfile.TemporaryDirectory(prefix="clipen-picture-") as scratch:
                (file := Path(scratch) / "picture").write_bytes(body)
                return place.card().add(card.taken_from(file))[0]

        return JSONResponse({"picture": await run_in_threadpool(add)}, status_code=201)

    async def change(request: Request, place) -> Response:
        payload = await read_json(request)
        require_fields(payload, {"title", "picture"})
        await run_in_threadpool(place.library.show, place.skill_id, payload["title"], payload["picture"])
        return JSONResponse({"card": await run_in_threadpool(place.shown)})

    async def file(request: Request, place) -> Response:
        """The page follows it as a link, so the person's browser, or the app's window, asks where it goes."""
        asked = request.query_params
        name, data = await run_in_threadpool(place.handed_on, asked.get("title"), asked.get("picture") or None)
        headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"}
        return Response(data, media_type="application/octet-stream", headers=headers)

    async def bring_in(request: Request, _) -> Response:
        body = await _body(request, one_file.MOST_BYTES)
        package, there = await run_in_threadpool(skill_library().take_in_file, body)
        return JSONResponse(brought(package, there), status_code=200 if there else 201)

    routes = [Route("/api/production/skill-library/commands/import-file", answering(bring_in), methods=["POST"])]
    for begins in (
        "/api/production/skill-library/{skill_id}/card",
        "/api/projects/{project_id}/production/{run_id}/style-card",
        "/api/production/reference-films/{study_id}/card",
    ):
        routes += [
            Route(begins, answering(shown), methods=["GET"]),
            Route(begins + "/pictures", answering(add_picture), methods=["POST"]),
            Route(begins + "/pictures/{name}", answering(picture), methods=["GET"]),
        ]
        # What was learnt is handed on once it is a template.
        if "study_id" not in begins:
            routes.append(Route(begins + "/file", answering(file), methods=["GET"]))
    routes.append(Route("/api/production/skill-library/{skill_id}/commands/card", answering(change), methods=["POST"]))
    return routes


def brought(package, there: bool) -> dict:
    """What the page says of a template that was brought in."""
    said = {"skill_id": package.skill_id, "name": skill_library().title(package), "left_out": len(package.ignored)}
    return {"skill": said, "there": there, "told_whole": package.told_whole}
