"""Revision-bound render/review tools; no model-visible filesystem handles."""

import hashlib
import json
import math
import os
import secrets
import threading
import time
from pathlib import Path

from clipen.finishing.audio import run_process
from clipen.finishing.renderer import verify_output
from clipen.media import MediaPreviewRepository
from clipen.power import awake
from clipen.projects import ProjectError
from clipen.projects.storage import utc_now
from clipen.rendering import FfmpegPreviewRenderer, PreviewRenderRepository
from clipen.rendering.hardware import encoder as hardware_encoder
from clipen.rendering.stage import current_stage, set_stage, stage_path

from .agent_models import ToolResult


def _event(tools, kind, payload):
    with tools.repository.projects.connect(tools.project_id) as db:
        tools.repository._append_event(db, tools.run_id, kind, payload, utc_now())


def render_recipe_id():
    """Cache executable rendering code as well as the immutable edit payload."""
    from clipen.rendering import (
        custom_components,
        custom_render,
        production_effects,
        program_components,
        program_subtitles,
        renderer,
        titles,
    )

    from . import production_media, program_audio

    digest = hashlib.sha256()
    for module in (
        renderer,
        titles,
        program_components,
        # The graphics the AI designs are drawn by these; a fix to how they draw must reach films already rendered.
        custom_components,
        custom_render,
        program_subtitles,
        production_effects,
        program_audio,
        production_media,
    ):
        digest.update(Path(module.__file__).read_bytes())
    return digest.hexdigest()


def check_renderable(tools):
    """Stop before rendering a version that has something to fix, in words fitting who asked."""
    issues = tools._production_validate_sequence({}).payload["render_issues"]
    if issues:
        if not getattr(tools, "_user_edit", False):
            raise ProjectError("agent_sequence_invalid", "請先使用 validate_sequence 修正時間軸。", status_code=422)
        # The person never sees validate_sequence; say what they can do about it.
        audio = {"finishing_library_offline", "finishing_asset_missing", "agent_audio_missing", "media_changed"}
        if any(issue.get("code") in audio for issue in issues):
            raise ProjectError(
                "sequence_audio_missing",
                "這一版用到的配樂或音效找不到了，請重新選一首配樂再更新預覽。",
                status_code=422,
            )
        raise ProjectError(
            "sequence_invalid", "這一版有地方需要修正才能更新預覽，請交給 AI 修改，或回到上一個版本。", status_code=422
        )


def first_cut_preview(repository, project_id, run_id):
    """Render the first cut as soon as it is done, so the person can watch it while the AI goes on
    to design effects. Clipen's own render: it does not use the AI's previews, and a cut that is
    not ready to render is simply left to the AI's later previews."""
    from .agent_tools import EditAgentTools

    tools = EditAgentTools(repository, project_id, run_id)
    tools._first_cut = True
    try:
        return render_preview(tools)
    except ProjectError:
        return None


def person_size(tools, timeline):
    """The size a film the person watches is rendered at: as sharp as an export of the footage, with the
    graphics drawn at that size. None keeps the edit's own size, as the AI's working previews do, for speed."""
    if not getattr(tools, "_user_edit", False):
        return None
    from .aspect import aspect_of, canvas
    from .film_export import _footage_short_side

    aspect = aspect_of(timeline.width, timeline.height)
    footage = _footage_short_side(tools.repository, tools.project_id, timeline)
    if aspect is None or (footage and footage < 1080) or min(timeline.width, timeline.height) >= 1080:
        return None
    return list(canvas(aspect, 1080))


