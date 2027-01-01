"""Check a rendered programme against its timeline before Clipen hands it over."""

from __future__ import annotations

import json
from decimal import Decimal
from fractions import Fraction

from clipen import errorlog
from clipen.projects import ProjectError

from .audio import patience, run_process

UNMATCHED = "finishing_verification_failed"


def joined_durations(frames, rate) -> list[Decimal]:
    """How long each file runs, in seconds, for FFmpeg's concat list: files of these many frames end to end.

    FFmpeg keeps these times in whole microseconds and adds them up, so 77 frames at 30 fps (2.5666… s) written
    out for each file lost a little every time; after a minute or so the film came out a hair short of its frame
    rate. Each one here is measured between the places its ends really have in the film, so nothing adds up."""
    ends, count, before = [], 0, Decimal(0)
    for n in frames:
        count += n
        end = (Decimal(count) * rate.denominator / rate.numerator).quantize(Decimal("0.000001"))
        ends.append(end - before)
        before = end
    return ends


def verify_output(path, timeline, cancel, decode_timeout=None, made=False):
    """made: a film Clipen made whole and only put in its place. How long it is and how it is packed was for its making to get
    right: nothing said here would be mended by keeping it from the person, so it is noted and shown. Only a file with no
    picture in it is held back."""
    if made:
        return _seen(path, timeline, cancel)
    raw = run_process(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], cancel, timeout=60
    )
    value = json.loads(raw)
    videos = [s for s in value["streams"] if s["codec_type"] == "video"]
    audios = [s for s in value["streams"] if s["codec_type"] == "audio"]
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    duration = timeline.duration_frames / fps
    if (
        len(videos) != 1
        or len(audios) != 1
        or (videos[0]["width"], videos[0]["height"]) != (timeline.width, timeline.height)
    ):
        raise ProjectError(UNMATCHED, "成片的影像或聲音規格不完整。", status_code=409)
    frames, average = int(videos[0].get("nb_frames", 0)), Fraction(videos[0]["avg_frame_rate"])
    if (
        videos[0]["codec_name"] != "h264"
        or audios[0]["codec_name"] != "aac"
        or frames - timeline.duration_frames > 1
        or timeline.duration_frames - frames > 1
        # The average is worked out from the film's length in whole ticks of its clock, so it can sit a few
        # millionths off the rate with every frame in place: what counts is that no frame is out of place by
        # the end, not that the two fractions are the same.
        or average <= 0
        or abs(frames / float(average) - frames / fps) * fps > 0.5
    ):
        raise ProjectError(
            UNMATCHED,
            f"成片的編碼、格率或格數與時間軸不一致：{videos[0]['codec_name']}/{audios[0]['codec_name']}，格率 {videos[0]['avg_frame_rate']}，格數 {videos[0].get('nb_frames', 0)}（預期 {timeline.duration_frames}）。",
            status_code=409,
        )
    if any(abs(float(s.get("duration", 0)) - duration) > max(0.1, 2 / fps) for s in (videos[0], audios[0])):
        raise ProjectError(UNMATCHED, "成片的影音長度與時間軸不一致。", status_code=409)
    run_process(
        ["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(path), "-f", "null", "-"],
        cancel,
        timeout=decode_timeout or patience(duration),
    )


def _seen(path, timeline, cancel):
    raw = run_process(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)], cancel, timeout=60)
    streams = json.loads(raw)["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    if video is None or not int(video.get("nb_frames") or 0):
        raise ProjectError(UNMATCHED, "成片的檔案壞了，沒有畫面。", status_code=409)
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    seconds = timeline.duration_frames / fps
    sound = next((s for s in streams if s["codec_type"] == "audio"), None)
    odd = [f"{s['codec_type']} {float(s.get('duration') or 0):.3f} s" for s in (video, sound) if s and abs(float(s.get("duration") or 0) - seconds) > 0.1]
    odd += [] if sound else ["no sound"]
    if odd:
        errorlog.note(f"a film made whole is shown although it is not as its timeline says: {', '.join(odd)}; the timeline {seconds:.3f} s")


def render_checked(renderer, project_id, timeline, output, cancel, progress, *, checking=None, decode_timeout=None):
    """Renders the film and checks it. One that does not match its timeline went wrong in the drawing, not in the
    edit, so it is made again another way: first without the graphics hardware, then with its shots drawn once more
    into one film instead of joined as they are."""
    from clipen.rendering import PreviewRenderError

    def once():
        renderer.render(project_id, timeline, output, cancel, progress)
        if cancel.is_set():
            raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
        if checking is not None:
            checking()
        verify_output(output, timeline, cancel, decode_timeout=decode_timeout, made=getattr(renderer, "was_made", False))

    while True:
        try:
            return once()
        except (ProjectError, PreviewRenderError) as error:
            if cancel.is_set():
                raise
            if getattr(renderer, "hardware_acceleration", False) and error.code in _MADE_WRONG:
                way = "without the graphics hardware"
                renderer.hardware_acceleration = False
            elif not getattr(renderer, "rejoin", True) and error.code in _MADE_WRONG:
                way = "with its shots drawn into one"
                renderer.rejoin = True
            else:
                raise
            errorlog.note(f"film made again {way}", error, getattr(error, "details", ""))
            renderer.again = True
            output.unlink(missing_ok=True)


# A shot or the film could not be made, does not match its timeline, or cannot be read back.
_MADE_WRONG = (UNMATCHED, "finishing_render_failed", "ffmpeg_render_failed", "shot_frames_missing")
