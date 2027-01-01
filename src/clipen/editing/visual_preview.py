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

from clipen import post
from clipen.domain import EffectRequest, Track, TrackKind
from clipen.finishing.audio import run_process
from clipen.media import MediaPreviewRepository
from clipen.media.handles import ffmpeg_input, passed
from clipen.painting import is_painting, lettering
from clipen.projects import ProjectError
from clipen.rendering import blending, hdr
from clipen.rendering.camera import standing
from clipen.rendering.hardware import encoder as hardware_encoder
from clipen.rendering.pace import footage_seconds, points
from clipen.rendering.production_effects import grade_filters
from clipen.rendering.renderer import FfmpegPreviewRenderer
from clipen.rendering.titles import TitleCardRenderer, TitleRenderError

from .production_media import load_text_styles


def frame(
    repository,
    project_id,
    run_id,
    expected_revision_id,
    frame_number,
    component=None,
    slip=None,
    without=None,
    join=None,
):
    """One still of the current version.

    component ({element_id, ...unsaved settings}) draws that graphic as the person's changes would
    leave it, and the result says where it sits so the page can let them drag it. slip ({item_id,
    frames}) shows a shot slipped in its footage before the person saves it. join ({item_id, settings}) shows how that shot
    becomes the next with settings that are not saved yet. without leaves one graphic
    out, for the picture under that graphic while the AI redraws it."""
    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    if revision.revision_id != expected_revision_id:
        # Following the AI while it edits shows the step it just saved, a moment behind its latest;
        # an earlier step of the same run can be looked at, never changed.
        if component is not None or slip is not None or join is not None:
            raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
        with repository.projects.connect(project_id) as db:
            if (
                db.execute(
                    "SELECT 1 FROM edit_agent_revisions WHERE revision_id=? AND run_id=?",
                    (expected_revision_id, run_id),
                ).fetchone()
                is None
            ):
                raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
            timeline = repository._read_revision(db, expected_revision_id).timeline
    if slip is not None:
        if not isinstance(slip, dict) or set(slip) != {"item_id", "frames"}:
            raise ProjectError("frame_invalid", "微調設定無效。", status_code=422)
        from .slip import slipped
        from .workbench import tools_for

        timeline, _ = slipped(tools_for(repository, project_id, run_id), slip["item_id"], slip["frames"])
    if join is not None:
        if not isinstance(join, dict) or set(join) != {"item_id", "settings"} or not isinstance(join["settings"], dict):
            raise ProjectError("frame_invalid", "接法的設定無效。", status_code=422)
        from .workbench import tools_for

        timeline = tools_for(repository, project_id, run_id)._join_tried(join["item_id"], join["settings"])
    if (
        isinstance(frame_number, bool)
        or not isinstance(frame_number, int)
        or not 0 <= frame_number < timeline.duration_frames
    ):
        raise ProjectError("frame_invalid", "預覽時間不在影片內。", status_code=422)
    items = [i for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items if i.item_id != without]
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
    if draft is not None and post.is_drawn(draft):
        # On a track of its own just above where it was: dragged along, it may pass over others that are not saved so.
        tracks = []
        for track in timeline.tracks:
            mine = any(i.item_id == draft.item_id for i in track.items)
            tracks.append(
                replace(track, items=tuple(i for i in track.items if i.item_id != draft.item_id)) if mine else track
            )
            if mine:
                tracks.append(Track(f"{track.track_id}-draft", track.kind, (draft,)))
        timeline = replace(timeline, tracks=tuple(tracks))
    if post.used(timeline):
        media = MediaPreviewRepository(repository.projects)
        lettering.remember(media)
        drawn = _posted(FfmpegPreviewRenderer(media), project_id, timeline, styles, frame_number, draft, without)
        if drawn is not None:
            image, box = drawn
            items = [i for i in items if not post.is_drawn(i)]
            return _with_words(
                image, box, timeline, items, styles, frame_number, None if box else draft, profile, revision, clip
            )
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
    if curve := points(clip):
        elapsed = Fraction(str(round(footage_seconds(curve, float(clip.duration_frames / fps), float(elapsed)), 6)))
    seconds = int(span.start_pts) * unit + min(
        max(Fraction(0), elapsed), max(Fraction(0), duration - Fraction(1, 1) / fps)
    )
    media = MediaPreviewRepository(repository.projects)
    lettering.remember(media)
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
                effects.append(standing(effect, relative, clip.duration_frames))
        still_clip = replace(clip, effects=tuple(effects))
        filters = FfmpegPreviewRenderer.framed(clip, still_clip, timeline, hdr.of(source, span.stream_index))
        filters += grade_filters(clip)
        with tempfile.TemporaryDirectory(prefix="clipen-edit-frame-") as temporary:
            output = Path(temporary) / "source.png"
            # The last frames of a film can be missing from its file: then the last there is.
            for back in (0, 0.15):
                run_process(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-seek_timestamp",
                        "1",
                        "-ss",
                        # A frame may stand a tick of the clock before its time, and the last one has none after it.
                        f"{max(0.0, float(seconds) - 0.001 - back):.9f}",
                        "-i",
                        ffmpeg_input(source.descriptor),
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
                    pass_fds=passed((source.descriptor,)),
                    timeout=30,
                )
                if output.is_file():
                    break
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
    for item in items:
        # A passage the AI painted is the picture while it lasts, under everything laid over it.
        if (
            is_painting(styles.get(item.style_id, {}))
            and item.start_frame <= frame_number < item.start_frame + item.duration_frames
        ):
            from clipen.painting.film import item_frames

            place = frame_number - item.start_frame
            painted = item_frames(
                FfmpegPreviewRenderer(media), project_id, timeline, item, styles[item.style_id], wanted=[place]
            )
            with Image.open(painted[0]) as pixels:
                image = pixels.convert("RGBA")
    return _with_words(image, None, timeline, items, styles, frame_number, draft, profile, revision, clip)


