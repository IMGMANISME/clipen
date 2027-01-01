"""Why something failed, kept in logs/server-errors.log in Clipen's own folder.

The page says what happened in plain words; what the program itself said goes here, for whoever looks into it.
Work in the background has no page to answer, so its failures would otherwise leave no trace at all.
"""

from __future__ import annotations

import sys
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

_LIMIT = 2 * 1024 * 1024
_file: Path | None = None
# Told of every error noted here, as listener(its kind, its code, places(), the text of the log): usage data keeps the kind and the
# places and nothing it said, and the program with a film's tools hands all of it to the one that started it (passed_on).
listener = None


def keep_in(log: Path) -> None:
    """Keep notes in this file from now on, and those of any thread that dies on an error nobody caught."""
    global _file
    _file = log
    earlier = threading.excepthook

    def crashed(args) -> None:
        if args.exc_value is not None:
            note(f"thread {getattr(args.thread, 'name', '?')}", args.exc_value)
        earlier(args)

    threading.excepthook = crashed


def append(text: str, log: Path | None) -> None:
    if log is None:
        return
    try:
        log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > _LIMIT:
            log.replace(log.with_name(log.name + ".1"))
        with log.open("a", encoding="utf-8") as stream:
            stream.write(text + "\n")
    except OSError:
        pass


def places(error: BaseException) -> list:
    """Where in Clipen's own code: [[file, line, function]]. Python's own files and a library's are left out: their paths may name the
    person."""
    root, at = Path(__file__).parent, []
    for frame, line in traceback.walk_tb(error.__traceback__):
        try:
            at.append([Path(frame.f_code.co_filename).relative_to(root).as_posix(), line, frame.f_code.co_name])
        except ValueError:
            continue
    return at[-6:]


def _tell(*said) -> None:
    if listener is not None:
        try:
            listener(*said)
        except Exception:  # noqa: BLE001 - an error's note never makes another
            pass


def tell(error: BaseException, text: str = "") -> None:
    code = getattr(error, "code", None)
    _tell(type(error).__name__, code if isinstance(code, str) else None, places(error), text)


def passed_on(where: str, name: str, code: str | None, at: list, text: str) -> None:
    """An error noted in another of Clipen's programs, which has no log of its own."""
    append(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {where}\n{text}", _file)
    _tell(name, code, at, "")


def note(where: str, error: BaseException | None = None, details: str = "") -> None:
    """One failure: where it happened, the error with its traceback, and what an outside program printed."""
    text = f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {where}\n"
    if error is not None:
        text += "".join(traceback.format_exception(type(error), error, error.__traceback__))
    if details:
        text += details.rstrip() + "\n"
    append(text, _file)
    if error is not None:
        tell(error, text)


def tail(path_or_file, size: int = 4000) -> str:
    """The end of what a program printed, from a file kept while it ran."""
    try:
        if isinstance(path_or_file, Path):
            with path_or_file.open("rb") as handle:
                return tail(handle, size)
        path_or_file.seek(0, 2)
        path_or_file.seek(max(0, path_or_file.tell() - size))
        return path_or_file.read().decode("utf-8", "replace").strip()
    except (OSError, ValueError):
        return ""


def printed(text: str) -> None:
    """What went wrong, for the terminal Clipen is open in: as the program says it in a test version, in one plain sentence
    otherwise. All of it is in the log either way, which is for whoever calls this to see to."""
    from clipen import trial

    if not trial.TRIAL:
        from clipen.i18n import tr
        from clipen.problem_report import how

        text = tr(f"Clipen 有一件事沒有做好。要回報的話，{how()}。", f"Something in Clipen did not work. To report it, {how()}.") + "\n"
    try:
        sys.stderr.write(text)
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
