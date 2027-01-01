"""What the desktop app downloaded: how much each part takes, whether every file is whole, putting right only what
is not, and removing a part. Projects and footage are never read or touched here.

Standard library only, and run on Clipen's own Python rather than its runtime, since the runtime is one of the
things looked at. The app's window drives it through `clipen desktop-files <list|check|repair|remove>` and reads
the CLIPEN_FILES lines. Clipen must be closed before anything is put right or removed."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from clipen import cutout_release, own_ffmpeg, places
from clipen.asr_release import choose_release, release_root
from clipen.fetch import FetchError, digest_of, fetch, patiently, trouble
from clipen.intact import broken_packages, canonical, has_python, packages, required, size_of
from clipen.local_models import choice
from clipen.own_python import sealed_environment

PREFIX = "CLIPEN_FILES "
# What a check found, for the repair that follows it, so the files are not all read twice.
_FOUND = "files-check.json"
_REMOVABLE = ("speech", "alignment", "browser", "ffmpeg", "cutout", "older", "unfinished")
# What Clipen downloads, each part under the folder of Clipen's data it is in. A part is listed, checked and put right
# by the methods named after it; tests/python/test_desktop_files.py holds this against everything that downloads, and
# the app is not packed while something is left out.
KEPT_IN = {
    "app": ("app", "python"),
    "runtime": ("runtimes",),
    "speech": ("asr",),
    "alignment": ("alignment",),
    "browser": ("browsers",),
    "ffmpeg": ("ffmpeg",),
    "cutout": ("cutout",),
    "fonts": ("fonts",),
}


def tell(**values) -> None:
    print(PREFIX + json.dumps(values, ensure_ascii=False), flush=True)


def _bytes(*places_: Path) -> int:
    """What these take on the disk; links are not followed."""
    total = 0
    for place in places_:
        if place.is_symlink():
            continue
        if place.is_file():
            total += place.stat().st_size
        for folder, _, names in os.walk(place):
            for name in names:
                try:
                    total += os.lstat(os.path.join(folder, name)).st_size
                except OSError:
                    pass
    return total


class Files:
    """The parts, each with the folders it is in."""

    def __init__(self, data_root: Path, repo_root: Path) -> None:
        from clipen.bootstrap import runtime_fingerprint

        self.data, self.repo = data_root, repo_root
        self.runtime = data_root / "runtimes" / runtime_fingerprint(repo_root)
        self.release = choose_release(data_root)
        if self.release is not None and not self.release.pinned:
            self.release = None
        self.speech = None if self.release is None else release_root(data_root, self.release)
        self.cutout_release = cutout_release.release_for(data_root)
        self.cutout = choice.root(data_root, self.cutout_release)
        self.aligner_release = choice.active(data_root, "alignment", "windows" if places.WINDOWS else "mac")
        self.aligner = None if self.aligner_release is None else choice.root(data_root, self.aligner_release)
        self.ffmpeg = own_ffmpeg.folder(data_root)
        self.fonts = data_root / "fonts"

    def browser(self) -> Path | None:
        """The headless Chromium the runtime launches."""
        from clipen.bootstrap import _headless_shell

        shell = _headless_shell(self.runtime, Path.home())
        if shell is None:  # The runtime that names it is gone; the newest one downloaded is meant.
            cache = places.browser_cache(Path.home())
            found = sorted(path for path in cache.glob("chromium_headless_shell-*") if path.is_dir())
            shell = found[-1] if found else None
        return shell

    def unfinished(self) -> list[Path]:
        """Downloads that never finished, and what an install that was ended left. Setup can go on from these."""
        found = [
            *self.data.glob("asr/.partial-*"),
            *self.data.glob("asr/.staging-*"),
            *self.data.glob("runtimes/.*"),
            *self.data.glob("ffmpeg/.*"),
            *self.data.glob("cutout/.setup-*"),
            *self.data.glob("cutout/.download"),
            *self.data.glob("alignment/.setup-*"),
        ]
        return [path for path in found if path.is_dir() and not path.is_symlink()]

    def older(self) -> list[Path]:
        """What an earlier version of Clipen used and this one does not: another Python than the one running this, and
        the packages set up for it, once this version has its own. Until then setup takes over from them."""
        from clipen.own_python import built_here

        pythons, here = (self.data / "python").resolve(), Path(sys.base_prefix).resolve()
        if here.parent != pythons or not (self.runtime / "clipen-runtime.json").is_file():
            return []
        found = [path for path in self._there("runtimes", "[0-9a-f]*") if path != self.runtime and not built_here(path)]
        # Another part may still run on that Python; it is not left over then.
        users = [path / "runtime" for part in ("asr", "cutout", "alignment") for path in self._there(part, "[!.]*")]
        if all(built_here(path) for path in users if path.is_dir()):
            found += [path for path in self._there("python", "[!.]*") if path.resolve() != here]
        return found

    def _there(self, name: str, like: str) -> list[Path]:
        return [path for path in sorted((self.data / name).glob(like)) if path.is_dir() and not path.is_symlink()]

    def folders(self, part: str) -> list[Path]:
        older = self.older() if part in ("app", "runtime", "older") else []
        if part == "older":
            return older
        if part == "app":
            return [self.data / "app", *(path for path in (self.data / "python").glob("[!.]*") if path not in older)]
        if part == "runtime":
            return [path for path in (self.data / "runtimes").glob("[0-9a-f]*") if path.is_dir() and path not in older]
        if part == "speech":
            asr = self.data / "asr"
            return [path for path in asr.glob("[!.]*") if path.is_dir()]
        if part == "browser":
            cache = places.browser_cache(Path.home())
            # A person may keep Playwright's browsers in a place of their own; that is never removed.
            return [cache] if cache.is_relative_to(self.data) else []
        if part == "ffmpeg":
            return [path for path in (self.data / "ffmpeg").glob("[!.]*")]
        if part in ("cutout", "alignment"):
            return [path for path in (self.data / part).glob("[!.]*") if path.is_dir()]
        if part == "fonts":
            return [self.fonts]
        return self.unfinished()

    def parts(self) -> list[dict]:
        """Every part there is something of, or that Clipen cannot do without."""
        needed = {"app": True, "runtime": True, "speech": self.release is not None, "browser": True}
        needed["ffmpeg"] = own_ffmpeg.needed(self.data, os.environ) or own_ffmpeg.installed(self.data) is not None
        download = {
            "speech": self.release.download_bytes if self.release else 0,
            "browser": 86_000_000,
            "ffmpeg": own_ffmpeg.download_bytes(),
            "cutout": self.cutout_release.model_bytes,
            "alignment": self.aligner_release.model_bytes if self.aligner_release else 0,
        }
        listed = []
        for part in (*KEPT_IN, "older", "unfinished"):
            size = _bytes(*self.folders(part))
            if size or needed.get(part):
                listed.append(
                    {
                        "id": part,
                        "bytes": size,
                        "needed": needed.get(part, False),
                        "removable": part in _REMOVABLE and size > 0,
                        "download_bytes": download.get(part, 0),
                    }
                )
        return listed

    # --- Whether everything is whole -------------------------------------------------------------------------

    def check(self, on_progress: Callable[[str, int, int], None]) -> dict:
        """{part: {files, broken: [names]}} for every part that is there; the program itself is the app's to check."""
        shell = self.browser()
        sizes = {
            "runtime": size_of(self.runtime),
            "speech": 0
            if self.speech is None or not self.speech.is_dir()
            else _bytes(self.speech / "model") + size_of(self.speech / "runtime"),
            "alignment": 0
            if self.aligner is None or not self.aligner.is_dir()
            else _bytes(self.aligner / "model") + size_of(self.aligner / "runtime"),
            "browser": 0 if shell is None else _bytes(shell),
            "ffmpeg": _bytes(self.ffmpeg),
            "cutout": 0
            if not self.cutout.is_dir()
            else _bytes(self.cutout / "model") + size_of(self.cutout / "runtime"),
            "fonts": _bytes(self.fonts),
        }
        total, done, result = max(1, sum(sizes.values())), 0, {}
        for part, size in sizes.items():
            read = 0

            def count(amount: int, part=part, before=done) -> None:
                nonlocal read
                read += amount
                on_progress(part, min(total, before + read), total)

            count(0)
            found = getattr(self, f"_check_{part}")(count)
            if found is not None:
                result[part] = found
            done += size
        return result

    def _environment(self, environment: Path, needed, count) -> dict:
        """A Python environment: its Python, and every file of its packages."""
        if not has_python(environment) or not _starts(environment):
            return {"files": 0, "broken": ["python"], "rebuild": True}
        found, bad = broken_packages(environment, needed, count)
        return {
            "files": found.files,
            "broken": sorted(f"{name}: {file}" for name, files in bad.items() for file in (files or ["*"])),
            "packages": sorted(bad),
        }

    def _check_runtime(self, count) -> dict:
        needed = [*required(self.repo / "requirements" / "runtime.txt"), "clipen", "pip"]
        return self._environment(self.runtime, needed, count)

    def _requirements(self) -> Path:
        assert self.release is not None
        return self.release.requirements_path(self.repo / "requirements" / "asr-runtime.txt")

    def _check_speech(self, count) -> dict | None:
        if self.release is None:
            return None
        if self.speech is None or not self.speech.is_dir():
            return {"files": 0, "broken": ["*"], "missing": True}
        found = self._environment(self.speech / "runtime", [*required(self._requirements()), "pip"], count)
        models = self._pinned(
            self.speech / "model", {name: (size, digest) for name, size, digest in self.release.files}, count
        )
        found["files"] += len(self.release.files)
        found["broken"] += [f"model/{name}" for name in models]
        return {**found, "model": models}

    @staticmethod
    def _pinned(folder: Path, files: dict[str, tuple[int, str]], count) -> list[str]:
        """Which of these files are missing or not the pinned ones."""
        bad = []
        for name, (size, digest) in files.items():
            path = folder / name
            try:
                whole = not path.is_symlink() and path.stat().st_size == size and digest_of(path) == digest
                count(size)
            except OSError:
                whole = False
            if not whole:
                bad.append(name)
        return bad

    def _check_browser(self, count) -> dict:
        shell = self.browser()
        if shell is None or not (shell / "INSTALLATION_COMPLETE").is_file():
            return {"files": 0, "broken": ["*"], "missing": True}
        note = shell.with_name(shell.name + ".files.json")
        present = {
            path.relative_to(shell).as_posix(): path
            for path in sorted(shell.rglob("*"))
            if path.is_file() and not path.is_symlink()
        }
        try:
            noted = json.loads(note.read_text(encoding="utf-8"))
            assert isinstance(noted, dict)
        except (OSError, ValueError, AssertionError):
            # Its maker gives no list of its files. Downloaded before Clipen kept one, it is asked to start, and
            # what is there now is noted for the next check.
            programs = [path for name, path in present.items() if _is_shell(name)]
            try:
                started = bool(programs) and subprocess.run(
                    [str(programs[0]), "--version"], capture_output=True, timeout=60, stdin=subprocess.DEVNULL
                ).returncode == 0  # fmt: skip
            except (OSError, subprocess.SubprocessError):
                started = False
            if not started:
                return {"files": len(present), "broken": ["*"]}
            note_browser(shell)
            return {"files": len(present), "broken": []}
        bad = []
        for name, digest in noted.items():
            path = present.get(name)
            if path is None or digest_of(path) != digest:
                bad.append(name)
            else:
                count(path.stat().st_size)
        return {"files": len(noted), "broken": bad}

    def _check_ffmpeg(self, count) -> dict | None:
        if own_ffmpeg.installed(self.data) is None:
            missing = own_ffmpeg.needed(self.data, os.environ)
            return {"files": 0, "broken": ["*"], "missing": True} if missing else None
        bad = own_ffmpeg.broken(self.data)
        count(_bytes(self.ffmpeg))
        return {"files": 2, "broken": bad}

    def _on_demand(self, environment: Path, packages_, count) -> dict:
        """The packages of a part that is set up when it is first used. Those of a version with another Python are whole,
        and built again on this one the next time."""
        from clipen.own_python import built_here

        if places.venv_python(environment).is_file() and not built_here(environment) and _starts(environment):
            return {"files": 0, "broken": []}
        return self._environment(environment, required_names(packages_), count)

    def _check_cutout(self, count) -> dict | None:
        if not self.cutout.is_dir():
            return None  # Downloaded the first time something is cut out.
        found = self._on_demand(self.cutout / "runtime", self.cutout_release.packages, count)
        files = {name: (size, digest) for name, size, digest in self.cutout_release.files}
        models = self._pinned(self.cutout / "model", files, count)
        found["files"] += len(files)
        found["broken"] += [f"model/{name}" for name in models]
        return {**found, "model": models}

    def _check_alignment(self, count) -> dict | None:
        """What times words to the sound. On Windows it runs in speech recognition's packages and brings none."""
        if self.aligner is None or self.aligner_release is None or not self.aligner.is_dir():
            return None  # Downloaded the first time words are timed.
        found: dict = {"files": 0, "broken": []}
        if not self.aligner_release.shared_with:
            found = self._on_demand(self.aligner / "runtime", self.aligner_release.packages, count)
        files = {name: (size, digest) for name, size, digest in self.aligner_release.files}
        models = self._pinned(self.aligner / "model", files, count)
        found["files"] += len(files)
        found["broken"] += [f"model/{name}" for name in models]
        return {**found, "model": models}

    def _check_fonts(self, count) -> dict | None:
        """Fonts the AI fetched by name. Google Fonts' own are not pinned, so their first bytes are looked at,
        and compared when Clipen noted what it fetched."""
        folders = [path for path in self.fonts.glob("*") if path.is_dir()] if self.fonts.is_dir() else []
        if not folders:
            return None
        bad = []
        for folder in folders:
            try:
                entry = json.loads((folder / "font.json").read_text(encoding="utf-8"))
                font = self.fonts / entry["path"]
                with font.open("rb") as source:
                    whole = source.read(4) in _FONT_STARTS
                if entry.get("sha256"):
                    whole = digest_of(font) == entry["sha256"]
                count(font.stat().st_size)
            except (OSError, ValueError, KeyError, TypeError):
                whole = False
            if not whole:
                bad.append(folder.name)
        return {"files": len(folders), "broken": bad}

    # --- Putting right only what is not whole ----------------------------------------------------------------

    def repair(self, found: dict, on_step: Callable[[str, bool], None]) -> None:
        """Get the damaged and missing files again. What setup downloads anyway is only cleared for it here: a
        damaged model file, the browser, the video tools."""
        for part, state in found.items():
            if not state.get("broken") or state.get("missing"):
                continue

            def waiting(waits: bool, part=part) -> None:
                on_step(part, waits)

            on_step(part, False)
            getattr(self, f"_repair_{part}")(state, waiting)

    def _packages(self, environment: Path, state: dict, requirements: Path | None, waiting) -> bool:
        """Install the damaged packages again, in the versions they had. False when the environment has to be
        built anew, which setup does."""
        names = state.get("packages", [])
        if state.get("rebuild") or "pip" in names or "setuptools" in names:
            return False
        if not names:
            return True
        lines = {} if requirements is None else required(requirements)
        present = packages(environment)
        wanted = []
        for name in names:
            if name == "clipen":
                continue
            version = present[name][0].name.removesuffix(".dist-info").rsplit("-", 1)[-1] if name in present else None
            line = lines.get(name) or (f"{name}=={version}" if version else None)
            if line is None:
                return False
            wanted.append(line)
        sources = []
        if requirements is not None:
            text = requirements.read_text(encoding="utf-8")
            sources = [line.strip() for line in text.splitlines() if re.match(r"\s*--(extra-)?index-url\b", line)]
        listed = environment.parent / f".repair-{environment.name}.txt"
        listed.write_text("\n".join([*sources, *wanted]) + "\n", encoding="utf-8")
        pip = [str(places.venv_python(environment)), "-m", "pip", "install", "--no-deps", "--force-reinstall"]
        commands = []
        if wanted:
            commands.append([*pip, "--only-binary=:all:", "--ignore-requires-python", "--resume-retries", "20", "-r", str(listed)])  # fmt: skip
        if "clipen" in names:
            commands.append([*pip, "--no-build-isolation", "--editable", str(self.repo)])
        try:
            for command in commands:
                patiently(lambda command=command: _run(command, self.data), waiting=waiting)
        except _NotRepaired:
            return False
        finally:
            listed.unlink(missing_ok=True)
        return True

    def _repair_runtime(self, state, waiting) -> None:
        if not self._packages(self.runtime, state, self.repo / "requirements" / "runtime.txt", waiting):
            _drop(self.runtime / "clipen-runtime.json")  # Setup builds a new one in its place.

    def _repair_speech(self, state, waiting) -> None:
        assert self.speech is not None
        for name in state.get("model", []):
            _drop(self.speech / "model" / name)
        if not self._packages(self.speech / "runtime", state, self._requirements(), waiting):
            _drop(self.speech / "receipt.json")

    def _repair_browser(self, state, waiting) -> None:
        shell = self.browser()
        if shell is not None:
            _drop(shell.with_name(shell.name + ".files.json"))
            _drop(shell)

    def _repair_ffmpeg(self, state, waiting) -> None:
        _drop(self.ffmpeg)

    def _repair_cutout(self, state, waiting) -> None:
        files = {name: (url, size, digest) for name, url, size, digest in self.cutout_release.downloads}
        for name in state.get("model", []):
            url, size, digest = files[name]
            _drop(self.cutout / "model" / name)
            (self.cutout / "model" / name).parent.mkdir(parents=True, exist_ok=True)
            fetch(url, self.cutout / "model" / name, size, digest, waiting=waiting)
        if not self._packages(self.cutout / "runtime", state, None, waiting):
            # Built again, with the model kept, the next time something is cut out.
            _drop(self.cutout / "runtime")

    def _repair_alignment(self, state, waiting) -> None:
        assert self.aligner is not None and self.aligner_release is not None
        for name, url, size, digest in self.aligner_release.downloads:
            if name in state.get("model", []):
                _drop(self.aligner / "model" / name)
                (self.aligner / "model" / name).parent.mkdir(parents=True, exist_ok=True)
                fetch(url, self.aligner / "model" / name, size, digest, waiting=waiting)
        if not self.aligner_release.shared_with and not self._packages(self.aligner / "runtime", state, None, waiting):
            # Built again, with the model kept, the next time words are timed.
            _drop(self.aligner / "runtime")

    def _repair_fonts(self, state, waiting) -> None:
        from clipen.rendering import fetched_fonts

        for name in state["broken"]:
            folder = self.fonts / name
            try:
                family = json.loads((folder / "font.json").read_text(encoding="utf-8"))["family"]
            except (OSError, ValueError, KeyError, TypeError):
                family = name
            _drop(folder)

            def again(family=family) -> None:
                try:
                    fetched_fonts.fetch(family)
                except fetched_fonts.FontUnavailable as error:
                    if error.offline:
                        raise FetchError("offline") from error

            patiently(again, waiting=waiting)

    def remove(self, part: str) -> None:
        if part not in _REMOVABLE:
            raise ValueError(part)
        for folder in self.folders(part):
            _drop(folder)