def render_preview(tools):
    revision = tools.repository.current_revision(tools.project_id, tools.run_id)
    first_cut = getattr(tools, "_first_cut", False)
    size = person_size(tools, revision.timeline)
    recipe_id = render_recipe_id()
    check_renderable(tools)
    store = PreviewRenderRepository(tools.repository.projects)
    # The exact revision is the cache key. Polling/reviewing never rerenders it.
    with tools.repository.projects.connect(tools.project_id) as db:
        prior = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview' ORDER BY sequence DESC",
            (tools.run_id,),
        ).fetchall()
    for row in prior:
        entry = json.loads(row["payload_json"])
        if (
            entry["revision_id"] == revision.revision_id
            and entry.get("recipe_id") == recipe_id
            and entry.get("size") == size
        ):
            saved = store.get(tools.project_id, entry["render_id"])
            if saved["state"] in {"queued", "running", "succeeded"}:
                # Back on a version rendered before (after an undo or going back in History): its film is
                # the latest one again, so the review page plays it.
                _event(
                    tools,
                    "production_preview",
                    {"render_id": saved["render_id"], "revision_id": revision.revision_id, "recipe_id": recipe_id},
                )
                return ToolResult({"render": saved, "revision_id": revision.revision_id, "reused": True})
            if saved.get("error_code") == "ffmpeg_render_failed" and not getattr(tools, "_user_edit", False):
                # FFmpeg rejecting the same edit through the same renderer does so every time; another try
                # only spends the person's time and preview budget. Local trouble (a busy disk) may retry.
                raise ProjectError(
                    "preview_failed_before",
                    "這個版本上次輸出時 FFmpeg 失敗，原樣重試會再失敗。"
                    "請修改剪輯（例如換掉或簡化失敗位置附近鏡頭的效果）產生新版本後再輸出，或在回報中說明。",
                    status_code=409,
                )
    current = store.current(tools.project_id)
    if current and current["state"] in {"queued", "running", "cancelling"}:
        if first_cut:
            raise ProjectError("preview_busy", "另一支預覽正在輸出。", status_code=409)
        mine = current["render_id"] in {json.loads(r["payload_json"])["render_id"] for r in prior}
        raise ProjectError(
            "preview_busy",
            f"目前有預覽正在合成（{current['render_id']}，進度 {round(current.get('progress', 0) * 100)}%）。"
            + (
                "這是本次製作的輸出：用 inspect_preview 等它完成，或用 cancel_preview 取消後再輸出。"
                if mine
                else "這是使用者或其他工作的輸出，請稍後再試。"
            ),
            status_code=409,
        )
    with tools.repository.projects.connect(tools.project_id) as db:
        db.execute("BEGIN IMMEDIATE")
        run = tools.repository._read_run(db, tools.run_id)
        counted = not getattr(tools, "_user_edit", False) and not first_cut
        if counted and run.preview_renders >= run.max_preview_renders:
            raise ProjectError(
                "preview_budget_exhausted",
                "已達本次預覽上限，請使用已完成的版本或回報尚未完成的檢視。",
                status_code=409,
            )
        if counted:
            db.execute("UPDATE edit_agent_runs SET preview_renders=preview_renders+1 WHERE run_id=?", (tools.run_id,))
        db.commit()
    request_id = (
        ("user-preview-" + secrets.token_hex(16))
        if getattr(tools, "_user_edit", False)
        else "first-cut-preview-" + tools.run_id + "-" + revision.revision_id
        if first_cut
        else "agent-preview-" + tools.run_id + "-" + revision.revision_id + "-" + str(run.preview_renders + 1)
    )
    render = store.create(tools.project_id, request_id, revision.revision_id)
    _event(
        tools,
        "production_preview",
        {"render_id": render["render_id"], "revision_id": revision.revision_id, "recipe_id": recipe_id}
        | ({"first_cut": True} if first_cut else {})
        | ({"size": size} if size else {}),
    )
    cancel = threading.Event()
    if not hasattr(tools, "_preview_jobs"):
        tools._preview_jobs = {}
    renderer = getattr(tools, "preview_renderer", None) or FfmpegPreviewRenderer(
        MediaPreviewRepository(tools.repository.projects), hardware_acceleration=hardware_encoder() is not None
    )

    def worker():
        staging = final = None

        def check():
            state = tools.repository.get(tools.project_id, tools.run_id).state
            if (
                state not in {"queued", "running"} and not getattr(tools, "_user_edit", False)
            ) or tools._cancel_event().is_set():
                cancel.set()
            if store.get(tools.project_id, render["render_id"])["state"] == "cancelling":
                cancel.set()

        stage_file = None
        said = [None]

        def say(stage):
            # The step under way goes to a small file beside the film, for the status to show.
            if stage != said[0] and stage_file is not None:
                said[0] = stage
                try:
                    stage_file.write_text(stage or "", encoding="utf-8")
                except OSError:
                    pass

        def progress(value):
            check()
            store.update_progress(tools.project_id, render["render_id"], value)
            # FFmpeg's progress can arrive on a reader thread that does not know the step; keep the last one.
            if current_stage() is not None:
                say(current_stage())

        # Some steps run for minutes between progress reports, so a cancel or the end of the run
        # is also picked up here rather than only when the renderer next reports.
        finished = threading.Event()

        def watch():
            while not finished.wait(1) and not cancel.is_set():
                try:
                    check()
                except Exception:
                    pass

        watcher = threading.Thread(target=watch, name="clipen-agent-preview-watch", daemon=True)
        watcher.start()
        try:
            staging = store.output_path(tools.project_id, render["render_id"], staging=True)
            final = store.output_path(tools.project_id, render["render_id"])
            stage_file = stage_path(final)
            set_stage(None)
            store.mark_running(tools.project_id, render["render_id"])
            film = revision.timeline
            if size:
                from dataclasses import replace

                from clipen.rendering.custom_components import designed_at

                film = replace(film, width=size[0], height=size[1])
                # Graphics keep the layout they were designed and checked at, drawn sharp at this size.
                with designed_at(revision.timeline.width, revision.timeline.height):
                    renderer.render(tools.project_id, film, staging, cancel, progress)
            else:
                renderer.render(tools.project_id, film, staging, cancel, progress)
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消預覽。", status_code=409)
            set_stage("檢查做好的影片")
            say("檢查做好的影片")
            verify_output(staging, film, cancel)
            os.replace(staging, final)
            final.chmod(0o600)
            for suffix in (".music.wav", ".camera.wav", ".mix.wav", ".mix.json"):
                stem = staging.with_suffix(suffix)
                if stem.is_file():
                    os.replace(stem, final.with_suffix(suffix))
                    final.with_suffix(suffix).chmod(0o600)
            store.complete(tools.project_id, render["render_id"], "previews/" + final.name, final.stat().st_size)
        except Exception as error:
            _event(
                tools,
                "production_preview_failed",
                {
                    "render_id": render["render_id"],
                    "revision_id": revision.revision_id,
                    "error_code": getattr(error, "code", "agent_render_failed"),
                    "error_type": type(error).__name__,
                    "message": getattr(error, "message", "Local render failed"),
                },
            )
            if final is not None:
                final.unlink(missing_ok=True)
                for suffix in (".music.wav", ".camera.wav", ".mix.wav", ".mix.json"):
                    final.with_suffix(suffix).unlink(missing_ok=True)
            store.finish_unsuccessful(
                tools.project_id,
                render["render_id"],
                "cancelled" if cancel.is_set() else "failed",
                error_code=getattr(error, "code", "agent_render_failed"),
            )
        finally:
            finished.set()
            set_stage(None)
            if stage_file is not None:
                stage_file.unlink(missing_ok=True)
            if staging is not None:
                staging.unlink(missing_ok=True)
            if staging is not None:
                for suffix in (".music.wav", ".camera.wav", ".mix.wav", ".mix.json"):
                    staging.with_suffix(suffix).unlink(missing_ok=True)

    thread = threading.Thread(target=awake(worker), name="clipen-agent-preview", daemon=True)
    tools._preview_jobs[render["render_id"]] = (cancel, thread)
    thread.start()
    return ToolResult(
        {
            "render": render,
            "revision_id": revision.revision_id,
            "reused": False,
            "next": "inspect_preview waits for this render to finish; do not call render_preview to poll",
        }
    )


