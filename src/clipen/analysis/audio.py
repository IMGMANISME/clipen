"""Bounded FFmpeg audio normalization and deterministic PCM chunking."""

from __future__ import annotations

import wave
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

_NORMALIZED_RATE = 16_000
_NORMALIZED_CHANNELS = 1
_NORMALIZED_SAMPLE_WIDTH = 2


class AudioPreparationError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PreparedAudio:
    path: Path
    sample_rate: int
    channels: int
    sample_width: int
    frame_count: int

    @property
    def duration_seconds(self) -> Fraction:
        return Fraction(self.frame_count, self.sample_rate)


def inspect_normalized_audio(path: Path) -> PreparedAudio:
    try:
        with wave.open(str(path), "rb") as audio:
            prepared = PreparedAudio(
                path,
                audio.getframerate(),
                audio.getnchannels(),
                audio.getsampwidth(),
                audio.getnframes(),
            )
    except (OSError, EOFError, wave.Error) as error:
        raise AudioPreparationError("normalized_audio_invalid") from error
    if (
        prepared.sample_rate != _NORMALIZED_RATE
        or prepared.channels != _NORMALIZED_CHANNELS
        or prepared.sample_width != _NORMALIZED_SAMPLE_WIDTH
        or prepared.frame_count < 1
    ):
        raise AudioPreparationError("normalized_audio_invalid")
    return prepared
