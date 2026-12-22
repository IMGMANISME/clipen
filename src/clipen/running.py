"""The Clipen instances running on this Mac: how to find one, say it is ready, and stop it.

Standard library only: `clipen stop` runs on the Python that set Clipen up, before any dependency is
loaded. Each workspace's controller writes a small private record (port, secret, process and AI) beside
its lock; a record only counts once the controller on that port answers with the same secret, so a stale
record or a reused process number is never acted on.
"""

from __future__ import annotations

import http.client
import json
import os
import signal
import stat
import time
from pathlib import Path

from clipen import places
from clipen.i18n import tr
from clipen.terminal import Terminal

HOST = "127.0.0.1"
RECORD_SCHEMA = 1
# The line an AI reads to know Clipen is open: where, with which AI, and whether that AI is connected.
READY_PREFIX = "CLIPEN_READY"


_NAMES = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}


def ready_line(url: str, provider: str | None, state: str | None, requested: str | None = None) -> str:
    """The line an AI reads. When a Clipen already running here uses another AI than the one asked for, it
    also says which was asked for, so the AI can tell that its choice did not take."""
    line = f"{READY_PREFIX} url={url} provider={provider or 'unknown'} state={state or 'unknown'}"
    if requested is not None and provider is not None and requested != provider:
        line += f" requested={requested}"
    return line


def other_ai(running: str | None, requested: str) -> str | None:
    """What to tell someone who asked for one AI where Clipen already runs with another; None when it is the
    same AI, or the running one is not known. Switching is theirs to do: a running edit would stop."""
    if running is None or running == requested:
        return None
    now, wanted = _NAMES.get(running, running), _NAMES.get(requested, requested)
    return tr(
        f"這個資料夾的 Clipen 已經在用 {now} 執行，不是你要的 {wanted}。要換成 {wanted}：先輸入 clipen stop 關閉"
        f"（正在剪的會停下來，請等它剪完），再執行 clipen {requested}",
        f"Clipen is already running in this folder with {now}, not {wanted}. To switch to {wanted}, type clipen stop"
        f" (an edit in progress would stop, so let it finish first), then run clipen {requested}",
    )


def read_record(path: Path) -> dict | None:
    """A controller's record, or None when it is missing, unsafe or malformed."""
    descriptor = -1
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096 or places.open_to_others(info.st_mode):
            return None
        raw = os.read(descriptor, 4097)
        if len(raw) > 4096:
            return None
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict) or value.get("schema") != RECORD_SCHEMA:
            return None
        port, secret, pid = value.get("port"), value.get("secret"), value.get("pid")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            return None
        if not isinstance(secret, str) or not 32 <= len(secret) <= 256:
            return None
        record = {"port": port, "secret": secret, "pid": None, "provider": None, "state": None}
        if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1:
            record["pid"] = pid
        for key in ("provider", "state"):
            if isinstance(value.get(key), str) and value[key].isascii() and len(value[key]) <= 40:
                record[key] = value[key]
        return record
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def answers(port: int, secret: str, timeout: float = 0.5) -> bool:
    """Whether the controller on this port is the one that wrote the record."""
    connection = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        connection.request(
            "POST",
            "/api/instance/reopen",
            body=b"",
            headers={"Host": f"localhost:{port}", "X-Clipen-Instance": secret, "Content-Length": "0"},
        )
        response = connection.getresponse()
        body = response.read(4097)
        if response.status != 200 or len(body) > 4096:
            return False
        value = json.loads(body.decode("utf-8"))
        return isinstance(value, dict) and value.get("running") is True
    except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError):
        return False
    finally:
        connection.close()


def _request_stop(port: int, secret: str, timeout: float = 5.0) -> bool:
    """Ask the controller that wrote the record to close itself."""
    connection = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        connection.request(
            "POST",
            "/api/instance/stop",
            body=b"",
            headers={"Host": f"localhost:{port}", "X-Clipen-Instance": secret, "Content-Length": "0"},
        )
        response = connection.getresponse()
        response.read(4097)
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def running_instances(data_root: Path) -> list[dict]:
    """Every controller that answers for its record, with the folder it was started from."""
    found = []
    try:
        roots = sorted((data_root / "workspace-instances").glob("wsp_*"))
    except OSError:
        return []
    for root in roots:
        record = read_record(root / ".controller.json")
        if record is None or not answers(record["port"], record["secret"]):
            continue
        try:
            folder = json.loads((root / "workspace.json").read_text(encoding="utf-8")).get("path")
        except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
            folder = None
        found.append({**record, "root": root, "folder": folder if isinstance(folder, str) else None})
    return found


def stop(instance: dict, *, wait: float = 20.0) -> bool:
    """Ask one controller to shut down as Ctrl+C would, and wait for it to finish closing.

    SIGINT, not SIGTERM: Clipen closes its work on Ctrl+C, and the server it runs on ends the process at
    once on SIGTERM. True once the process is gone, or, if it is still finishing up, no longer serving."""
    pid = instance.get("pid")
    if pid is None:
        return False
    if places.WINDOWS:
        # Windows has no Ctrl+C signal to send another console's process, and os.kill would end it at
        # once, without closing its work; so Clipen is asked to close itself, as Ctrl+C would.
        if not _request_stop(instance["port"], instance["secret"]):
            return False
    else:
        try:
            os.kill(pid, signal.SIGINT)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not places.alive(pid):
            return True
        time.sleep(0.2)
    if places.WINDOWS:
        # Asked over its endpoint, it stops serving at once; it is closed only once its process has ended.
        return False
    return not answers(instance["port"], instance["secret"], timeout=0.3)


def stop_all(data_root: Path, terminal: Terminal) -> int:
    """`clipen stop`: close every running Clipen, as Ctrl+C would in its own terminal."""
    instances = running_instances(data_root)
    if not instances:
        terminal.step(tr("Clipen 沒有在執行", "Clipen is not running"))
        return 0
    failed = 0
    for instance in instances:
        where = (instance["folder"] or "").replace(str(Path.home()), "~", 1)
        if stop(instance):
            terminal.step(tr(f"已關閉 Clipen {where}", f"Closed Clipen {where}").rstrip())
        else:
            failed += 1
            terminal.error(
                tr(
                    f"關不掉 {where} 的 Clipen；請到它的 Terminal 按 Ctrl+C",
                    f"Could not close Clipen in {where}; press Ctrl+C in its terminal",
                )
            )
    return 1 if failed else 0
