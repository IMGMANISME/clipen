"""Clipen's terminal look, shared by the installer and the running app.

Standard library only: the installer draws with it before any dependency exists. It uses the same
frame, symbols and colours as the npx launcher (@clack/prompts), so setup and launch read as one
product. Output that is not a terminal (a log, a pipe, a test) gets the same frame without colour or
animation.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from typing import Iterator, Sequence, TextIO

from clipen.i18n import tr

try:
    import termios
    import tty
except ImportError:  # Windows has no POSIX terminal control; prompts fall back to a typed answer.
    termios = tty = None

_ANSI = re.compile(r"\033\[[0-9;?]*[A-Za-z]|\033\]8;;.*?\033\\")
_FRAMES = "◒◐◓◑"
_LOGO = (
    " ██████╗██╗     ██╗██████╗ ███████╗███╗   ██╗",
    "██╔════╝██║     ██║██╔══██╗██╔════╝████╗  ██║",
    "██║     ██║     ██║██████╔╝█████╗  ██╔██╗ ██║",
    "██║     ██║     ██║██╔═══╝ ██╔══╝  ██║╚██╗██║",
    "╚██████╗███████╗██║██║     ███████╗██║ ╚████║",
    " ╚═════╝╚══════╝╚═╝╚═╝     ╚══════╝╚═╝  ╚═══╝",
)
# The brand gold from the README badges, warming to amber down the logo.
_LOGO_COLOURS = ((246, 211, 122), (240, 198, 100), (233, 180, 76), (226, 160, 62), (218, 140, 52), (208, 120, 44))
_BRAND = (233, 180, 76)
# The npx launcher sets this when it has drawn the logo and opened the frame the installer continues.
FRAME_OPEN = "CLIPEN_FRAME_OPEN"


def display_width(text: str) -> int:
    """Columns the text takes in a terminal: CJK characters take two, colour codes none."""
    width = 0
    for character in _ANSI.sub("", text):
        if unicodedata.combining(character):
            continue
        width += 2 if unicodedata.east_asian_width(character) in "WF" else 1
    return width


def _clip(text: str, columns: int) -> str:
    """Cut the text to the given columns, keeping colour codes whole."""
    if display_width(text) <= columns:
        return text
    pieces: list[str] = []
    used = 0
    position = 0
    while position < len(text):
        code = _ANSI.match(text, position)
        if code:
            pieces.append(code.group())
            position = code.end()
            continue
        character = text[position]
        width = 2 if unicodedata.east_asian_width(character) in "WF" else 1
        if used + width > columns - 1:
            pieces.append("…\033[0m" if "\033[" in text else "…")
            break
        pieces.append(character)
        used += width
        position += 1
    return "".join(pieces)


def _wrap(text: str, columns: int) -> list[str]:
    """Break a plain line so each piece fits the columns."""
    lines: list[str] = []
    current = ""
    for character in text:
        if current and display_width(current + character) > columns:
            lines.append(current)
            current = character.lstrip() if character == " " else character
        else:
            current += character
    return [*lines, current]


def _is_terminal(stream: TextIO) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


# Windows console input modes: Ctrl+C as a signal, whole lines ended by Enter, and the typed keys shown.
_WINDOWS_LINE_INPUT = 0x0001 | 0x0002 | 0x0004
# Keys sent as terminal escape sequences, which raw mode can turn on and a typed answer does not want.
_WINDOWS_KEY_SEQUENCES = 0x0200


def _line_input(stream: TextIO) -> None:
    """Put a Windows console back in line input before a typed answer is read. A program that started Clipen
    can leave it in raw mode (the npx launcher's spinner did), where Enter never ends a line."""
    if os.name != "nt":
        return
    try:
        import ctypes
        import msvcrt

        handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
        mode = ctypes.c_ulong()
        kernel = ctypes.windll.kernel32
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            wanted = (mode.value | _WINDOWS_LINE_INPUT) & ~_WINDOWS_KEY_SEQUENCES
            if wanted != mode.value:
                kernel.SetConsoleMode(handle, wanted)
    except (AttributeError, ImportError, OSError, ValueError):
        pass


def interactive(stream: TextIO) -> bool:
    """Whether a person at a terminal can answer through this stream. Windows reports its NUL
    device as a terminal too, so there the stream must also be a console."""
    if not _is_terminal(stream):
        return False
    if os.name != "nt":
        return True
    try:
        descriptor = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return True  # Not backed by a file at all, so not NUL either.
    try:
        import ctypes
        import msvcrt

        handle = msvcrt.get_osfhandle(descriptor)
        mode = ctypes.c_ulong()
        return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)))
    except (AttributeError, ImportError, OSError, ValueError):
        return False


