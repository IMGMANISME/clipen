"""Takes the pictures of a film's layers without the app: the page of desktop/app/film-page.cjs, in the browser Clipen draws with."""

from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

from clipen.painting.browser import ALONE, KINDS, _browser, sealed
from clipen.painting.browser import ORIGIN as _PAINT

ORIGIN = _PAINT.replace("/paint/", "/film/")
KINDS = {**KINDS, ".svg": "image/svg+xml", ".ttf": "font/ttf", ".otf": "font/otf", ".woff2": "font/woff2"}
POLICY = (
    "default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; connect-src 'self'; font-src 'self'; "
    "img-src 'self' blob: data:; style-src 'unsafe-inline'"
)


def file_for(address, job):
    """The file of the job an address stands for, or None: the page has nothing else."""
    if not address.startswith(ORIGIN):
        return None
    name = re.split(r"[?#]", address[len(ORIGIN) :])[0]
    if name in job["files"]:
        return Path(job["files"][name])
    place, _, last = name.rpartition("/")
    folder = job["folders"].get(place + "/")
    return Path(folder) / last if folder and re.fullmatch(r"[\w-]+\.[A-Za-z0-9]+", last) else None


class Here:
    """The folder of a job that Clipen itself left there: its files are where it says."""

    def __init__(self, folder):
        self.folder = folder

    def job(self):
        return json.loads((self.folder / "job.json").read_text(encoding="utf-8"))

    def read(self, address, path):
        return path.read_bytes() if path.is_file() else None

    def keep(self, file, data):
        part = Path(f"{file}.part")
        part.write_bytes(data)
        os.replace(part, file)

    def same(self, file, other):
        part = Path(f"{file}.part")
        part.unlink(missing_ok=True)
        try:
            os.link(other, part)
        except OSError:
            part.write_bytes(Path(other).read_bytes())
        os.replace(part, file)

    def done(self):
        with (self.folder / "done.txt").open("a") as done:
            done.write(".")

    def answer(self, result):
        (self.folder / "result.part").write_text(json.dumps(result), encoding="utf-8")
        os.replace(self.folder / "result.part", self.folder / "result.json")


def _answer(route, job, place):
    path = file_for(route.request.url, job)
    if path is None:
        return route.abort()
    body = place.read(re.split(r"[?#]", route.request.url[len(ORIGIN) :])[0], path)
    if body is None:
        return route.fulfill(status=404, body="")
    kind = KINDS.get(path.suffix.lower(), "application/octet-stream")
    return route.fulfill(status=200, body=body, headers={"content-type": kind, "content-security-policy": POLICY, **ALONE})


def main(place):
    from playwright.sync_api import sync_playwright

    job = place.job()
    said, size, last = {}, None, {}
    with sync_playwright() as playwright:
        browser = _browser(playwright, None)
        try:
            context = sealed(browser, viewport={"width": 1280, "height": 720})
            context.route("**/*", lambda route: _answer(route, job, place))
            page = context.new_page()
            page.goto(f"{ORIGIN}index.html")
            ask = context.new_cdp_session(page).send
            ask("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
            page.evaluate("clipenBegin()")
            for one in job["wanted"]:
                layer, file = job["layers"][one["layer"]], one["file"]
                if size != (size := (layer["width"], layer["height"])):
                    ask("Emulation.setDeviceMetricsOverride", {"width": size[0], "height": size[1], "deviceScaleFactor": job["scale"], "mobile": False})
                    page.evaluate("clipenSettled()")
                said[file] = page.evaluate(f"clipenShow({one['layer']}, {one['second']})")
                clip = {"x": 0, "y": 0, "width": size[0], "height": size[1], "scale": 1}
                if one["layer"] in last and page.evaluate("clipenStill()"):
                    # What stands still looks as it did a moment ago.
                    place.same(file, last[one["layer"]])
                else:
                    place.keep(file, base64.b64decode(ask("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True, "clip": clip})["data"]))
                last[one["layer"]] = file
                place.done()
            return {"said": said, "trouble": page.evaluate("clipenTrouble()")}
        finally:
            browser.close()


if __name__ == "__main__":
    if len(sys.argv) > 2:
        # For somebody else (outside.py): the job's name, the folders of the film and of the typefaces, and both of them open.
        from clipen.onefilm.given import Given

        here = Given(*sys.argv[1:4], *map(int, sys.argv[4:]))
    else:
        here = Here(Path(sys.argv[1]))
    try:
        result = main(here)
    except Exception as error:  # noqa: BLE001 - told to the process that asked for the drawing
        result = {"error": f"{type(error).__name__}: {error}"}
    here.answer(result)
