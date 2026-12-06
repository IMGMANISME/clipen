"""Cancellable installation of the fixed local cutout runtime and model, without uploading anything."""

import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
import uuid
import venv
from pathlib import Path

from clipen.projects import ProjectError

from .cutout import FILES, MODEL, REVISION

HASHES = {
    "vision_encoder.onnx": "4f30aacd3aaefbca81a0b7fe4c1fc96345570ea0a6f80ced599493d1b3be2e8c",
    "vision_encoder.onnx_data": "e83df9866a5afe68ea7f0f721f18f65137fc3acbf0da1c74e946d363e09c69cc",
    "prompt_encoder_mask_decoder.onnx": "874414704c5d686db7d206a35f6e15d26563d50c8c4468fccc6739bd7e491dcf",
    "prompt_encoder_mask_decoder.onnx_data": "e9874d900dd4134ed60eab1e97910327c2419e0b2954485d8fd6e7f1a1470f47",
}
PACKAGES = ("onnxruntime==1.23.2", "numpy==2.2.6", "pillow==12.3.0")
RECEIPT = {"model": MODEL, "revision": REVISION, "runtime": list(PACKAGES)}


def root_for(data_root):
    return Path(data_root) / "cutout" / "sam2.1-hiera-tiny-v1"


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
            *PACKAGES,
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
        for name, size in FILES.items():
            path = model / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                return None
            value = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(1024 * 1024):
                    value.update(block)
            if value.hexdigest() != HASHES[name]:
                return None
        return python, model
    except (OSError, ValueError):
        return None


def install_runtime(data_root, cancel, progress=lambda _: None):
    if sys.platform != "darwin":
        raise ProjectError("cutout_platform_unsupported", "本機去背目前支援 Mac。", status_code=409)
    if data_root is None:
        raise ProjectError("cutout_unavailable", "本機去背目錄尚未設定。", status_code=409)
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
                raise ProjectError("cutout_setup_timeout", "模型準備逾時。", status_code=409)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                cancel.wait(0.2)
        if verified_runtime(root):
            return {"ready": True, "model": MODEL, "revision": REVISION, "reused": True}
        if _verified(root):
            # Intact, but built on another Python: rebuild only the runtime and keep the downloaded model.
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
            # An invalid prior environment is preserved for diagnosis, never silently deleted on a retry.
            raise ProjectError("cutout_install_invalid", "現有去背環境未通過驗證，請修復該本機環境。", status_code=409)
        if shutil.disk_usage(root.parent).free < sum(FILES.values()) + 512 * 1024**2:
            raise ProjectError("cutout_disk_space", "準備去背模型需要額外約 700 MB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        progress({"phase": "runtime"})
        _build_runtime(staging / "runtime", cancel)
        total = sum(FILES.values())
        completed = 0
        for name, size in FILES.items():
            path = staging / "model" / name
            request = urllib.request.Request(
                f"https://huggingface.co/{MODEL}/resolve/{REVISION}/onnx/{name}",
                headers={"User-Agent": "Clipen-local-cutout/1"},
            )
            value = hashlib.sha256()
            count = 0
            with urllib.request.urlopen(request, timeout=30) as response, path.open("xb") as output:
                while block := response.read(1024 * 1024):
                    if cancel.is_set():
                        raise ProjectError("user_cancelled", "已取消模型下載。", status_code=409)
                    if time.monotonic() > deadline:
                        raise ProjectError("cutout_setup_timeout", "模型下載逾時。", status_code=409)
                    count += len(block)
                    if count > size:
                        raise ValueError("cutout download exceeds pinned size")
                    output.write(block)
                    value.update(block)
                    progress({"phase": "model", "completed_bytes": completed + count, "total_bytes": total})
            if count != size or value.hexdigest() != HASHES[name]:
                raise ProjectError("cutout_download_invalid", "模型下載未通過固定版本校驗。", status_code=409)
            completed += size
        atomic_json(staging / "ready.json", RECEIPT)
        os.rename(staging, root)
        staging = None
        return {"ready": True, "model": MODEL, "revision": REVISION, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(fd)
