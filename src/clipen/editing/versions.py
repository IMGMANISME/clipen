"""Versions a person can return to: one per complete edit, not one per AI tool call.

The AI saves a revision after every small step (one caption, one label), and
those stay available for repair tools. People see a version when an AI request
ends (finished, or stopped part way with changes) and after each restore.
Projects from before review notes may also hold manual edits, still labelled below.
"""

import json
import sqlite3

from clipen.i18n import english, tr
from clipen.projects import ProjectError
from clipen.provider_registry import get_provider

from .round_cost import by_ai, of_film, together
from .said_again import again

_STOPS = {"provider_failed", "run_cancelled", "run_interrupted", "budget_exhausted", "waiting_for_person"}
_STOP_REASONS = {
    "provider_usage_limit": "額度不足時停下",
    "provider_timed_out": "AI 很久沒有進度時停下",
    "provider_authentication_required": "登入過期時停下",
    "provider_stopped_early": "AI 提早結束",
    "delivery_blocked": "交付檢查未通過",
    "provider_network_error": "連線中斷時停下",
    "provider_model_unavailable": "選的模型不能用",
}
_STOP_REASONS_EN = {
    "provider_usage_limit": "stopped at a usage limit",
    "provider_timed_out": "stopped when the AI made no progress",
    "provider_authentication_required": "stopped when the sign-in expired",
    "provider_stopped_early": "the AI stopped early",
    "delivery_blocked": "delivery checks not passed",
    "provider_network_error": "stopped when the connection dropped",
    "provider_model_unavailable": "the chosen model cannot be used",
}
# Labels for manual edits: rewording a graphic now, and the edits earlier Clipen versions allowed.
_MANUAL = {
    "move_elements": "移動元件",
    "edit_text": "文字與時間",
    "configure_text_style": "文字外觀",
    "remove_item": "刪除元素",
    "trim_clip": "裁切片段",
    "reorder_clips": "重排片段",
    "split_clip": "分割片段",
    "replace_clip_source": "替換來源",
    "insert_clip": "插入片段",
    "set_source_audio": "原音",
    "set_color_grade": "調色",
    "match_colour": "對色",
    "set_mosaic": "馬賽克",
    "set_transition": "轉場",
    "move_shot": "鏡頭移動",
    "set_shot_speed": "鏡頭速度",
    "mark": "標記畫面裡的東西",
    "set_speed": "鏡頭速度",
    "set_camera": "鏡頭運動",
    "join_shots": "接鏡頭",
    "set_look": "光和質感",
    "draw": "字和圖形",
    "set_fade": "淡入淡出",
    "remove_clip_effect": "移除效果",
    "place_audio": "音樂與音效",
    "remove_audio": "移除聲音",
    "remove_program_component": "移除畫面效果",
    "add_custom_component": "新增畫面效果",
    "place_painting": "放進自己畫的畫面",
    "repeat_painting": "重複同一個字卡設計",
    "update_custom_component": "修改畫面效果",
    "set_component_text": "畫面效果文字",
    "edit_component": "修改畫面效果",
    "edit_caption": "修改字幕",
    "remove_caption": "刪除字幕",
    "add_captions": "補上字幕",
    "slip_clip": "微調鏡頭片段",
    "edit_component_look": "畫面效果外觀",
}

