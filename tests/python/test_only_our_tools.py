"""Whoever makes a film has the tools of its table and nothing else: no shell, no files, no web, no server of the person's."""

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from clipen.onefilm import turn
from clipen.onefilm.server import FilmMcpServer
from clipen.onefilm.table import NAMES
from clipen.providers.antigravity import _DENY_EXEC_TOOLS, AntigravityExecAdapter
from clipen.providers.claude import ClaudeExecAdapter
from clipen.providers.codex import CodexExecAdapter


class OnlyOurToolsTests(unittest.TestCase):
    def command(self, kind):
        """(the command an AI is started with to make a film, its folder): what turn.ask() really asks for, never run."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "attempts").mkdir()
        program = root / "ai"
        program.write_text("#!/bin/sh\nexit 0\n")
        program.chmod(0o755)
        adapter = kind(root / "attempts", binary=program, environment={"PATH": "/usr/bin:/bin", "HOME": str(root)})
        found = []

        def execute(attempt, cancel=None):
            command = adapter.command(attempt, attempt.workspace / "out.json")
            servers = attempt.workspace / ".agents" / "mcp_config.json"
            found.append((attempt, command, json.loads(servers.read_text()) if servers.is_file() else None))
            return SimpleNamespace(usage=None)

        kept = {}
        job = SimpleNamespace(folder=root, said={"language": "zh-TW"}, read=lambda name: kept.get(name, ""), keep=kept.__setitem__)
        with patch.object(adapter, "execute", execute), patch.object(turn, "prompt", return_value="剪一支片"):
            turn.ask(job, adapter, second=False)
        attempt, command, servers = found[0]
        self.assertEqual(attempt.server_tools, NAMES)
        self.assertFalse(attempt.web_search)
        return attempt, command, servers

    def test_what_an_ai_reads_names_nothing_that_is_not_there(self):
        """Every built-in text that reaches an AI speaks only of tools and settings it has: one it looks for in vain costs the person quota."""
        from clipen.editing import style_study
        from clipen.editing.one_film import _Round
        from clipen.skills.catalog import _files, _root, builtin_skills, builtin_text, get_skill

        texts = {folder + name: builtin_text(folder + name) for folder in ("one-film/", "reference-film/") for name in _files(_root(), folder) if name.endswith(".md")}
        texts["editing-skills/hear-the-song/search.md"] = builtin_text("editing-skills/hear-the-song/search.md")
        for skill_id in builtin_skills()[1]:
            told = _Round._skills(SimpleNamespace(session={"skill": get_skill(skill_id)}))
            texts |= {f"{skill_id}: {name}": text for name, text in told}
        told = {
            "film": {"seconds": 15.0, "width": 1280, "height": 720, "fps": 24.0},
            "pace": {"shots": 5, "most_between": [2, 3], "straight_cuts": 4, "slow_joins": 0, "usual_seconds": 2, "first_share": 0.4, "first_seconds": 6, "last_seconds": 2},
            "camera": {"usual_moves": 1, "first_moves": 1},
            "picture": {"empty": 0.5, "empty_top": 0.5},
            "shots": [],
        }
        learnt = {"name": "安靜", "summary": "慢", "rules": [{"topic": "joins", "do": "直接切", "why": "", "source": "seen"}]} | {k: [] for k in ("must", "avoid", "drawn", "needs", "unknown")}
        texts["a style learnt from a film"] = style_study.skill_files("film_" + "0" * 32, told, learnt, "close")["SKILL.md"]
        self.assertGreater(len(texts), 18)
        # Where the tools, what they answer, and the film's own language are written.
        source = Path(style_study.__file__).parent.parent
        written = [*(source / "onefilm").glob("*.py"), *(source / "post").glob("*.py"), *(source / "analysis").glob("*.py")]
        written += [source / "editing" / f"{name}.py" for name in ("style_study", "film_style", "music_scout", "music_hunt")] + [source / "finishing" / "music_sites.py"]
        name = re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![A-Za-z0-9_])")
        there = {*NAMES} | {n for file in written for n in name.findall(file.read_text(encoding="utf-8"))}
        self.assertNotIn("render_preview", there)
        for where, text in texts.items():
            with self.subTest(text=where):
                self.assertEqual(sorted({*name.findall(text)} - there), [])

    def test_claude(self):
        attempt, command, _ = self.command(ClaudeExecAdapter)
        after = {flag: command[command.index(flag) + 1] for flag in ("--tools", "--allowedTools", "--mcp-config", "--permission-mode", "--setting-sources")}
        self.assertEqual(after["--tools"], "")
        self.assertEqual(after["--allowedTools"].split(","), [f"mcp__clipen__{name}" for name in NAMES])
        self.assertEqual((after["--permission-mode"], after["--setting-sources"]), ("dontAsk", "project"))
        self.assertEqual(json.loads(after["--mcp-config"]), {"mcpServers": {"clipen": {"type": "stdio", "command": attempt.server[0], "args": list(attempt.server[1:])}}})
        self.assertEqual([command.count(flag) for flag in ("--tools", "--allowedTools", "--mcp-config", "--strict-mcp-config", "--disable-slash-commands")], [1] * 5)
        self.assertFalse([part for part in command if "bypass" in part.lower() or part.startswith(("--add-dir", "--dangerously"))])

    def test_codex(self):
        attempt, command, _ = self.command(CodexExecAdapter)
        for flag in ("--ignore-user-config", "--ignore-rules", "--strict-config", "--ephemeral"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--ask-for-approval") + 1], "never")
        settings = dict(command[n + 1].split("=", 1) for n, part in enumerate(command) if part == "-c")
        self.assertEqual({name.split(".")[1] for name in settings if name.startswith("mcp_servers.")}, {"clipen"})
        self.assertEqual(json.loads(settings["mcp_servers.clipen.enabled_tools"]), list(NAMES))
        self.assertEqual([json.loads(settings["mcp_servers.clipen.command"]), *json.loads(settings["mcp_servers.clipen.args"])], list(attempt.server))
        # Its own shell reads the attempt's empty folder, writes nowhere and reaches no network.
        profile = json.loads(settings["default_permissions"])
        self.assertEqual(settings[f"permissions.{profile}.network.enabled"], "false")
        self.assertEqual(settings["web_search"], '"disabled"')
        self.assertNotIn('"write"', settings[f"permissions.{profile}.filesystem"])
        self.assertIn('"/tmp/**"="deny"', settings[f"permissions.{profile}.filesystem"])
        self.assertEqual(settings[f"permissions.{profile}.workspace_roots"], f'{{"{attempt.workspace.resolve()}"=true}}')
        self.assertFalse([part for part in command if "bypass" in part or part in ("--full-auto", "--sandbox", "--search")])

    def test_antigravity(self):
        attempt, command, servers = self.command(AntigravityExecAdapter)
        self.assertEqual(command.count("--settings"), 1)
        permissions = json.loads(command[command.index("--settings") + 1])["permissions"]
        self.assertLessEqual(set(_DENY_EXEC_TOOLS), set(permissions["deny"]))
        self.assertEqual(permissions["allow"], [f"read_file({attempt.workspace.resolve()})", "mcp(clipen/*)"])
        for tool in ("run_command", "write_to_file", "search_web", "read_url_content", "browser_subagent", "invoke_subagent"):
            self.assertIn(f"{tool}(*)", permissions["deny"])
        self.assertEqual(servers, {"mcpServers": {"clipen": {"command": attempt.server[0], "args": list(attempt.server[1:])}}})
        self.assertFalse([part for part in command if part.startswith("--dangerously")])

    def test_the_server_itself_answers_to_no_other_name(self):
        asked = []
        server = FilmMcpServer(SimpleNamespace(call=lambda name, arguments: asked.append(name)))
        ask = lambda method, **params: server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})  # noqa: E731
        ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "x", "version": "1"})
        server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual([tool["name"] for tool in ask("tools/list")["result"]["tools"]], list(NAMES))
        for name in ("run_command", "production_run_together", "finish_edit", "export_edit"):
            self.assertIn("error", ask("tools/call", name=name, arguments={}))
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
