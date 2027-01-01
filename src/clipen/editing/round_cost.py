"""What rounds of films made in one conversation really took on this computer: the share of the plan, and the time. The page tells from
the last ones what the next may take, and in a film's history what each took and every AI took in all. Read from what a round tells of
itself when it is over; no AI is asked for it."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime

from clipen.projects.storage import utc_now

KEPT = 12
OWN_SETTING = "the AI's own setting"  # As one_film.py says it where no effort was chosen.
SETTLED = "quota_settled"  # A plan's figures once they hold what the round used: {attempt, quota}, or no quota where they could not be read.
SETTLES = 60  # seconds a plan's figure follows what was used
_AGAIN = 20  # seconds
_read = {}
_guard = threading.Lock()


def rounds(projects):
    """[{provider, model, effort, change, used: {window: percent}, seconds: {watch, all, ai}, film_seconds}], the newest first."""
    root = projects.root
    with _guard:
        when, found = _read.get(root, (0, None))
        if found is None or time.monotonic() - when > _AGAIN:
            found = _found(root)
            _read[root] = (time.monotonic(), found)
        return found


def _found(root):
    from .one_film import TOLD

    rows = []
    for path in root.glob("prj_*/project.sqlite3"):
        try:
            database = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=1)
            try:
                rows += database.execute("SELECT created_at,run_id,sequence,payload_json FROM edit_agent_events WHERE event_type=? ORDER BY event_id DESC LIMIT 40", (TOLD,)).fetchall()
            finally:
                database.close()
        except sqlite3.Error:
            continue  # One that is being written, or damaged: the others tell enough.
    first = {}
    for _, run, sequence, _ in rows:
        first[run] = min(sequence, first.get(run, sequence))
    found = []
    for _, run, sequence, payload in sorted(rows, reverse=True):
        try:
            one = told(json.loads(payload), sequence != first[run])
        except (ValueError, TypeError, AttributeError):
            continue
        if one:
            found.append(one)
        if len(found) == 2 * KEPT:
            break
    return [one for change in (False, True) for one in [o for o in found if o["change"] is change][:KEPT]]


def told(said, later=False):
    """One round, or None where it was cut off or no AI was asked. later: not the first of its film, for what an earlier Clipen kept."""
    at = said.get("at") or {}
    if said.get("ended") != "finished" or "ai_began" not in at or not said.get("usage"):
        return None
    watch = at.get("to_watch", at.get("all_made"))
    return {
        "provider": said.get("provider_id") or _ids().get(said.get("provider")),
        "model": said.get("model"),
        "effort": said.get("effort") if said.get("effort") != OWN_SETTING else None,
        "change": bool(said.get("change", later)),
        "used": _used(said.get("quota_before"), said.get("quota_after")),
        "seconds": {"ai": at.get("ai_done"), "watch": watch, "all": at.get("all_made")},
        "film_seconds": said.get("film_seconds"),
    }


def _ids():
    from clipen.provider_registry import PROVIDERS

    return {one.display_name: one.provider_id for one in PROVIDERS.values()}


def _used(before, after):
    """{window: percent}; not told for one that began anew meanwhile."""
    return {kind: used for kind, used in _between(before, after).items() if used is not None}


def windows(quota):
    """{kind: reading} of the plan itself as it stood just then. A limit that one model has of its own is another one, and what was seen
    earlier says nothing of now."""
    quota = quota or {}
    if quota.get("source", "live") != "live":
        return {}
    return {w["kind"]: w for w in quota.get("windows") or () if w.get("used_percent") is not None and not w.get("model")}


def _percent(window):
    """As finely as the AI tells it: Codex only in whole ones."""
    return window.get("exact", window["used_percent"])


def _same(one, two):
    return not one.get("resets_at") or not two.get("resets_at") or abs(one["resets_at"] - two["resets_at"]) <= 120


def _between(before, after):
    """{window: percent, or None where that cannot be told: it began anew meanwhile, was read only once, or the plan is another one}"""
    one, two = windows(before), windows(after)
    plans = [quota.get("plan") for quota in (before, after) if quota]
    changed = len(plans) == 2 and all(plans) and plans[0] != plans[1]
    told = lambda kind: not changed and kind in one and kind in two and _same(one[kind], two[kind]) and _percent(two[kind]) >= _percent(one[kind])
    return {kind: round(_percent(two[kind]) - _percent(one[kind]), 2) if told(kind) else None for kind in _KINDS if kind in one or kind in two}


# In a film's history

_KINDS = ("five_hour", "weekly", "other")
_ENDS = ("run_finished", "provider_failed", "run_cancelled", "run_interrupted", "budget_exhausted", "waiting_for_person")


def pool(provider, model):
    """What of an AI's plan a model draws on, where one plan holds several: Antigravity counts Google's own models and the others apart."""
    if provider != "antigravity":
        return None
    return "Gemini" if not model or "gemini" in model.lower() else "Claude · GPT"


def of_film(database, run_id, provider, now=None):
    """Every round of one film, the oldest first: [{at: sequence it began with, ended, provider, pool, seconds, asked, used, least, waits}].
    asked: an AI was. used: {window: percent or None}, {} where nothing of its plan was read. least: it took that at the least, as the
    figures were read before they held all of it. waits: they are being read again. `provider` is the film's AI now."""
    rows = [
        (row["sequence"], row["event_type"], json.loads(row["payload_json"]), row["created_at"], row["before"])
        for row in database.execute(
            f"SELECT * FROM (SELECT sequence,event_type,payload_json,created_at,LAG(created_at) OVER (ORDER BY sequence) AS before "
            f"FROM edit_agent_events WHERE run_id=?) WHERE event_type IN ("
            f"'run_started','machine_slept','footage_waited','provider_switched','one_film_told',?,{','.join('?' * len(_ENDS))}) ORDER BY sequence",
            (run_id, SETTLED, *_ENDS),
        )
    ]
    switched = [payload for _, kind, payload, *_ in rows if kind == "provider_switched"]
    settled = {payload.get("attempt"): payload.get("quota") for _, kind, payload, *_ in rows if kind == SETTLED}
    ai, found, last = switched[0].get("from") if switched else provider, [], {}
    for sequence, kind, payload, when, before in rows:
        one = found[-1] if found else None
        if kind == "provider_switched":
            ai = payload.get("to", ai)
        elif kind == "run_started":
            found.append({"at": sequence, "ended": False, "provider": ai, "pool": pool(ai, None), "seconds": 0, "asked": True, "used": {}, "least": False, "waits": False, "began": when})
        elif one is None:
            continue
        elif kind in ("machine_slept", "footage_waited"):
            if not one["ended"]:
                one["seconds"] -= payload.get("seconds") or 0
        elif kind in _ENDS and not one["ended"]:
            # Found cut off only when Clipen was opened again, it worked until the last that is known of it.
            one.update(ended=True, seconds=max(0, one["seconds"] + _seconds(one["began"], before if kind == "run_interrupted" else when)))
        elif kind == "one_film_told":
            _tell(one, payload, settled, last, when, now)
    for number, one in enumerate(found):
        del one["began"]
        one["waits"] = one["waits"] and number == len(found) - 1
    return found


