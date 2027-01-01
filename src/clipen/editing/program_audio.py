"""Bounded dialogue-driven envelopes and inspectable stems for skill productions."""

import math
import os
import wave
from types import SimpleNamespace

from clipen import on_disk
from clipen.domain import MediaClip
from clipen.media.handles import ffmpeg_input, passed
from clipen.media.outputs import BARE
from clipen.projects import ProjectError


def dialogue_regions(projects, project_id, timeline):
    from .evidence_jobs import local_cues
    from .production_media import transcript_cues

    tools = SimpleNamespace(
        repository=SimpleNamespace(projects=projects), project_id=project_id, run_id=timeline.production_session_id
    )
    local, _ = local_cues(tools, timeline, include_drafts=True)
    legacy, _ = transcript_cues(projects, project_id, timeline, include_drafts=True)
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    intervals = []
    for cue in local + legacy:
        intervals.extend((w["start_frame"] / fps, w["end_frame"] / fps) for w in cue.get("words", []))
    # Legacy long ASR windows are deliberately not treated as speech activity.
    # Missing activity leaves music at its chosen gain instead of permanently
    # compressing it under noise. Report that limitation in the mix evidence.
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1] + 0.18:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        elif end > start:
            merged.append((start, end))
    return merged


# The longest film Clipen makes, for a step that is not told how long this one is.
LONGEST_FILM_SECONDS = 1200
# Pauses inside what someone is saying: the music stays down through them instead of pumping between words.
SENTENCE_PAUSE_SECONDS = 1.0
# What the voice must have over the music to be followed, and what the music may give way by.
VOICE_OVER_MUSIC_DB = 8.0
_DUCK_RANGE_DB = (7.0, 20.0)
# Without a rendered picture of the levels, the music gives way by this much.
_DUCK_UNMEASURED_DB = 12.0


def voice_regions(projects, project_id, timeline):
    """(start, end) film seconds the music gives way for, and what they are told from.

    Where the voice is the film, everything said in a shot whose sound is kept; where the song carries it, only
    the lines the film chose to keep, which are the ones it captions. A film made before Skills said which it
    is keeps the word-by-word regions it was mixed with."""
    from .speech_role import speech_role

    words = dialogue_regions(projects, project_id, timeline)
    role = speech_role(projects, project_id, timeline.production_session_id)
    if role is None:
        return words, "aligned_source_words"
    if role == "heard":
        from .film_checks import heard_speech

        spans, basis = heard_speech(projects, project_id, timeline), "whole_sentences"
    else:
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        captioned = [
            (i.start_frame / fps, (i.start_frame + i.duration_frames) / fps)
            for t in timeline.tracks
            if t.track_id == "agent-subtitles"
            for i in t.items
        ]
        spans, basis = captioned, "captioned_sentences"
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1] + SENTENCE_PAUSE_SECONDS:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        elif end > start:
            merged.append((start, end))
    return merged, basis


