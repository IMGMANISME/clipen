"""Project-owned audio evidence, exact source sampling and local mix execution."""

import hashlib
import json
import logging
import math
import os
import secrets
import threading
from fractions import Fraction
from pathlib import Path

from clipen.analysis.transcription import unsure
from clipen.domain import MediaClip, TrackKind
from clipen.finishing.audio import open_asset, run_process
from clipen.finishing.models import digest, encoded
from clipen.media.handles import ffmpeg_input, passed
from clipen.projects import ProjectError


def atomic_json(path, value):
    if path.is_symlink():
        raise ProjectError("storage_unsafe", "製作檔案不安全。", status_code=409)
    temporary = path.parent / (".write-" + secrets.token_hex(16))
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write(encoded(value))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class AgentAudioStore:
    def __init__(self, projects, project_id):
        self.directory = projects.root / project_id / "agent-audio"
        if self.directory.is_symlink():
            raise ProjectError("storage_unsafe", "音訊目錄不安全。", status_code=409)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self.manifest = self.directory / "assets.json"

    def records(self):
        if self.manifest.is_symlink():
            raise ProjectError("storage_unsafe", "音訊索引不安全。", status_code=409)
        if not self.manifest.exists():
            return []
        if self.manifest.stat().st_size > 8 * 1024 * 1024:
            raise ProjectError("storage_corrupt", "音訊索引超過上限。", status_code=409)
        return json.loads(self.manifest.read_text())

    def add(self, assets, reference):
        records = self.records()
        known = {r["asset"]["asset_id"] for r in records}
        records.extend({"asset": a, "reference": reference} for a in assets if a["asset_id"] not in known)
        if len(records) > 48:
            raise ProjectError("agent_audio_limit", "這個作品已達 48 個音訊候選上限。", status_code=409)
        atomic_json(self.manifest, records)

    def measure_whole(self, asset_id, cancel):
        """Measure again a track stored when only its first 90 seconds were analysed, or before
        off-beats or the song's sections were measured."""
        from clipen.finishing.audio import ANALYZED_SECONDS_LIMIT, measure_audio

        records = self.records()
        record = next((r for r in records if r["asset"]["asset_id"] == asset_id), None)
        if record is None:
            return
        asset = record["asset"]
        whole = asset.get("analyzed_seconds", 0) >= min(asset["duration_seconds"], ANALYZED_SECONDS_LIMIT) - 1
        if whole and "offbeats_seconds" in asset and "sections" in asset:
            return
        fd, _ = open_asset(self.context(asset_id), asset_id)
        try:
            asset.update(measure_audio(fd, asset["stream_index"], cancel))
        finally:
            os.close(fd)
        atomic_json(self.manifest, records)

    def public_assets(self):
        return [
            {k: v for k, v in r["asset"].items() if k not in {"relative_path", "fingerprint", "mtime_ns", "size_bytes"}}
            for r in self.records()
        ]

    def context(self, asset_id):
        record = next((r for r in self.records() if r["asset"]["asset_id"] == asset_id), None)
        if record is None:
            raise ProjectError("agent_audio_missing", "找不到這個作品已取得的音訊。", status_code=404)
        asset = record["asset"]
        reference = record["reference"]
        path = self.directory / Path(reference["canonical_path"]).name
        if path.is_symlink():
            raise ProjectError("storage_unsafe", "音訊來源不在本作品的管理範圍。", status_code=409)
        if not path.is_dir():
            raise ProjectError("agent_audio_missing", "找不到這個作品已取得的音訊。", status_code=404)
        # The folder is this project's own, so it is found where the project now is: a project copied,
        # restored or moved to another Mac keeps its music although the path, inode and mtimes change.
        # The file is still checked against its saved size and fingerprint.
        info = path.stat()
        reference = {**reference, "canonical_path": str(path), "device": info.st_dev, "inode": info.st_ino}
        try:
            asset = {**asset, "mtime_ns": (path / asset["relative_path"]).lstat().st_mtime_ns}
        except OSError:
            pass
        return {"assets": [asset], "directories": {asset["role"]: reference}}


AREAS = ("top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right")


