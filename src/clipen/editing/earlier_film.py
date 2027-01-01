"""An earlier version whose film was let go of to make room (projects/tidying.py), made again to be watched: from its document and the
footage, without an AI. It goes on beside whatever else is done, and changes nothing of the film there is now."""

from __future__ import annotations

import os
import threading

from clipen import errorlog
from clipen.projects import ProjectError

_guard, _jobs = threading.Lock(), {}


class _Job:
    def __init__(self, key):
        self.key, self.cancel, self.progress, self.state, self.message, self.thread = key, threading.Event(), 0.0, "making", None, None


def anything_under_way() -> bool:
    with _guard:
        return any(job.state == "making" for job in _jobs.values())


def state(repository, project_id, run_id, revision_id) -> dict:
    """{"state": "ready", "making", "failed" or "gone", "progress", "preview_url"}"""
    revision = repository.revision_of(project_id, run_id, revision_id)
    if (url := _film(repository, project_id, revision.revision_id)) is not None:
        return {"state": "ready", "progress": 1.0, "preview_url": url}
    with _guard:
        job = _jobs.get((project_id, revision.revision_id))
        if job is None:
            return {"state": "gone", "progress": 0.0, "preview_url": None}
        return {"state": job.state, "progress": round(job.progress, 3), "preview_url": None, **({"message": job.message} if job.message else {})}


def make(repository, project_id, run_id, revision_id) -> dict:
    """Begin to make it, or go on with what is under way. One at a time: the one that was asked for last."""
    told = state(repository, project_id, run_id, revision_id)
    if told["state"] in {"ready", "making"}:
        return told
    revision = repository.revision_of(project_id, run_id, revision_id)
    with _guard:
        for key, other in list(_jobs.items()):
            other.cancel.set()
            if other.state != "making":
                del _jobs[key]
        job = _jobs[(project_id, revision.revision_id)] = _Job((project_id, revision.revision_id))
        job.thread = threading.Thread(target=_work, args=(repository, project_id, revision, job), name="clipen-earlier-film", daemon=True)
        job.thread.start()
    return state(repository, project_id, run_id, revision_id)


def stop(project_id, revision_id) -> None:
    """Nobody waits for it any more. The shots that are there already stay, and it goes on from them the next time."""
    with _guard:
        job = _jobs.pop((project_id, revision_id), None)
    if job is not None:
        job.cancel.set()


def end(project_id) -> None:
    """The project goes, and what is made of it with it: that is over before this returns."""
    with _guard:
        jobs = [_jobs.pop(key) for key in list(_jobs) if key[0] == project_id]
    for job in jobs:
        job.cancel.set()
    for job in jobs:
        job.thread.join(10)


def close() -> None:
    with _guard:
        jobs = list(_jobs.values())
        _jobs.clear()
    for job in jobs:
        job.cancel.set()
    for job in jobs:
        job.thread.join(3)


def _film(repository, project_id, revision_id):
    with repository.projects.connect(project_id) as db:
        row = db.execute("SELECT render_id FROM preview_renders WHERE timeline_id=? AND state='succeeded' ORDER BY created_at DESC LIMIT 1", (revision_id,)).fetchone()
    return f"/api/projects/{project_id}/preview/{row['render_id']}/media" if row else None


def _work(repository, project_id, revision, job):
    from clipen.media import MediaPreviewRepository
    from clipen.rendering import FfmpegPreviewRenderer, PreviewRenderRepository
    from clipen.rendering.hardware import encoder as hardware_encoder

    from .whole_file import film_file, put, rendered

    projects, store = repository.projects, PreviewRenderRepository(repository.projects)
    staging = final = None

    def progress(value):
        job.progress = max(job.progress, min(0.99, value))

    try:
        render_id = store.new_id()
        staging, final = store.output_path(project_id, render_id, staging=True), store.output_path(project_id, render_id)
        film = film_file(projects, project_id, revision.timeline, job.cancel, again=True, progress=lambda done, of: progress(done / max(1, of)))
        if film is not None:
            put(film, staging)
        else:
            renderer = FfmpegPreviewRenderer(MediaPreviewRepository(projects), hardware_acceleration=hardware_encoder() is not None)
            rendered(renderer, project_id, revision.timeline, staging, job.cancel, progress)
        if job.cancel.is_set():
            return
        os.replace(staging, final)
        store.made(project_id, render_id, revision.revision_id, "previews/" + final.name, final.stat().st_size)
        job.state = "ready"
    except Exception as error:  # noqa: BLE001 - told where it was asked for
        if not job.cancel.is_set():
            errorlog.note("an earlier version made again", error, getattr(error, "details", ""))
            job.message = error.message if isinstance(error, ProjectError) else None
        job.state = "failed"
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
        with _guard:
            if job.cancel.is_set() and _jobs.get(job.key) is job:
                del _jobs[job.key]
