"""From the press of the button to the film and its change, through everything that is between on a person's computer: the AI's program is
a program, which starts Clipen's tools as another and speaks with them. Only what it says was decided before. Every other test of a film
puts something in the place of the program, and so did not see that none could be started on Windows."""

import json
import sys
import unittest
from pathlib import Path

import test_one_film

import clipen
from clipen.editing.coordinator import EditAgentCoordinator
from clipen.editing.one_film import OneFilm
from clipen.providers.claude import ClaudeExecAdapter

SOURCE = Path(clipen.__file__).resolve().parents[1]
PROGRAM = """
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
asked = sys.stdin.buffer.read().decode("utf-8")
calls = json.loads((here / "calls.json").read_text(encoding="utf-8"))
say = lambda told: (sys.stdout.buffer.write(json.dumps(told, ensure_ascii=False).encode("utf-8") + b"\\n"), sys.stdout.buffer.flush())
say({"type": "system", "subtype": "init", "model": "stand-in-1"})
server = json.loads(sys.argv[sys.argv.index("--mcp-config") + 1])["mcpServers"]["clipen"]
tools = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={**os.environ, "PYTHONPATH": SOURCE})
def ask(number, method, **told):
    tools.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": told}).encode() + b"\\n")
    tools.stdin.flush()
    return json.loads(tools.stdout.readline())
told = [ask(0, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "stand-in", "version": "1"})]
told += [ask(n, "tools/call", name=name, arguments=arguments) for n, (name, arguments) in enumerate(calls, 1)]
tools.stdin.close()
tools.wait(60)
(here / "told.json").write_text(json.dumps({"asked": asked, "told": told, "left": tools.returncode}, ensure_ascii=False), encoding="utf-8")
say({"type": "result", "subtype": "success", "is_error": False, "result": "{}", "usage": {"input_tokens": 90, "cache_read_input_tokens": 70, "output_tokens": 8}})
"""
WORDS = (
    '<film size="1920x1080" fps="30"><style>.t{position:absolute;left:100px;top:200px;margin:0;font:700 90px/1.2 sans-serif;color:#fff}</style>\n'
    '<shot name="a" clip="c1" seconds="0.5"><layer name="title"><h1 class="t">東京散步「1」</h1></layer></shot>\n<shot name="b" clip="c2" seconds="0.5"/></film>'
)


class WholeTurnTests(unittest.TestCase):
    checked, ended, start, refine = (getattr(test_one_film.OneFilmTests, name) for name in ("checked", "ended", "start", "refine"))

    def setUp(self):
        test_one_film.OneFilmTests.setUp(self)

    def opened(self):
        program = self.attempts.parent / "程式 1" / "claude.py"
        program.parent.mkdir()
        program.write_text(PROGRAM.replace("SOURCE", repr(str(SOURCE))), encoding="utf-8")
        self.program = program

        class Started(ClaudeExecAdapter):
            def command(self, attempt, output_path):
                return sys.executable, "-X", "utf8", str(program), *super().command(attempt, output_path)[1:]

        made = EditAgentCoordinator(
            self.repository, self.attempts, provider_id="claude", films=lambda provider: OneFilm(self.repository, self.attempts, provider, adapter_factory=lambda root: Started(root, binary=sys.executable))
        )
        self.addCleanup(made.close)
        return made

    def says(self, *calls):
        (self.program.parent / "calls.json").write_text(json.dumps(calls, ensure_ascii=False), encoding="utf-8")

    def told(self, run):
        told = json.loads((self.program.parent / "told.json").read_text(encoding="utf-8"))
        self.assertEqual((run.state, run.error_code), ("succeeded", None), told)
        self.assertEqual(([one for one in told["told"] if "error" in one or one["result"].get("isError")], told["left"]), ([], 0), json.dumps(told["told"][1:], ensure_ascii=False)[-900:])
        return told

    def test_a_film_is_made_and_changed(self):
        self.says(("see_footage", {}), ("write_film", {"film": WORDS}), test_one_film.DONE)
        run = self.start(intent="剪一支「紅藍」的片 🙂")
        told = self.told(run)
        self.assertIn("剪一支「紅藍」的片 🙂", told["asked"])
        self.assertIn("東京散步「1」", (self.projects.root / self.project / "agent-production" / run.run_id / "onefilm" / "film.html").read_text(encoding="utf-8"))
        # Nothing of the turn stays behind.
        self.assertEqual([p.name for p in self.attempts.iterdir() if p.name.startswith("film_")], [])

        self.says(("change_film", {"changes": [{"find": 'name="b" clip="c2" seconds="0.5"', "replace": 'name="b" clip="c2" seconds="0.8"'}]}), test_one_film.DONE)
        run = self.refine(run, "第二顆長一點")
        self.told(run)
        self.assertEqual(sum(i.duration_frames for i in self.repository.current_revision(self.project, run.run_id).timeline.tracks[0].items), 39)


if __name__ == "__main__":
    unittest.main()
