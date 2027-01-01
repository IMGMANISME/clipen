"""Clipen's own ffmpeg, for a computer that has none: a fixed static build, downloaded and checked into
Clipen's folder. It is put on the PATH of Clipen's own processes only, never on the person's shell,
so an ffmpeg they install later is left alone.

A Mac gets Martin Riedl's arm64 build, one archive per tool. Windows gets Gyan Doshi's essentials build
(the one `winget install Gyan.FFmpeg` installs), one archive holding both, pinned in ffmpeg_windows.json
by scripts/pin_ffmpeg_windows.py."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Mapping
from urllib.request import urlopen

from clipen import places
from clipen.fetch import FetchError, digest_of, fetch
from clipen.i18n import tr

VERSION = "9.1-1795207104"
_SOURCE = "https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1"
# Each tool: its archive's size and SHA-256, as published beside the archive.
TOOLS = {
    "ffmpeg": (28_623_086, "1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1"),
    "ffprobe": (28_541_295, "6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd"),
}
DOWNLOAD_BYTES = sum(size for size, _ in TOOLS.values())
# The unpacked tools; nothing larger is accepted from an archive.
_MAX_TOOL_BYTES = 200_000_000
# Beside the tools: the SHA-256 of each as it was unpacked, to tell later whether it is still whole.
_NOTE = "files.json"
WINDOWS_PIN = Path(__file__).with_name("ffmpeg_windows.json")
# Where a pinned Windows build may come from: Gyan Doshi's versioned GitHub releases.
_WINDOWS_SOURCE = "https://github.com/GyanD/codexffmpeg/releases/download/"


class FfmpegUnavailable(RuntimeError):
    def __init__(self, message: str, kind: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind


def windows_build() -> dict | None:
    """The pinned Windows build: its version, archive address, size, SHA-256 and where each tool sits in
    the archive. None until one is pinned, or when the pin is not one Clipen accepts."""
    try:
        pin = json.loads(WINDOWS_PIN.read_text(encoding="utf-8"))
        members = pin["members"]
        valid = (
            isinstance(pin["version"], str)
            and pin["version"].replace(".", "").replace("-", "").isalnum()
            and isinstance(pin["url"], str)
            and pin["url"].startswith(_WINDOWS_SOURCE)
            and isinstance(pin["size"], int)
            and 0 < pin["size"] < 1_000_000_000
            and isinstance(pin["sha256"], str)
            and len(pin["sha256"]) == 64
            and set(members) == {"ffmpeg.exe", "ffprobe.exe"}
            and all(isinstance(path, str) and ".." not in path for path in members.values())
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return pin if valid else None


def _names() -> tuple[str, ...]:
    return ("ffmpeg.exe", "ffprobe.exe") if places.WINDOWS else tuple(TOOLS)


def download_bytes() -> int:
    """How much Clipen downloads for its own ffmpeg on this computer."""
    if places.WINDOWS:
        build = windows_build()
        return build["size"] if build else 0
    return DOWNLOAD_BYTES


def folder(data_root: Path) -> Path:
    if places.WINDOWS:
        build = windows_build()
        return data_root / "ffmpeg" / f"windows-{build['version'] if build else 'unpinned'}"
    return data_root / "ffmpeg" / VERSION


def installed(data_root: Path) -> Path | None:
    """The folder holding Clipen's own ffmpeg and ffprobe, once they are in place."""
    root = folder(data_root)
    return root if all((root / name).is_file() for name in _names()) else None


def needed(data_root: Path, environment: Mapping[str, str]) -> bool:
    """Whether Clipen must fetch its own: the Mac has no ffmpeg and ffprobe, and Clipen has none yet."""
    if installed(data_root) is not None:
        return False
    path = environment.get("PATH", os.defpath)
    return not all(shutil.which(name, path=path) for name in TOOLS)


def on_path(data_root: Path, environment: Mapping[str, str]) -> dict[str, str]:
    """The environment with Clipen's own ffmpeg first on PATH, when Clipen has one."""
    root = installed(data_root)
    if root is None:
        return dict(environment)
    return {**environment, "PATH": f"{root}{os.pathsep}{environment.get('PATH', os.defpath)}"}


def downloadable() -> bool:
    """Whether Clipen has its own build for this system: Apple-silicon Macs, and Windows once pinned."""
    if places.WINDOWS:
        return windows_build() is not None
    return sys.platform == "darwin"


def missing_message() -> str:
    """What to do on a system where Clipen cannot fetch its own ffmpeg."""
    return tr(
        "找不到 ffmpeg。請在終端機執行 winget install Gyan.FFmpeg，開一個新的終端機視窗後再啟動 Clipen。",
        "ffmpeg is missing. Run winget install Gyan.FFmpeg in a terminal, then open a new terminal window and start Clipen again.",
    )


