"""Standard-library-only source bootstrap used before Clipen dependencies exist."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shlex
import secrets
import shutil
import stat
import subprocess
import sys
import uuid
import venv
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Mapping, Sequence, TextIO

from clipen import __version__, file_lock, own_ffmpeg, places
from clipen.asr_release import (
    PROGRESS_RECORD_PREFIX,
    AsrRelease,
    choose_release,
    device_choice,
    gpu_trial_failed,
    quick_release_is_ready,
    release_root,
)
from clipen.i18n import current, normalize, save_language, saved_language, speaking, system_language, tr
from clipen.own_python import sealed_environment
from clipen.terminal import FRAME_OPEN, Terminal, display_width, interactive

_RUNTIME_SCHEMA = 1
# Rough download sizes, so the person knows what setup costs before agreeing to it.
_RUNTIME_DOWNLOAD_BYTES = 80_000_000
# Playwright's headless Chromium for macOS arm64 (build 1187) is an 86 MB download.
_CHROMIUM_DOWNLOAD_BYTES = 86_000_000
# Free space setup needs on the disk that holds the home folder: the downloads, unpacked, with room to spare.
_MIN_FREE_BYTES = 4_000_000_000
_SETUP_MARGIN_BYTES = 1_000_000_000
# Set by `--yes`: the person (or the AI acting for them) agreed to the whole setup up front, so no question
# is asked. Only an explicit --yes sets it; having no terminal never counts as agreeing.
ASSUME_YES = "CLIPEN_ASSUME_YES"
_PIP_VERSION = "26.2.1"
_SETUPTOOLS_VERSION = "84.0.0"
_WHEEL_VERSION = "0.48.0"
_PROFILE_START = "# >>> Clipen managed PATH >>>"
_PROFILE_END = "# <<< Clipen managed PATH <<<"
# Installed commands carry this exact line and reinstalling checks for it, so it stays as first written.
_COMMAND_MARKER = "# Managed by Clipen; rerun ./install or clipen install to update."
_MANAGED_COMMAND_PREFIX = "# Managed by Clipen;"
_REMOVABLE_DIRECTORIES = (
    "runtime",  # Legacy source runtime.
    "runtimes",
    "asr",
    "alignment",
    "models",
    "cache",
    "logs",
    "fonts",  # Open fonts the AI fetched by name.
    "ffmpeg",
    "cutout",  # The cutout model, set up the first time something is cut out.
    "provider-attempts",  # The AI's working copies for each run; finished work is already in the project.
    "workspace-instances",  # Which folders Clipen was started in, for `clipen stop`.
    # What `npx @clipen/clipen-cli` set up: Clipen's own Python and its copies of the program. They go
    # last, since the uninstaller itself runs from them.
    "app",
    "python",
)
_REMOVABLE_FILES = (
    "setup.json",  # Legacy setup receipt.
    "install-receipt.json",
    ".controller.json",
    ".controller.lock",
)


class BootstrapError(RuntimeError):
    """The managed source runtime could not be prepared safely."""


def clipen_data_root() -> Path:
    return places.data_root()


def _speech_release(data_root: Path | None = None) -> AsrRelease | None:
    """The speech recognition this computer sets up: MLX on a Mac, PyTorch on Windows (on the NVIDIA graphics
    card when it passes its check, or as `clipen speech` chose); None when Clipen has none pinned for it."""
    release = choose_release(data_root or clipen_data_root())
    return release if release is not None and release.pinned else None


def _speech_device_line(speech: AsrRelease, data_root: Path) -> str | None:
    """On Windows, which recognizer this is and why, so a wrong guess can be corrected with `clipen speech`."""
    if speech.backend != "torch":
        return None
    from clipen.asr_release import check_nvidia_gpu

    choice = device_choice(data_root)
    if choice != "auto":
        why = tr("你用 clipen speech 選的", "chosen with clipen speech")
    elif (failed := gpu_trial_failed(data_root)) is not None:
        why = tr(f"上次顯示卡試跑沒成功：{failed}", f"the graphics card failed its last trial: {failed}")
    else:
        check = check_nvidia_gpu()
        why = {
            "ok": tr(f"偵測到 {check.detail}", f"found {check.detail}"),
            "no_gpu": tr("沒有偵測到 NVIDIA 顯示卡", "no NVIDIA graphics card found"),
            "driver_too_old": tr(
                f"顯示卡驅動太舊（{check.detail}，需要 580 以上）",
                f"the graphics driver is too old ({check.detail}; 580 or newer is needed)",
            ),
            "gpu_too_old": tr(f"顯示卡太舊（{check.detail}）", f"the graphics card is too old ({check.detail})"),
            "not_enough_memory": tr(
                f"顯示卡記憶體不足 6 GB（{check.detail}）",
                f"the graphics card has under 6 GB of memory ({check.detail})",
            ),
        }[check.reason]
    where = tr("顯示卡", "the graphics card") if speech.device == "cuda" else tr("處理器", "the processor")
    return tr(
        f"語音辨識用{where}執行（{why}）；要換的話輸入 clipen speech gpu 或 cpu",
        f"Speech recognition runs on {where} ({why}); to change it, type clipen speech gpu or cpu",
    )


def _speech_supported() -> bool:
    return _speech_release() is not None


def _command_supported() -> bool:
    """The clipen command: a shell script on a Mac, clipen.exe on Windows (where pip's launcher is needed)."""
    if places.WINDOWS:
        from clipen import windows_command

        return windows_command.available()
    return True


def _command_file(data_root: Path) -> Path:
    if places.WINDOWS:
        from clipen import windows_command

        return windows_command.command_path(data_root)
    return data_root / "bin" / "clipen"


def _windows_command_bytes(repo_root: Path) -> bytes:
    from clipen import windows_command

    launcher = repo_root.resolve(strict=True) / "clipen"
    if launcher.is_symlink() or not launcher.is_file():
        raise BootstrapError(
            tr("Repo 內的 clipen launcher 不存在", "The clipen launcher in the repository is missing")
        )
    try:
        return windows_command.command_bytes(Path(sys.executable).resolve(), launcher)
    except OSError as error:
        raise BootstrapError(
            tr("無法建立 clipen 指令（找不到 pip 的啟動程式）", "Could not make the clipen command (pip's launcher is missing)")
        ) from error


def _install_windows_command(repo_root: Path, data_root: Path) -> Path:
    """clipen.exe in Clipen's bin folder, and that folder on the person's own PATH."""
    from clipen import windows_command

    bin_root = data_root / "bin"
    if bin_root.exists() and (bin_root.is_symlink() or not bin_root.is_dir()):
        raise BootstrapError(tr("Clipen bin 目錄不是安全的實體目錄", "Clipen's bin folder is not a safe, real folder"))
    bin_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    command_path = windows_command.command_path(data_root)
    if command_path.exists() or command_path.is_symlink():
        if command_path.is_symlink() or not command_path.is_file():
            raise BootstrapError(
                tr("Clipen 指令位置已被不安全的檔案占用", "An unsafe file is in the way of the clipen command")
            )
        if not windows_command.is_managed(command_path):
            raise BootstrapError(
                tr(
                    "Clipen 指令位置已有其他程式，未進行覆寫",
                    "Another program already uses the clipen command, so it was not overwritten",
                )
            )
    contents = _windows_command_bytes(repo_root)
    staging = bin_root / f".clipen-{os.getpid()}.exe"
    try:
        staging.write_bytes(contents)
        os.replace(staging, command_path)
    finally:
        if staging.exists():
            staging.unlink()
    try:
        windows_command.add_to_user_path(bin_root)
    except OSError as error:
        raise BootstrapError(
            tr("無法把 Clipen 加進你的 PATH", "Could not add Clipen to your PATH")
        ) from error
    return command_path


def _toml_multiline_string(line: bytes, quote: bytes | None) -> bytes | None:
    """Track quoted strings so table-looking text inside TOML strings stays opaque."""
    index = 0
    while index < len(line):
        if quote is not None:
            if quote.startswith(b'"') and line[index : index + 1] == b"\\":
                index += 2
            elif line.startswith(quote, index):
                index += len(quote)
                quote = None
            else:
                index += 1
        elif line[index : index + 1] == b"#":
            break
        elif line[index : index + 1] in (b'"', b"'"):
            character = line[index : index + 1]
            quote = character * 3 if line.startswith(character * 3, index) else character
            index += len(quote)
        else:
            index += 1
    return quote if quote is not None and len(quote) == 3 else None


def _replace_project_version(contents: bytes, version: bytes) -> bytes:
    """Normalize only a literal [project].version, without requiring TOML packages."""
    in_project = False
    multiline = None
    result = []
    for line in contents.splitlines(keepends=True):
        if multiline is None and re.match(rb"^[ \t]*\[", line):
            in_project = bool(re.fullmatch(rb"[ \t]*\[project\][ \t]*(?:#[^\r\n]*)?(?:\r?\n)?", line))
        if multiline is None and in_project:
            match = re.fullmatch(
                rb"[ \t]*version[ \t]*=[ \t]*(['\"])([A-Za-z0-9.!+_-]+)\1[ \t]*(?:#[^\r\n]*)?(?:\r?\n)?",
                line,
            )
            if match:
                line = line[: match.start(2)] + version + line[match.end(2) :]
        multiline = _toml_multiline_string(line, multiline)
        result.append(line)
    return b"".join(result)


def runtime_fingerprint(repo_root: Path) -> str:
    # Retain the original development-version hash so existing runtimes remain valid.
    return _runtime_fingerprint(repo_root, project_version=b"0.0.0")


def _runtime_fingerprint(repo_root: Path, *, project_version: bytes | None) -> str:
    digest = hashlib.sha256()
    digest.update(f"schema={_RUNTIME_SCHEMA}\n".encode())
    digest.update(f"python={sys.version_info.major}.{sys.version_info.minor}\n".encode())
    # The interpreter the runtime is built on: one built on another Python (a person's pyenv or Homebrew)
    # is rebuilt on Clipen's own, so removing theirs can never break Clipen.
    digest.update(f"interpreter={Path(sys.base_prefix).resolve()}\n".encode())
    digest.update(f"platform={platform.system()}-{platform.machine()}\n".encode())
    digest.update(f"repo={repo_root.resolve(strict=True)}\n".encode())
    digest.update(f"bootstrap-tools={_PIP_VERSION},{_SETUPTOOLS_VERSION},{_WHEEL_VERSION}\n".encode())
    for relative in (
        "pyproject.toml",
        "requirements/runtime.txt",
        "requirements/asr-runtime.txt",
    ):
        path = repo_root / relative
        if not path.is_file() or path.is_symlink():
            raise BootstrapError(
                tr(f"缺少必要的 runtime 定義：{relative}", f"A required runtime definition is missing: {relative}")
            )
        digest.update(relative.encode())
        contents = path.read_bytes()
        if relative == "pyproject.toml" and project_version is not None:
            contents = _replace_project_version(contents, project_version)
        digest.update(contents)
    return digest.hexdigest()[:16]


def runtime_python(runtime: Path) -> Path:
    return places.venv_python(runtime)


def _receipt_path(runtime: Path) -> Path:
    return runtime / "clipen-runtime.json"


def runtime_is_ready(runtime: Path, fingerprint: str, repo_root: Path) -> bool:
    if runtime.is_symlink() or not runtime.is_dir():
        return False
    python = runtime_python(runtime)
    receipt_path = _receipt_path(runtime)
    if python.is_symlink() or not python.is_file() or not os.access(python, os.X_OK):
        return False
    if receipt_path.is_symlink() or not receipt_path.is_file():
        return False
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    return (
        isinstance(receipt, dict)
        and receipt.get("schema") == _RUNTIME_SCHEMA
        and receipt.get("fingerprint") == fingerprint
        and receipt.get("repo_root") == str(repo_root.resolve(strict=True))
    )


def _ready_runtime(root: Path, fingerprint: str, repo_root: Path) -> Path | None:
    if root.is_symlink():
        return None
    runtime = root / fingerprint
    if runtime_is_ready(runtime, fingerprint, repo_root):
        return runtime
    if runtime.exists() or runtime.is_symlink():
        return None
    # Older receipts used the unnormalized project version. Reconstruct their
    # exact hash using installed package metadata; all other inputs must match.
    for candidate in sorted(root.glob("[0-9a-f]" * 16)):
        if not runtime_is_ready(candidate, candidate.name, repo_root):
            continue
        library = candidate / "lib"
        python_library = library / f"python{sys.version_info.major}.{sys.version_info.minor}"
        packages = python_library / "site-packages"
        if any(path.is_symlink() for path in (library, python_library, packages)):
            continue
        for metadata in sorted(packages.glob("clipen-*.dist-info")):
            if metadata.is_symlink() or not metadata.is_dir():
                continue
            version = metadata.name[len("clipen-") : -len(".dist-info")].encode()
            if (
                re.fullmatch(rb"[A-Za-z0-9.!+_-]+", version)
                and _runtime_fingerprint(repo_root, project_version=version) == candidate.name
            ):
                return candidate
    return None


def _assume_yes() -> bool:
    return os.environ.get(ASSUME_YES) == "1"


def _check_free_space(folder: Path, need: int = _MIN_FREE_BYTES) -> None:
    """Stop before anything is downloaded when the disk cannot hold the setup."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if free < need:
        raise BootstrapError(
            tr(
                f"硬碟空間不夠：Clipen 需要至少 {_size(need)} 可用空間，目前剩 {_size(free)}，"
                f"還差 {_size(need - free)}。清出空間後再安裝一次。",
                f"Not enough disk space: Clipen needs at least {_size(need)} free and "
                f"{_size(free)} is left, {_size(need - free)} short. Free some space and install again.",
            )
        )


def _confirm_setup(
    stdin: TextIO,
    stdout: TextIO,
    *,
    command_path: Path | None = None,
    profile_path: Path | None = None,
    asr_root: Path | None = None,
    include_runtime: bool = True,
    include_ffmpeg: bool = False,
    data_root: Path | None = None,
) -> bool:
    """One short screen: how much is downloaded, how long it takes, and what changes on the Mac."""
    speech = _speech_release(data_root)
    need = _MIN_FREE_BYTES
    if asr_root is not None and speech is not None:
        # Windows with an NVIDIA card sets up about 8.7 GB of speech recognition, more than the 4 GB that covers
        # a Mac or the processor-only setup; about 1 GB more holds the runtime, browser and download staging.
        need = max(need, speech.installed_bytes + _SETUP_MARGIN_BYTES)
    _check_free_space(Path.home(), need)
    terminal = Terminal(stdout)
    download = (_RUNTIME_DOWNLOAD_BYTES if include_runtime else 0) + (
        speech.download_bytes if asr_root is not None and speech is not None else 0
    )
    if include_ffmpeg:
        download += own_ffmpeg.download_bytes()
    if not any(_browser_cache(Path.home()).glob("chromium_headless_shell-*/INSTALLATION_COMPLETE")):
        download += _CHROMIUM_DOWNLOAD_BYTES
    lines = [tr(f"需要下載約 {terminal.bold(_size(download))}", f"Downloads about {terminal.bold(_size(download))}")]
    if asr_root is not None:
        lines[0] += tr("（大部分是語音辨識模型）", " (mostly the speech recognition model)")
        lines.append(tr("依網路速度大約 5–15 分鐘", "About 5–15 minutes, depending on your connection"))
        device_line = None if speech is None else _speech_device_line(speech, data_root or places.data_root())
        if device_line:
            lines.append(device_line)
    if command_path is not None and places.WINDOWS:
        lines.append(
            tr(
                f"會新增 {terminal.bold('clipen')} 指令（把 Clipen 的資料夾加進你的使用者 PATH），之後開新的終端機視窗輸入 clipen codex 就能開始",
                f"Adds the {terminal.bold('clipen')} command (Clipen's folder joins your user PATH); afterwards open a new terminal and type clipen codex to start",
            )
        )
    elif command_path is not None and profile_path is not None:
        lines.append(
            tr(
                f"會新增 {terminal.bold('clipen')} 指令（在 {profile_path.name} 加一行 PATH），之後直接輸入 clipen codex 就能開始",
                f"Adds the {terminal.bold('clipen')} command (one PATH line in {profile_path.name}); afterwards just type clipen codex to start",
            )
        )
    fine_print = [
        tr(
            f"全部放在 {_shown(data_root or places.data_root())}，不會安裝或修改你電腦上的其他程式，也不需要系統管理員權限",
            f"Everything goes in {_shown(data_root or places.data_root())}; nothing else on your computer is installed or changed, "
            "and no administrator rights are needed",
        ),
        tr(
            "想移除時輸入 clipen uninstall，作品與毛片會保留",
            "To remove it, type clipen uninstall; your projects and footage stay",
        ),
    ]
    if asr_root is not None and speech is not None:
        runtime = "MLX Speech" if speech.backend == "mlx" else "PyTorch"
        fine_print.insert(
            0,
            tr(
                f"語音辨識模型 {speech.model_name} 採 Apache-2.0，執行程式 {runtime} 採 {speech.software_license}",
                f"Speech model {speech.model_name} is Apache-2.0; the {runtime} runtime is {speech.software_license}",
            ),
        )
    terminal.note(
        tr("安裝 Clipen", "Install Clipen")
        if include_runtime
        else tr("Clipen 需要完成設定", "Clipen needs to finish setting up"),
        lines,
        fine_print,
    )
    if _assume_yes():
        terminal.step(tr("已用 --yes 同意安裝", "Agreed to the install with --yes"))
        return True
    if not interactive(stdin):
        raise BootstrapError(
            tr(
                "第一次設定需要在互動式終端機中確認，或加上 --yes 一次同意。",
                "First-time setup needs confirming in an interactive terminal, or agreeing up front with --yes.",
            )
        )
    return terminal.confirm(tr("開始安裝？", "Start the install?"), stdin)


def _shown(path: Path) -> str:
    """A path as the person reads it, with their home folder as ~ on a Mac."""
    if places.WINDOWS:
        return str(path)
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _size(count: int) -> str:
    return f"{count / 1_000_000_000:.1f} GB" if count >= 1_000_000_000 else f"{round(count / 1_000_000)} MB"


# What the web UI is built from, inside apps/web.
_WEB_SOURCES = ("src", "public", "index.html", "package.json", "package-lock.json", "vite.config.ts", "tsconfig.json")


def _newest_web_source(web: Path) -> float:
    newest = 0.0
    for name in _WEB_SOURCES:
        path = web / name
        files = path.rglob("*") if path.is_dir() else [path]
        newest = max([newest, *(item.stat().st_mtime for item in files if item.is_file())])
    return newest


def ensure_web_build(repo_root: Path, stream: TextIO = sys.stdout) -> None:
    """A source checkout builds its web UI when it is missing or older than its sources.

    The npm package ships the UI already built and carries no web sources, so it skips this.
    """
    web = repo_root / "apps" / "web"
    if not (web / "package.json").is_file():
        return
    built = web / "dist" / "index.html"
    if built.is_file() and built.stat().st_mtime >= _newest_web_source(web):
        return
    npm = shutil.which("npm")
    if npm is None:
        raise BootstrapError(
            tr(
                "從原始碼執行 Clipen 需要 Node.js 20.19 或 22.12 以上來建立操作介面：https://nodejs.org",
                "Running Clipen from source needs Node.js 20.19 or 22.12 or later to build the interface: https://nodejs.org",
            )
        )
    quiet = {"cwd": web, "check": True, "stdout": subprocess.DEVNULL}
    with Terminal(stream).spinner(tr("正在建立 Clipen 操作介面", "Building the Clipen interface")) as spinner:
        if not (web / "node_modules").is_dir():
            subprocess.run([npm, "ci", "--no-audit", "--no-fund"], **quiet)
        subprocess.run([npm, "run", "build"], **quiet)
        spinner.done(tr("操作介面建立完成", "Interface built"))


def _install_hint(repo_root: Path) -> str:
    """How this copy of Clipen is set up again: from npm (npx) or from a source checkout."""
    return f"{places.npx()} @clipen/clipen-cli install" if (repo_root / ".clipen-npm").is_file() else "./clipen install"


def _browser_cache(home: Path) -> Path:
    """Where Playwright keeps the browsers it downloads."""
    return places.browser_cache(home)


def _headless_shell(runtime: Path, home: Path) -> Path | None:
    """The headless Chromium this runtime's Playwright launches, from the build it names in browsers.json."""
    listings = [packages / "playwright/driver/package/browsers.json" for packages in places.venv_site_packages(runtime)]
    for listing in listings:
        try:
            browsers = json.loads(listing.read_text(encoding="utf-8"))["browsers"]
            revision = next(entry["revision"] for entry in browsers if entry["name"] == "chromium-headless-shell")
        except (OSError, ValueError, KeyError, TypeError, StopIteration):
            continue
        return _browser_cache(home) / f"chromium_headless_shell-{revision}"
    return None


def _chrome_ready(runtime: Path, home: Path) -> bool:
    """Free designs are drawn in Playwright's headless Chromium.

    It is a plain program, so drawing a graphic shows nothing on screen. Google Chrome also draws
    them, but each launch puts its icon in the Dock for a moment, which flickers on every graphic.
    """
    shell = _headless_shell(runtime, home)
    return shell is not None and (shell / "INSTALLATION_COMPLETE").is_file()


def _has_google_chrome(home: Path) -> bool:
    apps = [Path("/Applications/Google Chrome.app"), home / "Applications" / "Google Chrome.app"]
    if places.WINDOWS:
        apps = [
            Path(os.environ.get(name, "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
            for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
            if os.environ.get(name)
        ]
    return any(app.exists() for app in apps)


def _ensure_chrome(runtime: Path, data_root: Path, home: Path, stdout: TextIO) -> None:
    if _chrome_ready(runtime, home):
        return
    log_root = data_root / "logs"
    log_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    terminal = Terminal(stdout)
    command = (str(runtime_python(runtime)), "-m", "playwright", "install", "chromium-headless-shell")
    try:
        with (
            terminal.spinner(
                tr("正在下載繪製畫面用的瀏覽器（Chromium）", "Downloading the browser used to draw graphics (Chromium)")
            ) as spinner,
            (log_root / "bootstrap-chromium.log").open("w", encoding="utf-8") as log,
        ):
            _run_logged(command, cwd=runtime, log=log)
            spinner.done(tr("瀏覽器就緒", "Browser ready"))
    except (BootstrapError, OSError, subprocess.TimeoutExpired):
        if not _has_google_chrome(home):
            raise
        # Graphics are still drawn, in Google Chrome; the next start tries the download again.
        terminal.warn(
            tr(
                "瀏覽器下載失敗，先用 Google Chrome 繪製畫面；下次啟動會再試一次。",
                "The browser download failed; Google Chrome draws graphics for now, and the next start tries again.",
            )
        )


def _ensure_ffmpeg(data_root: Path, environment: Mapping[str, str], stdout: TextIO) -> None:
    """Films are cut with ffmpeg; a Mac without it gets Clipen's own, kept in Clipen's folder."""
    if not own_ffmpeg.needed(data_root, environment):
        return
    if not own_ffmpeg.downloadable():
        raise BootstrapError(own_ffmpeg.missing_message())
    terminal = Terminal(stdout)
    label = tr("正在下載影片處理工具（ffmpeg）", "Downloading the video tools (ffmpeg)")
    with terminal.spinner(label) as spinner:

        def progress(done: int, total: int) -> None:
            spinner.update(f"{label}  {terminal.progress_bar(done * 100 // total)} {_size(done)} / {_size(total)}")

        try:
            own_ffmpeg.install(data_root, progress)
        except own_ffmpeg.FfmpegUnavailable as error:
            raise BootstrapError(str(error)) from error
        spinner.done(tr("影片處理工具就緒", "Video tools ready"))


def _command_script(repo_root: Path) -> str:
    launcher = repo_root.resolve(strict=True) / "clipen"
    if launcher.is_symlink() or not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise BootstrapError(
            tr(
                "Repo 內的 clipen launcher 不存在或不可執行",
                "The clipen launcher in the repository is missing or not executable",
            )
        )
    # Run the launcher with the Python that set Clipen up: a Mac's own python3 is too old.
    python = Path(sys.executable).resolve()
    # -I: the person's PYTHONPATH, PYTHONHOME and user site never reach Clipen's Python.
    return f'#!/bin/sh\n{_COMMAND_MARKER}\nexec {shlex.quote(str(python))} -I {shlex.quote(str(launcher))} "$@"\n'


def _shell_profile(home: Path, environment: Mapping[str, str]) -> Path:
    shell = Path(environment.get("SHELL", "")).name
    if shell == "zsh" or (not shell and sys.platform == "darwin"):
        return home / ".zshrc"
    if shell == "bash":
        return home / (".bash_profile" if sys.platform == "darwin" else ".bashrc")
    raise BootstrapError(
        tr(
            "目前只能自動設定 zsh 或 bash；請將 Clipen 的 bin 目錄手動加入 PATH",
            "Only zsh and bash can be set up automatically; add Clipen's bin folder to PATH yourself",
        )
    )


def _profile_block(bin_root: Path) -> str:
    return f'{_PROFILE_START}\nexport PATH={shlex.quote(str(bin_root))}:"$PATH"\n{_PROFILE_END}'


def _replace_profile_block(contents: str, block: str) -> str:
    if contents.count(_PROFILE_START) > 1 or contents.count(_PROFILE_END) > 1:
        raise BootstrapError(
            tr(
                "shell 設定中有重複的 Clipen PATH 區塊，請先保留並回報問題",
                "Your shell settings have a duplicate Clipen PATH block; keep it and report the problem",
            )
        )
    start = contents.find(_PROFILE_START)
    end = contents.find(_PROFILE_END)
    if (start < 0) != (end < 0) or (start >= 0 and end < start):
        raise BootstrapError(
            tr(
                "shell 設定中的 Clipen PATH 區塊不完整，請先保留並回報問題",
                "The Clipen PATH block in your shell settings is incomplete; keep it and report the problem",
            )
        )
    if start >= 0:
        end += len(_PROFILE_END)
        updated = contents[:start] + block + contents[end:]
    else:
        separator = "" if not contents or contents.endswith("\n") else "\n"
        updated = f"{contents}{separator}{block}\n"
    return updated


def _remove_profile_block(contents: str) -> str:
    if contents.count(_PROFILE_START) > 1 or contents.count(_PROFILE_END) > 1:
        raise BootstrapError(
            tr(
                "shell 設定中有重複的 Clipen PATH 區塊，未進行移除",
                "Your shell settings have a duplicate Clipen PATH block, so nothing was removed",
            )
        )
    start = contents.find(_PROFILE_START)
    end = contents.find(_PROFILE_END)
    if (start < 0) != (end < 0) or (start >= 0 and end < start):
        raise BootstrapError(
            tr(
                "shell 設定中的 Clipen PATH 區塊不完整，未進行移除",
                "The Clipen PATH block in your shell settings is incomplete, so nothing was removed",
            )
        )
    if start < 0:
        return contents
    end += len(_PROFILE_END)
    if end < len(contents) and contents[end] == "\n":
        end += 1
    elif start > 0 and contents[start - 1] == "\n":
        start -= 1
    return contents[:start] + contents[end:]


def _atomic_write(path: Path, contents: str, mode: int) -> None:
    staging = path.parent / f".{path.name}.clipen-{uuid.uuid4().hex}.tmp"
    try:
        with staging.open("x", encoding="utf-8") as output:
            output.write(contents)
            output.flush()
            os.fsync(output.fileno())
        staging.chmod(mode)
        os.replace(staging, path)
    finally:
        if staging.exists() and not staging.is_symlink():
            staging.unlink()


def _install_command(
    repo_root: Path,
    data_root: Path,
    home: Path,
    environment: Mapping[str, str],
) -> tuple[Path, Path | None]:
    if places.WINDOWS:
        return _install_windows_command(repo_root, data_root), None
    bin_root = data_root / "bin"
    if bin_root.exists() and (bin_root.is_symlink() or not bin_root.is_dir()):
        raise BootstrapError(tr("Clipen bin 目錄不是安全的實體目錄", "Clipen's bin folder is not a safe, real folder"))
    bin_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    command_path = bin_root / "clipen"
    script = _command_script(repo_root)
    if command_path.exists() or command_path.is_symlink():
        if command_path.is_symlink() or not command_path.is_file():
            raise BootstrapError(
                tr("Clipen 指令位置已被不安全的檔案占用", "An unsafe file is in the way of the clipen command")
            )
        try:
            existing_command = command_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise BootstrapError(
                tr("無法安全讀取既有的 Clipen 指令", "The existing clipen command cannot be read safely")
            ) from error
        if _COMMAND_MARKER not in existing_command:
            raise BootstrapError(
                tr(
                    "Clipen 指令位置已有其他程式，未進行覆寫",
                    "Another program already uses the clipen command, so it was not overwritten",
                )
            )

    profile_path = _shell_profile(home, environment)
    if profile_path.exists() or profile_path.is_symlink():
        if profile_path.is_symlink() or not profile_path.is_file():
            raise BootstrapError(
                tr(
                    "shell 設定檔不是安全的實體檔案，未進行修改",
                    "Your shell settings file is not a safe, real file, so it was not changed",
                )
            )
        try:
            profile = profile_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise BootstrapError(
                tr("無法安全讀取 shell 設定檔", "Your shell settings file cannot be read safely")
            ) from error
        profile_mode = stat.S_IMODE(profile_path.stat().st_mode)
    else:
        profile = ""
        profile_mode = 0o600
    updated_profile = _replace_profile_block(profile, _profile_block(bin_root))

    _atomic_write(command_path, script, 0o700)
    if updated_profile != profile:
        _atomic_write(profile_path, updated_profile, profile_mode)
    return command_path, profile_path


def _command_is_ready(
    repo_root: Path,
    data_root: Path,
    home: Path,
    environment: Mapping[str, str],
) -> bool:
    try:
        if places.WINDOWS:
            from clipen import windows_command

            command_path = windows_command.command_path(data_root)
            return (
                not command_path.is_symlink()
                and command_path.is_file()
                and command_path.read_bytes() == _windows_command_bytes(repo_root)
                and windows_command.on_user_path(data_root / "bin")
            )
        command_path = data_root / "bin" / "clipen"
        profile_path = _shell_profile(home, environment)
        return (
            not command_path.is_symlink()
            and command_path.is_file()
            and command_path.read_text(encoding="utf-8") == _command_script(repo_root)
            and not profile_path.is_symlink()
            and profile_path.is_file()
            and _profile_block(data_root / "bin") in profile_path.read_text(encoding="utf-8")
        )
    except (BootstrapError, OSError, UnicodeError):
        return False


@contextmanager
def _bootstrap_lock(runtime_root: Path) -> Iterator[None]:
    lock_path = runtime_root / ".bootstrap.lock"
    with lock_path.open("a+b") as lock:
        file_lock.lock(lock.fileno())
        try:
            yield
        finally:
            file_lock.unlock(lock.fileno())


def _run_logged(command: Sequence[str], *, cwd: Path, log: TextIO) -> None:
    completed = subprocess.run(
        list(command),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=15 * 60,
        env=sealed_environment(os.environ),
    )
    if completed.returncode != 0:
        raise BootstrapError(
            tr(
                f"runtime 安裝命令失敗（結束代碼 {completed.returncode}）",
                f"The runtime install command failed (exit code {completed.returncode})",
            )
        )


def _install_runtime(staging: Path, repo_root: Path, fingerprint: str, log_path: Path) -> None:
    venv.EnvBuilder(with_pip=True, clear=False, symlinks=False).create(staging)
    python = runtime_python(staging)
    if not python.is_file():
        raise BootstrapError(tr("無法建立 Clipen 執行環境", "Could not create Clipen's runtime"))

    with log_path.open("w", encoding="utf-8") as log:
        _run_logged(
            (
                str(python),
                "-m",
                "pip",
                "install",
                f"pip=={_PIP_VERSION}",
                f"setuptools=={_SETUPTOOLS_VERSION}",
                f"wheel=={_WHEEL_VERSION}",
            ),
            cwd=repo_root,
            log=log,
        )
        _run_logged(
            (
                str(python),
                "-m",
                "pip",
                "install",
                "--requirement",
                str(repo_root / "requirements" / "runtime.txt"),
            ),
            cwd=repo_root,
            log=log,
        )
        _run_logged(
            (
                str(python),
                "-m",
                "pip",
                "install",
                "--no-deps",
                "--no-build-isolation",
                "--editable",
                str(repo_root),
            ),
            cwd=repo_root,
            log=log,
        )

    receipt = {
        "schema": _RUNTIME_SCHEMA,
        "fingerprint": fingerprint,
        "repo_root": str(repo_root.resolve(strict=True)),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "platform": f"{platform.system()}-{platform.machine()}",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    receipt_path = _receipt_path(staging)
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    receipt_path.chmod(0o600)


def _install_asr_bundle(
    runtime: Path,
    repo_root: Path,
    data_root: Path,
    log_path: Path,
    stdout: TextIO,
) -> None:
    command = (
        str(runtime_python(runtime)),
        "-m",
        "clipen.analysis.setup_cli",
        "--data-root",
        str(data_root),
        "--requirements",
        str(repo_root / "requirements" / "asr-runtime.txt"),
    )
    captured = 0
    process: subprocess.Popen[str] | None = None
    terminal = Terminal(stdout)
    progress_active = False
    frame = 0
    # Without a terminal the progress is plain lines, one each time it moves on by a tenth or a step.
    last_plain = None
    try:
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command,
                cwd=repo_root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env={
                    **sealed_environment(os.environ),
                    "CLIPEN_REPO_ROOT": str(repo_root),
                },
            )
            assert process.stdout is not None
            for line in process.stdout:
                captured += len(line.encode("utf-8"))
                if captured > 4 * 1024 * 1024:
                    process.terminate()
                    raise BootstrapError(
                        tr("語音辨識設定輸出超過安全上限", "The speech recognition setup printed more than allowed")
                    )
                is_progress = line.startswith(PROGRESS_RECORD_PREFIX)
                visible_line = line[len(PROGRESS_RECORD_PREFIX) :].rstrip("\r\n") if is_progress else line
                log.write(f"{visible_line}\n" if is_progress else visible_line)
                log.flush()
                if is_progress and terminal.live:
                    terminal.overwrite(_progress_display(terminal, visible_line, frame))
                    progress_active = True
                    frame += 1
                    continue
                if is_progress:
                    plain = _plain_progress(visible_line)
                    if plain is not None:
                        if plain[0] != last_plain:
                            last_plain = plain[0]
                            terminal.write(f"{terminal.paint('90', '│')}  {plain[1]}")
                        continue
                if progress_active:
                    terminal.write()
                    progress_active = False
                text = visible_line.rstrip("\r\n")
                if text.startswith("✓ "):
                    terminal.step(text[2:])
                else:
                    terminal.write(f"{terminal.paint('90', '│')}  {text}")
            if progress_active:
                terminal.write()
                progress_active = False
            returncode = process.wait()
    except BaseException:
        if progress_active:
            terminal.write()
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        raise
    if returncode != 0:
        raise BootstrapError(
            tr(
                f"本機語音辨識設定失敗；診斷紀錄：{log_path}",
                f"Setting up local speech recognition failed; log: {log_path}",
            )
        )


def _plain_progress(line: str) -> tuple[tuple[int, str], str] | None:
    """A progress record as one plain line, keyed by its tenth and step so repeats can be dropped."""
    match = re.match(r"[━─]+ +(\d+)% +([^·]*)", line)
    if match is None:
        return None
    percent, step = int(match.group(1)), match.group(2).strip()
    return (percent // 10, step), f"{percent}%  {step}"


def _progress_display(terminal: Terminal, line: str, frame: int) -> str:
    """The installer's progress record, redrawn with a spinner and the brand-coloured bar."""
    bar = re.match(r"([━─]+) +(\d+)%(.*)", line)
    symbol = terminal.paint("35", "◒◐◓◑"[frame % 4])
    if bar is None:
        return f"{symbol}  {line}"
    return f"{symbol}  {terminal.progress_bar(int(bar.group(2)), len(bar.group(1)))} {terminal.bold(bar.group(2) + '%')}{bar.group(3)}"


def ensure_runtime(
    repo_root: Path,
    *,
    data_root: Path | None = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    confirmed: bool = False,
) -> Path | None:
    repo_root = repo_root.resolve(strict=True)
    fingerprint = runtime_fingerprint(repo_root)
    root = (data_root or clipen_data_root()) / "runtimes"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink():
        raise BootstrapError(
            tr("Clipen runtime 根目錄不能是 symbolic link", "Clipen's runtime folder cannot be a symbolic link")
        )
    runtime = root / fingerprint

    with _bootstrap_lock(root):
        ready = _ready_runtime(root, fingerprint, repo_root)
        if ready is not None:
            return ready
        if runtime.exists():
            raise BootstrapError(
                tr(
                    f"Clipen runtime 不完整，請先保留此目錄並回報問題：{runtime}",
                    f"Clipen's runtime is incomplete; keep this folder and report the problem: {runtime}",
                )
            )
        if not confirmed and not _confirm_setup(stdin, stdout, data_root=data_root):
            Terminal(stdout).outro(tr("已取消，沒有建立 Clipen runtime。", "Cancelled; no Clipen runtime was created."))
            return None

        staging = root / f".{fingerprint}.staging-{uuid.uuid4().hex}"
        log_root = (data_root or clipen_data_root()) / "logs"
        log_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        log_path = log_root / f"bootstrap-{fingerprint}.log"
        try:
            with Terminal(stdout).spinner(tr("正在準備 Clipen 執行環境", "Preparing Clipen's runtime")) as spinner:
                staging.mkdir(mode=0o700)
                _install_runtime(staging, repo_root, fingerprint, log_path)
                staging.rename(runtime)
                spinner.done(tr("執行環境就緒", "Runtime ready"))
        except Exception:
            if staging.exists() and not staging.is_symlink():
                shutil.rmtree(staging)
            raise
        return runtime


def ensure_installation(
    repo_root: Path,
    *,
    data_root: Path | None = None,
    home: Path | None = None,
    environment: Mapping[str, str] | None = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> Path | None:
    repo_root = repo_root.resolve(strict=True)
    selected_data_root = data_root or clipen_data_root()
    selected_home = home or Path.home()
    selected_environment = environment if environment is not None else os.environ
    if not places.supported():
        raise BootstrapError(
            tr(
                "目前只支援 Apple 晶片的 Mac 和 64 位元 Windows",
                "Clipen supports Apple silicon Macs and 64-bit Windows",
            )
        )
    fingerprint = runtime_fingerprint(repo_root)
    ready = _ready_runtime(selected_data_root / "runtimes", fingerprint, repo_root)
    runtime = ready or selected_data_root / "runtimes" / fingerprint
    asr_requirements = repo_root / "requirements" / "asr-runtime.txt"
    runtime_ready = ready is not None
    speech = _speech_release(selected_data_root)
    asr_ready = speech is None or quick_release_is_ready(selected_data_root, asr_requirements, speech)
    command_ready = not _command_supported() or _command_is_ready(
        repo_root, selected_data_root, selected_home, selected_environment
    )

    if not runtime_ready or not asr_ready:
        command_path = _command_file(selected_data_root)
        profile_path = None if command_ready or places.WINDOWS else _shell_profile(selected_home, selected_environment)
        if not _confirm_setup(
            stdin,
            stdout,
            command_path=None if command_ready else command_path,
            profile_path=None if command_ready else profile_path,
            asr_root=None if asr_ready or speech is None else release_root(selected_data_root, speech),
            include_runtime=not runtime_ready,
            include_ffmpeg=own_ffmpeg.needed(selected_data_root, selected_environment) and own_ffmpeg.downloadable(),
            data_root=selected_data_root,
        ):
            Terminal(stdout).outro(
                tr("已取消，既有 Clipen 資料沒有變動。", "Cancelled; your Clipen data is unchanged.")
            )
            return None
        if not runtime_ready:
            installed_runtime = ensure_runtime(
                repo_root,
                data_root=selected_data_root,
                stdin=stdin,
                stdout=stdout,
                confirmed=True,
            )
            if installed_runtime is None:
                return None
            runtime = installed_runtime
        # A rebuilt runtime may be on a different Python from the one speech recognition was set up on.
        if speech is not None and (not asr_ready or not runtime_ready):
            log_root = selected_data_root / "logs"
            log_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if log_root.is_symlink():
                raise BootstrapError(
                    tr("Clipen log 目錄不能是 symbolic link", "Clipen's log folder cannot be a symbolic link")
                )
            asr_log = log_root / f"bootstrap-asr-{fingerprint}.log"
            Terminal(stdout).write(Terminal(stdout).paint("90", "│"))
            _install_asr_bundle(
                runtime,
                repo_root,
                selected_data_root,
                asr_log,
                stdout,
            )
            # A graphics card that failed its trial leaves the processor's recognizer installed instead.
            speech = _speech_release(selected_data_root) or speech
            if not quick_release_is_ready(selected_data_root, asr_requirements, speech):
                raise BootstrapError(
                    tr(
                        f"語音辨識安裝未通過啟動檢查；診斷紀錄：{asr_log}",
                        f"The speech recognition install failed its start-up check; log: {asr_log}",
                    )
                )
        _ensure_chrome(runtime, selected_data_root, selected_home, stdout)
        _ensure_ffmpeg(selected_data_root, selected_environment, stdout)
        if not command_ready:
            _install_command(repo_root, selected_data_root, selected_home, selected_environment)
            Terminal(stdout).step(tr("已新增 clipen 指令", "Added the clipen command"))
        return runtime

    agreed = _assume_yes()
    if interactive(stdin) or agreed:
        _ensure_chrome(runtime, selected_data_root, selected_home, stdout)
        _ensure_ffmpeg(selected_data_root, selected_environment, stdout)

    if not command_ready:
        if not interactive(stdin) and not agreed:
            return runtime
        terminal = Terminal(stdout)
        command_path = _command_file(selected_data_root)
        terminal.note(
            tr("Clipen 需要完成一次指令設定", "Clipen needs to set up its command once"),
            [
                tr(f"將建立：{command_path}", f"Creates: {command_path}"),
                tr(
                    f"將把 {command_path.parent} 加進你的使用者 PATH",
                    f"Adds {command_path.parent} to your user PATH",
                )
                if places.WINDOWS
                else tr(
                    f"將更新 PATH：{_shell_profile(selected_home, selected_environment)}",
                    f"Updates PATH in: {_shell_profile(selected_home, selected_environment)}",
                ),
            ],
        )
        if not agreed and not terminal.confirm(tr("完成設定？", "Finish setting up?"), stdin):
            terminal.warn(
                tr(
                    f"已略過；可再次執行 {_install_hint(repo_root)} 完成指令設定。",
                    f"Skipped; run {_install_hint(repo_root)} again to set up the command.",
                )
            )
            return runtime
        _install_command(repo_root, selected_data_root, selected_home, selected_environment)
        Terminal(stdout).step(tr("已新增 clipen 指令", "Added the clipen command"))
    return runtime


def completed_runtime(repo_root: Path, *, data_root: Path | None = None) -> Path:
    """Return the installed runtime without performing setup or downloads."""

    repo_root = repo_root.resolve(strict=True)
    selected_data_root = data_root or clipen_data_root()
    if not places.supported():
        raise BootstrapError(
            tr(
                "目前只支援 Apple 晶片的 Mac 和 64 位元 Windows",
                "Clipen supports Apple silicon Macs and 64-bit Windows",
            )
        )
    fingerprint = runtime_fingerprint(repo_root)
    runtime = _ready_runtime(selected_data_root / "runtimes", fingerprint, repo_root)
    requirements = repo_root / "requirements" / "asr-runtime.txt"
    speech = _speech_release(selected_data_root)
    speech_ready = speech is None or quick_release_is_ready(selected_data_root, requirements, speech)
    if runtime is None or not speech_ready:
        raise BootstrapError(
            tr(
                f"Clipen 尚未完成安裝；第一次請執行 {_install_hint(repo_root)}，已有 clipen 指令時可執行 clipen install 修復",
                f"Clipen is not fully installed. The first time, run {_install_hint(repo_root)}; "
                "if you have the clipen command, clipen install repairs it",
            )
        )
    return runtime


def _lock_is_held(lock_path: Path) -> bool:
    """Whether a running Clipen holds this lock. Each controller holds its workspace's lock while it runs."""
    if not lock_path.exists() and not lock_path.is_symlink():
        return False
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(lock_path, flags)
    except OSError as error:
        raise BootstrapError(
            tr("無法安全檢查 Clipen 是否仍在執行", "Cannot safely check whether Clipen is still running")
        ) from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise BootstrapError(tr("Clipen 執行鎖不是安全的實體檔案", "Clipen's run lock is not a safe, real file"))
        if not file_lock.lock(descriptor, blocking=False):
            return True
        file_lock.unlock(descriptor)
        return False
    finally:
        os.close(descriptor)


def _running_folders(data_root: Path) -> list[str]:
    """The folders a Clipen is running in, found by the lock each one holds in its workspace record (and the
    lock an older Clipen kept in the data folder itself); "" for one whose folder is not recorded."""
    found = [""] if _lock_is_held(data_root / ".controller.lock") else []
    try:
        roots = sorted((data_root / "workspace-instances").glob("wsp_*"))
    except OSError:
        roots = []
    for root in roots:
        if root.is_symlink() or not root.is_dir() or not _lock_is_held(root / ".controller.lock"):
            continue
        try:
            folder = json.loads((root / "workspace.json").read_text(encoding="utf-8")).get("path")
        except (OSError, UnicodeError, ValueError, AttributeError):
            folder = None
        found.append(folder if isinstance(folder, str) else "")
    return found


def _controller_is_running(data_root: Path) -> bool:
    return bool(_running_folders(data_root))


def _validate_removable_path(path: Path, data_root: Path, *, directory: bool) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink() or path.parent.resolve(strict=True) != data_root:
        raise BootstrapError(
            tr(f"拒絕移除不安全的 Clipen 路徑：{path}", f"Refused to remove an unsafe Clipen path: {path}")
        )
    if directory:
        if not path.is_dir() or path.is_mount():
            raise BootstrapError(
                tr(f"拒絕移除非一般目錄：{path}", f"Refused to remove something that is not a plain folder: {path}")
            )
        for current, directories, _files in os.walk(path, followlinks=False):
            for name in directories:
                candidate = Path(current) / name
                if not candidate.is_symlink() and candidate.is_mount():
                    raise BootstrapError(
                        tr(
                            f"拒絕移除包含 mount point 的目錄：{candidate}",
                            f"Refused to remove a folder containing a mount point: {candidate}",
                        )
                    )
    elif not path.is_file():
        raise BootstrapError(
            tr(f"拒絕移除非一般檔案：{path}", f"Refused to remove something that is not a plain file: {path}")
        )


def uninstall_installation(
    *,
    data_root: Path | None = None,
    home: Path | None = None,
    environment: Mapping[str, str] | None = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> bool:
    """Remove Clipen-managed installation files while preserving all projects."""

    selected_data_root = data_root or clipen_data_root()
    selected_home = home or Path.home()
    selected_environment = environment if environment is not None else os.environ
    profile_path = (
        _shell_profile(selected_home, selected_environment) if _command_supported() and not places.WINDOWS else None
    )
    bin_root = selected_data_root / "bin"
    command_path = _command_file(selected_data_root)

    terminal = Terminal(stdout)
    terminal.intro("Clipen")
    terminal.note(
        tr("移除 Clipen", "Remove Clipen"),
        [
            tr(
                f"會移除 Clipen 程式、語音辨識和去背等模型、AI 的工作暫存和 {terminal.bold('clipen')} 指令",
                f"Removes the Clipen program, the speech, cutout and other models, the AI's working copies and the {terminal.bold('clipen')} command",
            )
        ],
        [
            tr(
                "你的作品、毛片、參考作品和匯出檔都會保留",
                "Your projects, footage, reference work and exports are all kept",
            ),
            tr(
                f"畫面截圖用的瀏覽器元件放在共用的 {_browser_cache(selected_home)}，別的程式也可能在用，所以不會刪",
                f"The browser Clipen draws pictures with is in the shared {_browser_cache(selected_home)}, which other programs may use, so it stays",
            ),
        ],
    )
    if not interactive(stdin):
        raise BootstrapError(
            tr(
                "移除 Clipen 需要在互動式終端機中確認",
                "Removing Clipen needs confirming in an interactive terminal",
            )
        )
    if not terminal.confirm(tr("確定移除？", "Remove it?"), stdin, default=False):
        terminal.outro(tr("已取消，沒有移除任何內容。", "Cancelled; nothing was removed."))
        return False

    if selected_data_root.exists() or selected_data_root.is_symlink():
        if selected_data_root.is_symlink() or not selected_data_root.is_dir():
            raise BootstrapError(
                tr("Clipen 資料根目錄不安全，未進行移除", "Clipen's data folder is not safe, so nothing was removed")
            )
        resolved_data_root = selected_data_root.resolve(strict=True)
        running = _running_folders(resolved_data_root)
        if running:
            where = "、".join(folder for folder in running if folder)
            where_en = ", ".join(folder for folder in running if folder)
            raise BootstrapError(
                tr(
                    f"Clipen 還在執行{f'（{where}）' if where else ''}，沒有移除任何東西。請先輸入 clipen stop 關閉它，再移除一次",
                    f"Clipen is still running{f' ({where_en})' if where_en else ''}, so nothing was removed. Close it with clipen stop, then remove it again",
                )
            )
    else:
        resolved_data_root = selected_data_root

    profile = ""
    updated_profile = ""
    profile_mode = 0o600
    if profile_path is not None and (profile_path.exists() or profile_path.is_symlink()):
        if profile_path.is_symlink() or not profile_path.is_file():
            raise BootstrapError(
                tr(
                    "shell 設定檔不是安全的實體檔案，未進行移除",
                    "Your shell settings file is not a safe, real file, so nothing was removed",
                )
            )
        profile = profile_path.read_text(encoding="utf-8")
        updated_profile = _remove_profile_block(profile)
        profile_mode = stat.S_IMODE(profile_path.stat().st_mode)

    if bin_root.exists() or bin_root.is_symlink():
        if bin_root.is_symlink() or not bin_root.is_dir():
            raise BootstrapError(
                tr("Clipen bin 目錄不安全，未進行移除", "Clipen's bin folder is not safe, so nothing was removed")
            )
    if command_path.exists() or command_path.is_symlink():
        if command_path.is_symlink() or not command_path.is_file():
            raise BootstrapError(
                tr(
                    "clipen 指令位置不是安全的實體檔案，未進行移除",
                    "The clipen command is not a safe, real file, so nothing was removed",
                )
            )
        if places.WINDOWS:
            from clipen import windows_command

            managed = windows_command.is_managed(command_path)
        else:
            command = command_path.read_text(encoding="utf-8")
            managed = any(line.startswith(_MANAGED_COMMAND_PREFIX) for line in command.splitlines()[:3])
        if not managed:
            raise BootstrapError(
                tr(
                    "clipen 指令不是由 Clipen 管理，未進行移除",
                    "The clipen command is not managed by Clipen, so nothing was removed",
                )
            )

    if selected_data_root.exists():
        for name in _REMOVABLE_DIRECTORIES:
            _validate_removable_path(resolved_data_root / name, resolved_data_root, directory=True)
        for name in _REMOVABLE_FILES:
            _validate_removable_path(resolved_data_root / name, resolved_data_root, directory=False)

    program = ("app", "python")
    if selected_data_root.exists():
        # Each folder is first moved aside, all of them before anything is deleted: on Windows a folder with
        # a file in use cannot be moved, so a file some program still holds stops the removal while nothing
        # is gone yet, and everything moved goes back.
        moved = _move_aside(resolved_data_root, [name for name in _REMOVABLE_DIRECTORIES if name not in program])
        for name in _REMOVABLE_FILES:
            path = resolved_data_root / name
            if path.exists():
                path.unlink()
        _delete_moved([*moved, *(path for path in _leftovers(resolved_data_root) if path not in moved)])
        bin_root = resolved_data_root / "bin"
        # On Windows a running program's files cannot be deleted, and this one runs from Clipen's own Python
        # (and often from clipen.exe); they go once it has exited.
        if command_path.exists() and not places.WINDOWS:
            command_path.unlink()
        if bin_root.is_dir() and not bin_root.is_symlink() and not any(bin_root.iterdir()):
            bin_root.rmdir()
    if profile_path is not None and updated_profile != profile:
        _atomic_write(profile_path, updated_profile, profile_mode)
    if places.WINDOWS:
        from clipen import windows_command

        try:
            windows_command.remove_from_user_path(selected_data_root / "bin")
        except OSError:
            terminal.warn(
                tr(
                    f"無法從你的 PATH 拿掉 {selected_data_root / 'bin'}，可以在「編輯使用者的環境變數」自己移除",
                    f"Could not take {selected_data_root / 'bin'} off your PATH; remove it in Edit environment variables for your account",
                )
            )
    if places.WINDOWS:
        left = [resolved_data_root / name for name in program] + [resolved_data_root / "bin" / command_path.name]
        left = [path for path in left if selected_data_root.exists() and path.exists()]
        if left:
            _remove_after_exit(left, resolved_data_root / "bin")
            terminal.step(
                tr(
                    "Clipen 已移除；它自己的程式檔會在這個指令結束後幾秒內刪掉",
                    "Clipen removed; its own program files go a few seconds after this command ends",
                )
            )
        else:
            terminal.step(tr("Clipen 已移除", "Clipen removed"))
        terminal.outro(tr("作品資料與所有毛片均已保留。", "Your projects and all your footage are kept."))
        return True
    for name in program:
        path = resolved_data_root / name
        if selected_data_root.exists() and path.exists():
            shutil.rmtree(path)
    terminal.step(tr("Clipen 已移除", "Clipen removed"))
    terminal.outro(tr("作品資料與所有毛片均已保留。", "Your projects and all your footage are kept."))
    return True


_ASIDE_PREFIX = ".removing-"


def _move_aside(data_root: Path, names: list[str]) -> list[Path]:
    """Move each existing folder to a name uninstall alone uses; if one cannot move, put back the ones that
    did and stop, so nothing has been removed."""
    moved: list[tuple[Path, Path]] = []
    for name in names:
        path = data_root / name
        if not path.exists():
            continue
        aside = data_root / f"{_ASIDE_PREFIX}{name}-{secrets.token_hex(4)}"
        try:
            path.rename(aside)
        except OSError as error:
            for original, moved_to in reversed(moved):
                try:
                    moved_to.rename(original)
                except OSError:
                    pass
            raise BootstrapError(
                tr(
                    f"{path} 裡有檔案正在被其他程式使用，沒有移除任何東西。請先輸入 clipen stop，關掉 Clipen 開的視窗後再移除一次；還是不行就重新開機後再試",
                    f"A file in {path} is in use by another program, so nothing was removed. Type clipen stop and close any window Clipen opened, then remove it again; if that fails, restart the computer and try again",
                )
            ) from error
        moved.append((path, aside))
    return [aside for _, aside in moved]


def _leftovers(data_root: Path) -> list[Path]:
    """Folders an earlier uninstall moved aside but could not finish deleting."""
    try:
        return [
            path
            for path in data_root.iterdir()
            if path.name.startswith(_ASIDE_PREFIX) and path.is_dir() and not path.is_symlink()
        ]
    except OSError:
        return []


def _delete_moved(paths: list[Path]) -> None:
    stuck = []
    for path in paths:
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            continue
        except OSError:
            stuck.append(path)
    if stuck:
        raise BootstrapError(
            tr(
                f"大部分已經移除，但 {stuck[0]} 裡還有檔案在使用中。重新開機後再執行一次 clipen uninstall 就能刪完；也可以直接重新安裝",
                f"Most of Clipen is removed, but a file in {stuck[0]} is still in use. Restart the computer and run clipen uninstall again to finish, or install again",
            )
        )


def _remove_after_exit(paths: list[Path], bin_root: Path, wait_for: int | None = None) -> None:
    """Windows: delete what this process runs from once it has exited. A hidden PowerShell, started outside
    this terminal (as `--detach` starts Clipen), waits for this process, then removes each path, trying again
    for a while as the clipen.exe that started it closes too; the bin folder goes when it is left empty."""

    def quoted(path: Path) -> str:
        return "'" + str(path).replace("'", "''") + "'"

    script = "; ".join(
        (
            f"try {{ Wait-Process -Id {wait_for or os.getpid()} -Timeout 300 -ErrorAction Stop }} catch {{}}",
            f"foreach ($p in @({', '.join(quoted(path) for path in paths)})) {{"
            " for ($n = 0; $n -lt 60 -and (Test-Path -LiteralPath $p); $n++) {"
            " Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue;"
            " if (Test-Path -LiteralPath $p) { Start-Sleep -Milliseconds 500 } } }",
            f"$b = {quoted(bin_root)}",
            "if ((Test-Path -LiteralPath $b) -and -not (Get-ChildItem -LiteralPath $b -Force))"
            " { Remove-Item -LiteralPath $b -Force -ErrorAction SilentlyContinue }",
        )
    )
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    powershell = str(Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    command = [powershell, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script]
    options: dict = {
        "cwd": Path.home(),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    group, no_window, breakaway = 0x00000200, 0x08000000, 0x01000000
    try:
        subprocess.Popen(command, creationflags=group | no_window | breakaway, **options)
    except PermissionError:
        subprocess.Popen(command, creationflags=group | no_window, **options)


def _print_usage(stream: TextIO, repo_root: Path | None = None) -> None:
    """What `clipen` can do, in the frame the installer draws: the logo, how to start, the other commands."""
    npm = repo_root is not None and (repo_root / ".clipen-npm").is_file()
    terminal = Terminal(stream)
    terminal.logo(tr(f"v{__version__} · AI 剪輯工作台", f"v{__version__} · AI video editing studio"))
    terminal.intro(f"Clipen {__version__}")

    start = [
        ("clipen claude", tr("用 Claude Code 開啟", "Open with Claude Code")),
        ("clipen codex", tr("用 Codex 開啟", "Open with Codex")),
        ("clipen antigravity", tr("用 Antigravity 開啟", "Open with Antigravity")),
    ]
    other = [
        *([] if npm else [("clipen install", tr("安裝", "Install"))]),
        ("clipen update", tr("更新到最新版", "Update to the latest version")),
        ("clipen stop", tr("關閉正在執行的 Clipen", "Close the Clipen that is running")),
        ("clipen language", tr("介面語言：en、zh-TW 或 auto", "Language: en, zh-TW or auto")),
        *(
            [("clipen speech", tr("語音辨識用顯示卡或處理器：gpu、cpu 或 auto", "Speech on the graphics card or processor: gpu, cpu or auto"))]
            if places.WINDOWS
            else []
        ),
        ("clipen uninstall", tr("移除 Clipen，作品資料保留", "Remove Clipen; projects are kept")),
    ]
    hint = tr(
        "在放毛片的資料夾裡執行，Clipen 會在瀏覽器打開。", "Run it in your footage folder; Clipen opens in the browser."
    )
    # One column for every command and one width for both boxes, so the two read as one list.
    width = max(len(name) for name, _ in start + other)
    inner = max([display_width(hint)] + [width + 2 + display_width(summary) for _, summary in start + other])

    def rows(commands: Sequence[tuple[str, str]]) -> list[str]:
        return [
            f"{terminal.brand(name.ljust(width))}  {summary}" + " " * (inner - width - 2 - display_width(summary))
            for name, summary in commands
        ]

    terminal.note(tr("開始剪片", "Start editing"), rows(start), [hint])
    terminal.note(tr("其他指令", "Other commands"), rows(other))
    from clipen.updates import update_notice

    update_notice(terminal)
    terminal.outro(_star(terminal))


_NPM_PACKAGE = "@clipen/clipen-cli"
GITHUB = "https://github.com/IMGMANISME/clipen"


def _star(terminal: Terminal) -> str:
    """The one line that asks for a star, closing the screens people see when things went well."""
    return (
        terminal.brand("★ ")
        + terminal.dim(tr("喜歡 Clipen 的話，到 GitHub 給顆星：", "Like Clipen? Give it a star on GitHub: "))
        + terminal.link(GITHUB)
    )


def _latest_version() -> str:
    """The newest Clipen published on npm."""
    from urllib.request import Request, urlopen

    request = Request(f"https://registry.npmjs.org/{_NPM_PACKAGE}/latest", headers={"User-Agent": "Clipen"})
    with urlopen(request, timeout=15) as response:
        return str(json.load(response)["version"])


def _version_key(version: str) -> tuple[float, ...]:
    """Release order: a test version x.y.z-rc.N comes before x.y.z, so it is offered x.y.z."""
    release, _, test = version.partition("-")
    numbers = tuple(int(part) for part in re.findall(r"\d+", release))
    rc = re.findall(r"\d+", test)
    return (*numbers, (int(rc[0]) if rc else 0) if test else float("inf"))


def _update(repo_root: Path) -> int:
    """`clipen update`: install the newest Clipen from npm, through the same installer npx runs."""
    terminal = Terminal()
    terminal.intro(f"Clipen {__version__}")
    if not (repo_root / ".clipen-npm").is_file():
        return _update_source(terminal, repo_root)
    try:
        with terminal.spinner(tr("正在檢查新版", "Checking for a new version")) as spinner:
            latest = _latest_version()
            spinner.done(tr("已檢查新版", "Checked for a new version"))
    except (OSError, ValueError, KeyError) as error:
        terminal.error(
            tr("無法檢查新版，請確認網路後再試。", "Could not check for a new version; check your connection.")
        )
        terminal.outro(terminal.dim(str(error)))
        return 1
    if _version_key(latest) <= _version_key(__version__):
        terminal.outro(tr(f"已經是最新版 Clipen {__version__}", f"Clipen {__version__} is the latest version"))
        return 0
    # npx.cmd on Windows: a bare "npx" can find Node's shell script there, which Windows cannot start.
    npx = shutil.which(places.npx())
    if npx is None:
        terminal.outro(tr("更新需要 Node.js：https://nodejs.org", "Updating needs Node.js: https://nodejs.org"))
        return 1
    terminal.outro(tr(f"開始更新到 {latest}…", f"Updating to {latest}…"))
    return subprocess.run([npx, "--yes", f"{_NPM_PACKAGE}@{latest}", "install"], check=False).returncode


def _update_source(terminal: Terminal, repo_root: Path) -> int:
    """A source checkout pulls its branch and installs again; it never merges or discards local work."""
    git = shutil.which("git")
    if git is None or not (repo_root / ".git").exists():
        terminal.outro(
            tr(
                f"這份 Clipen 不是 git 專案，無法自動更新：請重新下載 {repo_root} 的原始碼。",
                f"This Clipen is not a git checkout and cannot update itself; download {repo_root} again.",
            )
        )
        return 1

    def git_run(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([git, "-C", str(repo_root), *arguments], capture_output=True, text=True, check=False)

    if git_run("status", "--porcelain", "--untracked-files=no").stdout.strip():
        terminal.outro(
            tr(
                f"{repo_root} 有還沒提交的修改，先提交或收起來再更新。",
                f"{repo_root} has uncommitted changes; commit or stash them, then update.",
            )
        )
        return 1
    branch = git_run("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if git_run("rev-parse", "--abbrev-ref", "@{upstream}").returncode != 0:
        terminal.outro(
            tr(
                f"{branch} 分支沒有對應的遠端分支，切回 main 再更新。",
                f"{branch} has no remote branch to update from; switch to main, then update.",
            )
        )
        return 1
    before = git_run("rev-parse", "HEAD").stdout.strip()
    try:
        with terminal.spinner(tr(f"正在取得 {branch} 的最新程式碼", f"Getting the latest {branch}")) as spinner:
            pulled = git_run("pull", "--ff-only")
            if pulled.returncode != 0:
                raise BootstrapError(next(iter((pulled.stderr or pulled.stdout).strip().splitlines()[-1:]), ""))
            spinner.done(tr(f"已取得 {branch} 的最新程式碼", f"Got the latest {branch}"))
    except BootstrapError as error:
        terminal.outro(
            tr(
                f"無法自動更新 {branch}，請在 {repo_root} 手動執行 git pull。{error}",
                f"Could not update {branch}; run git pull in {repo_root} yourself. {error}",
            ).rstrip()
        )
        return 1
    if git_run("rev-parse", "HEAD").stdout.strip() == before:
        terminal.outro(tr(f"已經是最新版（{branch}）", f"Already up to date ({branch})"))
        return 0
    terminal.outro(tr("程式碼已更新，接著重新安裝…", "Code updated; installing again…"))
    # The pulled code installs itself, in a new process, rather than this already-loaded older one.
    return subprocess.run([sys.executable, "-I", str(repo_root / "clipen"), "install"], check=False).returncode


def _language(arguments: Sequence[str]) -> int:
    """`clipen language` shows the language Clipen speaks; with en, zh-TW or auto it changes it."""
    terminal = Terminal()
    if len(arguments) == 2:
        choice = arguments[1].strip().lower()
        if choice == "auto":
            save_language(None)
        elif normalize(choice):
            save_language(normalize(choice))
        else:
            Terminal(sys.stderr).error(tr("請選 en、zh-TW 或 auto", "Choose en, zh-TW or auto"))
            return 2
    with speaking(system_language()):
        names = {"en": "English", "zh-TW": "繁體中文"}
        chosen = saved_language()
        terminal.step(
            tr(f"Clipen 使用 {names[current()]}", f"Clipen speaks {names[current()]}")
            + terminal.dim(
                tr("（手動設定）", " (set by you)") if chosen else tr("（跟著系統）", " (following the system)")
            )
        )
    return 0


def _speech(arguments: Sequence[str]) -> int:
    """`clipen speech [gpu|cpu|auto]`: on Windows, which recognizer Clipen sets up, as the npm launcher's
    command of the same name does; the next start sets up the chosen one."""
    from clipen.i18n import save_setting

    terminal = Terminal()
    if not places.WINDOWS:
        terminal.step(tr("Mac 只有一種語音辨識，這個設定只在 Windows 用得到", "A Mac has one kind of speech recognition; this setting is for Windows"))
        return 0
    data_root = clipen_data_root()
    if len(arguments) == 2:
        chosen = arguments[1].strip().lower()
        if chosen not in ("gpu", "cpu", "auto"):
            Terminal(sys.stderr).error(tr("請選 gpu、cpu 或 auto", "Choose gpu, cpu or auto"))
            return 2
        save_setting("speech_device", None if chosen == "auto" else chosen, data_root)
        # A new choice tries the graphics card again, even if it failed before.
        (data_root / "asr" / "gpu-unusable.json").unlink(missing_ok=True)
    now = device_choice(data_root)
    shown = {
        "gpu": tr("顯示卡（你選的）", "the graphics card (your choice)"),
        "cpu": tr("處理器（你選的）", "the processor (your choice)"),
    }.get(now, tr("自動：顯示卡夠用就用顯示卡，否則用處理器", "automatic: the graphics card when it is up to it, otherwise the processor"))
    terminal.step(tr("語音辨識：", "Speech recognition: ") + shown)
    if len(arguments) == 2:
        terminal.write(terminal.dim(tr("下次啟動 Clipen 時會照這個設定重新安裝語音辨識。", "Clipen sets up speech recognition this way the next time it starts.")))
    return 0


def main(repo_root: Path, arguments: Sequence[str]) -> int:
    if arguments and arguments[0] == "language" and len(arguments) <= 2:
        return _language(arguments)
    if arguments and arguments[0] == "speech" and len(arguments) <= 2:
        with speaking(system_language()):
            return _speech(arguments)
    # The installer speaks the language of the Mac, or the one chosen with `clipen language`.
    with speaking(system_language()):
        return _main(repo_root, arguments)


def _main(repo_root: Path, arguments: Sequence[str]) -> int:
    if list(arguments) in ([], ["--help"], ["-h"]):
        _print_usage(sys.stdout, repo_root)
        return 0
    from clipen.provider_registry import PROVIDERS

    if list(arguments) == ["update"]:
        return _update(repo_root)
    arguments = list(arguments)
    if arguments[:1] == ["install"] and arguments[1:] in (["--yes"], ["-y"]):
        os.environ[ASSUME_YES] = "1"
        arguments = ["install"]
    if arguments == ["stop"]:
        from clipen.running import stop_all

        return stop_all(clipen_data_root(), Terminal())
    launch = (len(arguments) == 1 or arguments[1:] == ["--detach"]) and arguments[0] in PROVIDERS
    if list(arguments) not in (["install"], ["uninstall"]) and not launch:
        terminal = Terminal(sys.stderr)
        terminal.write(
            f"{terminal.paint('31', '✗')} {tr('沒有這個指令：', 'No such command: ')}{terminal.bold(' '.join(arguments))}"
        )
        terminal.write(terminal.dim(tr("執行 clipen 查看可用指令。", "Run clipen to see the commands.")))
        return 2
    try:
        if list(arguments) == ["install"]:
            terminal = Terminal()
            # Installed through npx, the launcher has already drawn the logo and opened the frame.
            if not os.environ.get(FRAME_OPEN):
                terminal.logo(tr(f"v{__version__} · AI 剪輯工作台", f"v{__version__} · AI video editing studio"))
                terminal.intro(f"Clipen {__version__}")
            ensure_web_build(repo_root)
            runtime = ensure_installation(repo_root)
            if runtime is not None and not _command_supported():
                start = f"{places.npx()} @clipen/clipen-cli claude"
                terminal.note(
                    tr("安裝完成，接下來這樣開始", "Installed. Here is how to start"),
                    [
                        tr(
                            f"{terminal.brand('1')}  cd 到你想放作品的資料夾",
                            f"{terminal.brand('1')}  cd to the folder for your projects",
                        ),
                        tr(
                            f"{terminal.brand('2')}  輸入 {terminal.bold(start)}",
                            f"{terminal.brand('2')}  Type {terminal.bold(start)}",
                        ),
                    ],
                )
                terminal.outro(_star(terminal))
            elif runtime is not None:
                terminal.note(
                    tr("安裝完成，接下來這樣開始", "Installed. Here is how to start"),
                    [
                        tr(
                            f"{terminal.brand('1')}  開一個新的終端機視窗",
                            f"{terminal.brand('1')}  Open a new terminal window",
                        ),
                        tr(
                            f"{terminal.brand('2')}  cd 到你想放作品的資料夾",
                            f"{terminal.brand('2')}  cd to the folder for your projects",
                        ),
                        tr(
                            f"{terminal.brand('3')}  輸入 {terminal.bold('clipen claude')}、{terminal.bold('clipen codex')} 或 {terminal.bold('clipen antigravity')}",
                            f"{terminal.brand('3')}  Type {terminal.bold('clipen claude')}, {terminal.bold('clipen codex')}, or {terminal.bold('clipen antigravity')}",
                        ),
                    ],
                )
                terminal.outro(_star(terminal))
            return 0
        if list(arguments) == ["uninstall"]:
            uninstall_installation()
            return 0
        ensure_web_build(repo_root)
        runtime = completed_runtime(repo_root)
    except KeyboardInterrupt:
        removing = list(arguments) == ["uninstall"]
        Terminal(sys.stderr).error(
            tr(
                f"Clipen {'移除' if removing else '設定'}已取消",
                f"Clipen {'removal' if removing else 'setup'} cancelled",
            )
        )
        return 130
    except (BootstrapError, OSError, subprocess.SubprocessError) as error:
        action = {"install": ("安裝", "install"), "uninstall": ("移除", "removal")}.get(
            list(arguments)[0], ("啟動", "start")
        )
        Terminal(sys.stderr).error(tr(f"Clipen {action[0]}失敗：{error}", f"Clipen {action[1]} failed: {error}"))
        return 1
    if runtime is None:
        return 0

    python = runtime_python(runtime)
    environment = {
        **own_ffmpeg.on_path(clipen_data_root(), sealed_environment(os.environ)),
        "CLIPEN_REPO_ROOT": str(repo_root.resolve(strict=True)),
        # Windows reads and writes text in the system code page (cp950 for Traditional Chinese) unless
        # told otherwise; Clipen's files are UTF-8. Workers Clipen starts inherit this too.
        "PYTHONUTF8": "1",
    }
    command = [str(python), "-X", "utf8", "-m", "clipen.cli", *arguments]
    if places.WINDOWS:
        # Windows has no exec: a replaced process would leave the terminal at its prompt while Clipen runs.
        try:
            return subprocess.run(command, env=environment, check=False).returncode
        except KeyboardInterrupt:
            return 130
    os.execve(python, command, environment)
    return 1
