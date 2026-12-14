"""The language Clipen speaks: Traditional Chinese (``zh-TW``) or English (``en``).

Chinese is the source text everywhere. A string shown to people is written ``tr("中文", "English")``
where it is used; error messages keep their Chinese text and find their English in
:mod:`clipen.locale_en`, keyed by that text, so a raise site needs no change.

Each command line entry point speaks the system language for its run: ``CLIPEN_LANG``, then the
choice saved with ``clipen language``, then the Mac's preferred language, then ``LANG``. Each
browser request names its own language (``X-Clipen-Locale``), so the page and the terminal may
differ. The AI's attempt inherits the language of the request that started it through
``CLIPEN_LANG``.

Standard library only: the installer reads it before any dependency exists.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator

LOCALES = ("zh-TW", "en")
ENVIRONMENT = "CLIPEN_LANG"
_SETTINGS = "settings.json"


def normalize(value: object) -> str | None:
    """``zh``, ``zh_TW.UTF-8``, ``zh-Hant-TW`` and the like read as zh-TW; ``en…`` as en."""
    if not isinstance(value, str):
        return None
    lower = value.strip().lower().replace("_", "-")
    if lower.startswith("zh"):
        return "zh-TW"
    if lower.startswith("en"):
        return "en"
    return None


def data_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Clipen"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    return Path(xdg_data) / "clipen" if xdg_data else Path.home() / ".local" / "share" / "clipen"


def read_settings(root: Path | None = None) -> dict:
    """What settings.json holds; empty when it is missing or unreadable."""
    try:
        value = json.loads((root or data_root()).joinpath(_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def save_setting(key: str, value: object, root: Path | None = None) -> None:
    """Save one setting, or remove it when value is None; the others are kept."""
    folder = root or data_root()
    settings = read_settings(folder)
    if value is None:
        settings.pop(key, None)
    else:
        settings[key] = value
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / _SETTINGS
    staging = path.with_name(path.name + ".tmp")
    staging.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(staging, path)


def saved_language(root: Path | None = None) -> str | None:
    """The language saved with ``clipen language``; None means follow the system."""
    return normalize(read_settings(root).get("language"))


def save_language(language: str | None, root: Path | None = None) -> None:
    """Save a language, or None to follow the system again."""
    save_setting("language", language, root)


def _mac_language() -> str | None:
    if sys.platform != "darwin":
        return None
    try:
        result = subprocess.run(
            ["/usr/bin/defaults", "read", "-g", "AppleLanguages"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # The list prints as ( "en-TW", "zh-Hant-TW" ); the first one Clipen speaks wins.
    for entry in result.stdout.replace("(", " ").replace(")", " ").split(","):
        found = normalize(entry.strip().strip('"'))
        if found:
            return found
    return None


def system_language() -> str:
    """The language this process speaks when nothing more specific asks for one."""
    for value in (os.environ.get(ENVIRONMENT), saved_language()):
        found = normalize(value)
        if found:
            return found
    # A Terminal often says en_US.UTF-8 whatever the person reads, so the Mac's own setting comes first.
    found = _mac_language()
    if found:
        return found
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        found = normalize(os.environ.get(name))
        if found:
            return found
    return "en"


# Chinese unless something asks otherwise: an entry point speaking the system language for its
# run, or a request naming its own. Library code never guesses, so tests read the same anywhere.
_current: ContextVar[str] = ContextVar("clipen_locale", default="zh-TW")


def current() -> str:
    return _current.get()


def english() -> bool:
    return current() == "en"


@contextmanager
def speaking(language: str | None) -> Iterator[None]:
    """Speak this language inside the block (for one request, say); None keeps the current one."""
    token = _current.set(normalize(language) or current())
    try:
        yield
    finally:
        _current.reset(token)


def tr(zh: str, en: str | None = None) -> str:
    """The text in the current language. Without English given, the catalog is asked."""
    if current() != "en":
        return zh
    if en is not None:
        return en
    from clipen.locale_en import MESSAGES, PATTERNS

    if zh in MESSAGES:
        return MESSAGES[zh]
    for pattern, english_text in PATTERNS:
        found = pattern.fullmatch(zh)
        if found:
            return english_text.format(*found.groups())
    return zh
