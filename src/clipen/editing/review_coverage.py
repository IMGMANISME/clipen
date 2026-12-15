"""Which texts and graphics of a revised draft the AI never looked at as they now stand.

An AI request can change many graphics at once (one look change restyles every
card) and still only inspect a few rendered stills. The workbench marks the rest
so a person knows where to look first. A text or graphic counts as seen when:

- a rendered still of this exact revision shows it;
- an editorial review checked it or carried it over unchanged;
- the AI saw its own sheet after adding or changing it, and it is unchanged since;
- the person already watched it, unchanged, in the version they asked changes on.

A still of an earlier revision may show a different look, so it says nothing
about this one; a fingerprint covers the graphic's design and the shot under it.
A new film is checked by measurement, not shot by shot: nothing is marked there.
"""

from __future__ import annotations

import json

from clipen.domain import EditTimeline, TrackKind

from .editorial_review import text_fingerprints


def ai_review_coverage(db, run_id: str, timeline: EditTimeline, revision_id: str) -> dict | None:
    rows = [
        (row["sequence"], row["event_type"], json.loads(row["payload_json"]))
        for row in db.execute(
            "SELECT sequence,event_type,payload_json FROM edit_agent_events WHERE run_id=? "
            "AND event_type IN ('refinement_requested','revision_created','production_review',"
            "'editorial_review','graphic_sheet_seen') ORDER BY sequence",
            (run_id,),
        )
    ]
    created = next(
        (s for s, kind, p in rows if kind == "revision_created" and p.get("revision_id") == revision_id), None
    )
    requests = [(s, p) for s, kind, p in rows if kind == "refinement_requested" and (created is None or s < created)]
    if not requests:
        return None
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    texts = [
        (item.item_id, item.start_frame, item.start_frame + item.duration_frames)
        for track in timeline.tracks
        if track.kind is TrackKind.TITLE
        for item in track.items
    ]
    prints = text_fingerprints(timeline)
    seen: set[str] = set()
    known: set[str] = set()
    for _, kind, payload in rows:
        if kind == "graphic_sheet_seen":
            known.add(payload.get("fingerprint"))
        if payload.get("revision_id") != revision_id:
            continue
        if kind == "production_review":
            frames = [float(offset) * fps for offset in payload.get("offsets_seconds", [])]
            seen |= {item_id for item_id, start, end in texts if any(start <= frame < end for frame in frames)}
        elif kind == "editorial_review":
            seen |= {check["item_id"] for check in payload.get("text_checks", []) if "item_id" in check}
            known |= set(payload.get("carried_texts", []))
    known |= _watched(db, {p.get("base_revision_id") for _, p in requests} - {None, revision_id})
    seen |= {item_id for item_id, print_ in prints.items() if print_ in known}
    return {
        "revision_id": revision_id,
        "total": len(texts),
        "unreviewed_item_ids": [item_id for item_id, _, _ in texts if item_id not in seen],
    }


def _watched(db, revision_ids) -> set[str]:
    """Fingerprints of every text and graphic in the versions the person watched before asking for changes."""
    if not revision_ids:
        return set()
    rows = db.execute(
        f"SELECT payload_json FROM edit_agent_revisions WHERE revision_id IN ({','.join('?' * len(revision_ids))})",
        sorted(revision_ids),
    ).fetchall()
    result: set[str] = set()
    for row in rows:
        try:
            result |= set(text_fingerprints(EditTimeline.from_payload(json.loads(row["payload_json"]))).values())
        except (TypeError, ValueError, KeyError):
            continue
    return result
