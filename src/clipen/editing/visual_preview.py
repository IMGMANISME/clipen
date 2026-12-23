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
from clipen.media.handles import ffmpeg_input, passed
from clipen.projects import ProjectError
from clipen.rendering.hardware import encoder as hardware_encoder
from clipen.rendering.production_effects import grade_filters
from clipen.rendering.renderer import FfmpegPreviewRenderer
from clipen.rendering.titles import TitleCardRenderer, TitleRenderError

from .production_media import load_text_styles


def frame(repository, project_id, run_id, expected_revision_id, frame_number, component=None, slip=None, without=None):
    """One still of the current version.

    component ({element_id, ...unsaved settings}) draws that graphic as the person's changes would
    leave it, and the result says where it sits so the page can let them drag it. slip ({item_id,
    frames}) shows a shot slipped in its footage before the person saves it. without leaves one graphic
    out, for the picture under that graphic while the AI redraws it."""
    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    if revision.revision_id != expected_revision_id:
        # Following the AI while it edits shows the step it just saved, a moment behind its latest;
        # an earlier step of the same run can be looked at, never changed.
        if component is not None or slip is not None:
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
        filters = FfmpegPreviewRenderer.fill_filter(clip, timeline)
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


def live_page(repository, project_id, run_id, expected_revision_id, component):
    """A free design as a page the person's browser plays live, with their unsaved changes."""
    from clipen.rendering import custom_components

    from .workbench import tools_for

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


def _drafted(repository, project_id, run_id, revision_id, element_id):
    """The graphic as the AI's step saved it (revision_id and element_id) or as it is writing it now
    (neither): its page and look, how long it shows, and where it starts in the film."""
    from clipen.providers import drafting

    from . import component_looks
    from .workbench import tools_for

    def saved(timeline, wanted):
        item = next(
            (i for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items if i.item_id == wanted), None
        )
        profile = load_text_styles(repository.projects, project_id).get(getattr(item, "style_id", ""), {})
        return (item, profile) if profile.get("component_id") == "custom" else (None, {})

    if revision_id is not None:
        with repository.projects.connect(project_id) as db:
            if (
                db.execute(
                    "SELECT 1 FROM edit_agent_revisions WHERE revision_id=? AND run_id=?", (revision_id, run_id)
                ).fetchone()
                is None
            ):
                raise ProjectError("revision_conflict", "影片已更新，正在重新讀取編輯畫面。", status_code=409)
            timeline = repository._read_revision(db, revision_id).timeline
        item, profile = saved(timeline, element_id)
        if item is None:
            raise ProjectError("component_not_found", "找不到這個畫面效果。", status_code=404)
        return (
            {
                "source": "saved",
                "element_id": element_id,
                "name": item.text,
                "start_frame": item.start_frame,
                "duration_frames": item.duration_frames,
            },
            timeline,
            profile,
        )
    call = drafting.current(run_id)
    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    arguments = (call or {}).get("arguments") or {}
    if call is None or not isinstance(arguments.get("html"), str):
        return {"source": None, "streams": drafting.streams(run_id)}, timeline, None
    tools = tools_for(repository, project_id, run_id)
    previous_item, previous = (
        saved(timeline, arguments.get("element_id")) if call["tool"] == "update_custom_component" else (None, {})
    )
    shots = {i.item_id: i for t in timeline.tracks if t.kind is TrackKind.VIDEO for i in t.items}
    shot = shots.get(arguments.get("item_id") or previous.get("anchor_item_id"))
    offset = arguments.get("start_offset_frames", previous.get("start_offset_frames", 0))
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    duration = arguments.get("duration_frames") or getattr(previous_item, "duration_frames", None) or round(3 * fps)
    look_id = arguments.get("look_id") or (previous.get("look") or {}).get("look_id")
    profile = {
        "component_id": "custom",
        "html": arguments["html"],
        "look": component_looks.current(tools).get(look_id) if look_id else None,
        "x": previous.get("x", 0),
        "y": previous.get("y", 0),
    }
    state = {
        "source": "live",
        "revision_id": revision.revision_id,
        "call_id": call["call_id"],
        "tool": call["tool"],
        "done": call["done"],
        "element_id": arguments.get("element_id"),
        "name": arguments.get("name") or getattr(previous_item, "text", ""),
        "start_frame": None if shot is None or not isinstance(offset, int) else shot.start_frame + offset,
        "duration_frames": duration if isinstance(duration, int) else round(3 * fps),
    }
    return state, timeline, profile


def drafting_state(repository, project_id, run_id, revision_id=None, element_id=None):
    """What the review page needs to draw a graphic as the AI writes it: where and how long it
    shows, where it sits, how much of its page exists, and the places to cut it so each cut shows
    one more visible thing."""
    state, _, profile = _drafted(repository, project_id, run_id, revision_id, element_id)
    if profile is None:
        return state
    html = profile["html"]
    return {**state, "x": profile.get("x", 0), "y": profile.get("y", 0), "length": len(html), "stops": _stops(html)}


# A page cut more finely than this is drawn in fewer, larger steps.
_MOST_STOPS = 400


def _stops(html):
    """Where to cut a page so each cut draws one more thing: each element as it opens (with everything
    before it, such as the styles, which draw nothing by themselves) and each letter of its words.
    Tag names and attributes, closing tags and scripts add nothing to see, so no cut falls inside them."""
    lower, size = html.lower(), len(html)
    stops, at = [], 0
    while at < size:
        if html[at] != "<":
            if not html[at].isspace() and stops:
                stops.append(at + 1)
            at += 1
            continue
        end = html.find(">", at)
        if end < 0:
            break
        name = lower[at + 1 : end].split(None, 1)[0].rstrip("/") if end > at + 1 else ""
        at = end + 1
        if name in ("style", "script", "title"):
            close = lower.find("</" + name, at)
            at = size if close < 0 else close
        elif name and not name.startswith(("/", "!", "html", "head", "body", "meta", "link")):
            stops.append(at)
    if len(stops) > _MOST_STOPS:
        stride = len(stops) / _MOST_STOPS
        stops = [stops[int(index * stride)] for index in range(_MOST_STOPS)] + [stops[-1]]
    return stops


def drafting_page(repository, project_id, run_id, revision_id=None, element_id=None, upto=None):
    """The graphic's page as far as the AI has written it, or its saved page cut at upto characters,
    to play over a still of the film. A browser draws a page cut part way as far as it goes."""
    from types import SimpleNamespace

    from clipen.rendering import custom_components

    state, timeline, profile = _drafted(repository, project_id, run_id, revision_id, element_id)
    if profile is None:
        raise ProjectError("drafting_missing", "AI 現在沒有在製作畫面效果。", status_code=404)
    html = profile["html"] if upto is None else profile["html"][: max(0, upto)]
    # A tag cut part way would show as text.
    if html.rfind("<") > html.rfind(">"):
        html = html[: html.rfind("<")]
    # Where the graphic starts places a followed cutout's frames in it; a graphic the AI has not placed on a
    # shot yet has no followed cutout either.
    item = SimpleNamespace(start_frame=state.get("start_frame") or 0, duration_frames=state["duration_frames"])
    return custom_components.live_page(timeline, item, {**profile, "html": html or " "})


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
