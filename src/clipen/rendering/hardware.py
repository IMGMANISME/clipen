"""The graphics hardware's H.264 encoder, for previews and stand-ins that should not wait on the processor.

A Mac has VideoToolbox. On Windows the encoder depends on the graphics card: NVENC on NVIDIA, Quick Sync
on Intel, AMF on AMD; each is tried once with a tiny encode, and the first that works is used from then on.
A computer where none works uses the software encoder, as it did before; a render that still fails on the
hardware encoder falls back to software where it is used.
"""

from __future__ import annotations

import os
import subprocess
import sys
from functools import lru_cache

# Tried in this order on Windows: the one that encodes a few black frames is the computer's.
WINDOWS_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_amf")
_TRIAL_SECONDS = 20


def encoder() -> str | None:
    """The hardware H.264 encoder to use on this computer, or None for the software one."""
    if sys.platform == "darwin":
        return "h264_videotoolbox"
    if os.name == "nt":
        return _windows_encoder()
    return None


def decode_flags() -> list[str]:
    """Hardware decoding where it pays: VideoToolbox on a Mac. On Windows decoding stays on the processor,
    where Clipen's filters run anyway, so frames do not travel back from the graphics card."""
    return ["-hwaccel", "videotoolbox"] if sys.platform == "darwin" else []


def encode_flags(bitrate: str) -> list[str]:
    """The encoder arguments for a hardware encode at a target bitrate; empty when there is none."""
    name = encoder()
    if name is None:
        return []
    flags = ["-c:v", name, "-b:v", bitrate]
    if name == "h264_nvenc":
        # A middle preset: close to the Mac's speed and quality balance.
        flags[2:2] = ["-preset", "p4"]
    # NVENC, Quick Sync and AMF want 8-bit 4:2:0, which is what players expect too.
    if name in WINDOWS_ENCODERS:
        flags += ["-pix_fmt", "yuv420p"]
    return flags


@lru_cache(maxsize=1)
def _windows_encoder() -> str | None:
    for name in WINDOWS_ENCODERS:
        if _works(name):
            return name
    return None


def _works(name: str) -> bool:
    """Whether this ffmpeg and this graphics card can encode with name: a quarter second of black."""
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=black:size=320x240:rate=30:duration=0.25",
        "-c:v",
        name,
        "-pix_fmt",
        "yuv420p",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_TRIAL_SECONDS,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0