def scene_reading(path):
    """What a still holds for placing graphics: its main colours, and its calmest areas of a 3x3 grid
    with their tone and average colour. Measured, so the model need not guess from a thumbnail."""
    from PIL import Image, ImageFilter, ImageStat

    def hex_colour(rgb):
        return "#" + "".join(f"{round(v):02x}" for v in rgb[:3])

    with Image.open(path) as source:
        small = source.convert("RGB").resize((96, max(1, round(96 * source.height / source.width))))
    counts = small.quantize(4, method=Image.Quantize.MEDIANCUT)
    palette = counts.getpalette()
    colours = sorted(counts.getcolors(), reverse=True)[:3]
    edges = small.convert("L").filter(ImageFilter.FIND_EDGES)
    width, height = small.size
    cells = []
    for n, name in enumerate(AREAS):
        row, column = divmod(n, 3)
        box = (column * width // 3, row * height // 3, (column + 1) * width // 3, (row + 1) * height // 3)
        detail = ImageStat.Stat(edges.crop(box)).mean[0]
        mean = ImageStat.Stat(small.crop(box)).mean
        luma = 0.299 * mean[0] + 0.587 * mean[1] + 0.114 * mean[2]
        cells.append((detail, name, mean, luma))
    return {
        "colors": [hex_colour(palette[3 * index : 3 * index + 3]) for _, index in colours],
        "calm_areas": [
            {
                "area": name,
                # Calibrated on phone footage at this size: sky and plain walls stay under 16, crowds over 30.
                "detail": "clear" if detail < 16 else "some texture" if detail < 30 else "busy",
                "tone": "dark" if luma < 85 else "bright" if luma > 170 else "mid",
                "color": hex_colour(mean),
            }
            for detail, name, mean, luma in sorted(cells)[:3]
        ],
    }


def optional_scene(path):
    try:
        return {"scene": scene_reading(path)}
    except (OSError, ValueError):
        return {}  # The still itself is the evidence; the reading only helps place graphics.


def sample_frames(media, project_id, span, offsets, directory, cancel, *, width=640, measure_scene=True):
    """Frames of a source for looking at; from its small stand-in when one is ready and wide enough."""
    from .source_proxies import proxy_for

    source = media.open(project_id, span.version_id)
    proxy = proxy_for(media.projects, project_id, span.version_id, span.stream_index)
    if proxy is not None and proxy[1] < width:
        proxy = None
    paths = []
    manifest = []
    try:
        if span.stream_index not in source.video_stream_indices:
            raise ProjectError("agent_video_missing", "指定來源沒有這個影像串流。", status_code=409)
        unit = Fraction(span.time_base.numerator, span.time_base.denominator)
        for offset in offsets:
            seconds = int(span.start_pts) * unit + Fraction(str(offset))
            path = directory / ("frame-" + secrets.token_hex(12) + ".png")
            if proxy is not None:
                # The stand-in's clock starts at the stream's first frame.
                at, reading, stream, fds = float(seconds) - proxy[2], str(proxy[0]), "0:v:0", ()
            else:
                reading, stream = ffmpeg_input(source.descriptor), f"0:{span.stream_index}"
                at, fds = float(seconds), (source.descriptor,)
            run_process(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-seek_timestamp",
                    "1",
                    "-ss",
                    f"{max(0.0, at):.9f}",
                    "-i",
                    reading,
                    "-map",
                    stream,
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale={width}:-2",
                    "-threads",
                    "1",
                    str(path),
                ],
                cancel,
                pass_fds=passed(fds),
                timeout=30,
            )
            if not path.is_file() or not path.stat().st_size:
                raise ProjectError("agent_sample_missing", "取樣時間沒有可解碼畫面。", status_code=409)
            paths.append(path)
            entry = {"offset_seconds": offset, "source_seconds": float(seconds), "version_id": span.version_id}
            manifest.append(entry | optional_scene(path) if measure_scene else entry)
    finally:
        source.close()
    return tuple(paths), manifest


