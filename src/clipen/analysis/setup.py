"""Explicit, atomic installation lifecycle for the optional local ASR runtime."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import signal
import stat
import subprocess
import threading
import time
import venv
from collections import deque
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Callable
from urllib.request import urlopen

from clipen import errorlog
from clipen.asr_release import (
    ASR_SOFTWARE_LICENSE,
    ASR_SOFTWARE_LICENSE_URL,
    DOWNLOAD_BYTES,
    INSTALLED_BYTES,
    LICENSE_NOTICE,
    MODEL_DOWNLOADS,
    MODEL_FILES,
    MODEL_LICENSE,
    MODEL_LICENSE_URL,
    MODEL_NAME,
    MODEL_REPOSITORY,
    MODEL_REVISION,
    NOTICE_VERSION,
    SUPERSEDED_RELEASE_IDS,
    WINDOWS_CPU_RELEASE,
    AsrRelease,
    choose_release,
    device_choice,
    record_gpu_trial,
    runtime_python_path,
    this_release,
)
from clipen.fetch import FetchError, digest_of, fetch, patiently, trouble
from clipen.i18n import tr
from clipen.intact import broken_packages, has_python, required
from clipen.local_models import choice
from clipen.local_models.catalog import releases
from clipen.places import venv_python
from clipen.power import awake

from .transcription import LocalModelSnapshot, LocalSpeechAdapter

# The largest single model file: Qwen3-ASR 1.7B in bfloat16, for Windows, is over 4 GB.
_MAX_DOWNLOAD_BYTES = 8 * 1024**3
_INSTALL_FREE_SPACE_MARGIN = 512 * 1024**2
# pip gives up by itself when nothing arrives; this only ends one that hangs.
_INSTALL_TIMEOUT_SECONDS = 6 * 60 * 60
_MAX_CAPTURE_BYTES = 4 * 1024 * 1024
_PARTIAL_PREFIX = ".partial-"
_RUNTIME_DONE = "runtime.done"
_FETCH_CODES = {
    "offline": "asr_offline",
    "server": "asr_download_failed",
    "invalid": "asr_download_verification_failed",
    "disk": "asr_disk_full",
    "cancelled": "cancelled",
}
_FAILED_MESSAGES = {
    "asr_offline": "網路斷了，還沒準備好。已經下載的都留著，再試一次會從斷掉的地方接著下載。",
    "asr_disk_full": "硬碟空間不夠，還沒準備好。清出一些空間再試一次，已經下載的都留著。",
}
_STAGING_NAME = re.compile(r"\.staging-[0-9a-f]{32}\Z")
_READ_SIZE = 1024 * 1024
# The version Clipen's own runtime uses too; the one Python brings cannot go on with a large package that broke off.
PIP = "pip==26.2.1"


# Windows programs, pip's network and temporary files among them, need these from the person's environment.
_WINDOWS_ESSENTIALS = (
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
    "LOCALAPPDATA",
    "APPDATA",
    "USERPROFILE",
)


def _pip_environment() -> dict[str, str]:
    """pip runs with a minimal environment: none of the person's Python, pip or proxy settings."""
    environment = {"LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PIP_NO_INPUT": "1", "PYTHONNOUSERSITE": "1"}
    if os.name == "nt":
        environment.update({name: os.environ[name] for name in _WINDOWS_ESSENTIALS if name in os.environ})
        environment["PYTHONUTF8"] = "1"
    return environment


class ASRSetupState(str, Enum):
    SETUP_REQUIRED = "setup_required"
    INSTALLING = "installing"
    READY = "ready"
    FAILED = "failed"
    REMOVING = "removing"


@dataclass(frozen=True)
class ASRSetupStatus:
    state: ASRSetupState
    phase: str
    message: str
    error_code: str | None = None
    completed_units: int = 0
    total_units: int = 3
    progress_percent: int = 0
    detail_completed_bytes: int = 0
    detail_total_bytes: int = 0

    def to_public(
        self,
        install_root: Path,
        *,
        model_repository: str = MODEL_REPOSITORY,
        model_revision: str = MODEL_REVISION,
        model_files: tuple[tuple[str, int, str], ...] = MODEL_FILES,
        release: AsrRelease | None = None,
    ) -> dict[str, object]:
        download_bytes = release.download_bytes if release else DOWNLOAD_BYTES
        installed_bytes = release.installed_bytes if release else INSTALLED_BYTES
        return {
            "state": self.state.value,
            "phase": self.phase,
            "message": tr(self.message),
            "error_code": self.error_code,
            "completed_units": self.completed_units,
            "total_units": self.total_units,
            "progress_percent": self.progress_percent,
            "detail_completed_bytes": self.detail_completed_bytes,
            "detail_total_bytes": self.detail_total_bytes,
            "notice": {
                "version": NOTICE_VERSION,
                "download_bytes": download_bytes,
                "installed_bytes": installed_bytes,
                "install_location": str(install_root),
                "model": {
                    "name": release.model_name if release else MODEL_NAME,
                    "source": f"https://huggingface.co/{model_repository}/tree/{model_revision}",
                    "revision": model_revision,
                    "model_bytes": sum(item[1] for item in model_files),
                },
                "license": {
                    "software": release.software_license if release else ASR_SOFTWARE_LICENSE,
                    "software_url": release.software_license_url if release else ASR_SOFTWARE_LICENSE_URL,
                    "model": release.model_license if release else MODEL_LICENSE,
                    "model_url": f"https://huggingface.co/{model_repository}" if release else MODEL_LICENSE_URL,
                    "notice": release.license_notice if release else LICENSE_NOTICE,
                },
                "removable": True,
            },
        }