def _tell(one, said, settled, last, when, now):
    one["provider"] = said.get("provider_id") or _ids().get(said.get("provider")) or one["provider"]
    one["pool"] = pool(one["provider"], said.get("model"))
    if "ai_began" not in (said.get("at") or {}):
        one["asked"] = False
        return
    attempt, mine = said.get("attempt"), (one["provider"], one["pool"])
    after, sure = settled.get(attempt) if attempt else None, True
    if not windows(after):
        after, sure = said.get("quota_after"), False
        one["waits"] = bool(attempt) and attempt not in settled and _seconds(when, now or utc_now()) < 3 * SETTLES
    # Whose program may have told what it was told before says no more than that either.
    sure = sure and not (after or {}).get("unsure")
    before, known = windows(said.get("quota_before")), last.get(mine) or {}
    for kind, was in known.items():
        # What was read before this round may be a little old: it cannot have been less than where the last one of the same AI left it.
        if kind in before and _same(before[kind], was) and _percent(was) > _percent(before[kind]):
            before[kind] = was
    used = _between({"plan": (said.get("quota_before") or {}).get("plan"), "windows": list(before.values())}, after)
    # Nothing more to be seen the moment it ended is no sign that nothing was used.
    one["used"] = {kind: None if percent == 0 and not sure else percent for kind, percent in used.items()}
    one["least"] = not sure and any(one["used"].values())
    last[mine] = windows(after)


def together(rounds):
    """What some rounds took: {used: {window: percent or None}, least, waits}, or None where no AI was asked in them."""
    asked = [one for one in rounds if one["asked"]]
    if not asked:
        return None
    parts = lambda kind: [one["used"].get(kind) for one in asked]
    used = {kind: None if all(p is None for p in parts(kind)) else sum(p or 0 for p in parts(kind)) for kind in _KINDS if any(kind in one["used"] for one in asked)}
    least = any(one["least"] for one in asked) or any(p is None for kind in used if used[kind] is not None for p in parts(kind))
    return {"used": {kind: used[kind] and round(used[kind], 2) for kind in used}, "least": least, "waits": any(one["waits"] for one in asked)}


def by_ai(rounds):
    """[{provider, pool, seconds, rounds, used: {window: {percent, least, missing}}, waits}], in the order they first worked on the film.
    missing: how many rounds are not in that percent, because it could not be read. Shares of different plans are never added up."""
    groups = {}
    for one in rounds:
        if one["ended"]:
            groups.setdefault((one["provider"], one["pool"]), []).append(one)
    told = []
    for (provider, of), own in groups.items():
        asked = [one for one in own if one["asked"]]
        used = {}
        for kind in _KINDS:
            read = [one for one in asked if one["used"].get(kind) is not None]
            if any(kind in one["used"] for one in asked):
                used[kind] = {"percent": round(sum(one["used"][kind] for one in read), 2) if read else None, "least": any(one["least"] for one in read), "missing": len(asked) - len(read)}
        told.append({"provider": provider, "pool": of, "seconds": round(sum(one["seconds"] for one in own)), "rounds": len(asked), "used": used, "waits": any(one["waits"] for one in own)})
    return told


def _seconds(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
