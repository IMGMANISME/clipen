"""Drawing with the app without its icon coming up in the Dock.

What the app draws for a film used to be drawn by further runs of the app. On a Mac each of them is an app to the system: its icon
comes into the Dock and jumps, over and over while a film is made. (The helper program inside the app cannot be started for this:
Electron refuses it. An app marked as one without an icon is shown there as well since macOS 27.) The app that is open can draw in a
window nobody sees, which is no further app: it is asked through a socket (desktop/app/drawing-room.cjs). Whether it draws there what
a run of its own draws, colours and all, is tried once on every new version with one small picture; what is not sure stays as it was."""

from __future__ import annotations

import json
import os
import platform
import socket
import stat
import tempfile
import threading
import time
from pathlib import Path

from clipen import beside, errorlog, trial

_COLOURS = {"#ff0000": (255, 0, 0, 255), "#3366cc": (51, 102, 204, 255), "#808080": (128, 128, 128, 255), "#20c040": (32, 192, 64, 255), "rgba(200,100,50,.5)": (200, 100, 50, 128)}
_FILM = (
    '<film size="80x64" fps="30"><shot name="s" clip="c1" seconds="1"><layer name="l">'
    + "".join(f'<div style="position:absolute;top:0;height:64px;width:16px;left:{16 * n}px;background:{colour}"></div>' for n, colour in enumerate(_COLOURS))
    + "</layer></shot></film>"
)
_LONGEST = 40


def _file() -> Path:
    from clipen.bootstrap import clipen_data_root

    return clipen_data_root() / "quiet-painter.json"


def _at() -> Path | None:
    """The socket of the app that is open, or None."""
    if not trial.app_draws():
        return None
    value = os.environ.get("CLIPEN_DRAWING_ROOM")
    if value is None:
        from clipen.bootstrap import clipen_data_root

        try:
            value = json.loads((clipen_data_root() / "painter.json").read_text(encoding="utf-8")).get("room")
        except (OSError, ValueError, AttributeError):
            return None
    try:
        return Path(value) if value and stat.S_ISSOCK(os.stat(value).st_mode) else None
    except OSError:
        return None


def _key() -> str:
    from .drawing import painter

    about = os.stat((painter() or [""])[0])
    return f"room|{about.st_size}|{about.st_mtime_ns}|{platform.release()}"


def _known() -> bool | None:
    try:
        kept = json.loads(_file().read_text(encoding="utf-8"))
        return bool(kept["works"]) if kept["key"] == _key() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _keep(works: bool) -> None:
    from . import store

    store.write_json(_file(), {"key": _key(), "works": works})


def room() -> Path | None:
    """Where the open app is asked to draw, once it is known to draw as it should."""
    where = _at()
    return where if where and _known() else None


class Asked:
    """One job given to the open app, held like the process of a run of its own."""

    def __init__(self, where, folder, behind=False):
        self.where, self.job, self.full, self.over = where, {"folder": str(folder), "beside": behind}, 0.0, None
        self._ask()

    def _ask(self):
        self.line = socket.socket(socket.AF_UNIX)
        self.line.settimeout(5)
        try:
            self.line.connect(str(self.where))
            self.line.sendall((json.dumps(self.job) + "\n").encode())
        except OSError:
            self.line.close()
            raise
        self.line.setblocking(False)
        self.heard = b""

    def poll(self):
        """None while it draws; 0 once it is over, or once nobody is there any more."""
        if self.over is not None:
            return self.over
        if self.full:
            if time.monotonic() > self.full:
                self.full = 0.0
                try:
                    self._ask()
                except OSError:
                    self.over = 0
            return self.over
        try:
            while more := self.line.recv(4096):
                self.heard += more
        except BlockingIOError:
            return None
        except OSError:
            pass
        self.line.close()
        if b'"full"' in self.heard:
            # Others draw there just now; it is asked again.
            self.full = time.monotonic() + 0.2
            return None
        self.over = 0
        return 0

    def kill(self):
        self.line.close()
        self.over = 0

    def wait(self, timeout=None):
        import subprocess

        until = time.monotonic() + (timeout or 0)
        while self.poll() is None:
            if timeout is not None and time.monotonic() > until:
                raise subprocess.TimeoutExpired("the open app", timeout)
            time.sleep(0.01)
        return 0


def why(asked) -> str:
    """What whoever was asked said of a drawing that did not come, or nothing."""
    try:
        return str(json.loads(getattr(asked, "heard", b"")).get("error") or "")
    except (ValueError, AttributeError):
        return ""


def _there(where) -> bool:
    try:
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(5)
            line.connect(str(where))
            line.sendall(b'{"hello":true}\n')
            return b"here" in line.recv(100)
    except OSError:
        return False


def gave_up(where) -> None:
    """A drawing ended without a word. Where the app is still there it was its doing: runs of its own draw from now on."""
    if _there(where):
        _keep(False)
        beside.note("drawing without a Dock icon", "stopped halfway; runs of the app draw from now on")


def _off(where) -> int:
    """How far the colours it draws are from what they were meant to be, at most, out of 255."""
    import cv2
    import numpy as np

    from clipen.onefilm import drawing, elements

    film, cancel = elements.read(_FILM), threading.Event()
    late = threading.Timer(_LONGEST, cancel.set)
    late.daemon = True
    late.start()
    try:
        with tempfile.TemporaryDirectory(prefix="clipen-quiet-", ignore_cleanup_errors=True) as folder:
            sheets = drawing.Sheets(folder, film, {}, 30, 1, cancel)
            sheets.room = where
            there = sheets.add(film.shots[0].layers[0], (80, 64), 1.0)
            sheets.draw({0: [0]})
            picture = cv2.imdecode(np.fromfile(str(there / "00000.png"), np.uint8), cv2.IMREAD_UNCHANGED)
            if picture is None or picture.shape != (64, 80, 4):
                return 255
            seen = [picture[32, 16 * n + 8][[2, 1, 0, 3]].astype(int) for n in range(len(_COLOURS))]
            return max(int(np.abs(a - np.array(b)).max()) for a, b in zip(seen, _COLOURS.values()))
    finally:
        late.cancel()


def settle() -> None:
    """Find out whether the open app draws, where that is not known yet; then tell the processes that start without its environment."""
    where = _at()
    if where is None:
        return
    if (works := _known()) is None:
        try:
            off = _off(where)
            works, why = off <= 2, f"colours {off} of 255 off"
        except Exception as error:  # noqa: BLE001 - runs of the app draw then, as they always have
            errorlog.note("drawing without a Dock icon", error)
            works, why = False, type(error).__name__
        _keep(works)
        beside.note("drawing without a Dock icon", f"tried, {'works' if works else 'does not work; runs of the app draw'} ({why})")
    if works:
        from .drawing import painter, remember_painter

        remember_painter(painter(), where)
