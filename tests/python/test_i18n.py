import ast
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen import i18n
from clipen.locale_en import MESSAGES
from clipen.projects import ProjectError

SOURCE = Path(__file__).resolve().parents[2] / "src" / "clipen"
CJK = re.compile(r"[一-鿿]")
# The DaVinci Resolve export is hidden for now; its messages follow when it returns.
UNTRANSLATED = {"editing/resolve_export.py", "editing/resolve_titles.py"}


def raised_messages():
    for path in sorted(SOURCE.rglob("*.py")):
        relative = path.relative_to(SOURCE).as_posix()
        if relative in UNTRANSLATED:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and len(node.args) >= 2):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            message = node.args[1]
            if name == "ProjectError" and isinstance(message, ast.Constant) and CJK.search(str(message.value)):
                yield relative, message.value


class LanguageTest(unittest.TestCase):
    def test_every_raised_message_has_english(self):
        missing = sorted({f"{path}: {message}" for path, message in raised_messages() if message not in MESSAGES})
        self.assertEqual(missing, [])

    def test_english_never_keeps_chinese(self):
        self.assertEqual(
            [english for english in MESSAGES.values() if CJK.search(english.replace("Clipen 匯出", ""))], []
        )

    def test_errors_read_in_the_language_of_whoever_reads_them(self):
        error = ProjectError("project_not_found", "找不到這個作品。")
        self.assertEqual(error.message, "找不到這個作品。")
        with i18n.speaking("en"):
            self.assertEqual(error.message, "Project not found.")
        # A message without English stays readable rather than empty.
        with i18n.speaking("en"):
            self.assertEqual(ProjectError("x", "未翻譯").message, "未翻譯")

    def test_language_names_read_loosely(self):
        for value, expected in (
            ("zh_TW.UTF-8", "zh-TW"),
            ("zh-Hant-TW", "zh-TW"),
            ("en-TW", "en"),
            ("fr", None),
            (None, None),
        ):
            self.assertEqual(i18n.normalize(value), expected)

    def test_the_system_language_follows_the_override_then_the_saved_choice(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(i18n, "data_root", return_value=Path(directory)),
        ):
            with mock.patch.dict(os.environ, {"CLIPEN_LANG": "en"}):
                self.assertEqual(i18n.system_language(), "en")
            i18n.save_language("zh-TW")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CLIPEN_LANG", None)
                self.assertEqual(i18n.system_language(), "zh-TW")
            i18n.save_language(None)
            self.assertIsNone(i18n.saved_language())

    def test_library_code_speaks_chinese_unless_asked(self):
        self.assertEqual(i18n.current(), "zh-TW")
        with i18n.speaking("en"):
            self.assertEqual(i18n.tr("中", "English"), "English")
        self.assertEqual(i18n.tr("中", "English"), "中")

    def test_messages_with_numbers_keep_their_numbers(self):
        with i18n.speaking("en"):
            self.assertEqual(i18n.tr("製作畫面效果 3/12"), "Drawing custom graphic 3/12")

    def test_an_english_session_asks_the_ai_to_write_english(self):
        from clipen.providers import editing_agent

        for prompt in (editing_agent._PRODUCTION_PROMPT, editing_agent._NEW_FILM_PROMPT):
            english = editing_agent._in_english(prompt)
            self.assertNotIn("Traditional Chinese", english)
            self.assertIn("The person reads English", english)
        designer = editing_agent._in_english(editing_agent._DESIGNER_PROMPT)
        self.assertNotIn("Traditional Chinese", designer)
        self.assertIn("The person reads English", designer)
        arguments = editing_agent.mcp_server_arguments(Path("/projects"), "project", "run", None, "en")
        self.assertEqual(arguments[-2:], ["--language", "en"])
        self.assertNotIn("--language", editing_agent.mcp_server_arguments(Path("/projects"), "project", "run", None))

    def test_chinese_brief_stays_traditional_chinese_even_under_english_ui(self):
        from clipen.editing.agent_repository import _has_cjk

        self.assertTrue(_has_cjk("剪一支東京旅遊 vlog"))
        self.assertFalse(_has_cjk("Edit a Tokyo travel vlog"))

    def test_clipen_language_saves_the_choice_and_auto_forgets_it(self):
        from clipen import bootstrap

        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(i18n, "data_root", return_value=Path(directory)),
        ):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CLIPEN_LANG", None)
                self.assertEqual(bootstrap.main(Path(directory), ["language", "en"]), 0)
                self.assertEqual(i18n.saved_language(), "en")
                self.assertEqual(bootstrap.main(Path(directory), ["language", "auto"]), 0)
                self.assertIsNone(i18n.saved_language())
                self.assertEqual(bootstrap.main(Path(directory), ["language", "fr"]), 2)


if __name__ == "__main__":
    unittest.main()
