"""Whether each of Clipen's features is seen and used: yes or no for a day, never how often or in what order. What the page tells the
program anyway says most of it, so it is read off the requests here, in one place; what only the page or a round knows is told by
usage_data.used()."""

from __future__ import annotations

import re

_ONE = "[^/]+"
_USED = tuple(
    (method, re.compile(path.replace("*", _ONE)), feature)
    for method, path, feature in (
        ("POST", "/api/projects/*/production/*/workbench/reference", "note"),
        ("POST", "/api/projects/*/production/*/workbench/film_style_save", "style_export"),
        ("POST", "/api/projects/*/production/music/finds", "find_music"),
        ("POST", "/api/projects/*/production/music", "own_music"),
        ("POST", "/api/projects/*/production/music/footage", "own_music"),
        ("POST", "/api/projects/*/production/commands/resume/*", "resume"),
        ("POST", "/api/projects/*/commands/tidy", "clean_space"),
        ("POST", "/api/system/commands/tidy", "clean_space"),
    )
)


def of(method: str, path: str) -> str | None:
    return next((feature for m, fits, feature in _USED if m == method and fits.fullmatch(path)), None)


class Watching:
    """Passes every request on as it is, and notes the feature it is of once it was answered well."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        feature = of(str(scope.get("method")), str(scope.get("path"))) if scope["type"] == "http" else None
        if feature is None:
            await self.app(scope, receive, send)
            return

        async def answered(message) -> None:
            if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                from clipen import usage_data

                usage_data.used(feature)
            await send(message)

        await self.app(scope, receive, answered)
