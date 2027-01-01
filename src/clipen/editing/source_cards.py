"""What the AI reads first about each piece of footage, made in the background without AI quota.

For every video stream Clipen keeps a card: frames picked where the picture changes (from the 540p
stand-in), the stretches that are very loud or silent, and what people say (local speech recognition,
when it is installed). survey_source_media lays the cards of many sources on one page, so the AI sees
about twice the frames it used to sample one by one, for about the same pixels, and reads the speech
without transcribing it itself. A source without a card yet is sampled from the original as before.
"""

import json
import math
import os
import wave
from pathlib import Path

from clipen.analysis.model_config import AUTO
from clipen.media.handles import ffmpeg_input, passed
from clipen.projects import ProjectError

FOLDER = "cards"
STEP = 0.5  # seconds between the frames compared for change
_SMALL = (32, 18)  # size the frames are compared at
TILE = (320, 180)
_CHANGE = 0.04  # mean grey difference that counts as the picture changing


# Loudness is told against the footage's own usual level: action cameras record quietly, phones loudly.
_LOUDER = 12  # dB above the usual level that counts as loud: on test footage, about 4% of the seconds (cheers, shows)


_LOUD_RUN = 1  # seconds


_QUIETER = 20  # dB below the usual level that counts as near silent ...


_SILENT = -50  # ... and never louder than this dBFS


_QUIET_RUN = 3  # seconds


# Seconds of audio given to the recogniser at once: about 20 s of work, the longest the AI waits
# for the model when it asks for speech while the footage is being transcribed.
_SPEECH_CHUNK = 3 * 60


def folder(projects, project_id):
    return Path(projects.root) / project_id / FOLDER


def name(version_id, stream_index):
    return f"{version_id}-{int(stream_index)}"


def _safe(path):
    return path.is_file() and not path.is_symlink() and not path.parent.is_symlink()


