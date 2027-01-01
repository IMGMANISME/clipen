"""Change over to a newer model without risk, and back again.

The newer model is fetched beside the one in use, checked file by file, and tried on the same short samples. Only when
it does about as well does Clipen change over. Whatever goes wrong before that, the model in use is untouched and stays
in use. Run while Clipen is closed: `clipen models`, or the desktop app's list of downloaded files."""

from __future__ import annotations

import json
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Sequence

from clipen import file_lock, places, trial
from clipen.i18n import tr

from . import choice, compare
from .catalog import JOBS, Release, catalog, releases

Progress = Callable[[dict], None]
PREFIX = "CLIPEN_FILES "


class Failed(RuntimeError):
    """Nothing was changed. `kind`: offline, disk, busy, cancelled, nothing (nothing newer, or nothing to go back to),
    not_as_good (it was tried and did not do here), or failed."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def job_name(job: str) -> str:
    return {
        "speech": tr("語音辨識", "Speech recognition"),
        "alignment": tr("字幕對時", "Caption timing"),
        "cutout": tr("去背", "Cutout"),
    }.get(job, job)


def in_use(data_root: Path, job: str) -> Release | None:
    """The model of a job that is set up on this computer; None when it has none."""
    if job == "speech":
        from clipen.asr_release import choose_release

        release = choose_release(data_root)
    elif job == "alignment":
        from clipen.editing.alignment_setup import alignment_supported, release_for

        release = release_for(data_root) if alignment_supported() else None
    else:
        release = choice.active(data_root, job, "windows" if places.WINDOWS else "mac")
    return release if release is not None and choice.root(data_root, release).is_dir() else None


def overview(data_root: Path) -> list[dict]:
    """For each job that is set up: the model in use, a newer one if the list has it, and the one to go back to."""
    found = []
    for job in JOBS:
        now = in_use(data_root, job)
        if now is None:
            continue
        new = choice.offered(data_root, job, now.target)
        before = choice.previous(data_root, job, now.target)
        found.append(
            {
                "job": job,
                "name": now.model_name,
                "newer": None
                if new is None
                else {"name": new.model_name, "download_bytes": new.download_bytes, "extra_bytes": new.installed_bytes},
                "before": None
                if before is None
                else {
                    "name": before.model_name,
                    "download_bytes": 0 if choice.root(data_root, before).is_dir() else before.download_bytes,
                },
            }
        )
    return found


@contextmanager
def _alone(data_root: Path, job: str) -> Iterator[None]:
    place = choice.folder(data_root, job)
    place.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (place / "change.lock").open("a+b") as lock:
        if not file_lock.lock(lock.fileno(), blocking=False):
            raise Failed("busy", tr("正在換模型，請等它做完。", "A model is already being changed."))
        try:
            yield
        finally:
            file_lock.unlock(lock.fileno())


_KINDS = {
    "asr_offline": "offline",
    "asr_disk_full": "disk",
    "asr_disk_space_insufficient": "disk",
    "cancelled": "cancelled",
    "user_cancelled": "cancelled",
    "alignment_disk_space": "disk",
    "cutout_disk_space": "disk",
    "cutout_offline": "offline",
    # It is here and whole, and cannot run on this computer: as good as a failed comparison.
    "asr_gpu_unusable": "not_as_good",
}


def _speech_manager(data_root: Path, requirements: Path, release: Release):
    from clipen.analysis.setup import ASRSetupManager

    return ASRSetupManager(data_root, requirements, release=release, beside=True)


def _install(
    data_root: Path, requirements: Path, release: Release, cancel: threading.Event, progress: Progress
) -> None:
    """Put a release on the disk, whole and checked; one that is there already is only checked."""
    from clipen.projects import ProjectError

    if release.job == "speech":
        from clipen.analysis.setup import ASRSetupError
        from clipen.asr_release import NOTICE_VERSION

        try:
            manager = _speech_manager(data_root, requirements, release)
            try:
                manager.start_install(NOTICE_VERSION)
                while (status := manager.status()).state.value == "installing":
                    progress({"percent": status.progress_percent, "waiting": status.phase == "waiting"})
                    if cancel.wait(0.2):
                        manager.cancel_install()
                        raise Failed("cancelled")
                if status.state.value != "ready":
                    code = status.error_code or status.phase
                    raise Failed(_KINDS.get(code, "failed"), code)
            finally:
                manager.close(timeout=10)
        except ASRSetupError as error:
            raise Failed(_KINDS.get(error.code, "failed"), error.code) from error
        return
    if release.job == "alignment":
        from clipen.editing.alignment_setup import install_runtime
    else:
        from clipen.editing.cutout_setup import install_runtime

    def told(value: dict) -> None:
        done, total = value.get("completed_bytes", 0), value.get("total_bytes") or 0
        progress({"percent": 10 + done * 85 // total if total else 2, "waiting": False})

    try:
        install_runtime(data_root, cancel, told, release=release)
    except ProjectError as error:
        raise Failed(_KINDS.get(error.code, "failed"), f"{error.code}: {error}") from error
    except OSError as error:
        from clipen.fetch import trouble

        # The aligner's download has no way to go on by itself: a dropped line is told as one.
        raise Failed(trouble(str(error)) or "offline", str(error)) from error


def _aligner(data_root: Path, binding, cancel: threading.Event):
    """What compare.alignment calls: an installed aligner, by its Python, model folder and device."""
    import tempfile

    from clipen.editing.alignment import run_alignment, time_grid

    def align(audio: Path, text: str, language: str):
        with tempfile.TemporaryDirectory() as folder:
            words = run_alignment(
                data_root, audio, text, language, Path(folder).resolve() / "words.json", cancel, binding=binding
            )
        return words, time_grid(binding[1])

    return align


def _compare_alignment(data_root: Path, new_binding, old_binding, cancel: threading.Event) -> dict:
    if new_binding is None:
        raise compare.NotAsGood("the new aligner is not whole")
    old = None if old_binding is None else _aligner(data_root, old_binding, cancel)
    return compare.alignment(_aligner(data_root, new_binding, cancel), old)


def _compare(data_root: Path, requirements: Path, new: Release, now: Release, cancel: threading.Event) -> dict:
    if new.job == "speech":
        hears = _speech_manager(data_root, requirements, new).runtime_binding()
        heard = _speech_manager(data_root, requirements, now).runtime_binding()
        if hears is None:
            raise compare.NotAsGood("the new recognizer is not whole")
        found = compare.speech(hears[0], None if heard is None else heard[0], cancel)
        aligner = in_use(data_root, "alignment")
        if aligner is not None and aligner.shared_with == "speech":
            # Words are timed in the recognizer's own runtime: a new one has to do that too.
            from clipen.asr_release import release_root, runtime_python_path
            from clipen.editing.alignment_setup import alignment_binding

            old = alignment_binding(data_root)
            if old is not None:
                python = release_root(data_root, new) / runtime_python_path(new)
                found["alignment"] = _compare_alignment(data_root, (python, old[1], new.device), old, cancel)
        return found
    if new.job == "alignment":
        from clipen.editing.alignment_setup import alignment_binding

        return _compare_alignment(data_root, alignment_binding(data_root, new), alignment_binding(data_root), cancel)
    from clipen.editing.cutout import run_cutout

    def cut(release: Release):
        return lambda picture, box, output: run_cutout(data_root, picture, box, output, cancel, release=release)

    return compare.cutout(cut(new), cut(now))


def upgrade(
    data_root: Path,
    job: str,
    requirements: Path,
    cancel: threading.Event | None = None,
    progress: Progress = lambda _: None,
    *,
    again: bool = False,
) -> dict:
    """Change over to the newest model of a job. `again` also takes one that was tried here before and did not do."""
    cancel = cancel or threading.Event()
    now = in_use(data_root, job)
    new = None if now is None else choice.offered(data_root, job, now.target)
    if now is not None and new is None and again:
        newest = releases(job, now.target)[-1]
        new = newest if choice.newer(newest, now) else None
    if now is None or new is None:
        raise Failed("nothing", tr("已經是最新的模型。", "This is already the newest model."))
    with _alone(data_root, job):
        # Written first: whatever happens to this process, the model in use stays the one in use.
        choice.hold(data_root, now)
        # Never three at once: the one before this one makes room.
        older = choice.previous(data_root, job, now.target)
        if older is not None and older != new:
            choice.forget(data_root, older)
        try:
            _install(data_root, requirements, new, cancel, progress)
            progress({"percent": 97, "comparing": True})
            found = _compare(data_root, requirements, new, now, cancel)
        except Failed as error:
            if error.kind == "not_as_good":
                _turn_down(data_root, now, new, str(error))
            raise
        except Exception as error:  # noqa: BLE001 - whatever a model that does not work raises, the old one stays.
            if cancel.is_set() or getattr(error, "code", "") in ("cancelled", "user_cancelled"):
                raise Failed("cancelled") from error
            why = str(error) or type(error).__name__
            _turn_down(data_root, now, new, why)
            raise Failed("not_as_good", why) from error
        choice.switch(data_root, now, new)
        choice.tidy(data_root, job, new.target)
    return {"job": job, "name": new.model_name, "before": now.model_name, "compared": found}


def _turn_down(data_root: Path, now: Release, new: Release, why: str) -> None:
    choice.refuse(data_root, now, new, why)
    choice.forget(data_root, new)


def back(
    data_root: Path,
    job: str,
    requirements: Path,
    cancel: threading.Event | None = None,
    progress: Progress = lambda _: None,
) -> dict:
    """Use the model before again: at once while it is still here, after a download when it was cleared away."""
    now = in_use(data_root, job)
    before = None if now is None else choice.previous(data_root, job, now.target)
    if now is None or before is None:
        raise Failed("nothing", tr("沒有可以換回的模型。", "There is no earlier model to go back to."))
    with _alone(data_root, job):
        _install(data_root, requirements, before, cancel or threading.Event(), progress)
        choice.switch(data_root, now, before, went_back=True)
    return {"job": job, "name": before.model_name, "before": now.model_name}


def tidy(data_root: Path) -> list[str]:
    """Clear away earlier models that were kept long enough. Called when Clipen starts; never a reason not to."""
    from clipen.running import running_instances

    changed = [job for job in JOBS if choice.changed(data_root, job)]
    # Another Clipen, started before the change, may still be using the earlier one.
    if not changed or running_instances(data_root):
        return []
    gone = []
    for job in changed:
        try:
            now = in_use(data_root, job)
            if now is not None:
                gone += choice.tidy(data_root, job, now.target)
        except OSError:
            pass
    return gone


def notice(data_root: Path) -> str | None:
    """One line for the terminal when a newer model waits; nothing is fetched before the person asks."""
    if not any(len(releases(job, target)) > 1 for job, target in {(r.job, r.target) for r in catalog().releases}):
        return None
    waiting = [job_name(one["job"]) for one in overview(data_root) if one["newer"]]
    if not waiting:
        return None
    names = tr("、", ", ").join(waiting)
    return tr(f"{names}有新的模型：clipen models", f"A newer model is out for: {names}. See clipen models")


def _size(count: int) -> str:
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{max(1, round(count / 1e6))} MB"


_SAY = {
    "offline": lambda why: tr(
        "網路斷了，還沒換。現在的模型照常可用，下次會接著下載。",
        "The internet dropped, so nothing changed. The model in use still works, and the download carries on next time.",
    ),
    "disk": lambda why: tr(
        "硬碟空間不夠，還沒換。現在的模型照常可用。",
        "The disk is full, so nothing changed. The model in use still works.",
    ),
    "cancelled": lambda why: tr("已取消，現在的模型照常可用。", "Cancelled. The model in use still works."),
    "not_as_good": lambda why: tr(
        f"新模型在這台電腦沒有通過比對，所以沒有換，也已經移除。現在的模型照常可用。（{why}）",
        f"The new model did not pass the comparison here, so nothing changed and it was removed. "
        f"The model in use still works. ({why})",
    ),
    "failed": lambda why: tr(
        f"沒有換成，現在的模型照常可用。（{why}）", f"It was not changed. The model in use still works. ({why})"
    ),
}


def main(arguments: Sequence[str], data_root: Path, requirements: Path) -> int:
    """`clipen models`, `clipen models upgrade [job]`, `clipen models back <job>`. The desktop app reads the
    CLIPEN_FILES lines; a terminal gets the same in words."""
    from clipen.running import running_instances
    from clipen.terminal import Terminal

    terminal, app = Terminal(), places.desktop_app()
    step, rest = (arguments[0], list(arguments[1:])) if arguments else ("list", [])
    listed = overview(data_root)
    if step == "list" and not rest:
        if app:
            print(PREFIX + json.dumps({"models": listed}, ensure_ascii=False), flush=True)
            return 0
        if not listed:
            terminal.step(tr("這台電腦還沒有下載模型", "No model has been downloaded here yet"))
        for one in listed:
            terminal.step(f"{job_name(one['job'])}{tr('：', ': ')}{one['name']}")
            if one["newer"]:
                size, name = _size(one["newer"]["download_bytes"]), one["newer"]["name"]
                line = tr(f"有新的：{name}（下載約 {size}）", f"newer: {name} (about {size} to download)")
                terminal.write(terminal.dim(f"   {line} · clipen models upgrade {one['job']}"))
            if one["before"]:
                line = tr(f"可以換回：{one['before']['name']}", f"go back to: {one['before']['name']}")
                terminal.write(terminal.dim(f"   {line} · clipen models back {one['job']}"))
        return 0
    if (
        step not in ("upgrade", "back")
        or len(rest) > 1
        or (rest and rest[0] not in JOBS)
        or (step == "back" and not rest)
    ):
        Terminal(sys.stderr).error(
            tr("用法：clipen models [upgrade [", "Usage: clipen models [upgrade [")
            + "|".join(JOBS)
            + "] | back <"
            + "|".join(JOBS)
            + ">]"
        )
        return 2
    if not app and running_instances(data_root):
        Terminal(sys.stderr).error(
            tr("請先關閉 Clipen（clipen stop）再換模型。", "Close Clipen first (clipen stop), then change models.")
        )
        return 1
    jobs = rest or [one["job"] for one in listed if one["newer"]]
    if not jobs:
        terminal.step(tr("都是最新的模型", "Every model is the newest"))
        return 0
    status = 0
    for job in jobs:
        last: list = [None, 0.0]

        def told(value: dict, job=job, last=last) -> None:
            shown = (value["percent"], value.get("waiting"), value.get("comparing"))
            if shown == last[0] or (not app and time.monotonic() - last[1] < 5 and not value.get("comparing")):
                return
            last[:] = [shown, time.monotonic()]
            if app:
                print(PREFIX + json.dumps({"part": job, **value}, ensure_ascii=False), flush=True)
            else:
                doing = (
                    tr("比對新舊模型", "comparing the two models") if value.get("comparing") else f"{value['percent']}%"
                )
                terminal.write(terminal.dim(f"   {job_name(job)} {doing}"))

        try:
            if step == "upgrade":
                done = upgrade(data_root, job, requirements, progress=told, again=bool(rest))
                if app or trial.TRIAL:  # The app keeps it in its log; a person at a terminal reads the sentence below.
                    compared = json.dumps(done["compared"], ensure_ascii=False)
                    print(
                        f"model changed: {job}: {done['before']} -> {done['name']} {compared}",
                        file=sys.stderr,
                        flush=True,
                    )
            else:
                done = back(data_root, job, requirements, progress=told)
        except Failed as error:
            status = 1
            text = _SAY.get(error.kind, str)(str(error))
            if app:
                print(PREFIX + json.dumps({"kept": {"job": job, "kind": error.kind, "message": text}}, ensure_ascii=False), flush=True)  # fmt: skip
                status = 0
            else:
                Terminal(sys.stderr).error(f"{job_name(job)}{tr('：', ': ')}{text}")
            continue
        except KeyboardInterrupt:
            return 130
        if app:
            print(PREFIX + json.dumps({"changed": done}, ensure_ascii=False), flush=True)
        else:
            terminal.step(
                tr(
                    f"{job_name(job)}已換成 {done['name']}；不合用可以輸入 clipen models back {job} 換回",
                    f"{job_name(job)} now uses {done['name']}; to go back, type clipen models back {job}",
                )
            )
    return status
