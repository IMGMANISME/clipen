"""What a person can do while no AI can be used, and how Clipen notices that one can."""

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen import places
from clipen.controller import ProviderState, ProviderStatus
from clipen.controller.standing import Standing, next_step
from clipen.i18n import speaking
from clipen.projects import ProjectError
from clipen.providers.antigravity import signed_in_quietly


def said(state, provider="claude", name="Claude"):
    return ProviderStatus(name, state, "需要先完成 Claude Code 登入", provider)


OUT, IN, GONE = said(ProviderState.LOGIN_REQUIRED), said(ProviderState.READY), said(ProviderState.UNAVAILABLE)


class StandingTests(unittest.TestCase):
    def standing(self, first, *then):
        self.asked, self.heard, then = [], [], list(then)
        return Standing(first, lambda provider: (self.asked.append(provider), then.pop(0))[1], self.heard.append)

    def test_signing_in_while_clipen_is_open_is_noticed_without_restarting(self):
        standing = self.standing(OUT, IN)
        with mock.patch("shutil.which", return_value="/usr/bin/claude"):
            self.assertIs(standing.look(), IN)
        self.assertTrue(standing.ready())
        self.assertEqual(self.heard, [IN])

    def test_it_is_not_asked_all_the_time_nor_once_it_can_be_used(self):
        standing = self.standing(OUT, OUT)
        with mock.patch("shutil.which", return_value="/usr/bin/claude"):
            standing.look(), standing.look()
            self.assertEqual(len(self.asked), 1)
            self.standing(IN).look()
        self.assertEqual(self.asked, [])

    def test_a_program_that_is_still_not_there_is_not_started(self):
        standing = self.standing(GONE)
        with mock.patch("shutil.which", return_value=None):
            self.assertIs(standing.look(), GONE)
        self.assertEqual(self.asked, [])

    def test_whoever_asks_the_ai_gets_the_reason_and_the_next_step(self):
        with mock.patch.object(places, "desktop_app", return_value=False), self.assertRaises(ProjectError) as caught:
            self.standing(OUT, OUT).need()
        self.assertEqual((caught.exception.code, caught.exception.status_code), ("provider_not_ready", 503))
        self.assertIn("claude auth login", caught.exception.message)
        # Signed in since the last look: it simply goes on.
        self.standing(OUT, IN).need()

    def test_an_ai_picked_during_a_slow_look_is_not_overwritten(self):
        other = said(ProviderState.READY, "codex", "Codex")
        standing = Standing(OUT, lambda provider: (standing.use(other), GONE)[1], lambda status: self.fail("nothing of the one before is told"))
        self.assertIs(standing.look(surely=True), other)

    def test_every_state_says_what_to_do_in_both_languages(self):
        for desktop in (True, False):
            for provider, name in (("claude", "Claude"), ("codex", "Codex"), ("antigravity", "Antigravity")):
                for state in ProviderState:
                    for language in ("zh-TW", "en"):
                        with self.subTest(desktop=desktop, provider=provider, state=state, language=language):
                            with mock.patch.object(places, "desktop_app", return_value=desktop), speaking(language):
                                words = next_step(said(state, provider, name))
                            self.assertEqual(words == "", state is ProviderState.READY)
                            if words:
                                self.assertIn("匯出" if language == "zh-TW" else "export", words)
                                self.assertEqual(any("一" <= letter <= "鿿" for letter in words), language == "zh-TW")

    @unittest.skipIf(os.name == "nt", "a shell script stands in for the program")
    def test_antigravity_is_only_asked_itself_and_an_older_one_not_at_all(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "agy"
            for told, code, expected in (("  login   Sign in", 0, True), ("  login   Sign in", 1, False), ("  usage", 0, False)):
                program.write_text(f'#!/bin/sh\n[ "$1" = --help ] && {{ echo "{told}"; exit 0; }}\n[ "$1 $2" = "login --status" ] && exit {code}\nexit 9\n')
                program.chmod(program.stat().st_mode | stat.S_IXUSR)
                self.assertIs(signed_in_quietly(program), expected)


class UsualFoldersTests(unittest.TestCase):
    def test_what_the_person_set_comes_first_and_nothing_is_there_twice(self):
        first = places.usual_program_folders()[0]
        path = places.with_usual_program_folders(os.pathsep.join(["/mine", first]))
        entries = path.split(os.pathsep)
        self.assertEqual(entries[:2], ["/mine", first])
        self.assertEqual(len(entries), len(set(entries)))


if __name__ == "__main__":
    unittest.main()