def read_card(projects, project_id, version_id, stream_index):
    """(card facts, strip image path) for one video stream, or None while it is not made."""
    base = folder(projects, project_id) / name(version_id, stream_index)
    about, strip = base.with_suffix(".json"), base.with_suffix(".jpg")
    if not _safe(about) or not _safe(strip):
        return None
    try:
        from PIL import Image

        with Image.open(strip) as image:
            if image.height != TILE[1]:
                # Made when the pages showed smaller pictures: made again.
                return None
        facts = json.loads(about.read_text())
        levels = facts["levels"]
        return {
            "times": [float(t) for t in facts["times"]],
            "levels": None if levels is None else [int(db) for db in levels],
        }, strip
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_speech(projects, project_id, version_id, stream_index, language=None):
    """[(start, end, text, unsure, language)] recognised in one stream's sound, [] when nobody speaks, None when not done.

    unsure marks a line the recogniser may have misheard; language is what the line is in, None in footage listened
    to when Clipen took everything for the person's own language. A listen that told languages apart comes first.
    """
    found = sorted(
        folder(projects, project_id).glob(name(version_id, stream_index) + ".speech-*.json"),
        key=lambda path: (not path.name.endswith(f".speech-{AUTO}.json"), path.name),
    )
    if language is not None:
        found = [p for p in found if p.name.endswith(f".speech-{language}.json")]
    for path in found:
        if not _safe(path):
            continue
        try:
            return [
                (
                    float(line[0]),
                    float(line[1]),
                    str(line[2]),
                    bool(line[3]) if len(line) > 3 else False,
                    str(line[4]) if len(line) > 4 and line[4] else None,
                )
                for line in json.loads(path.read_text())["segments"]
            ]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def pick(changes, seconds):
    """Offsets of the frames to show: more for longer footage, each just after the biggest change in its stretch.

    changes[i] is how much frame i (taken every STEP seconds) differs from frame i-1.
    """
    if not changes:
        return [0.0]
    count = max(1, min(12, math.ceil(seconds / 8)))
    if seconds >= 3:
        count = max(count, 3)
    if len(changes) <= count:
        return [i * STEP for i in range(len(changes))]
    gap = len(changes) / count
    chosen = set()
    for k in range(count):
        low, high = int(k * gap), min(len(changes), max(int(k * gap) + 1, int((k + 1) * gap)))
        best = max(range(low, high), key=lambda i: changes[i])
        chosen.add(min(best + 1, high - 1) if changes[best] > _CHANGE else (low + high) // 2)
    return [i * STEP for i in sorted(chosen)]


def per_second(half_seconds):
    """Half-second loudness (dBFS) as whole seconds, averaging the sound power."""
    seconds = []
    for i in range(0, len(half_seconds), 2):
        pair = half_seconds[i : i + 2]
        power = sum(10 ** (db / 10) for db in pair) / len(pair)
        seconds.append(round(10 * math.log10(power)) if power > 0 else -120)
    return seconds


def reference_level(cards):
    """The footage's usual loudness: the median second across every source that has sound."""
    found = sorted(db for card in cards if card["levels"] for db in card["levels"])
    return found[len(found) // 2] if found else -30


def _stretches(levels, test, shortest):
    found = []
    start = None
    for i, db in enumerate([*levels, None]):
        if db is not None and test(db):
            start = i if start is None else start
            continue
        if start is not None:
            if found and start - found[-1][1] <= 1:
                found[-1][1] = i  # a one-second dip does not split a stretch
            else:
                found.append([start, i])
        start = None
    return [stretch for stretch in found if stretch[1] - stretch[0] >= shortest]


def describe_sound(levels, reference):
    """Only what stands out against the rest of the footage: much louder and near-silent stretches."""
    if levels is None:
        return "no sound track"
    parts = []
    for label, test, shortest in (
        ("loud", lambda db: db >= reference + _LOUDER, _LOUD_RUN),
        ("near silent", lambda db: db <= min(reference - _QUIETER, _SILENT), _QUIET_RUN),
    ):
        found = _stretches(levels, test, shortest)
        if found:
            parts.append(f"{label} " + ", ".join(f"{a}-{b}s" for a, b in found[:6]))
    return "; ".join(parts) or "ordinary"


def _changes(proxy, cancel):
    from clipen.finishing.audio import run_process

    width, height = _SMALL
    raw = run_process(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(proxy),
            "-vf",
            f"fps={1 / STEP},scale={width}:{height},format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        cancel,
        timeout=600,
        max_bytes=64 * 1024 * 1024,
    )
    size = width * height
    frames = [raw[i : i + size] for i in range(0, len(raw) - size + 1, size)]
    return [0.0] + [sum(abs(x - y) for x, y in zip(a, b)) / (size * 255) for a, b in zip(frames, frames[1:])]


def _tile(proxy, offset, cancel):
    from PIL import Image

    from clipen.finishing.audio import run_process

    width, height = TILE
    raw = run_process(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-ss",
            f"{offset:.3f}",
            "-i",
            str(proxy),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x121214",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        cancel,
        timeout=60,
    )
    if len(raw) < width * height * 3:
        return None
    return Image.frombytes("RGB", (width, height), raw[: width * height * 3])


def levels(wav, cancel):
    """Loudness in dBFS of every half second of a 16 kHz recording."""
    from clipen.finishing.audio import run_process

    printed = run_process(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(wav),
            "-af",
            f"asetnsamples=n={int(16000 * STEP)}:p=0,astats=metadata=1:reset=1:measure_overall=RMS_level"
            ":measure_perchannel=none,ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-",
            "-f",
            "null",
            "-",
        ],
        cancel,
        timeout=600,
        max_bytes=64 * 1024 * 1024,
    )
    found = []
    for line in printed.decode(errors="replace").splitlines():
        if line.startswith("lavfi.astats.Overall.RMS_level="):
            value = line.split("=", 1)[1]
            found.append(-120.0 if value in {"-inf", "nan"} else max(-120.0, float(value)))
    return found


def build_card(proxy, seconds, wav, destination, cancel):
    """Write one source's card next to destination (.json facts and .jpg strip of frames)."""
    from PIL import Image

    from .production_media import atomic_json

    times = pick(_changes(proxy, cancel), seconds)
    tiles = [(t, tile) for t in times if (tile := _tile(proxy, t, cancel)) is not None]
    if not tiles:
        # Footage too short to seek into still shows its first picture.
        tiles = [(0.0, tile)] if (tile := _tile(proxy, 0, cancel)) is not None else []
    if not tiles:
        raise ProjectError("source_card_unreadable", "這段素材取不到畫面。", status_code=422)
    strip = Image.new("RGB", (TILE[0] * len(tiles), TILE[1]))
    for n, (_, tile) in enumerate(tiles):
        strip.paste(tile, (n * TILE[0], 0))
    partial = destination.with_name(destination.name + ".part.jpg")
    strip.save(partial, quality=82)
    os.replace(partial, destination.with_suffix(".jpg"))
    loudness = per_second(levels(wav, cancel)) if wav is not None else None
    atomic_json(destination.with_suffix(".json"), {"times": [t for t, _ in tiles], "levels": loudness})


def transcribe(adapter, wav, destination, cancel, language=AUTO):
    """Recognise one source's speech, a few minutes at a time, and keep it as [(start, end, text, unsure, language)]."""
    from clipen.analysis.audio import inspect_normalized_audio
    from clipen.analysis.transcription import unsure

    from .production_media import atomic_json

    segments = []
    with wave.open(str(wav), "rb") as audio:
        rate, total = audio.getframerate(), audio.getnframes()
        params = audio.getparams()
        chunk = _SPEECH_CHUNK * rate
        for start in range(0, total, chunk):
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
            piece = wav.with_name(wav.name + f".{start}.wav")
            output = wav.with_name(wav.name + f".{start}.json")
            try:
                audio.setpos(start)
                with wave.open(str(piece), "wb") as out:
                    out.setparams(params)
                    out.writeframes(audio.readframes(chunk))
                output.unlink(missing_ok=True)
                output.touch(mode=0o600)
                result = adapter.transcribe(inspect_normalized_audio(piece), output, language=language, cancel=cancel)
            finally:
                piece.unlink(missing_ok=True)
                output.unlink(missing_ok=True)
            offset = start / rate
            for segment in result.segments:
                text = segment.text.strip()
                if text:
                    segments.append(
                        [
                            round(offset + segment.start_sample / rate, 2),
                            round(offset + segment.end_sample / rate, 2),
                            text,
                            unsure(segment.word_confidence),
                            segment.language,
                        ]
                    )
    atomic_json(destination.with_name(destination.name + f".speech-{language}.json"), {"segments": segments})


def extract_wav(media, project_id, version_id, output, cancel):
    """The source's first sound track as 16 kHz mono, or False when it has none."""
    from clipen.finishing.audio import run_process

    opened = media.open(project_id, version_id)
    partial = output.with_name(output.name + ".part.wav")
    try:
        if not opened.audio_stream_indices:
            return False
        run_process(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                ffmpeg_input(opened.descriptor),
                *wav_output(opened.audio_stream_indices[0], partial),
            ],
            cancel,
            pass_fds=passed((opened.descriptor,)),
            timeout=3600,
        )
        os.replace(partial, output)
        return True
    finally:
        partial.unlink(missing_ok=True)
        opened.close()


def wav_output(stream_index, output):
    """ffmpeg output options for the recording the card and the speech recogniser read."""
    return ["-map", f"0:{stream_index}", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(output)]
