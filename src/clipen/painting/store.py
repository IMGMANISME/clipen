"""Where paintings keep what they are made of, and the frames already drawn.

What a painting needs to be drawn again (its script, shaders, tracks and masks) belongs to the project. Drawn frames and
the footage frames they were drawn from can always be made again, so they live in Clipen's cache, within a limit."""

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from clipen import on_disk
from clipen.projects import ProjectError

LIMIT_BYTES = 8 * 1024**3
IN_USE_SECONDS = 3600
_swept = [0.0]
_guard = threading.Lock()


def cache() -> Path:
    configured = os.environ.get("CLIPEN_PAINT_CACHE")
    if configured:
        return Path(configured)
    from clipen.bootstrap import clipen_data_root

    return clipen_data_root() / "cache" / "paintings"


def frames_folder() -> Path:
    folder = cache() / "frames"
    on_disk.folder(folder, mode=0o700)
    return folder


def project_folder(projects, project_id) -> Path:
    folder = projects.root / project_id / "paintings"
    on_disk.folder(folder, mode=0o700)
    return folder


def material_folder(projects, project_id, identifier) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", str(identifier)):
        raise ProjectError("painting_material_invalid", "找不到這個素材標記。", status_code=422)
    return project_folder(projects, project_id) / "materials" / identifier


def write_json(path, value) -> None:
    on_disk.folder(path.parent, mode=0o700)
    partial = path.with_name(f".{path.name}.{threading.get_ident()}.part")
    partial.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(partial, path)


def sweep(now=None) -> int:
    """Drops what was used longest ago once the cache is over its limit; nothing used within the last hour."""
    now = time.time() if now is None else now
    found = []
    for part in ("frames", "footage", "known"):
        for folder, _, names in os.walk(cache() / part):
            for name in names:
                path = Path(folder) / name
                try:
                    info = path.stat()
                except OSError:
                    continue
                found.append((info.st_mtime, info.st_size, path))
    total, freed = sum(size for _, size, _ in found), 0
    for used, size, path in sorted(found):
        if total - freed <= LIMIT_BYTES or now - used < IN_USE_SECONDS:
            break
        path.unlink(missing_ok=True)
        freed += size
    return freed


def sweep_now_and_then() -> None:
    """Called where something is drawn. When Clipen opens nothing goes by itself: the person clears it under Space (projects/tidying.py)."""
    with _guard:
        if time.monotonic() - _swept[0] < 3600 and _swept[0]:
            return
        _swept[0] = time.monotonic()
    threading.Thread(target=sweep, name="clipen-painting-sweep", daemon=True).start()


def forget(folder) -> None:
    shutil.rmtree(folder, ignore_errors=True)