def frame_sheet(paths, labels, directory, *, columns=4, width=320):
    """Several stills on one labelled sheet: a model reads them for a fraction of separate images."""
    from PIL import Image, ImageDraw, ImageFont

    tiles = []
    for path in paths:
        with Image.open(path) as frame:
            tile = frame.convert("RGB")
        tiles.append(tile.resize((width, round(tile.height * width / tile.width))))
    height, label = max(t.height for t in tiles), 16
    columns = min(columns, len(tiles))
    rows = -(-len(tiles) // columns)
    sheet = Image.new("RGB", (columns * (width + 4) - 4, rows * (height + label + 4) - 4), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=12)
    for n, (tile, text) in enumerate(zip(tiles, labels)):
        x, y = (n % columns) * (width + 4), (n // columns) * (height + label + 4)
        draw.text((x + 2, y + 1), text, fill="black", font=font)
        sheet.paste(tile, (x, y + label))
    path = directory / ("sheet-" + secrets.token_hex(12) + ".jpg")
    sheet.save(path, quality=88)
    return path


def still_frame(media, project_id, item, timeline, offset_frames, cancel, *, folder=None):
    """One frame of a shot as the film shows it (framing, push-ins, speed, grade and mosaic applied), sharp
    enough to show as a picture in a graphic; kept by its content."""
    return still_frames(media, project_id, item, timeline, offset_frames, 1, cancel, folder=folder)[0]


def still_frames(media, project_id, item, timeline, offset_frames, count, cancel, *, folder=None):
    """Consecutive frames of a shot from offset_frames, each made as still_frame makes one."""
    import hashlib
    import tempfile

    from clipen.rendering.custom_components import still_root
    from clipen.rendering.production_effects import grade_filters, mosaic_filters
    from clipen.rendering.renderer import FfmpegPreviewRenderer as Renderer

    span = item.source.span
    source = media.open(project_id, span.version_id)
    try:
        start = Renderer._seconds(span.start_pts, span.time_base)
        duration = Renderer._seconds(str(span.duration_pts), span.time_base)
        # The same chain the film's render gives this shot, so a still laid over it lines up exactly.
        filters = [
            f"[0:{span.stream_index}]trim=duration={duration},setpts=PTS-STARTPTS,"
            f"{Renderer.fill_filter(item, timeline)},"
            f"fps={timeline.frame_rate.numerator}/{timeline.frame_rate.denominator}[base]"
        ]
        label = Renderer._retime_video(filters, "base", item, float(duration), 0)
        effects = Renderer._video_effect_filters(item, timeline).removeprefix(",")
        filters.append(f"[{label}]{effects + ',' if effects else ''}null{grade_filters(item)},format=yuv420p[styled]")
        masked = mosaic_filters(filters, "styled", item, timeline, 0)
        first, last = int(offset_frames), int(offset_frames) + int(count) - 1
        filters.append(f"[{masked}]select=between(n\\,{first}\\,{last}),scale='min(1440,iw)':-2[still]")
        with tempfile.TemporaryDirectory() as temporary:
            pattern = Path(temporary) / "still-%04d.jpg"
            run_process(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-seek_timestamp",
                    "1",
                    "-ss",
                    start,
                    "-t",
                    duration,
                    "-i",
                    ffmpeg_input(source.descriptor),
                    "-filter_complex",
                    ";".join(filters),
                    "-map",
                    "[still]",
                    "-frames:v",
                    str(int(count)),
                    "-fps_mode",
                    "passthrough",
                    "-q:v",
                    "3",
                    "-threads",
                    "1",
                    str(pattern),
                ],
                cancel,
                pass_fds=passed((source.descriptor,)),
                timeout=60 + int(count),
            )
            paths = [Path(temporary) / f"still-{n:04d}.jpg" for n in range(1, int(count) + 1)]
            if not all(path.is_file() and path.stat().st_size for path in paths):
                raise ProjectError("agent_sample_missing", "這個時間沒有可解碼的畫面。", status_code=409)
            pictures = [path.read_bytes() for path in paths]
    finally:
        source.close()
    folder = still_root() if folder is None else Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    names = []
    for data in pictures:
        name = hashlib.sha256(data).hexdigest()[:24] + ".jpg"
        if not (folder / name).is_file():
            partial = folder / f".{name}.part"
            partial.write_bytes(data)
            os.replace(partial, folder / name)
        names.append(name)
    return names


def transcript_cues(projects, project_id, timeline, *, include_drafts=False):
    from .speech_quality import speech_flags

    cues = []
    limitations = []
    fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    with projects.connect(project_id) as db:
        for track in timeline.tracks:
            if track.kind is not TrackKind.VIDEO:
                continue
            for clip in track.items:
                source_mode = next(
                    (e.parameters["mode"] for e in clip.effects if e.effect_id == "audio.source"), "keep"
                )
                if source_mode == "mute":
                    continue
                if any(e.effect_id == "video.speed_ramp" for e in clip.effects):
                    limitations.append({"item_id": clip.item_id, "reason": "speed_ramp_requires_new_transcription"})
                    continue
                span = clip.source.span
                rows = db.execute(
                    "SELECT tr.*,pi.review_required FROM transcription_revisions tr JOIN preparation_items pi ON pi.transcript_revision_id=tr.revision_id JOIN current_preparation cp ON cp.run_id=pi.run_id WHERE tr.version_id=? AND tr.status IN ('transcribed','needs_review') AND tr.stream_index=(SELECT MIN(stream_index) FROM media_streams WHERE version_id=tr.version_id AND kind='audio') ORDER BY tr.stream_index",
                    (span.version_id,),
                ).fetchall()
                if not rows:
                    continue
                row = rows[0]
                annotation = db.execute(
                    "SELECT * FROM transcript_annotations WHERE version_id=? AND stream_index=? AND source_revision_id=?",
                    (span.version_id, row["stream_index"], row["revision_id"]),
                ).fetchone()
                if annotation and annotation["discarded"]:
                    continue
                needs_review = bool(
                    (row["review_required"] or row["status"] == "needs_review")
                    and not (annotation and annotation["confirmed"])
                )
                corrections = (
                    {}
                    if annotation is None
                    else {str(c["ordinal"]): c["text"] for c in json.loads(annotation["corrections_json"])}
                )
                src = json.loads(row["source_span_json"])
                tb = Fraction(src["time_base"]["num"], src["time_base"]["den"])
                unit = Fraction(span.time_base.numerator, span.time_base.denominator)
                start, end = int(span.start_pts) * unit, int(span.end_pts) * unit
                for seg in db.execute(
                    "SELECT * FROM transcript_segments WHERE revision_id=? ORDER BY ordinal", (row["revision_id"],)
                ):
                    left, right = int(seg["start_pts"]) * tb, int(seg["end_pts"]) * tb
                    if right <= start or left >= end:
                        continue
                    complete_span = {
                        "version_id": span.version_id,
                        "stream_index": span.stream_index,
                        "start_pts": str(math.floor(left / unit)),
                        "end_pts": str(math.ceil(right / unit)),
                        "time_base": span.time_base.to_storage(),
                    }
                    # Video cuts are quantized to frames while ASR uses audio
                    # samples. A trailing AAC/sample remainder below one frame
                    # is not a cut-off utterance; clamp displayed timing only.
                    tolerance = 1 / fps
                    partial = left < start - tolerance or right > end + tolerance
                    # Only the lines the recogniser was unsure of wait for review.
                    draft = needs_review and unsure(seg["confidence"])
                    if draft:
                        limitations.append(
                            {
                                "item_id": clip.item_id,
                                "reason": "transcript_needs_review",
                                "segment_id": seg["segment_id"],
                                "provisional_text": corrections.get(str(seg["ordinal"]), seg["text"]),
                                "source_revision_id": row["revision_id"],
                                "source_start_seconds": float(left),
                                "source_end_seconds": float(right),
                                "complete_source_span": complete_span,
                                "partial": partial,
                                "policy": "Low-confidence ASR. Explicit include_drafts/allow_asr_draft can produce a labelled draft; never claim human confirmation.",
                            }
                        )
                        if not include_drafts or partial:
                            continue
                    if partial:
                        limitations.append(
                            {
                                "item_id": clip.item_id,
                                "reason": "partial_utterance",
                                "segment_id": seg["segment_id"],
                                "text": corrections.get(str(seg["ordinal"]), seg["text"]),
                                "complete_source_span": {
                                    "version_id": span.version_id,
                                    "stream_index": span.stream_index,
                                    "start_pts": str(math.floor(left / unit)),
                                    "end_pts": str(math.ceil(right / unit)),
                                    "time_base": span.time_base.to_storage(),
                                },
                                "repair": "Use replace_clip_source with this complete_source_span; inspect the expanded shot, then rebuild subtitles. Alternatively remove/mute this speech for an explicit editorial reason.",
                            }
                        )
                        continue
                    begin = max(clip.start_frame, clip.start_frame + math.floor((left - start) * fps))
                    finish = min(
                        clip.start_frame + clip.duration_frames, clip.start_frame + math.ceil((right - start) * fps)
                    )
                    cues.append(
                        {
                            "cue_id": digest([clip.item_id, row["revision_id"], seg["segment_id"]])[:24],
                            "item_id": clip.item_id,
                            "start_frame": begin,
                            "duration_frames": finish - begin,
                            "text": corrections.get(str(seg["ordinal"]), seg["text"]),
                            "segment_id": seg["segment_id"],
                            "source_revision_id": row["revision_id"],
                            "verification": "asr_draft" if draft else "reviewed_source",
                            "confidence": seg["confidence"],
                            "quality_flags": speech_flags(corrections.get(str(seg["ordinal"]), seg["text"]))
                            if draft
                            else [],
                            "source": complete_span,
                            "boundary_adjustment_seconds": float(max(start - left, 0) + max(right - end, 0)),
                        }
                    )
    return sorted(cues, key=lambda c: c["start_frame"]), limitations


PRODUCTION_EFFECTS = {
    "video.punch_in",
    "video.slow_push",
    "video.reframe",
    "video.speed_ramp",
    "video.grade",
    "video.mosaic",
    "video.transition",
    "video.fade",
    "audio.source",
    "audio.layers",
}


def validate_production_timeline(timeline, *, max_texts=96):
    issues = []
    cursor = 0
    video = next((t for t in timeline.tracks if t.kind is TrackKind.VIDEO), None)
    if video is None:
        return [{"code": "video_required", "message": "至少需要一個畫面軌。"}]
    if not video.items:
        return [{"code": "video_required", "message": "空白草稿尚無可渲染畫面；請先加入來源片段。"}]
    if len([t for t in timeline.tracks if t.kind is TrackKind.VIDEO]) != 1:
        issues.append({"code": "multiple_video_tracks_unsupported"})
    if any(t.items for t in timeline.tracks if t.kind is TrackKind.GRAPHIC):
        issues.append({"code": "graphics_delivery_unsupported"})
    for i in video.items:
        if i.start_frame != cursor:
            issues.append({"code": "video_gap_or_overlap", "item_id": i.item_id})
        cursor = i.start_frame + i.duration_frames
    if cursor != timeline.duration_frames:
        issues.append({"code": "video_end_mismatch"})
    texts = []
    for t in timeline.tracks:
        for i in t.items:
            if i.start_frame + i.duration_frames > timeline.duration_frames:
                issues.append({"code": "item_out_of_bounds", "item_id": i.item_id})
            if t.kind is TrackKind.TITLE:
                texts.append(i)
            if isinstance(i, MediaClip):
                for e in i.effects:
                    if e.effect_id not in PRODUCTION_EFFECTS:
                        issues.append({"code": "unsupported_effect", "item_id": i.item_id, "effect_id": e.effect_id})
    for n, a in enumerate(texts):
        for b in texts[n + 1 :]:
            if (
                a.style_id == b.style_id
                and a.start_frame < b.start_frame + b.duration_frames
                and b.start_frame < a.start_frame + a.duration_frames
            ):
                issues.append(
                    {
                        "code": "text_layout_collision",
                        "items": [a.item_id, b.item_id],
                        "message": "相同位置文字同時顯示；請調整時間或樣式。",
                    }
                )
    if len(texts) > max_texts:
        issues.append({"code": "text_limit_96" if max_texts == 96 else "production_text_limit"})
    return issues


def mix_audio_layers(media, project_id, timeline, base, output, cancel):
    if timeline.production_session_id is not None:
        from .program_audio import mix_program_audio

        return mix_program_audio(media, project_id, timeline, base, output, cancel)
    store = AgentAudioStore(media.projects, project_id)
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    seconds = timeline.duration_frames / fps
    layers = [
        (i, l)
        for t in timeline.tracks
        for i in t.items
        if isinstance(i, MediaClip)
        for e in i.effects
        if e.effect_id == "audio.layers"
        for l in e.parameters["layers"]
    ]
    if len(layers) > 24:
        raise ProjectError("agent_audio_limit", "單次輸出最多 24 個混音片段。", status_code=409)
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-filter_complex_threads", "2", "-i", str(base)]
    opened = []
    filters = ["[0:a]anull[original]"]
    labels = ["[original]"]
    try:
        for index, (clip, layer) in enumerate(layers, 1):
            context = store.context(layer["asset_id"])
            fd, asset = open_asset(context, layer["asset_id"])
            opened.append(fd)
            duration = layer["duration_frames"] / fps
            start = (clip.start_frame + layer["start_frame"]) / fps
            if start + duration > seconds or layer["source_offset_seconds"] + duration > asset["duration_seconds"]:
                raise ProjectError("agent_audio_out_of_bounds", "混音片段超出影片或來源長度。", status_code=409)
            command += ["-ss", str(layer["source_offset_seconds"]), "-t", str(duration), "-i", ffmpeg_input(fd)]
            fade = min(layer["fade_seconds"], duration / 2)
            chain = f"[{index}:{asset['stream_index']}]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={layer['gain_db']:.4f}dB"
            if fade:
                chain += f",afade=t=in:d={fade:.6f},afade=t=out:st={duration - fade:.6f}:d={fade:.6f}"
            chain += f",adelay={round(start * 1000)}|{round(start * 1000)}[layer{index}]"
            filters.append(chain)
            if layer["duck"]:
                filters.append(f"[0:a]anull[side{index}]")
                filters.append(
                    f"[layer{index}][side{index}]sidechaincompress=threshold=0.025:ratio=8:attack=20:release=350[duck{index}]"
                )
                labels.append(f"[duck{index}]")
            else:
                labels.append(f"[layer{index}]")
        filters.append(
            "".join(labels)
            + f"amix=inputs={len(labels)}:duration=first:normalize=0,alimiter=limit=0.841395:level=0[aout]"
        )
        command += [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-t",
            str(seconds),
            "-movflags",
            "+faststart",
            str(output),
        ]
        run_process(command, cancel, pass_fds=passed(tuple(opened)), timeout=300)
    finally:
        for fd in opened:
            os.close(fd)


def text_style_path(projects, project_id):
    return projects.root / project_id / "agent-text-styles.json"


def load_text_styles(projects, project_id):
    if projects is None:
        return {}
    path = text_style_path(projects, project_id)
    if path.is_symlink():
        raise ProjectError("storage_unsafe", "文字樣式檔案不安全。", status_code=409)
    if not path.exists():
        return {}
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ProjectError("storage_corrupt", "文字樣式超出上限。", status_code=409)
    return json.loads(path.read_text())


_restoring = {}
_restoring_guard = threading.Lock()
_log = logging.getLogger(__name__)
# Stills a rebuild was refused for (the object lost in some frames), by file name, with the frames: not tried
# again while Clipen runs, and named when the graphic reports the still missing.
_refused = {}


def refused_still(name):
    """Why the still named could not be made again, when a rebuild was refused for it; else None."""
    return _refused.get(name)


def restore_missing_stills(projects, project_id, styles, *, style_ids=None, media=None, cancel=None, data_root=None):
    """Take again the freeze frames graphics show when Clipen's still folder no longer has them (a cleanup,
        a new Mac, a project brought over from elsewhere). Each comes from the shot as it was in the first version
        that has the graphic, through the same capture, cutout and follow steps that made it, and is kept under
        the name the graphic asks for. A capture is exact, so a frame comes back as the same file; a cutout can
        differ by a few edge pixels when the cutout model has changed since, and is kept with a warning in the log;
    a cutout that loses the object in frames where the original had it is not kept at all. Returns the files it
    could not make."""
    from clipen.rendering.custom_components import still_root

    if projects is None:
        return []
    root = still_root()
    wanted = {
        sid: profile
        for sid, profile in styles.items()
        if isinstance(profile, dict)
        and (style_ids is None or sid in style_ids)
        and any(not (root / name).is_file() for name in _style_still_files(profile))
    }
    if not wanted:
        return []
    from clipen.domain import EditTimeline
    from clipen.media import MediaPreviewRepository

    media = media or MediaPreviewRepository(projects)
    cancel = cancel or threading.Event()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    left = []
    with _restoring_guard:
        lock = _restoring.setdefault(project_id, threading.Lock())
    with lock:
        for sid, profile in wanted.items():
            with projects.connect(project_id) as db:
                row = db.execute(
                    "SELECT payload_json FROM edit_agent_revisions WHERE instr(payload_json, ?) > 0 "
                    "ORDER BY created_at LIMIT 1",
                    (json.dumps(sid),),
                ).fetchone()
            if row is None:
                left += [name for name in _style_still_files(profile) if not (root / name).is_file()]
                continue
            timeline = EditTimeline.from_payload(json.loads(row["payload_json"]))
            shots = {i.item_id: i for t in timeline.tracks for i in t.items}
            for still in (profile.get("stills") or {}).values():
                if not isinstance(still, dict) or not isinstance(still.get("file"), str):
                    continue
                names = list((still.get("follow") or {}).get("files") or [still["file"]])
                if all((root / name).is_file() or name in _refused for name in names):
                    left += [name for name in names if not (root / name).is_file()]
                    continue
                try:
                    _restore_still(
                        media,
                        project_id,
                        shots.get(still.get("item_id")),
                        timeline,
                        still,
                        names,
                        root,
                        cancel,
                        data_root,
                    )
                except (ProjectError, OSError, KeyError, TypeError, ValueError):
                    pass
                left += [name for name in names if not (root / name).is_file()]
    return sorted(set(left))


def _restore_still(media, project_id, shot, timeline, still, names, root, cancel, data_root):
    """One still (or a followed cutout's frames) made again into root under the names given."""
    import tempfile

    if shot is None:
        raise ProjectError("component_still_missing", "做這張定格畫面的鏡頭已不在影片裡。", status_code=409)
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        frames = still_frames(
            media, project_id, shot, timeline, still["offset_frames"], len(names), cancel, folder=work
        )
        cut = still.get("cutout")
        report = None
        if cut is None:
            made = [work / frames[0]]
        else:
            from clipen.bootstrap import clipen_data_root

            from .cutout import run_cutout, run_follow

            points = {"include": cut.get("include") or (), "exclude": cut.get("exclude") or ()}
            data_root = data_root or clipen_data_root()
            if still.get("follow"):
                made = [work / f"follow-{n:04d}.webp" for n in range(len(names))]
                report = run_follow(data_root, [work / frame for frame in frames], cut["box"], made, cancel, **points)
            else:
                made = [work / "cutout.png"]
                report = [run_cutout(data_root, work / frames[0], cut["box"], made[0], cancel, **points)]
        lost = [] if cut is None else _lost_frames(still, report)
        if lost:
            reason = f"重新去背時第 {_frame_ranges(lost)} 格找不到原本的物件，沒有寫入"
            for name in names:
                _refused[name] = reason
            _log.warning(
                "still not rebuilt, the object is lost in frames %s of %d: %s",
                _frame_ranges(lost),
                len(report),
                ", ".join(names[:3]) + (f" (+{len(names) - 3} more)" if len(names) > 3 else ""),
            )
            raise ProjectError("component_still_missing", reason, status_code=409)
        differ = []
        for source, name in zip(made, names):
            target = root / name
            if not target.is_file():
                data = source.read_bytes()
                partial = root / f".{name}.part"
                partial.write_bytes(data)
                os.replace(partial, target)
                if hashlib.sha256(data).hexdigest()[:24] != Path(name).stem:
                    differ.append(name)
        if differ:
            _log.warning(
                "still rebuilt with different bytes, kept under the original name: %s",
                _still_difference(still, names, differ, None if cut is None else report),
            )


def _lost_frames(still, report):
    """Frames where the cutout made again no longer has the object its graphic was made with: the original
    had it there (a box was recorded) but now nothing is found, or what is found has shrunk to under half of
    what was recorded. One that came back larger is kept: the warning in the log says by how much."""
    cut = still["cutout"]
    recorded = (still.get("follow") or {}).get("bboxes") or [cut.get("bbox")]
    lost = []
    for n, frame in enumerate(report):
        old = recorded[n] if n < len(recorded) else None
        if not (isinstance(old, list) and len(old) == 4):
            continue
        new = frame.get("bbox")
        if not new or not frame.get("coverage"):
            lost.append(n)
        elif n == 0 and isinstance(cut.get("coverage"), (int, float)) and frame["coverage"] < cut["coverage"] / 2:
            lost.append(n)
        elif (new[2] - new[0]) * (new[3] - new[1]) < (old[2] - old[0]) * (old[3] - old[1]) / 2:
            lost.append(n)
    return lost


def _frame_ranges(frames):
    """0, 1, 2, 5, 7, 8 as 0–2、5、7–8."""
    runs = []
    for n in frames:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return "、".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)


