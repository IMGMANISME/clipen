"""Footage that does not open because the Mac is asking the person something.

The first time an app reads an external or network disk, macOS asks whether it may, and whoever opens the file waits
until the person answers. A film once stood still for a quarter of an hour that way with nothing on screen. So the
footage is opened when the person has just pressed the button, the page says what is being waited for, and the time
is written down as waiting, not as work.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

NOTE = "footage-waiting.json"
# A disk that has to spin up answers within this; past it, it is most likely the person who is being asked.
_SOON_SECONDS = 6
# How long one tool stands still before it hands the question back to the AI.
LONGEST_SECONDS = 240
# A note its writer has not touched for this long was left by a program that ended.
_FRESH_SECONDS = 5

_lock = threading.Lock()
_open_folders: set[str] = set()
_waiting: dict[str, list] = {}
# Told (project_id, seconds) once a wait is over; the program that works for a film writes it in its record.
waited = None


def is_waiting(folder: Path) -> bool:
    """Whether any of Clipen's programs is waiting right now to read this project's footage."""
    try:
        return time.time() - (folder / NOTE).stat().st_mtime < _FRESH_SECONDS
    except OSError:
        return False


def _begin(folder):
    with _lock:
        held = _waiting.setdefault(str(folder), [0, time.monotonic()])
        held[0] += 1


def _end(project_id, folder):
    """Several files may be waited for at once: the wait is one, from the first of them to the last."""
    with _lock:
        held = _waiting[str(folder)]
        held[0] -= 1
        if held[0]:
            return
        del _waiting[str(folder)]
    (folder / NOTE).unlink(missing_ok=True)
    seconds = round(time.monotonic() - held[1])
    if waited is not None and seconds:
        try:
            waited(project_id, seconds)
        except Exception as error:  # noqa: BLE001 - a line for the record never stops a film
            from clipen import errorlog

            errorlog.note("footage wait", error)


def opened(
    open_file, *, project_id, project_folder, footage_folder, cancel=None, longest=LONGEST_SECONDS, always=False
):
    """open_file()'s descriptor, waited for where the person can see it and stop it.

    Once a folder has opened in this program it opens straight away: macOS asks once."""
    key = str(footage_folder)
    if key in _open_folders or not (always or sys.platform == "darwin"):
        return open_file()
    done, answer = threading.Event(), {}

    def run():
        try:
            answer["file"] = open_file()
        except BaseException as error:  # noqa: BLE001 - handed to the caller below
            answer["error"] = error
        with _lock:
            left, answer["over"] = answer.get("left"), True
        done.set()
        if left and "file" in answer:
            os.close(answer["file"])

    threading.Thread(target=run, name="open-footage", daemon=True).start()
    if not done.wait(_SOON_SECONDS):
        project_folder = Path(project_folder)
        _begin(project_folder)
        started = time.monotonic() - _SOON_SECONDS
        try:
            while not done.wait(1):
                try:
                    (project_folder / NOTE).write_text(json.dumps({"folder": key}), encoding="utf-8")
                except OSError:
                    pass
                stopped = cancel is not None and cancel.is_set()
                if stopped or (longest is not None and time.monotonic() - started > longest):
                    with _lock:
                        if answer.get("over"):
                            break
                        answer["left"] = True
                    from clipen.projects import ProjectError

                    if stopped:
                        raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
                    raise ProjectError(
                        "footage_waiting",
                        "毛片還打不開：電腦可能正在問使用者能不能讀那顆硬碟，畫面上已經請他按「允許」。"
                        "這不是素材壞了，不要換做法；同樣的步驟再送一次就會接著等。",
                        status_code=409,
                    )
        finally:
            _end(project_id, project_folder)
    if "error" in answer:
        raise answer["error"]
    _open_folders.add(key)
    return answer["file"]


def first_look(projects, project_id, cancel) -> None:
    """Opens one file of each footage folder before the AI starts, so that macOS asks while the person is there.

    Nothing is said here about files that are missing or changed: the tools that need them do."""
    from clipen.projects import ProjectError

    from .discovery import DiscoveryError
    from .preview import MediaPreviewRepository

    with projects.connect(project_id) as database:
        rows = database.execute(
            "SELECT MIN(versions.version_id) AS version_id FROM asset_versions AS versions "
            "JOIN assets ON assets.asset_id=versions.asset_id JOIN media_streams AS streams "
            "ON streams.version_id=versions.version_id AND streams.kind IN ('video','audio') "
            "WHERE assets.project_id=? AND versions.probe_status='ready' GROUP BY assets.role",
            (project_id,),
        ).fetchall()
    media = MediaPreviewRepository(projects)
    for row in rows:
        try:
            source = media.open(project_id, row["version_id"], cancel=cancel, longest=None)
            try:
                os.pread(source.descriptor, 1, 0) if hasattr(os, "pread") else None
            finally:
                source.close()
        except (ProjectError, DiscoveryError, OSError):
            if cancel is not None and cancel.is_set():
                return