class _NotRepaired(RuntimeError):
    pass


# TrueType, OpenType, a collection of either, and Apple's own TrueType.
_FONT_STARTS = (b"\0\1\0\0", b"OTTO", b"ttcf", b"true")


def required_names(lines) -> list[str]:
    return [canonical(re.split(r"[<>=!~]", line, maxsplit=1)[0]) for line in lines]


def _starts(environment: Path) -> bool:
    try:
        command = [str(places.venv_python(environment)), "-I", "-c", ""]
        return subprocess.run(command, capture_output=True, timeout=60, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _is_shell(name: str) -> bool:
    return Path(name).stem in ("headless_shell", "chrome-headless-shell") and Path(name).suffix in ("", ".exe")


def note_browser(shell: Path) -> None:
    """Keep the SHA-256 of each of the browser's files, just after it was downloaded, to compare with later."""
    noted = {
        path.relative_to(shell).as_posix(): digest_of(path)
        for path in sorted(shell.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }
    shell.with_name(shell.name + ".files.json").write_text(json.dumps(noted), encoding="utf-8")


def _drop(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _run(command: list[str], folder: Path) -> None:
    done = subprocess.run(
        command,
        cwd=folder,
        env={**sealed_environment(os.environ), "PIP_NO_INPUT": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if done.returncode != 0:
        text = done.stdout.decode("utf-8", "replace")
        reason = trouble(text)
        if reason is not None:
            raise FetchError(reason)
        print(text[-4000:], flush=True)  # For the app's log.
        raise _NotRepaired(command[-1])


def main(arguments: list[str], repo_root: Path) -> int:
    from clipen.bootstrap import _bootstrap_lock

    data = places.data_root()
    files = Files(data, repo_root)
    note = data / _FOUND
    step, rest = arguments[0], arguments[1:]
    if step == "list" and not rest:
        tell(parts=files.parts(), folder=str(data))
        return 0
    if step == "check" and not rest:
        last = None

        def progress(part: str, done: int, total: int) -> None:
            nonlocal last
            now = (part, done * 100 // total)
            if now != last:
                last = now
                tell(part=part, percent=now[1])

        found = files.check(progress)
        note.write_text(json.dumps(found), encoding="utf-8")
        tell(result={part: {"files": state["files"], "broken": len(state["broken"])} for part, state in found.items()})
        for part, state in found.items():
            for name in state["broken"][:50]:
                print(f"not whole: {part}: {name}", flush=True)  # For the app's log.
        return 0
    try:
        (data / "runtimes").mkdir(mode=0o700, parents=True, exist_ok=True)
        with _bootstrap_lock(data / "runtimes"):
            if step == "repair" and not rest:
                files.repair(
                    json.loads(note.read_text(encoding="utf-8")), lambda part, waits: tell(part=part, waiting=waits)
                )
                note.unlink()
                return 0
            if step == "remove" and len(rest) == 1:
                files.remove(rest[0])
                return 0
    except FetchError as error:
        tell(problem=error.kind if error.kind in ("offline", "disk") else "failed")
        return 1
    except OSError as error:
        print(error, flush=True)
        tell(problem=trouble(str(error)) or "failed")
        return 1
    return 2
