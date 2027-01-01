"""Which speech recognition this computer runs, shared by bootstrap and analysis. Standard library only.

The models themselves are entries in local_models/catalog.json; nothing here names a model or a version."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from clipen.local_models import choice
from clipen.local_models.catalog import Release, catalog, newest

AsrRelease = Release
PROGRESS_RECORD_PREFIX = "CLIPEN_PROGRESS\t"
# Read as text by the desktop app in the program of a Clipen installed from npm (from_npm.py). Before there was this line, a
# model file with a second name on the disk (a hard link) counted as damaged, and was downloaded again.
MODEL_FILES_MAY_HAVE_TWO_NAMES = True


def _newest(target: str) -> Release:
    release = newest("speech", target)
    # A list this Clipen cannot read offers nothing: an unpinned release is never installed.
    return release or Release("unlisted", "unlisted", "", "", "", (), "asr-runtime.txt", job="speech", target=target)


# What a computer without speech recognition sets up: the newest in the list for each kind.
MAC_RELEASE = _newest("mac")
WINDOWS_GPU_RELEASE = _newest("windows-gpu")
WINDOWS_CPU_RELEASE = _newest("windows-cpu")
RELEASE_ID = MAC_RELEASE.release_id
MODEL_ID = MAC_RELEASE.model_id
MODEL_NAME = MAC_RELEASE.model_name
MODEL_REVISION = MAC_RELEASE.revision
MODEL_REPOSITORY = MAC_RELEASE.repository
MODEL_FILES = MAC_RELEASE.files
MODEL_DOWNLOADS = MAC_RELEASE.downloads
DOWNLOAD_BYTES = MAC_RELEASE.download_bytes
INSTALLED_BYTES = MAC_RELEASE.installed_bytes
ASR_SOFTWARE_LICENSE = MAC_RELEASE.software_license
ASR_SOFTWARE_LICENSE_URL = MAC_RELEASE.software_license_url
MODEL_LICENSE = MAC_RELEASE.model_license
MODEL_LICENSE_URL = f"https://huggingface.co/{MODEL_REPOSITORY}"
LICENSE_NOTICE = MAC_RELEASE.license_notice
NOTICE_VERSION = MAC_RELEASE.notice_version
SUPERSEDED_RELEASE_IDS = catalog().retired.get("speech", ())


# CUDA 13 (the cu132 PyTorch build) needs NVIDIA driver 580 or newer and a card from the GeForce 16/20 series
# (Turing) on. The 1.7B model used about 4.4 GiB on an 8 GiB card; Windows keeps some for the screen.
_MIN_DRIVER = 580
_MIN_COMPUTE = (7, 5)
_MIN_GPU_MEMORY_MIB = 6 * 1024
# Which recognizer a Windows computer sets up: "auto" decides from the graphics card, "gpu" or "cpu" is the
# person's own choice (`clipen speech gpu|cpu|auto`, saved as speech_device in settings.json).
DEVICE_CHOICES = ("auto", "gpu", "cpu")


@dataclass(frozen=True)
class GpuCheck:
    """Whether the NVIDIA graphics card can run speech recognition, and if not, why."""

    usable: bool
    # "ok", "no_gpu", "driver_too_old", "gpu_too_old" or "not_enough_memory".
    reason: str
    # The card as nvidia-smi names it, its driver and memory, for the person to read.
    detail: str = ""


def _query_gpus(tool: str, fields: str) -> list[list[str]] | None:
    import subprocess

    try:
        listed = subprocess.run(
            [tool, f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if listed.returncode != 0:
        return None
    rows = [[part.strip() for part in line.split(",")] for line in listed.stdout.splitlines() if line.strip()]
    return rows or None


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _compute(text: str) -> tuple[int, int] | None:
    parts = text.split(".")
    return (int(parts[0]), int(parts[1])) if len(parts) == 2 and all(p.isdigit() for p in parts) else None


def check_nvidia_gpu() -> GpuCheck:
    """Check the driver, the card's generation and its memory before anything is downloaded for it."""
    import shutil

    tool = shutil.which("nvidia-smi")
    if tool is None:
        return GpuCheck(False, "no_gpu")
    # Drivers older than about 2022 do not know compute_cap; ask again without it.
    rows = _query_gpus(tool, "name,driver_version,memory.total,compute_cap")
    with_compute = rows is not None
    if rows is None:
        rows = _query_gpus(tool, "name,driver_version,memory.total")
    if rows is None:
        return GpuCheck(False, "no_gpu")
    first_problem: GpuCheck | None = None
    for row in rows:
        if len(row) < 3:
            continue
        name, driver, memory = row[0], row[1], _number(row[2])
        detail = f"{name} · driver {driver}" + (f" · {int(memory)} MiB" if memory is not None else "")
        major = _number(driver.split(".")[0]) if driver else None
        compute = _compute(row[3]) if with_compute and len(row) > 3 else None
        if major is None or major < _MIN_DRIVER:
            problem = GpuCheck(False, "driver_too_old", detail)
        elif compute is not None and compute < _MIN_COMPUTE:
            problem = GpuCheck(False, "gpu_too_old", detail)
        elif memory is None or memory < _MIN_GPU_MEMORY_MIB:
            problem = GpuCheck(False, "not_enough_memory", detail)
        else:
            return GpuCheck(True, "ok", detail)
        first_problem = first_problem or problem
    return first_problem or GpuCheck(False, "no_gpu")


