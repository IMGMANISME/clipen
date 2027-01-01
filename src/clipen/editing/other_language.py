"""The captions of a finished film in the language that is not shown, drawn beside whatever the person does.

Where a film has its captions as spoken and in the language of the request, turning them is one press, but every shot somebody
speaks in has to be made again for it. So once a film is there and nobody needs the computer, those shots are made with one hand
for each kind of work. Whatever is wanted meanwhile (another version, an export, the press itself) stops it at once; shots that
were made stay, and it goes on where it was. Nothing is done where there is only one language, on a battery, or on a full disk."""

from __future__ import annotations

import json
import shutil
import threading
import time

from clipen import beside, errorlog

_QUIET_SECONDS = 15  # Somebody who has just got a film mostly does something with it first.
_ROOM = 3_000_000_000
_LEFT = "not-ahead.json"
_guard, _jobs = threading.Lock(), {}


class _Job:
    def __init__(self, revision_id):
        self.revision_id, self.over, self.calling, self.thread = revision_id, threading.Event(), threading.Event(), None


def look_after(repository, project_id, run_id, revision_id) -> None:
    """The page shows this version, and both languages are in it: what the other one needs is made, once."""
    with _guard:
        there = _jobs.get(run_id)
        if there is not None and there.revision_id == revision_id or _is_left(repository, project_id, run_id, revision_id):
            return
        for one in _jobs.values():
            _stop(one)  # One film at a time: the one that is looked at.
        _jobs.clear()
        job = _jobs[run_id] = _Job(revision_id)
        job.thread = threading.Thread(target=_work, args=(repository, project_id, run_id, job), name="clipen-other-language", daemon=True)
        job.thread.start()


def leave(projects, project_id, run_id, revision_id) -> None:
    """The person made room: the other language of this version is made when they turn to it, and not ahead of that."""
    folder = projects.root / project_id / "agent-production" / run_id / "onefilm"
    if folder.is_dir():
        (folder / _LEFT).write_text(json.dumps({"revision_id": revision_id}), encoding="utf-8")


def _is_left(repository, project_id, run_id, revision_id) -> bool:
    try:
        said = json.loads((repository.projects.root / project_id / "agent-production" / run_id / "onefilm" / _LEFT).read_text(encoding="utf-8"))
        return said["revision_id"] == revision_id
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _stop(job) -> None:
    job.over.set()
    job.calling.set()


def give_way(run_id) -> None:
    """Somebody wants the same shots now: what is under way is dropped, and it is over before this returns."""
    with _guard:
        job = _jobs.pop(run_id, None)
    if job is not None:
        _stop(job)
        job.thread.join(10)


def close() -> None:
    """Clipen is closing: no process goes on drawing alone."""
    with _guard:
        jobs = [*_jobs.values()]
        _jobs.clear()
    for job in jobs:
        _stop(job)
    for job in jobs:
        job.thread.join(3)


def _wanted_elsewhere(repository, project_id, run_id) -> bool:
    from . import film_elements
    from .film_export import exporting
    from .one_film import OWN_WORK

    if OWN_WORK or exporting() or film_elements.anything_under_way():
        return True
    return repository.get(project_id, run_id).state in {"queued", "running"}


def _may(repository, project_id) -> bool:
    from clipen.power import power_status

    return power_status()["on_battery"] is not True and shutil.disk_usage(repository.projects.root).free > _ROOM


def _work(repository, project_id, run_id, job) -> None:
    began, worked, made = time.monotonic(), 0.0, 0
    try:
        quiet = 0.0
        while not job.over.is_set():
            if _wanted_elsewhere(repository, project_id, run_id):
                quiet = 0.0
            if quiet < _QUIET_SECONDS:
                quiet += 1
                job.over.wait(1)
                continue
            if not _may(repository, project_id):
                job.over.wait(60)
                continue
            job.calling.clear()
            watch = threading.Thread(target=_watch, args=(repository, project_id, run_id, job), daemon=True)
            watch.start()
            t = time.monotonic()
            some, left = _draw(repository, project_id, run_id, job.calling)
            worked, made, quiet = worked + time.monotonic() - t, made + some, 0.0
            called = job.calling.is_set()
            job.calling.set()
            watch.join(5)
            if not called:
                if made:
                    beside.note("captions in the other language", f"{made} shots made ahead in {worked:.0f} s of work, over {time.monotonic() - began:.0f} s{f'; {left} not made' if left else ''}")
                return
    except Exception as error:  # noqa: BLE001 - the press makes them then, as it would have
        if not job.over.is_set():
            errorlog.note("captions in the other language, ahead", error)


def _watch(repository, project_id, run_id, job) -> None:
    while not job.calling.wait(0.5):
        try:
            if _wanted_elsewhere(repository, project_id, run_id):
                job.calling.set()
        except Exception:  # noqa: BLE001 - the project was deleted, or its disk is gone
            _stop(job)


def _draw(repository, project_id, run_id, cancel):
    """(how many shots were made, how many could not be) of the film as it stands with the other language shown."""
    from clipen.onefilm import paper, tongues
    from clipen.onefilm.job import Job

    from .film_elements import folder_of

    job = Job(folder_of(repository, project_id, run_id))
    text = job.read("good.html")
    if not text or (now := tongues.state(job.maker().read(text), job)) is None or not now["both"]:
        return 0, 0
    handed = json.loads(job.read("handed.json") or "{}")
    maker = job.maker(cancel)
    maker.beside = maker.slowly = True
    if not handed.get("cutter", True):
        maker.cutter = None
    maker.front = {tuple(one) for one in handed.get("front") or ()}
    film = maker.read(paper.show(text, "said" if now["shown"] == tongues.SPOKEN else tongues.SPOKEN))
    try:
        made, there, _ = maker.one_by_one(film, cancel.is_set)
    except Exception:
        if cancel.is_set():
            return 0, 0
        raise
    if not cancel.is_set():
        # The footage's frames are many and quickly taken out again.
        shutil.rmtree(job.folder / "frames", ignore_errors=True)
    return made, len(film.shots) - there