_MANUAL_EN = {
    "move_elements": "moved components",
    "edit_text": "text and timing",
    "configure_text_style": "text look",
    "remove_item": "removed an element",
    "trim_clip": "trimmed a clip",
    "reorder_clips": "reordered clips",
    "split_clip": "split a clip",
    "replace_clip_source": "replaced a source",
    "insert_clip": "inserted a clip",
    "set_source_audio": "original sound",
    "set_color_grade": "colour",
    "match_colour": "matched colour",
    "set_mosaic": "mosaic",
    "set_transition": "transition",
    "move_shot": "camera move",
    "set_shot_speed": "shot speed",
    "mark": "marked something in a shot",
    "set_speed": "shot speed",
    "set_camera": "camera",
    "join_shots": "how two shots join",
    "set_look": "light and texture",
    "draw": "words and shapes",
    "set_fade": "fade",
    "remove_clip_effect": "removed an effect",
    "place_audio": "music and effects",
    "remove_audio": "removed sound",
    "remove_program_component": "removed a graphic",
    "add_custom_component": "added a custom graphic",
    "place_painting": "added a painted passage",
    "repeat_painting": "used a drawing again",
    "update_custom_component": "changed a custom graphic",
    "set_component_text": "graphic text",
    "edit_component": "edited a graphic",
    "edit_caption": "edited a caption",
    "remove_caption": "removed a caption",
    "add_captions": "added a caption",
    "slip_clip": "slipped a shot",
    "edit_component_look": "graphic look",
}


def _name(provider_id):
    try:
        return get_provider(provider_id).display_name
    except (ProjectError, ValueError):
        return "AI"