def install(
    data_root: Path,
    on_progress: Callable[[int, int], None] = lambda done, total: None,
    waiting: Callable[[bool], None] = lambda waits: None,
) -> Path:
    """Download, check and unpack both tools; nothing unchecked is ever kept."""
    target = folder(data_root)
    if installed(data_root) is not None:
        return target
    archives: list[tuple[str, str, int, str, dict[str, str]]]
    if places.WINDOWS:
        # The pinned essentials build: one archive, from which only ffmpeg.exe and ffprobe.exe are kept.
        build = windows_build()
        if build is None:
            raise FfmpegUnavailable(missing_message())
        archives = [("ffmpeg.zip", build["url"], build["size"], build["sha256"], build["members"])]
    else:
        archives = [
            (f"{name}.zip", f"{_SOURCE}/{name}.zip", size, sha256, {name: name})
            for name, (size, sha256) in TOOLS.items()
        ]
    total = sum(size for _, _, size, _, _ in archives)
    # What arrived stays here until both tools are in place, so a broken download goes on where it stopped.
    downloads = target.parent / f".{target.name}.download"
    downloads.mkdir(mode=0o700, parents=True, exist_ok=True)
    for left in target.parent.glob(f".{target.name}.staging-*"):
        shutil.rmtree(left, ignore_errors=True)
    staging = target.parent / f".{target.name}.staging-{uuid.uuid4().hex}"
    staging.mkdir(mode=0o700)
    before = 0
    try:
        for archive_name, url, size, sha256, members in archives:
            archive = downloads / archive_name
            if not (archive.is_file() and archive.stat().st_size == size and digest_of(archive) == sha256):
                archive.unlink(missing_ok=True)
                _download(
                    url, size, sha256, archive, lambda done, start=before: on_progress(start + done, total), waiting
                )
            with zipfile.ZipFile(archive) as bundle:
                for name, member_path in members.items():
                    member = bundle.getinfo(member_path)
                    if member.file_size > _MAX_TOOL_BYTES:
                        raise FfmpegUnavailable(
                            tr("ffmpeg 解壓縮後的檔案太大。", "The unpacked ffmpeg is larger than expected.")
                        )
                    with bundle.open(member) as source, (staging / name).open("xb") as output:
                        shutil.copyfileobj(source, output)
                    (staging / name).chmod(0o755)
            before += size
        noted = {name: digest_of(staging / name) for name in _names()}
        (staging / _NOTE).write_text(json.dumps(noted), encoding="utf-8")
        if target.exists():  # One of the tools was lost or damaged.
            shutil.rmtree(target)
        staging.rename(target)
        shutil.rmtree(downloads, ignore_errors=True)
    except KeyError as error:
        shutil.rmtree(downloads, ignore_errors=True)
        raise FfmpegUnavailable(
            tr("ffmpeg 的壓縮檔裡少了需要的檔案。", "The ffmpeg archive is missing a file Clipen needs.")
        ) from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        if downloads.is_dir() and not any(downloads.iterdir()):
            downloads.rmdir()
    return target


def broken(data_root: Path) -> list[str]:
    """The tools that are missing or no longer what was unpacked; one unpacked before Clipen kept a note of it is
    asked to start instead."""
    root = folder(data_root)
    try:
        noted = json.loads((root / _NOTE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        noted = {}
    bad = []
    for name in _names():
        tool = root / name
        try:
            if noted.get(name) is not None:
                whole = digest_of(tool) == noted[name]
            else:
                whole = subprocess.run([str(tool), "-version"], capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            whole = False
        if not whole:
            bad.append(name)
    return bad


def _download(url, size, sha256, archive, on_progress, waiting) -> None:
    """One archive, going on where an earlier try broke off; refused when it is not the pinned one."""
    try:
        fetch(url, archive, size, sha256, progress=on_progress, waiting=waiting, open_url=urlopen)
    except FetchError as error:
        message = {
            "invalid": tr(
                "ffmpeg 的檢查碼不符，已刪除下載的檔案；請稍後再試或回報問題。",
                "ffmpeg failed its checksum and was deleted; try again later or report the problem.",
            ),
            "disk": tr(
                "硬碟空間不夠，ffmpeg 沒有下載完。清出一些空間再試一次。",
                "The disk ran out of space while downloading ffmpeg. Free some space and try again.",
            ),
        }.get(
            error.kind,
            tr(
                "無法下載 ffmpeg，請確認網路後再試。", "Could not download ffmpeg; check your connection and try again."
            ),
        )
        raise FfmpegUnavailable(message, error.kind if error.kind in ("offline", "disk") else None) from error