def has_nvidia_gpu() -> bool:
    """Whether an NVIDIA graphics card here can run speech recognition."""
    return check_nvidia_gpu().usable


def this_release(system: str | None = None, machine: str | None = None, gpu: bool | None = None) -> AsrRelease | None:
    """The speech recognition this computer runs, or None where Clipen has none."""
    import platform

    system = system or platform.system()
    machine = machine or platform.machine()
    if (system, machine) == ("Darwin", "arm64"):
        return MAC_RELEASE
    if (system, machine) == ("Windows", "AMD64"):
        return WINDOWS_GPU_RELEASE if (has_nvidia_gpu() if gpu is None else gpu) else WINDOWS_CPU_RELEASE
    return None


def device_choice(data_root: Path) -> str:
    """The person's choice of recognizer on Windows, saved in settings.json by `clipen speech`: "auto" unless
    they chose "gpu" or "cpu"."""
    try:
        chosen = json.loads((Path(data_root) / "settings.json").read_text(encoding="utf-8")).get("speech_device")
    except (OSError, ValueError, AttributeError):
        return "auto"
    return chosen if chosen in DEVICE_CHOICES else "auto"


def _unusable_file(data_root: Path) -> Path:
    return Path(data_root) / "asr" / "gpu-unusable.json"


def gpu_trial_failed(data_root: Path) -> str | None:
    """Why the graphics card failed its trial after an install, if it did; "auto" then stays on the processor."""
    try:
        return str(json.loads(_unusable_file(data_root).read_text(encoding="utf-8")).get("reason") or "failed")
    except (OSError, ValueError, AttributeError):
        return None


def record_gpu_trial(data_root: Path, reason: str | None) -> None:
    """Remember that the card failed its trial (reason), or forget it (None) when the person chooses again."""
    path = _unusable_file(data_root)
    if reason is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps({"reason": reason[:200]}) + "\n", encoding="utf-8")


def choose_release(
    data_root: Path, system: str | None = None, machine: str | None = None, gpu: GpuCheck | None = None
) -> AsrRelease | None:
    """The recognizer this computer uses, or is to set up. On Windows: the person's choice of device; otherwise the
    graphics card if it passes its check and has not failed a trial here, else the processor. Of that kind, the one
    set up here already stays in use when the list has a newer one (local_models.choice)."""
    import platform

    system = system or platform.system()
    machine = machine or platform.machine()
    release = this_release(system, machine, False)
    if (system, machine) == ("Windows", "AMD64"):
        device = device_choice(data_root)
        if device != "cpu" and (
            device == "gpu" or gpu_trial_failed(data_root) is None and (gpu or check_nvidia_gpu()).usable
        ):
            release = WINDOWS_GPU_RELEASE
    return None if release is None else choice.active(data_root, "speech", release.target) or release


