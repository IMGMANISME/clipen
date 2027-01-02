"""Bounded, factual activity for the production UI; no inferred completion rates.

Stages report how far the AI has observably got, never a percentage of the
work: an agent revisits steps and has no fixed number of them.
"""

import json

from clipen import places
from clipen.i18n import english, tr

_TOOL_GROUPS = (
    (
        "理解製作需求與影片風格",
        (
            "get_edit_status",
            "list_editing_tools",
            "list_production_skills",
            "read_production_skill",
            "list_program_components",
        ),
    ),
    (
        "尋找與檢視來源素材",
        (
            "list_source_media",
            "survey_source_media",
            "search_media",
            "search_source_dialogue",
            "register_source_range",
            "sample_source",
            "inspect_candidates",
            "inspect_clip",
            "find_other_views",
            "watch_footage",
        ),
    ),
    ("量毛片：畫面、動作、說的話", ("measure_footage",)),
    ("看毛片、想整支片", ("see_footage", "look_closer")),
    ("聽毛片裡說的話", ("listen",)),
    ("寫整支片：鏡頭、字和動畫", ("write_film", "change_film")),
    ("算成品", ("make_film",)),
    ("提出開剪前的問題", ("ask_person",)),
    ("準備本機語音模型", ("prepare_local_speech",)),
    ("準備本機去背模型", ("prepare_local_cutout",)),
    (
        "辨識與對齊來源口語",
        (
            "recognise_speech",
            "transcribe_source_range",
            "align_source_speech",
            "revise_source_speech",
            "list_transcripts",
        ),
    ),
    (
        "安排故事與剪輯",
        (
            "record_story_plan",
            "keep_on_purpose",
            "read_story_plan",
            "plan_episode",
            "replace_sequence",
            "replace_clip_source",
            "change_shots",
            "trim_clip",
            "reorder_clips",
            "split_clip",
            "insert_clip",
            "set_canvas",
            "remove_item",
        ),
    ),
    ("製作後製效果", ("mark", "set_speed", "set_camera", "join_shots", "set_look", "draw", "see")),
    (
        "畫鏡頭之間的動作與畫面",
        ("look_at_footage", "mark_footage", "write_painting", "watch_painting", "place_painting", "repeat_painting"),
    ),
    (
        "製作字幕與畫面設計",
        (
            "get_font",
            "record_effect_plan",
            "read_effect_plan",
            "set_caption_design",
            "replace_subtitles",
            "remove_program_component",
            "add_custom_component",
            "repeat_custom_component",
            "update_custom_component",
            "set_component_look",
            "set_color_grade",
            "match_colour",
            "set_mosaic",
            "set_transition",
            "move_shot",
            "set_shot_speed",
            "set_fade",
            "add_effect",
            "remove_clip_effect",
        ),
    ),
    (
        "尋找與安排配樂、音效",
        (
            "search_music",
            "list_audio_assets",
            "extract_audio",
            "inspect_audio",
            "place_audio",
            "remove_audio",
            "set_source_audio",
        ),
    ),
    ("輸出樣片預覽", ("render_preview",)),
    (
        "檢查畫面、字幕與聲音",
        (
            "inspect_preview",
            "inspect_cut",
            "review_cut",
            "validate_sequence",
            "inspect_mix",
            "inspect_pacing",
            "inspect_graphics",
            "compare_colours",
            "read_captions",
        ),
    ),
    ("請沒參與剪的 AI 看成片", ("show_to_fresh_viewer",)),
    ("等待或處理本機工作結果", ("read_evidence_job", "retry_evidence_job", "cancel_evidence_job")),
    ("整理交付檔案", ("export_edit", "finish_edit", "hand_over")),
)
_TOOL_LABELS = {tool: label for label, tools in _TOOL_GROUPS for tool in tools}
_EVENT_LABELS = {
    "run_created": "製作工作已建立",
    "run_started": "AI 已開始製作",
    "refinement_requested": "收到你的修改要求",
    "run_resumed": "接續上次的草稿",
    "provider_switched": "換另一個 AI 接手",
    "revision_created": "草稿已儲存",
    "production_preview": "已提交預覽合成",
    # Reviewing a preview and its mix are the same step to the viewer as the review tools.
    "production_review": "檢查畫面、字幕與聲音",
    "mix_review": "檢查畫面、字幕與聲音",
    "run_finished": "樣片製作已完成，等待你觀看",
    "provider_failed": "AI 這次沒有完成製作",
    "run_cancelled": "製作已停止",
    "run_interrupted": "製作已中斷",
    "budget_exhausted": "本次工作已達操作上限",
    "footage_screened": "素材看完了，開始剪輯",
    "sample_turn_started": "製作樣片",
    "waiting_for_person": "等你回覆",
    "sample_approved": "收到你的回覆，繼續做完整支",
    "sample_change_requested": "收到你的回覆，重新做樣片",
    "person_answered": "收到你的回答",
    "effect_plan_recorded": "畫面效果計畫完成",
    "design_turns_started": "多個 AI 同時製作畫面效果",
    "design_turns_finished": "畫面效果製作完成",
    "turn_restarted": "與剪輯工具的連線中斷，已自動接續",
}
# A failed attempt is described by why it stopped, not as a generic error.
_FAILURE_LABELS = {
    "delivery_blocked": "AI 做完草稿，但還有項目沒通過檢查",
    "provider_stopped_early": "AI 先停下來了，請看 AI 的說明",
    "provider_usage_limit": "AI 額度不足，暫停製作",
    "provider_timed_out": "AI 很久沒有進度，暫停製作",
    "only_outside_the_scope": "AI 改到指定範圍外，沒有收；影片沒變",
}
# What each label says in English; the Chinese label stays the key that stages are read from.
_ENGLISH = {
    "理解製作需求與影片風格": "Reading the brief and the style",
    "尋找與檢視來源素材": "Finding and viewing footage",
    "準備本機語音模型": "Preparing the local speech model",
    "量毛片：畫面、動作、說的話": "Measuring the footage: picture, movement, speech",
    "看毛片、想整支片": "Looking at the footage and planning the film",
    "看要改的地方": "Looking at what is to change",
    "改片": "Changing the film",
    "AI 改到指定範圍外，沒有收；影片沒變": "The AI changed more than the chosen part; it was not taken in and the film is as it was",
    "檢查改過的地方": "Checking what was changed",
    "聽毛片裡說的話": "Listening to what is said in the footage",
    "寫整支片：鏡頭、字和動畫": "Writing the whole film: shots, words, animation",
    "算成品": "Making the finished film",
    "辨識與對齊來源口語": "Recognising and aligning speech",
    "安排故事與剪輯": "Shaping the story and the cut",
    "畫鏡頭之間的動作與畫面": "Painting how the shots move into one another",
    "製作字幕與畫面設計": "Making captions and graphics",
    "尋找與安排配樂、音效": "Finding and placing music and effects",
    "輸出樣片預覽": "Rendering a preview",
    "檢查畫面、字幕與聲音": "Checking picture, captions and sound",
    "請沒參與剪的 AI 看成片": "Showing the film to an AI that did not edit it",
    "等待或處理本機工作結果": "Waiting on local work",
    "素材看完了，開始剪輯": "Footage reviewed; now cutting",
    "製作樣片": "Making the sample",
    "等你回覆": "Waiting for you",
    "收到你的回覆，繼續做完整支": "Got your yes; making the whole film",
    "收到你的回覆，重新做樣片": "Got your changes; making the sample again",
    "收到你的回答": "Got your answer",
    "提出開剪前的問題": "Asking a question before cutting",
    "畫面效果計畫完成": "Effects planned",
    "多個 AI 同時製作畫面效果": "Several AIs making the effects at once",
    "畫面效果製作完成": "Effects made",
    "與剪輯工具的連線中斷，已自動接續": "Lost the editing tools for a moment; carried on automatically",
    "整理交付檔案": "Preparing the delivery",
    "設計畫面效果中": "Designing the effects",
    "AI 正在操作剪輯工具": "The AI is using the editing tools",
    "製作工作已建立": "Production created",
    "AI 已開始製作": "The AI started",
    "收到你的修改要求": "Got your change request",
    "接續上次的草稿": "Continuing the last draft",
    "換另一個 AI 接手": "Another AI took over",
    "草稿已儲存": "Draft saved",
    "已提交預覽合成": "Preview render submitted",
    "樣片製作已完成，等待你觀看": "The film is ready for you to watch",
    "AI 這次沒有完成製作": "The AI did not finish this time",
    "製作已停止": "Production stopped",
    "製作已中斷": "Production interrupted",
    "本次工作已達操作上限": "This job reached its operation limit",
    "AI 做完草稿，但還有項目沒通過檢查": "The AI made a draft, but some checks have not passed",
    "AI 先停下來了，請看 AI 的說明": "The AI stopped early; read what it says",
    "AI 額度不足，暫停製作": "Out of AI usage; paused",
    "AI 很久沒有進度，暫停製作": "No progress from the AI for a long time; paused",
}
# The furthest stage reached moves only forward and says where a film stopped; what the AI is at now is told apart from
# it, since one AI goes back and forth between them. Checking the cut before any preview is part of editing; reviewing
# only counts once a film was rendered.
STAGES = ("understand", "sources", "music", "edit", "graphics", "render", "review")
# These only read or check what is there: whoever calls them is still at the work before them.
_IN_PASSING = frozenset(
    {
        "get_edit_status",
        "list_editing_tools",
        "list_production_skills",
        "read_production_skill",
        "read_story_plan",
        "read_effect_plan",
        "inspect_sequence",
        "list_audio_assets",
        "list_transcripts",
        "list_program_components",
        "validate_sequence",
        "read_mutation_receipt",
        "get_edit_history",
        # It looks over what was written and may ask for more; once it is taken, Clipen's own work is what is told.
        "hand_over",
    }
)
_STAGE_OF_LABEL = {
    "理解製作需求與影片風格": "understand",
    "尋找與檢視來源素材": "sources",
    "準備本機語音模型": "sources",
    "量毛片：畫面、動作、說的話": "sources",
    "看毛片、想整支片": "sources",
    "聽毛片裡說的話": "sources",
    "寫整支片：鏡頭、字和動畫": "graphics",
    "算成品": "render",
    "看要改的地方": "sources",
    "改片": "graphics",
    "檢查改過的地方": "review",
    "辨識與對齊來源口語": "sources",
    "安排故事與剪輯": "edit",
    "畫鏡頭之間的動作與畫面": "graphics",
    "製作字幕與畫面設計": "graphics",
    "尋找與安排配樂、音效": "music",
    "輸出樣片預覽": "render",
    "已提交預覽合成": "render",
    "檢查畫面、字幕與聲音": "review",
    "請沒參與剪的 AI 看成片": "review",
    "素材看完了，開始剪輯": "edit",
    "製作樣片": "edit",
    "收到你的回覆，繼續做完整支": "edit",
    "收到你的回覆，重新做樣片": "edit",
    "畫面效果計畫完成": "graphics",
    "多個 AI 同時製作畫面效果": "graphics",
    "畫面效果製作完成": "graphics",
    "設計畫面效果中": "graphics",
    "整理交付檔案": "review",
}
# A film that one AI makes in one conversation (one_film.py) has other steps: the AI looks at the footage, writes the
# film, and the film is made from what it wrote.
ONE_FILM_STAGES = ("measure", "cut", "make")
_ONE_FILM = {"measure_footage": 0, "see_footage": 0, "listen": 0, "make_film": 2}
# A change of a film that is there has steps of its own: nothing is cut anew.
CHANGE_STAGES = ("look", "change", "check", "make")
_LOOKING, _CHANGING, _CHECKING = "看要改的地方", "改片", "檢查改過的地方"
_CHANGES = {"change_film": _CHANGING, "write_film": _CHANGING}
_LOOKS = {"look_closer", "see_footage", "listen", "measure_footage"}
# While the designer AIs work, every step of theirs is this one stage to the viewer.
_DESIGNING = "設計畫面效果中"
# So is making the sample, whose few captions and effects are not yet the film's.
_SAMPLING = "製作樣片"


