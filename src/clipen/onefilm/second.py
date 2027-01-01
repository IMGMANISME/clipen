"""Somebody else looks at the bare cut once, when whoever makes the film asks for it, and beside them. Nobody waits for it."""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path

from clipen import on_disk

LONGEST = 100
SAYS = {
    "type": "object",
    "properties": {"says": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 240}}},
    "required": ["says"],
    "additionalProperties": False,
}


class SecondLook:
    def __init__(self, job, adapter, prompt, key=None):
        """key: under which others know that it runs (liveness.py)."""
        self.job, self.adapter, self.prompt, self.key = job, adapter, prompt, key
        self.over = threading.Event()
        self.thread = threading.Thread(target=self._work, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.thread.join(20)

    def _work(self):
        while not (text := self.job.read("second-wanted.html")):
            if self.over.wait(0.5):
                return
        began, told = time.monotonic(), {"says": []}
        try:
            told |= self._look(text)
        except Exception as error:  # noqa: BLE001 - the film is made all the same
            told["why"] = "it was called off: the film was done" if self.over.is_set() else repr(error)[:200]
        told["seconds"] = round(time.monotonic() - began)
        self.job.keep("second.json", json.dumps(told, ensure_ascii=False, indent=1))

    def _look(self, text):
        from clipen.providers import liveness
        from clipen.providers.codex import CodexAttempt

        film = self.job.maker(self.over).read(text)
        attempt = "look_" + uuid.uuid4().hex
        workspace = Path(self.adapter._attempt_root) / attempt
        workspace.mkdir(mode=0o700)
        try:
            schema = workspace / "schema.json"
            schema.write_text(json.dumps(SAYS), encoding="utf-8")
            images = tuple(_sheets(self.job, film, workspace, self.over))
            with liveness.watched(self.key, workspace / f"provider-events-{attempt}.jsonl"):
                answer = self.adapter.execute(
                    CodexAttempt(attempt, workspace, schema, self.prompt(film), timeout_seconds=LONGEST, images=images, light=True), self.over
                )
            return {"says": [str(line) for line in answer.payload.get("says") or ()][:4], "usage": answer.usage.to_dict() if answer.usage else None}
        finally:
            shutil.rmtree(workspace, ignore_errors=True)


def _sheets(job, film, folder, cancel, most=72):
    """The shots in order as pages of small pictures: how each begins, goes on and ends."""
    import cv2
    import numpy as np

    from .footage import Shelf

    shelf = Shelf(job.folder, job.clips, tuple(job.said["size"]), cancel)
    maker, tiles = job.maker(cancel), []
    each = max(1, min(3, most // max(1, len(film.shots))))
    for shot in film.shots:
        used = maker._used(shot)
        for k in range(each):
            page = np.full((180, 320, 3), 30, np.uint8)
            if used:
                source, start, long = used
                clip = shelf.whole(source, width=min(source.width, 640), look=True)
                n = min(clip.frames - 1, int((start + long * (k + 0.5) / each) * float(clip.rate)))
                shelf.need(clip, [n], few=True)
                picture = cv2.imdecode(np.fromfile(str(clip.path(n)), np.uint8), cv2.IMREAD_COLOR)
                share = min(320 / picture.shape[1], 180 / picture.shape[0])
                picture = cv2.resize(picture, None, fx=share, fy=share, interpolation=cv2.INTER_AREA)
                y, x = (180 - picture.shape[0]) // 2, (320 - picture.shape[1]) // 2
                page[y : y + picture.shape[0], x : x + picture.shape[1]] = picture
            says = f"{shot.name} {shot.at + shot.seconds * (k + 0.5) / each:.1f}s"
            for colour, thick in (((0, 0, 0), 4), ((255, 255, 255), 1)):
                cv2.putText(page, says, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, thick, cv2.LINE_AA)
            tiles.append(page)
    for n in range(0, len(tiles), 9):
        some = tiles[n : n + 9] + [np.zeros((180, 320, 3), np.uint8)] * (9 - len(tiles[n : n + 9]))
        page = np.vstack([np.hstack(some[k : k + 3]) for k in (0, 3, 6)])
        path = Path(folder) / f"cut-{n // 9 + 1}.png"
        on_disk.write(path, cv2.imencode(".png", page)[1].tobytes())
        yield path
