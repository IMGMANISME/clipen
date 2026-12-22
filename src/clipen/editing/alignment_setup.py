"""Cancellable installation of the fixed local alignment runtime, without source uploads."""

import hashlib
import json
import os
import platform
import shutil
import sys
import time
import urllib.request
import uuid
import venv
from pathlib import Path

from clipen.projects import ProjectError

from .alignment import FILES, MODEL, REVISION, WINDOWS_FILES, WINDOWS_MODEL, WINDOWS_REVISION

HASHES = {
    "chat_template.json": "75a8cfca24f00de72d796fbfed6858fc9614ef3dabd8696684cc3bc03a9c58ff",
    "config.json": "8dc126e1a4ac001acb02f3a9ca6277c8a20a25485fde293bc99eeab3aedc604d",
    "generation_config.json": "948d089b23bca1d214e768d59c4438365665f52ec6d33678f4062206b3fbbb8c",
    "merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
    "model.safetensors": "be19ef8ac4326d032e7673342930b14c2df30bd68c1632493b0f563e30829f91",
    "model.safetensors.index.json": "766eb50873855eeb4d95ab92def358cfd173bfc8c7aabd8635ababa1edf6db79",
    "preprocessor_config.json": "45e120a4eda2c20c5d7f2ea9354e63536bf35e27aa573fb7cdf78017b378770d",
    "tokenizer_config.json": "3ab80063f8511deb9566e6ad438d17b7a6277fcffd52d92854112f19d36bd81c",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
}
RECEIPT = {"model": MODEL, "revision": REVISION, "runtime": "mlx-audio-0.6.0"}
# On Windows the aligner runs in the speech recognizer's own PyTorch runtime; only its model is added.
WINDOWS_RECEIPT = {"model": WINDOWS_MODEL, "revision": WINDOWS_REVISION, "runtime": "speech-recognizer-torch"}
WINDOWS = os.name == "nt"
# Japanese text is split into words by nagisa before it is aligned; the speech runtime does not carry it, so
# it is installed beside the aligner, apart from the runtime, and put on the path only for Japanese.
JAPANESE_PACKAGES = ("nagisa==0.2.11", "DyNet38==2.2", "six==1.17.0")
JAPANESE_RECEIPT = {"packages": list(JAPANESE_PACKAGES)}


def root_for(data_root):
    if WINDOWS:
        return Path(data_root) / "alignment" / "qwen3-forcedaligner-0.6b-torch-v1"
    return Path(data_root) / "alignment" / "qwen3-0.6b-8bit-v1"


def alignment_supported():
    """Whether this computer can align words at all: an Apple-silicon Mac, or Windows once the aligner is pinned."""
    if WINDOWS:
        return bool(WINDOWS_FILES)
    return sys.platform == "darwin" and platform.machine() == "arm64"


def alignment_binding(data_root):
    """What runs the aligner here: a Python, the model folder, and the device it runs on; None when not set up."""
    if WINDOWS:
        return _windows_binding(data_root)
    binding = verified_runtime(root_for(data_root))
    return (*binding, "metal") if binding else None


def _model_intact(model, files):
    """Every pinned file is there, of its size and SHA-256."""
    for name, size, digest in files:
        path = model / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            return False
        value = hashlib.sha256()
        with path.open("rb") as source:
            while block := source.read(1024 * 1024):
                value.update(block)
        if value.hexdigest() != digest:
            return False
    return True


def _windows_binding(data_root):
    from clipen.asr_release import installed_windows_release, release_root, runtime_python_path

    release = installed_windows_release(Path(data_root))
    root = root_for(data_root)
    receipt = root / "ready.json"
    model = root / "model"
    if (
        release is None
        or not WINDOWS_FILES
        or any(p.is_symlink() for p in (root.parent, root, model, receipt))
        or not receipt.is_file()
        or receipt.stat().st_size > 4096
    ):
        return None
    try:
        if json.loads(receipt.read_text(encoding="utf-8")) != WINDOWS_RECEIPT or not _model_intact(
            model, WINDOWS_FILES
        ):
            return None
    except (OSError, ValueError):
        return None
    python = release_root(Path(data_root), release) / runtime_python_path(release)
    return python, model, release.device


def japanese_root(data_root):
    return Path(data_root) / "alignment" / "japanese-words-v1"