# How long inspect_preview waits for a running render before reporting it unfinished.
PREVIEW_WAIT_SECONDS = 240


def frame_seek_seconds(offset, fps):
    """Seek time that makes FFmpeg decode the frame on screen at offset, the last frame included.

    FFmpeg starts at the first frame whose timestamp is not before the seek time, so seeking half a
    frame early lands on that frame even when its exact timestamp rounds either way.
    """
    return max(0.0, (math.floor(offset * fps + 1e-6) - 0.5) / fps)


def wait_for_render(tools, store, render_id):
    """The render once it has finished, or as it stands after PREVIEW_WAIT_SECONDS.

    Tools that read a render wait here rather than have the AI ask again and again: every extra call
    re-reads its whole context. A 90 s film renders in a few minutes; tool calls may block for ten."""
    deadline = time.monotonic() + PREVIEW_WAIT_SECONDS
    while True:
        render = store.get(tools.project_id, render_id)
        if render["state"] not in {"queued", "running", "cancelling"} or time.monotonic() >= deadline:
            return render
        tools._cancel_event().wait(min(0.2, max(0, deadline - time.monotonic())))


def inspect_preview(tools, args):
    store = PreviewRenderRepository(tools.repository.projects)
    with tools.repository.projects.connect(tools.project_id) as db:
        entries = [
            json.loads(r["payload_json"])
            for r in db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview'",
                (tools.run_id,),
            )
        ]
    entry = next((e for e in entries if e["render_id"] == args["render_id"]), None)
    if entry is None:
        raise ProjectError("preview_not_found", "預覽不屬於這次剪輯。", status_code=404)
    render = wait_for_render(tools, store, args["render_id"])
    current = tools.repository.current_revision(tools.project_id, tools.run_id)
    payload = {
        "render": render,
        "revision_id": entry["revision_id"],
        "recipe_id": entry.get("recipe_id"),
        "stale": entry["revision_id"] != current.revision_id or entry.get("recipe_id") != render_recipe_id(),
        "coverage": "selected instants only; audio not listened to",
    }
    if render["state"] in {"queued", "running", "cancelling"}:
        return ToolResult(
            {**payload, "next": "still rendering after 4 minutes; call inspect_preview once more to keep waiting"}
        )
    if render["state"] != "succeeded":
        return ToolResult(payload)
    path = store.output_path(tools.project_id, args["render_id"], prepare=False)
    if path.is_symlink() or not path.is_file() or path.stat().st_size != render["size_bytes"]:
        raise ProjectError("preview_missing", "預覽檔案已遺失或變更。", status_code=409)
    with tools.repository.projects.connect(tools.project_id) as db:
        row = db.execute(
            "SELECT payload_json FROM edit_agent_revisions WHERE revision_id=? AND run_id=?",
            (entry["revision_id"], tools.run_id),
        ).fetchone()
    timeline = json.loads(row["payload_json"])
    seconds = timeline["duration_frames"] * timeline["frame_rate"]["den"] / timeline["frame_rate"]["num"]
    fps = timeline["frame_rate"]["num"] / timeline["frame_rate"]["den"]
    if "coverage_page" in args:
        if payload["stale"]:
            return ToolResult({**payload, "next": "render_preview the current revision before reviewing coverage"})
        return _coverage_page(tools, args, entry, path, fps)
    offsets = list(args.get("offsets_seconds") or ())
    if any(t >= seconds for t in offsets):
        raise ProjectError("agent_input_invalid", "檢視時間超出預覽範圍。", status_code=422)
    images = [_extract(tools, args["render_id"], path, offset, fps) for offset in offsets]
    _record_review(tools, args["render_id"], entry, offsets)
    from .production_media import optional_scene

    # Read on the film's own frame: a reframed shot shows only part of its source.
    scenes = [optional_scene(image).get("scene") for image in images]
    return ToolResult({**payload, "sample_offsets_seconds": offsets, "scenes": scenes}, tuple(images))


