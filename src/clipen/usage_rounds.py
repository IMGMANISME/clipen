"""What one round of a film came to, read from the film's own project once the round is over: each round begins with a press of Start, Send
or Go on, and ends with what is written down when it stops. The project is only read, away from the film, and nothing of what is asked,
said or shown in it is looked at."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

PRESSED = {"run_created": "new_film", "refinement_requested": "change", "run_resumed": "continue"}
_STOPS = ("run_finished", "run_cancelled", "provider_failed", "run_interrupted")
_LOOKING, _WRITING = ("see_footage", "look_closer", "listen"), ("write_film", "change_film")
_ENDED = {
    "provider_usage_limit": "usage_limit",
    "provider_authentication_required": "login_lost",
    **dict.fromkeys(("provider_network_error", "provider_unavailable", "provider_protocol_error", "provider_stopped_early", "provider_timed_out"), "ai_disconnected"),
    # Clipen is being closed: it stops the AI itself and nobody pressed Stop.
    "provider_cancelled": "closed",
}


def _open(projects: Path, project_id: str) -> sqlite3.Connection:
    database = sqlite3.connect(f"{(projects / project_id / 'project.sqlite3').as_uri()}?mode=ro", uri=True, timeout=2)
    database.row_factory = sqlite3.Row
    return database


def _at(text) -> datetime:
    return datetime.fromisoformat(text)


def pressed(database, run_id) -> list[dict]:
    """[{"sequence", "round", "at"}] of every press this film had, oldest first."""
    rows = database.execute(
        f"SELECT sequence,event_type,created_at FROM edit_agent_events WHERE run_id=? AND event_type IN ({','.join('?' * len(PRESSED))}) ORDER BY sequence",
        (run_id, *PRESSED),
    ).fetchall()
    return [{"sequence": r["sequence"], "round": PRESSED[r["event_type"]], "at": r["created_at"]} for r in rows]


def _ai(database, run_id, sequence) -> str | None:
    """The AI that was at it in the round begun by this press: another one may have gone on with the film since."""
    ends = next((p["sequence"] for p in pressed(database, run_id) if p["sequence"] > sequence), 1 << 62)
    switched = database.execute("SELECT sequence,payload_json FROM edit_agent_events WHERE run_id=? AND event_type='provider_switched' ORDER BY sequence", (run_id,)).fetchall()
    if before := [one for one in switched if one["sequence"] < ends]:
        return json.loads(before[-1]["payload_json"])["to"]
    if switched:
        return json.loads(switched[0]["payload_json"])["from"]
    run = database.execute("SELECT provider FROM edit_agent_runs WHERE run_id=?", (run_id,)).fetchone()
    return run and run["provider"]


def begun(projects: Path, project_id: str, run_id: str) -> dict:
    """What is known of a round as it is pressed. {"round_started" facts, and "sequence": the press it goes by, "template", "own_skill"}"""
    with closing(_open(projects, project_id)) as database:
        presses = pressed(database, run_id)
        facts = {"sequence": presses[-1]["sequence"], "round": presses[-1]["round"], "nth": len(presses), "ai": _ai(database, run_id, presses[-1]["sequence"])}
        session = database.execute(
            "SELECT json_extract(intent_json,'$.target_duration_seconds') AS asked,json_extract(skill_json,'$.template') AS template,"
            "json_extract(skill_json,'$.skill_chain') AS chain FROM production_sessions WHERE run_id=?",
            (run_id,),
        ).fetchone()
        if session:
            facts |= {"asked_seconds": session["asked"], **_skills(session)}
        return {**facts, **_footage(database)}


def _skills(session) -> dict:
    """Whether a template was chosen, and whether anything of the person's own goes with the film: never which."""
    chain = [one for one in json.loads(session["chain"] or "[]") if isinstance(one, dict) and one.get("skill_id") != "clipen-basic"]
    return {"template": bool(session["template"]), "own_skill": any(one.get("source") == "custom" for one in chain)}


def _footage(database) -> dict:
    seconds = side = clips = 0
    for row in database.execute(
        "SELECT s.details_json FROM current_inventory c JOIN inventory_items i ON i.run_id=c.run_id "
        "JOIN media_streams s ON s.version_id=i.version_id WHERE s.kind='video' AND i.status='usable'"
    ):
        details = json.loads(row[0])
        clips += 1
        side = max(side, min(details.get("width") or 0, details.get("height") or 0))
        base = re.fullmatch(r"(\d+)/(\d+)", str(details.get("time_base") or ""))
        if base and str(details.get("duration_ts") or "").isdigit():
            seconds += int(details["duration_ts"]) * int(base[1]) / max(1, int(base[2]))
    return {"clips": clips, "footage_minutes": seconds / 60, "footage_side": side} if clips else {}