def japanese_words(data_root):
    """The folder holding nagisa for the Windows aligner, once installed; None otherwise."""
    root = japanese_root(data_root)
    receipt = root / "ready.json"
    packages = root / "packages"
    if any(p.is_symlink() for p in (root, receipt, packages)) or not receipt.is_file() or receipt.stat().st_size > 4096:
        return None
    try:
        if json.loads(receipt.read_text(encoding="utf-8")) != JAPANESE_RECEIPT:
            return None
    except (OSError, ValueError):
        return None
    return packages if (packages / "nagisa").is_dir() else None


def _install_japanese(data_root, python, cancel):
    """nagisa and what it needs, built packages only, into their own folder with the speech runtime's pip."""
    from clipen.finishing.audio import run_process

    from .production_media import atomic_json

    if japanese_words(data_root) is not None:
        return
    root = japanese_root(data_root)
    if root.is_symlink():
        raise ProjectError("storage_unsafe", "模型安裝路徑不安全。", status_code=409)
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = root.parent / (".setup-ja-" + uuid.uuid4().hex)
    staging.mkdir(mode=0o700)
    try:
        run_process(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-input",
                "--no-cache-dir",
                "--only-binary=:all:",
                "--no-deps",
                "--target",
                str(staging / "packages"),
                *JAPANESE_PACKAGES,
            ],
            cancel,
            timeout=600,
        )
        atomic_json(staging / "ready.json", JAPANESE_RECEIPT)
        if root.exists():
            # An earlier, unfinished or outdated copy: replaced as a whole.
            shutil.rmtree(root)
        os.rename(staging, root)
        staging = None
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def verified_runtime(root):
    """The runtime's Python and the model, when both are intact and the runtime is on Clipen's own Python."""
    from clipen.own_python import built_here

    binding = _verified(root)
    return binding if binding and built_here(Path(root) / "runtime") else None


def _build_runtime(destination, cancel):
    from clipen.finishing.audio import run_process

    venv.EnvBuilder(with_pip=True).create(destination)
    run_process(
        [
            str(destination / "bin/python"),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "mlx-audio==0.6.0",
        ],
        cancel,
        timeout=900,
    )


def _verified(root):
    root = Path(root)
    receipt = root / "ready.json"
    model = root / "model"
    python = root / "runtime/bin/python"
    if (
        any(p.is_symlink() for p in (root.parent, root, model, root / "runtime", root / "runtime/bin", receipt))
        or not receipt.is_file()
        or receipt.stat().st_size > 4096
        or not python.is_file()
    ):
        return None
    try:
        if json.loads(receipt.read_text()) != RECEIPT:
            return None
        if not _model_intact(model, [(name, size, HASHES[name]) for name, size in FILES.items()]):
            return None
        return python, model
    except (OSError, ValueError):
        return None


def _download(model, repository, revision, files, cancel, deadline, progress):
    """Fetch each pinned file into model, checked against its size and SHA-256 as it arrives."""
    total = sum(size for _, size, _ in files)
    completed = 0
    for name, size, digest in files:
        path = model / name
        request = urllib.request.Request(
            f"https://huggingface.co/{repository}/resolve/{revision}/{name}",
            headers={"User-Agent": "Clipen-local-alignment/1"},
        )
        value = hashlib.sha256()
        count = 0
        with urllib.request.urlopen(request, timeout=30) as response, path.open("xb") as output:
            while block := response.read(1024 * 1024):
                if cancel.is_set():
                    raise ProjectError("user_cancelled", "已取消模型下載。", status_code=409)
                if time.monotonic() > deadline:
                    raise ProjectError("alignment_setup_timeout", "模型下載逾時。", status_code=409)
                count += len(block)
                if count > size:
                    raise ValueError("alignment download exceeds pinned size")
                output.write(block)
                value.update(block)
                progress({"phase": "model", "completed_bytes": completed + count, "total_bytes": total})
        if count != size or value.hexdigest() != digest:
            raise ProjectError("alignment_download_invalid", "模型下載未通過固定版本校驗。", status_code=409)
        completed += size