def _change_label(tool, called):
    """What a call is in a change: looking at the footage before anything was changed is another thing than after."""
    if tool in _LOOKS:
        return _CHECKING if any(one in _CHANGES for one in called) else _LOOKING
    return _CHANGES.get(tool)


def _change_stages(tools, finished):
    # Handing over is no step of its own: what it finds is mended, and the film is changed on.
    tools = [tool for tool in tools if tool != "hand_over"]
    steps = [3 if tool == "make_film" else {_LOOKING: 0, _CHANGING: 1, _CHECKING: 2}.get(_change_label(tool, tools[:n]), 2) for n, tool in enumerate(tools)]
    last = len(CHANGE_STAGES)
    # Before its first call it is looking: the film is before it from the start.
    return {"stages": CHANGE_STAGES, "reached": last if finished else max(steps, default=0), "now": last if finished else steps[-1] if steps else 0}


def _one_film_stages(tools, finished):
    steps = [_ONE_FILM.get(tool, 1) for tool in tools]
    last = len(ONE_FILM_STAGES)
    return {"stages": ONE_FILM_STAGES, "reached": last if finished else max(steps, default=-1), "now": last if finished else steps[-1] if steps else -1}


def _stages(labels, finished):
    furthest, rendered, now = -1, False, -1
    for label in labels:
        stage = _STAGE_OF_LABEL.get(label)
        if stage is None:
            continue
        if stage == "render":
            rendered = True
        if stage == "review" and not rendered:
            stage = "edit"
        now = STAGES.index(stage)
        furthest = max(furthest, now)
    if finished:
        furthest = now = len(STAGES)
    return {"stages": STAGES, "reached": furthest, "now": now}