def _still_difference(still, names, differ, report):
    """One line on how a rebuilt still differs from the one its graphic was made with: which files, and for
    a cutout how much of the frame it covers and how far its box moved against what the profile recorded."""
    shown = ", ".join(differ[:3]) + (f" (+{len(differ) - 3} more)" if len(differ) > 3 else "")
    parts = [f"{shown}; {len(differ)} of {len(names)} files differ"]
    if report:
        cut = still["cutout"]
        if isinstance(cut.get("coverage"), (int, float)) and isinstance(report[0].get("coverage"), (int, float)):
            parts.append(f"coverage {cut['coverage']:.3f} -> {report[0]['coverage']:.3f}")
        recorded = (still.get("follow") or {}).get("bboxes") or [cut.get("bbox")]
        moved = [
            max(abs(a - b) for a, b in zip(old, frame["bbox"]))
            for old, frame in zip(recorded, report)
            if isinstance(old, list) and len(old) == 4 and frame.get("bbox")
        ]
        if moved:
            parts.append(f"box moved up to {max(moved):.3f} of the frame")
        lost = [n for n, frame in enumerate(report) if not frame.get("bbox")]
        if lost:
            parts.append(f"object lost in {len(lost)} of {len(report)} frames (from frame {lost[0]})")
    return "; ".join(parts)


