"""The clipen command on Windows: clipen.exe in Clipen's own bin folder, and that folder on the person's PATH.

A Mac gets a shell script and one line in .zshrc. Windows has no shell script that a terminal runs by name
without a .cmd, and a .cmd asks "Terminate batch job (Y/N)?" after every Ctrl+C. So the command is the same
small launcher pip uses for its own commands (from pip's copy of distlib): an .exe that runs the Python
named on its first line, with a zip appended whose __main__.py starts Clipen. The folder goes on the
person's own PATH (HKEY_CURRENT_USER\\Environment), which needs no administrator rights and is read by every
terminal opened afterwards.
"""

from __future__ import annotations

import importlib.util
import io
import os
import zipfile
from pathlib import Path

# Written into the command, so Clipen knows the clipen.exe it finds is its own.
MARKER = "# Managed by Clipen; rerun clipen install to update."
NAME = "clipen.exe"


def command_path(data_root: Path) -> Path:
    return data_root / "bin" / NAME


def launcher() -> bytes | None:
    """pip's 64-bit console launcher, which comes with every pip whatever the system."""
    spec = importlib.util.find_spec("pip")
    if spec is None or not spec.submodule_search_locations:
        return None
    path = Path(next(iter(spec.submodule_search_locations))) / "_vendor" / "distlib" / "t64.exe"
    try:
        return path.read_bytes()
    except OSError:
        return None


def available() -> bool:
    return launcher() is not None


def _main_script(clipen_script: Path) -> str:
    return (
        f"{MARKER}\n"
        "import runpy\nimport sys\n\n"
        f"script = {str(clipen_script)!r}\n"
        "sys.argv[0] = script\n"
        'runpy.run_path(script, run_name="__main__")\n'
    )


def command_bytes(python: Path, clipen_script: Path) -> bytes:
    """The command: the launcher, the line naming the Python to run (-I and -X utf8, as the npm launcher
    starts it), and the zip the launcher hands to that Python. The archive's dates are fixed so the same
    install always makes the same bytes."""
    start = launcher()
    if start is None:
        raise OSError("pip's launcher is missing")
    executable = str(python)
    shown = f'"{executable}"' if " " in executable else executable
    shebang = f"#!{shown} -I -X utf8\n".encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(zipfile.ZipInfo("__main__.py", date_time=(2020, 1, 1, 0, 0, 0)), _main_script(clipen_script))
    return start + shebang + archive.getvalue()


def is_managed(path: Path) -> bool:
    try:
        return MARKER.encode() in path.read_bytes()
    except OSError:
        return False


def _same(one: str, other: str) -> bool:
    return os.path.normcase(os.path.normpath(one.strip().strip('"'))) == os.path.normcase(os.path.normpath(other))


def _read_user_path() -> tuple[str, int]:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            return "", winreg.REG_EXPAND_SZ
    return (value or ""), kind


def _write_user_path(value: str, kind: int) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, kind, value)
    _announce()


def _announce() -> None:
    """Tell open programs the environment changed, so terminals opened from now on see the new PATH."""
    import ctypes
    from ctypes import wintypes

    result = wintypes.DWORD()
    try:
        ctypes.WinDLL("user32").SendMessageTimeoutW(
            wintypes.HWND(0xFFFF), 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result)
        )
    except (AttributeError, OSError):
        pass


def on_user_path(folder: Path) -> bool:
    value, _ = _read_user_path()
    return any(_same(entry, str(folder)) for entry in value.split(";") if entry.strip())


def add_to_user_path(folder: Path) -> None:
    value, kind = _read_user_path()
    entries = [entry for entry in value.split(";") if entry.strip()]
    if any(_same(entry, str(folder)) for entry in entries):
        return
    _write_user_path(";".join([*entries, str(folder)]), kind)


def remove_from_user_path(folder: Path) -> None:
    value, kind = _read_user_path()
    entries = [entry for entry in value.split(";") if entry.strip()]
    kept = [entry for entry in entries if not _same(entry, str(folder))]
    if kept != entries:
        _write_user_path(";".join(kept), kind)
