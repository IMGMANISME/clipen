"""Read and validate an Agent Skills style folder as an inert Clipen skill package.

A package is a folder with ``SKILL.md`` (YAML-style frontmatter with ``name``
and ``description``), optional ``references/`` text, optional PNG ``assets/``
and an optional ``clipen.json`` that binds built-in Clipen design and may
``extends`` a built-in skill. Only text
and PNG files are read. Scripts and other files are reported and ignored;
nothing in a package is ever executed. A folder may come from anybody: what it
holds is looked at up to a limit, and what is wrong with it is said in a sentence.
"""

from __future__ import annotations

import base64
import hashlib
import itertools
import json
import os
import re
import stat
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath

from clipen.projects import ProjectError

SKILL_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){0,2}")
TEXT_SUFFIXES = frozenset({".md", ".txt", ".json"})
IMAGE_SUFFIXES = frozenset({".png"})
MAX_FILES = 200
MAX_TEXT_BYTES = 256 * 1024
MAX_TOTAL_TEXT_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_DEPTH = 4
MAX_NAME = 64
# Somebody may pick the whole of Downloads by mistake: so many things are looked at, whatever they are.
MAX_ENTRIES = 1000
# So much of a template or a Skill reaches the AI, in characters.
MOST_TOLD = 40_000
# A folder of another place on Windows, which is no link to Python before 3.12.
_MOUNT_POINT = 0xA0000003
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Finder and editor droppings that are neither content nor worth reporting.
_QUIET = frozenset({".DS_Store", "Thumbs.db"})
# What a person sees of it (card.py) comes along beside it and is no part of it.
_BESIDE = frozenset({"picture.jpg", "card.json"})
CLIPEN_KEYS = frozenset(
    {
        "skill_id",
        "version",
        "extends",
        "visual_style_id",
        "font_style_id",
        "default_duration_seconds",
        "delivery",
        "kind",
        "speech",
    }
)


def invalid(message: str, code: str = "skill_package_invalid") -> ProjectError:
    return ProjectError(code, message, status_code=422)


