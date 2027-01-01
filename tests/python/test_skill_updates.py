"""A small file renews the built-in Skills' texts without a new Clipen."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen import trial
from clipen.projects import ProjectError
from clipen.skills import catalog, configure_library, get_skill, updates
from clipen.skills.catalog import skill_text, with_current_core

WORDS = "editing-skills/place-words/SKILL.md"
NEXT = "9.0.1"


def renewed(path=WORDS, more="\n\n## 新的一段\n\n先問這句話是誰說的。\n", **said):
    said = {"name": "字卡判斷", "version": NEXT, "notes": "字先看感覺", **said}
    return updates.build({path: updates.built_in()[path] + more}, **said)


def signed(text, **changes):
    """The same file with something else in it, put together again as a whole."""
    document = {**json.loads(text), **changes}
    document.pop("sha256")
    return json.dumps({**document, "sha256": updates._digest(document)}, ensure_ascii=False)


class SkillUpdateTests(unittest.TestCase):
    def setUp(self):
        """What only a test version does is tried as one, whatever number this Clipen bears; each says itself where it is one that is out."""
        self.enterContext(patch.object(trial, "TRIAL", True))
        before = catalog._library
        self.addCleanup(setattr, catalog, "_library", before)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        configure_library(self.root / "skills")

    def refused(self, code, text):
        with self.assertRaises(ProjectError) as caught:
            catalog.updates().apply(text)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        self.assertEqual(catalog.updates().status()["using"], "built_in")
        return caught.exception.message

    def test_a_new_film_reads_the_update_and_one_press_goes_back(self):
        plain = get_skill()
        status = catalog.updates().apply(renewed())
        self.assertEqual((status["using"], status["update"]["version"]), ("update", NEXT))
        self.assertEqual(status["update"]["changes"], ["放字"])
        film = get_skill()
        self.assertIn("先問這句話是誰說的", film["resources"][WORDS])
        self.assertEqual(film["core"]["update"], {"name": "字卡判斷", "version": NEXT})
        self.assertNotEqual(film["core"]["content_hash"], plain["core"]["content_hash"])
        # A template gets it as well.
        self.assertIn("先問這句話是誰說的", get_skill("clipen-travel-vlog")["resources"][WORDS])
        back = catalog.updates().use("built_in")
        self.assertEqual((back["using"], back["can_use_update"]), ("built_in", True))
        self.assertEqual(get_skill()["resources"], plain["resources"])
        self.assertEqual(catalog.updates().use("update")["using"], "update")

    def test_a_film_already_started_keeps_the_skills_it_started_with(self):
        before = get_skill()
        catalog.updates().apply(renewed())
        self.assertIs(with_current_core(before), before)
        during = get_skill()
        self.assertIn("先問這句話是誰說的", skill_text(during, WORDS))
        catalog.updates().use("built_in")
        self.assertIs(with_current_core(during), during)
        self.assertIn("先問這句話是誰說的", skill_text(during, WORDS))
        self.assertNotIn("先問這句話是誰說的", skill_text(before, WORDS))

    def test_a_newer_clipen_puts_an_old_update_aside_and_says_so(self):
        catalog.updates().apply(renewed())
        film = get_skill()
        newer = {**updates.built_in(), WORDS: updates.built_in()[WORDS] + "\n更好的內建說明。\n"}
        for cached in (updates._checked_once, updates.built_in_hash):
            cached.cache_clear()
            self.addCleanup(cached.cache_clear)
        with patch.object(updates, "built_in", lambda: newer):
            status = catalog.updates().status()
            self.assertEqual((status["using"], status["can_use_update"]), ("built_in", False))
            self.assertIn("內建的比較新", status["set_aside"])
            self.assertEqual(status["update"]["name"], "字卡判斷")
            self.assertNotIn("先問這句話是誰說的", get_skill()["resources"][WORDS])
            with self.assertRaises(ProjectError):
                catalog.updates().use("update")
            # A film made before the new Clipen follows its built-in Skills from its next change, as before.
            self.assertNotIn("update", with_current_core(film)["core"])

    def test_what_does_not_fit_is_refused_with_the_reason(self):
        good = renewed()
        self.refused("skill_update_invalid", "")
        self.refused("skill_update_invalid", '{"some": "json"}')
        self.refused("skill_update_damaged", good.replace("先問這句話是誰說的", "先問這句話是誰寫的"))
        self.refused("skill_update_damaged", signed(good, extra=1))
        self.refused("skill_update_too_new", signed(good, format_version=2))
        self.refused("skill_update_older", signed(good, version="1.0.0"))
        self.assertIn(
            "要先更新 Clipen",
            self.refused(
                "skill_update_other_version", signed(good, made_for={"version": "99.0.0", "content_hash": "x"})
            ),
        )
        self.assertIn(
            "render_hologram",
            self.refused(
                "skill_update_unknown_tool",
                signed(good, files={WORDS: updates.built_in()[WORDS] + "\n用 `render_hologram`。"}),
            ),
        )
        self.refused(
            "skill_update_unknown_tool",
            signed(good, files={WORDS: updates.built_in()[WORDS] + "\n先讀 editing-skills/nowhere/SKILL.md。"}),
        )

    def test_it_can_only_bring_words_to_read(self):
        good = renewed()
        for path in (
            "run.py",
            "manifest.json",
            "../../app.py",
            "editing-skills/new/SKILL.md",
            "editing-skills/place-words/a.sh",
        ):
            with self.subTest(path):
                self.refused("skill_update_not_text", signed(good, files={path: "x"}))
        self.refused("skill_update_not_text", signed(good, files={WORDS: "a\x00b"}))

    def test_the_lines_no_film_may_cross_cannot_be_taken_out(self):
        core = updates.built_in()["SKILL.md"]
        lines = updates.lines_never_crossed(core)
        self.assertIn("不捏造", lines)
        self.assertIn("字幕不漏字", lines)
        good = renewed()
        for changed in (core.replace(lines, ""), core.replace("不捏造來源沒有的事實", "可以補上來源沒有的事實")):
            self.assertIn(
                "不能做的事", self.refused("skill_update_crosses_line", signed(good, files={"SKILL.md": changed}))
            )
        # The rest of the core may change.
        catalog.updates().apply(signed(good, files={"SKILL.md": core + "\n多一句說明。\n"}))

    def test_a_touched_or_broken_kept_file_falls_back_to_the_built_in_skills(self):
        catalog.updates().apply(renewed())
        kept = self.root / "skill-updates" / "current.json"
        for text in ("{", json.dumps({"using": True, "text": "壞掉"})):
            kept.write_text(text, encoding="utf-8")
            self.assertNotIn("update", get_skill()["core"])
            self.assertEqual(catalog.updates().status()["using"], "built_in")

    def test_a_clipen_that_is_out_takes_none_and_reads_its_own_again(self):
        plain = get_skill()
        catalog.updates().apply(renewed())
        film, kept = get_skill(), (self.root / "skill-updates" / "current.json").read_bytes()
        with patch.object(trial, "TRIAL", False):
            self.assertEqual(get_skill()["resources"], plain["resources"])
            self.assertNotIn("update", get_skill()["core"])
            # A film begun with the update goes on with the built-in Skills; one without it stays as it is.
            self.assertEqual(with_current_core(film)["resources"], plain["resources"])
            self.assertNotIn("update", with_current_core(film)["core"])
            self.assertIs(with_current_core(plain), plain)
            for refused in (lambda: catalog.updates().apply(renewed()), lambda: catalog.updates().use("update"), catalog.updates().status):
                with self.assertRaises(ProjectError) as caught:
                    refused()
                self.assertEqual((caught.exception.code, caught.exception.status_code), ("only_in_a_trial", 404))
        self.assertEqual((self.root / "skill-updates" / "current.json").read_bytes(), kept)


if __name__ == "__main__":
    unittest.main()