# Each request (a new film, a revision, a resume) starts a fresh activity list.
_STARTS = (
    "run_created",
    "refinement_requested",
    "run_resumed",
    "sample_approved",
    "sample_change_requested",
    "person_answered",
)
# Enough for the page to draw what was done since the start, and one line of it to be the latest.
_SHOWN = 40
# A search for songs goes on beside the AI's other work (music_ahead.py).
_MUSIC = ("music_search_started", "music_search_ended")
_ENDS = ("run_finished", "provider_failed", "run_cancelled", "run_interrupted", "budget_exhausted", "run_started")


def _duration(seconds):
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return tr(f"{minutes} 分鐘", f"{minutes} min")
    return tr(f"{minutes // 60} 小時 {minutes % 60} 分鐘", f"{minutes // 60} h {minutes % 60} min")


def _provider_name(provider_id):
    from clipen.provider_registry import get_provider

    try:
        return get_provider(provider_id).display_name
    except (KeyError, ValueError, TypeError):
        return "AI"


def _latest_start(database, run_id, kinds):
    return database.execute(
        f"SELECT COALESCE(MAX(sequence),0) FROM edit_agent_events WHERE run_id=? AND event_type IN ({','.join('?' for _ in kinds)})",
        (run_id, *kinds),
    ).fetchone()[0]