def _posted(renderer, project_id, timeline, styles, frame_number, draft, without):
    """A frame of a shot something was done to after the cut, and where the drawn thing being changed is in it."""
    import cv2

    from clipen.post import drawn as shapes
    from clipen.post.engine import Film
    from clipen.post.recipe import Recipe, fonts
    from clipen.post.ways import Unclear

    recipe = Recipe(renderer, project_id, timeline, styles)
    recipe.things = [one for one in recipe.things if one[0].item_id != without]
    n = recipe._shot_under(frame_number)
    if n not in recipe.posted:
        return None
    scale = min(1.0, 960 / max(timeline.width, timeline.height))
    try:
        said, clips = recipe.film(n, scale)
        at = frame_number - recipe.items[n].start_frame
        recipe.ready(said, clips, [at])
        shapes.fonts(fonts())
        film = Film(said, scale)
        picture = film.frame(at)
        place = (
            film.bounds(styles[draft.style_id].get("name") or draft.item_id, at)
            if draft is not None and post.is_drawn(draft)
            else None
        )
    except Unclear as error:
        raise ProjectError("post_unclear", f"這一格畫不出來：{error}", status_code=422) from error
    picture = cv2.resize(picture, (timeline.width, timeline.height), interpolation=cv2.INTER_LINEAR)
    image = Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)).convert("RGBA")
    return image, dict(zip(("x", "y", "width", "height"), place)) if place else None