def _events(database, run_id, sequence) -> list:
    """[(kind, payload, when)] from one press to the next."""
    ends = next((p["sequence"] for p in pressed(database, run_id) if p["sequence"] > sequence), None)
    kinds = ("run_started", "ai_called", "tool_called", "tool_completed", "tool_failed", "one_film_told", *PRESSED, *_STOPS)
    return [
        (row["event_type"], json.loads(row["payload_json"]), _at(row["created_at"]))
        for row in database.execute(
            f"SELECT event_type,payload_json,created_at FROM edit_agent_events WHERE run_id=? AND sequence>=? AND sequence<? AND event_type IN ({','.join('?' * len(kinds))}) ORDER BY sequence",
            (run_id, sequence, ends or 1 << 62, *kinds),
        )
        if json.loads(row["payload_json"] or "{}").get("authority") != "user"
    ]


def stage(events) -> str:
    """What was being done when the last of these was written down."""
    now, begun_, asked = "queued", False, False
    for kind, payload, _ in events:
        tool = payload.get("tool")
        if kind in _STOPS:
            break
        if kind == "run_started":
            now, begun_ = "opening", True
        elif kind == "ai_called":
            now, asked = "ai_starting", True
        elif kind == "tool_called":
            now = "making" if tool == "make_film" else "looking" if tool in _LOOKING else "writing" if tool in _WRITING else "handing_over" if tool == "hand_over" else now
        elif kind in ("tool_completed", "tool_failed") and (begun_ or asked):
            now = "saving" if tool == "make_film" else "thinking"
    return now


def stage_at(projects: Path, project_id: str, run_id: str, sequence: int, moment: datetime) -> str:
    """What was being done in a round at that moment, which may be over by the time somebody asks."""
    with closing(_open(projects, project_id)) as database:
        events = [event for event in _events(database, run_id, sequence) if event[2] <= moment]
    return "idle" if any(kind in _STOPS for kind, *_ in events) else stage(events)


def over(projects: Path, project_id: str, run_id: str, sequence: int, closing_down: bool = False) -> dict:
    """The facts of a round that is over. closing_down: Clipen is being closed. One that has no end written down, or only the note that is
    made of it when Clipen opens again, is lost: Clipen went away under it, and when is not known."""
    with closing(_open(projects, project_id)) as database:
        events, ai = _events(database, run_id, sequence), _ai(database, run_id, sequence)
    kind, payload, when = next(((k, p, w) for k, p, w in events if k in _STOPS), (None, {}, None))
    code = payload.get("error_code")
    ended = {"run_finished": "finished", "run_cancelled": "stopped", "provider_failed": _ENDED.get(code, "failed")}.get(kind, "closed" if closing_down else "lost")
    told = next((p for k, p, _ in reversed(events) if k == "one_film_told"), {})
    at, seconds, made, signs = (told.get(name) or {} for name in ("at", "seconds", "made_of", "signs"))
    reckoned = told.get("reckoned") or _left(projects / project_id / "agent-production" / run_id / "onefilm", events[0][2] if events else None)
    usage, asked = told.get("usage") or {}, "asked" in seconds
    effort = told.get("effort")
    facts = {
        "ended": ended,
        "stopped_at": None if ended == "finished" else stage(events),
        "handed_over": not (told.get("not_handed_over") or told.get("out_of_time")) if "ai_done" in at else False if asked else None,
        "measured": told.get("measured"),
        "error_code": (told.get("why") if code == "clipen_error" else None) or code if ended not in ("finished", "stopped", "closed", "lost") else None,
        "ai": ai,
        "model": told.get("model") or ("default" if asked else None),
        "effort": "default" if effort == "the AI's own setting" else effort,
        "longest_silence": signs.get("longest_silence") if asked else None,
        "seconds": (when - events[0][2]).total_seconds() if when and ended not in ("lost",) else None,
        "seconds_measure": seconds.get("measured"),
        "to_ai": at.get("ai_began"),
        "to_rough_cut": at.get("first_cut"),
        "to_delivery": at.get("ai_done"),
        "to_watchable": at.get("to_watch", at.get("all_made")),
        "seconds_ai": told.get("ai_alone") if asked else None,
        "seconds_tools": told.get("ai_waited_for_tools") if asked else None,
        "seconds_render": seconds.get("rendered"),
        "tools": reckoned.get("tools"),
        "refused_for": reckoned.get("refused_for"),
        "mistakes": reckoned.get("mistakes"),
        "film_seconds": made.get("seconds"),
        "shots": made.get("shots"),
        "tokens_in": usage.get("input_tokens"),
        "tokens_out": usage.get("output_tokens"),
        **({"use": {**reckoned["use"], **({"left": len(told.get("left") or ())} if "warned" in reckoned["use"] else {})}} if reckoned.get("use", {}).get("tried") else {}),
        **{name: reckoned.get(name) for name in ("changes", "changed_again", "thrown_away")},
        "missing": told.get("missing") if "ai_done" in at else None,
        "kit": made.get("kit"),
        "joins": made.get("joins"),
        "seconds_bare": made.get("seconds_bare"),
        "longest_bare": made.get("longest_bare"),
    }
    return {name: value for name, value in facts.items() if value is not None}


def _left(folder: Path, since) -> dict:
    """How the tools went in a round that left no account of itself, from what the tools wrote down as they went."""
    from clipen.onefilm import reckoning

    try:
        rows = [row for row in json.loads((folder / "used.json").read_text(encoding="utf-8")) if since is None or row["at"] >= since.timestamp() - 1]
        return reckoning.tally(rows) if rows else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