def _worked(rows, boundary):
    """Seconds from each start of the AI on this request to its stop, before the latest one."""
    from .round_cost import _seconds

    total, began, slept = 0.0, None, 0
    for row in rows:
        kind = row["event_type"]
        if row["sequence"] >= boundary:
            break
        if kind == "run_started":
            began, slept = row["created_at"], 0
        elif kind in ("machine_slept", "footage_waited"):
            slept += json.loads(row["payload_json"]).get("seconds", 0)
        elif began is not None and kind in {
            "waiting_for_person",
            "provider_failed",
            "run_interrupted",
            "run_cancelled",
            "budget_exhausted",
        }:
            total += max(0.0, _seconds(began, row["created_at"]) - slept)
            began = None
    return round(total)


def _before_sample(database, run_id):
    """Whether this is a new film whose sample the person has not said yes to yet."""
    row = database.execute(
        "SELECT json_extract(intent_json,'$.review_sample'),json_extract(intent_json,'$.latest_revision_request') "
        "FROM production_sessions WHERE run_id=?",
        (run_id,),
    ).fetchone()
    if row is None or not row[0] or row[1] is not None:
        return False
    return (
        database.execute(
            "SELECT 1 FROM edit_agent_events WHERE run_id=? AND event_type='sample_approved' LIMIT 1", (run_id,)
        ).fetchone()
        is None
    )


def _unguarded(database, run_id):
    from clipen.providers import footage_guard

    row = database.execute("SELECT provider FROM edit_agent_runs WHERE run_id=?", (run_id,)).fetchone()
    return bool(row) and footage_guard.holds(row[0]) is False


