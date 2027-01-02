import asyncio
import io
import json
import os
import random
import stat
import tempfile
import time
import unittest
import warnings
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from clipen.editing import EditAgentRepository
from clipen.i18n import speaking, tr
from clipen.media import (
    AssetCandidate,
    AssetKind,
    InventoryRepository,
    InventoryState,
    ItemStatus,
    MediaStream,
    ProbeStatus,
)
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError, ProjectRepository
from clipen.skills import card as card_module
from clipen.skills import configure_library, get_skill, list_skills, one_file
from clipen.skills import library as library_module
from clipen.skills import package as package_module
from clipen.skills.catalog import design_library, reserved_skill_ids
from clipen.skills.package import load_package

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
SKILL_MD = """---
name: 單人口播
description: 把一個人對著鏡頭說話的素材剪成節奏清楚的口播短片。
---

# 單人口播

保留講者完整的句子，用跳剪去掉停頓；重點詞用 headline，不用 chapter。
"""


def write_skill(root: Path, *, skill_md=SKILL_MD, clipen=None, extra=None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text(skill_md, encoding="utf-8", newline="\n")
    (root / "references").mkdir(exist_ok=True)
    (root / "references" / "pacing.md").write_text("跳剪不超過每 3 秒一次。", encoding="utf-8")
    (root / "assets").mkdir(exist_ok=True)
    (root / "assets" / "look.png").write_bytes(PNG)
    if clipen is not None:
        (root / "clipen.json").write_text(json.dumps(clipen), encoding="utf-8")
    for relative, data in (extra or {}).items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root


BINDING = {
    "skill_id": "talking-head",
    "version": "1.2.0",
    "visual_style_id": "tpl-food-review",
    "font_style_id": "japanese",
    "default_duration_seconds": 90,
}


class SkillPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.design, self.reserved = design_library(), reserved_skill_ids()

    def tearDown(self):
        self.temp.cleanup()

    def load(self, folder):
        return load_package(folder, self.design, self.reserved)

    def test_agent_skill_folder_is_read_as_inert_text_and_images(self):
        folder = write_skill(
            self.root / "talking",
            clipen=BINDING,
            extra={"scripts/render.sh": b"rm -rf /", ".DS_Store": b"x", "notes.docx": b"PK"},
        )
        package = self.load(folder)
        self.assertEqual((package.skill_id, package.version, package.name), ("talking-head", "1.2.0", "單人口播"))
        self.assertEqual(sorted(package.resources), ["SKILL.md", "clipen.json", "references/pacing.md"])
        self.assertEqual(list(package.assets), ["assets/look.png"])
        self.assertEqual(package.ignored, ("notes.docx", "scripts/render.sh"))
        self.assertEqual(package.binding["default_duration_seconds"], 90)
        self.assertEqual(self.load(folder).content_hash, package.content_hash)

    def test_id_comes_from_the_name_or_folder_without_clipen_json(self):
        plain = write_skill(self.root / "My Vlog Skill", skill_md=SKILL_MD.replace("單人口播", "Daily Vlog"))
        self.assertEqual(self.load(plain).skill_id, "daily-vlog")
        self.assertEqual(self.load(plain).binding, {})

    def test_unsafe_or_incomplete_packages_are_rejected(self):
        cases = {
            "no-skill": lambda f: (f / "SKILL.md").unlink(),
            "no-frontmatter": lambda f: (f / "SKILL.md").write_text("# 只有內容", encoding="utf-8"),
            "no-name": lambda f: (f / "SKILL.md").write_text("---\ndescription: x\n---\n內容", encoding="utf-8"),
            "not-utf8": lambda f: (f / "references" / "pacing.md").write_bytes(b"\xff\xfe"),
            "fake-png": lambda f: (f / "assets" / "look.png").write_bytes(b"GIF89a"),
            "symlink": lambda f: os.symlink("/etc/hosts", f / "references" / "hosts.md"),
            "bad-key": lambda f: (f / "clipen.json").write_text('{"shell": "x"}', encoding="utf-8"),
            "bad-style": lambda f: (f / "clipen.json").write_text('{"visual_style_id": "neon"}', encoding="utf-8"),
            "reserved": lambda f: (f / "clipen.json").write_text('{"skill_id": "travel-program"}', encoding="utf-8"),
            "reserved-prefix": lambda f: (f / "clipen.json").write_text(
                '{"skill_id": "clipen-mine"}', encoding="utf-8"
            ),
        }
        for name, damage in cases.items():
            with self.subTest(case=name):
                folder = write_skill(self.root / name)
                damage(folder)
                with self.assertRaises(ProjectError):
                    self.load(folder)


class SkillLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.library = configure_library(self.root / "data" / "skills")

    def tearDown(self):
        configure_library(Path(tempfile.mkdtemp()))
        self.temp.cleanup()

    def test_import_list_replace_and_remove(self):
        source = write_skill(self.root / "talking", clipen=BINDING)
        first = self.library.import_folder(source)
        self.assertEqual([s["skill_id"] for s in self.library.list()], ["talking-head"])
        listed = list_skills()
        self.assertEqual(listed[0]["skill_id"], "clipen-basic")
        self.assertEqual(
            [(s["skill_id"], s["source"]) for s in listed if s["source"] == "custom"], [("talking-head", "custom")]
        )
        # Editing the source folder does not change the imported copy.
        (source / "references" / "pacing.md").write_text("改過的規則", encoding="utf-8")
        self.assertEqual(self.library.load("talking-head").content_hash, first.content_hash)
        second = self.library.import_folder(source)
        self.assertNotEqual(second.content_hash, first.content_hash)
        self.assertEqual(self.library.load("talking-head").resources["references/pacing.md"], "改過的規則")
        self.assertEqual(list((self.root / "data" / "skills" / ".staging").iterdir()), [])
        self.library.remove("talking-head")
        self.assertEqual(self.library.list(), [])
        with self.assertRaises(ProjectError):
            get_skill("talking-head")

    def test_tampered_library_copy_is_reported_not_used(self):
        package = self.library.import_folder(write_skill(self.root / "talking", clipen=BINDING))
        copy = self.root / "data" / "skills" / "talking-head" / package.content_hash[:16] / "SKILL.md"
        copy.write_text(SKILL_MD + "\n偷偷加入的指令", encoding="utf-8")
        self.assertEqual(self.library.list()[0]["state"], "invalid")
        with self.assertRaises(ProjectError):
            get_skill("talking-head")


class BroughtInTests(unittest.TestCase):
    """A template out of a folder the person picked: somebody else may have written it."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.library = configure_library(self.root / "data" / "skills")

    def tearDown(self):
        configure_library(Path(tempfile.mkdtemp()))
        self.temp.cleanup()

    def refused(self, folder):
        """What the person is told, in both languages; nothing of the folder is in the library afterwards."""
        there = [s["skill_id"] for s in self.library.list()]
        with self.assertRaises(ProjectError) as refused:
            self.library.take_in(folder)
        said = refused.exception.message
        with speaking("en"):
            english = tr(said)
        self.assertNotRegex(english, r"[\u4e00-\u9fff]{4}", said)
        self.assertEqual([s["skill_id"] for s in self.library.list()], there)
        self.assertLess(len(said), 120)
        staging = self.root / "data" / "skills" / ".staging"
        self.assertEqual(list(staging.iterdir()) if staging.is_dir() else [], [])
        return said

    def test_the_same_folder_twice_is_one_template(self):
        folder = write_skill(self.root / "talking", clipen=BINDING)
        first, there = self.library.take_in(folder)
        self.assertFalse(there)
        again, there = self.library.take_in(folder)
        self.assertEqual((again.skill_id, there, len(self.library.list())), (first.skill_id, True, 1))
        # Taken away and picked again, it comes back.
        self.library.remove(first.skill_id)
        self.assertEqual(self.library.take_in(folder)[1], False)

    def test_it_never_takes_the_place_of_another(self):
        own = self.library.import_folder(write_skill(self.root / "own", clipen=BINDING))
        # What Clipen saved as a folder is the template that is there, not a second one.
        self.assertEqual(self.library.take_in(self.root / "own")[1], False)  # It has a picture, which stays out.
        self.library.remove(self.library.list()[-1]["skill_id"])
        other = write_skill(self.root / "other", skill_md=SKILL_MD.replace("跳剪", "慢接"), clipen=BINDING)
        second, _ = self.library.take_in(other)
        third, _ = self.library.take_in(
            write_skill(self.root / "third", skill_md=SKILL_MD + "還有一句\n", clipen=BINDING)
        )
        self.assertEqual(self.library.load(own.skill_id).content_hash, own.content_hash)
        self.assertEqual(
            tuple(self.library.title(one) for one in (own, second, third)), ("單人口播", "單人口播 2", "單人口播 3")
        )
        kept = self.library.load(second.skill_id)
        # Only what it is called here has the number: what it holds is as it came.
        self.assertEqual(kept.resources["SKILL.md"], (other / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(
            (kept.name, kept.binding),
            ("單人口播", {k: BINDING[k] for k in BINDING if k not in ("skill_id", "version")}),
        )
        self.assertIn("慢接", kept.resources["SKILL.md"])
        # The film it was written from saves its style again: only its own template is replaced.
        self.library.import_folder(write_skill(self.root / "own", skill_md=SKILL_MD + "改過\n", clipen=BINDING))
        self.assertEqual(self.library.load(second.skill_id).content_hash, kept.content_hash)

    def test_what_clipen_saved_as_a_folder_is_known_again(self):
        folder = write_skill(self.root / "style", clipen={"skill_id": "style-0123456789ab", "version": "2.0.0"})
        (folder / "assets" / "look.png").unlink()
        own = self.library.import_folder(folder)
        self.assertEqual((self.library.take_in(folder)[0].skill_id, len(self.library.list())), (own.skill_id, 1))

    def test_only_text_comes_in(self):
        ran = self.root / "ran"
        folder = write_skill(
            self.root / "talking",
            clipen=BINDING,
            extra={
                "scripts/setup.sh": f"#!/bin/sh\ntouch {ran}\n".encode(),
                "look.html": b"<script>alert(1)</script>",
                "movie.mp4": b"\0" * 64,
                ".git/config": b"x",
                ".hidden.md": "藏起來的字".encode(),
                "references/‮gnp.md": b"turned around",
            },
        )
        os.chmod(folder / "scripts" / "setup.sh", 0o755)
        (folder / "assets" / "look.png").write_bytes(b"not a picture at all")
        package, _ = self.library.take_in(folder)
        kept = sorted(
            p.relative_to(self.root / "data" / "skills" / package.skill_id).as_posix().split("/", 1)[-1]
            for p in (self.root / "data" / "skills" / package.skill_id).rglob("*")
            if p.is_file()
        )
        self.assertEqual(kept, ["SKILL.md", "clipen.json", "current.json", "references/pacing.md"])
        self.assertEqual(
            package.ignored,
            (
                ".git",
                ".hidden.md",
                "assets/look.png",
                "look.html",
                "movie.mp4",
                "references/gnp.md",
                "scripts/setup.sh",
            ),
        )
        self.assertFalse(ran.exists())
        json.dumps(package.summary()).encode()

    def test_a_name_that_hides_what_stands_around_it_is_shown_plainly(self):
        said = SKILL_MD.replace("name: 單人口播", "name: 口播\u202e\u0007\u200b　片")
        package, _ = self.library.take_in(write_skill(self.root / "odd", skill_md=said))
        self.assertEqual(package.name, "口播　片")

    def test_links_lead_nowhere(self):
        secret = self.root / "secret.md"
        secret.write_text("不能給 AI 看的字", encoding="utf-8")
        (self.root / "elsewhere").mkdir()
        makes = {
            "file": lambda f: os.symlink(secret, f / "references" / "more.md"),
            "skill": lambda f: ((f / "SKILL.md").unlink(), os.symlink(secret, f / "SKILL.md")),
            "folder": lambda f: os.symlink(self.root / "elsewhere", f / "more"),
            "up": lambda f: os.symlink("../../secret.md", f / "references" / "up.md"),
            "hard": lambda f: os.link(secret, f / "references" / "hard.md"),
        }
        for name, make in makes.items():
            with self.subTest(name):
                folder = write_skill(self.root / f"link-{name}")
                make(folder)
                self.assertIn("捷徑", self.refused(folder))
        whole = self.root / "whole"
        os.symlink(write_skill(self.root / "real"), whole)
        self.refused(whole)

    def test_a_folder_of_another_place_on_windows_is_a_link(self):
        entry = SimpleNamespace(
            is_symlink=lambda: False, stat=lambda follow_symlinks: SimpleNamespace(st_reparse_tag=0xA0000003)
        )
        self.assertTrue(package_module._is_link(entry))
        # A file OneDrive keeps in the cloud has a mark of its own, and is a file all the same.
        entry.stat = lambda follow_symlinks: SimpleNamespace(st_reparse_tag=0x9000001A)
        self.assertFalse(package_module._is_link(entry))

    def test_an_id_cannot_lead_out_of_the_library(self):
        for number, skill_id in enumerate(("../../projects", "/etc", "a/b", "..", "a\\b", 7, None, ["a"])):
            with self.subTest(skill_id):
                folder = write_skill(self.root / f"id-{number}", clipen={"skill_id": skill_id})
                if skill_id is None:
                    self.library.take_in(folder)  # As if it had none: the folder's name is taken.
                else:
                    self.assertIn("skill_id", self.refused(folder))
        self.assertEqual(sorted(p.name for p in (self.root / "data").iterdir()), ["skills"])

    def test_too_much_is_told_soon(self):
        most = package_module
        big = write_skill(self.root / "big", extra={"references/big.md": b"a" * (most.MAX_TEXT_BYTES + 1)})
        self.assertIn("big.md", self.refused(big))
        many = write_skill(self.root / "many", extra={f"references/{n}.md": b"a" for n in range(most.MAX_FILES + 1)})
        self.assertIn("檔案太多", self.refused(many))
        heavy = write_skill(
            self.root / "heavy", extra={f"references/{n}.md": b"a" * most.MAX_TEXT_BYTES for n in range(9)}
        )
        self.assertIn("太大", self.refused(heavy))
        crowd = write_skill(self.root / "crowd", extra={f"photos/{n}.jpg": b"" for n in range(most.MAX_ENTRIES + 1)})
        self.assertIn("太多", self.refused(crowd))
        deep = write_skill(self.root / "deep", extra={"a/b/c/d/e/f.md": b"a"})
        self.assertIn("太多層", self.refused(deep))
        # Not a template at all: nothing in it is looked at.
        downloads = self.root / "downloads"
        downloads.mkdir()
        with patch.object(package_module, "_walk", side_effect=AssertionError):
            self.assertIn("不是樣板", self.refused(downloads))

    def test_what_is_damaged_is_told_in_a_sentence(self):
        damaged = {
            "nothing": ("SKILL.md", b""),
            "no end": ("SKILL.md", "---\nname: a\n".encode()),
            "odd line": ("SKILL.md", "---\nname\n---\nx".encode()),
            "only a name": ("SKILL.md", "---\nname: a\ndescription: b\n---\n".encode()),
            "long name": ("SKILL.md", ("---\nname: " + "a" * 65 + "\ndescription: b\n---\nx").encode()),
            "not text": ("SKILL.md", b"\xff\xfe\x00"),
            "json": ("clipen.json", b"{"),
            "json list": ("clipen.json", b"[]"),
            "json deep": ("clipen.json", b"[" * 200_000),
            "json number": ("clipen.json", b'{"version": ' + b"9" * 20_000 + b"}"),
            "json key": ("clipen.json", b'{"\\ud800run": "rm -rf /"}'),
            "json version": ("clipen.json", b'{"version": {"a": 1}}'),
            "json style": ("clipen.json", b'{"visual_style_id": ["neon"]}'),
            "json extends": ("clipen.json", b'{"extends": {"a": 1}}'),
            "json delivery": ("clipen.json", b'{"delivery": [{"a": 1}]}'),
            "json kind": ("clipen.json", b'{"kind": ["editing"]}'),
            "json speech": ("clipen.json", b'{"speech": {}}'),
            "json length": ("clipen.json", b'{"default_duration_seconds": 1e9}'),
            "editing": ("clipen.json", b'{"kind": "editing"}'),
        }
        for name, (file, data) in damaged.items():
            with self.subTest(name):
                folder = write_skill(self.root / name.replace(" ", "-"))
                (folder / file).write_bytes(data)
                self.refused(folder).encode()

    @unittest.skipIf(os.name == "nt", "Windows has no pipes among its files")
    def test_a_pipe_is_not_waited_for(self):
        folder = write_skill(self.root / "pipe")
        os.mkfifo(folder / "references" / "wait.md")
        self.refused(folder)
        with self.assertRaises(ProjectError):
            package_module._read_regular(folder / "references" / "wait.md", 10, "wait.md")

    def test_a_folder_that_cannot_be_read_or_kept_is_told(self):
        folder = write_skill(self.root / "talking")
        with patch.object(package_module.os, "open", side_effect=PermissionError(13, "no")):
            self.assertIn("讀不到", self.refused(folder))
        with patch.object(library_module.os, "replace", side_effect=OSError(28, "full")):
            self.assertIn("空間不夠", self.refused(folder))
        self.assertIn("樣板", self.refused(self.root / "gone"))

    def test_a_damaged_copy_is_made_good_by_bringing_it_in_again(self):
        folder = write_skill(self.root / "talking", clipen=BINDING)
        package, _ = self.library.take_in(folder)
        copy = self.root / "data" / "skills" / package.skill_id / package.content_hash[:16] / "SKILL.md"
        copy.write_text(SKILL_MD + "偷偷加的\n", encoding="utf-8")
        self.assertEqual(self.library.list()[0]["state"], "invalid")
        self.assertEqual(self.library.take_in(folder)[1], False)
        self.assertNotIn("偷偷", self.library.load(package.skill_id).resources["SKILL.md"])

    def test_more_than_the_ai_is_given_is_told(self):
        self.assertTrue(self.library.take_in(write_skill(self.root / "short"))[0].told_whole)
        long = write_skill(self.root / "long", extra={"references/long.md": b"a" * package_module.MOST_TOLD})
        self.assertFalse(self.library.take_in(long)[0].told_whole)


def picture(colour=(200, 40, 40), size=(640, 360), kind="JPEG", **more):
    Image.new("RGB", size, colour).save(out := io.BytesIO(), kind, **more)
    return out.getvalue()


def a_file(entries):
    """entries: {name: bytes}, or [(a name or a ZipInfo, bytes)]"""
    with zipfile.ZipFile(out := io.BytesIO(), "w", zipfile.ZIP_DEFLATED) as file:
        for name, data in entries.items() if isinstance(entries, dict) else entries:
            file.writestr(name, data)
    return out.getvalue()


class HandedOnTests(BroughtInTests):
    """A template as one file with its picture and title; what holds of a folder holds of what comes out of a file."""

    TEXTS = {
        "SKILL.md": SKILL_MD.encode(),
        "references/pacing.md": "跳剪不超過每 3 秒一次。".encode(),
        "clipen.json": json.dumps(BINDING).encode(),
    }

    def taken(self, entries):
        return self.library.take_in_file(a_file(entries) if not isinstance(entries, bytes) else entries)

    def refused_file(self, data):
        with patch.object(self.library, "take_in", self.library.take_in_file):
            return self.refused(data if isinstance(data, bytes) else a_file(data))

    def test_it_goes_out_and_comes_in_with_its_picture_and_title(self):
        package, _ = self.taken(self.TEXTS)
        card = self.library.card(package.skill_id)
        red, blue = card.add(card_module.drawn_anew(picture()), card_module.drawn_anew(picture((30, 30, 220))))
        self.library.show(package.skill_id, "朋友聊天", red)
        name, data = self.library.handed_on(package.skill_id, "給阿明的/口播", blue)
        self.assertEqual(name, "給阿明的 口播.clipenstyle")
        with zipfile.ZipFile(io.BytesIO(data)) as file:
            self.assertEqual(
                file.namelist(), ["SKILL.md", "card.json", "clipen.json", "picture.jpg", "references/pacing.md"]
            )
        # What is changed for the file stays with the file.
        self.assertEqual((self.library.title(package), card.read()["picture"]), ("朋友聊天", red))
        # Here it is the same template, whatever it is called and shown by.
        self.assertEqual((self.library.take_in_file(data)[1], len(self.library.list())), (True, 1))
        self.assertEqual((self.library.title(package), card.read()["picture"]), ("朋友聊天", red))
        there = configure_library(self.root / "elsewhere" / "skills")
        brought, known = there.take_in_file(data)
        self.assertEqual((known, there.title(brought), brought.ignored), (False, "給阿明的/口播", ()))
        shown = there.card(brought.skill_id)
        with Image.open(shown.path(shown.read()["picture"])) as seen:
            self.assertEqual((seen.size, seen.getpixel((9, 9))[2] > 200), ((640, 360), True))
        listed = next(s for s in list_skills() if s["skill_id"] == brought.skill_id)
        self.assertEqual((listed["name"], listed["picture"]), ("給阿明的/口播", shown.read()["picture"]))
        self.assertEqual(get_skill(brought.skill_id)["name"], "給阿明的/口播")
        # And back again from there it is still the one that was here first.
        configure_library(self.root / "data" / "skills")
        self.assertEqual(
            self.library.take_in_file(there.handed_on(brought.skill_id, "又改了", None)[1])[0].skill_id,
            package.skill_id,
        )

    def test_another_title_or_no_picture_leaves_the_style_and_is_no_second_template(self):
        data = a_file(
            {**self.TEXTS, "picture.jpg": picture(), "card.json": json.dumps({"title": "原本的標題"}).encode()}
        )
        package, _ = self.library.take_in_file(data)
        before = {
            p: p.read_bytes()
            for p in (self.root / "data" / "skills" / package.skill_id / package.content_hash[:16]).rglob("*.*")
        }
        self.assertEqual(self.library.title(package), "原本的標題")
        self.library.show(package.skill_id, "  我改的\u202e標題 ", None)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        again, there = self.library.take_in_file(data)
        self.assertEqual(
            (there, self.library.title(again), self.library.card(again.skill_id).read()["picture"]),
            (True, "我改的標題", None),
        )
        self.assertEqual(len(self.library.list()), 1)
        for wrong in ("", "   ", "長" * 65, None, 5):
            with self.assertRaises(ProjectError):
                self.library.show(package.skill_id, wrong, None)
        for wrong in ("../../current.json", "0" * 16 + ".jpg", ["a"], 5):
            with self.assertRaises(ProjectError):
                self.library.show(package.skill_id, "a", wrong)

    def test_no_ai_is_given_the_picture_or_the_title(self):
        package, _ = self.taken(
            {**self.TEXTS, "picture.jpg": picture(), "card.json": json.dumps({"title": "只給人看"}).encode()}
        )
        frozen = get_skill(package.skill_id)
        self.assertFalse(
            [k for k in (*frozen["resources"], *frozen["assets"]) if k.endswith(("picture.jpg", "card.json"))]
        )
        self.assertNotIn("只給人看", json.dumps(frozen["resources"], ensure_ascii=False))

    def test_a_picture_is_drawn_anew_with_nothing_of_its_file(self):
        exif = Image.Exif()
        exif[0x010E] = "SECRET-PLACE"
        exif.get_ifd(0x8825)[1] = "N"
        data = picture(size=(1900, 1000), exif=exif, comment=b"SECRET-NOTE") + b"SECRET-TAIL<?php"
        package, _ = self.taken({**self.TEXTS, "picture.jpg": data})
        card = self.library.card(package.skill_id)
        kept = card.path(card.read()["picture"]).read_bytes()
        self.assertNotIn(b"SECRET", kept)
        with Image.open(io.BytesIO(kept)) as seen:
            self.assertEqual((seen.format, seen.size, dict(seen.getexif())), ("JPEG", (960, 505), {}))

    def test_what_is_no_picture_stays_out_and_the_style_comes_in(self):
        whole = picture()
        cases = {
            "svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="99" height="99"><script>alert(1)</script></svg>',
            "png": picture(kind="PNG"),
            "gif": picture(kind="GIF"),
            "tiff": picture(kind="TIFF"),
            "cut short": whole[: len(whole) // 3],
            "nothing": b"",
            "words": b"not a picture",
            "tiny": picture(size=(4, 4)),
            "too many points": picture(size=(5000, 1000)),
            # A few bytes that say they are 60,000 by 60,000 points.
            "says it is huge": whole.replace(b"\x01\x68\x02\x80", b"\xea\x60\xea\x60"),
        }
        for number, (name, data) in enumerate(cases.items()):
            with self.subTest(name):
                self.assertTrue(name != "says it is huge" or data != whole)
                texts = {**self.TEXTS, "SKILL.md": SKILL_MD.encode() + str(number).encode()}
                package, _ = self.taken({**texts, "picture.jpg": data})
                self.assertEqual(
                    (self.library.card(package.skill_id).read()["picture"], len(package.ignored)), (None, 1)
                )

    def test_one_from_the_computer_may_be_kept_otherwise_but_is_no_drawing(self):
        for name, data in {
            "a.png": picture(kind="PNG"),
            "b.webp": picture(kind="WEBP"),
            "c": picture(size=(3000, 2000)),
        }.items():
            (file := self.root / name).write_bytes(data)
            with Image.open(io.BytesIO(card_module.taken_from(file))) as seen:
                self.assertEqual((seen.format, max(seen.size) <= 960), ("JPEG", True))
        for name, data in {
            "d.svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="99" height="99"/>',
            "e": b"x",
            "f": b"",
        }.items():
            (file := self.root / name).write_bytes(data)
            with self.assertRaises(ProjectError):
                card_module.taken_from(file)

    def test_nothing_of_a_file_lands_elsewhere(self):
        for name in (
            "../out.md",
            "../../data/out.md",
            "/tmp/clipen-out.md",
            "a/../../out.md",
            "C:/out.md",
            "c:out.md",
            "..\\out.md",
            "\\\\host\\out.md",
        ):
            with self.subTest(name):
                (one := zipfile.ZipInfo("x")).filename = name
                one.orig_filename = name
                self.assertIn("別的地方", self.refused_file([*self.TEXTS.items(), (one, b"out")]))
        self.assertEqual([p for p in self.root.rglob("*out.md")], [])
        self.assertFalse(Path("/tmp/clipen-out.md").exists())

    def test_links_and_locks_and_doubles_are_refused(self):
        link = zipfile.ZipInfo("references/more.md")
        link.create_system, link.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
        self.assertIn("捷徑", self.refused_file([*self.TEXTS.items(), (link, b"/etc/hosts")]))
        pipe = zipfile.ZipInfo("references/more.md")
        pipe.create_system, pipe.external_attr = 3, (stat.S_IFIFO | 0o777) << 16
        self.refused_file([*self.TEXTS.items(), (pipe, b"")])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.assertIn("兩次", self.refused_file([*self.TEXTS.items(), ("skill.md", b"other")]))
        locked = bytearray(a_file(self.TEXTS))
        locked[locked.index(b"PK\x01\x02") + 8] |= 1
        self.assertIn("密碼", self.refused_file(bytes(locked)))

    def test_no_more_is_unpacked_than_a_template_may_hold(self):
        bomb = a_file({**self.TEXTS, "references/big.md": b"a" * 300_000_000})
        self.assertLess(len(bomb), 400_000)
        begun = time.monotonic()
        self.assertIn("太大", self.refused_file(bomb))
        # One that says it holds little.
        lies = bytearray(a_file({**self.TEXTS, "references/big.md": b"a" * 50_000_000}))
        at = lies.rindex(b"PK\x01\x02", 0, lies.index(b"references/big.md", lies.index(b"PK\x01\x02")))
        lies[at + 24 : at + 28] = (10).to_bytes(4, "little")
        self.refused_file(bytes(lies))
        many = a_file({**self.TEXTS, **{f"references/{n}.md": b"a" * 250_000 for n in range(60)}})
        self.assertIn("太大", self.refused_file(many))
        self.assertIn("太多", self.refused_file({**self.TEXTS, **{f"references/{n}.md": b"" for n in range(300)}}))
        self.assertIn("太多", self.refused_file({**self.TEXTS, **{f"photos/{n}.jpg": b"" for n in range(1500)}}))
        self.assertIn("太多層", self.refused_file({**self.TEXTS, "a/b/c/d/e/f.md": b"a"}))
        self.assertIn("太大", self.refused_file(b"PK" + b"\0" * one_file.MOST_BYTES))
        self.assertLess(time.monotonic() - begun, 20)

    def test_a_file_that_is_damaged_or_something_else_is_told_in_a_sentence(self):
        whole = a_file({**self.TEXTS, "picture.jpg": picture()})
        cases = [
            b"",
            b"PK",
            b"not a zip",
            picture(),
            whole[: len(whole) // 2],
            whole[40:],
            a_file({}),
            a_file({"a.txt": b"a"}),
        ]
        # Any one byte of it another: it comes in, or it is told; nothing else ever happens.
        for data in cases:
            self.refused_file(data)
        draw = random.Random(5)
        for _ in range(400):
            hurt = bytearray(whole)
            for _ in range(draw.choice((1, 1, 4, 30))):
                hurt[draw.randrange(len(hurt))] = draw.randrange(256)
            try:
                self.library.take_in_file(bytes(hurt))
            except ProjectError as error:
                self.assertLess(len(error.message), 160)

    def test_names_no_system_should_be_given_stay_out(self):
        odd = {
            "references/con.md": b"a",
            "references/a:b.md": b"a",
            "references/end .": b"a",
            "references/what?.md": b"a",
            "references/.hidden.md": b"a",
            "run.sh": b"rm -rf /",
            "__MACOSX/._SKILL.md": b"a",
        }
        package, _ = self.taken({**self.TEXTS, **odd})
        self.assertEqual(
            (sorted(package.resources), len(package.ignored)), (["SKILL.md", "clipen.json", "references/pacing.md"], 6)
        )

    def test_one_that_was_packed_again_in_its_folder_is_the_same(self):
        first, _ = self.taken({**self.TEXTS, "picture.jpg": picture()})
        again, there = self.taken(
            {f"單人口播/{name}": data for name, data in self.TEXTS.items()} | {"__MACOSX/單人口播/._SKILL.md": b"x"}
        )
        self.assertEqual((again.skill_id, there), (first.skill_id, True))
        # Unpacked, it is a folder like the ones that were saved before, and its picture comes along.
        folder = self.root / "unpacked"
        folder.mkdir()
        one_file.unpack(
            a_file(
                {
                    **self.TEXTS,
                    "SKILL.md": SKILL_MD.encode() + b"x",
                    "picture.jpg": picture(),
                    "card.json": b'{"title": "t"}',
                }
            ),
            folder,
        )
        package, _ = self.library.take_in(folder)
        self.assertEqual(
            (
                self.library.title(package),
                package.ignored,
                self.library.card(package.skill_id).read()["picture"] is not None,
            ),
            ("t", (), True),
        )

    def test_a_title_that_is_none_is_not_taken(self):
        for number, said in enumerate(
            (b"[", b"[]", b'{"title": 5}', b'{"title": ""}', b'{"title": "' + b"a" * 99 + b'"}', b"[" * 4000)
        ):
            package, _ = self.taken(
                {**self.TEXTS, "SKILL.md": SKILL_MD.encode() + str(number).encode(), "card.json": said}
            )
            self.assertEqual(len(package.ignored), 1)
            self.assertTrue(self.library.title(package).startswith("單人口播"))

    def test_a_file_has_a_name_any_system_takes(self):
        for title, name in {
            "a/b:c": "a b c",
            "con": "template",
            "..": "template",
            "  ": "template",
            "旅行.": "旅行",
            "a\u0007b": "a b",
        }.items():
            self.assertEqual(one_file.file_name(title), name + ".clipenstyle")

    def test_saved_again_from_its_film_it_is_shown_by_what_is_given_then(self):
        source = write_skill(self.root / "own", clipen=BINDING)
        films = card_module.Card(self.root / "film")
        films.add(card_module.drawn_anew(picture()), card_module.drawn_anew(picture((9, 200, 9))))
        first, second = films.read()["pictures"]
        self.library.import_folder(source, films, "我的口播", first)
        self.library.import_folder(source, films, None, second)
        own = self.library.load("talking-head")
        self.assertEqual(
            (self.library.title(own), self.library.card("talking-head").read()["picture"]), ("單人口播", second)
        )
        # In the earlier way, which has no pictures, it stays as it is shown.
        self.library.import_folder(source)
        self.assertEqual(self.library.card("talking-head").read()["picture"], second)
        self.library.remove("talking-head")
        self.assertEqual(self.library.card("talking-head").read()["pictures"], [])


for name in [n for n in dir(BroughtInTests) if n.startswith("test_")]:
    setattr(HandedOnTests, name, None)  # They are run where they are written.


class CustomSkillProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.library = configure_library(self.root / "data" / "skills")
        self.library.import_folder(write_skill(self.root / "talking", clipen=BINDING))
        self.projects = ProjectRepository(self.root / "projects")
        project = self.projects.create_project("custom-skill", "自訂 Skill")
        source = self.root / "source"
        source.mkdir()
        info = source.stat()
        project = self.projects.set_directory(
            project.project_id,
            "grant-source",
            "a" * 64,
            project.revision,
            DirectoryReference(
                DirectoryRole.SOURCE,
                str(source),
                str(source),
                "原片",
                info.st_dev,
                info.st_ino,
                "2026-10-23T00:00:00+00:00",
            ),
        )
        inventory = InventoryRepository(self.projects)
        run = inventory.create_run(project.project_id, "source-inventory", project.revision)
        inventory.transition(project.project_id, run.run_id, InventoryState.RUNNING, phase="probing")
        inventory.stage_items(
            project.project_id,
            run.run_id,
            (
                AssetCandidate(
                    DirectoryRole.SOURCE,
                    "source.mp4",
                    AssetKind.VIDEO,
                    ItemStatus.USABLE,
                    None,
                    1024,
                    12345,
                    "b" * 64,
                    ProbeStatus.READY,
                    {"duration_seconds": "12"},
                    (
                        MediaStream(
                            0,
                            "video",
                            "h264",
                            {
                                "start_pts": "90000",
                                "duration_ts": "1080000",
                                "time_base": "1/90000",
                                "width": 640,
                                "height": 360,
                            },
                        ),
                    ),
                ),
            ),
        )
        inventory.publish(project.project_id, run.run_id)
        self.project = project
        self.repository = EditAgentRepository(self.projects)
        self.run, _ = self.repository.create_run(
            project.project_id,
            "custom-production",
            production={"skill_id": "talking-head", "intent": "剪成口播短片"},
            max_tool_calls=40,
        )
        self.repository.activate(self.project.project_id, self.run.run_id)

    def tearDown(self):
        configure_library(Path(tempfile.mkdtemp()))
        self.temp.cleanup()


class SkillLibraryApiTests(unittest.TestCase):
    def test_import_uses_the_native_picker_and_reports_ignored_files(self):
        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.projects import ProjectWorkspace

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            configure_library(root / "data" / "skills")
            folder = write_skill(root / "talking", clipen=BINDING, extra={"scripts/run.py": b"print(1)"})
            choices = [folder, None, folder, root / "nowhere"]

            class Picker:
                def choose_folder(self, prompt):
                    return choices.pop(0)

            static = root / "static"
            static.mkdir()
            (static / "index.html").write_text("Clipen")
            workspace = ProjectWorkspace(root / "projects", picker=Picker())
            app = create_app(
                ControllerConfig(static),
                ProviderStatus("Codex", ProviderState.READY, "ready"),
                LocalSessionAuthority(),
                workspace=workspace,
            )

            def request(method, path, payload=None, headers=None):
                return asyncio.run(
                    request_app(
                        app,
                        method,
                        path,
                        headers=headers,
                        body=payload
                        if isinstance(payload, bytes)
                        else b""
                        if payload is None
                        else json.dumps(payload).encode(),
                    )
                )

            _, headers, _ = request(
                "POST",
                "/api/session/connect",
                headers={"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"},
            )
            cookie = headers["set-cookie"].split(";", 1)[0]
            _, _, body = request("GET", "/api/status", headers={"cookie": cookie})
            mutation = {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
                "content-type": "application/json",
                "cookie": cookie,
                "x-clipen-csrf": json.loads(body)["session"]["csrf_token"],
            }
            code, _, body = request(
                "POST", "/api/production/skill-library/commands/import", {"request_id": "import-1"}, mutation
            )
            self.assertEqual(code, 201, body)
            brought = json.loads(body)
            self.assertEqual((brought["there"], brought["told_whole"]), (False, True))
            self.assertEqual(brought["skill"]["left_out"], 2)
            taken = brought["skill"]["skill_id"]
            self.assertNotIn(str(folder), body.decode())
            self.assertEqual(
                request("POST", "/api/production/skill-library/commands/import", {"request_id": "import-2"}, mutation)[
                    0
                ],
                204,
            )
            _, _, body = request("GET", "/api/production/skills", headers={"cookie": cookie})
            ids = [s["skill_id"] for s in json.loads(body)["skills"]]
            self.assertEqual((ids[0], ids[-1]), ("clipen-basic", taken))
            code, _, body = request("GET", f"/api/production/skills/{taken}/document", headers={"cookie": cookie})
            document = json.loads(body)
            self.assertEqual(code, 200)
            self.assertEqual([e["skill_id"] for e in document["chain"]], [taken])
            self.assertIn("用跳剪去掉停頓", document["chain"][0]["content"])
            self.assertIn(f"custom/{taken}/references/pacing.md", document["chain"][0]["references"])
            code, _, body = request(
                "POST", "/api/production/skill-library/commands/import", {"request_id": "import-3"}, mutation
            )
            self.assertEqual((code, json.loads(body)["there"]), (200, True))
            code, _, body = request(
                "POST",
                "/api/production/skill-library/commands/import",
                {"request_id": "import-4"},
                {**mutation, "x-clipen-locale": "en"},
            )
            self.assertEqual((code, json.loads(body)["error"]["message"]), (422, "Choose a template's folder."))
            self.assertEqual(
                request("GET", "/api/production/skills/missing-skill/document", headers={"cookie": cookie})[0], 404
            )
            # The page: how a template is shown, another picture of the person's own, and the one file that goes out and comes in.
            of, change = (
                f"/api/production/skill-library/{taken}/card",
                f"/api/production/skill-library/{taken}/commands/card",
            )
            seen = {"cookie": cookie}
            code, _, body = request("GET", of, headers=seen)
            self.assertEqual(
                (code, json.loads(body)["card"]), (200, {"title": "單人口播", "picture": None, "pictures": []})
            )
            code, _, body = request("POST", of + "/pictures", picture(kind="PNG"), mutation)
            self.assertEqual(code, 201, body)
            name = json.loads(body)["picture"]
            code, _, body = request("POST", change, {"title": "朋友聊天", "picture": name}, mutation)
            self.assertEqual((code, json.loads(body)["card"]["title"]), (200, "朋友聊天"))
            code, headers, body = request("GET", f"{of}/pictures/{name}", headers=seen)
            self.assertEqual((code, headers["content-type"], body[:3]), (200, "image/jpeg", b"\xff\xd8\xff"))
            _, _, body = request("GET", "/api/production/skills", headers=seen)
            listed = json.loads(body)["skills"][-1]
            self.assertEqual((listed["name"], listed["picture"]), ("朋友聊天", name))
            code, headers, handed = request("GET", f"{of}/file?title=%E7%B5%A6%E4%BD%A0&picture={name}", headers=seen)
            self.assertEqual(
                (code, headers["content-disposition"]),
                (200, "attachment; filename*=UTF-8''%E7%B5%A6%E4%BD%A0.clipenstyle"),
            )
            code, _, body = request("POST", "/api/production/skill-library/commands/import-file", handed, mutation)
            self.assertEqual(
                (code, json.loads(body)["there"], json.loads(body)["skill"]["name"]), (200, True, "朋友聊天")
            )
            # Not without the page's own key, nor from another page.
            for wrong in (
                {k: v for k, v in mutation.items() if k != "x-clipen-csrf"},
                {**mutation, "origin": "https://example.com"},
            ):
                for path, sent in (
                    (of + "/pictures", picture()),
                    ("/api/production/skill-library/commands/import-file", handed),
                    (change, {"title": "a", "picture": None}),
                ):
                    self.assertGreaterEqual(request("POST", path, sent, wrong)[0], 400)
            for path in (of, f"{of}/pictures/{name}", f"{of}/file"):
                self.assertGreaterEqual(request("GET", path)[0], 400)
            for wrong in ("card.json", "..%2Fcurrent.json", "%2Fetc%2Fhosts", "0" * 16 + ".jpg"):
                self.assertGreaterEqual(request("GET", f"{of}/pictures/{wrong}", headers=seen)[0], 400)
            self.assertGreaterEqual(
                request("GET", "/api/production/skill-library/..%2F..%2Fx/card", headers=seen)[0], 400
            )
            self.assertEqual(request("GET", "/api/production/skill-library/missing-skill/card", headers=seen)[0], 404)
            code, _, body = request("POST", of + "/pictures", b"<svg/>", {**mutation, "x-clipen-locale": "en"})
            self.assertEqual(code, 422, body)
            self.assertNotRegex(json.loads(body)["error"]["message"], "[\u4e00-\u9fff]")
            self.assertEqual(
                request("POST", "/api/production/skill-library/commands/import-file", b"x" * 9_000_000, mutation)[0],
                422,
            )
            self.assertEqual(
                request("GET", of, headers=seen)[2].count(b"\xe6\x9c\x8b\xe5\x8f\x8b\xe8\x81\x8a\xe5\xa4\xa9"), 1
            )
            code, _, _ = request("POST", f"/api/production/skill-library/{taken}/commands/remove", {}, mutation)
            self.assertEqual(code, 200)
            _, _, body = request("GET", "/api/production/skill-library", headers={"cookie": cookie})
            self.assertEqual(json.loads(body)["skills"], [])
            configure_library(Path(tempfile.mkdtemp()))


if __name__ == "__main__":
    unittest.main()


class SkillCompositionTests(CustomSkillProductionTests):
    """The production core comes first; skills chain after it."""

    def start(self, request_id, **production):
        self.repository.cancel(self.project.project_id, self.run.run_id) if self.repository.get(
            self.project.project_id, self.run.run_id
        ).state in {"queued", "running"} else None
        run, _ = self.repository.create_run(
            self.project.project_id, "composition-" + request_id, production={"intent": "測試組合", **production}
        )
        return run, self.repository.production_session(self.project.project_id, run.run_id)

    def read(self, run):
        """What whoever makes the film is given of the template and the chosen Skills, in their order."""
        from clipen.editing import one_film

        session = self.repository.production_session(self.project.project_id, run.run_id)
        self.repository.cancel(self.project.project_id, run.run_id)
        return "\n\n".join(
            f"{name}\n{text}" for name, text in one_film._Round._skills(SimpleNamespace(session=session))
        )

    def test_catalog_lists_one_genre_twelve_templates_and_custom_skills(self):
        from clipen.skills.catalog import builtin_skills

        templates = len(builtin_skills()[0]["templates"])
        kinds = [s["kind"] for s in list_skills()]
        self.assertEqual((kinds.count("genre"), kinds.count("template"), kinds.count("custom")), (1, templates, 1))

    def test_a_template_skill_can_be_chosen_directly(self):
        run, session = self.start("direct-template", skill_id="clipen-food-review")
        self.assertEqual(session["intent"]["template"]["template_id"], "food-review")
        self.assertEqual(
            (session["skill"]["selected_visual_style_id"], session["skill"]["selected_font_style_id"]),
            ("open", "default"),
        )
        self.assertEqual(
            [e["skill_id"] for e in session["skill"]["skill_chain"]], ["clipen-basic", "clipen-food-review"]
        )
        self.assertIn("美食探店", self.read(run))

    def test_a_skill_extending_the_old_no_template_name_still_loads(self):
        source = write_skill(self.root / "old-style", clipen={"skill_id": "old-style", "extends": "travel-program"})
        self.library.import_folder(source)
        run, session = self.start("renamed", skill_id="old-style")
        self.assertEqual([e["skill_id"] for e in session["skill"]["skill_chain"]], ["clipen-basic", "old-style"])

    def test_a_custom_skill_can_extend_a_built_in_skill(self):
        source = write_skill(self.root / "food-vlog", clipen={"skill_id": "food-vlog", "extends": "clipen-food-review"})
        self.library.import_folder(source)
        run, session = self.start("extends", skill_id="food-vlog")
        self.assertEqual(
            [e["skill_id"] for e in session["skill"]["skill_chain"]],
            ["clipen-basic", "clipen-food-review", "food-vlog"],
        )
        self.assertEqual(session["skill"]["selected_visual_style_id"], "open")
        content = self.read(run)
        self.assertLess(content.index("美食探店"), content.index("用跳剪去掉停頓"))
        with self.assertRaises(ProjectError):
            self.library.import_folder(
                write_skill(self.root / "bad", clipen={"skill_id": "bad-extends", "extends": "clipen-core"})
            )

    def test_editing_skills_stack_on_any_template_and_change_with_a_revision(self):
        paper = "---\nname: 剪紙拼貼\ndescription: 紙片貼在畫面上\n---\n\n可以用手撕紙邊。\n"
        film = "---\nname: 底片質感\ndescription: 顆粒與漏光\n---\n\n可以加一點漏光。\n"
        for folder, skill_md, skill_id in (("paper", paper, "paper-cut"), ("film", film, "film-grain")):
            self.library.import_folder(
                write_skill(
                    self.root / folder,
                    skill_md=skill_md,
                    clipen={"skill_id": skill_id, "kind": "editing", "delivery": ["graphics"]},
                )
            )
        run, session = self.start(
            "editing", template_id="food-review", skill_id="clipen-basic", editing_skill_ids=["paper-cut"]
        )
        chain = session["skill"]["skill_chain"]
        self.assertEqual([e["skill_id"] for e in chain], ["clipen-basic", "clipen-food-review", "paper-cut"])
        self.assertEqual(chain[-1]["kind"], "editing")
        content = self.read(run)
        # The editing Skill comes after the template, so it reads as the more specific word.
        self.assertLess(content.index("美食探店"), content.index("可以用手撕紙邊"))
        # A revision can put another on and take one off; the one kept stays as it was frozen.
        revision = self.repository.current_revision(self.project.project_id, run.run_id)
        self.repository.request_refinement(
            self.project.project_id,
            run.run_id,
            "swap-skills",
            revision.revision_id,
            "換成底片質感",
            editing_skill_ids=["film-grain"],
        )
        session = self.repository.production_session(self.project.project_id, run.run_id)
        self.assertEqual([e["skill_id"] for e in session["skill"]["skill_chain"]][-1:], ["film-grain"])
        self.assertFalse(any(k.startswith("custom/paper-cut/") for k in session["skill"]["resources"]))
        request = session["intent"]["latest_revision_request"]
        self.assertEqual(request["editing_skills"], [{"skill_id": "film-grain", "name": "底片質感", "added": True}])
        self.assertEqual(request["editing_skills_removed"], ["paper-cut"])
        # An editing Skill is not a template, and it cannot pretend to be one.
        with self.assertRaises(ProjectError) as alone:
            get_skill("paper-cut")
        self.assertEqual(alone.exception.code, "editing_skill_not_template")
        with self.assertRaises(ProjectError):
            self.library.import_folder(
                write_skill(
                    self.root / "odd", clipen={"skill_id": "odd-editing", "kind": "editing", "extends": "clipen-basic"}
                )
            )


class ExampleSkillTests(unittest.TestCase):
    """The repository's example skills must stay importable as documented."""

    def test_examples_validate_and_compose(self):
        from clipen.skills.catalog import builtin_skills, compose_custom_skill, design_library

        core, builtin = builtin_skills()
        examples = Path(__file__).resolve().parents[2] / "examples" / "skills"
        design = {**design_library(core), "extends": tuple(builtin)}
        packages = {
            folder.name: load_package(folder, design, reserved_skill_ids(builtin))
            for folder in sorted(examples.iterdir())
            if not folder.name.startswith(".")  # Finder leaves .DS_Store here
        }
        self.assertEqual(sorted(packages), ["food-vlog", "talking-head"])
        for name, package in packages.items():
            with self.subTest(example=name):
                self.assertEqual(package.skill_id, name)
                self.assertEqual(package.ignored, ())
        talking = compose_custom_skill(packages["talking-head"], core, builtin)
        self.assertEqual(talking["default_duration_seconds"], 90)
        food = compose_custom_skill(packages["food-vlog"], core, builtin)
        self.assertEqual(
            [e["skill_id"] for e in food["skill_chain"]], ["clipen-basic", "clipen-food-review", "food-vlog"]
        )
        self.assertEqual(food["selected_visual_style_id"], "open")