def _with_words(image, box, timeline, items, styles, frame_number, draft, profile, revision, clip):
    """The picture with everything that lies over it, as the page asks for it."""
    font = TitleCardRenderer._font_path()
    if font is None:
        raise ProjectError("preview_title_font_missing", "找不到預覽字型。", status_code=422)
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    renderer = TitleCardRenderer(styles)
    try:
        for item in items:
            if item.start_frame <= frame_number < item.start_frame + item.duration_frames:
                if blending.blend_of(styles.get(item.style_id, {})) != "normal":
                    # It meets the picture under it, with everything drawn so far.
                    image = Image.alpha_composite(image, overlay).convert("RGB")
                    renderer._draw_card(
                        ImageDraw.Draw(image), ImageFont, font, timeline, item, frame_number - item.start_frame
                    )
                    image, overlay = image.convert("RGBA"), Image.new("RGBA", image.size, (0, 0, 0, 0))
                    draw = ImageDraw.Draw(overlay)
                    continue
                renderer._draw_card(draw, ImageFont, font, timeline, item, frame_number - item.start_frame)
    except TitleRenderError as error:
        raise ProjectError(error.code, "文字超出版面或無法顯示，請縮短文字或調整位置。", status_code=422) from error
    if (
        draft is not None
        and not post.is_drawn(draft)
        and draft.start_frame <= frame_number < draft.start_frame + draft.duration_frames
    ):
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


def live_page(repository, project_id, run_id, expected_revision_id, component):
    """A free design as a page the person's browser plays live, with their unsaved changes."""
    from clipen.rendering import custom_components

    from .workbench import tools_for

    lettering.remember(MediaPreviewRepository(repository.projects))
    revision = repository.current_revision(project_id, run_id)
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    draft, profile, _ = tools_for(repository, project_id, run_id)._component_draft(component, checked=False)
    if not custom_components.is_custom(profile):
        raise ProjectError("component_not_live", "這個畫面效果不能在瀏覽器即時播放。", status_code=422)
    from .production_media import load_text_styles, restore_missing_stills

    # The page carries its freeze frames inside it, so any the still folder lost are taken again first.
    restore_missing_stills(
        repository.projects,
        project_id,
        load_text_styles(repository.projects, project_id),
        style_ids={i.style_id for t in revision.timeline.tracks for i in t.items if getattr(i, "style_id", None)},
    )
    return custom_components.live_page(revision.timeline, draft, profile)


def caption_page(repository, project_id, run_id, expected_revision_id, item_id, draft=None):
    """A caption as its design draws it, as a page the person's browser plays live; draft holds
    a person's unsaved words, delivery and emphasis."""
    from clipen.rendering import custom_components

    revision = repository.current_revision(project_id, run_id)
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    styles = load_text_styles(repository.projects, project_id)
    item = next(
        (
            i
            for t in revision.timeline.tracks
            if t.track_id == "agent-subtitles"
            for i in t.items
            if i.item_id == item_id
        ),
        None,
    )
    profile = styles.get(item.style_id, {}) if item is not None else {}
    if item is not None and draft:
        from .workbench import tools_for

        item, edited = tools_for(repository, project_id, run_id)._caption_draft({**draft, "element_id": item_id})
        profile = edited or profile
    design = styles.get(profile.get("design") or "")
    if design is None:
        raise ProjectError("caption_not_live", "這句字幕不是 AI 設計的樣式，不能即時播放。", status_code=422)
    page = custom_components.caption_profile(
        design, item.text, profile.get("emphasis", ()), profile.get("delivery", "dialogue")
    )
    if "caption" in page:
        from clipen.post import captions as lines

        page = lines.live(revision.timeline, item, page)
    return custom_components.live_page(revision.timeline, item, page)


def kept_cut(repository, project_id, run_id, expected_revision_id):
    """The film without its text layer, as the last render left it, to play under a live design."""
    revision = repository.current_revision(project_id, run_id)
    if revision.revision_id != expected_revision_id:
        raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
    path = _kept(repository, project_id, revision.timeline)
    if path is None:
        raise ProjectError("clip_needs_render", "這一版的預覽更新好後，才能看動態預覽。", status_code=409)
    return path


# The qualities an exported film's cut is kept at; None is a preview's.
_CUT_QUALITIES = (None, "standard", "high", "best")


