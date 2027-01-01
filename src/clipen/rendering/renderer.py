"""FFmpeg renderer for sequential rough-cut preview timelines."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Callable

from clipen import on_disk, post
from clipen.domain import EditTimeline, EffectRequest, MediaClip, Track, TrackKind
from clipen.errorlog import tail
from clipen.media import MediaPreviewRepository
from clipen.media.handles import ffmpeg_input, passed
from clipen.media.outputs import BARE
from clipen.painting import painted_items
from clipen.projects import ProjectError

from . import hdr, scratch
from .camera import camera_filter, moving
from .hardware import decode_flags, encode_flags
from .titles import FfmpegTitleCompositor, TitleCardRenderer, TitleRenderError


class PreviewRenderError(RuntimeError):
    def __init__(self, code: str, details: str = "") -> None:
        super().__init__(code)
        self.code = code
        # What ffmpeg printed last, which names the real cause: a full disk, a file it cannot read.
        self.details = details


# What a program that did not finish its work is called, as opposed to a song that is gone or footage that is offline.
_BROKE = ("finishing_render_failed", "finishing_timeout", "finishing_output_limit")


class FfmpegPreviewRenderer:
    """Render immutable media plus trusted, bounded presentation effects."""

    # Set when joining the shots as they are did not give a sound film: they are drawn once more into one.
    rejoin = False
    # Set when an earlier try went wrong, so what it left behind is made again too.
    again = False
    _BATCH_SIZE = 8
    # A finished film's x264 settings: "best" unless the person asks for a smaller file. Lower CRF keeps more detail.
    EXPORT_QUALITIES = {"best": (14, "slow"), "high": (18, "slow")}
    # The cut under the text layer is encoded again with the text, so it is kept close to lossless.
    _INTERMEDIATE = (10, "veryfast")

    def __init__(
        self,
        media: MediaPreviewRepository,
        executable: str = "ffmpeg",
        *,
        popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
        hardware_acceleration: bool = False,
        master: bool = False,
        quality: str | None = None,
    ) -> None:
        self.media = media
        from clipen.painting import lettering

        lettering.remember(media)
        self.executable = executable
        self._popen = popen
        self.hardware_acceleration = hardware_acceleration
        # Master output feeds another editor: ProRes and PCM instead of a compact preview.
        self.master = master
        # An exported film: software x264 at the chosen quality instead of the quick preview encode.
        self.quality = quality
        self._intermediate = False

    def video_codec(self, *, intermediate: bool = False) -> list[str]:
        """An exported film's video encoder arguments."""
        crf, preset = self._INTERMEDIATE if intermediate else self.EXPORT_QUALITIES[self.quality]
        return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]

    def made_file(self, project_id, timeline) -> Path | None:
        """A version that is one finished file from its first frame to its last (editing/one_film.py) is that file: nothing
        is made or compressed again. Where it is, or None for any other version."""
        clips = [i for t in timeline.tracks for i in t.items]
        projects = getattr(self.media, "projects", None)
        if projects is None or not clips or any(not isinstance(i, MediaClip) or i.effects for i in clips):
            return None
        spans = [i.source.span for i in clips]
        if len({(s.version_id, s.stream_index) for s in spans}) > 1 or any(a.end_pts != b.start_pts for a, b in zip(spans, spans[1:])):
            return None
        with projects.connect(project_id) as db:
            row = db.execute(
                "SELECT a.relative_path,s.details_json FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id JOIN media_streams s ON "
                "s.version_id=v.version_id WHERE v.version_id=? AND s.stream_index=? AND a.role='added'",
                (spans[0].version_id, spans[0].stream_index),
            ).fetchone()
        if row is None or not row["relative_path"].startswith(".films/"):
            return None
        said = json.loads(row["details_json"])
        begins = int(said.get("start_pts", 0))
        # Many pieces put together come out a tick of the clock short or long; only whole frames count, and films of an
        # earlier Clipen may lack the last few of theirs.
        base, rate = spans[0].time_base, timeline.frame_rate
        frame = Fraction(rate.denominator * base.denominator, rate.numerator * base.numerator)
        off = (int(spans[-1].end_pts) - begins - int(said.get("duration_ts", -1))) / frame
        whole = int(spans[0].start_pts) == begins and -0.5 < off < 4.5
        if not whole or (said.get("width"), said.get("height")) != (timeline.width, timeline.height):
            return None
        from clipen.editing.whole_file import film_file

        return film_file(projects, project_id, timeline)

    def render(self, project_id, timeline, output, cancel, progress):
        self.was_made = False
        from clipen.editing.whole_file import film_file

        projects = getattr(self.media, "projects", None)
        # A film the person let go of to make room is made again first.
        if projects is not None and (film := film_file(projects, project_id, timeline, cancel, again=True, progress=lambda done, of: progress(0.98 * done / max(1, of)))) is not None:
            from clipen.editing.one_film import in_time

            # Whichever size it is wanted at: one that is not its own is made from the same file (media/preview.py, open).
            in_time(projects, project_id, film, cancel)
        if not self.master and (made := self.made_file(project_id, timeline)) is not None:
            on_disk.folder(output.parent, mode=0o700)
            # The same file under another name where the disk can do that: neither is ever written to again.
            try:
                output.unlink(missing_ok=True)
                os.link(made, output)
            except OSError:
                shutil.copyfile(made, output)
            self.was_made = True
            progress(1.0)
            return
        layers = any(
            e.effect_id == "audio.layers"
            for t in timeline.tracks
            for i in t.items
            if isinstance(i, MediaClip)
            for e in i.effects
        )
        from .stage import set_stage

        if not layers:
            self._render_base(project_id, timeline, output, cancel, progress)
            self._lift_loudness(project_id, timeline, output, cancel)
            return
        from clipen.editing.production_media import mix_audio_layers

        on_disk.folder(output.parent, mode=0o700)
        with scratch.folder("agent-mix", output.parent) as temp:
            base = Path(temp) / "camera.mp4"
            self._render_base(project_id, timeline, base, cancel, lambda p: progress(p * 0.85))
            set_stage("混合配樂與原音")
            self._mix(mix_audio_layers, project_id, timeline, base, output, cancel)
            progress(1.0)

    def _mix(self, mix_audio_layers, project_id, timeline, base, output, cancel):
        """The music goes under a picture that is already made. When that fails it is tried once more on the same
        picture, and then said to be the sound: drawing every shot again, as for a picture that came out wrong,
        took most of an hour of a long film to fail at the same place."""
        from clipen import errorlog

        for last in (False, True):
            try:
                return mix_audio_layers(self.media, project_id, timeline, base, output, cancel)
            except ProjectError as error:
                if cancel.is_set() or error.code not in _BROKE:
                    raise
                output.unlink(missing_ok=True)
                details = getattr(error, "details", "")
                if last:
                    raise PreviewRenderError("sound_mix_failed", f"{error.message}\n{details}".strip()) from error
                errorlog.note("music laid under the film once more", error, details)

    def _lift_loudness(self, project_id, timeline, output, cancel):
        """An AI film without music is still raised to its Skill's loudness floor, as a mixed one is."""
        if timeline.production_session_id is None:
            return
        from clipen.editing.program_audio import lift_loudness, loudness_standard

        standard = loudness_standard(getattr(self.media, "projects", None), project_id, timeline.production_session_id)
        if not standard:
            return
        codec = (
            ["-c:a", "pcm_s16le"]
            if self.master
            else ["-c:a", "aac", "-b:a", "320k" if self.quality is not None else "160k"]
        )
        lift_loudness(output, standard, cancel, codec, float(self._timeline_seconds(timeline)))

    def _render_base(
        self,
        project_id: str,
        timeline: EditTimeline,
        output: Path,
        cancel: threading.Event,
        progress: Callable[[float], None],
    ) -> None:
        from . import shots

        if shots.fits(timeline) and not self.master and self._popen is subprocess.Popen:
            self._render_shots(project_id, timeline, output, cancel, progress)
            return
        if not any(t.items for t in timeline.tracks if t.kind is TrackKind.TITLE):
            self._render_media(project_id, timeline, output, cancel, progress)
            return
        on_disk.folder(output.parent, mode=0o700)
        try:
            with scratch.folder("clipen-title", output.parent) as temporary:
                directory = Path(temporary)
                self._intermediate = True
                try:
                    media_output = self._media_without_titles(
                        project_id, timeline, directory, cancel, lambda value: progress(value * 0.82)
                    )
                finally:
                    self._intermediate = False
                # A reused cut leaves only the text layer, so that layer is the whole of the progress.
                share = 0.0 if media_output.parent != directory else 0.82
                layer = lambda value: progress(share + value * (1 - share))
                from clipen.editing.production_media import load_text_styles, restore_missing_stills

                styles = load_text_styles(getattr(self.media, "projects", None), project_id)
                # Freeze frames the graphics show, taken again if Clipen's still folder lost them.
                restore_missing_stills(
                    getattr(self.media, "projects", None),
                    project_id,
                    styles,
                    style_ids={i.style_id for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items},
                    media=self.media,
                    cancel=cancel,
                )
                if sum(len(t.items) for t in timeline.tracks if t.kind is TrackKind.TITLE) > 32 or any(
                    styles.get(i.style_id, {}).get("kind") in {"program_subtitle", "program_component"}
                    for t in timeline.tracks
                    if t.kind is TrackKind.TITLE
                    for i in t.items
                ):
                    from .titles import compose_dense_titles

                    compose_dense_titles(
                        self.executable,
                        media_output,
                        timeline,
                        directory,
                        output,
                        cancel,
                        styles,
                        progress=layer,
                        hardware=self.hardware_acceleration and not self.master and self.quality is None,
                        video=self.video_codec() if self.quality is not None else None,
                    )
                    progress(1.0)
                    return
                titles = TitleCardRenderer(styles).render(timeline, directory)
                FfmpegTitleCompositor(
                    self.executable, popen=self._popen, video=self.video_codec() if self.quality is not None else None
                ).compose(
                    media_output,
                    titles,
                    output,
                    cancel,
                    float(self._timeline_seconds(timeline)),
                    layer,
                )
        except TitleRenderError as error:
            raise PreviewRenderError(error.code) from error

    def _render_shots(self, project_id, timeline, output, cancel, progress) -> None:
        """The film made shot by shot (see shots): only what changed since the last render is made again."""
        from clipen.editing.production_media import load_text_styles, restore_missing_stills

        from . import shots

        projects = getattr(self.media, "projects", None)
        styles = load_text_styles(projects, project_id)
        # Freeze frames the graphics show, taken again if Clipen's still folder lost them.
        restore_missing_stills(
            projects,
            project_id,
            styles,
            style_ids={i.style_id for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items},
            media=self.media,
            cancel=cancel,
        )
        cut = self.media_cache_path(project_id, timeline)
        try:
            shots.render(self, project_id, timeline, output, cancel, progress, styles, cut)
        except TitleRenderError as error:
            raise PreviewRenderError(error.code) from error
        except ProjectError as error:
            if cancel.is_set():
                raise PreviewRenderError("cancelled") from error
            code = "ffmpeg_render_failed" if error.code == "finishing_render_failed" else error.code
            raise PreviewRenderError(code, f"{error.message}\n{getattr(error, 'details', '')}".strip()) from error
        if cut is not None:
            self._forget_old_cuts(cut.parent)

    def _forget_old_cuts(self, folder) -> None:
        kept = sorted(folder.glob("*.mp4"), key=lambda path: path.stat().st_mtime, reverse=True)
        for stale in kept[self._MEDIA_CACHE_KEEP :]:
            stale.unlink(missing_ok=True)

    _MEDIA_CACHE_KEEP = 2

    def _media_without_titles(self, project_id, timeline, directory, cancel, progress) -> Path:
        """The cut with its effects and sound, before any text is laid over it.

        Rewording, moving or restyling graphics and subtitles leaves this unchanged, so the
        last few are kept and such an edit only redoes the text layer."""
        cached = self.media_cache_path(project_id, timeline)
        if cached is None:
            output = directory / "media.mp4"
            self._render_media(project_id, timeline, output, cancel, progress)
            return output
        if cached.is_file():
            os.utime(cached)
            return cached
        folder, key = cached.parent, cached.stem
        output = directory / "media.mp4"
        self._render_media(project_id, timeline, output, cancel, progress)
        try:
            on_disk.folder(folder, mode=0o700)
            partial = folder / f".{key}.part"
            import shutil

            shutil.copyfile(output, partial)
            os.replace(partial, cached)
            self._forget_old_cuts(folder)
        except OSError:
            pass  # A cache that cannot be written only means the next edit renders in full.
        return output

    def keep_cut(self, project_id, timeline, cancel, progress) -> Path | None:
        """Renders and keeps the cut without its text layer, as a full render would, without drawing the text."""
        cached = self.media_cache_path(project_id, timeline)
        if cached is None:
            return None
        if cached.is_file():
            return cached
        on_disk.folder(cached.parent, mode=0o700)
        if post.used(timeline):
            # Only made shot by shot does the film have what was done to it afterwards.
            self._render_shots(project_id, timeline, cached, cancel, progress)
            return cached if cached.is_file() else None
        with scratch.folder("clipen-cut", cached.parent) as temporary:
            self._intermediate = True
            try:
                self._media_without_titles(project_id, timeline, Path(temporary), cancel, progress)
            finally:
                self._intermediate = False
        return cached if cached.is_file() else None

    def media_cache_path(self, project_id, timeline) -> Path | None:
        """Where the cut without its text layer is kept; it may not have been rendered yet."""
        projects = getattr(self.media, "projects", None)
        if projects is None:
            return None
        import hashlib
        import json
        from dataclasses import replace

        picture = replace(
            timeline, tracks=tuple(t for t in timeline.tracks if t.kind is not TrackKind.TITLE), markers=()
        ).to_payload()
        picture.pop("timeline_id", None)
        # A passage the AI painted is part of the picture, not of what lies over it.
        painted = [(i.style_id, i.start_frame, i.duration_frames) for i in painted_items(timeline)]
        if painted:
            picture["painted"] = painted
        # So are the words and shapes drawn into it.
        drawn = [(i.style_id, i.start_frame, i.duration_frames) for i in post.drawn_items(timeline)]
        if drawn:
            picture["drawn"] = drawn
        key = hashlib.sha256(
            json.dumps(
                {"version": 2, "picture": picture, "master": self.master, "quality": self.quality},
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()[:32]
        return projects.root / project_id / "previews" / "media-cache" / f"{key}.mp4"

    def _render_media(self, project_id, timeline, output, cancel, progress, *, preserve_audio_gain=False):
        from .stage import set_stage

        set_stage("剪接畫面與聲音")
        try:
            return self._render_media_once(
                project_id, timeline, output, cancel, progress, preserve_audio_gain=preserve_audio_gain
            )
        except PreviewRenderError as error:
            if not self.hardware_acceleration or error.code != "ffmpeg_render_failed" or cancel.is_set():
                raise
            # Unsupported input/encoder on this machine: retry with the original
            # software path, retaining all filters, source ranges and timing.
            self.hardware_acceleration = False
            return self._render_media_once(
                project_id, timeline, output, cancel, progress, preserve_audio_gain=preserve_audio_gain
            )

    def _render_media_once(
        self,
        project_id: str,
        timeline: EditTimeline,
        output: Path,
        cancel: threading.Event,
        progress: Callable[[float], None],
        *,
        preserve_audio_gain: bool = False,
    ) -> None:
        video = next((track for track in timeline.tracks if track.kind is TrackKind.VIDEO), None)
        audio = next((track for track in timeline.tracks if track.kind is TrackKind.AUDIO and track.items), None)
        if video is None or not video.items:
            raise PreviewRenderError("preview_video_required")
        if cancel.is_set():
            raise PreviewRenderError("cancelled")
        on_disk.folder(output.parent, mode=0o700)
        controlled_audio = (
            preserve_audio_gain
            or timeline.production_session_id is not None
            or any(
                effect.effect_id in {"audio.source", "audio.layers"}
                for track in timeline.tracks
                for item in track.items
                if isinstance(item, MediaClip)
                for effect in item.effects
            )
        )
        if audio is None and len(video.items) > self._BATCH_SIZE:
            self._render_batched(
                project_id, timeline, video, output, cancel, progress, preserve_audio_gain=controlled_audio
            )
            return

        opened = []
        try:
            command = [
                self.executable,
                "-hide_banner",
                "-loglevel",
                "error",
                "-filter_complex_threads",
                "2",
                "-y",
            ]
            filters: list[str] = []
            video_labels: list[str] = []
            audio_labels: list[str] = []
            video_inputs = []

            for clip_index, item in enumerate(video.items):
                assert isinstance(item, MediaClip)
                input_index, duration, source = self._add_input(command, opened, project_id, item)
                video_inputs.append((input_index, duration, source, item))
                stream = self._stream_index(
                    item.source.span.stream_index,
                    source.video_stream_indices,
                    "preview_video_stream_missing",
                )
                label = f"v{len(video_labels)}"
                following = video.items[clip_index + 1] if clip_index + 1 < len(video.items) else None
                sdr = hdr.of(source, stream)
                self.shot_filters(
                    filters, f"{input_index}:{stream}", duration, item, following, timeline, clip_index, sdr
                )
                video_labels.append(f"[{label}]")

            if audio is not None:
                for item in audio.items:
                    assert isinstance(item, MediaClip)
                    input_index, duration, source = self._add_input(command, opened, project_id, item)
                    stream = self._stream_index(
                        item.source.span.stream_index,
                        source.audio_stream_indices,
                        "preview_audio_stream_missing",
                    )
                    label = f"a{len(audio_labels)}"
                    filters.append(
                        f"[{input_index}:{stream}]atrim=duration={duration},"
                        "asetpts=PTS-STARTPTS,aresample=48000,"
                        f"aformat=sample_rates=48000:channel_layouts=stereo,apad,atrim=duration={Decimal(item.duration_frames) * timeline.frame_rate.denominator / timeline.frame_rate.numerator}[{label}]"
                    )
                    audio_labels.append(f"[{label}]")
            else:
                # A compiled rough cut may not yet have an editable audio track.
                # Keep the camera audio aligned with every video clip so the user
                # can still judge the cut. Silent source clips get matching silence.
                for input_index, duration, source, item in video_inputs:
                    label = f"a{len(audio_labels)}"
                    self._camera_sound(filters, input_index, duration, source, item, timeline, len(audio_labels))
                    audio_labels.append(f"[{label}]")

            filters.append(f"{''.join(video_labels)}concat=n={len(video_labels)}:v=1:a=0[vout]")
            timeline_duration = self._timeline_seconds(timeline)
            if audio_labels:
                filters.append(f"{''.join(audio_labels)}concat=n={len(audio_labels)}:v=0:a=1[asequence]")
                # Programme camera sound is a stem: automatic loudness makeup
                # here would undo explicit attenuation before the music mix.
                finishing = "alimiter=limit=0.841395:level=0" if controlled_audio else "loudnorm=I=-16:LRA=11:TP=-1.5"
                filters.append(f"[asequence]apad,atrim=duration={timeline_duration},{finishing}[aout]")
            else:
                filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={timeline_duration}[aout]")

            command.extend(
                [
                    "-filter_complex",
                    ";".join(filters),
                    "-map",
                    "[vout]",
                    "-map",
                    "[aout]",
                    *BARE,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-threads",
                    "4",
                    "-crf",
                    "24",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-b:a",
                    "320k" if self.quality is not None else "160k",
                    "-movflags",
                    "+faststart",
                    "-progress",
                    "pipe:1",
                    "-nostats",
                    str(output),
                ]
            )
            if self.master:
                position = command.index("libx264") - 1
                end = command.index("+faststart") + 1
                command[position:end] = [
                    "-c:v",
                    "prores_ks",
                    "-profile:v",
                    "3",
                    "-pix_fmt",
                    "yuv422p10le",
                    "-c:a",
                    "pcm_s16le",
                    "-ar",
                    "48000",
                ]
            elif self.quality is not None:
                position = command.index("libx264") - 1
                end = command.index("-crf") + 2
                command[position:end] = self.video_codec(intermediate=self._intermediate)
            elif self.hardware_acceleration and (hardware := encode_flags("8000k")):
                # libx264 and its settings give way to the graphics hardware's encoder at a fixed bitrate.
                position = command.index("libx264") - 1
                for option in ("-preset", "-crf"):
                    index = command.index(option)
                    del command[index : index + 2]
                command[position : position + 2] = hardware
            with tempfile.TemporaryFile() as errors:
                try:
                    process = self._popen(
                        command,
                        stdout=subprocess.PIPE,
                        stderr=errors,
                        text=True,
                        pass_fds=passed(tuple(item.descriptor for item in opened)),
                    )
                except FileNotFoundError as error:
                    raise PreviewRenderError("ffmpeg_unavailable") from error
                except OSError as error:
                    raise PreviewRenderError("ffmpeg_start_failed") from error
                assert process.stdout is not None
                terminated = False
                try:
                    for line in process.stdout:
                        if cancel.is_set() and not terminated:
                            process.terminate()
                            terminated = True
                        if line.startswith("out_time_ms="):
                            raw_micros = line.split("=", 1)[1].strip()
                            if not raw_micros.isdigit():
                                continue
                            micros = int(raw_micros)
                            progress(
                                min(
                                    0.99,
                                    micros / 1_000_000 / float(timeline_duration),
                                )
                            )
                finally:
                    close_stdout = getattr(process.stdout, "close", None)
                    if close_stdout is not None:
                        close_stdout()
                code = process.wait()
                if cancel.is_set():
                    raise PreviewRenderError("cancelled")
                if code != 0 or not output.is_file() or output.stat().st_size < 1:
                    raise PreviewRenderError("ffmpeg_render_failed", tail(errors))
                progress(1.0)
        finally:
            for item in opened:
                item.close()

    def shot_filters(self, filters, stream, duration, item, following, timeline, index, sdr="") -> None:
        """Adds the filters that turn one shot's footage into its frames of the film, ending in [v<index>].
        sdr: what hdr.of gives for the footage."""
        from .production_effects import grade_filters, mosaic_filters, transition_filters

        # The shot's pace is changed on the footage's own frames, before they are brought to the film's frame
        # rate: afterwards a faster part could only drop frames and a slower one repeat them. Fewer frames
        # are then scaled, too, when the footage has more of them than the film shows.
        filters.append(f"[{stream}]trim=duration={duration},setpts=PTS-STARTPTS[vraw{index}]")
        paced = self._retime_video(filters, f"vraw{index}", item, float(duration), index)
        rate = f"{timeline.frame_rate.numerator}/{timeline.frame_rate.denominator}"
        chain = f"[{paced}]fps={rate},{self.framed(item, item, timeline, sdr)}"
        chain += ",null" + grade_filters(item) + ",format=yuv420p"
        filters.append(f"{chain}[vstyled{index}]")
        shown = mosaic_filters(filters, f"vstyled{index}", item, timeline, index)
        # Source PTS and fps rounding can otherwise add a frame at a
        # cut and show the previous shot behind the next caption.
        # Footage that ends a few frames early holds its last one, so the shot always has every frame.
        frame_pad = Decimal(item.duration_frames) * timeline.frame_rate.denominator / timeline.frame_rate.numerator
        # A punch-in or push scales by a fraction, which leaves a sample aspect like 2073:2072
        # that concat refuses; every shot leaves with square pixels.
        filters.append(
            f"[{shown}]null{transition_filters(item, following, timeline)},"
            f"tpad=stop_mode=clone:stop_duration={frame_pad},trim=end_frame={item.duration_frames},"
            f"setpts=N*{timeline.frame_rate.denominator}/({timeline.frame_rate.numerator}*TB),setsar=1[v{index}]"
        )

    def _camera_sound(self, filters, input_index, duration, source, item, timeline, index) -> None:
        """Adds the filters for one shot's own sound, exactly as long as the shot, ending in [a<index>]."""
        length = Decimal(item.duration_frames) * timeline.frame_rate.denominator / timeline.frame_rate.numerator
        if source is None or not source.audio_stream_indices:
            filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={length:.6f}[a{index}]")
            return
        from .production_effects import camera_audio_filters

        filters.append(
            # Silence stands where the sound begins after its picture or has a hole: what follows would come early.
            f"[{input_index}:{source.audio_stream_indices[0]}]aresample=48000:async=1:min_hard_comp=0.005:first_pts=0,"
            f"atrim=duration={duration},"
            f"aformat=sample_rates=48000:channel_layouts=stereo[abase{index}]"
        )
        current = self._retime_audio(filters, f"abase{index}", item, float(duration), index)
        filters.append(
            f"[{current}]anull{camera_audio_filters(item)},apad,atrim=duration={length},asetpts=PTS-STARTPTS[a{index}]"
        )

    def shot_sound(self, filters, command, opened, project_id, item, timeline, index) -> None:
        """One shot's own sound with the footage it needs; a silenced shot's footage is not opened."""
        policy = next((e.parameters for e in item.effects if e.effect_id == "audio.source"), None)
        # Sound does not follow a changed speed: people would talk too fast, and nothing would match.
        if (policy is not None and policy["mode"] == "mute") or any(e.effect_id == "video.speed" for e in item.effects):
            self._camera_sound(filters, None, None, None, item, timeline, index)
            return
        source = self._open(project_id, item)
        opened.append(source)
        if source.audio_stream_indices:
            command += ["-vn", *self._range(item), "-i", ffmpeg_input(source.descriptor)]
            number = command.count("-i") - 1
            self._camera_sound(filters, number, self._span_seconds(item), source, item, timeline, index)
        else:
            self._camera_sound(filters, None, None, None, item, timeline, index)

    def _open(self, project_id, item):
        try:
            return self.media.open(project_id, item.source.span.version_id)
        except ProjectError as error:
            raise PreviewRenderError(error.code) from error

    def _span_seconds(self, item) -> str:
        return self._seconds(str(item.source.span.duration_pts), item.source.span.time_base)

    def _range(self, item) -> list[str]:
        start = self._seconds(item.source.span.start_pts, item.source.span.time_base)
        return ["-seek_timestamp", "1", "-ss", start, "-t", self._span_seconds(item), "-threads", "1"]

    def _add_input(self, command, opened, project_id: str, item: MediaClip):
        source = self._open(project_id, item)
        opened.append(source)
        duration = self._span_seconds(item)
        if self.hardware_acceleration:
            command.extend(decode_flags())
        command.extend([*self._range(item), "-i", ffmpeg_input(source.descriptor)])
        return len(opened) - 1, duration, source

    def _render_batched(
        self,
        project_id: str,
        timeline: EditTimeline,
        video: Track,
        output: Path,
        cancel: threading.Event,
        progress: Callable[[float], None],
        *,
        preserve_audio_gain: bool = False,
    ) -> None:
        total_frames = sum(item.duration_frames for item in video.items)
        completed_frames = 0
        with scratch.folder("clipen-preview", output.parent) as temporary:
            directory = Path(temporary)
            segments = []
            segment_frames = []
            for batch_index, offset in enumerate(range(0, len(video.items), self._BATCH_SIZE)):
                if cancel.is_set():
                    raise PreviewRenderError("cancelled")
                source_items = video.items[offset : offset + self._BATCH_SIZE]
                cursor = 0
                normalized_items = []
                for local_index, item in enumerate(source_items):
                    assert isinstance(item, MediaClip)
                    effects = item.effects
                    position = offset + local_index
                    if local_index == len(source_items) - 1 and position + 1 < len(video.items):
                        incoming = next(
                            (e for e in video.items[position + 1].effects if e.effect_id == "video.transition"), None
                        )
                        if incoming:
                            effects += (EffectRequest("video.transition_out", incoming.parameters),)
                    normalized_items.append(
                        MediaClip(
                            item.item_id,
                            cursor,
                            item.duration_frames,
                            item.source,
                            effects,
                        )
                    )
                    cursor += item.duration_frames
                batch = EditTimeline(
                    timeline.timeline_id,
                    timeline.project_id,
                    timeline.plan_id,
                    timeline.plan_revision,
                    timeline.plan_content_hash,
                    timeline.frame_rate,
                    timeline.width,
                    timeline.height,
                    cursor,
                    (Track("video-primary", TrackKind.VIDEO, tuple(normalized_items)),),
                    production_session_id=timeline.production_session_id,
                )
                segment = directory / f"segment-{batch_index:04d}.mp4"
                base = completed_frames

                def batch_progress(value: float, *, base=base, size=cursor) -> None:
                    progress(0.98 * (base + value * size) / total_frames)

                self._render_media(
                    project_id,
                    batch,
                    segment,
                    cancel,
                    batch_progress,
                    preserve_audio_gain=preserve_audio_gain,
                )
                segments.append(segment)
                segment_frames.append(batch.duration_frames)
                completed_frames += cursor
            from clipen.finishing.renderer import joined_durations

            self._concat_segments(segments, output, cancel, joined_durations(segment_frames, timeline.frame_rate))
        progress(1.0)

    def _concat_segments(
        self,
        segments: list[Path],
        output: Path,
        cancel: threading.Event,
        durations=None,
    ) -> None:
        manifest = segments[0].parent / "segments.txt"
        manifest.write_text(
            # AAC encoder padding may make a segment's container longer than
            # its video. Letting concat infer that duration inserts a timestamp
            # gap at each batch, changing avg_frame_rate despite correct frames.
            "".join(
                f"file '{segment.name}'\n" + (f"duration {durations[n]}\n" if durations is not None else "")
                for n, segment in enumerate(segments)
            ),
            encoding="utf-8",
        )
        command = [
            self.executable,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(manifest),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            *BARE,
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-nostats",
            str(output),
        ]
        with tempfile.TemporaryFile() as errors:
            try:
                process = self._popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=errors,
                    text=True,
                )
            except FileNotFoundError as error:
                raise PreviewRenderError("ffmpeg_unavailable") from error
            except OSError as error:
                raise PreviewRenderError("ffmpeg_start_failed") from error
            assert process.stdout is not None
            terminated = False
            try:
                for _line in process.stdout:
                    if cancel.is_set() and not terminated:
                        process.terminate()
                        terminated = True
            finally:
                close_stdout = getattr(process.stdout, "close", None)
                if close_stdout is not None:
                    close_stdout()
            code = process.wait()
            if cancel.is_set():
                raise PreviewRenderError("cancelled")
            if code != 0 or not output.is_file() or output.stat().st_size < 1:
                raise PreviewRenderError("ffmpeg_render_failed", tail(errors))

    @classmethod
    def framed(cls, item: MediaClip, shown: MediaClip, timeline: EditTimeline, sdr="") -> str:
        """The shot in the film's frame, then what brings it closer or moves it; shown is the shot with the effects
        to draw, item the one its framing is read from.

        A shot brought closer and held there is cut out of the footage's own size: 4K footage in a 1080 film stays
        as sharp at twice the size, where shrinking it first and enlarging it again would leave it soft."""
        held = []
        for effect in shown.effects:
            if effect.effect_id in {"video.slow_push", "video.motion"}:
                break
            if effect.effect_id in {"video.punch_in", "video.reframe"}:
                held.append(effect)
        closer = math.prod(cls._held_at(effect)[0] for effect in held)
        size = lambda scale: (round(timeline.width * scale / 2) * 2, round(timeline.height * scale / 2) * 2)
        chain = cls.fill_filter(item, timeline, size(closer)) + sdr
        for effect in held:
            scale, x, y = cls._held_at(effect)
            closer /= scale
            width, height = size(closer)
            chain += f",crop={width}:{height}:(iw-ow)*{x:.4f}:(ih-oh)*{y:.4f}"
        rest = replace(shown, effects=tuple(e for e in shown.effects if e not in held))
        return chain + cls._video_effect_filters(rest, timeline)

    @staticmethod
    def _held_at(effect) -> tuple[float, float, float]:
        """How much closer an effect holds the picture, and at which part of it."""
        p, within = effect.parameters, lambda value: min(1.0, max(0.0, float(value)))
        if effect.effect_id == "video.reframe":
            return 1.08, within(p.get("x", 0.5)), within(p.get("y", 0.5))
        scale = min(2.0, max(1.01, float(p.get("scale", 1.08))))
        return scale, within(p.get("center_x", 0.5)), within(p.get("center_y", 0.5))

    @staticmethod
    def fill_filter(item: MediaClip, timeline: EditTimeline, size=None) -> str:
        """Scale footage to cover the film's frame and crop the rest: footage of another shape (a landscape
        clip in a vertical film) keeps the part the shot's reframe points at, the middle unless the AI chose."""
        width, height = size or (timeline.width, timeline.height)
        frame = next((e.parameters for e in item.effects if e.effect_id == "video.reframe"), {})
        x = min(1.0, max(0.0, float(frame.get("x", 0.5))))
        y = min(1.0, max(0.0, float(frame.get("y", 0.5))))
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}:(iw-ow)*{x:.4f}:(ih-oh)*{y:.4f},setsar=1"
        )

    @staticmethod
    def _video_effect_filters(item: MediaClip, timeline: EditTimeline) -> str:
        """Map allowlisted semantic effects to bounded FFmpeg video filters."""

        filters = ""
        for effect in item.effects:
            parameters = effect.parameters
            if effect.effect_id in {"video.punch_in", "video.reframe"}:
                scale, x, y = FfmpegPreviewRenderer._held_at(effect)
                filters += (
                    f",scale=iw*{scale:.4f}:ih*{scale:.4f},"
                    f"crop={timeline.width}:{timeline.height}:(iw-ow)*{x:.4f}:(ih-oh)*{y:.4f}"
                )
            elif effect.effect_id == "video.slow_push":
                start = min(2.0, max(1.0, float(parameters.get("scale_from", 1.0))))
                end = min(2.0, max(1.0, float(parameters.get("scale_to", 1.08))))
                frames = max(1, item.duration_frames - 1)
                filters += camera_filter([(0, start, 0.5, 0.5, 0.0), (frames, end, 0.5, 0.5, 0.0)], timeline)
            elif effect.effect_id == "video.motion":
                filters += moving(parameters, item.duration_frames, timeline)
        return filters

    @classmethod
    def _retime_video(
        cls,
        filters: list[str],
        source_label: str,
        item: MediaClip,
        duration: float,
        index: int,
    ) -> str:
        from .pace import filter_for, rate

        if paced := filter_for(item, duration / float(rate(item))):
            filters.append(f"[{source_label}]{paced}[vr{index}out]")
            return f"vr{index}out"
        profile = cls._speed_profile(item)
        if profile is None:
            return source_label
        outside_rate, center_rate = profile
        first_end, center_end = duration * 0.4, duration * 0.6
        filters.append(f"[{source_label}]split=3[vr{index}a][vr{index}b][vr{index}c]")
        filters.extend(
            (
                f"[vr{index}a]trim=start=0:end={first_end:.6f},setpts=(PTS-STARTPTS)/{outside_rate:.6f}[vr{index}ao]",
                f"[vr{index}b]trim=start={first_end:.6f}:end={center_end:.6f},"
                f"setpts=(PTS-STARTPTS)/{center_rate:.6f}[vr{index}bo]",
                f"[vr{index}c]trim=start={center_end:.6f}:end={duration:.6f},"
                f"setpts=(PTS-STARTPTS)/{outside_rate:.6f}[vr{index}co]",
                f"[vr{index}ao][vr{index}bo][vr{index}co]concat=n=3:v=1:a=0[vr{index}out]",
            )
        )
        return f"vr{index}out"

    @classmethod
    def _retime_audio(
        cls,
        filters: list[str],
        source_label: str,
        item: MediaClip,
        duration: float,
        index: int,
    ) -> str:
        profile = cls._speed_profile(item)
        if profile is None:
            return source_label
        outside_rate, center_rate = profile
        first_end, center_end = duration * 0.4, duration * 0.6
        outside_tempo = cls._atempo(outside_rate)
        center_tempo = cls._atempo(center_rate)
        filters.append(f"[{source_label}]asplit=3[ar{index}a][ar{index}b][ar{index}c]")
        filters.extend(
            (
                f"[ar{index}a]atrim=start=0:end={first_end:.6f},asetpts=PTS-STARTPTS,{outside_tempo}[ar{index}ao]",
                f"[ar{index}b]atrim=start={first_end:.6f}:end={center_end:.6f},"
                f"asetpts=PTS-STARTPTS,{center_tempo}[ar{index}bo]",
                f"[ar{index}c]atrim=start={center_end:.6f}:end={duration:.6f},"
                f"asetpts=PTS-STARTPTS,{outside_tempo}[ar{index}co]",
                f"[ar{index}ao][ar{index}bo][ar{index}co]concat=n=3:v=0:a=1[ar{index}out]",
            )
        )
        return f"ar{index}out"

    @staticmethod
    def _speed_profile(item: MediaClip) -> tuple[float, float] | None:
        effect = next(
            (value for value in item.effects if value.effect_id == "video.speed_ramp"),
            None,
        )
        if effect is None:
            return None
        center_rate = min(4.0, max(0.25, float(effect.parameters.get("rate", 1.25))))
        if abs(center_rate - 1.0) < 0.001:
            return None
        # The center 20% receives the requested rate. The two outer 40%
        # sections compensate evenly so the clip keeps its exact timeline
        # duration and remains aligned with every following edit.
        outside_rate = 0.8 / (1.0 - 0.2 / center_rate)
        return outside_rate, center_rate

    @staticmethod
    def _atempo(rate: float) -> str:
        values = []
        remaining = rate
        while remaining < 0.5:
            values.append(0.5)
            remaining /= 0.5
        while remaining > 2.0:
            values.append(2.0)
            remaining /= 2.0
        values.append(remaining)
        return ",".join(f"atempo={value:.6f}" for value in values)

    @staticmethod
    def _stream_index(requested: int, available: tuple[int, ...], error: str) -> int:
        if requested in available:
            return requested
        if available:
            return available[0]
        raise PreviewRenderError(error)

    @staticmethod
    def _timeline_seconds(timeline: EditTimeline) -> Decimal:
        return (
            Decimal(timeline.duration_frames)
            * Decimal(timeline.frame_rate.denominator)
            / Decimal(timeline.frame_rate.numerator)
        )

    @staticmethod
    def _seconds(pts: str, time_base) -> str:
        value = Decimal(pts) * Decimal(time_base.numerator) / Decimal(time_base.denominator)
        return format(value.quantize(Decimal("0.000001")), "f")