def release_root(data_root: Path, release: AsrRelease = MAC_RELEASE) -> Path:
    return Path(data_root) / "asr" / release.release_id


def installed_windows_release(data_root: Path) -> AsrRelease | None:
    """The Windows recognizer set up on this computer, if any. Setup keeps one: it removes the other when it
    finishes, so the graphics card's is the one whenever both folders are there mid-switch."""
    for target in ("windows-gpu", "windows-cpu"):
        release = choice.active(data_root, "speech", target)
        if release is None:
            continue
        root = release_root(data_root, release)
        python = root / runtime_python_path(release)
        if not root.is_symlink() and (root / "receipt.json").is_file() and python.is_file() and not python.is_symlink():
            return release
    return None


def requirements_digest(requirements: Path) -> str:
    digest = hashlib.sha256()
    with Path(requirements).open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def runtime_python_path(release: AsrRelease | None = None) -> str:
    """Where a release's Python sits inside it, as its receipt records it."""
    return "runtime/Scripts/python.exe" if os.name == "nt" else "runtime/bin/python"


def quick_release_is_ready(data_root: Path, requirements: Path, release_info: AsrRelease = MAC_RELEASE) -> bool:
    """Cheap bootstrap check; the controller performs the full content hash. requirements is the Mac file,
    beside which each release keeps its own."""

    requirements = release_info.requirements_path(requirements)
    release = release_root(data_root, release_info)
    receipt_path = release / "receipt.json"
    if release.is_symlink() or not release.is_dir():
        return False
    if receipt_path.is_symlink() or not receipt_path.is_file():
        return False
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        required = {
            "schema": 3,
            "release_id": release_info.release_id,
            "notice_version": release_info.notice_version,
            "model_id": release_info.model_id,
            "model_revision": release_info.revision,
            "requirements_sha256": requirements_digest(requirements),
            "runtime_python": runtime_python_path(release_info),
            "model_path": "model",
        }
        if not isinstance(receipt, dict) or any(receipt.get(key) != value for key, value in required.items()):
            return False
        if set(receipt) != {*required, "model_manifest_sha256"}:
            return False
        manifest = receipt.get("model_manifest_sha256")
        if not isinstance(manifest, str) or len(manifest) != 64:
            return False
        runtime_root = release / "runtime"
        python = release / runtime_python_path(release_info)
        runtime_bin = python.parent
        model_root = release / "model"
        if not release_info.pinned:
            return False
        if any(path.is_symlink() or not path.is_dir() for path in (runtime_root, runtime_bin, model_root)):
            return False
        if python.is_symlink() or not python.is_file() or not os.access(python, os.X_OK):
            return False
        for filename, size, _digest in release_info.files:
            path = model_root / filename
            info = os.lstat(path)
            if path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_size != size:
                return False
        return True
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False


__all__ = [
    "MAC_RELEASE",
    "WINDOWS_CPU_RELEASE",
    "WINDOWS_GPU_RELEASE",
    "AsrRelease",
    "has_nvidia_gpu",
    "runtime_python_path",
    "this_release",
    "ASR_SOFTWARE_LICENSE",
    "ASR_SOFTWARE_LICENSE_URL",
    "DOWNLOAD_BYTES",
    "INSTALLED_BYTES",
    "LICENSE_NOTICE",
    "MODEL_DOWNLOADS",
    "MODEL_FILES",
    "MODEL_ID",
    "MODEL_LICENSE",
    "MODEL_LICENSE_URL",
    "MODEL_NAME",
    "MODEL_REPOSITORY",
    "MODEL_REVISION",
    "NOTICE_VERSION",
    "PROGRESS_RECORD_PREFIX",
    "RELEASE_ID",
    "SUPERSEDED_RELEASE_IDS",
    "quick_release_is_ready",
    "release_root",
    "requirements_digest",
]
