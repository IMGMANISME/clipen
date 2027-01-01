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

from clipen.local_models import choice
from clipen.local_models.catalog import Release, find, newest
from clipen.projects import ProjectError

WINDOWS = os.name == "nt"
# Japanese text is split into words by nagisa before it is aligned; the speech runtime does not carry it, so
# it is installed beside the aligner, apart from the runtime, and put on the path only for Japanese.
JAPANESE_PACKAGES = ("nagisa==0.2.11", "DyNet38==2.2", "six==1.17.0")
JAPANESE_RECEIPT = {"packages": list(JAPANESE_PACKAGES)}


def target():
    return "windows" if WINDOWS else "mac"


def release_for(data_root=None) -> Release | None:
    """The aligner in use, or the one to set up; None when the list has none for this computer."""
    if data_root is None:
        return newest("alignment", target())
    return choice.active(Path(data_root), "alignment", target())


def _release_at(root) -> Release | None:
    """The aligner a folder is for: folders carry their release's id."""
    return find("alignment", Path(root).name) or release_for()


def root_for(data_root):
    release = release_for(data_root)
    return Path(data_root) / "alignment" / (release.release_id if release else "unlisted")


def worker_for(model, device) -> Path:
    """The script that runs an installed aligner."""
    release = find("alignment", Path(model).parent.name)
    if release is None:
        release = newest("alignment", "mac" if device == "metal" else "windows")
    if release is None:
        raise ProjectError("alignment_unavailable", "缺少固定版本的本機字詞對齊環境。", status_code=409)
    return release.worker


def alignment_supported():
    """Whether this computer can align words at all: an Apple-silicon Mac, or Windows once the aligner is pinned."""
    if WINDOWS:
        return release_for() is not None
    return sys.platform == "darwin" and platform.machine() == "arm64"


def alignment_binding(data_root, release=None):
    """What runs the aligner here: a Python, the model folder, and the device it runs on; None when not set up.
    `release` asks about one that is not in use yet."""
    if WINDOWS:
        return _windows_binding(data_root, release)
    root = root_for(data_root) if release is None else choice.root(data_root, release)
    binding = verified_runtime(root)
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


def _windows_binding(data_root, aligner=None):
    from clipen.asr_release import installed_windows_release, release_root, runtime_python_path

    release = installed_windows_release(Path(data_root))
    aligner = aligner or release_for(data_root)
    if release is None or aligner is None:
        return None
    root = choice.root(data_root, aligner)
    receipt = root / "ready.json"
    model = root / "model"
    if (
        any(p.is_symlink() for p in (root.parent, root, model, receipt))
        or not receipt.is_file()
        or receipt.stat().st_size > 4096
    ):
        return None
    try:
        if json.loads(receipt.read_text(encoding="utf-8")) != aligner.receipt or not _model_intact(
            model, aligner.files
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


def _build_runtime(destination, cancel, packages=None):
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
            *(release_for().packages if packages is None else packages),
        ],
        cancel,
        timeout=900,
    )


def _whole_model(root, release):
    """The model an install holds is the pinned one, whatever became of the packages that run it."""
    root = Path(root)
    receipt = root / "ready.json"
    if any(p.is_symlink() for p in (root.parent, root, root / "model", root / "runtime", receipt)) or not receipt.is_file():
        return False
    try:
        return receipt.stat().st_size <= 4096 and json.loads(receipt.read_text()) == release.receipt and _model_intact(root / "model", release.files)
    except (OSError, ValueError):
        return False


def _verified(root):
    root = Path(root)
    receipt = root / "ready.json"
    model = root / "model"
    python = root / "runtime/bin/python"
    release = _release_at(root)
    if (
        release is None
        or any(p.is_symlink() for p in (root.parent, root, model, root / "runtime", root / "runtime/bin", receipt))
        or not receipt.is_file()
        or receipt.stat().st_size > 4096
        or not python.is_file()
    ):
        return None
    try:
        if json.loads(receipt.read_text()) != release.receipt:
            return None
        if not _model_intact(model, release.files):
            return None
        return python, model
    except (OSError, ValueError):
        return None


