"""What was chosen in Clipen for each provider: its model, and how hard it thinks. Nothing chosen is the provider's own setting."""

import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Sequence

from clipen import file_lock

# Names Claude Code has long taken for the latest model of each family. Families that came later are read from the
# installed Claude Code itself (claude.model_choices), so a new one needs no change here.
CLAUDE_MODELS = {"sonnet": "Sonnet", "opus": "Opus", "haiku": "Haiku"}
# How hard a model may be asked to think, from least to most. What hands the work to further agents or goes on without
# an end ("ultra" and "persistent" of Codex) is no choice of Clipen's: one AI makes a film.
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,127}")


def valid_model_id(value: object) -> bool:
    return isinstance(value, str) and _MODEL_ID.fullmatch(value) is not None


def _kept(path: Path) -> str | None:
    try:
        if path.is_symlink() or path.stat().st_size > 128:
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def selected_model(root: Path, provider: str) -> str | None:
    value = _kept(root / f"{provider}-model")
    return value if valid_model_id(value) else None


def selected_effort(root: Path, provider: str) -> str | None:
    value = _kept(root / f"{provider}-effort")
    return value if value in EFFORTS else None


def offered(efforts: Iterable[str]) -> list[str]:
    """Those of a model's efforts Clipen offers, from least to most."""
    return [effort for effort in EFFORTS if effort in set(efforts)]


def asked_of(command: Sequence[str]) -> dict[str, str | None]:
    """The model and effort one start of an AI's program was given, read from its command line; None is its own setting."""
    found = {"model": None, "effort": None}
    for option, value in zip(command, command[1:]):
        name, _, set_to = value.partition("=")
        if option in ("--model", "--effort"):
            found[option[2:]] = value
        elif option == "-c" and name in ("model", "model_reasoning_effort"):
            found["model" if name == "model" else "effort"] = set_to.strip('"')
    return found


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


def save_effort(root: Path, provider: str, effort: str | None) -> None:
    with model_lock(root, exclusive=True):
        _write(root / f"{provider}-effort", effort)


def nearest(effort: str, efforts: Sequence[str]) -> str | None:
    """The level a model has that comes closest to one it does not have, and asks no more of a plan where there is such a one."""
    if not efforts:
        return None
    ranked = offered(efforts)
    below = [e for e in ranked if EFFORTS.index(e) <= EFFORTS.index(effort)]
    return below[-1] if below else ranked[0]


def replaced(root: Path, provider: str) -> dict | None:
    """{"from", "to"}: the model that was chosen before by its full name, which the AI does not list, and what stands for it now."""
    kept = (_kept(root / f"{provider}-model-replaced") or "").split("\n")
    return {"from": kept[0], "to": kept[1]} if len(kept) == 2 and all(map(valid_model_id, kept)) else None


def replace_model(root: Path, provider: str, was: str, now: str | None) -> None:
    with model_lock(root, exclusive=True):
        _write_model(root, provider, now)
        _write(root / f"{provider}-model-replaced", f"{was}\n{now}" if now else None)


def _write_model(root: Path, provider: str, model: str | None) -> None:
    _write(root / f"{provider}-model", model)


def _write(path: Path, value: str | None) -> None:
    if value is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(value)
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
