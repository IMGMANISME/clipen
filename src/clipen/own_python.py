"""Clipen runs on its own Python, sealed off from the Python setup of the person whose Mac it is on."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

# Settings a person's shell may carry for their own Python and pip; none of them reach Clipen.
_FOREIGN_PREFIXES = ("PYTHON", "PIP_", "CONDA_", "PYENV_", "UV_")
_FOREIGN_NAMES = {"VIRTUAL_ENV", "PYENV_VERSION", "__PYVENV_LAUNCHER__"}


def sealed_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """The environment Clipen's Python and pip run in: the person's own Python settings, pip
    configuration, caches and user site never take part."""
    sealed = {
        key: value
        for key, value in environment.items()
        if key not in _FOREIGN_NAMES and not key.startswith(_FOREIGN_PREFIXES)
    }
    sealed.update(
        {
            "PYTHONNOUSERSITE": "1",
            # `python -m` looks for every module in the folder it is started in first, and that is the footage folder.
            "PYTHONSAFEPATH": "1",
            "PIP_CONFIG_FILE": os.devnull,
            "PIP_NO_CACHE_DIR": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            # Clipen's text is UTF-8 everywhere. Without this, Windows Python reads, writes and prints
            # in the system code page (cp950 on Traditional Chinese Windows), which cannot hold
            # Clipen's progress bar and fails mid-install.
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return sealed


def built_here(environment_root: Path) -> bool:
    """Whether a virtual environment was built on the Python running now, rather than on another one
    (such as a person's pyenv or Homebrew Python, which they may change or remove)."""
    try:
        lines = (Path(environment_root) / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    homes = [line.split("=", 1)[1].strip() for line in lines if line.split("=", 1)[0].strip() == "home"]
    base = Path(getattr(sys, "_base_executable", sys.executable)).parent
    return len(homes) == 1 and Path(homes[0]).resolve() == base.resolve()