def _install_windows(data_root, cancel, progress):
    """Windows: add the pinned aligner model beside the speech recognizer, whose runtime runs it."""
    from clipen import file_lock

    from .production_media import atomic_json

    if not WINDOWS_FILES:
        raise ProjectError(
            "alignment_unpinned", "這個版本的 Windows 字詞對齊模型還沒有鎖定版本，暫時無法安裝。", status_code=409
        )
    from clipen.asr_release import installed_windows_release

    if installed_windows_release(Path(data_root)) is None:
        raise ProjectError(
            "alignment_needs_speech", "請先完成本機語音辨識設定；字詞對齊會用同一套程式。", status_code=409
        )
    root = root_for(data_root)
    if root.parent.is_symlink() or root.is_symlink():
        raise ProjectError("storage_unsafe", "模型安裝路徑不安全。", status_code=409)
    root.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    fd = os.open(root.parent / "setup.lock", os.O_CREAT | os.O_RDWR, 0o600)
    staging = None
    try:
        deadline = time.monotonic() + 1800
        while not file_lock.lock(fd, blocking=False):
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消模型準備。", status_code=409)
            if time.monotonic() > deadline:
                raise ProjectError("alignment_setup_timeout", "模型準備逾時。", status_code=409)
            cancel.wait(0.2)
        if binding := _windows_binding(data_root):
            # The aligner is ready; Japanese word splitting, added later, may still be missing.
            _install_japanese(data_root, binding[0], cancel)
            return {"ready": True, "model": WINDOWS_MODEL, "revision": WINDOWS_REVISION, "reused": True}
        if root.exists():
            raise ProjectError(
                "alignment_install_invalid", "現有對齊環境未通過驗證，請修復該本機環境。", status_code=409
            )
        needed = sum(size for _, size, _ in WINDOWS_FILES)
        if shutil.disk_usage(root.parent).free < needed + 512 * 1024**2:
            raise ProjectError("alignment_disk_space", "準備對齊模型需要額外約 2.3 GB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        _download(staging / "model", WINDOWS_MODEL, WINDOWS_REVISION, WINDOWS_FILES, cancel, deadline, progress)
        atomic_json(staging / "ready.json", WINDOWS_RECEIPT)
        os.rename(staging, root)
        staging = None
        binding = _windows_binding(data_root)
        if binding:
            _install_japanese(data_root, binding[0], cancel)
        return {"ready": True, "model": WINDOWS_MODEL, "revision": WINDOWS_REVISION, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        try:
            file_lock.unlock(fd)
        except OSError:
            pass
        os.close(fd)


def install_runtime(data_root, cancel, progress=lambda _: None):
    if data_root is not None and WINDOWS:
        return _install_windows(data_root, cancel, progress)
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ProjectError("alignment_platform_unsupported", "本機對齊目前支援 Apple Silicon Mac。", status_code=409)
    if data_root is None:
        raise ProjectError("alignment_unavailable", "本機對齊目錄尚未設定。", status_code=409)
    import fcntl

    from .production_media import atomic_json

    root = root_for(data_root)
    if root.parent.is_symlink() or root.is_symlink():
        raise ProjectError("storage_unsafe", "模型安裝路徑不安全。", status_code=409)
    root.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    lock_path = root.parent / "setup.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    staging = None
    try:
        deadline = time.monotonic() + 1800
        while True:
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消模型準備。", status_code=409)
            if time.monotonic() > deadline:
                raise ProjectError("alignment_setup_timeout", "模型準備逾時。", status_code=409)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                cancel.wait(0.2)
        if verified_runtime(root):
            return {"ready": True, "model": MODEL, "revision": REVISION, "reused": True}
        if _verified(root):
            # Intact, but built on another Python (an older Clipen used the person's own): rebuild only
            # the runtime on Clipen's, and keep the downloaded model.
            progress({"phase": "runtime"})
            staging = root.parent / (".setup-" + uuid.uuid4().hex)
            staging.mkdir(mode=0o700)
            _build_runtime(staging / "runtime", cancel)
            retired = root.parent / (".setup-" + uuid.uuid4().hex)
            os.replace(root / "runtime", retired)
            os.replace(staging / "runtime", root / "runtime")
            shutil.rmtree(retired, ignore_errors=True)
            return {"ready": True, "model": MODEL, "revision": REVISION, "reused": True}
        if root.exists():
            # An invalid prior environment is preserved for diagnosis. Never
            # silently delete an existing user installation during a retry.
            raise ProjectError(
                "alignment_install_invalid", "現有對齊環境未通過驗證，請修復該本機環境。", status_code=409
            )
        if shutil.disk_usage(root.parent).free < sum(FILES.values()) + 1024**3:
            raise ProjectError("alignment_disk_space", "準備對齊模型需要額外約 2.3 GB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        progress({"phase": "runtime"})
        _build_runtime(staging / "runtime", cancel)
        _download(
            staging / "model",
            MODEL,
            REVISION,
            [(name, size, HASHES[name]) for name, size in FILES.items()],
            cancel,
            deadline,
            progress,
        )
        atomic_json(staging / "ready.json", RECEIPT)
        os.rename(staging, root)
        staging = None
        return {"ready": True, "model": MODEL, "revision": REVISION, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(fd)
