"""A small file that renews the built-in Skills' texts without a new Clipen.

The file is one JSON text (``.clipenskill``): which built-in Skills it was written for, its own name and version, and
whole new texts for some of them. It holds text only, for the AI to read; nothing in it is ever run, and it can only
take the place of a text Clipen already has. What a tool does, what is measured before a film is delivered and the
lines a film must never cross are Clipen's code and stay as they are.

It is written for exactly one set of built-in Skills. A newer Clipen that brings other ones puts it aside, so an old
file never covers a newer built-in Skill.

Only a test version takes one (clipen/trial.py). A Clipen that is out reads its built-in Skills whatever file a test version
left on the computer; the file stays where it is, for the next test version.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from clipen import trial
from clipen.i18n import tr
from clipen.projects import ProjectError

FORMAT, FORMAT_VERSION = "clipen-skill-update", 1
SUFFIX = ".clipenskill"
MOST_BYTES = 1024 * 1024
_KEYS = {"format", "format_version", "name", "version", "notes", "made_for", "files", "sha256"}
_VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){1,3}")
_NAMES = re.compile(r"(?<![A-Za-z0-9_/.\-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![A-Za-z0-9_])")
_PLACES = re.compile(
    r"(?:editing-skills|references|components|reference-film|skills|template-skills)/[\w./-]+\.(?:md|json)"
)
# What no film may do, in the core's own text: Clipen's to say, never an update's.
_LINES = "## 不能做的事"
_CORE = "SKILL.md"
_lock = threading.Lock()


def _refuse(message, code="skill_update_invalid"):
    raise ProjectError(code, message, status_code=422)


def _only_in_a_trial():
    if not trial.TRIAL:
        raise ProjectError("only_in_a_trial", "這版 Clipen 沒有這個功能。", status_code=404)


@lru_cache(maxsize=1)
def built_in() -> dict[str, str]:
    """Every built-in text by its path, as this Clipen brought it."""
    from .catalog import _root

    found = {}

    def walk(node, prefix):
        for child in node.iterdir():
            if child.is_dir():
                walk(child, f"{prefix}{child.name}/")
            elif child.name.endswith((".md", ".json")):
                found[prefix + child.name] = child.read_text(encoding="utf-8")

    walk(_root(), "")
    return found


@lru_cache(maxsize=1)
def built_in_hash() -> str:
    return _digest(built_in())


def built_in_version() -> str:
    return json.loads(built_in()["manifest.json"])["version"]


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _known_names() -> frozenset[str]:
    """Every tool, setting and answer this Clipen has a name for."""
    names = set()
    root = Path(__file__).resolve().parent.parent
    for path in root.rglob("*"):
        if path.suffix in {".py", ".mjs", ".js", ".json", ".md"} and path.is_file():
            names.update(
                re.findall(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", path.read_text(encoding="utf-8", errors="ignore"))
            )
    return frozenset(names)


def lines_never_crossed(text: str) -> str:
    """The part of the core that says what no film may do."""
    start = text.find(_LINES)
    if start < 0:
        return ""
    end = text.find("\n## ", start + 1)
    return text[start : end if end > 0 else len(text)].strip()


def _title(path: str, text: str) -> str:
    heading = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
    return heading or path


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def build(files: dict[str, str], *, name: str, version: str, notes: str) -> str:
    """The update file that puts these texts in place of the built-in ones of this Clipen."""
    document = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "name": name,
        "version": version,
        "notes": notes,
        "made_for": {"version": built_in_version(), "content_hash": built_in_hash()},
        "files": {path: files[path] for path in sorted(files) if files[path] != built_in().get(path)},
    }
    text = json.dumps({**document, "sha256": _digest(document)}, ensure_ascii=False, indent=1) + "\n"
    checked(text)
    return text


def checked(text: str) -> dict:
    """The update this text is, or why it cannot be used with this Clipen."""
    if len(text.encode("utf-8", errors="replace")) > MOST_BYTES:
        _refuse("這個檔案太大，不是 Clipen 的 Skill 更新檔。")
    try:
        document = json.loads(text)
    except ValueError:
        document = None
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        _refuse("這不是 Clipen 的 Skill 更新檔。要選的檔案名稱最後是 .clipenskill。")
    if document.get("format_version") != FORMAT_VERSION:
        _refuse("這個更新檔的格式比較新，這版 Clipen 讀不懂。先更新 Clipen 再套用。", "skill_update_too_new")
    unsigned = {k: v for k, v in document.items() if k != "sha256"}
    if set(document) != _KEYS or document["sha256"] != _digest(unsigned):
        _refuse("這個更新檔不完整，或內容被改過，所以沒有套用。請重新拿一份。", "skill_update_damaged")
    name, version, notes, made_for, files = (document[k] for k in ("name", "version", "notes", "made_for", "files"))
    if not (
        isinstance(name, str)
        and 1 <= len(name.strip()) <= 60
        and isinstance(notes, str)
        and len(notes) <= 2000
        and isinstance(version, str)
        and _VERSION.fullmatch(version)
        and isinstance(made_for, dict)
        and set(made_for) == {"version", "content_hash"}
        and isinstance(files, dict)
        and files
        and all(isinstance(t, str) and t.strip() for t in files.values())
    ):
        _refuse("這個更新檔的內容格式不對，所以沒有套用。請重新拿一份。")
    ours = built_in()
    if other := sorted(path for path in files if not path.endswith(".md") or path not in ours):
        _refuse(
            f"更新檔只能換內建 Skill 的說明文字，這份還帶了別的：{'、'.join(other[:3])}。沒有套用。",
            "skill_update_not_text",
        )
    for path, new in files.items():
        if any(ord(c) < 32 and c not in "\n\t" for c in new):
            _refuse(f"「{_title(path, ours[path])}」裡有不是文字的內容，所以沒有套用。", "skill_update_not_text")
    if made_for["content_hash"] != built_in_hash():
        theirs = str(made_for["version"])[:20]
        newer = _VERSION.fullmatch(theirs) and _numbers(theirs) > _numbers(built_in_version())
        _refuse(
            f"這個更新檔是給內建 Skill {theirs} 用的，這版 Clipen 的是 {built_in_version()}，"
            + ("要先更新 Clipen 才能套用。" if newer else "內建的比較新，不用再套用它。"),
            "skill_update_other_version",
        )
    if _numbers(version) <= _numbers(built_in_version()):
        _refuse(f"這個更新檔是 {version}，沒有比內建的 {built_in_version()} 新，所以沒有套用。", "skill_update_older")
    if _CORE in files and lines_never_crossed(files[_CORE]) != lines_never_crossed(ours[_CORE]):
        _refuse(
            "這個更新檔改了「不能做的事」（不編造、不漏字這些）。這部分由 Clipen 保管，更新檔不能動，所以沒有套用。",
            "skill_update_crosses_line",
        )
    known = _known_names()
    for path, new in files.items():
        title = _title(path, ours[path])
        if strange := sorted({n for n in _NAMES.findall(new) if n not in known}):
            _refuse(
                f"「{title}」提到這版 Clipen 沒有的工具或設定：{'、'.join(strange[:4])}。要先更新 Clipen 才能套用。",
                "skill_update_unknown_tool",
            )
        if missing := sorted({p for p in _PLACES.findall(new) if p not in ours}):
            _refuse(f"「{title}」要 AI 去讀一份不存在的說明：{missing[0]}。沒有套用。", "skill_update_unknown_tool")
    return document


class SkillUpdates:
    """The one update in use on this computer, or put aside."""

    def __init__(self, folder: Path) -> None:
        self.file = Path(folder) / "current.json"

    def _read(self) -> dict | None:
        try:
            if self.file.is_symlink() or not self.file.is_file():
                return None
            kept = json.loads(self.file.read_text(encoding="utf-8"))
            return kept if isinstance(kept, dict) and isinstance(kept.get("text"), str) else None
        except (OSError, ValueError):
            return None

    def _write(self, kept: dict) -> None:
        folder = self.file.parent
        if folder.is_symlink():
            raise ProjectError("storage_unsafe", "Skill 更新的存放位置不安全。", status_code=409)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        partial = folder / f".{uuid.uuid4().hex}"
        partial.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
        os.replace(partial, self.file)

    def in_use(self) -> dict | None:
        """The update films are started with now; None is the built-in Skills as they came."""
        if not trial.TRIAL:
            return None
        kept = self._read()
        if not kept or not kept.get("using"):
            return None
        try:
            return _checked_once(kept["text"])
        except ProjectError:
            return None

    def status(self) -> dict:
        _only_in_a_trial()
        kept, update, reason = self._read(), None, None
        if kept:
            try:
                document = _checked_once(kept["text"])
                update = _described(document) | {"applied_at": kept.get("applied_at")}
            except ProjectError as error:
                # A newer Clipen came with other built-in Skills, or the file was touched.
                reason, update = tr(error.message), _claimed(kept["text"])
        return {
            "built_in": {"version": built_in_version()},
            "using": "update" if kept and kept.get("using") and reason is None else "built_in",
            "update": update,
            "set_aside": reason if kept and kept.get("using") else None,
            "can_use_update": update is not None and reason is None,
        }

    def apply(self, text: str) -> dict:
        _only_in_a_trial()
        checked(text)
        with _lock:
            self._write(
                {"using": True, "text": text, "applied_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            )
        return self.status()

    def use(self, which: str) -> dict:
        _only_in_a_trial()
        with _lock:
            kept = self._read()
            if which not in ("built_in", "update") or (which == "update" and kept is None):
                _refuse("沒有可以換回去的更新檔。", "skill_update_missing")
            if which == "update":
                checked(kept["text"])
            if kept is not None:
                self._write({**kept, "using": which == "update"})
        return self.status()


@lru_cache(maxsize=4)
def _checked_once(text: str) -> dict:
    return checked(text)


def _described(document: dict) -> dict:
    ours = built_in()
    return {
        **{k: document[k] for k in ("name", "version", "notes")},
        "changes": [_title(path, ours[path]) for path in document["files"]],
    }


def _claimed(text: str) -> dict | None:
    try:
        document = json.loads(text)
        return {
            "name": str(document["name"])[:60],
            "version": str(document["version"])[:20],
            "notes": "",
            "changes": [],
        }
    except (ValueError, KeyError, TypeError):
        return None
