"""Cancellable installation of the fixed local cutout runtime and model, without uploading anything."""

import hashlib
import json
import os
import shutil
import time
import urllib.request
import uuid
import venv
from pathlib import Path

from clipen import places
from clipen.cutout_release import release_for
from clipen.cutout_release import root_for as root_for
from clipen.fetch import FetchError, digest_of, fetch
from clipen.local_models import choice
from clipen.local_models.catalog import Release, catalog, find
from clipen.projects import ProjectError


def supported():
    """Whether this computer can lift objects out: a Mac or Windows."""
    import sys

    return places.WINDOWS or sys.platform == "darwin"


def verified_runtime(root):
    """The runtime's Python and the model, when both are intact and the runtime is on Clipen's own Python."""
    from clipen.own_python import built_here

    binding = _verified(root)
    return binding if binding and built_here(Path(root) / "runtime") else None


def _release_at(root) -> Release:
    """The model a folder is for: folders carry their release's id."""
    return find("cutout", Path(root).name) or release_for()


def _build_runtime(destination, cancel, packages=None):
    from clipen.finishing.audio import run_process

    venv.EnvBuilder(with_pip=True).create(destination)
    run_process(
        [
            str(places.venv_python(destination)),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            # Built packages only: Windows has no compiler to build one from source.
            *(["--only-binary=:all:"] if places.WINDOWS else []),
            *(release_for().packages if packages is None else packages),
        ],
        cancel,
        timeout=900,
    )


def _verified(root):
    root = Path(root)
    receipt = root / "ready.json"
    model = root / "model"
    python = places.venv_python(root / "runtime")
    release = _release_at(root)
    if (
        any(p.is_symlink() for p in (root.parent, root, model, root / "runtime", python.parent, receipt))
        or not receipt.is_file()
        or receipt.stat().st_size > 4096
        or not python.is_file()
    ):
        return None
    try:
        if json.loads(receipt.read_text(encoding="utf-8")) != release.receipt:
            return None
        for name, size, digest in release.files:
            path = model / name
            # A package is a folder tree: no part of the way to a file may be a link.
            parts = [model.joinpath(*Path(name).parts[:n]) for n in range(1, len(Path(name).parts) + 1)]
            if any(p.is_symlink() for p in parts) or not path.is_file() or path.stat().st_size != size:
                return None
            value = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(1024 * 1024):
                    value.update(block)
            if value.hexdigest() != digest:
                return None
        return python, model
    except (OSError, ValueError):
        return None


def _download_error(error, cancel):
    if cancel.is_set():
        return ProjectError("user_cancelled", "已取消模型下載。", status_code=409)
    return {
        "cancelled": ProjectError("cutout_setup_timeout", "模型下載逾時。", status_code=409),
        "invalid": ProjectError("cutout_download_invalid", "模型下載未通過固定版本校驗。", status_code=409),
        "disk": ProjectError("cutout_disk_space", "準備去背模型需要額外約 600 MB 可用空間。", status_code=409),
    }.get(
        error.kind,
        ProjectError(
            "cutout_offline", "去背模型沒有下載完，請確認網路後再試一次，會從斷掉的地方接著下載。", status_code=409
        ),
    )


def install_runtime(data_root, cancel, progress=lambda _: None, *, release=None):
    """Set up the model in use, or `release`, a newer one, beside it."""
    if not supported():
        raise ProjectError("cutout_platform_unsupported", "本機去背目前支援 Mac 和 Windows。", status_code=409)
    if data_root is None:
        raise ProjectError("cutout_unavailable", "本機去背目錄尚未設定。", status_code=409)
    from clipen import file_lock

    from .production_media import atomic_json

    release = release or release_for(data_root)
    model_name, revision = release.repository, release.revision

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
                raise ProjectError("cutout_setup_timeout", "模型準備逾時。", status_code=409)
            if file_lock.lock(fd, blocking=False):
                break
            cancel.wait(0.2)
        if verified_runtime(root):
            return {"ready": True, "model": model_name, "revision": revision, "reused": True}
        if _verified(root):
            # Intact, but built on another Python: rebuild only the runtime and keep the downloaded model.
            progress({"phase": "runtime"})
            staging = root.parent / (".setup-" + uuid.uuid4().hex)
            staging.mkdir(mode=0o700)
            _build_runtime(staging / "runtime", cancel, release.packages)
            retired = root.parent / (".setup-" + uuid.uuid4().hex)
            os.replace(root / "runtime", retired)
            os.replace(staging / "runtime", root / "runtime")
            shutil.rmtree(retired, ignore_errors=True)
            return {"ready": True, "model": model_name, "revision": revision, "reused": True}
        downloads = root.parent / ".download"
        if root.exists():
            # One that is no longer whole gives way to a new one; its model files that are still right are kept.
            downloads.mkdir(mode=0o700, exist_ok=True)
            for name, size, digest in release.files:
                path = root / "model" / name
                if path.is_file() and path.stat().st_size == size and digest_of(path) == digest:
                    os.replace(path, downloads / digest)
            shutil.rmtree(root)
        total = release.model_bytes
        if shutil.disk_usage(root.parent).free < total + 512 * 1024**2:
            raise ProjectError("cutout_disk_space", "準備去背模型需要額外約 600 MB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        downloads.mkdir(mode=0o700, exist_ok=True)
        progress({"phase": "runtime"})
        _build_runtime(staging / "runtime", cancel, release.packages)
        completed = 0
        for name, size, digest in release.files:
            path = staging / "model" / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # What arrived is kept beside the model's place, so a try that broke off goes on where it stopped.
            kept = downloads / digest
            if not (kept.is_file() and kept.stat().st_size == size and digest_of(kept) == digest):
                kept.unlink(missing_ok=True)
                try:
                    fetch(
                        release.url(name),
                        kept,
                        size,
                        digest,
                        cancelled=lambda: cancel.is_set() or time.monotonic() > deadline,
                        progress=lambda done, before=completed: progress(
                            {"phase": "model", "completed_bytes": before + done, "total_bytes": total}
                        ),
                        open_url=urllib.request.urlopen,
                    )
                except FetchError as error:
                    raise _download_error(error, cancel) from error
            os.replace(kept, path)
            completed += size
        atomic_json(staging / "ready.json", release.receipt)
        os.rename(staging, root)
        staging = None
        shutil.rmtree(downloads, ignore_errors=True)
        for name in () if places.WINDOWS else catalog().retired.get("cutout", ()):
            retired = root.parent / name
            if retired.is_dir() and not retired.is_symlink():
                shutil.rmtree(retired, ignore_errors=True)
        return {"ready": True, "model": model_name, "revision": revision, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(fd)
