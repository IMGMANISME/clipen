"""The pieces that let Clipen run on Windows, checked here on macOS or Linux by taking the Windows paths
where they do not need Windows itself."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_media_discovery_probe as discovery_tests
from test_media_discovery_probe import root_snapshot

from clipen import file_lock, places
from clipen.media import DiscoveryError, MediaDiscovery, handles
from clipen.media.discovery import open_file_beneath


class FileLockTests(unittest.TestCase):
    def test_exclusive_lock_keeps_a_second_holder_out_until_released(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "turn.lock"
            first = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            second = os.open(path, os.O_RDWR)
            try:
                self.assertTrue(file_lock.lock(first, blocking=False))
                self.assertFalse(file_lock.lock(second, blocking=False))
                file_lock.unlock(first)
                self.assertTrue(file_lock.lock(second, blocking=False))
                file_lock.unlock(second)
            finally:
                os.close(first)
                os.close(second)

    def test_shared_holders_share_and_keep_an_exclusive_one_out(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.lock"
            descriptors = [os.open(path, os.O_RDWR | os.O_CREAT, 0o600) for _ in range(3)]
            try:
                self.assertTrue(file_lock.lock(descriptors[0], shared=True))
                self.assertTrue(file_lock.lock(descriptors[1], shared=True))
                self.assertFalse(file_lock.lock(descriptors[2], blocking=False))
            finally:
                for descriptor in descriptors:
                    os.close(descriptor)


class PlacesTests(unittest.TestCase):
    def test_windows_keeps_clipen_and_its_browser_in_local_app_data(self) -> None:
        with (
            mock.patch.object(places, "WINDOWS", True),
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.dict(os.environ, {"LOCALAPPDATA": "/Users/me/AppData/Local"}, clear=False),
        ):
            os.environ.pop("PLAYWRIGHT_BROWSERS_PATH", None)
            self.assertEqual(places.data_root(), Path("/Users/me/AppData/Local/Clipen"))
            self.assertEqual(places.browser_cache(Path("/Users/me")), Path("/Users/me/AppData/Local/ms-playwright"))
            self.assertEqual(places.venv_python(Path("/r")), Path("/r/Scripts/python.exe"))

    def test_the_mac_keeps_its_folders(self) -> None:
        with mock.patch.object(places, "WINDOWS", False), mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(places.data_root(), Path.home() / "Library" / "Application Support" / "Clipen")
            self.assertEqual(places.venv_python(Path("/r")), Path("/r/bin/python"))

    def test_a_running_process_is_seen_and_left_running(self) -> None:
        self.assertTrue(places.alive(os.getpid()))


class MediaHandleTests(unittest.TestCase):
    def test_ffmpeg_reads_the_open_file_on_the_mac_and_by_path_on_windows(self) -> None:
        with mock.patch.object(handles, "WINDOWS", False):
            self.assertEqual(handles.ffmpeg_input(7), "/dev/fd/7")
            self.assertEqual(handles.passed((7, 8)), (7, 8))
        with mock.patch.object(handles, "WINDOWS", True):
            self.assertEqual(handles.passed((7, 8)), ())

    def test_read_at_reads_from_an_offset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.mov"
            path.write_bytes(b"0123456789")
            descriptor = os.open(path, os.O_RDONLY)
            try:
                self.assertEqual(handles.read_at(descriptor, 4, 3), b"3456")
            finally:
                os.close(descriptor)


class WindowsWalkDiscoveryTests(discovery_tests.MediaDiscoveryTests):
    """The same discovery checks, walking folders by path as Windows must."""

    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(handles, "WINDOWS", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_wide_tree_keeps_open_descriptors_bounded(self) -> None:
        self.skipTest("folders are not opened when walking by path")

    def test_a_file_opens_below_its_folder_but_never_through_a_link(self) -> None:
        root = root_snapshot(self.root)
        descriptor = open_file_beneath(root, "camera/A001.MOV")
        try:
            self.assertEqual(os.read(descriptor, 5), b"video")
        finally:
            os.close(descriptor)
        for relative in ("linked/escape.mp4", "camera"):
            with self.assertRaises(DiscoveryError) as refused:
                open_file_beneath(root, relative)
            self.assertEqual(refused.exception.code, "entry_unreadable")

    def test_discovery_reports_the_root_it_was_given_changed(self) -> None:
        actual = root_snapshot(self.root)
        changed = type(actual)(actual.role, actual.canonical_path, actual.device, actual.inode + 1, actual.saved_at)
        with self.assertRaises(DiscoveryError) as error:
            tuple(MediaDiscovery().scan(changed))
        self.assertEqual(error.exception.code, "root_changed")
        with self.assertRaises(DiscoveryError) as opened:
            open_file_beneath(changed, "voice.wav")
        self.assertEqual(opened.exception.code, "root_changed")


if __name__ == "__main__":
    unittest.main()
