"""The finished film at the size and quality the person picks, written beside the footage.

The review page plays a quick preview; this renders the same version again with a finer
encode, at 720p, 1080p or (when the footage holds that much detail) 4K, and only the
last step compresses it, so text and graphics are not encoded twice.
"""

from __future__ import annotations

import os
import secrets
import shutil
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from clipen.domain import MediaClip, TrackKind
from clipen.power import awake
from clipen.projects import ProjectError
from clipen.rendering.hardware import encoder as hardware_encoder

from .aspect import aspect_of, canvas

RESOLUTIONS = {720: "720p", 1080: "1080p", 2160: "4K"}
QUALITIES = ("standard", "high", "best")
_jobs: dict[tuple[str, str], dict] = {}
_guard = threading.Lock()


def _footage_short_side(repository, project_id, timeline) -> int:
    """The shorter side of the sharpest footage the film shows, as probed when it was added."""
    import json

    spans = {
        (item.source.span.version_id, item.source.span.stream_index)
        for track in timeline.tracks
        if track.kind is TrackKind.VIDEO
        for item in track.items
        if isinstance(item, MediaClip)
    }
    largest = 0
    with repository.projects.connect(project_id) as db:
        for version_id, stream_index in spans:
            row = db.execute(
                "SELECT details_json FROM media_streams WHERE version_id=? AND stream_index=? AND kind='video'",
                (version_id, stream_index),
            ).fetchone()
            details = json.loads(row["details_json"]) if row else {}
            if details.get("width") and details.get("height"):
                largest = max(largest, min(details["width"], details["height"]))
    return largest


def options(repository, project_id, run_id) -> dict:
    """The sizes this film can be exported at, and what is under way or last finished."""
    timeline = repository.current_revision(project_id, run_id).timeline
    footage = _footage_short_side(repository, project_id, timeline)
    # 4K only when the footage has the detail for it; enlarging smaller footage only adds file size.
    sizes = [side for side in RESOLUTIONS if side <= 1080 or footage >= side]
    return {
        "resolutions": [{"short_side": side, "label": RESOLUTIONS[side]} for side in sizes],
        # 1080p is what most platforms show; smaller footage is enlarged without new detail, but stays sharp text.
        "default_resolution": 1080,
        "qualities": list(QUALITIES),
        "default_quality": "high",
        "estimated_bytes": estimated_sizes(timeline, sizes),
        "job": status(project_id, run_id),
    }


# Bits per pixel per frame by quality, from real exports: 57.8 s of 1080x1920 at 30 fps, "high", came to 56.8 MB.
# Each step of six CRF roughly halves or doubles the file.
_BITS_PER_PIXEL = {"standard": 0.07, "high": 0.127, "best": 0.2}
_AUDIO_BITS_PER_SECOND = 320_000


def estimated_sizes(timeline, sizes) -> dict[str, dict[str, int]]:
    """About how large each export comes out; busy footage runs larger, still shots smaller."""
    aspect = aspect_of(timeline.width, timeline.height)
    if aspect is None or timeline.duration_frames <= 0:
        return {}
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    seconds = timeline.duration_frames / fps
    result = {}
    for side in sizes:
        width, height = canvas(aspect, side)
        result[str(side)] = {
            quality: round((bits * width * height * fps + _AUDIO_BITS_PER_SECOND) * seconds / 8)
            for quality, bits in _BITS_PER_PIXEL.items()
        }
    return result


def status(project_id, run_id) -> dict | None:
    from clipen.i18n import tr

    with _guard:
        job = _jobs.get((project_id, run_id))
        if job is None:
            return None
        shown = {k: v for k, v in job.items() if not k.startswith("_")}
    for key in ("stage", "error"):
        if shown[key]:
            shown[key] = tr(shown[key])
    return shown


