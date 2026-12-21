#!/usr/bin/env python3
"""Install Clipen's speech recognition and transcribe one file, from the terminal.

For trying speech recognition on a new platform (Windows first) without the web app:

    python scripts/try_windows_asr.py --data-root <empty folder> --audio <16 kHz mono 16-bit WAV> [--cpu]

It installs into --data-root exactly as Clipen would (runtime, pinned model files, checks), then transcribes the
WAV once and prints timing, memory and the first segments. Make the WAV with:

    ffmpeg -i <video> -ac 1 -ar 16000 -sample_fmt s16 test.wav
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clipen.analysis.audio import PreparedAudio  # noqa: E402
from clipen.analysis.setup import ASRSetupManager, ASRSetupState  # noqa: E402
from clipen.asr_release import NOTICE_VERSION, WINDOWS_CPU_RELEASE, check_nvidia_gpu  # noqa: E402

CHUNK_SECONDS = 300


def _gib(value: float) -> str:
    return f"{value / 1024**3:.2f} GiB"


def _peak_memory(stop: threading.Event, peak: list[int]) -> None:
    try:
        import psutil
    except ImportError:
        return
    me = psutil.Process()
    while not stop.wait(0.5):
        total = 0
        for process in [me, *me.children(recursive=True)]:
            try:
                total += process.memory_info().rss
            except psutil.Error:
                pass
        peak[0] = max(peak[0], total)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--language", default="zh")
    parser.add_argument("--cpu", action="store_true", help="on Windows, use the processor even with an NVIDIA GPU")
    parser.add_argument("--transcript", type=Path, help="also write the whole text here")
    options = parser.parse_args()

    manager = ASRSetupManager(
        options.data_root,
        ROOT / "requirements" / "asr-runtime.txt",
        release=WINDOWS_CPU_RELEASE if options.cpu else None,
    )
    release = manager._release_info
    print(f"release: {release.release_id} ({release.model_id}, {release.backend}/{release.device})")
    if release.backend == "torch":
        card = check_nvidia_gpu()
        print(f"graphics card check: {card.reason}{f' ({card.detail})' if card.detail else ''}")
    print(f"download: {_gib(release.download_bytes)}, installed: {_gib(release.installed_bytes)}")

    started = time.monotonic()
    if manager.status().state is not ASRSetupState.READY:
        manager.start_install(NOTICE_VERSION)
        last = None
        while True:
            status = manager.status()
            line = f"  {status.phase} {status.progress_percent}%"
            if line != last:
                print(line, flush=True)
                last = line
            if status.state is ASRSetupState.READY:
                break
            if status.state is ASRSetupState.FAILED:
                print(f"install failed: {status.error_code}")
                for diagnostic in manager.diagnostic_lines():
                    print(f"  | {diagnostic}")
                return 1
            time.sleep(2)
        print(f"install: {time.monotonic() - started:.0f} s")
    else:
        print("install: already installed")

    with wave.open(str(options.audio), "rb") as source:
        rate, channels, width, frames = (
            source.getframerate(),
            source.getnchannels(),
            source.getsampwidth(),
            source.getnframes(),
        )
    seconds = frames / rate
    print(f"audio: {seconds:.1f} s")

    adapter = manager.adapter_factory()()
    peak = [0]
    stop = threading.Event()
    watcher = threading.Thread(target=_peak_memory, args=(stop, peak), daemon=True)
    watcher.start()
    segments: list[dict[str, object]] = []
    try:
        started = time.monotonic()
        print(f"runtime: {adapter.probe()} ({time.monotonic() - started:.1f} s)")
        with tempfile.TemporaryDirectory() as scratch, wave.open(str(options.audio), "rb") as source:
            started = time.monotonic()
            # The recognizer takes at most five minutes at a time; Clipen cuts longer audio the same way.
            for index, first in enumerate(range(0, frames, CHUNK_SECONDS * rate)):
                count = min(CHUNK_SECONDS * rate, frames - first)
                chunk = Path(scratch) / f"chunk-{index}.wav"
                with wave.open(str(chunk), "wb") as out:
                    out.setnchannels(channels)
                    out.setsampwidth(width)
                    out.setframerate(rate)
                    out.writeframes(source.readframes(count))
                # Clipen hands the recognizer an empty file to write into.
                output = Path(scratch) / f"chunk-{index}.json"
                output.touch()
                result = adapter.transcribe(
                    PreparedAudio(chunk, rate, channels, width, count), output, language=options.language
                )
                for segment in result.segments:
                    segments.append(
                        {
                            "start": round((first + segment.start_sample) / rate, 2),
                            "end": round((first + segment.end_sample) / rate, 2),
                            "confidence": segment.word_confidence,
                            "text": segment.text,
                        }
                    )
            elapsed = time.monotonic() - started
    finally:
        stop.set()
        adapter.close()
    print(f"transcribe: {elapsed:.1f} s, {seconds / elapsed:.2f}x realtime")
    print(f"peak memory (this script + worker): {_gib(peak[0]) if peak[0] else 'install psutil to measure'}")
    print(f"segments: {len(segments)}")
    for segment in segments[:8]:
        print(json.dumps(segment, ensure_ascii=False))
    if options.transcript:
        options.transcript.write_text("\n".join(str(s["text"]) for s in segments) + "\n", encoding="utf-8")
        print(f"full text: {options.transcript}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
