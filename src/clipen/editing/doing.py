"""What the AI is at this moment, for a page that shows it: what its program says of itself, what each of its calls is about, and
which shots of the change are there already. All of it is there anyway; no AI is asked."""

from __future__ import annotations

import json
import re

from clipen.projects import ProjectError
from clipen.providers import liveness

_PIECE = re.compile(r"[0-9a-f]{24}\.mp4")
MOST = 60
# The other AIs a film can have at work at once: one that looks at the bare cut, one that looks for songs.
BESIDE = ("second", "songs")


def doing(repository, project_id, run_id, after=0):
    """{"beside": [{"who", ...Signals.now}] for every other AI that runs for it just now, "ai": Signals.now or None, "own": what Clipen itself works at, "calls": [{"id", "at", ...}] since the event after, "last"}"""
    from .one_film import OWN_WORK

    run = repository.get(project_id, run_id)
    if run.state not in ("queued", "running"):
        return {"ai": None, "beside": [], "own": None, "calls": [], "last": after}
    with repository.projects.connect(project_id) as db:
        begun = db.execute("SELECT COALESCE(MAX(sequence),0) FROM edit_agent_events WHERE run_id=? AND event_type IN ('run_created','refinement_requested')", (run.run_id,)).fetchone()[0]
        rows = db.execute(
            "SELECT sequence,payload_json,created_at FROM edit_agent_events WHERE run_id=? AND event_type='ai_at' AND sequence>? ORDER BY sequence DESC LIMIT ?", (run.run_id, max(begun, after), MOST)
        ).fetchall()[::-1]
    calls = [{**json.loads(row["payload_json"]), "id": row["sequence"], "at": row["created_at"]} for row in rows]
    beside = [{"who": who, **signs} for who in BESIDE if (signs := liveness.now(liveness.beside(run.run_id, who)))]
    return {"ai": liveness.now(run.run_id), "beside": beside, "own": OWN_WORK.get(run.run_id), "calls": calls, "last": calls[-1]["id"] if calls else after}


def stands(repository, project_id, run_id, element_id):
    """{"box": [x, y, wide, high]} of a component of the film on the page, in the film's own pixels, for a pointer to it; None where
    that is not known without drawing it."""
    from clipen.onefilm import placing
    from clipen.onefilm.job import Job

    from . import one_film
    from .film_elements import folder_of

    run = repository.get(project_id, run_id)
    timeline = repository.current_revision(project_id, run.run_id).timeline
    known = one_film.known_of(repository.projects, project_id, timeline)
    one = next((one for one in one_film.inside(repository.projects, project_id, timeline) if one["id"] == element_id and "at" in one), None)
    folder = folder_of(repository, project_id, run.run_id)
    if known is None or one is None or not (folder / "job.json").is_file():
        return {"box": None}
    return {"box": placing.stands(Job(folder).maker(), known["html"].read_text(encoding="utf-8"), one["at"])}


def piece(repository, project_id, run_id, name):
    """The file of a shot that is there before its film is."""
    from .film_elements import folder_of

    run = repository.get(project_id, run_id)
    if not _PIECE.fullmatch(name):
        raise ProjectError("not_found", "找不到這顆鏡頭。", status_code=404)
    path = folder_of(repository, project_id, run.run_id) / "pieces" / name
    if path.is_symlink() or not path.is_file():
        raise ProjectError("not_found", "找不到這顆鏡頭。", status_code=404)
    return path
