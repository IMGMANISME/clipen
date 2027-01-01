"""A film made a shot at a time, so a change is redrawn only where it shows.

The whole film used to be encoded twice for every preview: the cut, then the graphics and captions over all of it,
one step after the other. Changing one title or one shot of a minute-long film took 48 to 69 s of the 123 s the
first render took. Here each shot is its own file, made beside the others and kept under what it is made of; the
graphics are laid only over the shots they show on; and the film is those files put end to end without encoding
again.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from decimal import Decimal
from pathlib import Path

from clipen import on_disk, post
from clipen.domain import TrackKind
from clipen.media.handles import passed
from clipen.media.outputs import BARE
from clipen.painting import EXACT, is_painting, painted_items
from clipen.painting.drawing import PaintingError
from clipen.painting.film import item_frames as painting_frames

from . import between, blending, hdr, scratch
from .hardware import encode_flags
from .stage import set_stage

# Bumped when the same edit would come out as a different picture, so kept shots are made again.
_VERSION = 5
# How a painted passage meets the film: it is the picture while it lasts.
PAINTED = "painted"
# Kept shots of one project: the least recently used go once they take more than this.
KEEP_BYTES = 2 * 1024**3
# How many pixels the shorter side of a drawn shot has in a working preview; the player shows it no larger.
PREVIEW_SIDE = 540
# ffmpeg is itself threaded; half the processors' worth of shots at once keeps all of them busy.
WORKERS = max(2, min(6, (os.cpu_count() or 4) // 2))


def fits(timeline) -> bool:
    """Whether the film can be made shot by shot: one row of footage carrying its own sound."""
    video = [t for t in timeline.tracks if t.kind is TrackKind.VIDEO and t.items]
    audio = [t for t in timeline.tracks if t.kind is TrackKind.AUDIO and t.items]
    return timeline.production_session_id is not None and len(video) == 1 and not audio


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]


class HardwareRefused(Exception):
    """The graphics hardware did not make a shot whole."""

    def __init__(self, shot, error=None):
        super().__init__(f"shot {shot}: {error or 'frames missing'}")
        self.details = getattr(error, "details", "")


class ShotFilm:
    def __init__(self, renderer, project_id, timeline, work, cancel, styles=None):
        self.renderer, self.project_id, self.timeline = renderer, project_id, timeline
        self.work, self.cancel = Path(work), cancel
        self.items = next(t for t in timeline.tracks if t.kind is TrackKind.VIDEO).items
        self.painted = painted_items(timeline)
        self.titles = [
            i
            for t in timeline.tracks
            if t.kind is TrackKind.TITLE
            for i in t.items
            if i not in self.painted and not post.is_drawn(i)
        ]
        self.recipe = None
        if post.used(timeline):
            from clipen.post.recipe import Recipe

            self.recipe = Recipe(renderer, project_id, timeline, styles or {}, cancel)
        projects = getattr(renderer.media, "projects", None)
        # Working previews keep their shots; an export's are large and made once.
        keep = projects is not None and renderer.quality is None and not renderer.master
        self.folder = projects.root / project_id / "previews" / "media-cache" / "shots" if keep else self.work / "shots"
        on_disk.folder(self.folder, mode=0o700)
        self._rows = None
        self.used = set()

    # Encoding

    def _codec(self, intermediate) -> list[str]:
        renderer = self.renderer
        if renderer.quality is not None:
            return renderer.video_codec(intermediate=intermediate)
        if renderer.hardware_acceleration and (flags := encode_flags("10000k")):
            return flags
        # Without B-frames every shot starts at its first frame, so the shots meet with nothing between them.
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-bf", "0", "-threads", "3"] + [
            *("-pix_fmt", "yuv420p")
        ]

    def _encode(self, build, target, intermediate, timeout, n):
        """Runs build(codec) into target, shot n of the film.

        Only a file with all its frames is kept: a kept one is used again and again, so a short one would spoil
        every later render the same way. When the graphics hardware refuses, or leaves frames out, the whole film
        is made without it (see render): shots from two encoders do not join exactly. In software a shot that is
        still short holds its last picture for what is missing, since no change to the edit would bring it back."""
        from clipen import errorlog
        from clipen.finishing.audio import run_process
        from clipen.projects import ProjectError

        frames, codec = self.items[n].duration_frames, self._codec(intermediate)
        partial = target.with_name(f".{target.stem}-{threading.get_ident()}.part.mp4")
        padded = partial.with_name(f"{partial.name[: -len('.part.mp4')]}.held.part.mp4")
        try:
            try:
                command, files = build(codec)
                run_process([*command, str(partial)], self.cancel, pass_fds=passed(tuple(files)), timeout=timeout)
                found = self._frames(partial)
                if found == (frames, frames):
                    os.replace(partial, target)
                    return
                said = f"shot {n + 1} of {len(self.items)}: {found[0]} frames written, {found[1]} read, {frames} asked"
                errorlog.note(f"{said}; encoder {codec[1]}", details=" ".join(command))
                if not found[1]:
                    raise ProjectError(
                        "shot_frames_missing",
                        f"第 {n + 1} 顆鏡頭沒有做出畫面（{codec[1]}，要 {frames} 格）。",
                        status_code=409,
                    )
            except ProjectError as error:
                if self.cancel.is_set() or not self.renderer.hardware_acceleration:
                    error.details = f"shot {n + 1}, encoder {codec[1]}: {getattr(error, 'details', '')}"
                    raise
                raise HardwareRefused(n + 1, error) from error
            if self.renderer.hardware_acceleration:
                raise HardwareRefused(n + 1)
            hold = f"tpad=stop_mode=clone:stop={frames},trim=end_frame={frames},setpts=N/({self._rate()}*TB)"
            command = [*self._head(), "-i", str(partial), "-vf", hold, *self._shape(frames, codec)]
            run_process([*command, str(padded)], self.cancel, timeout=timeout)
            os.replace(padded, target)
        finally:
            partial.unlink(missing_ok=True)
            padded.unlink(missing_ok=True)

    def _patience(self, seconds) -> int:
        """How long one shot may take to be made before it counts as stuck: a slow, fine 4K encode beside others on
        an old computer takes minutes for each second."""
        finer = self.timeline.width * self.timeline.height / (1920 * 1080)
        return max(300, round(float(seconds) * 90 * max(1.0, finer)))

    def _frames(self, path) -> tuple[int, int]:
        """How many frames the file says it has, and how many a player reads from it: one it marks to be skipped is
        counted in the first, and is lost when the shots are joined."""
        from clipen.finishing.audio import run_process

        command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames"]
        command += ["-show_entries", "stream=nb_frames,nb_read_frames", "-of", "json", str(path)]
        streams = json.loads(run_process(command, self.cancel, timeout=300)).get("streams") or [{}]
        count = [streams[0].get(name) for name in ("nb_frames", "nb_read_frames")]
        return tuple(int(value) if str(value).isdigit() else 0 for value in count)

    def _rate(self) -> str:
        rate = self.timeline.frame_rate
        return f"{rate.numerator}/{rate.denominator}"

    def _shape(self, frames, codec):
        return ["-an", *BARE, "-frames:v", str(frames), "-r", self._rate(), *codec, "-video_track_timescale", "90000"]

    def _head(self):
        return [self.renderer.executable, "-v", "error", "-nostdin", "-y", "-filter_complex_threads", "2"]

    def _tail(self, item, codec):
        return ["-map", "[v]", *self._shape(item.duration_frames, codec)]

    # The picture of each shot

    def _beside(self, n):
        """The next shot, whose way of coming in also shows at the end of this one."""
        return self.items[n + 1] if n + 1 < len(self.items) else None

    def _shot_key(self, n):
        item, following = self.items[n], self._beside(n)
        transition = (
            next((e.parameters for e in following.effects if e.effect_id == "video.transition"), None)
            if following
            else None
        )
        # A dissolve shows footage of the shot on its other side.
        dissolves = [
            self._payload(self.items[other]) for into, other in ((n, n - 1), (n + 1, n + 1)) if self._dissolves(into)
        ]
        return _digest(
            [
                _VERSION,
                self._payload(item),
                # Slowed shots are drawn with the frames between their footage's own (see between.py).
                *(["timed"] if any(e.effect_id == "video.speed" for e in item.effects) else []),
                transition,
                dissolves,
                [
                    self.timeline.width,
                    self.timeline.height,
                    self.timeline.frame_rate.numerator,
                    self.timeline.frame_rate.denominator,
                ],
                self._codec(True),
            ]
        )

    @staticmethod
    def _payload(item):
        value = item.to_payload()
        # Where the shot stands, its name and its sound do not change its picture.
        value.pop("item_id", None), value.pop("start_frame", None)
        value["effects"] = [e for e in value.get("effects") or () if str(e.get("effect_id", "")).startswith("video.")]
        return value

    def _dissolves(self, n):
        from .production_effects import dissolve_frames

        return dissolve_frames(self.items[n]) if 0 < n < len(self.items) else 0

    def _draw_shot(self, n, target):
        item, renderer = self.items[n], self.renderer
        opened, timed = [], None
        try:
            # Slowed below what its footage has frames for: they are made first, and the shot is drawn from them.
            footage_rate, film_rate = self._footage_rate(item), self.timeline.frame_rate
            if between.wanted(item, footage_rate, film_rate.numerator / film_rate.denominator):
                timed = target.with_name(f".{target.stem}-{threading.get_ident()}.timed.mp4")
                stream_of = lambda source: renderer._stream_index(
                    item.source.span.stream_index, source.video_stream_indices, "preview_video_stream_missing"
                )
                between.make(
                    renderer, self.project_id, item, self.timeline, footage_rate, stream_of, timed, self.cancel
                )

            def build(codec):
                for source in opened:
                    source.close()
                opened.clear()
                command, filters = self._head(), []
                if timed is not None:
                    command += ["-i", str(timed)]
                    length = item.duration_frames * film_rate.denominator / film_rate.numerator
                    renderer.shot_filters(
                        filters, "0:0", f"{length:.6f}", between.plain(item), self._beside(n), self.timeline, 0
                    )
                    label = self._dissolve(filters, command, opened, n, "v0", 1)
                    filters.append(f"[{label}]null[v]")
                    command += ["-filter_complex", ";".join(filters), *self._tail(item, codec)]
                    return command, [source.descriptor for source in opened]
                index, duration, source = renderer._add_input(command, opened, self.project_id, item)
                stream = renderer._stream_index(
                    item.source.span.stream_index, source.video_stream_indices, "preview_video_stream_missing"
                )
                sdr = hdr.of(source, stream)
                renderer.shot_filters(
                    filters, f"{index}:{stream}", duration, item, self._beside(n), self.timeline, 0, sdr
                )
                label = self._dissolve(filters, command, opened, n, "v0")
                filters.append(f"[{label}]null[v]")
                command += ["-filter_complex", ";".join(filters), *self._tail(item, codec)]
                return command, [source.descriptor for source in opened]

            seconds = item.duration_frames * self.timeline.frame_rate.denominator / self.timeline.frame_rate.numerator
            self._encode(build, target, True, self._patience(seconds), n)
        finally:
            for source in opened:
                source.close()
            if timed is not None:
                timed.unlink(missing_ok=True)

    def _footage_rate(self, item):
        """How many frames a second the shot's footage has, or None."""
        from clipen.editing.production_media import source_rows
        from clipen.painting.footage import true_rate

        if not any(e.effect_id == "video.speed" for e in item.effects):
            return None
        span = item.source.span
        rates = {
            (r["version_id"], r["stream_index"]): r.get("frame_rate")
            for r in source_rows(self.renderer.media.projects, self.project_id)
        }
        rate = rates.get((span.version_id, span.stream_index))
        return true_rate(float(rate)) if rate else None

    def _dissolve(self, filters, command, opened, n, label, before=0):
        """Lays the neighbour's footage over the half of a dissolve that falls in this shot. The outgoing shot goes
        on, and the incoming one starts early, on footage the cut left out; where there is none, the frame at the
        cut is held."""
        for into, other, mine in ((n, n - 1, "in"), (n + 1, n + 1, "out")):
            frames = self._dissolves(into)
            if not frames:
                continue
            half = frames - frames // 2 if mine == "in" else frames // 2
            half = min(half, self.items[n].duration_frames)
            if half < 1:
                continue
            label = self._mix(filters, command, opened, n, other, frames, half, mine, label, before)
        return label

    def _footage_bounds(self, item):
        """Where the shot's whole footage starts and ends, in its own time units."""
        from clipen.editing.production_media import source_rows

        span = item.source.span
        if self._rows is None:
            self._rows = {
                (r["version_id"], r["stream_index"]): (int(r["start_pts"]), int(r["end_pts"]))
                for r in source_rows(self.renderer.media.projects, self.project_id)
            }
        return self._rows.get((span.version_id, span.stream_index), (int(span.start_pts), int(span.end_pts)))

    def _mix(self, filters, command, opened, n, other, frames, half, mine, label, before=0):
        from .production_effects import handle

        renderer, rate = self.renderer, self.timeline.frame_rate
        neighbour, held = handle(
            self.items[other],
            half,
            "after" if mine == "in" else "before",
            rate,
            self._footage_bounds(self.items[other]),
        )
        index, duration, source = renderer._add_input(command, opened, self.project_id, neighbour)
        index += before
        stream = renderer._stream_index(
            neighbour.source.span.stream_index, source.video_stream_indices, "preview_video_stream_missing"
        )
        slot = 1 if mine == "in" else 2
        sdr = hdr.of(source, stream)
        renderer.shot_filters(filters, f"{index}:{stream}", duration, neighbour, None, self.timeline, slot, sdr)
        clock = f"settb={rate.denominator}/{rate.numerator},setpts=N"
        # Footage that runs out holds its frame nearest the cut's far side.
        end = "stop" if mine == "in" else "start"
        hold = f",tpad={end}={held}:{end}_mode=clone" if held else ""
        seconds = frames * rate.denominator / rate.numerator
        # The other shot lies over this one and gives way, or takes over, by the frame; the cut is half way.
        begun = frames // 2 if mine == "in" else 0
        first = 0 if mine == "in" else self.items[n].duration_frames - half
        filters.append(
            f"[v{slot}]null{hold},{clock}+{begun},format=yuva420p,"
            f"fade=t={'out' if mine == 'in' else 'in'}:st=0:d={seconds:.6f}:alpha=1,{clock}+{first}[beside{slot}]"
        )
        filters.append(f"[{label}]{clock}[own{slot}]")
        filters.append(f"[own{slot}][beside{slot}]overlay=eof_action=pass:format=yuv420[dissolved{slot}]")
        return f"dissolved{slot}"

    # Graphics and captions over a shot

    def _layers(self, styles, report):
        """Each title item as (item, one picture's path per frame of it, offset, how it meets the film, its key)."""
        from . import custom_components
        from .titles import TitleCardRenderer, TitleRenderError

        captions, graphics, plain = [], [], []
        for item in self.titles:
            profile = styles.get(item.style_id, {})
            design = styles.get(profile.get("design") or "") if profile.get("kind") == "program_subtitle" else None
            if design:
                captions.append((item, design, profile))
            elif profile.get("kind") == "program_component":
                graphics.append((item, profile))
            else:
                plain.append((item, profile))
        if captions:
            set_stage(f"畫字幕 {len(captions)} 句")
            custom_components.draw_captions(self.timeline, captions, self.cancel, lambda v: report(0.25 * v))
        layers = {}
        for item, design, profile in captions:
            page = custom_components.caption_profile(
                design, item.text, profile.get("emphasis", ()), profile.get("delivery", "dialogue")
            )
            moments = [
                custom_components.caption_frame(design, item.duration_frames, n) for n in range(item.duration_frames)
            ]
            paths = custom_components.frames(self.timeline, item, page, moments, self.cancel)
            layers[item.item_id] = (item, [paths[n] for n in moments], (0, 0), "normal")
        if graphics:
            set_stage(f"製作畫面效果 0/{len(graphics)}")

            def drawn(count):
                set_stage(f"製作畫面效果 {count}/{len(graphics)}")
                report(0.25 + 0.75 * count / len(graphics))

            drawable = [(i, p) for i, p in graphics if custom_components.is_custom(p)]
            for (item, profile), paths in zip(
                drawable, custom_components.draw_together(self.timeline, drawable, self.cancel, drawn)
            ):
                layers[item.item_id] = (
                    item,
                    paths,
                    custom_components._offset(self.timeline, profile),
                    blending.blend_of(profile),
                )
        if plain:
            # Text of older films, drawn by Clipen itself.
            from PIL import Image, ImageDraw, ImageFont

            font = TitleCardRenderer._font_path()
            if font is None:
                raise TitleRenderError("preview_title_font_missing")
            cards = TitleCardRenderer(styles)
            from .program_subtitles import animation_boundaries

            for number, (item, profile) in enumerate(plain):
                turns = {0}
                if profile.get("kind") == "program_subtitle":
                    turns |= {b - item.start_frame for b in animation_boundaries(item)}
                shown, paths = None, []
                for n in range(item.duration_frames):
                    if n in turns or shown is None:
                        image = Image.new("RGBA", (self.timeline.width, self.timeline.height), (0, 0, 0, 0))
                        cards._draw_card(ImageDraw.Draw(image), ImageFont, font, self.timeline, item, n)
                        shown = self.work / f"card-{number}-{n}.png"
                        image.save(shown, compress_level=1)
                    paths.append(shown)
                layers[item.item_id] = (item, paths, (0, 0), "normal")
        return [layers[i.item_id] for i in self.titles if i.item_id in layers]

    def _over(self, n, layers):
        """The layers showing during shot n, as (its first frame in the shot, its pictures there, offset, blend)."""
        shot = self.items[n]
        start, end = shot.start_frame, shot.start_frame + shot.duration_frames
        found = []
        for item, paths, offset, blend in layers:
            a, b = max(start, item.start_frame), min(end, item.start_frame + item.duration_frames)
            if a < b:
                found.append((a - start, paths[a - item.start_frame : b - item.start_frame], offset, blend))
        return found

    @staticmethod
    def _picture_name(path):
        # A page's frames are kept under what they are made of; a card's own picture says what it is.
        return (
            f"{path.parent.name}/{path.name}"
            if path.parent.name != "" and not path.name.startswith("card-")
            else (hashlib.sha256(path.read_bytes()).hexdigest())
        )

    def _with_alpha(self, path):
        """The same picture in the one format every picture of a layer must have. The browser leaves the alpha out
        of a page that covers the whole frame, and FFmpeg starts its filters over when the format changes on the
        way, which lost every frame of the shot from there on."""
        with path.open("rb") as stream:
            head = stream.read(26)
        # A PNG's header: how many bits a channel has, and which channels there are (6 is colour with alpha).
        if head[:4] != b"\x89PNG" or head[24:26] == b"\x08\x06":
            return path
        from PIL import Image

        target = self.work / f"rgba-{hashlib.sha256(str(path).encode()).hexdigest()[:24]}.png"
        if not target.is_file():
            partial = target.with_suffix(f".{threading.get_ident()}.tmp")
            with Image.open(path) as image:
                image.convert("RGBA").save(partial, "PNG", compress_level=1)
            os.replace(partial, target)
        return target

    def _lay_over(self, base, over, n, target, name, intermediate=False):
        item = self.items[n]
        rate = self.timeline.frame_rate
        clock = f"settb={rate.denominator}/{rate.numerator},setpts=N"

        def build(codec):
            command, filters = [*self._head(), "-i", str(base)], [f"[0:v]{clock}[film0]"]
            film = "film0"
            for k, (first, paths, (dx, dy), blend) in enumerate(over, 1):
                runs = []
                for path in paths:
                    if runs and runs[-1][0] == path:
                        runs[-1][1] += 1
                    else:
                        runs.append([path, 1])
                manifest = self.work / f"{name}-{threading.get_ident()}-{k}.ffconcat"
                kept = {path: self._with_alpha(path) for path, _ in runs}
                quoted = [str(kept[path]).replace("\\", "/").replace("'", "'\\''") for path, _ in runs]
                manifest.write_text(
                    "ffconcat version 1.0\n" + "".join(f"file '{q}'\nduration 1\n" for q in quoted), encoding="utf-8"
                )
                command += ["-f", "concat", "-safe", "0", "-i", str(manifest)]
                # A picture that stays holds until the next one is due.
                longer = "".join(f"+gt(N\\,{r})*{count - 1}" for r, (_, count) in enumerate(runs) if count > 1)
                during = (
                    f"enable='between(t*{rate.numerator}/{rate.denominator},{first - 0.5},{first + len(paths) - 0.5})'"
                )
                if blend == PAINTED:
                    # The painting's frames were taken from the film as BT.709 pictures and go back the same way.
                    filters.append(
                        f"[{k}:v]scale=in_color_matrix=bt601:in_range=full:out_color_matrix=bt709:out_range=tv:{EXACT},"
                        f"format=yuv420p,setsar=1,{clock}+{first}{longer}[layer{k}]"
                    )
                    filters.append(f"[{film}][layer{k}]overlay=eof_action=pass:format=yuv420:{during}[film{k}]")
                    film = f"film{k}"
                    continue
                filters.append(f"[{k}:v]format=rgba,{clock}+{first}{longer}[layer{k}]")
                filters += blending.filters(
                    film,
                    f"layer{k}",
                    k,
                    blend,
                    self.timeline.width,
                    self.timeline.height,
                    f"{rate.numerator}/{rate.denominator}",
                    clock,
                    (dx, dy),
                    during,
                )
                film = f"film{k}"
            filters.append(f"[{film}]format=yuv420p[v]")
            return [*command, "-filter_complex", ";".join(filters), *self._tail(item, codec)], []

        seconds = item.duration_frames * rate.denominator / rate.numerator
        self._encode(build, target, intermediate, self._patience(seconds), n)

    # Putting it together

    def _together(self, jobs, report):
        """Runs jobs side by side, saying how many are done; the first failure stops the rest."""
        if not jobs:
            return
        done = 0
        with ThreadPoolExecutor(min(WORKERS, len(jobs))) as pool:
            waiting = {pool.submit(job) for job in jobs}
            try:
                while waiting:
                    finished, waiting = wait(waiting, timeout=0.5, return_when=FIRST_COMPLETED)
                    for future in finished:
                        future.result()
                        done += 1
                    # Also where a cancel is noticed while long shots are under way.
                    report(done / len(jobs))
            except BaseException:
                for future in waiting:
                    future.cancel()
                raise

    # What is done to the picture after the cut

    @property
    def scale(self) -> float:
        """How large such shots are drawn, against the film: a working preview small, for a fraction of the time."""
        if self.renderer.quality is not None or self.renderer.master:
            return 1.0
        return min(1.0, PREVIEW_SIDE / min(self.timeline.width, self.timeline.height))

    def _draw_posted(self, wanted, report):
        """Draws the shots something was done to: {number: (where to, what the engine is told, its footage)}."""
        from clipen.post.crew import Crew, hands
        from clipen.post.recipe import fonts
        from clipen.post.ways import Unclear

        timeline, scale = self.timeline, self.scale
        W, H = (round(v * scale / 2) * 2 for v in (timeline.width, timeline.height))
        faces, total, done = fonts(), sum(self.items[n].duration_frames for n in wanted), 0
        with Crew(hands(W * H), self.cancel) as crew:
            for count, (n, (target, said, clips)) in enumerate(wanted.items(), 1):
                set_stage(f"製作後製畫面 {count}/{len(wanted)}")
                frames = self.items[n].duration_frames
                raw = target.with_name(f".{target.stem}-{threading.get_ident()}.raw.mp4")
                try:
                    self.recipe.ready(said, clips)
                    film = crew.film(said, faces)
                    made = crew.draw([(film, k) for k in range(frames)], scale)
                    done = self._write_raw(raw, (W, H), made, lambda k, done=done: report((done + k) / total), done)
                    self._encode(
                        self._from_raw(raw, n), target, True, self._patience(frames / float(self.recipe.rate)), n
                    )
                except Unclear as error:
                    from clipen.projects import ProjectError

                    raise ProjectError(
                        "post_unclear", f"第 {n + 1} 顆鏡頭的後製設定做不出來：{error}", status_code=409
                    ) from error
                finally:
                    raw.unlink(missing_ok=True)

    def _write_raw(self, target, size, pictures, report, done):
        import subprocess

        command = [self.renderer.executable, "-v", "error", "-nostats", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24"]
        command += ["-s", f"{size[0]}x{size[1]}", "-r", self._rate(), "-i", "-", "-an", "-vf"]
        # Without its name beside it a player has to guess the matrix, and red turns pink where it guesses wrong.
        named = "setparams=range=limited:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
        command += [f"scale=out_color_matrix=bt709:out_range=tv:{EXACT},format=yuv444p,{named}", "-c:v", "libx264"]
        command += ["-preset", "ultrafast", "-qp", "4", "-bf", "0", str(target)]
        writer = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for k, picture in enumerate(pictures, 1):
                writer.stdin.write(picture)
                report(k)
            writer.stdin.close()
            failed = writer.stderr.read()
            if writer.wait(timeout=600):
                raise PaintingError("後製畫面存不下來。" + failed.decode(errors="replace")[:200], "post_draw_failed")
        finally:
            if writer.poll() is None:
                writer.kill()
            writer.wait()
            writer.stderr.close()
        return done + k

    def _from_raw(self, raw, n):
        timeline = self.timeline
        filters = f"[0:v]scale={timeline.width}:{timeline.height}:flags=lanczos+accurate_rnd,setsar=1,format=yuv420p[v]"

        def build(codec):
            return [*self._head(), "-i", str(raw), "-filter_complex", filters, *self._tail(self.items[n], codec)], []

        return build

    def pictures(self, report):
        """One file per shot, without its graphics; those made before are used again."""
        set_stage("剪接畫面")
        posted, wanted = sorted(self.recipe.posted) if self.recipe else [], {}
        for n in posted:
            said, clips = self.recipe.film(n, self.scale)
            wanted[n] = (
                self.folder / f"{_digest([self.recipe.key(said, self.scale), self._codec(True)])}.mp4",
                said,
                clips,
            )
        targets = [
            wanted[n][0] if n in wanted else self.folder / f"{self._shot_key(n)}.mp4" for n in range(len(self.items))
        ]
        self.used.update(targets)
        todo = {n: one for n, one in wanted.items() if not one[0].is_file()}
        # Drawing takes far longer than cutting.
        share = 0.1 if todo else 1.0
        missing = {}
        for n, target in enumerate(targets):
            if target.is_file():
                os.utime(target)
            elif n not in wanted:
                missing.setdefault(target, n)
        self._together(
            [lambda n=n, target=target: self._draw_shot(n, target) for target, n in missing.items()],
            lambda v: report(share * v),
        )
        if todo:
            self._draw_posted(todo, lambda v: report(share + (1 - share) * v))
        return targets

    def with_paintings(self, pictures, styles, report):
        """The shots with the passages the AI painted in place of their own picture; other shots stay as they are."""
        layers = []
        for number, item in enumerate(self.painted, 1):
            set_stage(f"畫 AI 自己畫的畫面 {number}/{len(self.painted)}")
            profile = styles.get(item.style_id) or {}
            if not is_painting(profile):
                raise PaintingError("這段畫面的畫法不見了，請刪掉它再重畫。", "painting_missing")
            frames = painting_frames(self.renderer, self.project_id, self.timeline, item, profile, self.cancel)
            layers.append((item, frames, (0, 0), PAINTED))
            report(0.8 * number / len(self.painted))
        found, jobs = list(pictures), {}
        for n, picture in enumerate(pictures):
            over = self._over(n, layers)
            if not over:
                continue
            names = [(first, [p.name for p in paths]) for first, paths, *_ in over]
            target = self.folder / f"{_digest([_VERSION, PAINTED, picture.stem, names, self._codec(True)])}.mp4"
            found[n] = target
            self.used.add(target)
            if target.is_file():
                os.utime(target)
            else:
                jobs.setdefault(target, (picture, over, n, target, f"painted-{n}", True))
        self._together([lambda a=a: self._lay_over(*a) for a in jobs.values()], lambda v: report(0.8 + 0.2 * v))
        return found

    def with_graphics(self, pictures, styles, report):
        """Each shot with what shows over it; a shot nothing shows over is the file it already was."""
        layers = self._layers(styles, lambda v: report(0.6 * v))
        set_stage("把字幕與畫面效果疊上影片")
        # An export's shots are kept near lossless until they carry their graphics, so each is encoded at the end.
        finish = self.renderer.quality is not None
        finals, jobs = [], {}
        for n, picture in enumerate(pictures):
            over = self._over(n, layers)
            if not over and not finish:
                finals.append(picture)
                continue
            names = [
                (first, [self._picture_name(p) for p in paths], offset, blend) for first, paths, offset, blend in over
            ]
            target = self.folder / f"{_digest([_VERSION, picture.stem, names, self._codec(False)])}.mp4"
            finals.append(target)
            self.used.add(target)
            if target.is_file():
                os.utime(target)
            else:
                jobs.setdefault(target, (picture, over, n, target, f"over-{n}"))
        self._together([lambda a=a: self._lay_over(*a) for a in jobs.values()], lambda v: report(0.6 + 0.4 * v))
        return finals

    def sound(self, output):
        """The camera sound of the whole film as one file; a silenced shot's footage is not read at all."""
        import wave

        from clipen.finishing.audio import patience, run_process

        renderer, rate = self.renderer, self.timeline.frame_rate
        limit = patience(Decimal(self.timeline.duration_frames) * rate.denominator / rate.numerator, least=600)
        parts = []
        size = 12
        for start in range(0, len(self.items), size):
            group = self.items[start : start + size]
            opened, filters, labels = [], [], []
            command = [renderer.executable, "-v", "error", "-nostdin", "-y"]
            try:
                for k, item in enumerate(group):
                    renderer.shot_sound(filters, command, opened, self.project_id, item, self.timeline, k)
                    labels.append(f"[a{k}]")
                filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[out]")
                part = self.work / f"sound-{start}.wav"
                command += [
                    "-filter_complex",
                    ";".join(filters),
                    "-map",
                    "[out]",
                    "-c:a",
                    "pcm_s16le",
                    "-ar",
                    "48000",
                    str(part),
                ]
                files = passed(tuple(s.descriptor for s in opened))
                run_process(command, self.cancel, pass_fds=files, timeout=limit)
                parts.append(part)
            finally:
                for source in opened:
                    source.close()
        total = round(Decimal(self.timeline.duration_frames) * rate.denominator / rate.numerator * 48000)
        with wave.open(str(output), "wb") as out:
            out.setnchannels(2), out.setsampwidth(2), out.setframerate(48000)
            written = 0
            for part in parts:
                with wave.open(str(part), "rb") as one:
                    while written < total and (data := one.readframes(min(48000 * 10, total - written))):
                        out.writeframes(data)
                        written += len(data) // 4
            out.writeframes(b"\0" * 4 * max(0, total - written))

    def join(self, films, sound, output):
        from clipen.finishing.audio import patience, run_process
        from clipen.finishing.renderer import joined_durations

        rate = self.timeline.frame_rate
        lengths = joined_durations([item.duration_frames for item in self.items], rate)
        manifest = self.work / f"{output.stem}.ffconcat"
        manifest.write_text(
            "ffconcat version 1.0\n"
            + "".join(
                "file '{}'\nduration {}\n".format(str(film).replace("\\", "/").replace("'", "'\\''"), length)
                for film, length in zip(films, lengths)
            ),
            encoding="utf-8",
        )
        seconds = Decimal(self.timeline.duration_frames) * rate.denominator / rate.numerator
        video = ["-c:v", "copy"]
        if getattr(self.renderer, "rejoin", False):
            # The way that always gives the film its frames: each shot is placed by time, and drawn once more.
            video = ["-vf", f"fps={self._rate()},tpad=stop_mode=clone:stop_duration=1,format=yuv420p"]
            video += ["-frames:v", str(self.timeline.duration_frames), *self._codec(False)]
            video += ["-video_track_timescale", "90000"]
        run_process(
            [
                *(self.renderer.executable, "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0"),
                *("-i", str(manifest), "-i", str(sound), "-map", "0:v:0", "-map", "1:a:0", *BARE, *video),
                *("-af", "alimiter=limit=0.841395:level=0", "-c:a", "aac", "-ar", "48000"),
                *("-b:a", "320k" if self.renderer.quality is not None else "160k"),
                *("-t", str(seconds), "-movflags", "+faststart", str(output)),
            ],
            self.cancel,
            # Drawn once more, this is an encode of the whole film.
            timeout=self._patience(seconds)
            if getattr(self.renderer, "rejoin", False)
            else patience(seconds, least=600),
        )

    def keep_within_limit(self):
        """Drops the kept shots unused for longest once a project's take too much room. This film's own stay however
        long it is: a limit that dropped them had a long film drawn anew for every small change, and for every try."""
        if self.folder.parent.name != "media-cache":
            return
        try:
            kept = sorted(((p.stat().st_mtime, p.stat().st_size, p) for p in self.folder.glob("*.mp4")), reverse=True)
        except OSError:
            return
        total = 0
        for _, size, path in kept:
            total += size
            if total > KEEP_BYTES and path not in self.used:
                path.unlink(missing_ok=True)


def render(renderer, project_id, timeline, output, cancel, progress, styles, cut=None):
    """Renders the film; cut is where the film without its graphics is also left, for playing designs live over."""
    from clipen import errorlog

    try:
        _render(renderer, project_id, timeline, output, cancel, progress, styles, cut)
    except HardwareRefused as error:
        errorlog.note("film made again without the graphics hardware", error, error.details)
        renderer.hardware_acceleration = False
        _render(renderer, project_id, timeline, output, cancel, progress, styles, cut)


def _render(renderer, project_id, timeline, output, cancel, progress, styles, cut):
    on_disk.folder(output.parent, mode=0o700)
    with scratch.folder("clipen-shots", output.parent) as work:
        film = ShotFilm(renderer, project_id, timeline, work, cancel, styles)
        sound = Path(work) / "sound.wav"
        with ThreadPoolExecutor(1) as beside:
            heard = beside.submit(film.sound, sound)
            share = 0.45 if film.titles else 0.95
            cut_share = share * 0.6 if film.painted else share
            pictures = film.pictures(lambda v: progress(cut_share * v))
            if film.painted:
                pictures = film.with_paintings(
                    pictures, styles, lambda v: progress(cut_share + (share - cut_share) * v)
                )
            heard.result()
        if cut is not None and (getattr(renderer, "again", False) or not cut.is_file()):
            on_disk.folder(cut.parent, mode=0o700)
            partial = cut.with_name(f".{cut.stem}.part.mp4")
            film.join(pictures, sound, partial)
            os.replace(partial, cut)
        if output != cut:
            finals = (
                film.with_graphics(pictures, styles, lambda v: progress(share + 0.5 * v))
                if film.titles or renderer.quality
                else pictures
            )
            film.join(finals, sound, output)
        film.keep_within_limit()
    progress(1.0)
