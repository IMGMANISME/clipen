"""The person's own typefaces and colours: put down once, there for every film.

A typeface file can be broken or made to break whatever reads it, so it is read the first time by a program of its own that has little
time and memory, and written anew from what was understood of it; that copy is what everything else reads. It stays on this computer:
it goes into no export and no report."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from clipen import on_disk

SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}
MOST_BYTES, MOST_FONTS, MOST_COLOURS = 80_000_000, 60, 12
SECONDS, MEMORY = 60, 2 * 1024**3
_COLOUR = re.compile(r"#[0-9a-f]{6}")
_guard = threading.RLock()


class NotAFont(ValueError):
    pass


def root():
    if configured := os.environ.get("CLIPEN_OWN_BRAND"):
        return Path(configured)
    from clipen.bootstrap import clipen_data_root

    return clipen_data_root() / "brand"


def _read():
    try:
        said = json.loads((root() / "brand.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        said = {}
    said = said if isinstance(said, dict) else {}
    return {"fonts": said.get("fonts") or [], "colours": said.get("colours") or [], "left_out": said.get("left_out") or []}


def _write(said):
    folder = root()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = folder / f".{uuid.uuid4().hex[:8]}.part"
    part.write_text(json.dumps(said, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, folder / "brand.json")


def fonts():
    """[{"id", "family", "file", "chinese"}] of the typefaces that are there."""
    return [one for one in _read()["fonts"] if (root() / one["file"]).is_file()]


def file_of(font_id):
    return next((root() / one["file"] for one in fonts() if one["id"] == font_id), None)


def families():
    """{family: its file}"""
    return {one["family"]: root() / one["file"] for one in fonts()}


def colours():
    return _read()["colours"]


def set_colours(some):
    if not isinstance(some, list) or len(some) > MOST_COLOURS or any(not isinstance(c, str) or not _COLOUR.fullmatch(c.lower()) for c in some):
        raise ValueError("colours")
    with _guard:
        _write({**_read(), "colours": list(dict.fromkeys(c.lower() for c in some))})


def add(path, again=True):
    """The families a file brings. again: also one that was taken out before."""
    path = Path(path)
    if path.stat().st_size > MOST_BYTES:
        raise NotAFont("too large")
    data = path.read_bytes()
    own = hashlib.sha256(data).hexdigest()[:24]
    with _guard:
        said = _read()
        there = [one["family"] for one in said["fonts"] if one["id"].split("-")[0] == own]
        if there or own in said["left_out"] and not again:
            return there
        folder = root()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        found = _checked(path, folder, own)
        # One that was taken out and comes back has the name the films call it by.
        taken = {one["family"] for one in said["fonts"]} | {name for name, file in _kept().items() if not file.startswith(own)} | _others()
        new = []
        for one in found:
            name, n = one["family"], 1
            while one["family"] in taken:
                n += 1
                one["family"] = f"{name} {n}"
            taken.add(one["family"])
            new.append(one)
        if len(said["fonts"]) + len(new) > MOST_FONTS:
            raise NotAFont("too many")
        _write({**said, "fonts": said["fonts"] + new, "left_out": [one for one in said["left_out"] if one != own]})
        return [one["family"] for one in new]


def _others():
    """The names of typefaces that are there without the person: a film names those by them."""
    from . import fetched_fonts
    from .custom_components import BUNDLED

    return set(BUNDLED) | set(fetched_fonts.available())


def remove(font_id):
    """A typeface is taken out. Its file stays where it is for the films that are set in it already."""
    with _guard:
        said = _read()
        gone = [one for one in said["fonts"] if one["id"] == font_id]
        rest = [one for one in said["fonts"] if one["id"] != font_id]
        own = font_id.split("-")[0]
        left = said["left_out"] + ([own] if gone and not any(one["id"].split("-")[0] == own for one in rest) else [])
        _write({**said, "fonts": rest, "left_out": list(dict.fromkeys(left))[-500:]})
        kept = _kept()
        kept |= {one["family"]: one["file"] for one in gone}
        on_disk.write(root() / "kept.json", json.dumps(kept, ensure_ascii=False))


def _kept():
    try:
        return json.loads((root() / "kept.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def drawn_with():
    """{family: its file} of everything a film may be set in already, also what was taken out since."""
    return {**{family: root() / file for family, file in _kept().items() if (root() / file).is_file()}, **families()}


# What reads a file nobody has read before


def _checked(path, folder, own):
    command = [sys.executable, "-X", "utf8", "-m", "clipen.rendering.own_brand", str(path), str(folder), own]
    try:
        done = subprocess.run(command, capture_output=True, timeout=SECONDS, stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (str(Path(__file__).parents[2]), os.environ.get("PYTHONPATH"))))})
    except subprocess.TimeoutExpired as error:
        raise NotAFont("took too long") from error
    try:
        found = json.loads(done.stdout.decode("utf-8").strip().splitlines()[-1]) if not done.returncode else []
    except (ValueError, IndexError):
        found = []
    if not found:
        raise NotAFont(done.stderr.decode(errors="replace")[-200:] or "nothing in it")
    return found


def _name(face, *ids):
    """A name of a typeface: in Chinese or English, whichever it is told in, and only what can stand in a style."""
    import uharfbuzz as hb

    for one in ids:
        for language in ("zh-hant", "zh-tw", "zh", "en"):
            try:
                said = face.get_name(hb.OTNameIdPredefined(one) if hasattr(hb, "OTNameIdPredefined") else one, language)
            except (TypeError, ValueError, RuntimeError):
                said = face.get_name(one, language)
            if said and (plain := " ".join(re.sub(r"[;:\"'<>{}\\|,()$/`]+", " ", said).split())[:56]):
                return plain
    return None


def _held_back():
    """This program, which reads one file and ends, has no more time and memory than that takes, where the computer can be told so."""
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))
    except (ImportError, ValueError, OSError):
        pass  # The time it may take holds everywhere.


def _write_anew(path, folder, own):
    """Every typeface of a file, each in a file of its own that is made from what was read of it."""
    import uharfbuzz as hb


    blob = hb.Blob(Path(path).read_bytes())
    count = max(1, min(40, hb.Face(blob, 0).count))
    found = []
    for n in range(count):
        face = hb.Face(blob, n)
        if not face.glyph_count or not face.unicodes:
            continue
        family = _name(face, 16, 1, 4) or Path(path).stem[:40]
        style = _name(face, 17, 2) or ""
        varies = any(axis.tag == "wght" for axis in face.axis_infos)
        if style and style.lower() not in ("regular", "book", "normal", "roman", "標準", "標準體") and not varies and style.lower() not in family.lower():
            family = f"{family} {style}"
        asked = hb.SubsetInput()
        asked.keep_everything()
        clean = hb.subset(face, asked)
        data = clean.blob.data
        name = f"{own}-{n}.{'otf' if data[:4] == b'OTTO' else 'ttf'}"
        part = Path(folder) / f".{name}.part"
        part.write_bytes(data)
        os.replace(part, Path(folder) / name)
        there = set(face.unicodes)
        found.append({"id": f"{own}-{n}", "family": family, "file": name, "chinese": all(ord(c) in there for c in "你說嗎吧這還沒開飯灣臺灑戲憂鬱讓"), "weights": varies})
    return found


# A film's own project


def _of(projects, project_id):
    return projects.root / project_id / "brand-off"


def public(projects=None, project_id=None):
    """What the page shows. With a project: also whether its film uses them, and the typeface files in its footage that cannot be read."""
    said = {}
    if project_id:
        _, bad = from_footage(projects, project_id)
        said = {"used": used_in(projects, project_id), "unread": bad}
    return {"fonts": [{k: one[k] for k in ("id", "family", "chinese")} for one in fonts()], "colours": colours(), **said}


def used_in(projects, project_id):
    """Whether this film is to be made with them: it is unless the person said it is not."""
    return not _of(projects, project_id).exists()


def use_in(projects, project_id, use):
    if use:
        _of(projects, project_id).unlink(missing_ok=True)
    else:
        _of(projects, project_id).touch(mode=0o600)


def told(projects, project_id):
    """What the AI that makes this film is told of them; nothing where there are none or the person left them out of it."""
    if not used_in(projects, project_id):
        return {}
    from_footage(projects, project_id)
    faces = {one["family"]: ("with Chinese" if one["chinese"] else "no Chinese") + (", weights" if one["weights"] else "") for one in fonts()}
    return {**({"their_typefaces": faces} if faces else {}), **({"their_colours": some} if (some := colours()) else {})}


def from_footage(projects, project_id):
    """Typeface files that lie among the footage are taken as if they had been added: the names of the files that are typefaces, and
    those that could not be read."""
    with projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT items.display_name,assets.role,assets.relative_path FROM current_inventory AS current JOIN inventory_items AS items ON items.run_id=current.run_id "
            "JOIN assets ON assets.asset_id=items.asset_id LIMIT 20000"
        ).fetchall()
    rows = [row for row in rows if Path(row["relative_path"]).suffix.lower() in SUFFIXES]
    if not rows:
        return [], []
    folders = {str(d.role.value): d.canonical_path for d in projects.get_project(project_id).directories}
    folders["added"] = str(projects.added_footage_folder(project_id))
    good, bad = [], []
    for row in rows[:MOST_FONTS]:
        path = Path(folders.get(row["role"], "/nowhere")) / row["relative_path"]
        try:
            if path.is_symlink() or not path.is_file():
                continue
            add(path, again=False)
            good.append(row["display_name"])
        except (NotAFont, OSError):
            bad.append(row["display_name"])
    return good, bad


if __name__ == "__main__":
    _held_back()
    print(json.dumps(_write_anew(*sys.argv[1:4]), ensure_ascii=False))
