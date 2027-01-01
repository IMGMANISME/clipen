"""Where Clipen keeps its own files on each system it runs on. Standard library only: the installer
reads it before Clipen's dependencies exist."""

from __future__ import annotations

import os
import sys
from pathlib import Path

WINDOWS = os.name == "nt"

# The desktop app marks its own copy of the program with this file. A file, not an environment variable: the
# AI's tools start Clipen again through a filtered environment, and must still find the same data folder.
_DESKTOP_MARKER = ".clipen-desktop"
_PROGRAM_ROOT = Path(__file__).resolve().parents[2]


def desktop_app() -> bool:
    """Whether this copy of Clipen belongs to the desktop app, rather than npm or a source checkout."""
    return (_PROGRAM_ROOT / _DESKTOP_MARKER).is_file()


def absolute(path: str) -> bool:
    """Whether a stored folder path is absolute on this system: /… on macOS, C:\\… or \\server\\share on Windows."""
    if WINDOWS:
        from pathlib import PureWindowsPath

        return PureWindowsPath(path).is_absolute()
    return path.startswith("/")


def data_root() -> Path:
    """Clipen's own folder: its runtime, models, settings and logs. Projects live beside the footage.

    The desktop app keeps its program in <its folder>/app/<version>, so its folder is found from there. It
    shares nothing with a Clipen installed from npm: setting up, updating or removing one never touches the other."""
    if desktop_app():
        return _PROGRAM_ROOT.parents[1]
    return npm_data_root()


