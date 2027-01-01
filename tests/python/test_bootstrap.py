import io
import json
import re
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import clipen.bootstrap as bootstrap
from clipen.asr_release import MAC_RELEASE, MODEL_NAME, WINDOWS_CPU_RELEASE, WINDOWS_GPU_RELEASE, GpuCheck


class TTYInput(io.StringIO):
    def isatty(self) -> bool:
        return True


class TTYOutput(io.StringIO):
    def isatty(self) -> bool:
        return True


class BootstrapTests(unittest.TestCase):
    def setUp(self) -> None:
        # Entry points speak the system language; these tests read the Chinese text.
        language = mock.patch.dict("os.environ", {"CLIPEN_LANG": "zh-TW"})
        language.start()
        self.addCleanup(language.stop)
        # The Mac running the tests may lack ffmpeg; setup must not fetch it here.
        has_ffmpeg = mock.patch("clipen.own_ffmpeg.needed", return_value=False)
        has_ffmpeg.start()
        self.addCleanup(has_ffmpeg.stop)
        # Nor download the headless Chromium; ChromeSetupTests covers that.
        has_chrome = mock.patch("clipen.bootstrap._chrome_ready", return_value=True)
        has_chrome.start()
        self.addCleanup(has_chrome.stop)
        # The disk running the tests may be small; the space check has its own tests.
        roomy = mock.patch("clipen.bootstrap.shutil.disk_usage", return_value=mock.Mock(free=50_000_000_000))
        roomy.start()
        self.addCleanup(roomy.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = self.root / "repo"
        (self.repo / "requirements").mkdir(parents=True)
        (self.repo / "pyproject.toml").write_text("[project]\nname='clipen'\n", encoding="utf-8")
        (self.repo / "requirements" / "runtime.txt").write_text("starlette==1.6.0\n", encoding="utf-8")
        (self.repo / "requirements" / "asr-runtime.txt").write_text("mlx-whisper==0.4.3\n", encoding="utf-8")
        launcher = self.repo / "clipen"
        launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        launcher.chmod(0o755)
        self.data = self.root / "data"
        self.home = self.root / "home"
        self.home.mkdir()
        self.environment = {"SHELL": "/bin/zsh", "PATH": "/usr/bin:/bin"}

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_fingerprint_changes_with_runtime_contract(self) -> None:
        first = bootstrap.runtime_fingerprint(self.repo)
        (self.repo / "requirements" / "runtime.txt").write_text("starlette==1.5.1\n", encoding="utf-8")
        second = bootstrap.runtime_fingerprint(self.repo)
        self.assertNotEqual(first, second)

    def project_version(self, version: str) -> None:
        (self.repo / "pyproject.toml").write_text(f"[project]\nname='clipen'\nversion='{version}'\n", encoding="utf-8")

    def ready_runtime(self, fingerprint: str, version: str | None = None) -> Path:
        runtime = self.data / "runtimes" / fingerprint
        python = bootstrap.runtime_python(runtime)
        python.parent.mkdir(parents=True)
        python.write_text("#!/bin/sh\n", encoding="utf-8")
        python.chmod(0o700)
        (runtime / "clipen-runtime.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "fingerprint": fingerprint,
                    "repo_root": str(self.repo.resolve()),
                }
            ),
            encoding="utf-8",
        )
        if version is not None:
            packages = (
                runtime
                / "lib"
                / f"python{bootstrap.sys.version_info.major}.{bootstrap.sys.version_info.minor}"
                / "site-packages"
            )
            (packages / f"clipen-{version}.dist-info").mkdir(parents=True)
        return runtime

    def test_fingerprint_ignores_only_the_project_version(self) -> None:
        self.project_version("0.0.0")
        old = bootstrap._runtime_fingerprint(self.repo, project_version=None)
        self.project_version("1.0.0")
        self.assertEqual(bootstrap.runtime_fingerprint(self.repo), old)
        for change in (
            "dependencies=['other==2.0.0']\n",
            "requires-python='>=3.11'\n",
            "[build-system]\nrequires=['setuptools==85.0.0']\n",
            "[tool.setuptools]\npackages=['different']\n",
            "[tool.other]\nversion='2.0.0'\n",
        ):
            with self.subTest(change=change):
                self.project_version("1.0.0")
                with (self.repo / "pyproject.toml").open("a") as output:
                    output.write(change)
                self.assertNotEqual(bootstrap.runtime_fingerprint(self.repo), old)

    def test_a_runtime_built_on_another_python_is_not_reused(self) -> None:
        first = bootstrap.runtime_fingerprint(self.repo)
        with mock.patch.object(bootstrap.sys, "base_prefix", str(self.root / "someone-elses-pyenv")):
            self.assertNotEqual(bootstrap.runtime_fingerprint(self.repo), first)

    def test_installing_packages_leaves_the_persons_pip_cache_alone(self) -> None:
        with mock.patch.object(bootstrap.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            bootstrap._run_logged(("pip", "install"), cwd=self.root, log=io.StringIO())
        environment = run.call_args.kwargs["env"]
        self.assertEqual((environment["PIP_NO_CACHE_DIR"], environment["PYTHONNOUSERSITE"]), ("1", "1"))

    def test_fingerprint_still_tracks_asr_requirements_and_bootstrap_tools(self) -> None:
        first = bootstrap.runtime_fingerprint(self.repo)
        with mock.patch("clipen.bootstrap._PIP_VERSION", "different"):
            self.assertNotEqual(bootstrap.runtime_fingerprint(self.repo), first)
        (self.repo / "requirements" / "asr-runtime.txt").write_text("different==1.0.0\n")
        self.assertNotEqual(bootstrap.runtime_fingerprint(self.repo), first)

    def test_version_normalization_preserves_quotes_comments_and_multiline_values(self) -> None:
        for quote in (b"'", b'"'):
            with self.subTest(quote=quote):
                contents = b"[project]\r\n  version = " + quote + b"1.0.0" + quote + b" # release\r\n"
                self.assertEqual(
                    bootstrap._replace_project_version(contents, b"0.0.0"), contents.replace(b"1.0.0", b"0.0.0")
                )
        for quote in (b"'''", b'"""'):
            with self.subTest(multiline=quote):
                contents = (
                    b"[project]\nversion='1.0.0'\ndescription="
                    + quote
                    + b"\nversion='inside'\n[tool.other]\n"
                    + quote
                    + b"\n[tool.other]\nversion='real-tool'\n"
                )
                expected = contents.replace(b"version='1.0.0'", b"version='0.0.0'")
                self.assertEqual(bootstrap._replace_project_version(contents, b"0.0.0"), expected)
                # A fake project table inside a tool string must not be normalized.
                contents = b"[tool.other]\nvalue=" + quote + b"\n[project]\nversion='inside'\n" + quote + b"\n"
                self.assertEqual(bootstrap._replace_project_version(contents, b"0.0.0"), contents)

    def test_development_runtime_survives_release_bump_in_all_entry_points(self) -> None:
        self.project_version("0.0.0")
        fingerprint = bootstrap._runtime_fingerprint(self.repo, project_version=None)
        runtime = self.ready_runtime(fingerprint)
        self.project_version("1.0.0")
        with (
            mock.patch("clipen.bootstrap.quick_release_is_ready", return_value=True),
            mock.patch("clipen.bootstrap._command_is_ready", return_value=True),
            mock.patch("clipen.bootstrap._confirm_setup") as confirm,
            mock.patch("clipen.bootstrap._install_runtime") as install,
            mock.patch("clipen.bootstrap._install_asr_bundle") as asr,
        ):
            self.assertEqual(bootstrap.completed_runtime(self.repo, data_root=self.data), runtime)
            self.assertEqual(bootstrap.ensure_runtime(self.repo, data_root=self.data, stdin=io.StringIO()), runtime)
            self.assertEqual(
                bootstrap.ensure_installation(self.repo, data_root=self.data, stdin=io.StringIO()), runtime
            )
        confirm.assert_not_called()
        install.assert_not_called()
        asr.assert_not_called()

    def test_legacy_nonzero_version_runtime_is_reused_without_rewriting_receipt(self) -> None:
        self.project_version("0.9.0")
        fingerprint = bootstrap._runtime_fingerprint(self.repo, project_version=None)
        runtime = self.ready_runtime(fingerprint, "0.9.0")
        receipt = (runtime / "clipen-runtime.json").read_bytes()
        self.project_version("1.0.0")
        with (
            mock.patch("clipen.bootstrap.quick_release_is_ready", return_value=True),
            mock.patch("clipen.bootstrap._command_is_ready", return_value=True),
            mock.patch("clipen.bootstrap._confirm_setup") as confirm,
            mock.patch("clipen.bootstrap._install_runtime") as install,
        ):
            self.assertEqual(bootstrap.completed_runtime(self.repo, data_root=self.data), runtime)
            self.assertEqual(bootstrap.ensure_runtime(self.repo, data_root=self.data, stdin=io.StringIO()), runtime)
            self.assertEqual(
                bootstrap.ensure_installation(self.repo, data_root=self.data, stdin=io.StringIO()), runtime
            )
        confirm.assert_not_called()
        install.assert_not_called()
        self.assertEqual((runtime / "clipen-runtime.json").read_bytes(), receipt)
        self.assertFalse((self.data / "runtimes" / bootstrap.runtime_fingerprint(self.repo)).exists())

    def test_legacy_runtime_with_different_dependencies_is_not_reused(self) -> None:
        self.project_version("0.9.0")
        fingerprint = bootstrap._runtime_fingerprint(self.repo, project_version=None)
        self.ready_runtime(fingerprint, "0.9.0")
        self.project_version("1.0.0")
        (self.repo / "requirements" / "runtime.txt").write_text("starlette==different\n")
        with self.assertRaisesRegex(bootstrap.BootstrapError, "尚未完成安裝"):
            bootstrap.completed_runtime(self.repo, data_root=self.data)

    def test_legacy_runtime_rejects_foreign_receipt_and_symlinked_metadata(self) -> None:
        self.project_version("0.9.0")
        fingerprint = bootstrap._runtime_fingerprint(self.repo, project_version=None)
        runtime = self.ready_runtime(fingerprint, "0.9.0")
        self.project_version("1.0.0")
        receipt = runtime / "clipen-runtime.json"
        value = json.loads(receipt.read_text())
        receipt.write_text(json.dumps({**value, "repo_root": str(self.root / "other")}))
        self.assertIsNone(bootstrap._ready_runtime(runtime.parent, bootstrap.runtime_fingerprint(self.repo), self.repo))
        receipt.write_text(json.dumps(value))
        metadata = next(runtime.glob("lib/python*/site-packages/clipen-*.dist-info"))
        metadata.rmdir()
        metadata.symlink_to(self.repo, target_is_directory=True)
        self.assertIsNone(bootstrap._ready_runtime(runtime.parent, bootstrap.runtime_fingerprint(self.repo), self.repo))

    def test_missing_asr_still_requires_setup_even_when_core_runtime_can_be_reused(self) -> None:
        self.project_version("0.0.0")
        fingerprint = bootstrap._runtime_fingerprint(self.repo, project_version=None)
        self.ready_runtime(fingerprint)
        self.project_version("1.0.0")
        with (
            mock.patch("clipen.bootstrap.quick_release_is_ready", return_value=False),
            self.assertRaisesRegex(bootstrap.BootstrapError, "尚未完成安裝"),
        ):
            bootstrap.completed_runtime(self.repo, data_root=self.data)

    def test_declining_first_setup_leaves_no_runtime(self) -> None:
        output = io.StringIO()
        runtime = bootstrap.ensure_runtime(
            self.repo,
            data_root=self.data,
            stdin=TTYInput("n\n"),
            stdout=output,
        )
        self.assertIsNone(runtime)
        self.assertIn("已取消", output.getvalue())
        self.assertEqual(list((self.data / "runtimes").glob("[0-9a-f]*")), [])

    def test_noninteractive_first_setup_fails_closed(self) -> None:
        with self.assertRaises(bootstrap.BootstrapError):
            bootstrap.ensure_runtime(
                self.repo,
                data_root=self.data,
                stdin=io.StringIO(),
                stdout=io.StringIO(),
            )

    def test_yes_agrees_up_front_without_a_terminal(self) -> None:
        output = io.StringIO()
        with mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: "1"}):
            self.assertTrue(bootstrap._confirm_setup(io.StringIO(), output))
        self.assertIn("需要下載約", output.getvalue())
        self.assertIn("已用 --yes 同意安裝", output.getvalue())
        self.assertNotIn("[Y/n]", output.getvalue())

    def test_only_an_explicit_yes_agrees(self) -> None:
        for value in ("", "0", "true"):
            with self.subTest(value=value), mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: value}):
                with self.assertRaisesRegex(bootstrap.BootstrapError, "--yes"):
                    bootstrap._confirm_setup(io.StringIO(), io.StringIO())

    def test_too_little_disk_space_stops_before_anything_is_downloaded(self) -> None:
        installs = []
        with (
            mock.patch("clipen.bootstrap.shutil.disk_usage", return_value=mock.Mock(free=1_500_000_000)),
            mock.patch("clipen.bootstrap._install_runtime", side_effect=lambda *args: installs.append(args)),
            mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: "1"}),
        ):
            with self.assertRaises(bootstrap.BootstrapError) as raised:
                bootstrap.ensure_runtime(self.repo, data_root=self.data, stdin=io.StringIO(), stdout=io.StringIO())
        self.assertIn("4.0 GB", str(raised.exception))
        self.assertIn("目前剩 1.5 GB", str(raised.exception))
        self.assertIn("還差 2.5 GB", str(raised.exception))
        self.assertEqual(installs, [])
        self.assertEqual([p.name for p in (self.data / "runtimes").iterdir()], [".bootstrap.lock"])

    def test_free_space_covers_the_speech_recognition_being_set_up(self) -> None:
        from clipen import asr_release

        cases = (
            (asr_release.MAC_RELEASE, 4_000_000_000),
            (asr_release.WINDOWS_CPU_RELEASE, 4_000_000_000),
            (asr_release.WINDOWS_GPU_RELEASE, asr_release.WINDOWS_GPU_RELEASE.installed_bytes + 1_000_000_000),
        )
        for release, need in cases:
            with (
                self.subTest(device=release.device),
                mock.patch("clipen.bootstrap._speech_release", return_value=release),
                mock.patch("clipen.bootstrap._speech_device_line", return_value=None),
                mock.patch("clipen.bootstrap.shutil.disk_usage", return_value=mock.Mock(free=need - 1)),
                mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: "1"}),
            ):
                with self.assertRaisesRegex(bootstrap.BootstrapError, "硬碟空間不夠"):
                    bootstrap._confirm_setup(io.StringIO(), io.StringIO(), asr_root=self.data / "asr")
            with (
                self.subTest(device=release.device, enough=True),
                mock.patch("clipen.bootstrap._speech_release", return_value=release),
                mock.patch("clipen.bootstrap._speech_device_line", return_value=None),
                mock.patch("clipen.bootstrap.shutil.disk_usage", return_value=mock.Mock(free=need)),
                mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: "1"}),
            ):
                self.assertTrue(bootstrap._confirm_setup(io.StringIO(), io.StringIO(), asr_root=self.data / "asr"))

    def test_yes_finishes_a_first_install_and_its_command_without_a_terminal(self) -> None:
        def fake_install(staging: Path, repo: Path, fingerprint: str, log_path: Path, *_) -> None:
            python = bootstrap.runtime_python(staging)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("#!/bin/sh\n", encoding="utf-8")
            python.chmod(0o700)
            receipt = {"schema": 1, "fingerprint": fingerprint, "repo_root": str(repo.resolve())}
            (staging / "clipen-runtime.json").write_text(json.dumps(receipt), encoding="utf-8")
            log_path.write_text("ok", encoding="utf-8")

        output = io.StringIO()
        with (
            mock.patch("clipen.bootstrap.platform.system", return_value="Darwin"),
            mock.patch("clipen.bootstrap.platform.machine", return_value="arm64"),
            mock.patch("clipen.bootstrap._install_runtime", side_effect=fake_install),
            mock.patch("clipen.bootstrap.quick_release_is_ready", side_effect=(False, True)),
            mock.patch("clipen.bootstrap._install_asr_bundle"),
            mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: "1"}),
        ):
            runtime = bootstrap.ensure_installation(
                self.repo,
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=io.StringIO(),
                stdout=output,
            )
        self.assertIsNotNone(runtime)
        self.assertIn(str(self.data / "bin"), (self.home / ".zshrc").read_text(encoding="utf-8"))
        self.assertIn("已新增 clipen 指令", output.getvalue())
        self.assertNotIn("[Y/n]", output.getvalue())

    def test_yes_sets_up_the_command_a_ready_install_still_lacks(self) -> None:
        def ready(*_args, **_kwargs) -> Path:
            return self.root / "runtime"

        common = dict(data_root=self.data, home=self.home, environment=self.environment, stdout=io.StringIO())
        with (
            mock.patch("clipen.bootstrap.platform.system", return_value="Darwin"),
            mock.patch("clipen.bootstrap.platform.machine", return_value="arm64"),
            mock.patch("clipen.bootstrap._ready_runtime", side_effect=ready),
            mock.patch("clipen.bootstrap.quick_release_is_ready", return_value=True),
        ):
            # Without --yes and without a terminal, the PATH line is left alone, as before.
            bootstrap.ensure_installation(self.repo, stdin=io.StringIO(), **common)
            self.assertFalse((self.home / ".zshrc").exists())
            with mock.patch.dict("os.environ", {bootstrap.ASSUME_YES: "1"}):
                bootstrap.ensure_installation(self.repo, stdin=io.StringIO(), **common)
        self.assertIn(str(self.data / "bin"), (self.home / ".zshrc").read_text(encoding="utf-8"))

    def test_install_yes_and_detach_reach_the_installer_and_the_app(self) -> None:
        with (
            mock.patch.dict("os.environ", {}, clear=False),
            mock.patch("clipen.bootstrap.ensure_installation", return_value=None) as setup,
        ):
            self.assertEqual(bootstrap.main(self.repo, ["install", "--yes"]), 0)
            setup.assert_called_once_with(self.repo)
            self.assertEqual(bootstrap.os.environ.get(bootstrap.ASSUME_YES), "1")
        runtime = self.root / "runtime"
        with (
            mock.patch("clipen.bootstrap.completed_runtime", return_value=runtime),
            mock.patch("clipen.bootstrap.os.execve") as execute,
        ):
            bootstrap.main(self.repo, ["claude", "--detach"])
        self.assertEqual(execute.call_args.args[1][-2:], ["claude", "--detach"])
        errors = io.StringIO()
        with mock.patch("sys.stderr", errors):
            self.assertEqual(bootstrap.main(self.repo, ["claude", "--yes"]), 2)

    def test_stop_needs_no_runtime(self) -> None:
        with (
            mock.patch("clipen.bootstrap.clipen_data_root", return_value=self.data),
            mock.patch("clipen.bootstrap.completed_runtime") as runtime,
            mock.patch("sys.stdout", io.StringIO()) as output,
        ):
            self.assertEqual(bootstrap.main(self.repo, ["stop"]), 0)
        runtime.assert_not_called()
        self.assertIn("Clipen 沒有在執行", output.getvalue())

    def test_windows_setup_leaves_out_speech_until_its_model_is_pinned_and_adds_the_clipen_command(self) -> None:
        def fake_install(staging: Path, repo: Path, fingerprint: str, log_path: Path, *_) -> None:
            python = bootstrap.runtime_python(staging)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("", encoding="utf-8")
            python.chmod(0o700)
            receipt = {"schema": 1, "fingerprint": fingerprint, "repo_root": str(repo.resolve())}
            (staging / "clipen-runtime.json").write_text(json.dumps(receipt), encoding="utf-8")

        output = io.StringIO()
        with (
            mock.patch.object(bootstrap.places, "WINDOWS", True),
            mock.patch("clipen.bootstrap.places.supported", return_value=True),
            mock.patch("clipen.bootstrap.choose_release", return_value=replace(WINDOWS_CPU_RELEASE, files=())),
            mock.patch("clipen.bootstrap._install_runtime", side_effect=fake_install),
            mock.patch("clipen.bootstrap.quick_release_is_ready", return_value=False),
            mock.patch("clipen.bootstrap._install_asr_bundle") as install_asr,
            mock.patch("clipen.windows_command.available", return_value=True),
            mock.patch("clipen.bootstrap._command_is_ready", return_value=False),
            mock.patch("clipen.bootstrap._install_command") as install_command,
        ):
            runtime = bootstrap.ensure_installation(
                self.repo,
                data_root=self.data,
                home=self.home,
                environment={"PATH": ""},
                stdin=TTYInput("y\n"),
                stdout=output,
            )
            self.assertEqual(bootstrap.completed_runtime(self.repo, data_root=self.data), runtime)

        self.assertIsNotNone(runtime)
        install_asr.assert_not_called()
        # Windows gets clipen.exe and Clipen's folder on the user PATH, with no shell profile.
        install_command.assert_called_once()
        self.assertIn("使用者 PATH", output.getvalue())
        self.assertNotIn(MODEL_NAME, output.getvalue())
        self.assertNotIn(".zshrc", output.getvalue())
        self.assertIn(str(self.data), output.getvalue())

    def test_windows_setup_installs_its_pinned_speech_recognition(self) -> None:
        pinned = replace(WINDOWS_GPU_RELEASE, revision="rev", files=(("config.json", 2, "0" * 64),))

        def fake_install(staging: Path, repo: Path, fingerprint: str, log_path: Path, *_) -> None:
            python = bootstrap.runtime_python(staging)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("", encoding="utf-8")
            python.chmod(0o700)
            receipt = {"schema": 1, "fingerprint": fingerprint, "repo_root": str(repo.resolve())}
            (staging / "clipen-runtime.json").write_text(json.dumps(receipt), encoding="utf-8")

        output = io.StringIO()
        with (
            mock.patch.object(bootstrap.places, "WINDOWS", True),
            mock.patch("clipen.bootstrap.places.supported", return_value=True),
            mock.patch("clipen.bootstrap.choose_release", return_value=pinned),
            mock.patch(
                "clipen.asr_release.check_nvidia_gpu",
                return_value=GpuCheck(True, "ok", "NVIDIA GeForce RTX 3070 Ti · driver 591.44 · 8192 MiB"),
            ),
            mock.patch("clipen.bootstrap._install_runtime", side_effect=fake_install),
            mock.patch("clipen.bootstrap.quick_release_is_ready", side_effect=(False, True)),
            mock.patch("clipen.bootstrap._install_asr_bundle") as install_asr,
            # The command has its own test; this one is about speech recognition.
            mock.patch("clipen.windows_command.available", return_value=False),
        ):
            runtime = bootstrap.ensure_installation(
                self.repo,
                data_root=self.data,
                home=self.home,
                environment={"PATH": ""},
                stdin=TTYInput("y\n"),
                stdout=output,
            )

        self.assertIsNotNone(runtime)
        install_asr.assert_called_once()
        self.assertIn("Qwen3-ASR 1.7B", output.getvalue())
        self.assertIn("PyTorch", output.getvalue())
        # The screen says which recognizer this is and why, and how to change it.
        self.assertIn("RTX 3070 Ti", output.getvalue())
        self.assertIn("speech gpu", output.getvalue())

    def test_the_setup_screen_says_when_the_person_chose_the_processor(self) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "settings.json").write_text(json.dumps({"speech_device": "cpu"}), encoding="utf-8")
        line = bootstrap._speech_device_line(WINDOWS_CPU_RELEASE, self.data)
        self.assertIn("處理器", line)
        self.assertIn("clipen speech", line)
        self.assertIsNone(bootstrap._speech_device_line(MAC_RELEASE, self.data))
        # A card that failed its trial says why, so the person knows what to fix.
        (self.data / "settings.json").write_text("{}", encoding="utf-8")
        (self.data / "asr").mkdir(parents=True, exist_ok=True)
        (self.data / "asr" / "gpu-unusable.json").write_text(json.dumps({"reason": "WinError 126"}), encoding="utf-8")
        self.assertIn("WinError 126", bootstrap._speech_device_line(WINDOWS_CPU_RELEASE, self.data))

    def test_unsupported_hardware_fails_before_creating_installation(self) -> None:
        with (
            mock.patch("clipen.bootstrap.platform.machine", return_value="x86_64"),
            self.assertRaisesRegex(bootstrap.BootstrapError, "Apple 晶片"),
        ):
            bootstrap.ensure_installation(
                self.repo,
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )
        self.assertFalse(self.data.exists())

    def test_successful_runtime_is_reused_without_prompt_or_reinstall(self) -> None:
        installs = []

        def fake_install(staging: Path, repo: Path, fingerprint: str, log_path: Path, *_) -> None:
            installs.append(staging)
            python = bootstrap.runtime_python(staging)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("#!/bin/sh\n", encoding="utf-8")
            python.chmod(0o700)
            receipt = {
                "schema": 1,
                "fingerprint": fingerprint,
                "repo_root": str(repo.resolve()),
            }
            (staging / "clipen-runtime.json").write_text(json.dumps(receipt), encoding="utf-8")
            log_path.write_text("ok", encoding="utf-8")

        with mock.patch("clipen.bootstrap._install_runtime", side_effect=fake_install):
            first = bootstrap.ensure_runtime(
                self.repo,
                data_root=self.data,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )
            second = bootstrap.ensure_runtime(
                self.repo,
                data_root=self.data,
                stdin=io.StringIO(),
                stdout=io.StringIO(),
            )

        self.assertEqual(first, second)
        self.assertEqual(len(installs), 1)
        assert first is not None
        self.assertTrue(bootstrap.runtime_is_ready(first, bootstrap.runtime_fingerprint(self.repo), self.repo))

    def test_first_install_uses_one_confirmation_for_runtime_and_command(self) -> None:
        installs = []

        def fake_install(staging: Path, repo: Path, fingerprint: str, log_path: Path, *_) -> None:
            installs.append(staging)
            python = bootstrap.runtime_python(staging)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("#!/bin/sh\n", encoding="utf-8")
            python.chmod(0o700)
            receipt = {
                "schema": 1,
                "fingerprint": fingerprint,
                "repo_root": str(repo.resolve()),
            }
            (staging / "clipen-runtime.json").write_text(json.dumps(receipt), encoding="utf-8")
            log_path.write_text("ok", encoding="utf-8")

        output = io.StringIO()
        with (
            mock.patch("clipen.bootstrap._install_runtime", side_effect=fake_install),
            mock.patch(
                "clipen.bootstrap.quick_release_is_ready",
                side_effect=(False, True),
            ),
            mock.patch("clipen.bootstrap._install_asr_bundle") as install_asr,
        ):
            runtime = bootstrap.ensure_installation(
                self.repo,
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=output,
            )

        self.assertIsNotNone(runtime)
        self.assertEqual(len(installs), 1)
        install_asr.assert_called_once()
        command = self.data / "bin" / "clipen"
        self.assertTrue(command.is_file())
        self.assertTrue(command.stat().st_mode & 0o100)
        self.assertIn(str(self.repo / "clipen"), command.read_text(encoding="utf-8"))
        profile = (self.home / ".zshrc").read_text(encoding="utf-8")
        self.assertIn(str(self.data / "bin"), profile)
        self.assertEqual(output.getvalue().count("[Y/n]"), 1)
        self.assertIn("需要下載約", output.getvalue())
        self.assertIn("5–15 分鐘", output.getvalue())
        self.assertIn(MODEL_NAME, output.getvalue())
        self.assertIn("MIT", output.getvalue())
        self.assertIn("已新增 clipen 指令", output.getvalue())

    def test_asr_failure_keeps_runtime_but_does_not_publish_command(self) -> None:
        def fake_install(staging: Path, repo: Path, fingerprint: str, log_path: Path, *_) -> None:
            python = bootstrap.runtime_python(staging)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("#!/bin/sh\n", encoding="utf-8")
            python.chmod(0o700)
            (staging / "clipen-runtime.json").write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "fingerprint": fingerprint,
                        "repo_root": str(repo.resolve()),
                    }
                ),
                encoding="utf-8",
            )
            log_path.write_text("ok", encoding="utf-8")

        with (
            mock.patch("clipen.bootstrap._install_runtime", side_effect=fake_install),
            mock.patch("clipen.bootstrap.quick_release_is_ready", return_value=False),
            mock.patch(
                "clipen.bootstrap._install_asr_bundle",
                side_effect=bootstrap.BootstrapError("download failed"),
            ),
        ):
            with self.assertRaisesRegex(bootstrap.BootstrapError, "download failed"):
                bootstrap.ensure_installation(
                    self.repo,
                    data_root=self.data,
                    home=self.home,
                    environment=self.environment,
                    stdin=TTYInput("y\n"),
                    stdout=io.StringIO(),
                )

        fingerprint = bootstrap.runtime_fingerprint(self.repo)
        self.assertTrue(bootstrap.runtime_is_ready(self.data / "runtimes" / fingerprint, fingerprint, self.repo))
        self.assertFalse((self.data / "bin" / "clipen").exists())

    def test_retry_reuses_core_runtime_and_only_finishes_missing_asr(self) -> None:
        fingerprint = bootstrap.runtime_fingerprint(self.repo)
        runtime = self.data / "runtimes" / fingerprint
        python = bootstrap.runtime_python(runtime)
        python.parent.mkdir(parents=True)
        python.write_text("#!/bin/sh\n", encoding="utf-8")
        python.chmod(0o700)
        (runtime / "clipen-runtime.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "fingerprint": fingerprint,
                    "repo_root": str(self.repo.resolve()),
                }
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        with (
            mock.patch("clipen.bootstrap._install_runtime") as install_runtime,
            mock.patch(
                "clipen.bootstrap.quick_release_is_ready",
                side_effect=(False, True),
            ),
            mock.patch("clipen.bootstrap._install_asr_bundle") as install_asr,
        ):
            observed = bootstrap.ensure_installation(
                self.repo,
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=output,
            )

        self.assertEqual(observed, runtime)
        install_runtime.assert_not_called()
        install_asr.assert_called_once()
        self.assertIn("Clipen 需要完成設定", output.getvalue())
        self.assertNotIn("Clipen runtime：", output.getvalue())
        self.assertTrue((self.data / "bin" / "clipen").is_file())

    def test_asr_subprocess_progress_is_bounded_streamed_and_logged(self) -> None:
        runtime = self.root / "runtime"
        python = bootstrap.runtime_python(runtime)
        python.parent.mkdir(parents=True)
        python.write_text("python", encoding="utf-8")
        output = io.StringIO()
        log = self.root / "asr.log"
        process = mock.Mock()
        process.stdout = iter(("正在建立…\n", "下載完成\n"))
        process.wait.return_value = 0
        with mock.patch("clipen.bootstrap.subprocess.Popen", return_value=process) as popen:
            bootstrap._install_asr_bundle(runtime, self.repo, self.data, log, output)

        command = popen.call_args.args[0]
        self.assertIn("clipen.analysis.setup_cli", command)
        self.assertEqual(output.getvalue(), "│  正在建立…\n│  下載完成\n")
        self.assertEqual(log.read_text(encoding="utf-8"), "正在建立…\n下載完成\n")

    def test_asr_progress_without_a_terminal_is_a_plain_line_each_tenth(self) -> None:
        runtime = self.root / "runtime-plain"
        python = bootstrap.runtime_python(runtime)
        python.parent.mkdir(parents=True)
        python.write_text("python", encoding="utf-8")
        output = io.StringIO()
        prefix = bootstrap.PROGRESS_RECORD_PREFIX
        process = mock.Mock()
        process.stdout = iter(
            (
                f"{prefix}─── 1%  下載模型 · 1 MB / 900 MB · 0 分 1 秒\n",
                f"{prefix}─── 4%  下載模型 · 36 MB / 900 MB · 0 分 3 秒\n",
                f"{prefix}━── 12%  下載模型 · 108 MB / 900 MB · 0 分 9 秒\n",
                f"{prefix}━── 13%  建立環境 · 0 分 10 秒\n",
                "✓ 安裝完成\n",
            )
        )
        process.wait.return_value = 0
        with mock.patch("clipen.bootstrap.subprocess.Popen", return_value=process):
            bootstrap._install_asr_bundle(runtime, self.repo, self.data, self.root / "plain.log", output)
        self.assertEqual(output.getvalue(), "│  1%  下載模型\n│  12%  下載模型\n│  13%  建立環境\n│\n◇  安裝完成\n")
        self.assertNotIn("\r", output.getvalue())
        self.assertNotIn("\033", output.getvalue())

    def test_asr_progress_refreshes_one_terminal_line_but_keeps_log_history(self) -> None:
        runtime = self.root / "runtime-progress"
        python = bootstrap.runtime_python(runtime)
        python.parent.mkdir(parents=True)
        python.write_text("python", encoding="utf-8")
        output = TTYOutput()
        log = self.root / "asr-progress.log"
        prefix = bootstrap.PROGRESS_RECORD_PREFIX
        process = mock.Mock()
        process.stdout = iter(
            (
                f"{prefix}─── 1% 建立環境\n",
                f"{prefix}━━━ 100% 下載套件\n",
                "✓ 安裝完成\n",
            )
        )
        process.wait.return_value = 0

        with mock.patch("clipen.bootstrap.subprocess.Popen", return_value=process):
            bootstrap._install_asr_bundle(runtime, self.repo, self.data, log, output)

        # Each record redraws the same line; the finished step then gets its own.
        shown = re.sub(r"\033\[[0-9;?]*[A-Za-z]", "", output.getvalue())
        self.assertEqual(shown, "\r◒  ─── 1% 建立環境\r◐  ━━━ 100% 下載套件\n│\n◇  安裝完成\n")
        self.assertEqual(
            log.read_text(encoding="utf-8"),
            "─── 1% 建立環境\n━━━ 100% 下載套件\n✓ 安裝完成\n",
        )

    def test_keyboard_interrupt_during_setup_returns_130_without_exec(self) -> None:
        errors = io.StringIO()
        with (
            mock.patch("clipen.bootstrap.ensure_installation", side_effect=KeyboardInterrupt),
            mock.patch("clipen.bootstrap.os.execve") as execute,
            mock.patch("sys.stderr", errors),
        ):
            result = bootstrap.main(self.repo, ["install"])
        self.assertEqual(result, 130)
        self.assertIn("設定已取消", errors.getvalue())
        execute.assert_not_called()

    def test_install_command_only_sets_up_and_never_launches_ui(self) -> None:
        runtime = self.root / "runtime"
        output = io.StringIO()
        with (
            mock.patch("clipen.bootstrap.ensure_installation", return_value=runtime) as setup,
            mock.patch("clipen.bootstrap.os.execve") as execute,
            mock.patch("sys.stdout", output),
        ):
            result = bootstrap.main(self.repo, ["install"])

        self.assertEqual(result, 0)
        setup.assert_called_once_with(self.repo)
        execute.assert_not_called()
        self.assertIn("安裝完成", output.getvalue())
        self.assertIn("開一個新的終端機視窗", output.getvalue())
        self.assertIn("放作品的資料夾", output.getvalue())
        self.assertIn("clipen codex", output.getvalue())

    def test_codex_command_requires_completed_install_without_running_setup(self) -> None:
        errors = io.StringIO()
        with (
            mock.patch(
                "clipen.bootstrap.completed_runtime",
                side_effect=bootstrap.BootstrapError("請先執行 ./clipen install"),
            ),
            mock.patch("clipen.bootstrap.ensure_installation") as setup,
            mock.patch("clipen.bootstrap.os.execve") as execute,
            mock.patch("sys.stderr", errors),
        ):
            result = bootstrap.main(self.repo, ["codex"])

        self.assertEqual(result, 1)
        self.assertIn("./clipen install", errors.getvalue())
        setup.assert_not_called()
        execute.assert_not_called()

    def test_codex_command_launches_from_completed_runtime(self) -> None:
        runtime = self.root / "runtime"
        python = bootstrap.runtime_python(runtime)
        with (
            mock.patch("clipen.bootstrap.completed_runtime", return_value=runtime),
            mock.patch("clipen.bootstrap.os.execve") as execute,
        ):
            result = bootstrap.main(self.repo, ["codex"])

        self.assertEqual(result, 1)
        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[0], python)
        self.assertEqual(
            execute.call_args.args[1],
            [str(python), "-X", "utf8", "-m", "clipen.cli", "codex"],
        )
        self.assertEqual(execute.call_args.args[2]["PYTHONUTF8"], "1")

    def test_on_windows_the_app_runs_as_a_child_and_its_exit_code_is_returned(self) -> None:
        runtime = self.root / "runtime"
        with (
            mock.patch("clipen.bootstrap.completed_runtime", return_value=runtime),
            mock.patch.object(bootstrap.places, "WINDOWS", True),
            mock.patch("clipen.bootstrap.os.execve") as execute,
            mock.patch("clipen.bootstrap.subprocess.run", return_value=mock.Mock(returncode=7)) as run,
        ):
            result = bootstrap.main(self.repo, ["claude"])

        self.assertEqual(result, 7)
        execute.assert_not_called()
        self.assertEqual(run.call_args.args[0][1:], ["-X", "utf8", "-m", "clipen.cli", "claude"])

    # The shell-script command and its .zshrc line, as a Mac has them, wherever the tests run.
    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_command_setup_is_idempotent_and_preserves_shell_settings(self) -> None:
        profile = self.home / ".zshrc"
        profile.write_text("export EDITOR=vim\n", encoding="utf-8")

        bootstrap._install_command(self.repo, self.data, self.home, self.environment)
        first = profile.read_text(encoding="utf-8")
        bootstrap._install_command(self.repo, self.data, self.home, self.environment)
        second = profile.read_text(encoding="utf-8")

        self.assertEqual(first, second)
        self.assertIn("export EDITOR=vim", second)
        self.assertEqual(second.count("Clipen managed PATH"), 2)
        self.assertTrue(bootstrap._command_is_ready(self.repo, self.data, self.home, self.environment))

    def test_profile_exposes_command_when_install_path_contains_spaces(self) -> None:
        spaced_data = self.root / "Application Support" / "Clipen"
        command, profile = bootstrap._install_command(self.repo, spaced_data, self.home, self.environment)

        completed = subprocess.run(
            [
                "/bin/sh",
                "-c",
                '. "$1"; command -v clipen',
                "sh",
                str(profile),
            ],
            check=False,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), str(command))

    # The shell-script command and its .zshrc line, as a Mac has them, wherever the tests run.
    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_command_setup_refuses_a_symlinked_shell_profile(self) -> None:
        target = self.home / "real-profile"
        target.write_text("keep\n", encoding="utf-8")
        (self.home / ".zshrc").symlink_to(target)

        with self.assertRaises(bootstrap.BootstrapError):
            bootstrap._install_command(self.repo, self.data, self.home, self.environment)

        self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")
        self.assertFalse((self.data / "bin" / "clipen").exists())

    # The shell-script command and its .zshrc line, as a Mac has them, wherever the tests run.
    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_uninstall_removes_only_managed_installation_and_preserves_work(self) -> None:
        command, profile = bootstrap._install_command(self.repo, self.data, self.home, self.environment)
        for name in bootstrap._REMOVABLE_DIRECTORIES:
            directory = self.data / name
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "managed.txt").write_text("remove", encoding="utf-8")
        for name in bootstrap._REMOVABLE_FILES:
            (self.data / name).write_text("remove", encoding="utf-8")
        project = self.data / "projects" / "project-1" / "state.sqlite3"
        project.parent.mkdir(parents=True)
        project.write_text("keep project", encoding="utf-8")
        raw = self.root / "external-drive" / "raw.mov"
        raw.parent.mkdir()
        raw.write_text("keep raw", encoding="utf-8")
        output = io.StringIO()

        removed = bootstrap.uninstall_installation(
            data_root=self.data,
            home=self.home,
            environment=self.environment,
            stdin=TTYInput("y\n"),
            stdout=output,
        )

        self.assertTrue(removed)
        self.assertFalse(command.exists())
        self.assertNotIn("Clipen managed PATH", profile.read_text(encoding="utf-8"))
        for name in bootstrap._REMOVABLE_DIRECTORIES:
            self.assertFalse((self.data / name).exists())
        for name in bootstrap._REMOVABLE_FILES:
            self.assertFalse((self.data / name).exists())
        self.assertEqual(project.read_text(encoding="utf-8"), "keep project")
        self.assertEqual(raw.read_text(encoding="utf-8"), "keep raw")
        self.assertIn("作品資料與所有毛片均已保留", output.getvalue())

    # The shell-script command and its .zshrc line, as a Mac has them, wherever the tests run.
    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_declining_uninstall_changes_nothing(self) -> None:
        command, profile = bootstrap._install_command(self.repo, self.data, self.home, self.environment)
        runtime = self.data / "runtimes" / "release"
        runtime.mkdir(parents=True)

        removed = bootstrap.uninstall_installation(
            data_root=self.data,
            home=self.home,
            environment=self.environment,
            stdin=TTYInput("n\n"),
            stdout=io.StringIO(),
        )

        self.assertFalse(removed)
        self.assertTrue(command.is_file())
        self.assertTrue(runtime.is_dir())
        self.assertIn("Clipen managed PATH", profile.read_text(encoding="utf-8"))

    # The shell-script command and its .zshrc line, as a Mac has them, wherever the tests run.
    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_uninstall_refuses_symlinked_runtime_before_changing_command(self) -> None:
        command, profile = bootstrap._install_command(self.repo, self.data, self.home, self.environment)
        outside = self.root / "outside-runtime"
        outside.mkdir()
        (outside / "sentinel").write_text("keep", encoding="utf-8")
        (self.data / "runtimes").symlink_to(outside, target_is_directory=True)

        with self.assertRaisesRegex(bootstrap.BootstrapError, "不安全"):
            bootstrap.uninstall_installation(
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )

        self.assertTrue(command.is_file())
        self.assertIn("Clipen managed PATH", profile.read_text(encoding="utf-8"))
        self.assertEqual((outside / "sentinel").read_text(encoding="utf-8"), "keep")

    def test_uninstall_refuses_while_a_workspace_clipen_is_running(self) -> None:
        # A real controller lock, held where a running Clipen holds it: in its workspace's record folder.
        from clipen.controller.server import _InstanceLease

        instance = self.data / "workspace-instances" / "wsp_0123456789abcdef"
        instance.mkdir(parents=True)
        (instance / "workspace.json").write_text(json.dumps({"path": str(self.home / "Movies")}), encoding="utf-8")
        speech = self.data / "asr" / "model.bin"
        speech.parent.mkdir(parents=True)
        speech.write_text("keep while running", encoding="utf-8")
        lease = _InstanceLease.acquire(instance)
        self.assertIsNotNone(lease)
        try:
            with self.assertRaisesRegex(bootstrap.BootstrapError, "還在執行.*Movies.*clipen stop") as raised:
                bootstrap.uninstall_installation(
                    data_root=self.data,
                    home=self.home,
                    environment=self.environment,
                    stdin=TTYInput("y\n"),
                    stdout=io.StringIO(),
                )
            self.assertIn("沒有移除任何東西", str(raised.exception))
            self.assertEqual(speech.read_text(encoding="utf-8"), "keep while running")
            self.assertTrue(instance.is_dir())
        finally:
            lease.close()
        # Once it has closed, the lock it leaves behind no longer counts as running.
        self.assertEqual(bootstrap._running_folders(self.data), [])

    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_uninstall_keeps_where_the_projects_are_and_nothing_else_of_a_workspace(self) -> None:
        from clipen.workspace import other_workspaces, prepare_workspace, remember_workspace

        folder = self.home / "Movies" / "trip"
        folder.mkdir(parents=True)
        workspace = prepare_workspace(folder)
        (workspace.projects_root / ("prj_" + "0" * 32)).mkdir()
        records = self.data / "workspace-instances"
        instance = records / workspace.workspace_id
        remember_workspace(instance, workspace)
        for name in (".controller.lock", ".controller.json"):
            (instance / name).write_text("{}", encoding="utf-8")
        (records / "wsp_without_a_note").mkdir()
        (records / "wsp_without_a_note" / ".controller.lock").write_text("", encoding="utf-8")
        note = (instance / "workspace.json").read_bytes()
        before = other_workspaces(self.data, self.root)
        self.assertEqual([one["path"] for one in before], [str(folder.resolve())])

        self.assertTrue(
            bootstrap.uninstall_installation(
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )
        )

        self.assertEqual(other_workspaces(self.data, self.root), before)
        self.assertEqual([path for path in records.rglob("*") if path.is_file()], [instance / "workspace.json"])
        self.assertEqual((instance / "workspace.json").read_bytes(), note)
        self.assertEqual([path.name for path in records.iterdir()], [workspace.workspace_id])

    def test_a_folder_that_cannot_move_stops_uninstall_before_anything_is_removed(self) -> None:
        self.data.mkdir()
        for name in ("runtimes", "asr", "cutout"):
            (self.data / name).mkdir()
            (self.data / name / "file").write_text(name, encoding="utf-8")
        real_rename = Path.rename

        def rename(path, target):
            # On Windows a folder with a file in use cannot be moved.
            if path.name == "cutout":
                raise PermissionError(5, "Access is denied")
            return real_rename(path, target)

        with (
            mock.patch.object(Path, "rename", rename),
            self.assertRaisesRegex(bootstrap.BootstrapError, "沒有移除任何東西"),
        ):
            bootstrap.uninstall_installation(
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )
        for name in ("runtimes", "asr", "cutout"):
            self.assertEqual((self.data / name / "file").read_text(encoding="utf-8"), name)
        self.assertFalse(any(path.name.startswith(".removing-") for path in self.data.iterdir()))

    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_a_file_still_in_use_after_moving_leaves_a_way_to_finish(self) -> None:
        self.data.mkdir()
        (self.data / "runtimes").mkdir()
        (self.data / "runtimes" / "lib.pyd").write_text("x", encoding="utf-8")
        real_rmtree = bootstrap.shutil.rmtree

        def rmtree(path, *args, **kwargs):
            if Path(path).name.startswith(".removing-runtimes"):
                raise PermissionError(5, "Access is denied")
            return real_rmtree(path, *args, **kwargs)

        with (
            mock.patch.object(bootstrap.shutil, "rmtree", rmtree),
            self.assertRaisesRegex(bootstrap.BootstrapError, "再執行一次 clipen uninstall"),
        ):
            bootstrap.uninstall_installation(
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )
        # The next uninstall finishes what the last one moved aside.
        self.assertTrue(
            bootstrap.uninstall_installation(
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )
        )
        self.assertEqual([path.name for path in self.data.iterdir() if path.name.startswith(".removing-")], [])

    # The shell-script command and its .zshrc line, as a Mac has them, wherever the tests run.
    @mock.patch.object(bootstrap.places, "WINDOWS", False)
    def test_uninstall_never_removes_an_unmanaged_command(self) -> None:
        command = self.data / "bin" / "clipen"
        command.parent.mkdir(parents=True)
        command.write_text("#!/bin/sh\necho other-tool\n", encoding="utf-8")
        runtime = self.data / "runtimes" / "release"
        runtime.mkdir(parents=True)

        with self.assertRaisesRegex(bootstrap.BootstrapError, "不是由 Clipen 管理"):
            bootstrap.uninstall_installation(
                data_root=self.data,
                home=self.home,
                environment=self.environment,
                stdin=TTYInput("y\n"),
                stdout=io.StringIO(),
            )

        self.assertIn("other-tool", command.read_text(encoding="utf-8"))
        self.assertTrue(runtime.is_dir())