@dataclass(frozen=True)
class SkillPackage:
    skill_id: str
    name: str
    description: str
    version: str
    frontmatter: dict[str, str]
    resources: dict[str, str]
    assets: dict[str, dict[str, str]]
    binding: dict[str, object]
    ignored: tuple[str, ...] = field(default=())

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(
            json.dumps(
                {"resources": self.resources, "assets": {k: v["sha256"] for k, v in self.assets.items()}},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

    @property
    def told_whole(self) -> bool:
        """Whether all that is written in it reaches the AI (one_film)."""
        texts = [text for path, text in self.resources.items() if path.endswith(".md")]
        return sum(map(len, texts)) + 2 * (len(texts) - 1) <= MOST_TOLD

    @property
    def style_hash(self) -> str:
        """The same for the same style, whichever id it goes by."""
        settings = {k: v for k, v in json.loads(self.resources.get("clipen.json") or "{}").items() if k != "skill_id"}
        held = {**self.resources, "clipen.json": settings, "assets": sorted(a["sha256"] for a in self.assets.values())}
        return hashlib.sha256(json.dumps(held, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    def files(self) -> dict[str, bytes]:
        """Exact bytes to persist when this package is copied into a library."""
        content = {path: text.encode("utf-8") for path, text in self.resources.items()}
        content.update({path: base64.b64decode(asset["data"]) for path, asset in self.assets.items()})
        return content

    def summary(self) -> dict[str, object]:
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "content_hash": self.content_hash,
            "binding": self.binding,
            "resources": sorted(self.resources),
            "assets": sorted(self.assets),
            "ignored": list(self.ignored),
        }


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Read flat ``key: value`` frontmatter; nested YAML is kept out of scope."""
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        raise invalid("SKILL.md 開頭少了名稱和說明（用 --- 包住的 name 和 description）。")
    try:
        end = next(index for index, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise invalid("SKILL.md 開頭的名稱和說明沒有寫完，少了結尾的 ---。") from None
    values: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#") or line.startswith((" ", "\t", "-")):
            continue  # Comments, list items and nested values are not used by Clipen.
        key, separator, value = line.partition(":")
        if not separator:
            raise invalid(f"SKILL.md 開頭有一行讀不懂：{shown(line)}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values, "\n".join(lines[end + 1 :])


def _slug(value: str) -> str | None:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:64]
    return slug if SKILL_ID.fullmatch(slug) else None


def shown(text: str, most: int = 60) -> str:
    """A name out of somebody's folder, fit to be put in a sentence: nothing in it that turns or hides what stands around it."""
    hidden = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")
    kept = "".join(c for c in text if c == "\u200d" or unicodedata.category(c) not in hidden)
    return kept if len(kept) <= most else kept[: most - 1] + "…"


def _is_link(entry) -> bool:
    return entry.is_symlink() or getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) == _MOUNT_POINT


def _walk(root: Path):
    """Yield (relative path, absolute path) for regular files and hidden folders, refusing links."""
    stack, seen = [(root, 0)], 0
    while stack:
        directory, depth = stack.pop()
        with os.scandir(directory) as entries:
            found = list(itertools.islice(entries, MAX_ENTRIES - seen + 1))
        seen += len(found)
        if seen > MAX_ENTRIES:
            raise invalid("資料夾裡的東西太多，不像是一個樣板。")
        for entry in sorted(found, key=lambda e: e.name):
            path = Path(entry.path)
            relative = path.relative_to(root).as_posix()
            if _is_link(entry):
                raise invalid(f"資料夾裡有捷徑，拿掉再試一次：{shown(relative)}")
            if entry.is_dir(follow_symlinks=False):
                if entry.name.startswith("."):
                    yield relative, path  # Left out whole, such as .git.
                    continue
                if depth + 1 > MAX_DEPTH:
                    raise invalid("資料夾裡面太多層，不像是一個樣板。")
                stack.append((path, depth + 1))
            elif entry.is_file(follow_symlinks=False):
                yield relative, path
            else:
                raise invalid(f"資料夾裡有不能讀的東西，拿掉再試一次：{shown(relative)}")


def _read_regular(path: Path, limit: int, relative: str) -> bytes:
    # A pipe put there meanwhile is not waited for.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise invalid(f"資料夾裡有捷徑，拿掉再試一次：{shown(relative)}")
        if info.st_size > limit:
            raise invalid(f"檔案太大，不像是樣板的內容：{shown(relative)}")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise invalid(f"檔案太大，不像是樣板的內容：{shown(relative)}")
        return data
    finally:
        os.close(descriptor)


def load_package(
    root: Path,
    design: dict[str, object] | None = None,
    reserved: frozenset[str] = frozenset(),
    pictures: bool = True,
) -> SkillPackage:
    """Validate a folder; ``design`` lists the built-in ids clipen.json may bind. Without pictures only text is read."""
    if root.is_symlink() or not root.is_dir():
        raise invalid("請選擇一個樣板資料夾。")
    if not (root / "SKILL.md").is_file():
        raise invalid("這個資料夾不是樣板。")
    root = root.resolve(strict=True)
    resources: dict[str, str] = {}
    assets: dict[str, dict[str, str]] = {}
    ignored: list[str] = []
    text_total = total = 0
    for relative, path in _walk(root):
        name = PurePosixPath(relative).name
        suffix = PurePosixPath(relative).suffix.lower()
        if name in _QUIET or name.startswith("._") or relative in _BESIDE:
            continue
        if name.startswith(".") or shown(relative, len(relative)) != relative:
            ignored.append(shown(relative))
            continue
        if suffix in TEXT_SUFFIXES:
            data = _read_regular(path, MAX_TEXT_BYTES, relative)
            try:
                resources[relative] = data.decode("utf-8")
            except UnicodeDecodeError:
                raise invalid(f"這個檔案不是文字，讀不出來：{shown(relative)}") from None
            text_total += len(data)
        elif pictures and suffix in IMAGE_SUFFIXES:
            data = _read_regular(path, MAX_IMAGE_BYTES, relative)
            if not data.startswith(PNG_SIGNATURE):
                raise invalid(f"這個檔案不是 PNG 圖片：{shown(relative)}")
            assets[relative] = {
                "mime_type": "image/png",
                "sha256": hashlib.sha256(data).hexdigest(),
                "data": base64.b64encode(data).decode("ascii"),
            }
        else:
            # Scripts, binaries and unknown files stay out; Clipen never runs them.
            ignored.append(shown(relative))
            continue
        total += len(data)
        if len(resources) + len(assets) > MAX_FILES:
            raise invalid(f"檔案太多，樣板最多 {MAX_FILES} 個檔。")
        if text_total > MAX_TOTAL_TEXT_BYTES or total > MAX_TOTAL_BYTES:
            raise invalid("檔案加起來太大，不像是一個樣板。")
    if "SKILL.md" not in resources:  # On a disk that does not tell skill.md from it.
        raise invalid("這個資料夾不是樣板。")
    frontmatter, body = parse_frontmatter(resources["SKILL.md"])
    name, description = (shown(frontmatter.get(key, ""), 2000).strip() for key in ("name", "description"))
    if not 1 <= len(name) <= MAX_NAME:
        raise invalid("SKILL.md 要有名稱（name），最多 64 個字。")
    if not 1 <= len(description) <= 1024:
        raise invalid("SKILL.md 要有說明（description），最多 1024 個字。")
    if not body.strip():
        raise invalid("SKILL.md 只有名稱，沒有寫怎麼剪。")
    binding = _binding(resources.get("clipen.json"), design)
    skill_id = binding.pop("skill_id", None) or _slug(name) or _slug(root.name)
    if skill_id is None:
        skill_id = "skill-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
    if not isinstance(skill_id, str) or not SKILL_ID.fullmatch(skill_id):
        raise invalid("clipen.json 的 skill_id 只能用小寫英文、數字和 -，2 到 64 個字。")
    if skill_id in reserved or skill_id.startswith("clipen-"):
        raise invalid(
            f"「{skill_id}」是 Clipen 內建樣板用的代號，請在 clipen.json 換一個 skill_id。",
            "skill_id_reserved",
        )
    version = str(binding.pop("version", frontmatter.get("version", "1.0.0")))
    if not VERSION.fullmatch(version):
        raise invalid("clipen.json 的版本號要像 1.0.0 這樣寫。")
    return SkillPackage(
        skill_id, name, description, version, frontmatter, resources, assets, binding, tuple(sorted(ignored))
    )


def under(package: SkillPackage, skill_id: str) -> SkillPackage:
    """The same template by another id, which is in its files as well."""
    settings = json.loads(package.resources.get("clipen.json") or "{}") | {"skill_id": skill_id}
    resources = {**package.resources, "clipen.json": json.dumps(settings, ensure_ascii=False)}
    return replace(package, skill_id=skill_id, resources=resources)


def _binding(raw: str | None, design: dict[str, object] | None) -> dict[str, object]:
    if raw is None:
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):  # Also a number of a million digits, or a list in a list in a list.
        raise invalid("clipen.json 壞了，讀不出來。") from None
    if not isinstance(value, dict):
        raise invalid("clipen.json 壞了，讀不出來。")
    unknown = set(value) - CLIPEN_KEYS
    if unknown:
        raise invalid("clipen.json 有 Clipen 不認得的設定：" + shown("、".join(sorted(unknown))))
    design = design or {}
    if "extends" in value and value["extends"] not in design.get("extends", ()):
        raise invalid(f"clipen.json 的 extends 不是 Clipen 內建的樣板：{shown(str(value['extends']))}")
    for key, catalog in (("visual_style_id", "visual_styles"), ("font_style_id", "font_styles")):
        if key in value and value[key] not in design.get(catalog, ()):
            raise invalid(f"clipen.json 的 {key} 不是 Clipen 內建的選項：{shown(str(value[key]))}")
    if value.get("kind", "template") not in ("template", "editing"):
        raise invalid("clipen.json 的 kind 只能是 template（樣板）或 editing（剪輯 Skill）。")
    if value.get("kind") == "editing" and set(value) & {
        "extends",
        "visual_style_id",
        "font_style_id",
        "default_duration_seconds",
        "speech",
    }:
        raise invalid("剪輯 Skill 會疊在任何樣板上，不能指定 extends、畫面樣式、字型或預設片長。")
    if "delivery" in value:
        from .catalog import DELIVERIES

        wanted = value["delivery"]
        named = isinstance(wanted, list) and all(isinstance(each, str) for each in wanted)
        if not named or not set(wanted) <= set(DELIVERIES) or len(set(wanted)) != len(wanted):
            raise invalid("clipen.json 的 delivery 只能列出 " + "、".join(DELIVERIES) + "，且不重複。")
    if "speech" in value and value["speech"] not in ("heard", "under_music"):
        raise invalid("clipen.json 的 speech 只能是 heard（人聲聽得到）或 under_music（配樂主導）。")
    if "default_duration_seconds" in value:
        duration = value["default_duration_seconds"]
        if isinstance(duration, bool) or not isinstance(duration, int) or not 10 <= duration <= 1200:
            raise invalid("clipen.json 的 default_duration_seconds 必須是 10–1200 的整數。")
    return dict(value)
