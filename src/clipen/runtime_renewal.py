"""An updated Clipen goes on with the packages the version before it installed. Standard library only.

Every version of the desktop app copies its program to a folder of its own, and the runtime names the folder it was
made for. That alone is no reason to download everything again: the runtime is moved to the new version, pip changes
only the packages whose version changed, and `clipen` in it then points at the new program."""

from __future__ import annotations

import json
import platform
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from clipen import intact
from clipen.i18n import tr
from clipen.own_python import sealed_environment
from clipen.places import venv_python

_MARK = ".clipen-desktop"
_RENEWING = "renewing"
# What the program imports as it starts; one that does not load means the runtime is not whole.
_LOADS = "import clipen, cryptography, cv2, jsonschema, numpy, PIL, playwright, skia, starlette, uharfbuzz, uvicorn; print(clipen.__file__)"


def _receipt(runtime: Path) -> dict | None:
    receipt = runtime / "clipen-runtime.json"
    if runtime.is_symlink() or not runtime.is_dir() or receipt.is_symlink():
        return None
    try:
        found = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return found if isinstance(found, dict) else None


def _left_behind(made_for: Path, repo_root: Path) -> bool:
    """Whether the Clipen this runtime was made for is gone, or an earlier version of this same app. Another Clipen
    that is still there keeps its own."""
    if made_for == repo_root:
        return True
    if not made_for.exists():
        return True
    return made_for.parent == repo_root.parent and all((one / _MARK).is_file() for one in (made_for, repo_root))


def kept_runtime(root: Path, repo_root: Path, schema: int) -> Path | None:
    """The newest runtime an earlier version left that this one can go on with: same Python, same kind of computer."""
    if root.is_symlink() or not root.is_dir():
        return None
    found = []
    for runtime in (*root.glob("[0-9a-f]" * 16), *root.glob(f".*.{_RENEWING}")):
        receipt = _receipt(runtime)
        if (
            receipt is None
            or receipt.get("schema") != schema
            or receipt.get("python") != f"{sys.version_info.major}.{sys.version_info.minor}"
            or receipt.get("platform") != f"{platform.system()}-{platform.machine()}"
            or not isinstance(receipt.get("repo_root"), str)
            or not intact.has_python(runtime)
            or not _left_behind(Path(receipt["repo_root"]), repo_root)
        ):
            continue
        found.append((str(receipt.get("created_at") or ""), runtime))
    return max(found)[1] if found else None


def superseded(root: Path, current: Path, repo_root: Path) -> Iterable[Path]:
    """Runtimes of versions that are gone, once the current one is ready."""
    for runtime in (*root.glob("[0-9a-f]" * 16), *root.glob(f".*.{_RENEWING}")):
        receipt = _receipt(runtime)
        if runtime == current or receipt is None or not isinstance(receipt.get("repo_root"), str):
            continue
        made_for = Path(receipt["repo_root"])
        if made_for != repo_root and _left_behind(made_for, repo_root):
            yield runtime


def renewing(root: Path, fingerprint: str) -> Path:
    return root / f".{fingerprint}.{_RENEWING}"


def _pins(requirements: Path) -> dict[str, str]:
    """{package: pinned version} for the packages that are always installed."""
    return {
        name: line.split("==", 1)[1].strip() for name, line in intact.required(requirements).items() if "==" in line
    }


def _named(requirements: Path) -> set[str]:
    """Every package the file names, also the ones only some systems get."""
    lines = (raw.partition("#")[0].strip() for raw in requirements.read_text(encoding="utf-8").splitlines())
    return {
        intact.canonical(re.split(r"[<>=!~;\[\s@]", line, maxsplit=1)[0])
        for line in lines
        if line and not line.startswith("-")
    }


def changed_packages(runtime: Path, requirements: Path, tools: dict[str, str]) -> tuple[list[str], list[str]]:
    """(packages this version wants in another version or does not have yet, packages nothing wants any more)."""
    present = {
        name: info.name.removesuffix(".dist-info").rsplit("-", 1)[1]
        for name, (info, _library) in intact.packages(runtime).items()
    }
    wanted = {**{intact.canonical(name): version for name, version in tools.items()}, **_pins(requirements)}
    changed = sorted(name for name, version in wanted.items() if present.get(name) != version)
    named = _named(requirements) | set(wanted) | {"clipen"}
    return changed, sorted(name for name in present if name not in named)


def loads_from(runtime: Path, repo_root: Path) -> bool:
    """Whether this runtime starts, and what it starts is the program in `repo_root` and no other."""
    try:
        ran = subprocess.run(
            [str(venv_python(runtime)), "-I", "-c", _LOADS],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            env=sealed_environment({}) | _system_environment(),
        )
        lines = ran.stdout.strip().splitlines()
        return ran.returncode == 0 and bool(lines) and Path(lines[-1]).resolve().is_relative_to(repo_root.resolve())
    except (OSError, subprocess.SubprocessError):
        return False


def _system_environment() -> dict[str, str]:
    import os

    return {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR"}
    }


class PipProgress:
    """Follows pip's own lines and says which package is under way, how much of it is here and how far all of it is."""

    # Downloading is nearly all of the wait; unpacking has the last part of the bar.
    _DOWNLOADS = 88

    def __init__(self, tell: Callable[[str], None], total: int) -> None:
        self._tell, self._total = tell, max(1, total)
        self._name, self._count, self._last = "", 0, 0.0

    def __call__(self, line: str) -> None:
        line = line.strip()
        if match := re.match(
            r"(?:Downloading|Using cached) (?:\S*/)?([A-Za-z0-9_.]+)-\d\S*\.(?:whl|tar\.gz)(?: \(|$)", line
        ):
            self._name = match[1].replace("_", "-")
            self._count = min(self._total, self._count + 1)
            self._say(0.0 if line.startswith("Downloading") else 1.0)
        elif self._name and (match := re.match(r"Progress (\d+) of (\d+)$", line)):
            done, size = int(match[1]), int(match[2])
            now = time.monotonic()
            if size and (done >= size or now - self._last >= 0.5):
                self._last = now
                self._say(
                    done / size,
                    tr(f"{done / 1e6:.1f} / {size / 1e6:.1f} MB", f"{done / 1e6:.1f} / {size / 1e6:.1f} MB"),
                )
        elif match := re.match(r"Installing collected packages: (.+)", line):
            count = len(match[1].split(","))
            self._tell(
                tr(
                    f"{self._DOWNLOADS}%  正在放好 {count} 個套件",
                    f"{self._DOWNLOADS}%  Putting {count} packages in place",
                )
            )

    def _say(self, part: float, amount: str = "") -> None:
        percent = int((self._count - 1 + part) * self._DOWNLOADS / self._total)
        amount = f" {amount}" if amount else ""
        self._tell(
            tr(
                f"{percent}%  下載套件 {self._name}{amount}（第 {self._count} 個，共 {self._total} 個）",
                f"{percent}%  Downloading {self._name}{amount} ({self._count} of {self._total})",
            )
        )