def _level(windows, seconds, start, end):
    """The level in dBFS where a stretch is at its fullest, so the pauses in what someone says do not count."""
    first, last = int(start / seconds), max(int(start / seconds) + 1, math.ceil(end / seconds))
    found = sorted((v for v in windows[first:last] if v is not None), reverse=True)
    if not found:
        return None
    top = found[: max(1, len(found) // 2)]
    return 10 * math.log10(sum(10 ** (v / 10) for v in top) / len(top))


def attenuations(regions, camera, music):
    """How far the music gives way for each region, from both stems' measured levels there.

    camera and music are measure_stem results of the shots' own sound and of the music before it gives way."""
    found = []
    for start, end in regions:
        voice = _level(camera["window_rms_dbfs"], camera["window_seconds"], start, end)
        song = _level(music["window_rms_dbfs"], music["window_seconds"], start, end)
        if voice is None or song is None:
            found.append(_DUCK_RANGE_DB[0])
            continue
        found.append(round(max(_DUCK_RANGE_DB[0], min(_DUCK_RANGE_DB[1], song - voice + VOICE_OVER_MUSIC_DB)), 1))
    return found


def integrated_loudness(path, film_seconds=LONGEST_FILM_SECONDS, cancel=None):
    """The whole film's loudness in LUFS (EBU R128 integrated), or None when it has no measurable sound or it could
    not be measured: a number is missing then, the film is not."""
    import re
    import threading

    from clipen import errorlog
    from clipen.finishing.audio import patience, run_process

    command = ["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-vn"]
    command += ["-af", "ebur128=framelog=quiet", "-f", "null", "-"]
    try:
        said = run_process(command, cancel or threading.Event(), timeout=patience(film_seconds), said=True)
    except ProjectError as error:
        if cancel is not None and cancel.is_set():
            raise
        if getattr(error, "details", "") and "does not contain any stream" not in error.details:
            errorlog.note("loudness not measured", error, error.details)
        return None
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", said.decode("utf-8", "replace"))
    if not found:
        return None
    value = float(found[-1])
    # Silence measures as -70: there is nothing to lift.
    return value if value > -70 else None


def loudness_standard(projects, project_id, run_id):
    """The loudness floor the film's Skill sets ({min_lufs, target_lufs, peak_dbfs}), or None for none."""
    import json

    if projects is None or run_id is None:
        return None
    try:
        with projects.connect(project_id) as db:
            row = db.execute(
                "SELECT json_extract(skill_json, '$.film_checks.loudness') FROM production_sessions WHERE run_id=?",
                (run_id,),
            ).fetchone()
    except (ProjectError, OSError):
        return None
    value = json.loads(row[0]) if row and row[0] else None
    return value if isinstance(value, dict) and value.get("min_lufs") is not None else None


# A quiet film is raised at most this much: beyond it the limiter would flatten the sound.
MAX_LIFT_DB = 12.0


def lift_loudness(path, standard, cancel, audio_codec, film_seconds=LONGEST_FILM_SECONDS):
    """Raise a film quieter than the Skill's floor to its target, in place; louder films are left alone.

    The gain goes through a peak limiter at peak_dbfs, so the raise cannot clip. Returns what was measured
    and done, for the mix evidence."""
    from clipen import errorlog
    from clipen.finishing.audio import patience, run_process

    floor = float(standard["min_lufs"])
    target = float(standard.get("target_lufs", floor))
    peak = 10 ** (float(standard.get("peak_dbfs", -1.5)) / 20)
    before = integrated_loudness(path, film_seconds, cancel)
    result = {"min_lufs": floor, "target_lufs": target, "measured_lufs": before, "gain_db": 0.0}
    if before is None or before >= floor:
        result["lufs"] = before
        return result
    gain = round(min(MAX_LIFT_DB, target - before), 2)
    lifted = path.with_name(path.stem + ".lift" + path.suffix)
    try:
        run_process(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(path),
                # The picture and the sound alone: footage with a timecode or chapters leaves a track of its own in
                # the file, which FFmpeg cannot copy into a new one.
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                *BARE,
                "-c:v",
                "copy",
                "-af",
                f"volume={gain}dB,alimiter=limit={peak:.6f}:level=0",
                *audio_codec,
                "-movflags",
                "+faststart",
                str(lifted),
            ],
            cancel,
            timeout=patience(film_seconds),
        )
        os.replace(lifted, path)
    except (ProjectError, OSError) as error:
        lifted.unlink(missing_ok=True)
        if cancel.is_set():
            raise
        # The film is made and plays; only its raise is missing. Failing here would draw every shot again for it.
        errorlog.note("film left as quiet as it was mixed", error, getattr(error, "details", ""))
        result["lufs"] = before
        return result
    result.update({"gain_db": gain, "lufs": integrated_loudness(path, film_seconds, cancel)})
    return result


def duck_expression(regions, *, attenuation_db=7, attack=0.12, release=0.4):
    """The music's gain over time. attenuation_db is one figure for every region, or one for each."""
    if not regions:
        return "1"
    if isinstance(attenuation_db, (list, tuple)):
        # Regions are whole sentences more than a second apart, so their slopes never meet.
        slopes = "+".join(
            f"{depth}*min(1,max(0,(t-{start - attack:.3f})/{attack}))*min(1,max(0,({end + release:.3f}-t)/{release}))"
            for (start, end), depth in zip(regions, attenuation_db)
        )
        return f"pow(10,-({slopes})/20)"
    pieces = [
        f"min(1,max(0,(t-{start - attack:.6f})/{attack}))*min(1,max(0,({end + release:.6f}-t)/{release}))"
        for start, end in regions
    ]
    return f"pow(10,-{attenuation_db}*min(1,({'+'.join(pieces)}))/20)"


def measure_stem(path, window_seconds=0.5):
    import numpy

    windows = []
    total = count = peak = 0
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2:
            raise ValueError("stem requires PCM16")
        block = max(1, round(source.getframerate() * window_seconds))
        while chunk := source.readframes(block):
            samples = numpy.frombuffer(chunk, "<i2").astype(numpy.int64)
            power = int((samples * samples).sum())
            rms = math.sqrt(power / max(1, len(samples))) / 32768
            windows.append(round(20 * math.log10(rms), 2) if rms else None)
            total += power
            count += len(samples)
            peak = max(peak, int(abs(samples).max(initial=0)))
    rms = math.sqrt(total / max(1, count)) / 32768
    return {
        "rms_dbfs": round(20 * math.log10(rms), 2) if rms else None,
        "peak_dbfs": round(20 * math.log10(peak / 32768), 2) if peak else None,
        "window_seconds": window_seconds,
        "window_rms_dbfs": windows,
    }


# Up to here the music's gain is written out as one expression; a long film with much talk would make it too long
# for a command line (Windows takes 32,000 characters in all), so its gain is a track of its own.
_WRITTEN_REGIONS = 200
_GAIN_RATE = 1000


def gain_track(regions, depths, seconds, path):
    """The music's gain over the film as one number a millisecond, the same curve duck_expression writes out."""
    import numpy

    each = isinstance(depths, (list, tuple))
    attack, release = (0.25, 0.6) if each else (0.12, 0.4)
    # A second more than the film, so the music is never cut short by its gain ending first.
    lowered = numpy.zeros(math.ceil((seconds + 1) * _GAIN_RATE), "float64")
    for (start, end), depth in zip(regions, depths if each else [1.0] * len(regions)):
        first = max(0, int((start - attack) * _GAIN_RATE))
        last = min(len(lowered), math.ceil((end + release) * _GAIN_RATE) + 1)
        if first >= last:
            continue
        t = numpy.arange(first, last) / _GAIN_RATE
        down = numpy.clip((t - (start - attack)) / attack, 0, 1) * numpy.clip((end + release - t) / release, 0, 1)
        lowered[first:last] += depth * down
    if not each:
        lowered = depths * numpy.minimum(1, lowered)
    on_disk.write(path, (10 ** (-lowered / 20)).astype("<f4").tobytes())


def render_music_stem(media, project_id, timeline, music, cancel, camera=None):
    """Write the music and effects under dialogue as one PCM stem; returns its settings and how it gave way.

    camera is the shots' own sound as PCM: with it, each sentence gets the room it needs over the song."""
    from clipen import errorlog

    regions, basis = voice_regions(media.projects, project_id, timeline)
    if basis == "aligned_source_words":
        ducking = {"regions": regions, "basis": basis, "depths": 7}
    elif camera is None or not regions:
        ducking = {"regions": regions, "basis": basis, "depths": [_DUCK_UNMEASURED_DB] * len(regions)}
    else:
        # The song at its own level first, to know how far it has to come down for each sentence.
        level = music.with_name(music.stem + ".level.wav")
        try:
            _write_music_stem(media, project_id, timeline, level, cancel, [], 0)
            depths = attenuations(regions, measure_stem(camera, 0.1), measure_stem(level, 0.1))
        except (OSError, EOFError, ValueError, wave.Error) as error:
            errorlog.note("music lowered by a fixed amount: its level could not be read", error)
            depths = [_DUCK_UNMEASURED_DB] * len(regions)
        finally:
            level.unlink(missing_ok=True)
        ducking = {"regions": regions, "basis": basis, "depths": depths}
    settings = _write_music_stem(media, project_id, timeline, music, cancel, regions, ducking["depths"])
    return settings, ducking


# Pieces of sound FFmpeg is given at once: each is an open file, and a program may only have so many.
_TOGETHER = 24


def _write_music_stem(media, project_id, timeline, music, cancel, regions, depths):
    from clipen.finishing.audio import patience, run_process

    from .production_media import AgentAudioStore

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
    gain = music.with_name(music.stem + ".gain.f32") if len(regions) > _WRITTEN_REGIONS else None
    groups = [layers[n : n + _TOGETHER] for n in range(0, len(layers), _TOGETHER)] or [[]]
    parts = [music.with_name(f"{music.stem}.part{n}.wav") for n in range(len(groups))] if len(groups) > 1 else []
    store = AgentAudioStore(media.projects, project_id)
    settings = []
    try:
        if gain is not None:
            gain_track(regions, depths, seconds, gain)
        for group, target in zip(groups, parts or [music]):
            settings += _write_layers(store, group, fps, seconds, target, cancel, regions, depths, gain, bool(parts))
        if parts:
            command = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
            for part in parts:
                command += ["-i", str(part)]
            added = f"amix=inputs={len(parts)}:duration=first:normalize=0"
            command += ["-filter_complex", added, "-c:a", "pcm_s16le", str(music)]
            run_process(command, cancel, timeout=patience(seconds))
    finally:
        for made in [*parts, *([gain] if gain is not None else [])]:
            made.unlink(missing_ok=True)
    return settings


def _write_layers(store, layers, fps, seconds, target, cancel, regions, depths, gain, part):
    """These pieces of sound laid out over the film's length; part keeps them exact, to be added to the others."""
    from clipen.finishing.audio import open_asset, patience, run_process

    command = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-y",
        "-filter_complex_threads",
        "2",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r=48000:cl=stereo:d={seconds}",
    ]
    filters = []
    labels = ["[0:a]"]
    duck_labels = []
    opened = []
    settings = []
    try:
        for index, (clip, layer) in enumerate(layers, 1):
            context = store.context(layer["asset_id"])
            fd, asset = open_asset(context, layer["asset_id"])
            opened.append(fd)
            duration = layer["duration_frames"] / fps
            start = (clip.start_frame + layer["start_frame"]) / fps
            if (
                start + duration > seconds + 0.0001
                or layer["source_offset_seconds"] + duration > asset["duration_seconds"] + 0.0001
            ):
                raise ProjectError("agent_audio_out_of_bounds", "混音範圍超出來源或影片。", status_code=422)
            command += ["-ss", str(layer["source_offset_seconds"]), "-t", str(duration), "-i", ffmpeg_input(fd)]
            normalization = max(-18, min(18, -18 - asset["rms_db"]))
            chain = f"[{index}:{asset['stream_index']}]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={normalization + layer['gain_db']:.4f}dB"
            fade = min(layer["fade_seconds"], duration / 2)
            if fade:
                chain += f",afade=t=in:d={fade:.6f},afade=t=out:st={duration - fade:.6f}:d={fade:.6f}"
            chain += f",adelay={round(start * 1000)}|{round(start * 1000)}"
            chain += f"[layer{index}]"
            filters.append(chain)
            (duck_labels if layer["duck"] else labels).append(f"[layer{index}]")
            settings.append(
                {
                    "layer_id": layer["layer_id"],
                    "start_seconds": start,
                    "duration_seconds": duration,
                    "gain_db": layer["gain_db"],
                    "normalization_db": normalization,
                    "duck": layer["duck"],
                    "duck_attenuation_db": depths if layer["duck"] and regions else 0,
                }
            )
        if duck_labels:
            prefix = "".join(duck_labels)
            if len(duck_labels) > 1:
                prefix += f"amix=inputs={len(duck_labels)}:duration=longest:normalize=0,"
            if gain is None:
                filters.append(prefix + f"volume='{_duck(regions, depths)}':eval=frame[ducked]")
            else:
                command += ["-f", "f32le", "-ar", str(_GAIN_RATE), "-ac", "1", "-i", str(gain)]
                filters.append(prefix + "aresample=48000:async=1:first_pts=0,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[whole]")
                filters.append(
                    f"[{len(layers) + 1}:a]aresample=48000,pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp[gain]"
                )
                filters.append("[whole][gain]amultiply[ducked]")
            labels.append("[ducked]")
        filters.append("".join(labels) + f"amix=inputs={len(labels)}:duration=first:normalize=0[music]")
        codec = "pcm_f32le" if part else "pcm_s16le"
        run_process(
            command + ["-filter_complex", ";".join(filters), "-map", "[music]", "-c:a", codec, str(target)],
            cancel,
            pass_fds=passed(tuple(opened)),
            timeout=patience(seconds),
        )
    finally:
        for fd in opened:
            os.close(fd)
    return settings


