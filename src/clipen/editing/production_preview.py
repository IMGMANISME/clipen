"""Revision-bound render/review tools; no model-visible filesystem handles."""

import errno
import hashlib
import json
import math
import os
import secrets
import shutil
import threading
from pathlib import Path

from clipen import errorlog, trouble
from clipen.media import MediaPreviewRepository
from clipen.power import awake
from clipen.projects import ProjectError
from clipen.projects.storage import utc_now
from clipen.rendering import FfmpegPreviewRenderer, PreviewRenderRepository
from clipen.rendering.hardware import encoder as hardware_encoder
from clipen.rendering.stage import current_stage, set_stage, stage_path

from .agent_models import ToolResult
from .production_limits import is_one_film
from .whole_file import or_else, rendered


def _event(tools, kind, payload):
    with tools.repository.projects.connect(tools.project_id) as db:
        tools.repository._append_event(db, tools.run_id, kind, payload, utc_now())


def render_recipe_id():
    """Cache executable rendering code as well as the immutable edit payload."""
    from clipen.painting import drawing, film, footage
    from clipen.post import captions, drawn, edited, engine, found, marks, recipe, ways
    from clipen.rendering import (
        blending,
        camera,
        custom_components,
        custom_render,
        hdr,
        pace,
        production_effects,
        program_components,
        program_subtitles,
        renderer,
        shots,
        titles,
    )

    from . import production_media, program_audio

    digest = hashlib.sha256()
    digest.update((drawing.PAGE / "draw.js").read_bytes())
    for module in (
        renderer,
        shots,
        camera,
        hdr,
        pace,
        blending,
        titles,
        program_components,
        # The graphics the AI designs are drawn by these; a fix to how they draw must reach films already rendered.
        custom_components,
        custom_render,
        program_subtitles,
        production_effects,
        program_audio,
        production_media,
        # The passages the AI paints: where their footage comes from and how they meet the film.
        film,
        footage,
        # What is done after the cut: marks, camera, light, joins, words.
        captions,
        drawn,
        edited,
        engine,
        found,
        marks,
        recipe,
        ways,
    ):
        digest.update(Path(module.__file__).read_bytes())
    return digest.hexdigest()


def check_renderable(tools):
    """Stop before rendering a version that cannot be made into a film, in words for the person who asked."""
    issues = tools.render_issues()
    if issues:
        errorlog.note("this version cannot be rendered: " + ", ".join(sorted({str(i.get("code")) for i in issues})))
        audio = {"finishing_library_offline", "finishing_asset_missing", "agent_audio_missing", "media_changed"}
        if any(issue.get("code") in audio for issue in issues):
            raise ProjectError(
                "sequence_audio_missing",
                "這一版用到的配樂或音效找不到了，請重新選一首配樂再更新預覽。",
                status_code=422,
            )
        raise ProjectError("sequence_invalid", "這一版沒辦法做成影片，請回到上一個版本。", status_code=422)


def lacking(tools):
    """The graphics of the film as it stands that a file made of it now will not show."""
    from clipen.rendering.program_components import not_drawn

    from .production_media import load_text_styles

    # Only told: that it cannot be worked out keeps no film from being made.
    return or_else([], lambda: not_drawn(tools._timeline(), load_text_styles(tools.repository.projects, tools.project_id)))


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


# What a film takes on the disk while it is made, at the least: its shots, and the film put together from them.
_BYTES_A_SECOND = 1_200_000


def check_room(folder, seconds):
    """Says a full disk before the work rather than at the end of it."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if free < seconds * _BYTES_A_SECOND + 100_000_000:
        failed = ProjectError("disk_full", "磁碟空間不足，無法儲存預覽。釋出空間後再試一次。", status_code=409)
        failed.details = f"{free} bytes free for a film of {seconds:.0f} s"
        raise failed


def failure_code(error, folder):
    """What the page says of a preview that was not made: a full disk by its name, the rest by the step's own."""
    link = error
    while link is not None:
        if isinstance(link, OSError) and link.errno in {errno.ENOSPC, errno.EDQUOT}:
            return "disk_full"
        if "no space left on device" in getattr(link, "details", "").lower():
            return "disk_full"
        link = link.__cause__
    try:
        if shutil.disk_usage(folder).free < 20_000_000:
            return "disk_full"
    except OSError:
        pass
    return getattr(error, "code", "agent_render_failed")


def sound_waits(projects, project_id, timeline, store, render_id):
    from .one_film import sound_left

    return sound_left(projects, project_id, timeline, store.output_path(project_id, render_id, prepare=False)) == "waits"


# {preview: the thread that makes it}, of all that were begun since Clipen was started.
_STARTED = {}


def render_preview(tools):
    begun = []
    try:
        return _render_preview(tools, begun)
    except Exception:
        # One that was written down and never got to be made does not stand in the way of the next.
        for store, render_id in begun:
            store.finish_unsuccessful(tools.project_id, render_id, "failed", error_code="agent_render_failed")
        raise


