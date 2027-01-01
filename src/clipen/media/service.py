"""Single-worker orchestration for recoverable, source-read-only inventories."""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol

from clipen.first_come import preparing, somebody_waits
from clipen.projects import mounts
from clipen.projects.models import DirectoryRole, ProjectError

from .discovery import DiscoveredAsset, DiscoveryError, MediaDiscovery
from .disk_speed import DiskSpeeds
from .models import (
    AssetCandidate,
    InventoryRoot,
    InventoryRun,
    InventoryState,
    ItemStatus,
    ProbeStatus,
)
from .probe import FFprobeAdapter, MediaProbeError, MediaProbeResult
from .storage import InventoryRepository

_ITEM_PROBE_ERRORS = {
    "unsupported": ProbeStatus.UNSUPPORTED,
    "unreadable": ProbeStatus.UNREADABLE,
    "entry_unreadable": ProbeStatus.UNREADABLE,
    "entry_not_regular": ProbeStatus.CHANGED,
    "timeout": ProbeStatus.TIMEOUT,
    "changed": ProbeStatus.CHANGED,
}
_STAGE_BATCH_SIZE = 32
# Files looked into side by side: most of what one takes is its program starting, and a disk answers several at once.
_BESIDE = 4
# What is known of the files is there to be seen after this long, however few they are.
_STAGE_SECONDS = 0.4


class _Discovery(Protocol):
    def scan(self, root: InventoryRoot, cancel: threading.Event | None = None) -> Iterable[DiscoveredAsset]: ...


class _Probe(Protocol):
    def version(self) -> str: ...

    def probe(
        self,
        root: InventoryRoot,
        asset: DiscoveredAsset,
        cancel: threading.Event | None = None,
    ) -> MediaProbeResult: ...


@dataclass(frozen=True)
class _Job:
    project_id: str
    run_id: str