def versions(database, run_id, provider, styles=None, current=None, effects=frozenset()):
    """Versions of one film, newest first, each saying what changed. `provider` is the run's current AI;
    `current` the revision the film is at now, which is always the newest entry; `effects` the added sounds that are no song."""
    rows = database.execute(
        "SELECT sequence,event_type,payload_json,created_at FROM edit_agent_events WHERE run_id=? AND event_type IN "
        "('run_created','refinement_requested','revision_created','revision_selected','run_finished','provider_failed','run_cancelled',"
        "'run_interrupted','budget_exhausted','waiting_for_person','tool_completed','provider_switched','provider_finished',"
        "'run_started') ORDER BY sequence",
        (run_id,),
    ).fetchall()
    switches = [json.loads(r["payload_json"]) for r in rows if r["event_type"] == "provider_switched"]
    current_ai = switches[0]["from"] if switches else provider
    latest = start = None
    request = None
    sent = {}
    result = []

    skipped = []
    # Tokens an AI attempt used, waiting for the version that attempt produced.
    pending, last_ai, span = None, None, 0
    # The film's rounds by the step each began with (round_cost.py): the one going on, those that worked toward the next version, their seconds.
    took, began = None, None
    rounds, toward = {one["at"]: one for one in of_film(database, run_id, provider)}, []
    # What the film's samples took: the finished film's time holds them too, as its share of the quota does.
    sampled = 0

    def add(kind, label, created_at, detail=None):
        nonlocal pending, last_ai, took, toward
        if latest is None or (result and result[-1]["revision_id"] == latest):
            if latest is not None:
                skipped.append((kind, label, created_at))
            return
        entry = {"revision_id": latest, "kind": kind, "label": label, "detail": detail, "created_at": created_at}
        if kind.startswith("ai_"):
            entry["usage"], pending, last_ai = pending, None, (entry, span)
            entry["work_seconds"], took = None if took is None else round(took), None
            entry["by"], entry["rounds"], toward = current_ai, toward, []
        result.append(entry)

    for row in rows:
        kind, payload = row["event_type"], json.loads(row["payload_json"])
        usage = payload.get("usage") if kind in ("provider_finished", "provider_failed") else None
        if isinstance(usage, dict):
            # A finished attempt reports after its version is listed; a stopped one before.
            if kind == "provider_finished" and last_ai is not None and last_ai[1] == span:
                last_ai[0]["usage"] = add_usage(last_ai[0]["usage"], usage)
            else:
                pending = add_usage(pending, usage)
        if kind in ("run_created", "refinement_requested"):
            # An attempt that changed nothing has no version to show it; it still counts in the film's total.
            span, pending, took, sampled, toward = span + 1, None, None, 0, []
        if kind == "run_started":
            began = row["sequence"]
            toward.append(began)
        elif (kind == "run_finished" or kind in _STOPS) and began is not None:
            took = (took or 0) + rounds[began]["seconds"]
            began = None
        if kind in ("revision_created", "revision_selected"):
            latest = payload.get("revision_id", latest)
            if start is None:
                start = latest
        elif kind == "run_created":
            request, start, sent = None, latest, {}
        elif kind == "refinement_requested":
            request, start = payload.get("instruction"), payload.get("base_revision_id", latest)
            sent = {
                item.get("reference_id"): item
                for item in (payload.get("references") or {}).get("items", [])
                if isinstance(item, dict)
            }
        elif kind == "provider_switched":
            current_ai = payload.get("to", current_ai)
        elif kind == "run_finished":
            label = tr(
                f"{_name(current_ai)} {'打磨' if request else '製作'}完成",
                f"{_name(current_ai)} {'revision' if request else 'first cut'} finished",
            )
            if took is not None and not (result and result[-1]["revision_id"] == latest):
                took += sampled
            add("ai_complete", label, row["created_at"], request)
            sampled = 0
            if result and result[-1]["revision_id"] == latest:
                # A stopped request that was continued and then finished without further changes ends
                # on the version it stopped at: that version is the finished film now, not a draft.
                if result[-1]["kind"] == "ai_partial":
                    # Finished by Clipen once its preview could be made: the AI's own time stays on it.
                    at = result[-1]["created_at"] if payload.get("settled") else row["created_at"]
                    result[-1].update(kind="ai_complete", label=label, created_at=at, by=current_ai)
                if took is not None and result[-1]["kind"].startswith("ai_"):
                    result[-1]["work_seconds"] = (result[-1].get("work_seconds") or 0) + round(took)
                    took = None
                if result[-1]["kind"].startswith("ai_"):
                    result[-1]["rounds"] += toward
                    toward = []
                result[-1]["report"] = _report(payload, sent)
            start = latest
        elif kind in _STOPS:
            # A stop that changed nothing is not a version.
            if latest != start and kind == "waiting_for_person":
                sampled += took or 0
                add(
                    "ai_partial",
                    tr(f"{_name(current_ai)} 樣片", f"{_name(current_ai)} sample"),
                    row["created_at"],
                    request,
                )
            elif latest != start:
                reasons = _STOP_REASONS_EN if english() else _STOP_REASONS
                reason = reasons.get(payload.get("error_code"), tr("製作中斷", "interrupted"))
                add(
                    "ai_partial",
                    tr(f"{_name(current_ai)} 未完成（{reason}）", f"{_name(current_ai)} unfinished ({reason})"),
                    row["created_at"],
                    request,
                )
            start = latest
        elif kind == "tool_completed" and payload.get("authority") == "user":
            tool = payload.get("tool")
            said = again(payload.get("said"))
            add(
                "restore" if tool == "restore_revision" else "manual",
                tr("還原版本", "Restored a version")
                if tool == "restore_revision"
                else tr(f"手動修改：{said or _MANUAL.get(tool, '編輯')}", f"Your edit: {said or _MANUAL_EN.get(tool, 'edit')}"),
                row["created_at"],
            )
            if said and result and result[-1]["revision_id"] == latest:
                result[-1]["said"] = said
            start = latest
    # Older projects did not record a step that went back to an earlier picture; show where the film is now.
    if current and result and result[-1]["revision_id"] != current and skipped:
        kind, label, created_at = skipped[-1]
        result.append({"revision_id": current, "kind": kind, "label": label, "detail": None, "created_at": created_at})
    _describe(database, run_id, result, styles or {}, effects)
    for number, entry in enumerate(result, 1):
        entry["number"] = number
        if "rounds" in entry:
            own = [rounds[at] for at in entry.pop("rounds") if at in rounds]
            # Handed from one AI to another on the way: a share of the one's plan and one of the other's are never added up.
            shares = [one for one in by_ai(own) if one["rounds"]]
            if len({one["provider"] for one in shares}) > 1:
                entry["shares"] = shares
                own = [one for one in own if one["provider"] == entry.get("by")]
            entry["spent"] = together(own)
    return list(reversed(result))


