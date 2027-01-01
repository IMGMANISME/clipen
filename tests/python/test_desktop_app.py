"""The desktop app's copy of Clipen: its own data folder, no browser and no `clipen` command, and a server that
ends when the app does. The same program without the app's mark behaves as npm's."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "clipen"


class DesktopAppTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name).resolve() / "ClipenApp"
        self.program = self.data / "app" / "1.2.3"
        shutil.copytree(
            SOURCE, self.program / "src" / "clipen", ignore=shutil.ignore_patterns("__pycache__", "*.ttf", "assets")
        )
        (self.program / ".clipen-desktop").write_text("1.2.3\n", encoding="utf-8")

    def run_python(self, code: str, **options) -> str:
        environment = {key: value for key, value in os.environ.items() if key != "PLAYWRIGHT_BROWSERS_PATH"}
        environment["PYTHONPATH"] = str(self.program / "src")
        return subprocess.run(
            [sys.executable, "-c", code],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
            **options,
        ).stdout.strip()

    def test_its_data_is_its_own(self) -> None:
        code = (
            "import json, os; from pathlib import Path; from clipen import places; print(json.dumps(["
            "places.desktop_app(), str(places.data_root()), str(places.browser_cache(Path.home())),"
            "os.environ.get('PLAYWRIGHT_BROWSERS_PATH')]))"
        )
        browsers = str(self.data / "browsers")
        self.assertEqual(json.loads(self.run_python(code)), [True, str(self.data), browsers, browsers])
        (self.program / ".clipen-desktop").unlink()
        desktop, data, cache, environment = json.loads(self.run_python(code))
        self.assertFalse(desktop)
        self.assertNotEqual(data, str(self.data))
        self.assertNotEqual(cache, browsers)
        self.assertIsNone(environment)

    def test_it_adds_no_command(self) -> None:
        code = "from clipen import bootstrap; print(bootstrap._command_supported())"
        self.assertEqual(self.run_python(code), "False")

    def test_it_never_offers_the_npm_update(self) -> None:
        code = (
            "from clipen import bootstrap, updates; bootstrap._latest_version = lambda: '99.0.0';"
            "updates._read = lambda url: {}; print(updates._check()['update_available'])"
        )
        self.assertEqual(self.run_python(code), "False")
        (self.program / ".clipen-desktop").unlink()
        self.assertEqual(self.run_python(code), "True")

    def test_a_model_picked_with_another_ai_is_saved_by_its_server(self) -> None:
        code = (
            "import json, os, sys, tempfile; from pathlib import Path; from clipen.controller import server;"
            "from clipen.providers.model_selection import selected_model; root = Path(tempfile.mkdtemp()); seen = []\n"
            "for value in ('gpt-5.6-sol', None, '../bad name', ''):\n"
            "    if value is not None: os.environ[server.APP_MODEL] = value\n"
            "    server._take_app_model('codex', root); seen.append(selected_model(root, 'codex'))\n"
            "print(json.dumps([seen, server.APP_MODEL in os.environ]))"
        )
        kept = "gpt-5.6-sol"
        self.assertEqual(json.loads(self.run_python(code)), [[kept, kept, kept, None], False])

    def test_the_server_stops_when_the_app_closes(self) -> None:
        # The programs Clipen starts must not get the app's pipe as their own input.
        code = (
            "import subprocess, sys, threading\n"
            "from clipen.controller.server import _stop_when_app_closes\n"
            "stopped = threading.Event()\n"
            "_stop_when_app_closes(stopped.set)\n"
            "child = subprocess.run([sys.executable, '-c', 'import sys; print(len(sys.stdin.read()))'], stdout=subprocess.PIPE, timeout=20)\n"
            "print(child.stdout.decode().strip(), stopped.is_set(), flush=True)\n"
            "print(stopped.wait(20), flush=True)\n"
        )
        environment = {**os.environ, "PYTHONPATH": str(self.program / "src")}
        with subprocess.Popen(
            [sys.executable, "-c", code], env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as process:
            self.assertEqual(process.stdout.readline().strip(), "0 False")
            process.stdin.close()
            self.assertEqual(process.stdout.readline().strip(), "True")
            self.assertEqual(process.wait(20), 0)


if __name__ == "__main__":
    unittest.main()
