"""`clipen report`: what the app's own menu calls "Report a problem", for a Clipen from npm, which has no menu.

The file is written by the app's own desktop/app/report.cjs, so both take the same things out and read the same way. Node is there
wherever npm installed Clipen. Standard library only: a Clipen that cannot start must still be able to tell why."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path
from typing import TextIO

from clipen import __version__, places, trial
from clipen.i18n import tr
from clipen.terminal import Terminal

PAGE = "https://github.com/IMGMANISME/clipen/issues/new?template=bug_report.yml"


def _logs(data_root: Path) -> list[Path]:
    logs = data_root / "logs"
    newest = lambda pattern, most: sorted(logs.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)[:most]  # noqa: E731
    try:
        return [
            *newest("clipen-wsp_*.log", 1),
            *(logs / f"{name}.log" for name in ("server-errors", "film-times", "beside-films")),
            *newest("bootstrap*.log", 3),
        ]
    except OSError:
        return []


def write(repo_root: Path, data_root: Path, running: list[str], stream: TextIO | None = None) -> int:
    terminal = Terminal(stream) if stream else Terminal()
    terminal.intro(tr("回報問題", "Report a problem"))
    logs = data_root / "logs"
    writer, node = repo_root / "desktop" / "app" / "report.cjs", shutil.which("node")
    downloads = Path.home() / "Downloads"
    asked = {
        "downloads": str(downloads if downloads.is_dir() else Path.cwd()),
        "title": tr("Clipen 問題回報", "Clipen problem report"),
        "facts": [
            ["Clipen", f"{__version__} (npm)"],
            ["System", f"{platform.system()} {platform.release()} {platform.machine()}"],
            ["Python", platform.python_version()],
            ["Running", "yes" if running else "no"],
        ],
        "logs": [str(p) for p in _logs(data_root)],
        "folders": [str(data_root), str(Path.cwd()), *(f for f in running if f)],
        "brief": not trial.TRIAL,
        "now": str(logs / "film-times.log") if running else None,
    }
    try:
        if node is None or not writer.is_file():
            raise FileNotFoundError("node" if node is None else writer.name)
        done = subprocess.run(
            [node, str(writer)],
            input=json.dumps(asked),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        if done.returncode:
            raise OSError(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else f"exit {done.returncode}")
        file = Path(json.loads(done.stdout)["file"])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        terminal.error(tr(f"沒有整理好：{error}", f"The file could not be made: {error}"))
        terminal.outro(tr(f"紀錄在這個資料夾：{logs}", f"The logs are in this folder: {logs}"))
        return 1
    terminal.step(tr(f"整理好了：{file}", f"The file is ready: {file}"))
    for line in (
        tr(
            "帳號名稱、資料夾和檔名都先遮掉了；最近幾支片的剪輯計畫和片上的字會留著，才查得出問題。",
            "Your account name, folders and files are taken out. The plan of your newest films and the words on them stay in, so that the trouble can be found.",
        )
        if trial.TRIAL
        else tr(
            "帳號名稱、資料夾和檔名都先遮掉了。裡面有版本、哪一步失敗、錯誤訊息和花多久，沒有片子的內容。",
            "Your account name, folders and files are taken out. It holds the version, what failed, the error messages and how long things took, and nothing of what is in your films.",
        ),
        tr(
            "先打開看過，再附到這一頁（GitHub，公開的，要先登入）：",
            "Read through it first, then add it on this page (GitHub: it is public and asks you to sign in):",
        ),
        PAGE,
    ):
        terminal.write(f"   {line}")
    terminal.outro(tr("這份檔案不會自動傳送。", "This file is not sent automatically."))
    return 0


def how() -> str:
    """What the person does for it, for a message that sends them there."""
    if places.desktop_app():
        return tr("按選單的「回報問題…」", "choose Report a Problem… in the menu")
    return tr("在終端機執行 clipen report", "type clipen report in a terminal")
