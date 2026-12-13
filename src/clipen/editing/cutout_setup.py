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

_PACKAGE = "SAM2_1Tiny{}FLOAT16.mlpackage/"
_DIGESTS = {
    "ImageEncoder": (
        "dd72aa75e3f2f92d0653696bf4d8350d87690d92b116b34912fe640f2b116e08",
        "6cbc50301ee3ff4a9366083f9647e1f06762759542d8dd0fac394ebc3682cce7",
        "eab96eb8ff35720c79eedc0cac2a4ef32d685f9c994c39736027078528c48a97",
    ),
    "PromptEncoder": (
        "0c0f9b80f0445017dac52f81e93aeb50b9c2c9918708c882df4a65671fda2bd4",
        "3a83c167d8bd63e80f86349a78c2ab0527ce97eca1f848a4ce57fe5351241fa3",
        "af466cf28ef8838f409c2bfd8cc0049b9efbf9db335d60a57dbfc5160af883f2",
    ),
    "MaskDecoder": (
        "dc6121b61ac560498080d55f9d5fb293cdb305f942a85adb5b71dc8e9d14a8aa",
        "4601f302d4c6936e15de3a22089c2afe1fa009ef703f82147ff829b4be677577",
        "f5a8635981199fa1199007ed6798c61a326288548b74553b3c2ddb932fcdc8de",
    ),
}
HASHES = {
    _PACKAGE.format(part) + name: digest
    for part, digests in _DIGESTS.items()
    for name, digest in zip(
        ("Manifest.json", "Data/com.apple.CoreML/model.mlmodel", "Data/com.apple.CoreML/weights/weight.bin"),
        digests,
    )
}
PACKAGES = ("coremltools==9.0", "numpy==2.2.6", "pillow==12.3.0")
RECEIPT = {"model": MODEL, "revision": REVISION, "runtime": list(PACKAGES)}
# Where the earlier ONNX model lived; it is removed once the Core ML one is ready.
_RETIRED = "sam2.1-hiera-tiny-v1"


def root_for(data_root):
    return Path(data_root) / "cutout" / "sam2.1-tiny-coreml-v1"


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
            # A package is a folder tree: no part of the way to a file may be a link.
            parts = [model.joinpath(*Path(name).parts[:n]) for n in range(1, len(Path(name).parts) + 1)]
            if any(p.is_symlink() for p in parts) or not path.is_file() or path.stat().st_size != size:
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
            raise ProjectError("cutout_disk_space", "準備去背模型需要額外約 600 MB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        progress({"phase": "runtime"})
        _build_runtime(staging / "runtime", cancel)
        total = sum(FILES.values())
        completed = 0
        for name, size in FILES.items():
            path = staging / "model" / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            request = urllib.request.Request(
                f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}",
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
        retired = root.parent / _RETIRED
        if retired.is_dir() and not retired.is_symlink():
            shutil.rmtree(retired, ignore_errors=True)
        return {"ready": True, "model": MODEL, "revision": REVISION, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(fd)