def _report(payload, sent):
    """What the AI said it changed, with each answer placed next to the note it answers."""
    from .change_report import outcome_label, reason_label
    from .said_again import report_again

    report = payload.get("report") or {}
    notes = [
        {
            **note,
            "outcome_label": outcome_label(note.get("outcome")),
            "kind": (sent.get(note.get("reference_id")) or {}).get("kind"),
            "note": (sent.get(note.get("reference_id")) or {}).get("note", ""),
        }
        for note in report.get("notes", [])
    ]
    # Reports written before reasons were required hold plain lines.
    left = [
        {"what": item, "reason": None, "reason_label": "", "detail": ""}
        if isinstance(item, str)
        else {**item, "reason_label": reason_label(item.get("reason"))}
        for item in report.get("not_done", [])
    ]
    for note in notes:
        note["reason_label"] = reason_label(note.get("reason"))
    return report_again({
        "summary": payload.get("summary") or "",
        "changes": report.get("changes", []),
        "notes": notes,
        "not_done": left,
        "notices": [n for n in report.get("notices", []) if isinstance(n, str)],
        **({"edits": report["edits"]} if isinstance(report.get("edits"), list) else {}),
        **({"viewer": report["viewer"]} if isinstance(report.get("viewer"), str) else {}),
        **{
            k: [r for r in report[k] if isinstance(r, str)]
            for k in ("open", "otherwise", "lacking")
            if isinstance(report.get(k), list)
        },
        **({"music": report["music"]} if isinstance(report.get("music"), dict) else {}),
    })  # fmt: skip


def add_usage(total, usage):
    keys = ("input_tokens", "cached_input_tokens", "output_tokens")
    if not isinstance(usage, dict) or not all(isinstance(usage.get(k), int) for k in keys):
        return total
    return {k: (total or {}).get(k, 0) + usage[k] for k in keys}


def film_usage(database, run_id):
    """Every token the AI used on this film, including attempts that changed nothing."""
    total = None
    for row in database.execute(
        "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type IN ('provider_finished','provider_failed')",
        (run_id,),
    ):
        total = add_usage(total, json.loads(row["payload_json"]).get("usage"))
    return total


def film_seconds(database, run_id):
    """How long the AI worked on this film in all, without the time the Mac slept."""
    rounds = [one for one in of_film(database, run_id, None) if one["ended"]]
    return round(sum(one["seconds"] for one in rounds)) if rounds else None


def _describe(database, run_id, result, styles, effects):
    """What each version changed from the one before it, and which moment a restore went back to."""
    from .history_changes import describe, summary

    ids = sorted({entry["revision_id"] for entry in result})
    payloads = {}
    try:
        for start in range(0, len(ids), 400):
            chunk = ids[start : start + 400]
            for row in database.execute(
                f"SELECT revision_id,payload_json FROM edit_agent_revisions WHERE run_id=? AND revision_id IN ({','.join('?' * len(chunk))})",
                (run_id, *chunk),
            ):
                payloads[row["revision_id"]] = json.loads(row["payload_json"])
    except sqlite3.OperationalError:
        pass  # Without stored pictures the history still lists every step, only without what changed.
    for index, entry in enumerate(result):
        earlier = next((e for e in reversed(result[:index]) if e["revision_id"] == entry["revision_id"]), None)
        if entry["kind"] == "restore" and earlier is not None:
            entry["restored_from"] = earlier["created_at"]
        before, after = (
            (payloads.get(result[index - 1]["revision_id"]) if index else None),
            payloads.get(entry["revision_id"]),
        )
        # What a person did by hand is known by what they did, and not guessed from two versions.
        entry["changes"] = entry.pop("said", None) or (summary(describe(before, after, styles, effects)) if before and after else None)
