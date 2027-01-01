"""A template as one file to hand on: its texts, the picture and the title a person sees of it, and nothing else.

It is an ordinary zip under a name of its own. One that comes in may be anybody's: only what a template is made of is taken out
of it, never more than a template may hold, and never to anywhere but the folder that is named here."""

from __future__ import annotations

import io
import json
import re
import stat
import zipfile
import zlib
from pathlib import Path

from clipen.projects import ProjectError

from .card import MOST_BROUGHT, PICTURE, SAID
from .package import (
    MAX_DEPTH,
    MAX_ENTRIES,
    MAX_FILES,
    MAX_TEXT_BYTES,
    MAX_TOTAL_TEXT_BYTES,
    TEXT_SUFFIXES,
    invalid,
    shown,
)

SUFFIX = ".clipenstyle"
MOST_BYTES = MAX_TOTAL_TEXT_BYTES + MOST_BROUGHT
_SKILL = "SKILL.md"
# Names that Windows keeps for itself, whatever comes after the dot.
_KEPT = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)", re.IGNORECASE)


def packed(files: dict[str, bytes], title: str, picture: bytes | None) -> bytes:
    held = {**files, SAID: json.dumps({"title": title}, ensure_ascii=False).encode("utf-8")}
    if picture is not None:
        held[PICTURE] = picture
    with zipfile.ZipFile(out := io.BytesIO(), "w", zipfile.ZIP_DEFLATED) as file:
        for name in sorted(held):
            # The same template is the same file, whenever and wherever it is written.
            file.writestr(zipfile.ZipInfo(name), held[name], zipfile.ZIP_DEFLATED)
    return out.getvalue()


def file_name(title: str) -> str:
    """The title as a name a file may have on any system."""
    name = re.sub(r"\s+", " ", re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", title)).strip(" .")
    return f"{name if name and not _KEPT.fullmatch(name.split('.')[0]) else 'template'}{SUFFIX}"


def unpack(data: bytes, into: Path) -> int:
    """Puts what a template is made of into an empty folder; how many files stayed out."""
    broken = "這個檔案不是樣板，或是壞了。"
    if len(data) > MOST_BYTES:
        raise invalid("這個檔案太大，不像是一個樣板。")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as file:
            return _unpack(file, into)
    except ProjectError:
        raise
    # What a damaged or a made-up zip raises: each of these has been seen from zipfile.
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
        ValueError,
        IndexError,
    ) as error:
        raise invalid(broken, "template_file_broken") from error


def _unpack(file: zipfile.ZipFile, into: Path) -> int:
    held = file.infolist()
    if len(held) > MAX_ENTRIES:
        raise invalid("這個檔案裡的東西太多，不像是一個樣板。")
    entries = [one for one in held if not one.is_dir()]
    for one in held:
        name, kind = one.orig_filename, stat.S_IFMT(one.external_attr >> 16)
        if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
            raise invalid(f"檔案裡有捷徑，不能匯入：{shown(name)}")
        if "\\" in name or "\0" in name or re.match(r"/|[A-Za-z]:", name) or ".." in name.split("/"):
            raise invalid(f"檔案裡有東西要放到別的地方，不能匯入：{shown(name)}")
        if one.flag_bits & 1:
            raise invalid("這個檔案有密碼，不能匯入。")
    # Finder puts what it packs into a folder of the same name, and something of its own beside that.
    entries = [one for one in entries if not one.filename.startswith("__MACOSX/")]
    tops = {one.filename.split("/")[0] for one in entries}
    top = f"{tops.pop()}/" if len(tops) == 1 and _SKILL not in tops else ""
    wanted, left, seen = [], 0, set()
    for one in entries:
        name = one.filename[len(top) :]
        parts = name.split("/")
        plain = all(
            p
            and p == shown(p, len(p))
            and not re.search(r'[<>:"|?*]', p)
            and p[-1] not in " ."
            and not _KEPT.fullmatch(p.split(".")[0])
            for p in parts
        )
        if name != PICTURE and (
            not plain or Path(name).suffix.lower() not in TEXT_SUFFIXES or any(p.startswith(".") for p in parts)
        ):
            left += 1
            continue
        if len(parts) - 1 > MAX_DEPTH:
            raise invalid("這個檔案裡面太多層，不像是一個樣板。")
        if name.lower() in seen:
            raise invalid("同一個檔名出現兩次，不能匯入。")
        seen.add(name.lower())
        wanted.append((name, one))
    if _SKILL not in {name for name, _ in wanted}:
        raise invalid("這個檔案不是樣板，或是壞了。", "template_file_broken")
    if len(wanted) > MAX_FILES:
        raise invalid(f"檔案太多，樣板最多 {MAX_FILES} 個檔。")
    total = 0
    for name, one in wanted:
        most = MOST_BROUGHT if name == PICTURE else MAX_TEXT_BYTES
        # What it says of its own length is not taken for it: no more is unpacked than may be there.
        with file.open(one) as stream:
            text = stream.read(most + 1)
        if len(text) > most:
            raise invalid(f"檔案太大，不像是樣板的內容：{shown(name)}")
        total += 0 if name == PICTURE else len(text)
        if total > MAX_TOTAL_TEXT_BYTES:
            raise invalid("檔案加起來太大，不像是一個樣板。")
        target = into.joinpath(*name.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(text)
    return left