def _render_preview(tools, begun):
    revision = tools.repository.current_revision(tools.project_id, tools.run_id)
    # What is shown while the film is still being made does not get in the way of another preview.
    first_cut = getattr(tools, "_first_cut", False)
    size = or_else(None, person_size, tools, revision.timeline)
    recipe_id = render_recipe_id()
    # A film made whole is a finished file: there is nothing to put together, and nothing to keep it from being seen.
    if not is_one_film(tools, revision.timeline):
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
            if saved["state"] == "succeeded" and sound_waits(tools.repository.projects, tools.project_id, revision.timeline, store, entry["render_id"]):
                break  # Of a film that is given its sound anew.
            if saved["state"] in {"queued", "running", "succeeded"}:
                # Back on a version rendered before (after an undo or going back in History): its film is
                # the latest one again, so the review page plays it.
                _event(
                    tools,
                    "production_preview",
                    {"render_id": saved["render_id"], "revision_id": revision.revision_id, "recipe_id": recipe_id}
                    | ({"not_drawn": entry["not_drawn"]} if entry.get("not_drawn") else {}),
                )
                return ToolResult({"render": saved, "revision_id": revision.revision_id, "reused": True})
    current = store.current(tools.project_id)
    if current and current["state"] in {"queued", "running", "cancelling"} and (last := _STARTED.get(current["render_id"])) is not None and not last.is_alive():
        # Whoever made it is gone without a word: it is over, and does not stand in the way of every other one.
        store.finish_unsuccessful(tools.project_id, current["render_id"], "cancelled" if current["state"] == "cancelling" else "failed", error_code="agent_render_failed")
        current = store.current(tools.project_id)
    if current and current["state"] in {"queued", "running", "cancelling"}:
        if first_cut:
            raise ProjectError("preview_busy", "另一支預覽正在輸出。", status_code=409)
        raise ProjectError(
            "preview_busy", f"目前有預覽正在合成（進度 {round(current.get('progress', 0) * 100)}%），請稍後再試。", status_code=409
        )
    request_id = (
        # How it is drawn is part of the name: after an update the same version is drawn again, not handed back as
        # the earlier Clipen drew it.
        f"first-cut-preview-{tools.run_id}-{revision.revision_id}-{recipe_id[:12]}"
        if first_cut
        else "user-preview-" + secrets.token_hex(16)
    )
    render = store.create(tools.project_id, request_id, revision.revision_id)
    begun.append((store, render["render_id"]))
    _event(
        tools,
        "production_preview",
        {"render_id": render["render_id"], "revision_id": revision.revision_id, "recipe_id": recipe_id}
        | ({"first_cut": True} if first_cut else {})
        | ({"size": size} if size else {})
        # Kept with this file: one an earlier Clipen made still has them in its picture.
        | ({"not_drawn": lacks} if (lacks := lacking(tools)) else {}),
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
            if (first_cut and state not in {"queued", "running"}) or tools._cancel_event().is_set():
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
            check_room(final.parent, film.duration_frames * film.frame_rate.denominator / film.frame_rate.numerator)

            def checking():
                set_stage("檢查做好的影片")
                say("檢查做好的影片")

            if size:
                from dataclasses import replace

                from clipen.rendering.custom_components import designed_at

                film = replace(film, width=size[0], height=size[1])
                # Graphics keep the layout they were designed and checked at, drawn sharp at this size.
                with designed_at(revision.timeline.width, revision.timeline.height):
                    rendered(renderer, tools.project_id, film, staging, cancel, progress, checking=checking)
            else:
                rendered(renderer, tools.project_id, film, staging, cancel, progress, checking=checking)
            os.replace(staging, final)
            final.chmod(0o600)
            for suffix in (".music.wav", ".camera.wav", ".mix.wav", ".mix.json"):
                stem = staging.with_suffix(suffix)
                if stem.is_file():
                    os.replace(stem, final.with_suffix(suffix))
                    final.with_suffix(suffix).chmod(0o600)
            store.complete(tools.project_id, render["render_id"], "previews/" + final.name, final.stat().st_size)
        except Exception as error:
            if not cancel.is_set():
                errorlog.note("film preview", error, getattr(error, "details", ""))
            code = failure_code(error, tools.repository.projects.root)
            failed = (
                tools,
                "production_preview_failed",
                {
                    "render_id": render["render_id"],
                    "revision_id": revision.revision_id,
                    "error_code": code,
                    "error_type": type(error).__name__,
                    "message": getattr(error, "message", "Local render failed"),
                    # What went wrong and where, for whoever looks into it: the shot, the frames, the encoder.
                    "details": getattr(error, "details", "")[-1500:],
                },
            )
            trouble.written(lambda: _event(*failed), cancel)
            if final is not None:
                final.unlink(missing_ok=True)
                for suffix in (".music.wav", ".camera.wav", ".mix.wav", ".mix.json"):
                    final.with_suffix(suffix).unlink(missing_ok=True)
            over = (
                tools.project_id,
                render["render_id"],
                # Closing Clipen is not the person giving this preview up: it is made when the film is opened again.
                ("interrupted" if getattr(tools, "_closing", False) else "cancelled") if cancel.is_set() else "failed",
            )
            trouble.written(lambda: store.finish_unsuccessful(*over, error_code=code), cancel)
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
    _STARTED[render["render_id"]] = thread
    begun.clear()
    return ToolResult(
        {
            "render": render,
            "revision_id": revision.revision_id,
            "reused": False,
        }
    )


def frame_seek_seconds(offset, fps):
    """Seek time that makes FFmpeg decode the frame on screen at offset, the last frame included.

    FFmpeg starts at the first frame whose timestamp is not before the seek time, so seeking half a
    frame early lands on that frame even when its exact timestamp rounds either way.
    """
    return max(0.0, (math.floor(offset * fps + 1e-6) - 0.5) / fps)



