"""How hard an AI thinks: chosen in Clipen it goes before the AI's own settings, and only where its model has that level."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from clipen.providers import account, antigravity, claude, codex
from clipen.providers.model_selection import asked_of, offered, save_effort, selected_effort

MODELS = [
    {"model": "a", "name": "A", "default": True, "default_effort": "medium", "efforts": ["low", "medium", "high", "ultra"]},
    {"model": "b", "name": "B", "default": False, "default_effort": "low", "efforts": ["low"]},
]


class EffortTests(unittest.TestCase):
    def codex(self, own, models=MODELS, **chosen):
        with patch.object(codex, "codex_preferences", return_value=own), patch.object(account, "available_models", return_value=models):
            return asked_of(["codex", *codex.model_config("codex", {}, **chosen)])

    def test_codex_is_started_with_what_was_chosen_and_else_with_its_own_setting(self):
        self.assertEqual(self.codex((None, None)), {"model": None, "effort": None})
        self.assertEqual(self.codex(("a", "low")), {"model": "a", "effort": "low"})
        self.assertEqual(self.codex(("a", "low"), effort="high"), {"model": "a", "effort": "high"})
        self.assertEqual(self.codex((None, None), effort="high"), {"model": None, "effort": "high"})
        # A model without that level goes by the AI's own setting, when it has that one.
        self.assertEqual(self.codex(("a", "low"), model="b", effort="high"), {"model": "b", "effort": "low"})

    def test_a_list_that_does_not_come_does_not_drop_what_was_chosen(self):
        self.assertEqual(self.codex((None, None), models=[], effort="high")["effort"], "high")

    def test_claude_is_started_with_what_was_chosen_and_its_levels_are_read_from_its_help(self):
        with patch.object(claude, "claude_preferences", return_value=("opus", "low")):
            self.assertEqual(asked_of(claude.model_arguments({})), {"model": "opus", "effort": "low"})
            self.assertEqual(asked_of(claude.model_arguments({}, effort="max")), {"model": "opus", "effort": "max"})
        help_text = "  --debug  more\n  --effort <level>  Effort level for the session (low, medium,\n      high, xhigh, max)\n  --model <m>  one\n"
        self.assertEqual(claude.effort_levels(help_text), ["low", "medium", "high", "xhigh", "max"])
        self.assertEqual(claude.effort_levels("  --model <m>  one\n"), [])

    def test_antigravity_names_its_levels_as_models(self):
        models = ["gemini-4-neon-x-high", "gemini-4-neon-low", "gemini-4-pro-high", "other"]
        self.assertEqual(antigravity.effort_names("gemini-4-neon-low", models), {"low": "gemini-4-neon-low", "xhigh": "gemini-4-neon-x-high"})
        self.assertEqual(antigravity.effort_names("other", models), {})
        with patch.object(antigravity, "antigravity_preferences", return_value=("other", "max")):
            self.assertEqual(antigravity.model_arguments({}, model="gemini-4-neon-low"), ("--model", "gemini-4-neon-low"))

    def test_what_is_kept_is_a_level_and_nothing_else(self):
        self.assertEqual(offered(["ultra", "high", "low"]), ["low", "high"])
        with TemporaryDirectory() as home:
            save_effort(Path(home), "codex", "high")
            self.assertEqual(selected_effort(Path(home), "codex"), "high")
            (Path(home) / "codex-effort").write_text("ultra")
            self.assertIsNone(selected_effort(Path(home), "codex"))
            save_effort(Path(home), "codex", None)
            self.assertFalse((Path(home) / "codex-effort").exists())