def _kept(repository, project_id, timeline):
    """The cut of this exact picture that a preview or an export left behind, if any.

    A preview the person watches is rendered sharper than the edit's own canvas (see person_size), and an
    export at the size and quality picked, so each keeps its cut under its own key. The key is made from the
    whole picture, so a cut found here always shows this version. A preview's cut is preferred, the newest
    first; otherwise the smallest export's, which plays most lightly."""
    from clipen.editing.film_export import RESOLUTIONS

    from .aspect import aspect_of, canvas

    films = {(timeline.width, timeline.height): timeline}
    aspect = aspect_of(timeline.width, timeline.height)
    if aspect is not None:
        for side in (1080, *RESOLUTIONS):
            width, height = canvas(aspect, side)
            films.setdefault((width, height), replace(timeline, width=width, height=height))
    found = []
    for quality in _CUT_QUALITIES:
        renderer = FfmpegPreviewRenderer(MediaPreviewRepository(repository.projects), quality=quality)
        for (width, height), film in films.items():
            path = renderer.media_cache_path(project_id, film)
            if path is not None and path.is_file():
                rank = 0 if quality is None else min(width, height)
                found.append((rank, -path.stat().st_mtime, path))
    return min(found)[2] if found else None


_cut_jobs: dict[str, dict] = {}
_cut_guard = threading.Lock()
# How often a cut being made checks that the edit is still at the version it is made for.
_CUT_CHECK_SECONDS = 2.0


def prepare_cut(repository, project_id, run_id, expected_revision_id):
    """Whether the cut a live design plays over is ready. When no preview or export left one for this
    version, it is made in the background, at the edit's own size, so the live player can switch to it."""
    try:
        kept_cut(repository, project_id, run_id, expected_revision_id)
        return {"state": "ready"}
    except ProjectError as error:
        if error.code != "clip_needs_render":
            raise
    with _cut_guard:
        job = _cut_jobs.get(project_id)
        if job is not None and job["revision_id"] == expected_revision_id:
            if job["state"] == "failed":
                # Said once; asking again later tries again.
                _cut_jobs.pop(project_id, None)
                return {"state": "failed"}
            return {"state": "rendering", "progress": job["progress"]}
        if job is not None:
            job["cancel"].set()  # an earlier version's cut is no longer wanted
        job = {"revision_id": expected_revision_id, "state": "rendering", "progress": 0.0, "cancel": threading.Event()}
        _cut_jobs[project_id] = job
    revision = repository.current_revision(project_id, run_id)
    thread = threading.Thread(
        target=_make_cut, args=(repository, project_id, run_id, revision, job), name="clipen-live-cut", daemon=True
    )
    job["thread"] = thread
    thread.start()
    return {"state": "rendering", "progress": 0.0}


def _make_cut(repository, project_id, run_id, revision, job):
    import time

    cancel = job["cancel"]
    checked = [time.monotonic()]

    def progress(value):
        job["progress"] = max(0.0, min(0.99, float(value)))
        if time.monotonic() - checked[0] >= _CUT_CHECK_SECONDS:
            checked[0] = time.monotonic()
            try:
                if repository.current_revision(project_id, run_id).revision_id != revision.revision_id:
                    cancel.set()
            except ProjectError:
                cancel.set()

    renderer = FfmpegPreviewRenderer(
        MediaPreviewRepository(repository.projects), hardware_acceleration=hardware_encoder() is not None
    )
    try:
        path = renderer.keep_cut(project_id, revision.timeline, cancel, progress)
        state = "ready" if path is not None and not cancel.is_set() else "failed"
    except Exception:  # noqa: BLE001 - any failure leaves the still in place and is reported once
        state = "failed"
    with _cut_guard:
        job["state"] = state
        if _cut_jobs.get(project_id) is job and state == "ready":
            _cut_jobs.pop(project_id, None)