def _extract(tools, render_id, path, offset, fps, width=640):
    image = tools._workdir("reviews") / (render_id + "-" + secrets.token_hex(6) + ".png")
    run_process(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-ss",
            str(frame_seek_seconds(offset, fps)),
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:-2",
            "-threads",
            "1",
            str(image),
        ],
        tools._cancel_event(),
        timeout=30,
    )
    if not image.is_file():
        raise ProjectError("preview_frame_missing", "指定時間沒有可解碼畫面。", status_code=409)
    return image


def _record_review(tools, render_id, entry, offsets):
    if offsets:
        _event(
            tools,
            "production_review",
            {
                "render_id": render_id,
                "revision_id": entry["revision_id"],
                "recipe_id": entry.get("recipe_id"),
                "offsets_seconds": list(offsets),
            },
        )


COVERAGE_PAGE = 24


def coverage_list(tools):
    """Every still the delivery check needs from the current revision, in film order.

    Shots and texts accepted in an earlier review and unchanged since are left out.
    """
    from .editorial_review import carried_reviews, coverage_targets, text_targets

    revision = tools.repository.current_revision(tools.project_id, tools.run_id)
    carried_shots, carried_texts = carried_reviews(tools, revision, render_recipe_id())
    wanted = [
        (offset, item, mark)
        for item, offsets in coverage_targets(revision.timeline).items()
        if item not in carried_shots
        for offset, mark in zip(offsets, ("start", "middle", "end"))
    ]
    wanted += [
        (offset, item, "text") for item, offset in text_targets(revision.timeline).items() if item not in carried_texts
    ]
    return sorted(wanted)