def production_activity(database, run_id):
    boundary = _latest_start(database, run_id, _STARTS)
    # Resuming continues the same request, so its stages carry on from before.
    request_boundary = _latest_start(database, run_id, ("run_created", "refinement_requested"))
    kinds = ("tool_called", "provider_finished", "machine_slept", *_MUSIC, *_EVENT_LABELS)
    placeholders = ",".join("?" for _ in kinds)
    rows = database.execute(
        f"SELECT sequence,event_type,payload_json,created_at FROM edit_agent_events "
        f"WHERE run_id=? AND sequence>=? AND event_type IN ({placeholders}) ORDER BY sequence",
        (run_id, request_boundary, *kinds),
    ).fetchall()
    activity, message, error_reason, request, labels, finished, slept = [], None, None, None, [], False, 0
    designing = sampling = looking = False
    one_film, called = _latest_start(database, run_id, ("one_film",)) > 0, []
    started_at = next((row["created_at"] for row in rows if row["sequence"] >= boundary), None)
    for row in rows:
        payload = json.loads(row["payload_json"])
        kind = row["event_type"]
        finished = finished or kind == "run_finished"
        if kind in {"provider_finished", "provider_failed"} and row["sequence"] >= boundary:
            message = payload.get("message") or message
        if kind == "provider_failed" and row["sequence"] >= boundary:
            error_reason = payload.get("error_reason") or error_reason
        if kind in _MUSIC:
            looking = kind == _MUSIC[0]
        if kind == "provider_finished" or kind in _MUSIC:
            continue
        if kind in _ENDS:
            looking = False
        if kind == "refinement_requested":
            request = payload.get("instruction")
        tool = payload.get("tool", "") if kind == "tool_called" else None
        if tool:
            called.append(tool)
        if kind == "design_turns_started":
            designing = True
        elif kind in {"design_turns_finished", "run_finished", "provider_failed", "run_cancelled"}:
            designing = False
        if kind == "sample_turn_started":
            sampling = True
        elif kind in {"waiting_for_person", "sample_approved", "run_cancelled"}:
            sampling = False
        if sampling and kind in {"tool_called", "revision_created", "production_preview", "production_review"}:
            label = _SAMPLING
        elif designing and kind in {"tool_called", "revision_created"}:
            label = _DESIGNING
        elif (kind == "revision_created" or one_film and kind == "production_preview") and labels:
            # Saving is part of the step that made the change; it is not a step of its own.
            label = labels[-1]
        elif kind == "tool_called" and tool == "run_together":
            # Only a wrapper: the tools it runs are recorded one by one.
            continue
        elif kind == "tool_called" and tool in _IN_PASSING and any(label in _STAGE_OF_LABEL for label in labels):
            label = labels[-1]
        elif kind == "tool_called":
            label = (one_film and request and _change_label(tool, called[:-1])) or _TOOL_LABELS.get(tool, "AI 正在操作剪輯工具")
        elif kind == "provider_failed":
            label = _FAILURE_LABELS.get(payload.get("error_code"), _EVENT_LABELS[kind])
        elif kind == "machine_slept":
            if row["sequence"] >= boundary:
                slept += payload.get("seconds", 0)
            slept_for = _duration(payload.get("seconds", 0))
            label = (
                tr(f"電腦睡眠約 {slept_for}，製作暫停", f"The computer slept for about {slept_for}; paused")
                if places.WINDOWS
                else tr(f"Mac 睡眠約 {slept_for}，製作暫停", f"The Mac slept for about {slept_for}; paused")
            )
        elif kind == "provider_switched":
            label = tr(
                f"改由 {_provider_name(payload.get('to'))} 接手修改",
                f"{_provider_name(payload.get('to'))} took over the revision",
            )
        else:
            label = _EVENT_LABELS[kind]
        labels.append(label)
        if row["sequence"] < boundary:
            continue
        # Many tool calls in a row are one step to the viewer; keep its latest time.
        if activity and activity[-1]["label"] == label:
            activity[-1].update(sequence=row["sequence"], created_at=row["created_at"], count=activity[-1]["count"] + 1)
            continue
        activity.append(
            {
                "sequence": row["sequence"],
                "kind": kind,
                "label": label,
                "stage": _STAGE_OF_LABEL.get(label),
                "tool": tool,
                # When it began; created_at follows its latest call.
                "since": row["created_at"],
                "created_at": row["created_at"],
                "count": 1,
            }
        )
    activity = activity[-_SHOWN:]
    if english():
        activity = [{**entry, "label": _ENGLISH.get(entry["label"], entry["label"])} for entry in activity]
    return {
        "activity": activity,
        "updated_at": activity[-1]["created_at"] if activity else None,
        "ai_message": message,
        "error_reason": error_reason,
        "request": request,
        "started_at": started_at,
        "slept_seconds": slept,
        # The AI's work on this request before its latest start; waiting for the person is not work.
        "worked_seconds_before": _worked(rows, boundary),
        "before_sample": _before_sample(database, run_id),
        # Whether the system does not keep this AI's program from the footage though it should (providers/footage_guard.py).
        "unguarded": _unguarded(database, run_id),
        # Songs are looked for beside whatever else the AI does.
        "music_search": looking,
        **((_change_stages if request else _one_film_stages)(called, finished) if one_film else _stages(labels, finished)),
    }
