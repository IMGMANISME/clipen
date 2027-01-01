"""Several processes drawing the frames of a film side by side, handed out one at a time and given back in order."""

from __future__ import annotations

import functools
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from clipen.projects import ProjectError

from .ways import Unclear


@functools.cache
def memory() -> float:
    """How much memory the computer has, in GB; 0 where that cannot be told."""
    try:
        if sys.platform == "darwin":
            done = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3)
            return int(done.stdout) / 1024**3
        if os.name == "nt":
            from clipen.usage_shapes import _windows_memory

            return _windows_memory() / 1024**3
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


# What one process holds while it draws in 4K, in GB: 0.4 for bare footage, up to 2.5 with layers that light the picture.
_LARGE = 2.5


def hands(pixels) -> int:
    """How many processes to draw with: each needs a processor, and room for large pictures."""
    most = max(1, min(8, (os.cpu_count() or 4) - 1))
    if pixels <= 2600 * 1500:
        return most
    # The rest of the memory is for reading the footage, for what else is open, and for the person's own work.
    return max(1, min(most, int(memory() * 0.4 / _LARGE))) if memory() else min(most, 3)


def gently(process, by=10):
    """Whatever somebody waits for goes before this process. by: how far it stands back; the more, the longer it waits."""
    try:
        if os.name == "nt":
            import ctypes

            ctypes.windll.kernel32.SetPriorityClass(int(process._handle), 0x4000)  # below normal
        else:
            os.setpriority(os.PRIO_PROCESS, process.pid, by)
    except (OSError, AttributeError):
        pass
    return process


class Crew:
    def __init__(self, count, cancel=None, beside=False):
        """beside: it is drawn while somebody else works, and stands back for them."""
        self.cancel = cancel or threading.Event()
        self.folder = tempfile.TemporaryDirectory(prefix="clipen-draw-")
        self.errors = open(Path(self.folder.name) / "errors.txt", "w+b")
        paths = [p for p in sys.path if p] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(dict.fromkeys(paths)), "PYTHONIOENCODING": "utf-8"}
        extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        self.count, self._start = (
            count,
            lambda: subprocess.Popen(
                [sys.executable, "-m", "clipen.post.hand"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self.errors,
                env=env,
                **extra,
            ),
        )
        self.beside = beside
        self.hands, self._guard, self._films = [], threading.Lock(), {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        for process in self.hands:
            if process.poll() is None:
                process.kill()
            process.wait()
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
        self.hands = []
        self.errors.close()
        self.folder.cleanup()

    def film(self, said, fonts):
        """Keeps what a film is told where every process can read it; its place."""
        text = json.dumps({"film": said, "fonts": fonts}, ensure_ascii=False)
        with self._guard:
            if text not in self._films:
                path = Path(self.folder.name) / f"{len(self._films):05d}.json"
                path.write_text(text, encoding="utf-8")
                self._films[text] = str(path)
            return self._films[text]

    def _ask(self, process, scale, film, frame):
        try:
            process.stdin.write((json.dumps({"film": film, "scale": scale, "frame": frame}) + "\n").encode())
            process.stdin.flush()
            head = process.stdout.read(9)
            good, length = struct.unpack("<BQ", head)
            data = process.stdout.read(length)
        except (OSError, ValueError, struct.error) as error:
            raise ProjectError("post_draw_failed", "後製畫面畫到一半停了，請再試一次。", status_code=409) from error
        if good == 1:
            raise Unclear(data.decode())
        if good or len(data) != length:
            failed = ProjectError("post_draw_failed", "這一格後製畫面畫不出來。", status_code=409)
            failed.details = data.decode(errors="replace")[:600]
            raise failed
        return data

    def draw(self, frames, scale):
        """The pictures of [(film, frame)] as bytes, in the order asked; only a few ahead of whoever takes them."""
        frames = list(frames)
        while len(self.hands) < min(self.count, len(frames)):
            self.hands.append(gently(self._start()) if self.beside else self._start())
        turn, made, failed = threading.Condition(), {}, []
        state = {"next": 0, "taken": 0, "over": False}

        def work(process):
            while True:
                with turn:
                    while (
                        not state["over"]
                        and state["next"] < len(frames)
                        and state["next"] - state["taken"] > 3 * self.count
                    ):
                        turn.wait(0.5)
                    if state["over"] or state["next"] >= len(frames):
                        return
                    n = state["next"]
                    state["next"] += 1
                try:
                    data = self._ask(process, scale, *frames[n])
                except BaseException as error:
                    with turn:
                        failed.append(error)
                        turn.notify_all()
                    return
                with turn:
                    made[n] = data
                    turn.notify_all()

        workers = [threading.Thread(target=work, args=(p,), daemon=True) for p in self.hands]
        for worker in workers:
            worker.start()
        try:
            for n in range(len(frames)):
                with turn:
                    while n not in made:
                        if self.cancel.is_set():
                            raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
                        if failed:
                            raise failed[0]
                        turn.wait(0.3)
                    data = made.pop(n)
                    state["taken"] = n + 1
                    turn.notify_all()
                yield data
        finally:
            with turn:
                state["over"] = True
                turn.notify_all()
            if self.cancel.is_set():
                for process in self.hands:
                    process.kill()
            for worker in workers:
                worker.join(timeout=60)
