"""On a Mac the system keeps the AI's program from the footage; where it cannot, the person is told and the AI still works."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipen import originals
from clipen.editing import one_film
from clipen.providers import footage_guard

# What sandbox-exec does of these rules, as far as the test of them goes: the last folder denied is made one nobody writes to.
STANDS_IN = """#!/bin/sh
folder=$(printf '%s\\n' "$2" | sed -n 's/^(deny file-write\\* (subpath "\\(.*\\)"))$/\\1/p' | tail -1)
shift 2
exec {python} - "$folder" "$@" <<'PY'
import os, subprocess, sys
folder, *command = sys.argv[1:]
held = {{f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)}} if {keeps} else None
done = subprocess.run(command)
if held is not None:
    for f in os.listdir(folder):
        os.remove(os.path.join(folder, f))
    for f, data in held.items():
        open(os.path.join(folder, f), "wb").write(data)
sys.exit(done.returncode)
PY
"""


class FootageGuardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.footage = self.root / "毛片 1"
        self.footage.mkdir()
        self.enterContext(mock.patch.object(originals, "places", lambda: ([str(self.footage)], [])))
        self.enterContext(mock.patch.object(footage_guard.sys, "platform", "darwin"))
        self.enterContext(mock.patch.object(footage_guard, "SANDBOX", str(self.root / "sandbox-exec")))
        footage_guard._holds.cache_clear()
        self.addCleanup(footage_guard._holds.cache_clear)

    def stands_in(self, keeps):
        path = self.root / "sandbox-exec"
        path.write_text(STANDS_IN.format(python=sys.executable, keeps=keeps))
        path.chmod(0o755)

    def test_claude_and_gemini_start_inside_it_and_codex_with_its_own(self):
        self.stands_in(True)
        for provider in ("claude", "antigravity"):
            self.assertIs(footage_guard.holds(provider), True)
            program, flag, rules, *command = footage_guard.around(provider, ("agy", "--x"))
            self.assertEqual((program, flag, command), (footage_guard.SANDBOX, "-p", ["agy", "--x"]))
            self.assertIn(f'(deny file-write* (subpath "{self.footage}"))', rules)
        self.assertIsNone(footage_guard.holds("codex"))
        self.assertEqual(footage_guard.around("codex", ("codex",)), ("codex",))
        self.assertEqual(list(self.footage.iterdir()), [])

    def test_where_it_does_not_hold_the_ai_works_and_the_person_is_told(self):
        for how in ("not there", "lets everything through", "refuses to start"):
            with self.subTest(how):
                footage_guard._holds.cache_clear()
                if how != "not there":
                    self.stands_in(False)
                if how == "refuses to start":
                    (self.root / "sandbox-exec").write_text("#!/bin/sh\nexit 71\n")
                with mock.patch.object(footage_guard.errorlog, "note") as noted:
                    self.assertIs(footage_guard.holds("claude"), False)
                    self.assertEqual(footage_guard.around("claude", ("claude", "-p")), ("claude", "-p"))
                self.assertEqual(noted.call_count, 1)
        self.assertIn("沒有開成", one_film.guarded(False, True)[0])
        self.assertIn("沒變", one_film.guarded(False, True)[0])
        self.assertEqual(one_film.guarded(True, True), [])
        self.assertEqual(one_film.guarded(None, True), [])
        # Footage that changed meanwhile is said whatever held.
        self.assertIn("請先檢查原檔", one_film.guarded(True, False)[0])

    def test_no_guard_is_promised_elsewhere(self):
        with mock.patch.object(footage_guard.sys, "platform", "win32"):
            self.assertIsNone(footage_guard.holds("claude"))
            self.assertEqual(footage_guard.around("claude", ("claude",)), ("claude",))

    def test_the_rules(self):
        said = footage_guard.profile(["/Volumes/SSD/東京 \"1\""], ["/Users/a/.clipen"], "/Users/a").splitlines()
        self.assertEqual(said, [
            "(version 1)", "(allow default)", '(deny file-write* (subpath "/Volumes/SSD/東京 \\"1\\""))',
            '(deny file-write-unlink (literal "/Volumes"))', '(deny file-write-unlink (literal "/Volumes/SSD"))',
        ])  # fmt: skip
        # Footage chosen as the whole home folder: the AI keeps its own records, and Clipen its own folder.
        said = footage_guard.profile(["/Users/a.b"], ["/Users/a.b/Movies/Clipen"], "/Users/a.b").splitlines()
        self.assertGreater(said.index('(allow file-write* (regex #"^/Users/a\\.b/[.]"))'), said.index('(deny file-write* (subpath "/Users/a.b"))'))
        self.assertIn('(allow file-write* (subpath "/Users/a.b/Movies/Clipen"))', said)

    def test_gemini_reads_the_footage_and_clipens_own_and_nothing_else_of_the_person(self):
        home = self.root / "me"
        for folder in ("Library/Application Support/Clipen", ".gemini", "bin", "Documents"):
            (home / folder).mkdir(parents=True)
        data = home / "Library/Application Support/Clipen"
        self.stands_in(True)
        own = [str(home / "Library"), str(home / ".local"), str(home / "作品")]
        with (
            mock.patch.object(footage_guard.Path, "home", lambda: home),
            mock.patch.object(footage_guard.places, "data_root", lambda: data),
            mock.patch.object(originals, "places", lambda: ([str(self.footage)], own)),
            mock.patch.object(footage_guard, "_reads_only", return_value=True) as tried,
        ):
            *_, rules, program = footage_guard.around("antigravity", (str(home / "bin/agy"),))
            self.assertEqual(tried.call_args.args, (rules, program))
            told = [r for r in rules.splitlines() if "file-read-data" in r]
            allowed = {r.split('"')[1] for r in told if r.startswith("(allow")}
            # The later rule wins: refused first, then what is allowed, then the keys of the Clipen that is open.
            self.assertEqual(told[0], f'(deny file-read-data (subpath "{home}"))')
            self.assertEqual(told[-1], f'(deny file-read-data (subpath "{data}/workspace-instances"))')
            self.assertLessEqual({str(self.footage), str(data), str(home / "作品"), str(home / ".gemini"), str(home / "bin")}, allowed)
            self.assertFalse(allowed & {str(home), str(home / "Library"), str(home / ".local"), str(home / "Documents")})
            self.assertIn(f'(deny file-write* (subpath "{self.footage}"))', rules)
            # Claude is started without a tool that reads.
            self.assertNotIn("file-read-data", footage_guard.around("claude", ("claude",))[2])
            tried.return_value = False
            self.assertNotIn("file-read-data", footage_guard.around("antigravity", (str(home / "bin/agy"),))[2])

    def test_every_start_of_an_ai_passes_here(self):
        import clipen.providers

        for name in ("codex.py",):
            text = (Path(clipen.providers.__file__).parent / name).read_text(encoding="utf-8")
            self.assertEqual(text.count("subprocess.Popen(\n"), text.count("footage_guard.around(self.provider_id, command)"), name)


if __name__ == "__main__":
    unittest.main()
