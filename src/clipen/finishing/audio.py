"""Read-only local music inspection and bounded subprocess execution."""

from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
import time
from array import array
from pathlib import Path

from clipen.errorlog import tail
from clipen.media.discovery import MediaDiscovery, open_file_beneath
from clipen.media.handles import ffmpeg_input, passed
from clipen.media.models import AssetKind, InventoryRoot
from clipen.media.probe import FFprobeAdapter, bounded_file_fingerprint
from clipen.projects import DirectoryReference, ProjectError
from clipen.projects.picker import refresh_availability

from .models import digest


def patience(film_seconds, *, each=6, least=300) -> int:
    """How long one pass over a whole film may take before it counts as stuck.

    A film may run twenty minutes, on a computer that is busy with other things: a limit that suits a one-minute
    film threw away long ones that were nearly done. A pass that works is far quicker than this; `cancel` stops one
    at any time."""
    return max(least, round(float(film_seconds) * each))


# Two looks at a running process are a twentieth of a second apart; a longer gap is the computer asleep.
_ASLEEP_SECONDS = 5


def run_process(command, cancel, *, pass_fds=(), timeout=300, max_bytes=8 * 1024 * 1024, diagnostics=None, said=False, back=0):
    """Drain through bounded files, poll cancellation even if FFmpeg is silent. With diagnostics, a failed
    process's error output (its last 64 KB) is kept in that file, so the real cause is not lost. With said, what
    the process printed about its work is returned instead of its output. Time asleep does not count as waiting.
    back: how far it stands back for whatever somebody waits for (post/crew.gently)."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=out, stderr=errors, pass_fds=passed(pass_fds)
            )
        except OSError as error:
            raise ProjectError(
                "finishing_runtime_missing", "找不到可用的 FFmpeg／ffprobe。", status_code=409
            ) from error
        if back:
            from clipen.post.crew import gently

            gently(process, back)
        waited, looked = 0.0, time.monotonic()
        try:
            while process.poll() is None:
                if cancel.is_set():
                    raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
                now = time.monotonic()
                waited, looked = waited + min(now - looked, _ASLEEP_SECONDS), now
                if waited >= timeout:
                    raise ProjectError("finishing_timeout", "本機製作超過時間上限。", status_code=409)
                if os.fstat(out.fileno()).st_size > max_bytes or os.fstat(errors.fileno()).st_size > max_bytes:
                    raise ProjectError("finishing_output_limit", "本機工具輸出超過上限。", status_code=409)
                cancel.wait(0.05)
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
            if process.returncode:
                if diagnostics is not None:
                    _keep_errors(errors, diagnostics)
                failed = ProjectError(
                    "finishing_render_failed", "本機製作失敗，請檢查素材格式與磁碟。", status_code=409
                )
                failed.details = tail(errors)
                raise failed
            kept = errors if said else out
            kept.seek(0)
            result = kept.read(max_bytes + 1)
            if len(result) > max_bytes:
                raise ProjectError("finishing_output_limit", "本機工具輸出超過上限。", status_code=409)
            return result
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def _keep_errors(errors, path, limit=64 * 1024):
    try:
        size = os.fstat(errors.fileno()).st_size
        errors.seek(max(0, size - limit))
        Path(path).write_bytes(errors.read(limit))
    except OSError:
        pass


def inventory_root(reference):
    ref = DirectoryReference.from_storage(reference)
    if refresh_availability(ref).availability.value != "available":
        raise ProjectError("finishing_library_offline", "音樂或音效資料夾已變更或離線，請重新選擇。", status_code=409)
    return InventoryRoot(ref.role, ref.canonical_path, ref.device, ref.inode, ref.saved_at)


def inspect_library(role, reference, cancel, progress, only=None):
    """Every usable sound in a folder, measured; with only, just the files of those names."""
    root = inventory_root(reference)
    probe = FFprobeAdapter()
    assets, issues = [], []
    for entry in MediaDiscovery(maximum_files=1000, maximum_seconds=60).scan(root, cancel):
        if entry.kind != AssetKind.AUDIO or not entry.should_probe:
            continue
        if only is not None and entry.relative_path not in only:
            continue
        if len(assets) >= 24:
            issues.append({"name": "", "code": "library_limit_24"})
            break
        try:
            result = probe.probe(root, entry, cancel)
            stream = next(s for s in result.streams if s.kind == "audio")
            duration = float(result.summary.get("duration_seconds", 0))
            if not math.isfinite(duration) or not 0.1 <= duration <= 3600:
                raise ValueError("duration unsupported")
            fd = open_file_beneath(root, entry.relative_path)
            try:
                measured = measure_audio(fd, stream.stream_index, cancel)
            finally:
                os.close(fd)
            asset = {
                "asset_id": "fa_" + digest([role, reference, entry.relative_path, result.fingerprint])[:32],
                "role": role,
                "name": Path(entry.relative_path).name,
                "relative_path": entry.relative_path,
                "size_bytes": result.size_bytes,
                "mtime_ns": result.mtime_ns,
                "fingerprint": result.fingerprint,
                "stream_index": stream.stream_index,
                "duration_seconds": duration,
                "sample_rate": stream.details.get("sample_rate"),
                "bit_rate": result.summary.get("bit_rate"),
                **measured,
            }
            assets.append(asset)
            progress(min(0.95, len(assets) / 24))
        except Exception as error:
            if cancel.is_set():
                raise
            issues.append({"name": Path(entry.relative_path).name, "code": getattr(error, "code", "audio_unusable")})
    return assets, issues


# The longest film Clipen makes; a song is measured up to here so every cut can land on a beat.
ANALYZED_SECONDS_LIMIT = 1200


def measure_audio(fd, stream_index, cancel):
    """Loudness, peak and beats of one audio stream, read as 8 kHz mono up to ANALYZED_SECONDS_LIMIT."""
    pcm = run_process(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            ffmpeg_input(fd),
            "-map",
            f"0:{stream_index}",
            "-t",
            str(ANALYZED_SECONDS_LIMIT),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "s16le",
            "pipe:1",
        ],
        cancel,
        pass_fds=passed((fd,)),
        timeout=180,
        max_bytes=ANALYZED_SECONDS_LIMIT * 8000 * 2 + 4096,
    )
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    rms = math.sqrt(sum(v * v for v in samples) / max(1, len(samples))) / 32768
    if rms < 0.0001:
        raise ValueError("silent audio")
    energy = _energy(samples)
    beats, offbeats, bpm = _pulse(energy)
    sections = song_sections(energy)
    return {
        "rms_db": round(20 * math.log10(rms), 2),
        "peak_db": round(20 * math.log10(max(abs(v) for v in samples) / 32768), 2),
        "beats_seconds": beats,
        "offbeats_seconds": offbeats,
        "bpm": bpm,
        "sections": describe_sections(sections, samples, energy, felt_beat(bpm, beats, offbeats)),
        "analyzed_seconds": len(samples) / 8000,
    }


_HOP = 160  # 20 ms at 8 kHz, 50 observations per second
_STEP_DB = 3  # a section is a stretch whose loudness stays within one step below the song's loud parts
_SHORTEST_SECTION = 8


def _energy(samples):
    return [math.sqrt(sum(v * v for v in samples[i : i + _HOP]) / _HOP) for i in range(0, len(samples) - _HOP, _HOP)]


def song_sections(energy):
    """The song's stretches of steady loudness, as [{start, end, below_loud_db}].

    Where it is quiet, where it builds, where the loud chorus sits: the shape of the song, measured
    from its loudness. below_loud_db is how far a stretch sits below the song's loud parts (0 is the
    loudest). It says nothing about the mood; that is the song's and the person's.
    """
    per_second = 8000 // _HOP
    seconds = len(energy) // per_second
    if seconds < _SHORTEST_SECTION:
        return []
    level = []
    for second in range(seconds):
        frames = energy[second * per_second : (second + 1) * per_second]
        power = math.sqrt(sum(value * value for value in frames) / len(frames)) / 32768
        level.append(20 * math.log10(max(power, 1e-9)))
    # Smoothed over about four seconds, so a drum hit or a breath does not start a section.
    smooth = [sum(level[max(0, k - 2) : k + 3]) / len(level[max(0, k - 2) : k + 3]) for k in range(seconds)]
    loud = sorted(smooth)[int(seconds * 0.8)]
    steps = [min(4, int(max(0.0, loud - value) // _STEP_DB)) for value in smooth]
    runs = _runs(steps)
    while len(runs) > 1:
        index = min(range(len(runs)), key=lambda i: runs[i][1] - runs[i][0])
        # A short piece of music has short parts: half a minute can start softly, open up and end quietly.
        if runs[index][1] - runs[index][0] >= min(_SHORTEST_SECTION, max(3, round(0.12 * seconds))):
            break
        # A short stretch joins the longer of its neighbours.
        before = runs[index - 1] if index > 0 else None
        after = runs[index + 1] if index + 1 < len(runs) else None
        into = (
            before if after is None or (before is not None and before[1] - before[0] >= after[1] - after[0]) else after
        )
        for second in range(runs[index][0], runs[index][1]):
            steps[second] = into[2]
        runs = _runs(steps)
    return [
        {
            "start": start,
            "end": end,
            "below_loud_db": round(max(0.0, loud - sum(smooth[start:end]) / (end - start)), 1),
        }
        for start, end, _ in runs
    ]


def felt_beat(bpm, beats, offbeats):
    """Seconds between the beats a listener taps to: the halfway hits count when most beats have one."""
    if not bpm:
        return None
    beat = 60 / bpm
    return beat / 2 if beat > 0.66 and len(offbeats) >= len(beats) * 0.5 else beat


# How long a shot runs in a stretch this many loudness steps below the loudest, in felt beats.
_SHOT_BEATS = ((2, 4), (4, 6), (4, 8), (6, 8), (6, 10))


def describe_sections(sections, samples, energy, beat):
    """Each section with what else can be measured of it: how busy and how bright it sounds, how it moves on
    from the one before, and how long shots there would run to go with it.

    busy is the hits a second; bright_hz grows with cymbals, strings and open vowels and falls with a soft
    piano or a bass. They describe the sound, not the feeling, which the AI names from the song itself."""
    per_second = 8000 // _HOP
    onsets = [0.0] + [max(0.0, energy[i] - energy[i - 1]) for i in range(1, len(energy))]
    strongest = max(onsets, default=0.0)
    described, previous = [], None
    for section in sections:
        start, end = section["start"], section["end"]
        window = onsets[start * per_second : end * per_second]
        hits = sum(
            1
            for i in range(1, len(window) - 1)
            if window[i] > strongest * 0.08 and window[i] >= window[i - 1] and window[i] > window[i + 1]
        )
        # Every fifth second is plenty to tell a bright stretch from a dull one.
        crossings = heard = 0
        for second in range(start, end, 5):
            piece = samples[second * 8000 : (second + 1) * 8000]
            crossings += sum(1 for a, b in zip(piece, piece[1:]) if (a < 0) != (b < 0))
            heard += len(piece)
        below = section["below_loud_db"]
        step = None if previous is None else previous - below
        entry = {
            **section,
            "hits_per_second": round(hits / max(1, end - start), 1),
            "bright_hz": round(crossings * 4000 / heard) if heard else 0,
            "enters": "start"
            if step is None
            else "rises"
            if step >= _STEP_DB
            else "falls"
            if step <= -_STEP_DB
            else "steady",
        }
        if beat:
            low, high = _SHOT_BEATS[min(4, int(below // _STEP_DB))]
            entry["shot_seconds"] = [round(max(0.8, low * beat), 1), round(min(7.0, max(1.2, high * beat)), 1)]
        described.append(entry)
        previous = below
    return described


def _runs(steps):
    runs = []
    for second, step in enumerate(steps):
        if runs and runs[-1][2] == step:
            runs[-1][1] = second + 1
        else:
            runs.append([second, second + 1, step])
    return runs


def detect_beats(samples):
    """Energy-onset autocorrelation, with no fabricated beats for flat audio."""
    beats, _, bpm = detect_pulse(samples)
    return beats, bpm


def detect_pulse(samples):
    """The measured pulse plus the hits observed halfway between its beats.

    A pulse can be read at two speeds: a song felt at 125 BPM often measures as 62.5, and
    editors cut on either level. Off-beats are reported only where an onset was heard, so a
    film can cut on the faster level without anyone inventing timestamps.
    """
    return _pulse(_energy(samples))


def _pulse(energy):
    hop = _HOP
    onsets = [max(0.0, energy[i] - energy[i - 1]) for i in range(1, len(energy))]
    if not onsets or max(onsets) < 30:
        return [], [], None
    scores = [(sum(onsets[i] * onsets[i - lag] for i in range(lag, len(onsets))), lag) for lag in range(17, 51)]
    score, lag = max(scores)
    if score <= 0:
        return [], [], None
    # Return observed onset peaks near the periodic pulse; do not invent timestamps. Each found beat
    # sets where the next is looked for, so a pulse that is no whole number of hops does not drift.
    phase = max(range(lag), key=lambda p: sum(onsets[p::lag]))
    strongest, beats, index = max(onsets), [], phase
    seconds = lambda i: round((i + 1) * hop / 8000, 3)
    while index < len(onsets):
        low, high = max(0, index - 3), min(len(onsets), index + 4)
        peak = max(range(low, high), key=lambda i: onsets[i])
        if onsets[peak] > strongest * 0.08:
            value = seconds(peak)
            if not beats or value - beats[-1] > 0.20:
                beats.append(value)
            index = peak
        index += lag
    offbeats = []
    period = lag * hop / 8000
    for left, right in zip(beats, beats[1:]):
        if right - left > period * 1.5:
            continue  # a beat was not heard in between, so the halfway point is unknown
        middle = round((left + right) / 2 * 8000 / hop) - 1
        low, high = max(0, middle - 2), min(len(onsets), middle + 3)
        peak = max(range(low, high), key=lambda i: onsets[i])
        if onsets[peak] > strongest * 0.08:
            offbeats.append(seconds(peak))
    return beats, offbeats, round(3000 / lag, 1)


def open_asset(context, asset_id):
    asset = next((a for a in context["assets"] if a["asset_id"] == asset_id), None)
    if asset is None:
        raise ProjectError("finishing_asset_missing", "找不到指定的音樂或音效。", status_code=409)
    fd = open_file_beneath(inventory_root(context["directories"][asset["role"]]), asset["relative_path"])
    try:
        info = os.fstat(fd)
        if (
            info.st_size != asset["size_bytes"]
            or info.st_mtime_ns != asset["mtime_ns"]
            or bounded_file_fingerprint(fd, info.st_size) != asset["fingerprint"]
        ):
            raise ProjectError("media_changed", "音樂或音效已變更，請重新檢查。", status_code=409)
        return fd, asset
    except Exception:
        os.close(fd)
        raise
