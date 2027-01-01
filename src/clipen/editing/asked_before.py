"""What a person asked of a film before the change they ask for now, and what came of each: every round is a new conversation, and
without this “like last time” means nothing to whoever takes it up. Read from the film's own record; no AI is asked to sum it up."""

from __future__ import annotations

import json

# As much as this goes with a change, however many there were before it: the last ones as they were written, those before them in a line,
# and the first ones not at all. All of it is sent again with every call the AI makes.
WHOLE, LINES, ROOM = 4, 8, 1500
_ASKED, _SAID, _LINE = 700, 120, 40

_ENDS = ("run_finished", "provider_failed", "run_cancelled", "run_interrupted", "budget_exhausted")


def told(database, run_id, current, request=None):
    """[a line] for each change asked for before the last one, the oldest first; [] where there are none.
    current: the version the film is at now. request: what is asked for now, which says what the last one left by itself."""
    lines, left = [], ROOM
    for back, one in enumerate(reversed(_rounds(database, run_id, current)[:-1][-WHOLE - LINES :])):
        # What an AI said of it gives way first, then the end of what was asked.
        left_told = not back and bool((request or {}).get("left_last_time"))
        ways = [_line(one, _ASKED, True, left_told), _line(one, _ASKED)] if back < WHOLE else []
        line = next((way for way in [*ways, _line(one, _LINE)] if len(way) < left), None)
        if line is None:
            break
        left -= len(line) + 1
        lines.append(line)
    return list(reversed(lines))


def _line(one, most, whole=False, left_told=False):
    """left_told: what it left undone is told elsewhere."""
    line = f"- {json.dumps(_short(one['asked'], most), ensure_ascii=False)}: {one['became']}"
    if whole and one["became"] == "done":
        if one["said"]:
            line += f"; {_short(one['said'], _SAID)}"
        if one["left"] and not left_told:
            line += f"; not done: {'; '.join(_short(what, 60) for what in one['left'][:3])}"
    return line


def _short(text, most):
    text = " ".join(str(text or "").split())
    return text if len(text) <= most else text[: most - 1].rstrip() + "…"


def _rounds(database, run_id, current):
    """Every change that was asked for: {"n", "asked", "became", "said", "left"}. became: "done"; "taken back", for one that was done and
    is not in the film any more, because the person went back to a version from before it; "cut off", for one of which some is in the film;
    or "not done"."""
    rows = database.execute(
        "SELECT event_type,payload_json FROM edit_agent_events WHERE run_id=? AND event_type IN ('run_created','refinement_requested','revision_created','revision_selected','run_started',"
        f"{','.join('?' * len(_ENDS))}) ORDER BY sequence",
        (run_id, *_ENDS),
    ).fetchall()
    rounds = []
    # {version: the changes that are in it}. A person's own edit has what the version had that it was made of.
    holds, at, working = {}, None, False
    for row in rows:
        kind, payload = row["event_type"], json.loads(row["payload_json"])
        if kind == "refinement_requested":
            rounds.append({"n": len(rounds) + 1, "asked": payload.get("instruction"), "became": "not done", "said": "", "left": []})
            at = payload.get("base_revision_id") or at
        elif kind == "run_started":
            working = True
        elif kind in ("run_created", "revision_created", "revision_selected"):
            version = payload.get("revision_id")
            # What an AI's round makes holds its change, whether or not the picture was there once before; a version somebody goes back to
            # holds what it held then.
            if working and rounds:
                holds[version] = holds.get(at, frozenset()) | {rounds[-1]["n"]}
            elif version not in holds:
                holds[version] = holds.get(at, frozenset())
            at = version
        elif kind in _ENDS:
            working = False
            if kind == "run_finished" and rounds:
                report = payload.get("report") or {}
                rounds[-1].update(became="done", said=payload.get("summary") or "", left=[item["what"] if isinstance(item, dict) else item for item in report.get("not_done") or ()])
    there = holds.get(current, frozenset())
    for one in rounds:
        if one["became"] == "done" and one["n"] not in there:
            one["became"] = "taken back"
        elif one["became"] == "not done" and one["n"] in there:
            one["became"] = "cut off"
    return rounds
