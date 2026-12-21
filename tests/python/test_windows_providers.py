"""Codex and Antigravity on Windows: environment, Codex's native binary and sandbox, long prompts.

These run on any system: they switch the providers' Windows paths on with a patch and use
fake CLIs, since the real check of Codex's Windows sandbox only happens on Windows.
"""

import json
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from clipen.providers import ProviderPermissionError, antigravity, codex, windows
from clipen.providers.codex import CodexAttempt, CodexExecAdapter

# Stands in for `codex sandbox ... --cd <workspace> -- findstr /C:canary <file>`: prints the
# file when the sandbox would let it through.
SANDBOX_FAKE = r"""
import pathlib
import sys

arguments = sys.argv[1:]
log = pathlib.Path(__file__).with_suffix(".log")
with log.open("a", encoding="utf-8") as stream:
    stream.write(repr(arguments) + "\n")
workspace = pathlib.Path(arguments[arguments.index("--cd") + 1])
target = pathlib.Path(arguments[-1])
if MODE == "confines" and not target.is_relative_to(workspace):
    print("FINDSTR: Cannot open " + str(target), file=sys.stderr)
    raise SystemExit(1)
if MODE == "broken":
    raise SystemExit(1)
print(target.read_text(encoding="utf-8").strip())
"""


class WindowsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.addCleanup(self.temporary.cleanup)

    def fake(self, name: str, body: str) -> Path:
        path = self.root / name
        path.write_text("#!/usr/bin/env python3\n" + textwrap.dedent(body), encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path


class EnvironmentTests(unittest.TestCase):
    source = {
        "PATH": r"C:\Windows\System32",
        "SystemRoot": r"C:\Windows",
        "USERPROFILE": r"C:\Users\gman",
        "LOCALAPPDATA": r"C:\Users\gman\AppData\Local",
        "APPDATA": r"C:\Users\gman\AppData\Roaming",
        "TEMP": r"C:\Users\gman\AppData\Local\Temp",
        "OPENAI_SECRET": "do-not-pass",
    }

    def test_windows_keeps_what_the_cli_needs_and_nothing_else(self) -> None:
        with mock.patch.object(codex, "_WINDOWS", True):
            environment = codex._provider_environment(self.source)
        for key in ("PATH", "SystemRoot", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP"):
            self.assertEqual(environment[key], self.source[key])
        self.assertNotIn("OPENAI_SECRET", environment)

    def test_other_systems_keep_their_short_list(self) -> None:
        with mock.patch.object(codex, "_WINDOWS", False):
            environment = codex._provider_environment(self.source)
        self.assertEqual(set(environment) - {"CLICOLOR", "NO_COLOR"}, {"PATH"})

    def test_home_is_the_user_profile_on_windows(self) -> None:
        with mock.patch.object(codex, "_WINDOWS", True):
            self.assertEqual(codex.user_home(self.source), Path(r"C:\Users\gman"))
            self.assertEqual(codex.user_home({**self.source, "HOME": "/h"}), Path("/h"))
        with mock.patch.object(codex, "_WINDOWS", False):
            self.assertIsNone(codex.user_home(self.source))

    def test_antigravity_reads_its_settings_from_the_user_profile(self) -> None:
        with tempfile.TemporaryDirectory() as profile:
            settings = Path(profile) / ".gemini" / "antigravity-cli" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({"model": "gemini-3-pro", "effort": "high"}), encoding="utf-8")
            with mock.patch.object(codex, "_WINDOWS", True):
                self.assertEqual(
                    antigravity.antigravity_preferences({"USERPROFILE": profile}), ("gemini-3-pro", "high")
                )


class PermissionProfileTests(unittest.TestCase):
    def test_windows_profile_names_the_sandbox_and_denies_its_temporary_folders(self) -> None:
        source = {"TEMP": r"C:\Users\gman\AppData\Local\Temp", "SYSTEMROOT": r"C:\Windows"}
        with mock.patch.dict(codex.os.environ, source, clear=True):
            config = codex._permission_config(Path("/work/attempt"), Path("/data/temp"), "mxc")
        text = "\n".join(config)
        self.assertEqual(config[:2], ("-c", 'windows.sandbox="mxc"'))
        self.assertIn('"/data/temp/**"="deny"', text)
        self.assertIn('"C:/Windows/Temp/**"="deny"', text)
        self.assertNotIn("/tmp/**", text)
        self.assertNotIn("/usr/bin", text)
        self.assertIn("System32", text)

    def test_posix_profile_is_unchanged(self) -> None:
        config = codex._permission_config(Path("/work/attempt"), Path("/data/temp"))
        text = "\n".join(config)
        self.assertNotIn("windows.sandbox", text)
        self.assertIn('"/tmp/**"="deny"', text)
        self.assertEqual(config[-1], 'shell_environment_policy.set={PATH="/usr/bin:/bin",LANG="C"}')


class NativeCodexTests(WindowsTestCase):
    def layout(self, package_path: Path) -> tuple[Path, Path]:
        shim = self.root / "npm" / "codex.cmd"
        shim.parent.mkdir(parents=True, exist_ok=True)
        shim.write_text("@node codex.js %*", encoding="utf-8")
        executable = package_path / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b"MZ")
        return shim, executable

    def test_npm_shim_is_replaced_by_the_bundled_executable(self) -> None:
        nested = (
            self.root / "npm" / "node_modules" / "@openai" / "codex" / "node_modules" / "@openai" / "codex-win32-x64"
        )
        shim, executable = self.layout(nested)
        self.assertEqual(windows.native_codex(shim, "AMD64"), executable)

    def test_hoisted_platform_package_is_found_too(self) -> None:
        shim, executable = self.layout(self.root / "npm" / "node_modules" / "@openai" / "codex-win32-x64")
        self.assertEqual(windows.native_codex(shim, "AMD64"), executable)

    def test_an_executable_or_unknown_layout_is_kept(self) -> None:
        standalone = self.root / "codex.exe"
        standalone.write_bytes(b"MZ")
        self.assertEqual(windows.native_codex(standalone, "AMD64"), standalone)
        shim = self.root / "codex.cmd"
        shim.write_text("", encoding="utf-8")
        self.assertEqual(windows.native_codex(shim, "AMD64"), shim)
        self.assertEqual(windows.native_codex(shim, "SPARC"), shim)


