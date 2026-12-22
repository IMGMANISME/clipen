"""Clipen's own ffmpeg, for a computer that has none: a fixed static build, downloaded and checked into
Clipen's folder. It is put on the PATH of Clipen's own processes only, never on the person's shell,
so an ffmpeg they install later is left alone.

A Mac gets Martin Riedl's arm64 build, one archive per tool. Windows gets Gyan Doshi's essentials build
(the one `winget install Gyan.FFmpeg` installs), one archive holding both, pinned in ffmpeg_windows.json
by scripts/pin_ffmpeg_windows.py."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Mapping
from urllib.request import Request, urlopen

from clipen import places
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
WINDOWS_PIN = Path(__file__).with_name("ffmpeg_windows.json")
# Where a pinned Windows build may come from: Gyan Doshi's versioned GitHub releases.
_WINDOWS_SOURCE = "https://github.com/GyanD/codexffmpeg/releases/download/"


class FfmpegUnavailable(RuntimeError):
    pass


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
        "找不到 ffmpeg。請在 Terminal 執行 winget install Gyan.FFmpeg，開一個新的 Terminal 視窗後再啟動 Clipen。",
        "ffmpeg is missing. Run winget install Gyan.FFmpeg in a terminal, then open a new terminal window and start Clipen again.",
    )


def install(data_root: Path, on_progress: Callable[[int, int], None] = lambda done, total: None) -> Path:
    """Download, check and unpack both tools; nothing unchecked is ever kept."""
    target = folder(data_root)
    if installed(data_root) is not None:
        return target
    if places.WINDOWS:
        return _install_windows(data_root, target, on_progress)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = target.parent / f".{VERSION}.staging-{uuid.uuid4().hex}"
    staging.mkdir(mode=0o700)
    done = 0
    try:
        for name, (size, sha256) in TOOLS.items():
            archive = staging / f"{name}.zip"
            digest = hashlib.sha256()
            request = Request(f"{_SOURCE}/{name}.zip", headers={"User-Agent": "Clipen"})
            try:
                with urlopen(request, timeout=30) as response, archive.open("xb") as output:
                    while block := response.read(1024 * 1024):
                        if output.tell() + len(block) > size:
                            raise FfmpegUnavailable(
                                tr("ffmpeg 下載的檔案比預期大。", "The ffmpeg download is larger than expected.")
                            )
                        digest.update(block)
                        output.write(block)
                        done += len(block)
                        on_progress(done, DOWNLOAD_BYTES)
            except OSError as error:
                raise FfmpegUnavailable(
                    tr(
                        "無法下載 ffmpeg，請確認網路後再試。",
                        "Could not download ffmpeg; check your connection and try again.",
                    )
                ) from error
            if archive.stat().st_size != size or digest.hexdigest() != sha256:
                raise FfmpegUnavailable(
                    tr(
                        "ffmpeg 的檢查碼不符，已刪除下載的檔案；請稍後再試或回報問題。",
                        "ffmpeg failed its checksum and was deleted; try again later or report the problem.",
                    )
                )
            with zipfile.ZipFile(archive) as bundle:
                member = bundle.getinfo(name)
                if member.file_size > _MAX_TOOL_BYTES:
                    raise FfmpegUnavailable(
                        tr("ffmpeg 解壓縮後的檔案太大。", "The unpacked ffmpeg is larger than expected.")
                    )
                with bundle.open(member) as source, (staging / name).open("xb") as output:
                    shutil.copyfileobj(source, output)
            (staging / name).chmod(0o755)
            archive.unlink()
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target


def _download(url: str, size: int, sha256: str, archive: Path, on_progress: Callable[[int], None]) -> None:
    """One archive, refused as soon as it runs past its size and deleted if its digest is wrong."""
    digest = hashlib.sha256()
    request = Request(url, headers={"User-Agent": "Clipen"})
    try:
        with urlopen(request, timeout=30) as response, archive.open("xb") as output:
            while block := response.read(1024 * 1024):
                if output.tell() + len(block) > size:
                    raise FfmpegUnavailable(tr("ffmpeg 下載的檔案比預期大。", "The ffmpeg download is larger than expected."))
                digest.update(block)
                output.write(block)
                on_progress(len(block))
    except OSError as error:
        raise FfmpegUnavailable(
            tr("無法下載 ffmpeg，請確認網路後再試。", "Could not download ffmpeg; check your connection and try again.")
        ) from error
    if archive.stat().st_size != size or digest.hexdigest() != sha256:
        raise FfmpegUnavailable(
            tr(
                "ffmpeg 的檢查碼不符，已刪除下載的檔案；請稍後再試或回報問題。",
                "ffmpeg failed its checksum and was deleted; try again later or report the problem.",
            )
        )


def _install_windows(data_root: Path, target: Path, on_progress: Callable[[int, int], None]) -> Path:
    """The pinned essentials build: one archive, from which only ffmpeg.exe and ffprobe.exe are kept."""
    build = windows_build()
    if build is None:
        raise FfmpegUnavailable(missing_message())
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.staging-{uuid.uuid4().hex}"
    staging.mkdir(mode=0o700)
    done = 0

    def progress(count: int) -> None:
        nonlocal done
        done += count
        on_progress(done, build["size"])

    try:
        archive = staging / "ffmpeg.zip"
        _download(build["url"], build["size"], build["sha256"], archive, progress)
        with zipfile.ZipFile(archive) as bundle:
            for name, member_path in build["members"].items():
                member = bundle.getinfo(member_path)
                if member.file_size > _MAX_TOOL_BYTES:
                    raise FfmpegUnavailable(tr("ffmpeg 解壓縮後的檔案太大。", "The unpacked ffmpeg is larger than expected."))
                with bundle.open(member) as source, (staging / name).open("xb") as output:
                    shutil.copyfileobj(source, output)
        archive.unlink()
        staging.rename(target)
    except KeyError as error:
        shutil.rmtree(staging, ignore_errors=True)
        raise FfmpegUnavailable(
            tr("ffmpeg 的壓縮檔裡少了需要的檔案。", "The ffmpeg archive is missing a file Clipen needs.")
        ) from error
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target