class InventoryCoordinator:
    """Runs one bounded inventory at a time without blocking HTTP requests."""

    def __init__(
        self,
        repository: InventoryRepository,
        *,
        discovery_factory: Callable[[], _Discovery] = MediaDiscovery,
        probe_factory: Callable[[], _Probe] = FFprobeAdapter,
        on_published: Callable[[str], None] | None = None,
    ) -> None:
        self.repository = repository
        self._on_published = on_published
        self._discovery_factory = discovery_factory
        self._probe_factory = probe_factory
        self._queue: queue.Queue[_Job | None] = queue.Queue()
        self._lock = threading.Lock()
        self._cancellations: dict[str, threading.Event] = {}
        self._of: dict[str, str] = {}  # {run: its project}, of those that are not over.
        self._projects: set[str] = set()
        self._worker: threading.Thread | None = None
        self._reading: str | None = None  # The run the worker is at.
        self._shutdown = threading.Event()
        self.disks = DiskSpeeds()
        self._found: dict[str, int] = {}  # {run: how many files its folders hold}, once they are listed.

    def found(self, run_id: str) -> int | None:
        """How many files a check that is going on has to look into, as soon as that is known."""
        return self._found.get(run_id)

    def recover_incomplete(self, project_ids: Iterable[str]) -> int:
        """Mark work left by a dead controller as interrupted."""
        recovered = 0
        for project_id in project_ids:
            recovered += self.repository.interrupt_incomplete(project_id)
        return recovered

    def start(self, project_id: str, request_id: object, expected_revision: object) -> InventoryRun:
        run, created = self.repository.create_run_with_status(project_id, request_id, expected_revision)
        if not created:
            return run
        self.leave(project_id)
        with self._lock:
            if self._shutdown.is_set():
                self.repository.transition(
                    project_id,
                    run.run_id,
                    InventoryState.INTERRUPTED,
                    phase="interrupted",
                    error_code="controller_stopped",
                )
                return self.repository.get_run(project_id, run.run_id)
            self._projects.add(project_id)
            self._cancellations[run.run_id], self._of[run.run_id] = threading.Event(), project_id
            self._ensure_worker_locked()
            self._queue.put(_Job(project_id, run.run_id))
        return run

    def leave(self, project_id: str) -> None:
        """Lets go of every check of footage the project no longer has. Nothing waits for one that is still reading a slow disk."""
        self.repository.leave_others(project_id)
        with self._lock:
            going = self.repository.incomplete(project_id)
            for run_id in [run for run, project in self._of.items() if project == project_id and run not in going]:
                self._cancellations[run_id].set()
                if self._reading == run_id:
                    # It ends by itself once the disk lets go of it; what comes next has a worker of its own.
                    self._worker = self._reading = None
                    self._ensure_worker_locked()

    def cancel(self, project_id: str, run_id: object) -> InventoryRun:
        run = self.repository.request_cancel(project_id, run_id)
        if run.state in {InventoryState.CANCELLING, InventoryState.CANCELLED}:
            with self._lock:
                event = self._cancellations.get(run.run_id)
                if event is not None:
                    event.set()
        return run

    def close(self, timeout: float = 3) -> None:
        with self._lock:
            if self._shutdown.is_set():
                return
            self._shutdown.set()
            for event in self._cancellations.values():
                event.set()
            worker = self._worker
            self._queue.put(None)
        if worker is not None:
            worker.join(max(0, timeout))
        for project_id in tuple(self._projects):
            self.repository.interrupt_incomplete(project_id)

    def _ensure_worker_locked(self) -> None:
        if self._worker is not None:
            return
        self._worker = threading.Thread(
            target=self._work_loop,
            name="clipen-media-inventory",
            daemon=True,
        )
        self._worker.start()

    def _work_loop(self) -> None:
        while True:
            job = self._queue.get()
            try:
                if job is None:
                    return
                from clipen.power import staying_awake

                with self._lock:
                    self._reading = job.run_id
                with staying_awake():
                    self._execute(job)
            finally:
                self._queue.task_done()
            with self._lock:
                if self._worker is not threading.current_thread():
                    return
                self._reading = None

    def _execute(self, job: _Job) -> None:
        with self._lock:
            cancel = self._cancellations.get(job.run_id)
        if cancel is None:
            return
        try:
            queued = self.repository.get_run(job.project_id, job.run_id)
            if queued.state is not InventoryState.QUEUED:
                return
            if self._shutdown.is_set():
                self._finish_stopped(job)
                return
            running = self.repository.transition(
                job.project_id,
                job.run_id,
                InventoryState.RUNNING,
                phase="inspecting",
            )
            discovery = self._discovery_factory()
            prober = self._probe_factory()
            prober.version()
            files = []
            for root in running.roots:
                for discovered in discovery.scan(root, cancel):
                    if cancel.is_set():
                        self._finish_cancel(job)
                        return
                    files.append((root, discovered))
            # As the page has them, so that what comes to be known stands behind what is there already.
            files.sort(key=lambda one: (one[1].relative_path.rsplit("/", 1)[-1].lower(), one[1].relative_path))
            self._found[job.run_id] = len(files)
            with somebody_waits():
                self.disks.look(job.project_id, [f for f in files if f[0].role is DirectoryRole.SOURCE], cancel, busy=preparing())
                self._look_into(job, prober, files, cancel)
            if cancel.is_set():
                self._finish_cancel(job)
                return
            # A disk that was pulled out meanwhile leaves files nobody could read: they are not broken, and nothing is said of them.
            for root in running.roots:
                if mounts.number(root.canonical_path) != root.inode:
                    raise DiscoveryError("root_unavailable")
            self.repository.publish(job.project_id, job.run_id)
            for root in running.roots:
                mounts.remember(self.repository.projects.root / job.project_id, root.canonical_path)
            if self._on_published is not None:
                self._on_published(job.project_id)
        except DiscoveryError as error:
            if error.code == "cancelled":
                self._finish_cancel(job)
            else:
                self._fail(job, error.code)
        except MediaProbeError as error:
            if error.code == "cancelled":
                self._finish_cancel(job)
            else:
                self._fail(job, error.code)
        except ProjectError as error:
            self._settle_conflict(job, error.code)
        except Exception:
            self._fail(job, "inventory_internal_error")
        finally:
            with self._lock:
                self._cancellations.pop(job.run_id, None)
                self._of.pop(job.run_id, None)
                self._found.pop(job.run_id, None)

    def _look_into(self, job: _Job, prober: _Probe, files: list, cancel: threading.Event) -> None:
        """Looks into the files, several at a time, and stores what is known of them as it comes, in the order they lie in the folders."""
        waiting, batch, stored = deque(files), [], time.monotonic()
        going: deque = deque()
        with ThreadPoolExecutor(_BESIDE, "clipen-media-probe") as pool:
            try:
                while (waiting or going) and not cancel.is_set():
                    while waiting and len(going) < _BESIDE * 2:
                        going.append(pool.submit(self._inspect, prober, *waiting.popleft(), cancel))
                    # What is known is shown, though the next file may take long.
                    wait([going[0]], timeout=_STAGE_SECONDS)
                    if going[0].done():
                        batch.append(going.popleft().result())
                    if not batch:
                        continue
                    if len(batch) >= _STAGE_BATCH_SIZE or time.monotonic() - stored > _STAGE_SECONDS:
                        self.repository.stage_items(job.project_id, job.run_id, tuple(batch))
                        batch, stored = [], time.monotonic()
            finally:
                for one in going:
                    one.cancel()
        if batch and not cancel.is_set():
            self.repository.stage_items(job.project_id, job.run_id, tuple(batch))

    @staticmethod
    def _inspect(
        prober: _Probe,
        root: InventoryRoot,
        discovered: DiscoveredAsset,
        cancel: threading.Event,
    ) -> AssetCandidate:
        if not discovered.should_probe:
            issue_code = discovered.issue_code or "non_media"
            status = ItemStatus.NEEDS_ATTENTION if issue_code == "entry_unreadable" else ItemStatus.IGNORED
            return AssetCandidate(
                discovered.role,
                discovered.relative_path,
                discovered.kind,
                status,
                issue_code,
                None,
                None,
                None,
                None,
            )
        try:
            result = prober.probe(root, discovered, cancel)
        except MediaProbeError as error:
            if error.code == "cancelled" or error.code not in _ITEM_PROBE_ERRORS:
                raise
            has_version = error.has_version
            return AssetCandidate(
                discovered.role,
                discovered.relative_path,
                discovered.kind,
                ItemStatus.NEEDS_ATTENTION,
                f"probe_{error.code}",
                error.size_bytes if has_version else None,
                error.mtime_ns if has_version else None,
                error.fingerprint if has_version else None,
                _ITEM_PROBE_ERRORS[error.code] if has_version else None,
            )
        return AssetCandidate(
            discovered.role,
            discovered.relative_path,
            result.kind,
            ItemStatus.USABLE,
            None,
            result.size_bytes,
            result.mtime_ns,
            result.fingerprint,
            ProbeStatus.READY,
            result.summary,
            result.streams,
        )

    def _finish_cancel(self, job: _Job) -> None:
        if self._shutdown.is_set():
            self._finish_stopped(job)
            return
        current = self.repository.get_run(job.project_id, job.run_id)
        if current.state in {InventoryState.RUNNING, InventoryState.CANCELLING}:
            self.repository.transition(
                job.project_id,
                job.run_id,
                InventoryState.CANCELLED,
                phase="cancelled",
            )

    def _finish_stopped(self, job: _Job) -> None:
        current = self.repository.get_run(job.project_id, job.run_id)
        if current.state in {
            InventoryState.QUEUED,
            InventoryState.RUNNING,
            InventoryState.CANCELLING,
        }:
            self.repository.transition(
                job.project_id,
                job.run_id,
                InventoryState.INTERRUPTED,
                phase="interrupted",
                error_code="controller_stopped",
            )

    def _fail(self, job: _Job, code: str) -> None:
        try:
            current = self.repository.get_run(job.project_id, job.run_id)
            if any(mounts.is_away(root.canonical_path) for root in current.roots):
                code = "root_unavailable"  # Whatever it was that could not be read: its disk is gone.
            if current.state in {InventoryState.RUNNING, InventoryState.CANCELLING}:
                self.repository.transition(
                    job.project_id,
                    job.run_id,
                    InventoryState.FAILED,
                    phase="failed",
                    error_code=code,
                )
        except ProjectError:
            return

    def _settle_conflict(self, job: _Job, error_code: str) -> None:
        try:
            current = self.repository.get_run(job.project_id, job.run_id)
            if current.state is InventoryState.CANCELLING:
                self._finish_cancel(job)
            elif current.state is InventoryState.RUNNING:
                self._fail(job, error_code)
        except ProjectError:
            return
