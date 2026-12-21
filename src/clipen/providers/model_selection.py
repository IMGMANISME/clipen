"""Clipen's local model override, stored independently for each provider."""

import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from clipen import file_lock

CLAUDE_MODELS = {"sonnet": "Sonnet", "opus": "Opus", "haiku": "Haiku"}
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,127}")


def valid_model_id(value: object) -> bool:
    return isinstance(value, str) and _MODEL_ID.fullmatch(value) is not None


def selected_model(root: Path, provider: str) -> str | None:
    path = root / f"{provider}-model"
    try:
        if path.is_symlink() or path.stat().st_size > 128:
            return None
        value = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    return value if valid_model_id(value) else None


@contextmanager
def model_lock(root: Path, *, exclusive: bool = False):
    # A shared lock covers each AI invocation, including nested evidence calls.
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(root / ".model-selection.lock", flags, 0o600)
    try:
        if not file_lock.lock(descriptor, blocking=not exclusive, shared=not exclusive):
            raise BlockingIOError("model selection is in use")
        yield
    finally:
        os.close(descriptor)


def model_selection_locked(root: Path) -> bool:
    try:
        with model_lock(root, exclusive=True):
            return False
    except BlockingIOError:
        return True


def save_model(root: Path, provider: str, model: str | None) -> None:
    with model_lock(root, exclusive=True):
        _write_model(root, provider, model)


def _write_model(root: Path, provider: str, model: str | None) -> None:
    path = root / f"{provider}-model"
    if model is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=root, mode="w", encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(model)
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