def _download(model, release, cancel, deadline, progress):
    """Fetch each pinned file into model, checked against its size and SHA-256 as it arrives."""
    total = release.model_bytes
    completed = 0
    for name, size, digest in release.files:
        path = model / name
        request = urllib.request.Request(
            release.url(name),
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


def _install_windows(data_root, cancel, progress, release=None):
    """Windows: add the pinned aligner model beside the speech recognizer, whose runtime runs it."""
    from clipen import file_lock

    from .production_media import atomic_json

    release = release or release_for(data_root)
    if release is None:
        raise ProjectError(
            "alignment_unpinned", "這個版本的 Windows 字詞對齊模型還沒有鎖定版本，暫時無法安裝。", status_code=409
        )
    from clipen.asr_release import installed_windows_release

    if installed_windows_release(Path(data_root)) is None:
        raise ProjectError(
            "alignment_needs_speech", "請先完成本機語音辨識設定；字詞對齊會用同一套程式。", status_code=409
        )
    root = choice.root(data_root, release)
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
        if binding := _windows_binding(data_root, release):
            # The aligner is ready; Japanese word splitting, added later, may still be missing.
            _install_japanese(data_root, binding[0], cancel)
            return {"ready": True, "model": release.repository, "revision": release.revision, "reused": True}
        if root.exists():
            raise ProjectError(
                "alignment_install_invalid", "現有對齊環境未通過驗證，請修復該本機環境。", status_code=409
            )
        needed = release.model_bytes
        if shutil.disk_usage(root.parent).free < needed + 512 * 1024**2:
            raise ProjectError("alignment_disk_space", "準備對齊模型需要額外約 2.3 GB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        _download(staging / "model", release, cancel, deadline, progress)
        atomic_json(staging / "ready.json", release.receipt)
        os.rename(staging, root)
        staging = None
        binding = _windows_binding(data_root, release)
        if binding:
            _install_japanese(data_root, binding[0], cancel)
        return {"ready": True, "model": release.repository, "revision": release.revision, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        try:
            file_lock.unlock(fd)
        except OSError:
            pass
        os.close(fd)


def install_runtime(data_root, cancel, progress=lambda _: None, *, release=None):
    """Set up the aligner in use, or `release`, a newer one, beside it."""
    if data_root is not None and WINDOWS:
        return _install_windows(data_root, cancel, progress, release)
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ProjectError("alignment_platform_unsupported", "本機對齊目前支援 Apple Silicon Mac。", status_code=409)
    if data_root is None:
        raise ProjectError("alignment_unavailable", "本機對齊目錄尚未設定。", status_code=409)
    import fcntl

    from .production_media import atomic_json

    release = release or release_for(data_root)
    if release is None:
        raise ProjectError("alignment_unavailable", "缺少固定版本的本機字詞對齊環境。", status_code=409)
    root = choice.root(data_root, release)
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
            return {"ready": True, "model": release.repository, "revision": release.revision, "reused": True}
        if _verified(root) or _whole_model(root, release):
            # Intact, but built on another Python (an older Clipen used the person's own), or its packages were
            # taken away as damaged: rebuild only the runtime on Clipen's, and keep the downloaded model.
            progress({"phase": "runtime"})
            staging = root.parent / (".setup-" + uuid.uuid4().hex)
            staging.mkdir(mode=0o700)
            _build_runtime(staging / "runtime", cancel, release.packages)
            retired = root.parent / (".setup-" + uuid.uuid4().hex)
            if (root / "runtime").exists():
                os.replace(root / "runtime", retired)
            os.replace(staging / "runtime", root / "runtime")
            shutil.rmtree(retired, ignore_errors=True)
            return {"ready": True, "model": release.repository, "revision": release.revision, "reused": True}
        if root.exists():
            # An invalid prior environment is preserved for diagnosis. Never
            # silently delete an existing user installation during a retry.
            raise ProjectError(
                "alignment_install_invalid", "現有對齊環境未通過驗證，請修復該本機環境。", status_code=409
            )
        if shutil.disk_usage(root.parent).free < release.model_bytes + 1024**3:
            raise ProjectError("alignment_disk_space", "準備對齊模型需要額外約 2.3 GB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        progress({"phase": "runtime"})
        _build_runtime(staging / "runtime", cancel, release.packages)
        _download(staging / "model", release, cancel, deadline, progress)
        atomic_json(staging / "ready.json", release.receipt)
        os.rename(staging, root)
        staging = None
        return {"ready": True, "model": release.repository, "revision": release.revision, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(fd)
