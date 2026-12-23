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
from clipen.projects import ProjectError

from .cutout import FILES, MODEL, ONNX_FILES, ONNX_MODEL, ONNX_REVISION, REVISION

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
# Where the earlier ONNX model lived on a Mac; it is removed once the Core ML one is ready.
_RETIRED = "sam2.1-hiera-tiny-v1"

ONNX_HASHES = {
    "vision_encoder.onnx": "4f30aacd3aaefbca81a0b7fe4c1fc96345570ea0a6f80ced599493d1b3be2e8c",
    "vision_encoder.onnx_data": "e83df9866a5afe68ea7f0f721f18f65137fc3acbf0da1c74e946d363e09c69cc",
    "prompt_encoder_mask_decoder.onnx": "874414704c5d686db7d206a35f6e15d26563d50c8c4468fccc6739bd7e491dcf",
    "prompt_encoder_mask_decoder.onnx_data": "e9874d900dd4134ed60eab1e97910327c2419e0b2954485d8fd6e7f1a1470f47",
}
# DirectML runs the model on any Windows graphics card (NVIDIA, AMD or Intel) and falls back to the processor.
ONNX_PACKAGES = ("onnxruntime-directml==1.24.4", "numpy==2.2.6", "pillow==12.3.0")
ONNX_RECEIPT = {"model": ONNX_MODEL, "revision": ONNX_REVISION, "runtime": list(ONNX_PACKAGES)}


def _build():
    """What this computer installs: the model, its files with their sizes and digests, where each is
    downloaded from, and the runtime's packages."""
    if places.WINDOWS:
        return {
            "model": ONNX_MODEL,
            "revision": ONNX_REVISION,
            "files": ONNX_FILES,
            "hashes": ONNX_HASHES,
            "packages": ONNX_PACKAGES,
            "receipt": ONNX_RECEIPT,
            "url": lambda name: f"https://huggingface.co/{ONNX_MODEL}/resolve/{ONNX_REVISION}/onnx/{name}",
        }
    return {
        "model": MODEL,
        "revision": REVISION,
        "files": FILES,
        "hashes": HASHES,
        "packages": PACKAGES,
        "receipt": RECEIPT,
        "url": lambda name: f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}",
    }


def supported():
    """Whether this computer can lift objects out: a Mac or Windows."""
    import sys

    return places.WINDOWS or sys.platform == "darwin"


def root_for(data_root):
    return Path(data_root) / "cutout" / ("sam2.1-tiny-onnx-v1" if places.WINDOWS else "sam2.1-tiny-coreml-v1")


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
            str(places.venv_python(destination)),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            # Built packages only: Windows has no compiler to build one from source.
            *(["--only-binary=:all:"] if places.WINDOWS else []),
            *_build()["packages"],
        ],
        cancel,
        timeout=900,
    )


def _verified(root):
    root = Path(root)
    receipt = root / "ready.json"
    model = root / "model"
    python = places.venv_python(root / "runtime")
    build = _build()
    if (
        any(p.is_symlink() for p in (root.parent, root, model, root / "runtime", python.parent, receipt))
        or not receipt.is_file()
        or receipt.stat().st_size > 4096
        or not python.is_file()
    ):
        return None
    try:
        if json.loads(receipt.read_text(encoding="utf-8")) != build["receipt"]:
            return None
        for name, size in build["files"].items():
            path = model / name
            # A package is a folder tree: no part of the way to a file may be a link.
            parts = [model.joinpath(*Path(name).parts[:n]) for n in range(1, len(Path(name).parts) + 1)]
            if any(p.is_symlink() for p in parts) or not path.is_file() or path.stat().st_size != size:
                return None
            value = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(1024 * 1024):
                    value.update(block)
            if value.hexdigest() != build["hashes"][name]:
                return None
        return python, model
    except (OSError, ValueError):
        return None


def install_runtime(data_root, cancel, progress=lambda _: None):
    if not supported():
        raise ProjectError("cutout_platform_unsupported", "本機去背目前支援 Mac 和 Windows。", status_code=409)
    if data_root is None:
        raise ProjectError("cutout_unavailable", "本機去背目錄尚未設定。", status_code=409)
    from clipen import file_lock

    from .production_media import atomic_json

    build = _build()
    model_name, revision = build["model"], build["revision"]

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
            _build_runtime(staging / "runtime", cancel)
            retired = root.parent / (".setup-" + uuid.uuid4().hex)
            os.replace(root / "runtime", retired)
            os.replace(staging / "runtime", root / "runtime")
            shutil.rmtree(retired, ignore_errors=True)
            return {"ready": True, "model": model_name, "revision": revision, "reused": True}
        if root.exists():
            # An invalid prior environment is preserved for diagnosis, never silently deleted on a retry.
            raise ProjectError("cutout_install_invalid", "現有去背環境未通過驗證，請修復該本機環境。", status_code=409)
        files = build["files"]
        if shutil.disk_usage(root.parent).free < sum(files.values()) + 512 * 1024**2:
            raise ProjectError("cutout_disk_space", "準備去背模型需要額外約 600 MB 可用空間。", status_code=409)
        staging = root.parent / (".setup-" + uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        (staging / "model").mkdir(mode=0o700)
        progress({"phase": "runtime"})
        _build_runtime(staging / "runtime", cancel)
        total = sum(files.values())
        completed = 0
        for name, size in files.items():
            path = staging / "model" / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            request = urllib.request.Request(
                build["url"](name),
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
            if count != size or value.hexdigest() != build["hashes"][name]:
                raise ProjectError("cutout_download_invalid", "模型下載未通過固定版本校驗。", status_code=409)
            completed += size
        atomic_json(staging / "ready.json", build["receipt"])
        os.rename(staging, root)
        staging = None
        retired = root.parent / _RETIRED
        if not places.WINDOWS and retired.is_dir() and not retired.is_symlink():
            shutil.rmtree(retired, ignore_errors=True)
        return {"ready": True, "model": model_name, "revision": revision, "reused": False}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(fd)
