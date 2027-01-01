"""What people's voices are for in this film: heard, or under the music.

In a vlog the voice is the film, so every kept sentence is captioned and the music gives way for all of it.
In a highlight film the song carries the pictures, and people talking may stay muted under it; only a line
the film chose to keep has to be understood. The template says which it is, the person's own request comes
first, and the story plan records the decision.
"""

from __future__ import annotations

import json

ROLES = ("heard", "under_music")


def _plan(projects, project_id, run_id):
    if not run_id:
        return {}
    path = projects.root / project_id / "agent-production" / run_id / "analysis" / "story-plan.json"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 512000:
            return {}
        return json.loads(path.read_text()) or {}
    except (OSError, ValueError):
        return {}


def template_role(skill):
    """The role the film's Skills give voices; None for a film frozen before they said."""
    role = (skill or {}).get("speech")
    return role if role in ROLES else None


def speech_role(projects, project_id, run_id, skill=None):
    """heard, under_music, or None when neither the plan nor the Skill says (films from before)."""
    chosen = (_plan(projects, project_id, run_id).get("speech") or {}).get("role")
    if chosen in ROLES:
        return chosen
    if skill is None and run_id:
        try:
            with projects.connect(project_id) as db:
                row = db.execute(
                    "SELECT json_extract(skill_json, '$.speech') FROM production_sessions WHERE run_id=?", (run_id,)
                ).fetchone()
        except Exception:  # noqa: BLE001 - a film without a session is measured as films were before
            return None
        return row[0] if row and row[0] in ROLES else None
    return template_role(skill)