class ASRSetupError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _GraphicsCardFailed(ASRSetupError):
    """The graphics card could not run the model it was installed for."""


class ASRSetupManager:
    def __init__(
        self,
        data_root: Path,
        requirements: Path,
        *,
        downloader: Callable[[str, Path, int, str, threading.Event], None] | None = None,
        runtime_installer: Callable[[Path, Path, threading.Event], None] | None = None,
        system: str | None = None,
        machine: str | None = None,
        model_repository: str | None = None,
        model_revision: str | None = None,
        model_files: tuple[tuple[str, int, str], ...] | None = None,
        model_downloads: tuple[tuple[str, str, int, str], ...] | None = None,
        release: AsrRelease | None = None,
        trial: Callable[[Path, Path, threading.Event], None] | None = None,
        fallback: AsrRelease | None = None,
        beside: bool = False,
    ) -> None:
        self.data_root = self._secure_directory(Path(data_root))
        self.root = self._secure_directory(self.data_root / "asr")
        self._system = system or platform.system()
        self._machine = machine or platform.machine()
        # What this computer runs: the Mac's MLX release, or on Windows PyTorch on the graphics card or processor.
        # requirements names the Mac file; each release keeps its own beside it.
        self._release_info = (
            release or choose_release(self.data_root, self._system, self._machine) or this_release("Darwin", "arm64")
        )
        self._requirements_anchor = Path(requirements)
        # On the graphics card the model is tried once after the install; if the card fails, "auto" moves to the
        # processor's recognizer (fallback) and installs that instead.
        self._trial = trial or self._run_trial
        # A newer model put beside the one in use to be compared with it: nothing is cleared away for it, and a card
        # that cannot run it leaves the one in use as it is.
        self._beside = beside
        # Why the card failed its trial in this install, when the processor's recognizer was installed instead.
        self.gpu_fallback_reason: str | None = None
        self._fallback = fallback or (
            choice.active(self.data_root, "speech", "windows-cpu") or WINDOWS_CPU_RELEASE
            if self._release_info.backend == "torch" and self._release_info.device == "cuda" and not beside
            else None
        )
        assert self._release_info is not None
        if model_repository is None and model_revision is None and model_files is None:
            model_repository = self._release_info.repository
            model_revision = self._release_info.revision
            model_files = self._release_info.files
            if not self._release_info.pinned:
                # Not pinned yet: nothing can be installed, but the status still reads.
                model_revision = model_revision or "unpinned"
                model_files = model_files or (("unpinned", 1, "0" * 64),)
        model_repository = model_repository or MODEL_REPOSITORY
        model_revision = model_revision or MODEL_REVISION
        model_files = model_files or MODEL_FILES
        self.release = self.root / self._release_info.release_id
        self.requirements = self._release_info.requirements_path(Path(requirements)).resolve(strict=True)
        self._downloader = downloader or self._download
        self._runtime_installer = runtime_installer or self._install_runtime
        if (
            not model_repository
            or not model_revision
            or not model_files
            or any(
                not filename
                or Path(filename).name != filename
                or size < 1
                or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                for filename, size, digest in model_files
            )
        ):
            raise ValueError("ASR model release metadata is invalid")
        self._model_repository = model_repository
        self._model_revision = model_revision
        self._model_files = model_files
        if model_downloads is None:
            if model_repository == MODEL_REPOSITORY and model_revision == MODEL_REVISION and model_files == MODEL_FILES:
                model_downloads = MODEL_DOWNLOADS
            elif self._release_info.pinned and model_files == self._release_info.files:
                model_downloads = self._release_info.downloads
            else:
                model_downloads = tuple(
                    (
                        filename,
                        f"https://huggingface.co/{model_repository}/resolve/{model_revision}/{filename}",
                        size,
                        digest,
                    )
                    for filename, size, digest in model_files
                )
        if (
            len(model_downloads) != len(model_files)
            or len({item[0] for item in model_downloads}) != len(model_downloads)
            or {item[0] for item in model_downloads} != {item[0] for item in model_files}
            or any(
                not url.startswith("https://") or size < 1 or len(digest) != 64
                for _filename, url, size, digest in model_downloads
            )
        ):
            raise ValueError("ASR model download metadata is invalid")
        self._model_downloads = model_downloads
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._diagnostic_lines: tuple[str, ...] = ()
        self._cleanup_staging()
        self._status = self._initial_status()

    def status(self) -> ASRSetupStatus:
        with self._lock:
            return self._status

    def public_status(self) -> dict[str, object]:
        return self.status().to_public(
            self.release,
            model_repository=self._model_repository,
            model_revision=self._model_revision,
            model_files=self._model_files,
            release=self._release_info,
        )

    def diagnostic_lines(self) -> tuple[str, ...]:
        """Return a bounded, local-only diagnostic tail for the setup CLI."""

        with self._lock:
            return self._diagnostic_lines

    def start_install(self, accepted_notice: object) -> ASRSetupStatus:
        if accepted_notice != NOTICE_VERSION:
            raise ASRSetupError("asr_notice_required")
        if (self._system, self._machine) not in {("Darwin", "arm64"), ("Windows", "AMD64")}:
            raise ASRSetupError("asr_platform_unsupported")
        if not self._release_info.pinned:
            raise ASRSetupError("asr_release_unpinned")
        with self._lock:
            if self._status.state is ASRSetupState.READY:
                return self._status
            if self._worker is not None and self._worker.is_alive():
                raise ASRSetupError("asr_setup_busy")
        try:
            # What an unfinished or damaged install already holds is not needed a second time.
            held = sum(
                path.stat().st_size
                for folder in (self.release, self.root / f"{_PARTIAL_PREFIX}{self._release_info.release_id}")
                if folder.is_dir() and not folder.is_symlink()
                for path in folder.rglob("*")
                if path.is_file() and not path.is_symlink()
            )
            needed = max(0, self._release_info.installed_bytes - held) + _INSTALL_FREE_SPACE_MARGIN
            if shutil.disk_usage(self.root).free < needed:
                raise ASRSetupError("asr_disk_space_insufficient")
        except OSError as error:
            raise ASRSetupError("asr_disk_space_unavailable") from error
        with self._lock:
            if self._status.state is ASRSetupState.READY:
                return self._status
            if self._worker is not None and self._worker.is_alive():
                raise ASRSetupError("asr_setup_busy")
            self._cancel = threading.Event()
            self._diagnostic_lines = ()
            self._status = ASRSetupStatus(
                ASRSetupState.INSTALLING,
                "creating_runtime",
                "正在建立隔離的語音辨識環境…",
                progress_percent=1,
            )
            self._worker = threading.Thread(
                target=awake(self._install_worker),
                name="clipen-asr-setup",
                daemon=True,
            )
            self._worker.start()
            return self._status

    def cancel_install(self) -> ASRSetupStatus:
        with self._lock:
            if self._status.state is not ASRSetupState.INSTALLING:
                return self._status
            self._cancel.set()
            return self._status

    def remove(self, before_remove: Callable[[], None] | None = None) -> ASRSetupStatus:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise ASRSetupError("asr_setup_busy")
            self._status = ASRSetupStatus(
                ASRSetupState.REMOVING,
                "removing",
                "正在移除 Clipen 管理的語音辨識環境…",
            )
        try:
            if before_remove is not None:
                before_remove()
            self._remove_release()
            status = ASRSetupStatus(
                ASRSetupState.SETUP_REQUIRED,
                "not_installed",
                "本機語音辨識尚未安裝。",
            )
        except ASRSetupError as error:
            status = ASRSetupStatus(
                ASRSetupState.FAILED,
                "remove_failed",
                "Clipen 無法安全移除語音辨識環境。",
                error.code,
            )
        except Exception:
            status = ASRSetupStatus(
                ASRSetupState.FAILED,
                "remove_failed",
                "Clipen 無法先安全停止素材分析。",
                "asr_pre_remove_failed",
            )
        with self._lock:
            self._status = status
            return status

    def adapter_factory(self) -> Callable[[], LocalSpeechAdapter] | None:
        binding = self.runtime_binding()
        return None if binding is None else binding[0]

    def runtime_binding(
        self,
    ) -> tuple[Callable[[], LocalSpeechAdapter], dict[str, object]] | None:
        if self.status().state is not ASRSetupState.READY:
            return None
        runtime_python, snapshot = self._read_release()
        return (
            lambda **options: LocalSpeechAdapter(
                runtime_python,
                snapshot,
                worker=self._release_info.worker,
                backend=self._release_info.backend,
                device=self._release_info.device,
                **options,
            ),
            {
                "id": snapshot.model_id,
                "revision": snapshot.revision,
                "manifest_sha256": snapshot.manifest_sha256,
            },
        )

    def close(self, timeout: float = 3) -> None:
        self.cancel_install()
        with self._lock:
            worker = self._worker
        if worker is not None:
            worker.join(max(0, timeout))

    def _initial_status(self) -> ASRSetupStatus:
        if not self.release.exists():
            return ASRSetupStatus(
                ASRSetupState.SETUP_REQUIRED,
                "not_installed",
                "本機語音辨識尚未安裝。",
            )
        try:
            self._read_release()
            return ASRSetupStatus(
                ASRSetupState.READY,
                "ready",
                "本機語音辨識可用。",
                completed_units=3,
                progress_percent=100,
            )
        except ASRSetupError as error:
            return ASRSetupStatus(
                ASRSetupState.FAILED,
                "verification_failed",
                "本機語音辨識安裝不完整。",
                error.code,
            )

    def _install_worker(self) -> None:
        status = self._install_once()
        if status is None:
            # The graphics card failed its trial: install the processor's recognizer instead.
            status = self._install_once()
        with self._lock:
            self._status = status

    def _install_once(self) -> ASRSetupStatus | None:
        """Install the chosen release; None when the graphics card failed its trial and the fallback was chosen.

        What an install that did not finish had already put together stays in `partial`, checked again before it is
        used, so the next one only fetches what is still missing."""
        partial = self.root / f"{_PARTIAL_PREFIX}{self._release_info.release_id}"
        status: ASRSetupStatus | None
        try:
            self._take_up(partial)
            runtime = partial / "runtime"
            model = partial / "model"
            model.mkdir(mode=0o700, exist_ok=True)
            if not self._runtime_is_done(partial):
                self._discard(runtime)
                self._runtime_installer(runtime, self.requirements, self._cancel)
                (partial / _RUNTIME_DONE).write_text(self._hash_file(self.requirements), encoding="utf-8")
            self._discard(partial / "pip-cache")
            model_total = sum(item[1] for item in self._model_files)
            model_completed = 0
            self._set_progress(
                "downloading_model",
                "正在下載固定版本的語音辨識模型…",
                1,
                progress_percent=42,
                detail_total_bytes=model_total,
            )
            for filename, url, size, digest in self._model_downloads:
                self._active_model_download = (model_completed, model_total)
                self._active_download_phase = "model"
                if not self._have(model / filename, size, digest):
                    self._discard(model / filename)
                    self._downloader(url, model / filename, size, digest, self._cancel)
                model_completed += size
                self._set_model_download_progress(model_completed, model_total)
            wanted = {item[0] for item in self._model_files}
            for extra in model.iterdir():
                if extra.name not in wanted:
                    self._discard(extra)
            self._set_progress(
                "verifying",
                "正在驗證安裝內容…",
                2,
                progress_percent=97,
            )
            manifest = self._hash_model(model)
            receipt = {
                "schema": 3,
                "release_id": self._release_info.release_id,
                "notice_version": self._release_info.notice_version,
                "model_id": self._release_info.model_id,
                "model_revision": self._model_revision,
                "model_manifest_sha256": manifest,
                "requirements_sha256": self._hash_file(self.requirements),
                "runtime_python": runtime_python_path(self._release_info),
                "model_path": "model",
            }
            self._write_receipt(partial / "receipt.json", receipt)
            # The card is tried before the install is put in place, so a card that fails leaves nothing behind.
            if self._release_info.device == "cuda":
                self._try_graphics_card(partial / runtime_python_path(self._release_info), model)
            (partial / _RUNTIME_DONE).unlink(missing_ok=True)
            os.replace(partial, self.release)
            self._read_release()
            self._remove_superseded_releases()
            status = ASRSetupStatus(
                ASRSetupState.READY,
                "ready",
                "本機語音辨識安裝完成。",
                completed_units=3,
                progress_percent=100,
            )
        except _GraphicsCardFailed as failure:
            try:
                self._remove_tree(partial, missing_ok=True)
                self._move_to_fallback(failure.code)
                status = None
            except ASRSetupError as error:
                status = ASRSetupStatus(ASRSetupState.FAILED, "install_failed", "本機語音辨識安裝失敗。", error.code)
        except ASRSetupError as error:
            status = ASRSetupStatus(
                ASRSetupState.SETUP_REQUIRED if error.code == "cancelled" else ASRSetupState.FAILED,
                "cancelled" if error.code == "cancelled" else "install_failed",
                "安裝已取消。"
                if error.code == "cancelled"
                else _FAILED_MESSAGES.get(error.code, "本機語音辨識安裝失敗。"),
                None if error.code == "cancelled" else error.code,
            )
        except Exception as error:
            errorlog.note("speech setup", error)
            full = isinstance(error, OSError) and error.errno == errno.ENOSPC
            status = ASRSetupStatus(
                ASRSetupState.FAILED,
                "install_failed",
                _FAILED_MESSAGES["asr_disk_full"] if full else "本機語音辨識安裝失敗。",
                "asr_disk_full" if full else "asr_setup_internal_error",
            )
        return status

    def _take_up(self, partial: Path) -> None:
        """Start from what an unfinished install left, or from an installed release that is no longer whole."""
        if self.release.is_symlink() or partial.is_symlink():
            raise ASRSetupError("asr_release_conflict")
        if self.release.is_dir():
            self._remove_tree(partial, missing_ok=True)
            os.replace(self.release, partial)
            runtime = partial / "runtime"
            try:
                receipt = json.loads((partial / "receipt.json").read_text(encoding="utf-8"))
                same = receipt["requirements_sha256"] == self._hash_file(self.requirements)
            except (OSError, ValueError, KeyError, TypeError):
                same = False
            if same and has_python(runtime) and not broken_packages(runtime, required(self.requirements))[1]:
                (partial / _RUNTIME_DONE).write_text(self._hash_file(self.requirements), encoding="utf-8")
        elif self.release.exists():
            raise ASRSetupError("asr_release_conflict")
        partial.mkdir(mode=0o700, exist_ok=True)
        (partial / "receipt.json").unlink(missing_ok=True)

    def _runtime_is_done(self, partial: Path) -> bool:
        try:
            done = (partial / _RUNTIME_DONE).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return False
        return done == self._hash_file(self.requirements) and has_python(partial / "runtime")

    @staticmethod
    def _have(path: Path, size: int, digest: str) -> bool:
        return (
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_size == size
            and digest_of(path) == digest
        )

    @staticmethod
    def _discard(path: Path) -> None:
        """Remove something inside the unfinished install; a link is only unlinked, never followed."""
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)

    def _try_graphics_card(self, runtime_python: Path, model: Path) -> None:
        """Recognise one second on the graphics card. If it cannot, "auto" moves to the processor; a person who
        chose the card hears that it failed."""
        self._set_progress("trying_device", "正在用顯示卡試跑語音辨識…", 2, progress_percent=98)
        with self._lock:
            self._diagnostic_lines = ()
        try:
            self._trial(runtime_python, model, self._cancel)
        except ASRSetupError as error:
            if error.code == "cancelled":
                raise
            # The worker's last error line says why (a missing library, too little memory); keep it to show.
            lines = self.diagnostic_lines()
            reason = next((line for line in reversed(lines) if "Error" in line), lines[-1] if lines else error.code)
            if self._fallback is None or not self._fallback.pinned or device_choice(self.data_root) != "auto":
                raise ASRSetupError("asr_gpu_unusable") from error
            raise _GraphicsCardFailed(reason[:200]) from error

    def _run_trial(self, runtime_python: Path, model: Path, cancel: threading.Event) -> None:
        command = (
            str(runtime_python),
            str(self._release_info.worker),
            "--trial",
            "--backend",
            self._release_info.backend,
            "--device",
            self._release_info.device,
            "--model",
            str(model),
        )
        try:
            self._run(command, cancel)
        except ASRSetupError as error:
            raise ASRSetupError("cancelled" if error.code == "cancelled" else "asr_device_trial_failed") from error

    def _move_to_fallback(self, reason: str) -> None:
        """Remember why the card failed, and set up the processor's recognizer next."""
        record_gpu_trial(self.data_root, reason)
        self.gpu_fallback_reason = reason
        fallback = self._fallback
        assert fallback is not None
        self._release_info = fallback
        self._fallback = None
        self._model_repository = fallback.repository
        self._model_revision = fallback.revision
        self._model_files = fallback.files
        self._model_downloads = fallback.downloads
        self.release = self.root / fallback.release_id
        self.requirements = fallback.requirements_path(self._requirements_anchor).resolve(strict=True)
        with self._lock:
            self._status = ASRSetupStatus(
                ASRSetupState.INSTALLING,
                "creating_runtime",
                "顯示卡無法執行語音辨識，改裝處理器版本…",
                progress_percent=1,
            )

    def _set_progress(
        self,
        phase: str,
        message: str,
        completed: int,
        *,
        progress_percent: int = 0,
        detail_completed_bytes: int = 0,
        detail_total_bytes: int = 0,
    ) -> None:
        if self._cancel.is_set():
            raise ASRSetupError("cancelled")
        with self._lock:
            self._status = ASRSetupStatus(
                ASRSetupState.INSTALLING,
                phase,
                message,
                completed_units=completed,
                progress_percent=max(0, min(100, progress_percent)),
                detail_completed_bytes=max(0, detail_completed_bytes),
                detail_total_bytes=max(0, detail_total_bytes),
            )

    def _install_runtime(self, destination: Path, requirements: Path, cancel: threading.Event) -> None:
        try:
            venv.EnvBuilder(with_pip=True, clear=False, symlinks=False).create(destination)
        except Exception as error:
            raise ASRSetupError("asr_runtime_create_failed") from error
        self._set_progress(
            "installing_dependencies",
            "正在下載並安裝語音辨識套件…",
            0,
            progress_percent=5,
        )
        python = venv_python(destination)
        command = (
            str(python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-input",
            "--only-binary=:all:",
            "--no-deps",
            # mlx-speech 0.5.2 is pure Python and Clipen exercises only its
            # Qwen3-ASR path, which is verified on the project's Python 3.10
            # floor. Upstream metadata currently declares Python 3.13+.
            "--ignore-requires-python",
            f"--progress-bar={'raw' if self._supports_raw_progress(python) else 'off'}",
            *self._pip_downloads(destination),
            "-r",
            str(requirements),
        )
        package_names = self._requirement_names(requirements)
        seen_packages: set[str] = set()

        def report(line: str) -> None:
            collected = re.match(r"Collecting\s+([A-Za-z0-9_.-]+)", line)
            if collected:
                seen_packages.add(re.sub(r"[-_.]+", "-", collected.group(1)).lower())
                self._set_dependency_progress(len(seen_packages) - 1, len(package_names))
                return
            raw = re.fullmatch(r"Progress\s+(\d+)\s+of\s+(\d+)", line)
            if raw:
                self._set_dependency_progress(
                    max(0, len(seen_packages) - 1),
                    len(package_names),
                    int(raw.group(1)),
                    int(raw.group(2)),
                )
                return
            if line.startswith("Installing collected packages:"):
                self._set_progress(
                    "installing_dependencies",
                    "正在安裝已下載的語音辨識套件…",
                    0,
                    progress_percent=39,
                )

        self._run_pip((str(python), "-m", "pip", "install", *self._pip_downloads(destination)[:2], PIP), cancel)
        self._run_pip(command, cancel, report)
        self._set_progress(
            "installing_dependencies",
            "語音辨識套件安裝完成。",
            1,
            progress_percent=40,
        )

    @staticmethod
    def _pip_downloads(destination: Path) -> tuple[str, ...]:
        """Packages that arrived are kept beside the runtime until all of them are in, for a try that has to start
        again; a large one that breaks off is gone on with."""
        return ("--cache-dir", str(destination.parent / "pip-cache"), "--resume-retries", "20")

    def _run_pip(
        self, command: tuple[str, ...], cancel: threading.Event, output_handler: Callable[[str], None] | None = None
    ) -> None:
        def work() -> None:
            try:
                self._run(command, cancel, output_handler)
            except ASRSetupError as error:
                reason = trouble("\n".join(self.diagnostic_lines()))
                if error.code == "asr_runtime_install_failed" and reason is not None:
                    raise FetchError(reason) from error
                raise

        try:
            patiently(work, cancelled=cancel.is_set, waiting=self._set_waiting)
        except FetchError as error:
            raise ASRSetupError(_FETCH_CODES[error.kind]) from error

    @staticmethod
    def _supports_raw_progress(python: Path) -> bool:
        probe = python.parent.parent / ".pip-progress-probe.txt"
        try:
            probe.write_text("", encoding="utf-8")
            probe.chmod(0o600)
            completed = subprocess.run(
                (
                    str(python),
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--no-input",
                    "--no-index",
                    "--progress-bar=raw",
                    "-r",
                    str(probe),
                ),
                cwd="/",
                env=_pip_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=15,
            )
            return completed.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
        finally:
            probe.unlink(missing_ok=True)

    @staticmethod
    def _requirement_names(requirements: Path) -> set[str]:
        names: set[str] = set()
        for raw_line in requirements.read_text(encoding="utf-8").splitlines():
            line = raw_line.partition("#")[0].strip()
            if not line or line.startswith("-"):
                continue
            name = re.split(r"[<>=!~\[\s]", line, maxsplit=1)[0]
            if name:
                names.add(re.sub(r"[-_.]+", "-", name).lower())
        return names

    def _set_dependency_progress(
        self,
        completed_packages: int,
        total_packages: int,
        detail_completed: int = 0,
        detail_total: int = 0,
    ) -> None:
        total = max(1, total_packages)
        package_fraction = min(total, max(0, completed_packages)) / total
        if detail_total > 0:
            package_fraction += min(detail_completed, detail_total) / detail_total / total
        percent = 5 + int(package_fraction * 34)
        with self._lock:
            previous = self._status.progress_percent
        self._set_progress(
            "installing_dependencies",
            f"正在下載並安裝語音辨識套件（{min(total, completed_packages + 1)}/{total}）…",
            0,
            progress_percent=max(previous, percent),
            detail_completed_bytes=detail_completed,
            detail_total_bytes=detail_total,
        )

    def _set_model_download_progress(self, completed: int, total: int) -> None:
        percent = 42 + int(min(completed, total) / max(1, total) * 53)
        self._set_progress(
            "downloading_model",
            "正在下載固定版本的語音辨識模型…",
            1,
            progress_percent=percent,
            detail_completed_bytes=completed,
            detail_total_bytes=total,
        )

    def _download(
        self,
        url: str,
        destination: Path,
        expected_size: int,
        expected_sha256: str,
        cancel: threading.Event,
    ) -> None:
        def progress(done: int) -> None:
            base, model_total = getattr(self, "_active_model_download", (0, expected_size))
            if getattr(self, "_active_download_phase", "model") == "runtime":
                self._set_progress(
                    "downloading_runtime",
                    "正在下載固定版本的語音辨識程式…",
                    1,
                    progress_percent=40 + int(min(base + done, model_total) / max(1, model_total) * 2),
                    detail_completed_bytes=base + done,
                    detail_total_bytes=model_total,
                )
            else:
                self._set_model_download_progress(base + done, model_total)

        if expected_size > _MAX_DOWNLOAD_BYTES:
            raise ASRSetupError("asr_download_too_large")
        try:
            fetch(
                url,
                destination,
                expected_size,
                expected_sha256,
                cancelled=cancel.is_set,
                progress=progress,
                waiting=self._set_waiting,
                open_url=urlopen,
            )
        except FetchError as error:
            raise ASRSetupError(_FETCH_CODES[error.kind]) from error
        os.chmod(destination, 0o600)

    def _set_waiting(self, waits: bool) -> None:
        """The internet is gone for now: say so, keeping how far the install is."""
        if waits:
            with self._lock:
                self._status = replace(self._status, phase="waiting", message="網路斷了，接上就會自動繼續…")

    def _run(
        self,
        command: tuple[str, ...],
        cancel: threading.Event,
        output_handler: Callable[[str], None] | None = None,
    ) -> None:
        deadline = time.monotonic() + _INSTALL_TIMEOUT_SECONDS
        captured_bytes = 0
        capture_exceeded = threading.Event()
        output_tail: deque[str] = deque(maxlen=20)
        reader_errors: list[BaseException] = []
        try:
            process = subprocess.Popen(
                command,
                cwd="/",
                env=_pip_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                start_new_session=os.name == "posix",
            )
        except OSError as error:
            raise ASRSetupError("asr_runtime_install_failed") from error

        def consume_output() -> None:
            nonlocal captured_bytes
            try:
                assert process.stdout is not None
                for line in process.stdout:
                    captured_bytes += len(line.encode("utf-8"))
                    if captured_bytes > _MAX_CAPTURE_BYTES:
                        capture_exceeded.set()
                        return
                    stripped = line.strip()
                    if stripped:
                        output_tail.append(stripped[:1000])
                    if output_handler is not None:
                        try:
                            output_handler(stripped)
                        except ASRSetupError:
                            if not cancel.is_set():
                                raise
            except BaseException as error:
                reader_errors.append(error)

        reader = threading.Thread(
            target=consume_output,
            name="clipen-pip-output",
            daemon=True,
        )
        reader.start()
        while process.poll() is None:
            if cancel.is_set():
                self._terminate(process)
                reader.join(timeout=2)
                raise ASRSetupError("cancelled")
            if time.monotonic() >= deadline:
                self._terminate(process)
                reader.join(timeout=2)
                raise ASRSetupError("asr_runtime_install_timeout")
            if capture_exceeded.is_set():
                self._terminate(process)
                reader.join(timeout=2)
                raise ASRSetupError("asr_runtime_install_output_too_large")
            if reader_errors:
                self._terminate(process)
                reader.join(timeout=2)
                raise ASRSetupError("asr_runtime_install_failed") from reader_errors[0]
            time.sleep(0.1)
        reader.join(timeout=2)
        if process.returncode != 0:
            with self._lock:
                self._diagnostic_lines = tuple(output_tail)
            raise ASRSetupError("asr_runtime_install_failed")

    def _read_release(
        self,
    ) -> tuple[Path, LocalModelSnapshot]:
        if self.release.is_symlink() or not self.release.is_dir():
            raise ASRSetupError("asr_release_invalid")
        receipt_path = self.release / "receipt.json"
        if receipt_path.is_symlink() or not receipt_path.is_file():
            raise ASRSetupError("asr_receipt_invalid")
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ASRSetupError("asr_receipt_invalid") from error
        required = {
            "schema": 3,
            "release_id": self._release_info.release_id,
            "notice_version": self._release_info.notice_version,
            "model_id": self._release_info.model_id,
            "model_revision": self._model_revision,
            "runtime_python": runtime_python_path(self._release_info),
            "model_path": "model",
            "requirements_sha256": self._hash_file(self.requirements),
        }
        if not isinstance(receipt, dict) or any(receipt.get(k) != v for k, v in required.items()):
            raise ASRSetupError("asr_receipt_invalid")
        manifest = receipt.get("model_manifest_sha256")
        if not isinstance(manifest, str) or len(manifest) != 64:
            raise ASRSetupError("asr_receipt_invalid")
        runtime_root = self.release / "runtime"
        runtime_python = self.release / runtime_python_path(self._release_info)
        runtime_bin = runtime_python.parent
        model = self.release / "model"
        if (
            runtime_root.is_symlink()
            or not runtime_root.is_dir()
            or runtime_bin.is_symlink()
            or not runtime_bin.is_dir()
            or runtime_python.is_symlink()
            or not runtime_python.is_file()
            or not os.access(runtime_python, os.X_OK)
        ):
            raise ASRSetupError("asr_runtime_invalid")
        observed = self._validate_installed_model(model)
        if observed != manifest:
            raise ASRSetupError("asr_model_invalid")
        return (
            runtime_python,
            LocalModelSnapshot(
                self._release_info.model_id,
                self._model_revision,
                model,
                manifest,
                tuple((filename, size) for filename, size, _ in self._model_files),
            ),
        )

    def _validate_installed_model(self, model: Path) -> str:
        """Validate an installed, previously hashed release without rereading GBs."""

        if model.is_symlink() or not model.is_dir():
            raise ASRSetupError("asr_model_invalid")
        expected_names = {filename for filename, _, _ in self._model_files}
        observed_names: set[str] = set()
        for candidate in model.rglob("*"):
            if candidate.is_symlink():
                raise ASRSetupError("asr_model_invalid")
            if candidate.is_dir():
                continue
            relative = candidate.relative_to(model).as_posix()
            if relative not in expected_names:
                raise ASRSetupError("asr_model_invalid")
            observed_names.add(relative)
        if observed_names != expected_names:
            raise ASRSetupError("asr_model_invalid")
        digest = hashlib.sha256()
        for filename, expected_size, expected_hash in self._model_files:
            path = model / filename
            info = os.lstat(path)
            if (
                path.is_symlink()
                or not stat.S_ISREG(info.st_mode)
                or info.st_size != expected_size
            ):
                raise ASRSetupError("asr_model_invalid")
            digest.update(filename.encode())
            digest.update(b"\0")
            digest.update(str(expected_size).encode())
            digest.update(b"\0")
            digest.update(bytes.fromhex(expected_hash))
        return digest.hexdigest()

    def _hash_model(self, model: Path) -> str:
        if model.is_symlink() or not model.is_dir():
            raise ASRSetupError("asr_model_invalid")
        digest = hashlib.sha256()
        for filename, expected_size, expected_hash in self._model_files:
            path = model / filename
            if path.is_symlink() or not path.is_file():
                raise ASRSetupError("asr_model_invalid")
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size != expected_size:
                raise ASRSetupError("asr_model_invalid")
            file_digest = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(_READ_SIZE):
                    file_digest.update(block)
            file_hash = file_digest.hexdigest()
            if file_hash != expected_hash:
                raise ASRSetupError("asr_model_invalid")
            digest.update(filename.encode())
            digest.update(b"\0")
            digest.update(str(expected_size).encode())
            digest.update(b"\0")
            digest.update(bytes.fromhex(file_hash))
        return digest.hexdigest()

    @staticmethod
    def _hash_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while block := source.read(_READ_SIZE):
                digest.update(block)
        return digest.hexdigest()

    @staticmethod
    def _write_receipt(path: Path, value: dict[str, object]) -> None:
        with path.open("x", encoding="utf-8") as output:
            json.dump(value, output, sort_keys=True, separators=(",", ":"))
            output.flush()
            os.fsync(output.fileno())
        os.chmod(path, 0o600)

    def reseat_runtime(self) -> bool:
        """Rebuild a ready release's runtime on the Python running now when it was built on another one
        (an older Clipen used the person's own Python). The downloaded model stays where it is."""
        from clipen.own_python import built_here

        self._read_release()
        runtime = self.release / "runtime"
        if built_here(runtime):
            return False
        staging = self.root / f".staging-{secrets.token_hex(16)}"
        retired = self.root / f".staging-{secrets.token_hex(16)}"
        try:
            staging.mkdir(mode=0o700)
            self._runtime_installer(staging / "runtime", self.requirements, self._cancel)
            os.replace(runtime, retired)
            os.replace(staging / "runtime", runtime)
            self._read_release()
        finally:
            self._remove_tree(staging, missing_ok=True)
            self._remove_tree(retired, missing_ok=True)
        with self._lock:
            self._status = self._initial_status()
        return True

    def _remove_release(self) -> None:
        self._remove_tree(self.release, missing_ok=True)
        self._remove_tree(self.root / f"{_PARTIAL_PREFIX}{self._release_info.release_id}", missing_ok=True)

    def _remove_superseded_releases(self) -> None:
        if self._beside:
            return
        # On Windows the card's and the processor's recognizers replace each other when the choice changes. Another
        # version of the same kind is not touched here: local_models.choice keeps it to go back to, then clears it.
        other = {"windows-gpu": "windows-cpu", "windows-cpu": "windows-gpu"}.get(self._release_info.target)
        alternates = tuple(release.release_id for release in releases("speech", other)) if other else ()
        for release_id in SUPERSEDED_RELEASE_IDS + alternates:
            candidate = self.root / release_id
            if candidate == self.release:
                continue
            try:
                self._remove_tree(candidate, missing_ok=True)
                self._remove_tree(self.root / f"{_PARTIAL_PREFIX}{release_id}", missing_ok=True)
            except ASRSetupError as error:
                with self._lock:
                    self._diagnostic_lines = (f"superseded ASR cleanup failed: {release_id}: {error.code}",)

    def _cleanup_staging(self) -> None:
        for candidate in self.root.iterdir():
            if not _STAGING_NAME.fullmatch(candidate.name):
                continue
            if candidate.is_symlink() or not candidate.is_dir():
                continue
            self._remove_tree(candidate, missing_ok=True)

    def _remove_tree(self, path: Path, *, missing_ok: bool) -> None:
        if not path.exists() and not path.is_symlink():
            if missing_ok:
                return
            raise ASRSetupError("asr_release_missing")
        if path.is_symlink() or path.parent.resolve(strict=True) != self.root:
            raise ASRSetupError("asr_release_unsafe")
        try:
            shutil.rmtree(path)
        except OSError as error:
            raise ASRSetupError("asr_remove_failed") from error

    @staticmethod
    def _secure_directory(path: Path) -> Path:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink() or not path.is_dir():
            raise ASRSetupError("asr_storage_unsafe")
        os.chmod(path, 0o700)
        return path.resolve(strict=True)

    @staticmethod
    def _terminate(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            except PermissionError:
                # macOS refuses to signal a group whose members have all exited; end the leader itself.
                process.terminate()
        else:
            process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


__all__ = [
    "ASRSetupError",
    "ASRSetupManager",
    "ASRSetupState",
    "ASRSetupStatus",
]