def _style_still_files(profile):
    """Every still or followed-cutout filename referenced by one style profile."""
    files = set()
    for still in (profile.get("stills") or {}).values():
        if not isinstance(still, dict):
            continue
        if isinstance(still.get("file"), str):
            files.add(still["file"])
        for file in (still.get("follow") or {}).get("files", ()):
            if isinstance(file, str):
                files.add(file)
    return files


def _timeline_style_ids(payload_json):
    try:
        payload = json.loads(payload_json)
    except (TypeError, ValueError):
        return set()
    return {
        item["style_id"]
        for track in payload.get("tracks", ())
        for item in track.get("items", ())
        if isinstance(item, dict) and isinstance(item.get("style_id"), str)
    }


def prune_unused_stills(projects, project_id):
    """Remove discarded component styles of this project and delete cutout/still files no live version uses.

    Only files registered in this project's own style table are candidates for deletion, so stills owned by
    projects in other workspaces (including an unplugged external drive) are never touched."""
    from clipen.bootstrap import clipen_data_root
    from clipen.rendering.custom_components import still_root

    from .versions import versions

    if projects is None:
        return 0
    styles = load_text_styles(projects, project_id)
    if not any(isinstance(profile, dict) and profile.get("stills") for profile in styles.values()):
        return 0
    live_ids = set()
    with projects.connect(project_id) as db:
        if db.execute("SELECT 1 FROM edit_agent_runs WHERE state IN ('queued','running') LIMIT 1").fetchone():
            return 0
        for row in db.execute("SELECT payload_json FROM edit_timelines"):
            live_ids |= _timeline_style_ids(row["payload_json"])
        revision_ids = set()
        for row in db.execute(
            "SELECT run_id,provider,current_revision_id,final_revision_id FROM edit_agent_runs"
        ).fetchall():
            for revision_id in (row["current_revision_id"], row["final_revision_id"]):
                if revision_id:
                    revision_ids.add(revision_id)
            for entry in versions(db, row["run_id"], row["provider"], current=row["current_revision_id"]):
                if entry.get("revision_id"):
                    revision_ids.add(entry["revision_id"])
        ordered = sorted(revision_ids)
        for start in range(0, len(ordered), 400):
            chunk = ordered[start : start + 400]
            for row in db.execute(
                f"SELECT payload_json FROM edit_agent_revisions WHERE revision_id IN ({','.join('?' * len(chunk))})",
                chunk,
            ):
                live_ids |= _timeline_style_ids(row["payload_json"])
    dead_styles = [
        sid
        for sid, profile in styles.items()
        if sid not in live_ids and isinstance(profile, dict) and profile.get("stills")
    ]
    if not dead_styles:
        return 0
    kept_files = set()
    for sid, profile in styles.items():
        if sid in live_ids and isinstance(profile, dict):
            kept_files |= _style_still_files(profile)
    # Also keep any file still referenced by sibling projects in this workspace or the default workspace.
    roots = {projects.root}
    default_projects = clipen_data_root() / "projects"
    if default_projects.is_dir():
        roots.add(default_projects.resolve())
    for root in roots:
        if not root.is_dir():
            continue
        for entry in root.iterdir():
            if not entry.is_dir() or (root == projects.root and entry.name == project_id):
                continue
            other = entry / "agent-text-styles.json"
            if other.is_symlink() or not other.is_file():
                continue
            try:
                for profile in json.loads(other.read_text()).values():
                    if isinstance(profile, dict):
                        kept_files |= _style_still_files(profile)
            except (OSError, ValueError):
                continue
    candidates = set()
    for sid in dead_styles:
        candidates |= _style_still_files(styles.pop(sid))
    atomic_json(text_style_path(projects, project_id), styles)
    folder = still_root()
    removed = 0
    for name in candidates - kept_files:
        path = folder / name
        if path.parent != folder or path.is_symlink():
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def source_rows(projects, project_id):
    """The live inventory is the authority; prior planning windows are not a source boundary."""
    with projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT i.version_id,i.display_name,s.stream_index,s.kind,s.details_json,v.probe_json FROM current_inventory c JOIN inventory_runs r ON r.run_id=c.run_id JOIN inventory_items i ON i.run_id=r.run_id JOIN assets a ON a.asset_id=i.asset_id JOIN asset_versions v ON v.version_id=i.version_id JOIN media_streams s ON s.version_id=i.version_id WHERE c.slot=1 AND r.state='succeeded' AND a.role IN ('source','added') AND i.status='usable' AND s.kind IN ('video','audio') ORDER BY i.display_name,i.version_id,s.stream_index LIMIT 10001"
        ).fetchall()
    if len(rows) > 10000:
        raise ProjectError("agent_source_limit", "素材串流超過上限，請拆分作品。", status_code=409)
    result = []
    for row in rows:
        details = json.loads(row["details_json"])
        probe = json.loads(row["probe_json"] or "{}")
        if details.get("attached_pic") or details.get("timed_thumbnails"):
            continue
        try:
            base = Fraction(details["time_base"])
            start = int(details.get("start_pts", 0))
            duration = (
                int(details["duration_ts"])
                if "duration_ts" in details
                else int(Fraction(str(probe["duration_seconds"])) / base)
            )
            if duration <= 0 or base <= 0:
                continue
        except (KeyError, ValueError, TypeError, ZeroDivisionError):
            continue
        result.append(
            {
                "version_id": row["version_id"],
                "display_name": row["display_name"],
                "stream_index": row["stream_index"],
                "kind": row["kind"],
                "start_pts": str(start),
                "end_pts": str(start + duration),
                "time_base": {"num": base.numerator, "den": base.denominator},
                "duration_seconds": float(duration * base),
            }
        )
    return result
