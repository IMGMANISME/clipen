import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from clipen.media import (
    AssetKind,
    DiscoveredAsset,
    InventoryCoordinator,
    InventoryRepository,
    InventoryRoot,
    InventoryState,
    ItemStatus,
    MediaProbeError,
    MediaProbeResult,
    MediaStream,
)
from clipen.projects import DirectoryReference, DirectoryRole, ProjectRepository


class FakeProbe:
    def __init__(self) -> None:
        self.calls = 0

    def version(self) -> str:
        return "ffprobe version fake"

    def probe(self, root, asset, cancel=None) -> MediaProbeResult:
        self.calls += 1
        return MediaProbeResult(
            asset.kind,
            "a" * 64,
            asset.size_bytes,
            asset.mtime_ns,
            {"duration_seconds": "1.0", "format_names": ["mov"]},
            (MediaStream(0, "video", "h264", {"width": 320, "height": 180}),),
        )


class BlockingProbe:
    def __init__(self) -> None:
        self.started = threading.Event()

    def version(self) -> str:
        return "ffprobe version fake"

    def probe(self, root, asset, cancel=None) -> MediaProbeResult:
        self.started.set()
        while cancel is None or not cancel.wait(0.01):
            pass
        raise MediaProbeError("cancelled")


class MediaInventoryServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.projects = ProjectRepository(self.root / "projects")
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "clip.mov").write_bytes(b"synthetic-media")
        (self.source / "notes.txt").write_text("not media", encoding="utf-8")
        created = self.projects.create_project("request-service-create", "素材流程")
        identity = self.source.stat()
        self.project = self.projects.set_directory(
            created.project_id,
            "request-service-source",
            "b" * 64,
            created.revision,
            DirectoryReference(
                DirectoryRole.SOURCE,
                str(self.source.resolve()),
                str(self.source),
                "source",
                identity.st_dev,
                identity.st_ino,
                "2026-09-01T00:00:00+00:00",
            ),
        )
        self.repository = InventoryRepository(self.projects)
        self.coordinators: list[InventoryCoordinator] = []

    def tearDown(self) -> None:
        for coordinator in self.coordinators:
            coordinator.close()
        self.temporary.cleanup()

    def coordinator(self, probe) -> InventoryCoordinator:
        coordinator = InventoryCoordinator(
            self.repository,
            probe_factory=lambda: probe,
        )
        self.coordinators.append(coordinator)
        return coordinator

    def wait_terminal(self, run_id: str, timeout: float = 3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = self.repository.get_run(self.project.project_id, run_id)
            if run.state in {
                InventoryState.SUCCEEDED,
                InventoryState.FAILED,
                InventoryState.CANCELLED,
                InventoryState.INTERRUPTED,
            }:
                return run
            time.sleep(0.01)
        self.fail("inventory did not reach a terminal state")

    def test_background_inventory_publishes_only_after_all_items_are_staged(self) -> None:
        probe = FakeProbe()
        coordinator = self.coordinator(probe)
        before = (self.source / "clip.mov").read_bytes()
        run = coordinator.start(
            self.project.project_id,
            "request-service-success",
            self.project.revision,
        )

        finished = self.wait_terminal(run.run_id)
        self.assertEqual(finished.state, InventoryState.SUCCEEDED)
        self.assertEqual(
            finished.counts.to_public(),
            {"discovered": 2, "probed": 1, "usable": 1, "issues": 0, "ignored": 1},
        )
        self.assertEqual(self.repository.current_run(self.project.project_id), finished)
        self.assertEqual((self.source / "clip.mov").read_bytes(), before)
        self.assertEqual(probe.calls, 1)

        replay = coordinator.start(
            self.project.project_id,
            "request-service-success",
            self.project.revision,
        )
        self.assertEqual(replay, finished)
        self.assertEqual(probe.calls, 1)

    def test_files_are_looked_into_side_by_side_and_seen_before_the_last_is_known(self) -> None:
        for number in range(12):
            (self.source / f"more-{number}.mov").write_bytes(b"synthetic-media")
        last = threading.Event()

        class Slow(FakeProbe):
            going = most = begun = 0
            lock = threading.Lock()

            def probe(self, root, asset, cancel=None):
                with self.lock:
                    self.going += 1
                    self.most = max(self.most, self.going)
                    self.begun += 1
                    late = self.begun == 13
                if late:
                    last.wait(5)
                time.sleep(0.05)
                with self.lock:
                    self.going -= 1
                return super().probe(root, asset, cancel)

        probe, coordinator = (one := Slow()), self.coordinator(one)
        with mock.patch("clipen.media.service._STAGE_SECONDS", 0.05):
            run = coordinator.start(self.project.project_id, "request-side-by-side", self.project.revision)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and self.repository.get_run(self.project.project_id, run.run_id).counts.discovered < 8:
                time.sleep(0.01)
            seen = self.repository.get_run(self.project.project_id, run.run_id)
            self.assertEqual((seen.state, seen.counts.discovered >= 8), (InventoryState.RUNNING, True))
            self.assertEqual(coordinator.found(run.run_id), 14)
            self.assertTrue(self.repository.list_items(self.project.project_id, run.run_id).items)
            self.assertIsNone(self.repository.current_run(self.project.project_id))
            last.set()
            finished = self.wait_terminal(run.run_id)
        self.assertEqual((finished.state, finished.counts.discovered), (InventoryState.SUCCEEDED, 14))
        self.assertGreater(probe.most, 1)
        while coordinator.found(run.run_id) is not None and time.monotonic() < deadline + 4:
            time.sleep(0.01)
        self.assertIsNone(coordinator.found(run.run_id))

    def test_a_check_of_a_folder_that_was_left_ends_even_while_its_disk_does_not_answer(self) -> None:
        stuck, let_go = threading.Event(), threading.Event()

        class Stuck(FakeProbe):
            def probe(self, root, asset, cancel=None):
                if root.canonical_path.endswith("source"):
                    stuck.set()
                    let_go.wait(10)
                return super().probe(root, asset, cancel)

        coordinator = self.coordinator(Stuck())
        first = coordinator.start(self.project.project_id, "request-left-first", self.project.revision)
        self.assertTrue(stuck.wait(2))
        other = self.root / "other"
        other.mkdir()
        (other / "new.mov").write_bytes(b"synthetic-media")
        identity = other.stat()
        changed = self.projects.set_directory(
            self.project.project_id, "request-left-source", "c" * 64, self.project.revision,
            DirectoryReference(DirectoryRole.SOURCE, str(other.resolve()), str(other), "other", identity.st_dev, identity.st_ino, "2026-09-02T00:00:00+00:00"),
        )  # fmt: skip
        coordinator.leave(self.project.project_id)
        second = coordinator.start(self.project.project_id, "request-left-second", changed.revision)
        self.assertEqual(self.wait_terminal(second.run_id).state, InventoryState.SUCCEEDED)
        self.assertNotIn(self.repository.get_run(self.project.project_id, first.run_id).state, {InventoryState.RUNNING, InventoryState.SUCCEEDED})
        let_go.set()
        time.sleep(0.2)
        self.assertEqual(self.repository.current_run(self.project.project_id).run_id, second.run_id)
        self.assertEqual([one.display_name for one in self.repository.list_items(self.project.project_id, second.run_id).items], ["new.mov"])

    def test_cancel_terminates_active_probe_without_publishing_partial_result(self) -> None:
        probe = BlockingProbe()
        coordinator = self.coordinator(probe)
        run = coordinator.start(
            self.project.project_id,
            "request-service-cancel",
            self.project.revision,
        )
        self.assertTrue(probe.started.wait(2))

        cancelling = coordinator.cancel(self.project.project_id, run.run_id)
        self.assertEqual(cancelling.state, InventoryState.CANCELLING)
        finished = self.wait_terminal(run.run_id)
        self.assertEqual(finished.state, InventoryState.CANCELLED)
        self.assertIsNone(self.repository.current_run(self.project.project_id))

    def test_probe_setup_failure_is_durable_and_does_not_publish(self) -> None:
        def unavailable():
            raise MediaProbeError("probe_unavailable")

        coordinator = InventoryCoordinator(self.repository, probe_factory=unavailable)
        self.coordinators.append(coordinator)
        run = coordinator.start(
            self.project.project_id,
            "request-service-unavailable",
            self.project.revision,
        )

        finished = self.wait_terminal(run.run_id)
        self.assertEqual(finished.state, InventoryState.FAILED)
        self.assertEqual(finished.error_code, "probe_unavailable")
        self.assertIsNone(self.repository.current_run(self.project.project_id))

    def test_unreadable_entries_are_visible_issues_without_calling_probe(self) -> None:
        identity = self.source.stat()
        root = InventoryRoot(
            DirectoryRole.SOURCE,
            str(self.source.resolve()),
            identity.st_dev,
            identity.st_ino,
            "2026-09-01T00:00:00+00:00",
        )
        unreadable = DiscoveredAsset(
            DirectoryRole.SOURCE,
            "offline-camera",
            AssetKind.UNKNOWN,
            None,
            None,
            "entry_unreadable",
        )
        probe = FakeProbe()

        candidate = InventoryCoordinator._inspect(probe, root, unreadable, threading.Event())

        self.assertEqual(candidate.status, ItemStatus.NEEDS_ATTENTION)
        self.assertEqual(candidate.issue_code, "entry_unreadable")
        self.assertEqual(probe.calls, 0)

    def test_close_interrupts_work_and_recovery_never_replays_it(self) -> None:
        probe = BlockingProbe()
        coordinator = self.coordinator(probe)
        run = coordinator.start(
            self.project.project_id,
            "request-service-close",
            self.project.revision,
        )
        self.assertTrue(probe.started.wait(2))

        coordinator.close()
        finished = self.wait_terminal(run.run_id)
        self.assertEqual(finished.state, InventoryState.INTERRUPTED)
        self.assertEqual(finished.error_code, "controller_stopped")
        restarted = InventoryCoordinator(self.repository, probe_factory=lambda: FakeProbe())
        self.coordinators.append(restarted)
        self.assertEqual(
            restarted.recover_incomplete([self.project.project_id]),
            0,
        )


if __name__ == "__main__":
    unittest.main()