class WindowsSandboxTests(WindowsTestCase):
    def setUp(self) -> None:
        super().setUp()
        codex._WINDOWS_SANDBOX.clear()
        self.addCleanup(codex._WINDOWS_SANDBOX.clear)
        self.attempts = self.root / "attempts"
        self.attempts.mkdir()
        windows_mode = mock.patch.object(codex, "_WINDOWS", True)
        windows_mode.start()
        self.addCleanup(windows_mode.stop)

    def sandbox(self, mode: str) -> Path:
        fake = self.fake(f"codex-{mode}", f"MODE = {mode!r}\n" + SANDBOX_FAKE)
        # Windows cannot start a script by its first line, so the fake runs through Python.
        run = codex.subprocess.run

        def through_python(command, *args, **kwargs):
            if command[0] == str(fake):
                command = (sys.executable, *command)
            return run(command, *args, **kwargs)

        patch = mock.patch.object(codex.subprocess, "run", side_effect=through_python)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def test_canary_passes_only_when_files_outside_the_attempt_stay_unreadable(self) -> None:
        environment = {"SYSTEMROOT": r"C:\Windows"}
        self.assertTrue(codex._windows_canary(self.sandbox("confines"), environment, self.attempts, "mxc"))
        self.assertFalse(codex._windows_canary(self.sandbox("reads-all"), environment, self.attempts, "mxc"))
        self.assertFalse(codex._windows_canary(self.sandbox("broken"), environment, self.attempts, "mxc"))

    def test_canary_runs_findstr_under_the_named_sandbox(self) -> None:
        binary = self.sandbox("confines")
        codex._windows_canary(binary, {"SYSTEMROOT": r"C:\Windows"}, self.attempts, "mxc")
        calls = binary.with_suffix(".log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 3)
        first = eval(calls[0])  # noqa: S307 - our own fake's repr of its arguments
        self.assertEqual(first[:3], ["sandbox", "-c", 'windows.sandbox="mxc"'])
        self.assertEqual(first[-3:-1], [str(Path(r"C:\Windows") / "System32" / "findstr.exe"), "/C:canary"])

    def test_mxc_is_tried_first_and_elevated_only_after_its_setup(self) -> None:
        home = self.root / "codex-home"
        environment = {"CODEX_HOME": str(home)}
        tried = []

        def canary(binary, environment, attempt_root, sandbox):
            tried.append(sandbox)
            return sandbox == "elevated"

        with mock.patch.object(codex, "_windows_canary", side_effect=canary):
            self.assertIsNone(codex.windows_sandbox(Path("codex.exe"), environment, self.attempts))
            self.assertEqual(tried, ["mxc"])
            (home / ".sandbox-secrets").mkdir(parents=True)
            # Remembered until the next probe asks again.
            self.assertIsNone(codex.windows_sandbox(Path("codex.exe"), environment, self.attempts))
            self.assertEqual(
                codex.windows_sandbox(Path("codex.exe"), environment, self.attempts, refresh=True), "elevated"
            )
            self.assertEqual(tried, ["mxc", "mxc", "elevated"])

    def test_attempts_are_refused_without_a_confining_sandbox(self) -> None:
        with mock.patch.object(codex, "_windows_canary", return_value=False):
            with self.assertRaises(ProviderPermissionError):
                codex.confining_windows_sandbox(Path("codex.exe"), {}, self.attempts)
        with mock.patch.object(codex, "_WINDOWS", False):
            self.assertIsNone(codex.confining_windows_sandbox(Path("codex.exe"), {}, self.attempts))

    def test_exec_command_names_the_chosen_sandbox(self) -> None:
        workspace = self.attempts / "attempt"
        workspace.mkdir()
        schema = workspace / "output.schema.json"
        schema.write_text(json.dumps({"type": "object"}), encoding="utf-8")
        binary = self.fake("codex.exe", "print('codex-cli fake-1')\n")
        with mock.patch.object(codex, "_windows_canary", return_value=True):
            adapter = CodexExecAdapter(self.attempts, binary, environment={})
            command = adapter.command(
                CodexAttempt("attempt-1", workspace, schema, "Plan it."), workspace / "provider-output-attempt-1.json"
            )
        self.assertIn('windows.sandbox="mxc"', command)


class LongPromptTests(unittest.TestCase):
    def test_a_prompt_too_long_for_windows_goes_through_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            prompt_file = Path(directory) / "prompt.md"
            prompt = "字" * 40_000
            with mock.patch.object(antigravity, "_WINDOWS", True):
                argument = antigravity.print_argument(
                    prompt, ("agy.exe", "--output-format", "stream-json"), prompt_file
                )
                self.assertEqual(antigravity.print_argument("short", ("agy.exe",), prompt_file), "--print=short")
            self.assertTrue(argument.startswith("--print="))
            self.assertIn(str(prompt_file), argument)
            self.assertLess(len(argument), 400)
            self.assertEqual(prompt_file.read_text(encoding="utf-8"), prompt)

    def test_other_systems_pass_the_prompt_as_is(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            prompt_file = Path(directory) / "prompt.md"
            with mock.patch.object(antigravity, "_WINDOWS", False):
                argument = antigravity.print_argument("x" * 40_000, ("agy",), prompt_file)
            self.assertEqual(argument, "--print=" + "x" * 40_000)
            self.assertFalse(prompt_file.exists())


class TerminateTreeTests(unittest.TestCase):
    def test_taskkill_stops_the_whole_tree(self) -> None:
        with mock.patch.object(windows.subprocess, "run") as run:
            windows.terminate_tree(4321, {"SYSTEMROOT": r"C:\Windows"})
        command = run.call_args.args[0]
        self.assertEqual(command[0], str(Path(r"C:\Windows") / "System32" / "taskkill.exe"))
        self.assertEqual(command[1:], ("/PID", "4321", "/T", "/F"))


if __name__ == "__main__":
    unittest.main()