def npm_data_root() -> Path:
    """The folder of a Clipen installed from npm or run from source, which the desktop app imports projects from."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Clipen"
    if WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        return (Path(local) if local else Path.home() / "AppData" / "Local") / "Clipen"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    return Path(xdg_data) / "clipen" if xdg_data else Path.home() / ".local" / "share" / "clipen"


def browser_cache(home: Path) -> Path:
    """Where Playwright keeps the browsers it downloads."""
    selected = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if selected and selected != "0":
        return Path(selected)
    if desktop_app():
        return data_root() / "browsers"
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    if WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        return (Path(local) if local else home / "AppData" / "Local") / "ms-playwright"
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg_cache) if xdg_cache else home / ".cache") / "ms-playwright"


def venv_python(environment: Path) -> Path:
    """The interpreter inside a virtual environment."""
    return environment / ("Scripts/python.exe" if WINDOWS else "bin/python")


def venv_site_packages(environment: Path) -> list[Path]:
    """The site-packages folders a virtual environment may hold."""
    if WINDOWS:
        return [environment / "Lib" / "site-packages"]
    return sorted(environment.glob("lib/python*/site-packages"))


def supported() -> bool:
    """Apple-silicon Macs, and 64-bit Intel or AMD Windows from 1.1.12."""
    import platform

    return (platform.system(), platform.machine()) in {("Darwin", "arm64"), ("Windows", "AMD64")}


def npx() -> str:
    """How to type npx here: npx.cmd on Windows, which PowerShell runs under its default settings; there,
    plain npx finds npx.ps1, which PowerShell refuses to run unless the person loosens its policy."""
    return "npx.cmd" if WINDOWS else "npx"


def again() -> str:
    """What to do when files of Clipen itself are gone, for the end of a message."""
    from clipen.i18n import tr

    if desktop_app():
        return tr("請重新下載 Clipen，再安裝一次。", "Download Clipen and install it again.")
    return tr(f"請重新安裝：{npx()} @clipen/clipen-cli", f"Install it again: {npx()} @clipen/clipen-cli")


def system_language() -> str | None:
    """The Windows display language as a tag such as zh-TW, when this is Windows."""
    if not WINDOWS:
        return None
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(85)
        if ctypes.WinDLL("kernel32").GetUserDefaultLocaleName(buffer, len(buffer)):
            return buffer.value or None
    except (AttributeError, OSError):
        pass
    return None


_ID_RANGE = 1 << 64


def stored_id(value: int) -> int:
    """A folder's device or file number as SQLite can hold it.

    Windows gives both as unsigned 64-bit numbers (a drive's serial can be above 2**63), while
    SQLite holds signed 64-bit integers; the top half is stored as negative numbers, the same bits."""
    if not 0 <= value < _ID_RANGE:
        raise ValueError("device or file number does not fit in 64 bits")
    return value - _ID_RANGE if value >= _ID_RANGE >> 1 else value


def read_id(value: int) -> int:
    """A device or file number read back from SQLite, as the system gives it."""
    return value + _ID_RANGE if value < 0 else value


def open_to_others(mode: int) -> bool:
    """Whether a file's permission bits let other users read or write it. On Windows the bits only
    say read-only or not; the user's own folders are kept private by their access lists instead."""
    return not WINDOWS and bool(mode & 0o077)


def alive(pid: int) -> bool:
    """Whether a process is still running. On Windows os.kill(pid, 0) would end it, so it is asked instead."""
    if not WINDOWS:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    query_limited_information, still_active, access_denied = 0x1000, 259, 5
    handle = kernel.OpenProcess(query_limited_information, False, pid)
    if not handle:
        # Gone, or a process this user may not open, which is still running.
        return ctypes.get_last_error() == access_denied
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == still_active
    finally:
        kernel.CloseHandle(handle)


def reveal(path: Path) -> None:
    """Show a file in Finder or File Explorer; a missing one only skips this courtesy."""
    import subprocess

    if sys.platform == "darwin":
        command = ["/usr/bin/open", "-R", str(path)]
    elif WINDOWS:
        # Like Finder, a File Explorer window already showing the folder is reused instead of opening another.
        if _select_in_open_window(path):
            return
        command = ["explorer", f"/select,{path}"]
    else:
        return
    try:
        subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _select_in_open_window(path: Path) -> bool:
    """Select a file in File Explorer through the shell, which brings forward a window already showing its
    folder; `explorer /select` opens a new window every time. False when the shell could not do it."""
    import ctypes

    try:
        ole32 = ctypes.OleDLL("ole32")
        shell32 = ctypes.WinDLL("shell32")
    except (AttributeError, OSError):
        return False
    shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
    shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    shell32.ILFree.argtypes = [ctypes.c_void_p]
    shell32.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong]
    shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
    ole32.CoUninitialize.restype = None
    try:
        # 2: COINIT_APARTMENTTHREADED, as the shell expects. S_FALSE (already set up) also counts.
        initialized = ole32.CoInitializeEx(None, 2) in (0, 1)
    except OSError:
        initialized = False
    item = shell32.ILCreateFromPathW(str(Path(path).resolve()))
    try:
        return bool(item) and shell32.SHOpenFolderAndSelectItems(item, 0, None, 0) == 0
    finally:
        if item:
            shell32.ILFree(item)
        if initialized:
            ole32.CoUninitialize()


if desktop_app():
    # Playwright looks only in its environment, and every Clipen process that draws with it imports this first.
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browser_cache(Path.home())))


def usual_program_folders(home: Path | None = None) -> list[str]:
    """Where the AI programs' own installers put them. A terminal opened before one was installed does not have its
    folder on the PATH yet. The desktop app looks in the same places (desktop/app/environment.cjs)."""
    home = home or Path.home()
    if WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        found = [home / ".local" / "bin", local / "Programs" / "OpenAI" / "Codex" / "bin", local / "agy" / "bin", roaming / "npm", local / "Microsoft" / "WinGet" / "Links"]
    else:
        found = [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), home / ".local" / "bin", home / ".claude" / "local", home / ".npm-global" / "bin", home / ".volta" / "bin", home / ".bun" / "bin"]
    return [str(folder) for folder in found]


def with_usual_program_folders(path: str) -> str:
    """That PATH, its own order first, with the usual folders it lacks after it."""
    there = [entry for entry in path.split(os.pathsep) if entry]
    return os.pathsep.join([*there, *(folder for folder in usual_program_folders() if folder not in there)])
