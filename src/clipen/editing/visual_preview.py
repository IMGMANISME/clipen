"""One-frame editing canvas using real source pixels and native text renderers.

This is a static editing view, not approval of transitions, motion or sound.
"""

import base64
import math
import tempfile
import threading
from dataclasses import replace
from fractions import Fraction
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from clipen.domain import EffectRequest, TrackKind
from clipen.finishing.audio import run_process
from clipen.media import MediaPreviewRepository
from clipen.projects import ProjectError
from clipen.rendering.production_effects import grade_filters
from clipen.rendering.renderer import FfmpegPreviewRenderer
from clipen.rendering.titles import TitleCardRenderer, TitleRenderError

from .production_media import load_text_styles


def frame(repository, project_id, run_id, expected_revision_id, frame_number, component=None):
    """One still of the current version.

    component ({element_id, ...unsaved settings}) draws that graphic as the person's changes would
    leave it, and the result says where it sits so the page can let them drag it."""
    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    if (
        isinstance(frame_number, bool)
        or not isinstance(frame_number, int)
        or not 0 <= frame_number < timeline.duration_frames
    ):
        raise ProjectError("frame_invalid", "預覽時間不在影片內。", status_code=422)
    items = [i for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items]
    styles = load_text_styles(repository.projects, project_id)
    draft = profile = None
    if component is not None:
        from .workbench import tools_for

        draft, profile, _ = tools_for(repository, project_id, run_id)._component_draft(component)
        styles = {**styles, draft.style_id: profile}
        items = [draft if i.item_id == draft.item_id else i for i in items]
    clip = next(
        (
            i
            for t in timeline.tracks
            if t.kind is TrackKind.VIDEO
            for i in t.items
            if i.start_frame <= frame_number < i.start_frame + i.duration_frames
        ),
        None,
    )
    if clip is None:
        raise ProjectError("frame_invalid", "這個時間沒有畫面片段。", status_code=422)
    fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    relative = frame_number - clip.start_frame
    span = clip.source.span
    unit = Fraction(span.time_base.numerator, span.time_base.denominator)
    duration = span.duration_pts * unit
    elapsed = Fraction(relative, 1) / fps
    speed = FfmpegPreviewRenderer._speed_profile(clip)
    if speed:
        outside, center = speed
        first = float(duration) * 0.4 / outside
        middle = float(duration) * 0.2 / center
        t = float(elapsed)
        elapsed = Fraction(
            str(
                t * outside
                if t < first
                else float(duration) * 0.4 + (t - first) * center
                if t < first + middle
                else float(duration) * 0.6 + (t - first - middle) * outside
            )
        )
    seconds = int(span.start_pts) * unit + min(
        max(Fraction(0), elapsed), max(Fraction(0), duration - Fraction(1, 1) / fps)
    )
    media = MediaPreviewRepository(repository.projects)
    source = media.open(project_id, span.version_id)
    try:
        if span.stream_index not in source.video_stream_indices:
            raise ProjectError("frame_invalid", "來源沒有指定的影像串流。", status_code=422)
        effects = []
        for effect in clip.effects:
            if effect.effect_id == "video.slow_push":
                p = effect.parameters
                scale = p.get("scale_from", 1) + (p.get("scale_to", 1.08) - p.get("scale_from", 1)) * relative / max(
                    1, clip.duration_frames - 1
                )
                effects.append(EffectRequest("video.punch_in", {"scale": scale, "center_x": 0.5, "center_y": 0.5}))
            else:
                effects.append(effect)
        still_clip = replace(clip, effects=tuple(effects))
        filters = f"scale={timeline.width}:{timeline.height}:force_original_aspect_ratio=decrease,pad={timeline.width}:{timeline.height}:(ow-iw)/2:(oh-ih)/2"
        filters += FfmpegPreviewRenderer._video_effect_filters(still_clip, timeline) + grade_filters(clip)
        with tempfile.TemporaryDirectory(prefix="clipen-edit-frame-") as temporary:
            output = Path(temporary) / "source.png"
            run_process(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-seek_timestamp",
                    "1",
                    "-ss",
                    f"{float(seconds):.9f}",
                    "-i",
                    f"/dev/fd/{source.descriptor}",
                    "-map",
                    f"0:{span.stream_index}",
                    "-frames:v",
                    "1",
                    "-vf",
                    filters,
                    "-threads",
                    "1",
                    str(output),
                ],
                threading.Event(),
                pass_fds=(source.descriptor,),
                timeout=30,
            )
            with Image.open(output) as pixels:
                image = pixels.convert("RGBA")
    finally:
        source.close()
    # Match the native mosaic geometry for this exact instant.
    for effect in clip.effects:
        if effect.effect_id != "video.mosaic":
            continue
        for region in effect.parameters["regions"]:
            if not region["start_frame"] <= relative < region["start_frame"] + region["duration_frames"]:
                continue
            width = max(2, min(timeline.width, round(timeline.width * region["width"]) // 2 * 2))
            height = max(2, min(timeline.height, round(timeline.height * region["height"]) // 2 * 2))
            x = min(timeline.width - width, round(timeline.width * region["x"]) // 2 * 2)
            y = min(timeline.height - height, round(timeline.height * region["y"]) // 2 * 2)
            pixels = image.crop((x, y, x + width, y + height))
            pixels = pixels.resize(
                (max(1, math.ceil(width / region["block_size"])), max(1, math.ceil(height / region["block_size"]))),
                Image.Resampling.BOX,
            ).resize((width, height), Image.Resampling.NEAREST)
            image.paste(pixels, (x, y))
    font = TitleCardRenderer._font_path()
    if font is None:
        raise ProjectError("preview_title_font_missing", "找不到預覽字型。", status_code=422)
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    renderer = TitleCardRenderer(styles)
    try:
        for item in items:
            if item.start_frame <= frame_number < item.start_frame + item.duration_frames:
                renderer._draw_card(draw, ImageFont, font, timeline, item, frame_number - item.start_frame)
    except TitleRenderError as error:
        raise ProjectError(error.code, "文字超出版面或無法顯示，請縮短文字或調整位置。", status_code=422) from error
    box = None
    if draft is not None and draft.start_frame <= frame_number < draft.start_frame + draft.duration_frames:
        from clipen.rendering.program_components import component_bounds

        left, top, right, bottom = component_bounds(draw, font, timeline, draft, profile)[0]
        box = {
            "x": left / timeline.width,
            "y": top / timeline.height,
            "width": (right - left) / timeline.width,
            "height": (bottom - top) / timeline.height,
        }
    image = Image.alpha_composite(image, overlay).convert("RGB")
    image.thumbnail((960, 960))
    encoded = BytesIO()
    image.save(encoded, format="JPEG", quality=88)
    return {
        "revision_id": revision.revision_id,
        "frame": frame_number,
        "source_item_id": clip.item_id,
        "image_data_url": "data:image/jpeg;base64," + base64.b64encode(encoded.getvalue()).decode(),
        "scope": "editing_still",
        "component_box": box,
    }


# The newest clip request per run; an older one still drawing is stopped when the person edits again.
_clip_jobs: dict[tuple[str, str], threading.Event] = {}
_clip_guard = threading.Lock()
CLIP_PAD_SECONDS = 0.5
CLIP_MAX_SECONDS = 12
# A free design is drawn on every other frame for the preview; Chrome draws one frame at a time.
PREVIEW_STEP = 2


def clip(repository, project_id, run_id, expected_revision_id, component):
    """A few seconds of the film around one graphic, moving, as the person's unsaved changes would leave it.

    It lays the text layer over the cut kept from the last render, so it shows the film's own motion
    without rendering the whole film; muted, since it is for judging the picture."""
    from .workbench import tools_for

    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    draft, profile, _ = tools_for(repository, project_id, run_id)._component_draft(
        component, frames=range(0, int(component.get("duration_frames") or 0) or 10_000, PREVIEW_STEP)
    )
    styles = {**load_text_styles(repository.projects, project_id), draft.style_id: profile}
    renderer = FfmpegPreviewRenderer(MediaPreviewRepository(repository.projects))
    base = renderer.media_cache_path(project_id, timeline)
    if base is None or not base.is_file():
        raise ProjectError("clip_needs_render", "先輸出一次這一版影片，才能看動態預覽。", status_code=409)
    fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    pad = round(CLIP_PAD_SECONDS * fps)
    start = max(0, draft.start_frame - pad)
    end = min(
        timeline.duration_frames, draft.start_frame + draft.duration_frames + pad, start + round(CLIP_MAX_SECONDS * fps)
    )
    items = [
        draft if i.item_id == draft.item_id else i
        for t in timeline.tracks
        if t.kind is TrackKind.TITLE
        for i in t.items
        if i.start_frame < end and i.start_frame + i.duration_frames > start
    ]
    if not any(i.item_id == draft.item_id for i in items):
        items.append(draft)
    cancel = threading.Event()
    with _clip_guard:
        previous = _clip_jobs.get((project_id, run_id))
        if previous is not None:
            previous.set()
        _clip_jobs[(project_id, run_id)] = cancel
    try:
        return _clip(timeline, styles, items, base, start, end, fps, cancel, revision.revision_id)
    finally:
        with _clip_guard:
            if _clip_jobs.get((project_id, run_id)) is cancel:
                del _clip_jobs[(project_id, run_id)]


def _clip(timeline, styles, items, base, start, end, fps, cancel, revision_id):
    from clipen.rendering import custom_components
    from clipen.rendering.program_components import animation_boundaries as component_boundaries
    from clipen.rendering.program_subtitles import animation_boundaries as subtitle_boundaries

    font = TitleCardRenderer._font_path()
    if font is None:
        raise ProjectError("preview_title_font_missing", "找不到預覽字型。", status_code=422)
    # Like the film's own text layer, a picture is drawn only where something on it changes.
    boundaries = {start, end}
    for item in items:
        kind = styles.get(item.style_id, {}).get("kind")
        boundaries |= {item.start_frame, item.start_frame + item.duration_frames}
        if kind == "program_subtitle":
            boundaries |= subtitle_boundaries(item)
        elif kind == "program_component" and custom_components.is_custom(styles[item.style_id]):
            # Chrome draws a free design frame by frame; every other frame keeps the wait short, and
            # the film fills in the rest from the same cache when it renders.
            steps = range(0, item.duration_frames, PREVIEW_STEP)
            custom_components.frames(timeline, item, styles[item.style_id], steps, cancel)
            boundaries |= {item.start_frame + n for n in steps}
        elif kind == "program_component":
            boundaries |= component_boundaries(item, styles[item.style_id], timeline, cancel)
    boundaries = sorted(b for b in boundaries if start <= b <= end)
    renderer = TitleCardRenderer(styles)
    rate = f"{timeline.frame_rate.numerator}/{timeline.frame_rate.denominator}"
    with tempfile.TemporaryDirectory(prefix="clipen-edit-clip-") as temporary:
        directory = Path(temporary)
        lines = ["ffconcat version 1.0"]
        for index, (first, last) in enumerate(zip(boundaries, boundaries[1:])):
            if cancel.is_set():
                raise ProjectError("clip_superseded", "已有較新的預覽。", status_code=409)
            image = Image.new("RGBA", (timeline.width, timeline.height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            try:
                for item in items:
                    if item.start_frame <= first < item.start_frame + item.duration_frames:
                        renderer._draw_card(draw, ImageFont, font, timeline, item, first - item.start_frame)
            except TitleRenderError as error:
                raise ProjectError(
                    error.code, "文字超出版面或無法顯示，請縮短文字或調整位置。", status_code=422
                ) from error
            name = f"layer-{index}.png"
            image.save(directory / name)
            lines += [f"file '{name}'", f"option framerate {rate}", f"duration {float((last - first) / fps):.9f}"]
        lines += [f"file 'layer-{max(0, len(boundaries) - 2)}.png'", f"option framerate {rate}"]
        manifest = directory / "layer.ffconcat"
        manifest.write_text("\n".join(lines) + "\n")
        output = directory / "clip.mp4"
        seconds = (end - start) / fps
        try:
            run_process(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-y",
                    "-ss",
                    f"{float(start / fps):.6f}",
                    "-t",
                    f"{float(seconds):.6f}",
                    "-i",
                    str(base),
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(manifest),
                    "-filter_complex",
                    "[0:v][1:v]overlay=eof_action=repeat:format=auto,scale=-2:'min(720,ih)',format=yuv420p[v]",
                    "-map",
                    "[v]",
                    "-an",
                    "-t",
                    f"{float(seconds):.6f}",
                    "-r",
                    rate,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "28",
                    "-movflags",
                    "+faststart",
                    str(output),
                ],
                cancel,
                timeout=60,
            )
        except ProjectError:
            if cancel.is_set():
                raise ProjectError("clip_superseded", "已有較新的預覽。", status_code=409) from None
            raise
        data = output.read_bytes()
    return {
        "revision_id": revision_id,
        "start_frame": start,
        "end_frame": end,
        "video_data_url": "data:video/mp4;base64," + base64.b64encode(data).decode(),
    }


def live_page(repository, project_id, run_id, expected_revision_id, component):
    """A free design as a page the person's browser plays live, with their unsaved changes."""
    from clipen.rendering import custom_components

    from .workbench import tools_for

    revision = repository.current_revision(project_id, run_id)
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    draft, profile, _ = tools_for(repository, project_id, run_id)._component_draft(component, checked=False)
    if not custom_components.is_custom(profile):
        raise ProjectError("component_not_live", "這個元件不能在瀏覽器即時播放。", status_code=422)
    return custom_components.live_page(revision.timeline, draft, profile)


def kept_cut(repository, project_id, run_id, expected_revision_id):
    """The film without its text layer, as the last render left it, to play under a live design."""
    revision = repository.current_revision(project_id, run_id)
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    path = FfmpegPreviewRenderer(MediaPreviewRepository(repository.projects)).media_cache_path(
        project_id, revision.timeline
    )
    if path is None or not path.is_file():
        raise ProjectError("clip_needs_render", "先輸出一次這一版影片，才能看動態預覽。", status_code=409)
    return path