class Terminal:
    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream if stream is not None else sys.stdout
        self.live = _is_terminal(self.stream)
        self.colour = bool(os.environ.get("FORCE_COLOR")) or (self.live and "NO_COLOR" not in os.environ)

    # Colours ---------------------------------------------------------------------------------

    def paint(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.colour else text

    def rgb(self, colour: tuple[int, int, int], text: str) -> str:
        return self.paint("38;2;{};{};{}".format(*colour), text)

    def brand(self, text: str) -> str:
        return self.rgb(_BRAND, text)

    def bold(self, text: str) -> str:
        return self.paint("1", text)

    def dim(self, text: str) -> str:
        return self.paint("2", text)

    def link(self, url: str) -> str:
        """A URL the terminal can open with a click."""
        shown = self.paint("4;36", url)
        return f"\033]8;;{url}\033\\{shown}\033]8;;\033\\" if self.live else shown

    def columns(self) -> int:
        return shutil.get_terminal_size((80, 24)).columns if self.live else 100

    # Output ----------------------------------------------------------------------------------

    def write(self, line: str = "") -> None:
        self.stream.write(f"{line}\n")
        self.stream.flush()

    def _bar(self) -> str:
        return self.paint("90", "│")

    def _item(self, symbol: str, message: str) -> None:
        first, *rest = message.split("\n")
        self.write(self._bar())
        self.write(f"{symbol}  {first}")
        for line in rest:
            self.write(f"{self._bar()}  {line}")

    def logo(self, subtitle: str = "") -> None:
        """The CLIPEN wordmark, or a compact badge where it would not fit."""
        if self.colour and self.columns() >= 50:
            self.write()
            for line, colour in zip(_LOGO, _LOGO_COLOURS):
                self.write(f"  {self.rgb(colour, line)}")
            if subtitle:
                self.write(f"  {self.dim(subtitle)}")
            self.write()
        else:
            self.write(f"Clipen {subtitle}".rstrip())

    def intro(self, title: str) -> None:
        self.write(f"{self.paint('90', '┌')}  {self.paint('30;48;2;233;180;76', f' {title} ')}")

    def outro(self, message: str) -> None:
        self.write(self._bar())
        self.write(f"{self.paint('90', '└')}  {message}")
        self.write()

    def step(self, message: str) -> None:
        self._item(self.paint("32", "◇"), message)

    def info(self, message: str) -> None:
        self._item(self.paint("34", "●"), message)

    def warn(self, message: str) -> None:
        self._item(self.paint("33", "▲"), message)

    def error(self, message: str) -> None:
        self._item(self.paint("31", "■"), message)

    def note(self, title: str, lines: Sequence[str], footer: Sequence[str] = ()) -> None:
        """A framed block: what is about to happen, before the person is asked.

        Footer lines are plain fine print, wrapped to the terminal and dimmed.
        """
        limit = max(20, self.columns() - 6)
        body = [piece for line in lines for piece in (_wrap(line, limit) if not _ANSI.search(line) else [line])]
        if footer:
            body += ([""] if body else []) + [self.dim(piece) for line in footer for piece in _wrap(line, limit)]
        inner = max([display_width(line) for line in body] + [display_width(title) + 2])
        grey = lambda text: self.paint("90", text)  # noqa: E731
        self.write(self._bar())
        self.write(
            f"{self.paint('32', '◇')}  {self.bold(title)} {grey('─' * (inner + 1 - display_width(title)) + '╮')}"
        )
        self.write(grey("│") + " " * (inner + 4) + grey("│"))
        for line in body:
            self.write(f"{grey('│')}  {line}{' ' * (inner - display_width(line))}  {grey('│')}")
        self.write(grey("│") + " " * (inner + 4) + grey("│"))
        self.write(grey("├" + "─" * (inner + 4) + "╯"))

    # Prompts ---------------------------------------------------------------------------------

    def confirm(self, message: str, stdin: TextIO, *, default: bool = True) -> bool:
        """Yes or no; arrow keys in a terminal, a typed y/n anywhere else."""
        if self.live and termios is not None and _is_terminal(stdin):
            try:
                descriptor = stdin.fileno()
            except (AttributeError, OSError, ValueError):
                descriptor = None
            if descriptor is not None:
                return self._confirm_keys(message, descriptor, default)
        hint = "[Y/n]" if default else "[y/N]"
        _line_input(stdin)
        self.write(self._bar())
        self.stream.write(f"{self.paint('36', '◆')}  {message} {self.dim(hint)} ")
        self.stream.flush()
        line = stdin.readline()
        if not self.live or not line:  # A terminal echoes the Enter; anywhere else the next item needs its own line.
            self.write()
        if not line:
            return False  # Input ended without an answer: that is not a yes.
        answer = line.strip().lower()
        return answer in {"y", "yes"} or (default and answer == "")

    def _confirm_keys(self, message: str, descriptor: int, value: bool) -> bool:
        def choices() -> str:
            yes = (
                tr(f"{self.paint('32', '●')} 是", f"{self.paint('32', '●')} Yes")
                if value
                else tr(f"{self.dim('○ 是')}", f"{self.dim('○ Yes')}")
            )
            no = (
                tr(f"{self.paint('32', '●')} 否", f"{self.paint('32', '●')} No")
                if not value
                else tr(f"{self.dim('○ 否')}", f"{self.dim('○ No')}")
            )
            return f"{yes} {self.dim('/')} {no}"

        def draw(first: bool) -> None:
            if not first:
                self.stream.write("\r\033[2A\033[J")
            self.stream.write(
                f"{self.paint('36', '◆')}  {message}\n{self.paint('36', '│')}  {choices()}\n{self.paint('36', '└')}"
            )
            self.stream.flush()

        saved = termios.tcgetattr(descriptor)
        self.write(self._bar())
        self.stream.write("\033[?25l")
        submitted = False
        try:
            tty.setcbreak(descriptor)
            draw(True)
            while True:
                key = os.read(descriptor, 8)
                if key in (b"\r", b"\n"):
                    break
                if key in (b"y", b"Y", b"n", b"N"):
                    value = key in (b"y", b"Y")
                    break
                if key in (b"\x1b",):
                    value = False
                    break
                if key in (b"\x1b[C", b"\x1b[D", b"\x1b[A", b"\x1b[B", b"\t", b" ", b"h", b"l", b"j", b"k"):
                    value = not value
                    draw(False)
            submitted = True
        finally:
            termios.tcsetattr(descriptor, termios.TCSADRAIN, saved)
            self.stream.write("\r\033[2A\033[J")
            symbol = self.paint("32", "◇") if submitted else self.paint("31", "■")
            answer = (
                tr(("是" if value else "否"), ("Yes" if value else "No")) if submitted else tr("已取消", "Cancelled")
            )
            self.stream.write(f"{symbol}  {message}\n{self._bar()}  {self.dim(answer)}\n\033[?25h")
            self.stream.flush()
        return value

    # Progress --------------------------------------------------------------------------------

    @contextmanager
    def spinner(self, message: str) -> Iterator[Spinner]:
        """An animated line while work runs, closed with ◇ on success or ■ when it fails."""
        spinner = Spinner(self, message)
        self.write(self._bar())
        spinner.start()
        try:
            yield spinner
        except BaseException:
            spinner.stop()
            self.write(f"{self.paint('31', '■')}  {spinner.current}")
            raise
        spinner.stop()
        self.write(f"{self.paint('32', '◇')}  {spinner.final or spinner.current}")

    def progress_bar(self, percent: int, width: int = 24) -> str:
        filled = max(0, min(width, percent * width // 100))
        return self.brand("━" * filled) + self.paint("90", "─" * (width - filled))

    def overwrite(self, line: str) -> None:
        """Redraw the current line in place (a live terminal only)."""
        self.stream.write("\r\033[K" + _clip(line, self.columns() - 1))
        self.stream.flush()


class Spinner:
    def __init__(self, terminal: Terminal, message: str) -> None:
        self._terminal = terminal
        self.current = message
        self.final: str | None = None
        self._started = time.monotonic()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def update(self, message: str) -> None:
        changed, self.current = message != self.current, message
        if changed:
            self._tell()

    def _tell(self) -> None:
        """The desktop app follows the printed lines and shows the step under way."""
        from clipen.places import desktop_app

        if not self._terminal.live and desktop_app():
            self._terminal.write(f"│  {self.current}")

    def done(self, message: str) -> None:
        """What the line says once the work has finished."""
        self.final = message

    def start(self) -> None:
        if not self._terminal.live:
            self._tell()
            return
        self._terminal.stream.write("\033[?25l")
        self._thread = threading.Thread(target=self._spin, name="clipen-spinner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join()
            self._terminal.stream.write("\r\033[K\033[?25h")
            self._terminal.stream.flush()

    def _spin(self) -> None:
        frame = 0
        while True:
            elapsed = int(time.monotonic() - self._started)
            clock = (
                tr(f"{elapsed // 60} 分 {elapsed % 60:02d} 秒", f"{elapsed // 60}m {elapsed % 60:02d}s")
                if elapsed >= 60
                else tr(f"{elapsed} 秒", f"{elapsed}s")
            )
            symbol = self._terminal.paint("35", _FRAMES[frame % len(_FRAMES)])
            self._terminal.overwrite(f"{symbol}  {self.current}  {self._terminal.dim(clock)}")
            frame += 1
            if self._stopped.wait(0.08):
                return