class NpmInstallTests(unittest.TestCase):
    def test_the_command_runs_with_the_python_that_set_clipen_up(self):
        import sys
        import tempfile
        from pathlib import Path

        from clipen import bootstrap

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            launcher = root / "clipen"
            launcher.write_text("#!/bin/sh\n")
            launcher.chmod(0o755)
            script = bootstrap._command_script(root)
            self.assertIn(str(Path(sys.executable).resolve()), script)
            self.assertEqual(bootstrap._install_hint(root), "./clipen install")
            (root / ".clipen-npm").write_text("1.0.0\n")
            with mock.patch.object(bootstrap.places, "WINDOWS", False):
                self.assertEqual(bootstrap._install_hint(root), "npx @clipen/clipen-cli install")
            # PowerShell refuses npx.ps1 under its default settings; npx.cmd runs.
            with mock.patch.object(bootstrap.places, "WINDOWS", True):
                self.assertEqual(bootstrap._install_hint(root), "npx.cmd @clipen/clipen-cli install")


if __name__ == "__main__":
    unittest.main()


class WebBuildTests(unittest.TestCase):
    """A source checkout builds its UI; a stale or missing build is rebuilt, a fresh one is left alone."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.web = self.repo / "apps" / "web"
        (self.web / "src").mkdir(parents=True)
        (self.web / "package.json").write_text("{}", encoding="utf-8")
        (self.web / "src" / "main.tsx").write_text("", encoding="utf-8")

    def build(self):
        (self.web / "dist").mkdir(exist_ok=True)
        (self.web / "dist" / "index.html").write_text("", encoding="utf-8")

    def test_missing_or_stale_build_is_rebuilt_with_npm(self):
        with (
            mock.patch.object(bootstrap.shutil, "which", return_value="/bin/npm"),
            mock.patch.object(bootstrap.subprocess, "run") as run,
        ):
            bootstrap.ensure_web_build(self.repo, io.StringIO())
        self.assertEqual(
            [call.args[0][1:] for call in run.call_args_list], [["ci", "--no-audit", "--no-fund"], ["run", "build"]]
        )

    def test_a_fresh_build_and_the_npm_package_need_nothing(self):
        self.build()
        with mock.patch.object(bootstrap.subprocess, "run") as run:
            bootstrap.ensure_web_build(self.repo, io.StringIO())
            # The npm package carries the built UI but no web sources.
            (self.web / "package.json").unlink()
            bootstrap.ensure_web_build(self.repo, io.StringIO())
        run.assert_not_called()

    def test_without_node_the_reason_is_explained(self):
        with mock.patch.object(bootstrap.shutil, "which", return_value=None):
            with self.assertRaisesRegex(bootstrap.BootstrapError, "Node.js"):
                bootstrap.ensure_web_build(self.repo, io.StringIO())


class UsageTests(unittest.TestCase):
    def usage(self, repo_root, arguments, latest=OSError("offline")):
        out, err = io.StringIO(), io.StringIO()
        npm = mock.patch.object(bootstrap, "_latest_version", side_effect=[latest])
        with npm, mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            status = bootstrap._main(repo_root, arguments)
        return status, out.getvalue(), err.getvalue()

    def test_bare_clipen_says_when_a_newer_version_is_out(self):
        status, out, _ = self.usage(Path("."), [], latest="99.0.0")
        self.assertEqual(status, 0)
        self.assertIn("99.0.0", out)
        self.assertIn("clipen update", out.split("99.0.0", 1)[1])
        _, out, _ = self.usage(Path("."), [], latest=bootstrap.__version__)
        self.assertNotIn(f"{bootstrap.__version__} is out", out)
        self.assertNotIn("已推出", out)

    def test_bare_clipen_lists_the_commands_it_can_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, out, _ = self.usage(root, [])
            self.assertEqual(status, 0)
            for name in ("claude", "codex", "install", "uninstall", "language"):
                self.assertIn(f"clipen {name}", out)
            self.assertNotIn("./clipen", out)

            (root / ".clipen-npm").write_text("1.0.9\n")
            status, out, _ = self.usage(root, ["--help"])
            self.assertEqual(status, 0)
            self.assertNotIn("clipen install", out)
            self.assertIn("clipen update", out)

    def test_an_unknown_command_is_named_and_points_to_the_list(self):
        status, out, err = self.usage(Path("."), ["foo"])
        self.assertEqual(status, 2)
        self.assertEqual(out, "")
        self.assertIn("foo", err)


class UpdateTests(unittest.TestCase):
    def update(self, repo_root):
        with mock.patch("sys.stdout", io.StringIO()) as out:
            status = bootstrap._main(repo_root, ["update"])
        return status, out.getvalue()

    def test_an_npm_install_runs_the_newest_installer_only_when_there_is_one(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".clipen-npm").write_text("1.0.9\n")
            with (
                mock.patch.object(bootstrap, "__version__", "1.0.9"),
                mock.patch.object(bootstrap.shutil, "which", return_value="/usr/local/bin/npx"),
                mock.patch.object(bootstrap.subprocess, "run") as run,
            ):
                for latest, ran in (("1.0.9", False), ("1.0.8", False), ("1.0.10", True)):
                    run.reset_mock()
                    run.return_value.returncode = 0
                    with mock.patch.object(bootstrap, "_latest_version", return_value=latest):
                        status, _ = self.update(root)
                    self.assertEqual(status, 0)
                    self.assertEqual(run.called, ran)
                run.assert_called_once_with(
                    ["/usr/local/bin/npx", "--yes", "@clipen/clipen-cli@1.0.10", "install"], check=False
                )

    def test_no_connection_fails_without_installing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".clipen-npm").write_text("1.0.9\n")
            with (
                mock.patch.object(bootstrap, "_latest_version", side_effect=OSError("offline")),
                mock.patch.object(bootstrap.subprocess, "run") as run,
            ):
                status, _ = self.update(root)
            self.assertEqual(status, 1)
            run.assert_not_called()

    def test_a_source_checkout_pulls_its_branch_and_installs_again(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(cwd, *arguments):
                subprocess.run(["git", "-C", str(cwd), *arguments], check=True, capture_output=True)

            git(root, "init", "-q", "--bare", "-b", "main", "origin.git")
            git(root, "clone", "-q", str(root / "origin.git"), "clipen")
            git(root, "clone", "-q", str(root / "origin.git"), "upstream")
            checkout, upstream = root / "clipen", root / "upstream"
            for repository in (checkout, upstream):
                git(repository, "config", "user.email", "test@example.com")
                git(repository, "config", "user.name", "Test")
            (upstream / "a.txt").write_text("1")
            git(upstream, "add", "a.txt")
            git(upstream, "commit", "-qm", "one")
            git(upstream, "push", "-q", "origin", "HEAD:main")
            git(checkout, "pull", "-q", "origin", "main")
            git(checkout, "branch", "-q", "--set-upstream-to=origin/main")

            real_run = subprocess.run
            installs = []

            def run(command, *args, **kwargs):
                if command[-1] == "install":
                    installs.append(command)
                    return subprocess.CompletedProcess(command, 0)
                return real_run(command, *args, **kwargs)

            with mock.patch.object(bootstrap.subprocess, "run", side_effect=run):
                status, out = self.update(checkout)
                self.assertEqual((status, installs), (0, []))
                self.assertIn("main", out)

                (upstream / "a.txt").write_text("2")
                git(upstream, "commit", "-qam", "two")
                git(upstream, "push", "-q", "origin", "HEAD:main")
                status, _ = self.update(checkout)
                self.assertEqual(status, 0)
                self.assertEqual((checkout / "a.txt").read_text(), "2")
                self.assertEqual(installs[-1][-2:], [str(checkout / "clipen"), "install"])

                git(checkout, "switch", "-qc", "local-only")
                status, out = self.update(checkout)
                self.assertEqual(status, 1)
                self.assertIn("local-only", out)
                git(checkout, "switch", "-q", "main")

                (checkout / "a.txt").write_text("my change")
                status, out = self.update(checkout)
                self.assertEqual(status, 1)
                self.assertEqual(len(installs), 1)
                self.assertEqual((checkout / "a.txt").read_text(), "my change")

    def test_a_folder_that_is_not_a_checkout_says_it_cannot_update(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(bootstrap, "_latest_version") as latest:
                status, _ = self.update(Path(directory))
            self.assertEqual(status, 1)
            latest.assert_not_called()


class ChromeSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        language = mock.patch.dict("os.environ", {"CLIPEN_LANG": "zh-TW", "PLAYWRIGHT_BROWSERS_PATH": ""})
        language.start()
        self.addCleanup(language.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.runtime = self.root / "runtime"
        listing = self.runtime / "lib/python3.10/site-packages/playwright/driver/package/browsers.json"
        listing.parent.mkdir(parents=True)
        listing.write_text(
            json.dumps(
                {
                    "browsers": [
                        {"name": "chromium", "revision": "1187"},
                        {"name": "chromium-headless-shell", "revision": "1187"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        # Where Playwright keeps browsers on the system running the tests (~/Library/Caches on a Mac).
        self.cache = bootstrap._browser_cache(self.home)
        self.shell = self.cache / "chromium_headless_shell-1187"

    def ensure(self, run_logged, *, chrome: bool = False) -> str:
        output = io.StringIO()
        with (
            mock.patch.object(bootstrap, "_run_logged", run_logged),
            mock.patch.object(bootstrap, "_has_google_chrome", return_value=chrome),
        ):
            bootstrap._ensure_chrome(self.runtime, self.root / "data", self.home, output)
        return output.getvalue()

    def test_ready_means_the_headless_chromium_this_runtime_launches_is_installed(self):
        self.assertFalse(bootstrap._chrome_ready(self.runtime, self.home))
        # Another Playwright's build does not count.
        (self.cache / "chromium_headless_shell-1255").mkdir(parents=True)
        (self.cache / "chromium_headless_shell-1255/INSTALLATION_COMPLETE").touch()
        self.assertFalse(bootstrap._chrome_ready(self.runtime, self.home))
        self.shell.mkdir(parents=True)
        self.assertFalse(bootstrap._chrome_ready(self.runtime, self.home))
        (self.shell / "INSTALLATION_COMPLETE").touch()
        self.assertTrue(bootstrap._chrome_ready(self.runtime, self.home))
        self.assertFalse(bootstrap._chrome_ready(self.root / "no-runtime", self.home))

    def test_the_headless_chromium_is_downloaded_even_with_google_chrome_installed(self):
        commands = []
        self.ensure(lambda command, **_: commands.append(tuple(command)[1:]), chrome=True)
        self.assertEqual(commands, [("-m", "playwright", "install", "chromium-headless-shell")])

    def test_nothing_is_downloaded_once_it_is_installed(self):
        self.shell.mkdir(parents=True)
        (self.shell / "INSTALLATION_COMPLETE").touch()
        run_logged = mock.Mock()
        self.ensure(run_logged)
        run_logged.assert_not_called()

    def test_a_failed_download_falls_back_to_google_chrome_or_stops_without_it(self):
        def fails(command, **_):
            raise bootstrap.BootstrapError("offline")

        self.assertIn("先用 Google Chrome 繪製畫面", self.ensure(fails, chrome=True))
        with self.assertRaises(bootstrap.BootstrapError):
            self.ensure(fails, chrome=False)
