"""Standard-library-only release contract shared by bootstrap and analysis."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

NOTICE_VERSION = "asr-qwen3-1.7b-confidence-v1"
RELEASE_ID = "qwen3-asr-1.7b-confidence-v1"
SUPERSEDED_RELEASE_IDS = (
    "mlx-whisper-small-v1",
    "mlx-whisper-large-v3-turbo-v1",
    "funasr-nano-consensus-v1",
)
MODEL_ID = "qwen3-asr-1.7b-int8"
MODEL_NAME = "Qwen3-ASR 1.7B（Int8）"
MODEL_REVISION = "a27b3ef0cd9c8115e13baa55b1be8992b3589756"
MODEL_REPOSITORY = "appautomaton/qwen3-asr-1.7b-int8-mlx"
MODEL_FILES = (
    ("chat_template.json", 1_161, "75a8cfca24f00de72d796fbfed6858fc9614ef3dabd8696684cc3bc03a9c58ff"),
    ("config.json", 5_849, "5e35ceadb80a954a4790152ab45a91366d2a5c84ae6e42a3d3efb810df3b3374"),
    ("generation_config.json", 142, "1da527824d81e07118facff437e03f2e24a23311e3bdeb2368973fe77e5f275c"),
    ("merges.txt", 1_671_853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
    ("model.safetensors", 2_506_670_749, "8a9aca31c5715d080f7d891dbac08146aeddf8c34cd53e46cf24d665dcd33786"),
    ("preprocessor_config.json", 330, "45e120a4eda2c20c5d7f2ea9354e63536bf35e27aa573fb7cdf78017b378770d"),
    ("tokenizer_config.json", 12_487, "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c"),
    ("vocab.json", 2_776_833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
)
MODEL_DOWNLOADS = tuple(
    (
        filename,
        f"https://huggingface.co/{MODEL_REPOSITORY}/resolve/{MODEL_REVISION}/{filename}",
        size,
        digest,
    )
    for filename, size, digest in MODEL_FILES
)
DOWNLOAD_BYTES = sum(item[1] for item in MODEL_FILES) + 260_000_000
INSTALLED_BYTES = sum(item[1] for item in MODEL_FILES) + 420_000_000
ASR_SOFTWARE_LICENSE = "MIT"
ASR_SOFTWARE_LICENSE_URL = "https://github.com/appautomaton/mlx-speech/blob/main/LICENSE"
MODEL_LICENSE = "Apache-2.0"
MODEL_LICENSE_URL = f"https://huggingface.co/{MODEL_REPOSITORY}"
LICENSE_NOTICE = (
    "Qwen3-ASR 模型採 Apache-2.0，MLX Speech 執行程式採 MIT；Clipen 只下載固定版本，不會把模型檔收進 Repo。"
)
PROGRESS_RECORD_PREFIX = "CLIPEN_PROGRESS\t"


@dataclass(frozen=True)
class AsrRelease:
    """One way of running Qwen3-ASR: its model, the packages that run it, and where."""

    release_id: str
    model_id: str
    model_name: str
    repository: str
    revision: str
    files: tuple[tuple[str, int, str], ...]
    # The requirements file beside requirements/asr-runtime.txt that this release installs.
    requirements: str
    # "mlx" runs on Apple silicon; "torch" runs PyTorch on an NVIDIA graphics card ("cuda") or the processor ("cpu").
    backend: str
    device: str
    software_license: str
    software_license_url: str
    license_notice: str
    # Downloaded and installed sizes beyond the model files: the runtime's packages.
    runtime_download_bytes: int
    runtime_installed_bytes: int

    @property
    def downloads(self) -> tuple[tuple[str, str, int, str], ...]:
        return tuple(
            (name, f"https://huggingface.co/{self.repository}/resolve/{self.revision}/{name}", size, digest)
            for name, size, digest in self.files
        )

    @property
    def download_bytes(self) -> int:
        return sum(item[1] for item in self.files) + self.runtime_download_bytes

    @property
    def installed_bytes(self) -> int:
        return sum(item[1] for item in self.files) + self.runtime_installed_bytes

    @property
    def pinned(self) -> bool:
        """Whether its model files are pinned by size and SHA-256; an unpinned release is never installed."""
        return bool(self.revision) and bool(self.files)

    def requirements_path(self, anchor: Path) -> Path:
        """This release's requirements, found beside the Mac one that callers pass around (which is the Mac's own)."""
        return Path(anchor) if self.backend == "mlx" else Path(anchor).with_name(self.requirements)


MAC_RELEASE = AsrRelease(
    release_id=RELEASE_ID,
    model_id=MODEL_ID,
    model_name=MODEL_NAME,
    repository=MODEL_REPOSITORY,
    revision=MODEL_REVISION,
    files=MODEL_FILES,
    requirements="asr-runtime.txt",
    backend="mlx",
    device="metal",
    software_license=ASR_SOFTWARE_LICENSE,
    software_license_url=ASR_SOFTWARE_LICENSE_URL,
    license_notice=LICENSE_NOTICE,
    runtime_download_bytes=260_000_000,
    runtime_installed_bytes=420_000_000,
)


def _windows_files(name: str) -> tuple[str, tuple[tuple[str, int, str], ...]]:
    """The pinned revision and files of a Windows model, from asr_windows_models.json (see scripts/pin_asr_model.py)."""
    try:
        pinned = json.loads(Path(__file__).with_name("asr_windows_models.json").read_text(encoding="utf-8"))[name]
        files = tuple((str(f), int(size), str(digest)) for f, size, digest in pinned["files"])
        return str(pinned["revision"]), files
    except (OSError, KeyError, TypeError, ValueError):
        return "", ()


_TORCH_LICENSE = "BSD-3-Clause"
_TORCH_LICENSE_URL = "https://github.com/pytorch/pytorch/blob/main/LICENSE"
_TORCH_NOTICE = "Qwen3-ASR 模型採 Apache-2.0，PyTorch 採 BSD-3-Clause，Transformers 與 qwen-asr 採 Apache-2.0；Clipen 只下載固定版本。"
# With an NVIDIA graphics card the larger model runs about nine times faster than real time; on the processor
# alone it is slower than real time, so the smaller one is used there, in full precision (measured on Windows 11).
WINDOWS_GPU_RELEASE = AsrRelease(
    "qwen3-asr-1.7b-torch-cuda-v1",
    "qwen3-asr-1.7b",
    "Qwen3-ASR 1.7B",
    "Qwen/Qwen3-ASR-1.7B",
    *_windows_files("Qwen/Qwen3-ASR-1.7B"),
    requirements="asr-runtime-windows-cuda.txt",
    backend="torch",
    device="cuda",
    software_license=_TORCH_LICENSE,
    software_license_url=_TORCH_LICENSE_URL,
    license_notice=_TORCH_NOTICE,
    # PyTorch and the CUDA libraries it loads: 7.87 GiB installed with the 1.7B model on Windows 11.
    runtime_download_bytes=3_200_000_000,
    runtime_installed_bytes=4_000_000_000,
)
WINDOWS_CPU_RELEASE = AsrRelease(
    "qwen3-asr-0.6b-torch-cpu-v1",
    "qwen3-asr-0.6b",
    "Qwen3-ASR 0.6B",
    "Qwen/Qwen3-ASR-0.6B",
    *_windows_files("Qwen/Qwen3-ASR-0.6B"),
    requirements="asr-runtime-windows-cpu.txt",
    backend="torch",
    device="cpu",
    software_license=_TORCH_LICENSE,
    software_license_url=_TORCH_LICENSE_URL,
    license_notice=_TORCH_NOTICE,
    runtime_download_bytes=300_000_000,
    runtime_installed_bytes=1_000_000_000,
)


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
    """The recognizer this computer sets up. On Windows: the person's choice; otherwise the graphics card if it
    passes its check and has not failed a trial here, else the processor."""
    import platform

    system = system or platform.system()
    machine = machine or platform.machine()
    if (system, machine) != ("Windows", "AMD64"):
        return this_release(system, machine)
    choice = device_choice(data_root)
    if choice == "gpu":
        return WINDOWS_GPU_RELEASE
    if choice == "cpu" or gpu_trial_failed(data_root) is not None:
        return WINDOWS_CPU_RELEASE
    return WINDOWS_GPU_RELEASE if (gpu or check_nvidia_gpu()).usable else WINDOWS_CPU_RELEASE


def release_root(data_root: Path, release: AsrRelease = MAC_RELEASE) -> Path:
    return Path(data_root) / "asr" / release.release_id


def installed_windows_release(data_root: Path) -> AsrRelease | None:
    """The Windows recognizer set up on this computer, if any. Setup keeps one: it removes the other when it
    finishes, so the graphics card's is the one whenever both folders are there mid-switch."""
    for release in (WINDOWS_GPU_RELEASE, WINDOWS_CPU_RELEASE):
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
            "notice_version": NOTICE_VERSION,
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
