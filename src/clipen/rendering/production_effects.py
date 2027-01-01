"""Trusted filter builders for timed masks, transitions, grade and camera sound."""

import math
from fractions import Fraction

from clipen.projects import ProjectError


def mosaic_filters(filters, label, item, timeline, index):
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    regions = [r for e in item.effects if e.effect_id == "video.mosaic" for r in e.parameters["regions"]]
    for n, r in enumerate(regions):
        if not all(
            isinstance(r[k], (int, float)) and not isinstance(r[k], bool) and math.isfinite(r[k])
            for k in ("x", "y", "width", "height", "block_size", "start_frame", "duration_frames")
        ):
            raise ProjectError("agent_mosaic_invalid", "馬賽克參數必須是有限數字。", status_code=422)
        if not (
            0 <= r["x"] < 1
            and 0 <= r["y"] < 1
            and 0 < r["width"] <= 1 - r["x"]
            and 0 < r["height"] <= 1 - r["y"]
            and 4 <= r["block_size"] <= 96
            and 0 <= r["start_frame"] < item.duration_frames
            and 0 < r["duration_frames"] <= item.duration_frames - r["start_frame"]
        ):
            raise ProjectError("agent_mosaic_invalid", "馬賽克區域或時間超出範圍。", status_code=422)
        width = max(2, min(timeline.width, round(timeline.width * r["width"]) // 2 * 2))
        height = max(2, min(timeline.height, round(timeline.height * r["height"]) // 2 * 2))
        x = min(timeline.width - width, round(timeline.width * r["x"]) // 2 * 2)
        y = min(timeline.height - height, round(timeline.height * r["y"]) // 2 * 2)
        small_w = max(1, math.ceil(width / r["block_size"]))
        small_h = max(1, math.ceil(height / r["block_size"]))
        stem = f"mosaic{index}_{n}"
        output = stem + "out"
        filters.append(f"[{label}]split=2[{stem}base][{stem}crop]")
        filters.append(
            f"[{stem}crop]crop={width}:{height}:{x}:{y},scale={small_w}:{small_h}:flags=area,scale={width}:{height}:flags=neighbor[{stem}pixel]"
        )
        start = r["start_frame"] / fps
        end = (r["start_frame"] + r["duration_frames"]) / fps
        filters.append(
            f"[{stem}base][{stem}pixel]overlay={x}:{y}:enable='gte(t,{start:.9f})*lt(t,{end:.9f})'[{output}]"
        )
        label = output
    return label


def grade_filters(item):
    """The clip's colour grade as FFmpeg filters: white balance, exposure and contrast, colour temperature and tint,
    shadow and highlight curves, vignette and film grain; each part only when it is set."""
    grade = next((e.parameters for e in item.effects if e.effect_id == "video.grade"), None)
    if grade is None:
        return ""
    values = (float(grade["contrast"]), float(grade["saturation"]), float(grade["brightness"]))
    gamma = float(grade.get("gamma", 1))
    signed = ("white_warm", "white_green", "temperature", "tint", "shadows", "highlights")
    extra = {k: float(grade.get(k, 0)) for k in (*signed, "vignette", "grain")}
    if not (
        0.5 <= values[0] <= 2
        and 0 <= values[1] <= 2
        and -0.3 <= values[2] <= 0.3
        and 0.5 <= gamma <= 2
        and all(-1 <= extra[k] <= 1 for k in signed)
        and all(0 <= extra[k] <= 1 for k in ("vignette", "grain"))
    ):
        raise ValueError("invalid grade")
    result = ""
    if extra["white_warm"] or extra["white_green"]:
        # The light's own colour, on every tone alike and leaving its brightness: what a camera set for another light
        # got wrong. Temperature and tint below colour only the middle tones.
        red, blue = math.exp(0.3 * extra["white_warm"]), math.exp(-0.3 * extra["white_warm"])
        green = math.exp(0.2 * extra["white_green"])
        even = 0.2126 * red + 0.7152 * green + 0.0722 * blue
        result += f",colorchannelmixer=rr={red / even:.5f}:gg={green / even:.5f}:bb={blue / even:.5f}"
    result += f",eq=contrast={values[0]:.6f}:saturation={values[1]:.6f}:brightness={values[2]:.6f}:gamma={gamma:.6f}"
    if extra["temperature"] or extra["tint"]:
        warm, green = extra["temperature"] * 0.18, extra["tint"] * 0.18
        result += f",colorbalance=rm={warm:.4f}:gm={-green:.4f}:bm={-warm:.4f}"
    if extra["shadows"] or extra["highlights"]:
        low, high = 0.25 + 0.12 * extra["shadows"], 0.75 + 0.12 * extra["highlights"]
        result += f",curves=all='0/0 0.25/{low:.4f} 0.75/{high:.4f} 1/1'"
    if extra["vignette"]:
        result += f",vignette=a={0.15 + 0.6 * extra['vignette']:.4f}"
    if extra["grain"]:
        result += f",noise=alls={round(40 * extra['grain'])}:allf=t"
    return result


def dissolve_frames(item):
    """How many frames the dissolve into this shot lasts, half of them before the cut; 0 without one."""
    p = next((e.parameters for e in item.effects if e.effect_id == "video.transition"), None)
    return p["duration_frames"] if p and p["kind"] == "dissolve" else 0


def handle(item, frames, side, frame_rate, bounds):
    """The shot's footage just after its end or before its start, frames long, as a shot of its own, and how many
    of those frames the footage, which runs from bounds[0] to bounds[1], does not have."""
    from dataclasses import replace

    from clipen.domain import ClipSource, SourceSpan

    span = item.source.span
    unit = Fraction(span.time_base.numerator, span.time_base.denominator)
    want = Fraction(frames * frame_rate.denominator, frame_rate.numerator)
    room = bounds[1] - int(span.end_pts) if side == "after" else int(span.start_pts) - bounds[0]
    have = min(want, max(Fraction(0), room * unit))
    held = max(0, frames - int(have * frame_rate.numerator / frame_rate.denominator))
    # At least the frame at the cut, to hold when there is no more footage.
    least = Fraction(2 * frame_rate.denominator, frame_rate.numerator)
    if side == "after":
        start = int(span.end_pts) if held < frames else int(span.end_pts) - round(least / unit)
        end = int(span.end_pts) + round(have / unit)
    else:
        end = int(span.start_pts) if held < frames else int(span.start_pts) + round(least / unit)
        start = int(span.start_pts) - round(have / unit)
    held = min(held, frames - 1)
    # Its own colour and framing, but nothing timed to the shot itself.
    from .camera import at_rest

    kept = tuple(
        at_rest(e, side)
        for e in item.effects
        if e.effect_id in {"video.grade", "video.reframe", "video.punch_in", "video.slow_push", "video.motion"}
    )
    source = ClipSource(SourceSpan(span.version_id, span.stream_index, str(start), str(end), span.time_base))
    return replace(item, duration_frames=frames - held, source=source, effects=kept), held


def transition_filters(item, following, timeline):
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    incoming = next((e.parameters for e in item.effects if e.effect_id == "video.transition"), None)
    outgoing = (
        next((e.parameters for e in following.effects if e.effect_id == "video.transition"), None)
        if following
        else next((e.parameters for e in item.effects if e.effect_id == "video.transition_out"), None)
    )
    result = ""
    for kind, p in (("in", incoming), ("out", outgoing)):
        if p and p["kind"].startswith("dip_"):
            duration = p["duration_frames"] / fps / 2
            start = 0 if kind == "in" else max(0, item.duration_frames / fps - duration)
            color = "white" if p["kind"] == "dip_white" else "black"
            result += f",fade=t={kind}:st={start:.9f}:d={duration:.9f}:color={color}"
    fade = next((e.parameters for e in item.effects if e.effect_id == "video.fade"), None)
    if fade:
        for kind, key in (("in", "fade_in_frames"), ("out", "fade_out_frames")):
            frames = fade[key]
            if isinstance(frames, bool) or not isinstance(frames, int) or frames < 0:
                raise ValueError("invalid fade")
            if frames:
                duration = frames / fps
                start = 0 if kind == "in" else item.duration_frames / fps - duration
                if start < 0:
                    raise ValueError("fade exceeds clip")
                result += f",fade=t={kind}:st={start:.9f}:d={duration:.9f}:color=black"
    return result


def camera_audio_filters(item):
    policy = next((e.parameters for e in item.effects if e.effect_id == "audio.source"), None)
    if policy is None:
        return ""
    gain = -120 if policy["mode"] == "mute" else policy["gain_db"]
    result = f",volume={float(gain):.6f}dB"
    if policy["mode"] == "dialogue":
        result += ",highpass=f=85,lowpass=f=11000,acompressor=threshold=0.125:ratio=2"
    return result