def start(repository, project_id, run_id, short_side, quality) -> dict:
    from clipen.media import MediaPreviewRepository
    from clipen.rendering import FfmpegPreviewRenderer
    from clipen.rendering.custom_components import designed_at

    from .production_preview import check_renderable
    from .resolve_export import _safe_name, _unique, export_folder
    from .workbench import tools_for

    if quality not in QUALITIES:
        raise ProjectError("export_option_invalid", "請選擇匯出的畫質。", status_code=422)
    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    if short_side not in [r["short_side"] for r in options(repository, project_id, run_id)["resolutions"]]:
        raise ProjectError("export_option_invalid", "這支影片不能匯出成這個解析度。", status_code=422)
    aspect = aspect_of(timeline.width, timeline.height)
    if aspect is None:
        raise ProjectError("export_option_invalid", "這支影片的畫面比例無法換算成其他解析度。", status_code=409)
    check_renderable(tools_for(repository, project_id, run_id))
    folder = export_folder(repository, project_id)
    width, height = canvas(aspect, short_side)
    film = replace(timeline, width=width, height=height)
    name = _safe_name(
        f"{repository.projects.get_project(project_id).name} {datetime.now():%Y-%m-%d %H%M} {RESOLUTIONS[short_side]}"
    )
    with _guard:
        earlier = _jobs.get((project_id, run_id))
        if earlier is not None and earlier["state"] == "running":
            raise ProjectError("export_busy", "這支影片正在匯出，請等它完成或先取消。", status_code=409)
        cancel = threading.Event()
        job = {
            "export_id": "export_" + secrets.token_hex(8),
            "revision_id": revision.revision_id,
            "state": "running",
            "progress": 0.0,
            "stage": None,
            # The dialog counts the time from here, since a percentage cannot say how long drawing graphics takes.
            "started_at": datetime.now(timezone.utc).isoformat(),
            "short_side": short_side,
            "quality": quality,
            "path": None,
            "error": None,
            "error_code": None,
            "style_path": None,
            "_cancel": cancel,
        }
        _jobs[(project_id, run_id)] = job
    staging = repository.projects.root / project_id / "exports" / f"{job['export_id']}.mp4"
    renderer = FfmpegPreviewRenderer(
        MediaPreviewRepository(repository.projects), hardware_acceleration=hardware_encoder() is not None, quality=quality
    )

    def update(**values):
        with _guard:
            job.update(values)

    def progress(value):
        from clipen.rendering.stage import current_stage

        update(progress=min(0.99, value * 0.95), stage=current_stage())

    def worker():
        from clipen.finishing.renderer import verify_output
        from clipen.rendering.stage import set_stage

        try:
            staging.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Graphics keep the layout they were designed and checked at, drawn sharp at the new size.
            with designed_at(timeline.width, timeline.height):
                renderer.render(project_id, film, staging, cancel, progress)
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消匯出。", status_code=409)
            update(progress=0.96, stage="檢查做好的影片")
            seconds = film.duration_frames * film.frame_rate.denominator / film.frame_rate.numerator
            verify_output(staging, film, cancel, decode_timeout=max(90, round(seconds * 2)))
            update(progress=0.99, stage="存到毛片資料夾")
            target = _unique(folder, name + ".mp4")
            partial = target.with_name(f".{target.name}.part")
            shutil.move(staging, partial)
            os.replace(partial, target)
            style = None
            try:
                from .style_skill import export_beside

                # The film's editing style goes with it, as a folder 加入樣板 accepts.
                style = str(export_beside(repository, project_id, run_id, folder, name))
            except (OSError, ProjectError, KeyError, ValueError):
                pass
            update(state="succeeded", progress=1.0, stage=None, path=str(target), style_path=style)
            from .resolve_export import reveal

            reveal(target)
        except Exception as error:
            update(
                state="cancelled" if cancel.is_set() else "failed",
                stage=None,
                error=error.message if isinstance(error, ProjectError) else "影片匯出失敗，可以再試一次。",
                error_code=getattr(error, "code", type(error).__name__),
            )
        finally:
            set_stage(None)
            staging.unlink(missing_ok=True)
            for suffix in (".music.wav", ".camera.wav", ".mix.wav", ".mix.json"):
                staging.with_suffix(suffix).unlink(missing_ok=True)

    threading.Thread(target=awake(worker), name="clipen-film-export", daemon=True).start()
    return status(project_id, run_id)


def cancel(project_id, run_id) -> dict | None:
    with _guard:
        job = _jobs.get((project_id, run_id))
        if job is not None and job["state"] == "running":
            job["_cancel"].set()
    return status(project_id, run_id)


def reveal_last(project_id, run_id) -> None:
    from .resolve_export import reveal

    job = status(project_id, run_id)
    if job is None or not job["path"] or not Path(job["path"]).is_file():
        raise ProjectError("export_missing", "找不到匯出的影片，可能已被移動或刪除。", status_code=404)
    reveal(Path(job["path"]))