def _duck(regions, depths):
    if isinstance(depths, list):
        # A sentence is long enough for the song to step back and return without being heard to pump.
        return duck_expression(regions, attenuation_db=depths, attack=0.25, release=0.6)
    return duck_expression(regions)


def speech_levels(regions, depths, camera, music):
    """What each sentence has over the music in the finished mix, from both stems as they play."""
    rows = []
    for number, (start, end) in enumerate(regions):
        voice = _level(camera["window_rms_dbfs"], camera["window_seconds"], start, end)
        song = _level(music["window_rms_dbfs"], music["window_seconds"], start, end)
        rows.append(
            {
                "start_seconds": round(start, 2),
                "end_seconds": round(end, 2),
                "voice_dbfs": None if voice is None else round(voice, 1),
                "music_dbfs": None if song is None else round(song, 1),
                "voice_over_music_db": None if voice is None or song is None else round(voice - song, 1),
                "music_lowered_db": depths[number] if isinstance(depths, list) else depths,
            }
        )
    return rows


def mix_program_audio(media, project_id, timeline, base, output, cancel):
    """Lay the music and effects under the film's own sound. The film is what this makes; what is measured of it on
    the way, for the AI to read, never costs the film."""
    from clipen import errorlog
    from clipen.finishing.audio import patience, run_process

    from .production_media import atomic_json

    seconds = timeline.duration_frames / (timeline.frame_rate.numerator / timeline.frame_rate.denominator)
    music = output.with_suffix(".music.wav")
    camera = output.with_suffix(".camera.wav")
    final = output.with_suffix(".mix.wav")

    def sound_of(source, destination):
        """The film's sound as PCM, or None where it cannot be read or kept."""
        command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "2", "-ar", "48000"]
        try:
            run_process([*command, "-c:a", "pcm_s16le", str(destination)], cancel, timeout=patience(seconds))
            return destination
        except ProjectError as error:
            if cancel.is_set():
                raise
            errorlog.note(f"{destination.name} not measured", error, getattr(error, "details", ""))
            destination.unlink(missing_ok=True)
            return None

    try:
        heard = sound_of(base, camera)
        settings, ducking = render_music_stem(media, project_id, timeline, music, cancel, heard)
        regions = ducking["regions"]
        run_process(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(base),
                "-i",
                str(music),
                "-filter_complex",
                "[0:a][1:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.750:level=0[a]",
                "-map",
                "0:v:0",
                "-map",
                "[a]",
                *BARE,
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
            ],
            cancel,
            timeout=patience(seconds),
        )
        # The mix keeps its own balance; a film still quieter than the Skill's floor is raised as a whole.
        standard = loudness_standard(getattr(media, "projects", None), project_id, timeline.production_session_id)
        codec = ["-c:a", "aac", "-b:a", "256k"]
        loudness = lift_loudness(output, standard, cancel, codec, seconds) if standard else None
        stems = {"camera": heard, "music": music, "mix": sound_of(output, final)}
        measured, issues, levels = {}, [], None
        try:
            measured = {name: measure_stem(path) for name, path in stems.items() if path is not None}
            if measured["music"]["peak_dbfs"] is None or measured["music"]["peak_dbfs"] < -50:
                issues.append(
                    {"code": "music_effectively_silent", "message": "渲染後的配樂 stem 幾乎無聲，請調整來源與音量。"}
                )
            if regions and heard is not None and ducking["basis"] != "aligned_source_words":
                levels = speech_levels(regions, ducking["depths"], measure_stem(camera, 0.1), measure_stem(music, 0.1))
        except (OSError, EOFError, ValueError, wave.Error) as error:
            errorlog.note("mix not measured", error)
    finally:
        # Ten megabytes a minute each, and only read here.
        for stem in (music, camera, final):
            stem.unlink(missing_ok=True)
    unread = [name for name in stems if name not in measured]
    atomic_json(
        output.with_suffix(".mix.json"),
        {
            "measurements": measured,
            **({"not_measured": unread} if unread else {}),
            **({"loudness": loudness} if loudness else {}),
            "layers": settings,
            "dialogue_regions_seconds": regions,
            "duck_basis": ducking["basis"] if regions else "unavailable_no_attenuation",
            **({"speech_levels": levels} if levels is not None else {}),
            "issues": issues,
            "audio_listened": False,
            "scope": "Rendered stems and numeric levels; audibility and musical taste still require listening.",
        },
    )