def _coverage_page(tools, args, entry, path, fps):
    """One contact sheet of the rendered film: a page of the stills finish_edit requires."""
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image, ImageDraw, ImageFont

    wanted = coverage_list(tools)
    start = args["coverage_page"] * COVERAGE_PAGE
    page = wanted[start : start + COVERAGE_PAGE]
    pages = math.ceil(len(wanted) / COVERAGE_PAGE)
    if not page:
        return ToolResult({"coverage_page": args["coverage_page"], "pages": pages, "stills": [], "next_page": None})
    with ThreadPoolExecutor(4) as pool:
        frames = list(pool.map(lambda w: _extract(tools, args["render_id"], path, w[0], fps, 360), page))
    tiles = []
    for frame in frames:
        with Image.open(frame) as image:
            tiles.append(image.convert("RGB"))
    portrait = tiles[0].height > tiles[0].width
    columns, width = (6, 200) if portrait else (4, 300)
    tiles = [t.resize((width, round(t.height * width / t.width))) for t in tiles]
    height, label = max(t.height for t in tiles), 18
    rows = math.ceil(len(tiles) / columns)
    sheet = Image.new("RGB", (columns * (width + 4), rows * (height + label + 4)), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=13)
    for n, (tile, (offset, item, mark)) in enumerate(zip(tiles, page)):
        x, y = (n % columns) * (width + 4), (n // columns) * (height + label + 4)
        draw.text((x + 2, y + 2), f"{n + 1}  {offset:.2f}s  {mark}", fill="black", font=font)
        sheet.paste(tile, (x, y + label))
    image = tools._workdir("reviews") / (args["render_id"] + "-coverage-" + secrets.token_hex(6) + ".jpg")
    sheet.save(image, quality=88)
    _record_review(tools, args["render_id"], entry, [w[0] for w in page])
    following = args["coverage_page"] + 1
    return ToolResult(
        {
            "render_id": args["render_id"],
            "revision_id": entry["revision_id"],
            "coverage_page": args["coverage_page"],
            "pages": pages,
            "next_page": following if following < pages else None,
            "stills": [
                {"tile": n + 1, "timeline_seconds": round(offset, 3), "item_id": item, "sample": mark}
                for n, (offset, item, mark) in enumerate(page)
            ],
            "how_to_read": "One sheet, read left to right, top to bottom; each tile is labelled with its number, "
            "film time and which sample it is (a shot's start, middle or end, or a text's midpoint). "
            "Check that each shot shows what the plan says and that every text is legible and correct.",
            "coverage": "selected instants only; audio not listened to",
        },
        (image,),
    )


def finish_review_status(tools):
    from .editorial_review import coverage_targets, text_targets

    revision = tools.repository.current_revision(tools.project_id, tools.run_id)
    with tools.repository.projects.connect(tools.project_id) as db:
        entries = [
            json.loads(r["payload_json"])
            for r in db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_review'",
                (tools.run_id,),
            )
        ]
        reports = [
            json.loads(r["payload_json"])
            for r in db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='editorial_review' ORDER BY sequence",
                (tools.run_id,),
            )
        ]
    store = PreviewRenderRepository(tools.repository.projects)
    offsets = []
    recipe_id = render_recipe_id()
    for entry in entries:
        if entry["revision_id"] != revision.revision_id or entry.get("recipe_id") != recipe_id:
            continue
        saved = store.get(tools.project_id, entry["render_id"])
        path = store.output_path(tools.project_id, entry["render_id"], prepare=False)
        if (
            saved["state"] == "succeeded"
            and not path.is_symlink()
            and path.is_file()
            and path.stat().st_size == saved["size_bytes"]
        ):
            offsets.extend(entry["offsets_seconds"])
    fps = revision.timeline.frame_rate.numerator / revision.timeline.frame_rate.denominator

    def seen(target):
        return any(abs(o - target) < 0.45 / fps for o in offsets)

    # Shots and texts accepted in an earlier review and unchanged since need no new stills.
    from .editorial_review import carried_reviews

    carried_shots, carried_texts = carried_reviews(tools, revision, recipe_id)
    missing_shots = {
        identifier: [o for o in samples if not seen(o)]
        for identifier, samples in coverage_targets(revision.timeline).items()
        if identifier not in carried_shots
    }
    missing_shots = {k: v for k, v in missing_shots.items() if v}
    missing_texts = {k: v for k, v in text_targets(revision.timeline).items() if k not in carried_texts and not seen(v)}
    complete = not missing_shots and not missing_texts
    report = next(
        (r for r in reversed(reports) if r["revision_id"] == revision.revision_id and r.get("recipe_id") == recipe_id),
        None,
    )
    unresolved = (
        []
        if report is None
        else [s["item_id"] for s in report["shots"] if s["decision"] == "revise"]
        + [c["item_id"] for c in report["text_checks"] if not c["matches"]]
    )
    return {
        "reviewed_revision": complete and report is not None and not unresolved,
        "render_coverage_complete": complete,
        "missing_shots": missing_shots,
        "missing_texts": missing_texts,
        "editorial_assessment_recorded": report is not None,
        "unresolved": unresolved,
        "carried_shots": sorted(carried_shots),
        "carried_texts": sorted(carried_texts),
        "carried_note": "Unchanged shots and texts accepted in an earlier review of this run; review_cut may omit them.",
        "coverage": "start/middle/end rendered stills and text samples; continuous motion and audio not reviewed",
        "assessment_authority": "model_authored",
        "human_review": "pending",
    }


def cancel_preview(tools, args):
    with tools.repository.projects.connect(tools.project_id) as db:
        entries = [
            json.loads(r["payload_json"])
            for r in db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview'",
                (tools.run_id,),
            )
        ]
    if not any(e["render_id"] == args["render_id"] for e in entries):
        raise ProjectError("preview_not_found", "預覽不屬於這次剪輯。", status_code=404)
    store = PreviewRenderRepository(tools.repository.projects)
    saved = store.get(tools.project_id, args["render_id"])
    if saved["state"] not in {"queued", "running", "cancelling"}:
        return ToolResult({"render": saved})
    store.request_cancel(tools.project_id, args["render_id"])
    job = getattr(tools, "_preview_jobs", {}).get(args["render_id"])
    if job:
        job[0].set()
    return ToolResult({"render": store.get(tools.project_id, args["render_id"])})
