"""Power: whether the Mac runs on battery, and keeping it awake while Clipen works.

On battery, closing the lid sleeps the Mac even while the AI works. While any long job runs (the AI
editing, reading footage, rendering, exporting), the Mac is kept from sleeping. The screen follows the
person's choice: on while plugged in (the default), always on, or left to the system's settings.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from clipen.i18n import read_settings, save_setting

_SOURCE = re.compile(r"Now drawing from '([^']+)'")
_PERCENT = re.compile(r"(\d{1,3})%")
_CAFFEINATE = "/usr/bin/caffeinate"
SCREEN_SETTING = "screen_awake"
# When the screen stays on while Clipen works: plugged in only, also on battery, or never (the system decides).
SCREEN_CHOICES = ("plugged_in", "always", "system")
# How often a running job notices the power cable was plugged in or pulled out.
_CHECK_SECONDS = 30


def power_status() -> dict:
    """`{"on_battery": bool | None, "percent": int | None}`; None when it cannot be told."""
    if sys.platform != "darwin":
        return {"on_battery": None, "percent": None}
    try:
        output = subprocess.run(
            ["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=3, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {"on_battery": None, "percent": None}
    source = _SOURCE.search(output)
    percent = _PERCENT.search(output)
    return {
        "on_battery": None if source is None else source.group(1) == "Battery Power",
        "percent": int(percent.group(1)) if percent else None,
    }


def screen_choice(root: Path | None = None) -> str:
    """When the screen stays on while Clipen works, one of SCREEN_CHOICES; plugged in only by default."""
    value = read_settings(root).get(SCREEN_SETTING)
    return value if value in SCREEN_CHOICES else "plugged_in"


def save_screen_choice(value: str, root: Path | None = None) -> None:
    if value not in SCREEN_CHOICES:
        raise ValueError(value)
    save_setting(SCREEN_SETTING, value, root)
    _awake.recheck()


class Awake:
    """Keeps the Mac awake while at least one job holds it.

    `caffeinate -i -s` blocks idle sleep, and sleep with the lid closed on AC power (macOS still
    sleeps on battery): a real production once stalled for six hours when the lid closed a minute in.
    `caffeinate -d` also keeps the screen from sleeping or starting the screen saver, as the person
    chose: by default only while plugged in, dropped when the cable is pulled so the screen does not
    drain the battery. `-w` ends both with Clipen's own process, even if Clipen is killed.
    """

    def __init__(
        self,
        launch: Callable[[list[str]], subprocess.Popen | None] | None = None,
        status: Callable[[], dict] = power_status,
        screen: Callable[[], str] = screen_choice,
        interval: float = _CHECK_SECONDS,
    ) -> None:
        self._launch = launch or _caffeinate
        self._status = status
        self._screen = screen
        self._interval = interval
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._holders = 0
        self._thread: threading.Thread | None = None
        self._system: subprocess.Popen | None = None
        self._display: subprocess.Popen | None = None

    @contextmanager
    def held(self) -> Iterator[None]:
        with self._lock:
            self._holders += 1
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, name="clipen-awake", daemon=True)
                self._thread.start()
        self._wake.set()
        try:
            yield
        finally:
            with self._lock:
                self._holders -= 1
            self._wake.set()

    def recheck(self) -> None:
        """Look at the power and the setting again now rather than at the next check."""
        self._wake.set()

    def screen_kept_on(self) -> bool:
        with self._lock:
            return _running(self._display)

    def _loop(self) -> None:
        while True:
            self._wake.clear()
            with self._lock:
                if self._holders == 0:
                    self._system = _stop(self._system)
                    self._display = _stop(self._display)
                    self._thread = None
                    return
                if not _running(self._system):
                    self._system = self._launch(["-i", "-s"])
            wanted = self._wants_screen()
            with self._lock:
                if wanted and self._holders and not _running(self._display):
                    self._display = self._launch(["-d"])
                elif not wanted:
                    self._display = _stop(self._display)
            self._wake.wait(self._interval)

    def _wants_screen(self) -> bool:
        try:
            choice = self._screen()
            if choice == "always":
                return True
            return choice == "plugged_in" and self._status().get("on_battery") is False
        except Exception:
            return False


def _caffeinate(flags: list[str]) -> subprocess.Popen | None:
    if sys.platform != "darwin" or not os.access(_CAFFEINATE, os.X_OK):
        return None
    try:
        return subprocess.Popen(
            [_CAFFEINATE, *flags, "-w", str(os.getpid())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None


def _running(process: subprocess.Popen | None) -> bool:
    return process is not None and process.poll() is None


def _stop(process: subprocess.Popen | None) -> None:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
    return None


_awake = Awake()


def staying_awake():
    """Hold the Mac awake (and its screen on, as chosen) for the length of a `with` block."""
    return _awake.held()


def awake(work: Callable[[], None]) -> Callable[[], None]:
    """work, run while holding the Mac awake: for a job's thread."""

    def held() -> None:
        with staying_awake():
            work()

    return held


def screen_kept_on() -> bool:
    return _awake.screen_kept_on()
