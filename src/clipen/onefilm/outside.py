"""The layers of a film are drawn by the Clipen that is open, for the tools the AI's program starts.

On a Mac those tools run under the rules that keep the AI's program from the person's files (providers/footage_guard.py), and a
browser in there cannot have a sandbox of its own. So they ask, as the app is asked for its drawing (painting/quiet.py): a folder with
a job in it, through a socket, for the pictures and an answer. Every AI's tools do, wherever there are such sockets.

Whoever asks is not trusted with more than the one film. Its folder is opened before the AI starts and everything is found from there,
step by step and through no link: the frames of its clips are read, its sheets are written, the typefaces Clipen has are read, and
what else a job names is not there (given.py). What is drawn runs in the sealed browser (painting/browser.py) like all that is drawn."""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from clipen import errorlog
from clipen.post.crew import gently

from . import drawing
from .given import HERE

MOST = 8  # The tools ask for no more pages at once than the computer has room for; this is only the end of it.
JOB = re.compile(r"\.drawing-\w+")


def there_is_one():
    """Whether the tools ask this Clipen to draw: not where the app draws, which has its own way, nor on Windows, where Python has no
    such sockets and nothing keeps a browser from its sandbox."""
    return drawing.painter() is None and hasattr(socket, "AF_UNIX") and os.name == "posix"


class Room:
    """Open while an AI makes one film."""

    def __init__(self, film):
        self.film, self.over, self.free = Path(film), threading.Event(), threading.BoundedSemaphore(MOST)
        self.folder = self.server = None
        self.where, self.open = "", []

    def __enter__(self):
        from clipen.painting import browser
        from clipen.rendering import fetched_fonts

        if browser._confined():
            errorlog.note("the browser that draws", RuntimeError("Clipen itself was started under rules of the system, so it has no sandbox of its own"))
        try:
            self.faces = fetched_fonts.root()
            for folder in (self.film, self.faces):
                folder.mkdir(parents=True, exist_ok=True)
                self.open.append(os.open(folder, HERE & ~getattr(os, "O_NOFOLLOW", 0)))
            # A socket's path may be no longer than about a hundred letters.
            here = tempfile.gettempdir()
            self.folder = tempfile.mkdtemp(prefix="clipen-", dir=here if len(here) < 70 else "/tmp")
            self.where = os.path.join(self.folder, "draw")
            self.server = socket.socket(socket.AF_UNIX)
            self.server.bind(self.where)
            self.server.listen(MOST)
            threading.Thread(target=self._serve, name="clipen-drawing-room", daemon=True).start()
        except OSError as error:
            # Whoever asks is told that nobody is there.
            errorlog.note("the drawing for an AI's tools", error)
        return self

    def __exit__(self, *_):
        self.over.set()
        if self.server:
            self.server.close()
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
        for _ in range(MOST):
            self.free.acquire(timeout=5)  # What was drawn is over before its folders are let go.
        for one in self.open:
            os.close(one)
        sheets = self.film / "sheets"
        if sheets.is_dir() and not sheets.is_symlink():
            for left in sheets.iterdir():
                if JOB.fullmatch(left.name) and not left.is_symlink():
                    shutil.rmtree(left, ignore_errors=True)

    def _serve(self):
        while not self.over.is_set():
            try:
                line, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._taken, args=(line,), daemon=True).start()

    def _taken(self, line):
        with line:
            try:
                line.settimeout(5)
                asked = json.loads(line.makefile("rb").readline(4096))
                if asked.get("hello"):
                    said = {"here": True}
                elif self.over.is_set() or not self.free.acquire(blocking=False):
                    said = {"full": True}
                else:
                    try:
                        said = self._draw(line, asked)
                    finally:
                        self.free.release()
                line.settimeout(5)
                line.sendall((json.dumps(said) + "\n").encode())
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass  # Whoever asked is gone, or asked for nothing that is known here.

    def _draw(self, line, asked):
        folder = Path(asked["folder"])
        if str(folder.parent) != str(self.film / "sheets") or not JOB.fullmatch(folder.name):
            return {"error": "that is no job of this film"}
        command = [sys.executable, "-m", "clipen.onefilm.browser", folder.name, str(self.film), str(self.faces), *map(str, self.open)]
        with tempfile.TemporaryFile() as errors:
            try:
                process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, pass_fds=self.open)
            except OSError as error:
                return {"error": f"the drawing program could not be started: {error}"}
            if asked.get("beside"):
                gently(process)
            try:
                while process.poll() is None:
                    # It says no more; what comes is that it hangs up, because the drawing was called off or took too long.
                    if self.over.is_set() or (select.select([line], [], [], 0.01)[0] and not line.recv(1)):
                        return {"over": True}
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            if process.returncode:
                errors.seek(0)
                return {"error": f"the drawing program ended with {process.returncode} {errors.read()[-400:].decode(errors='replace')}".strip()}
        return {"over": True}
