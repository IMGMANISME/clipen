import io
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from clipen import running
from clipen.terminal import Terminal


class RunningTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        language = mock.patch.dict("os.environ", {"CLIPEN_LANG": "zh-TW"})
        language.start()
        self.addCleanup(language.stop)

    def record(self, root: Path, **values) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        path = root / ".controller.json"
        path.write_text(json.dumps({"schema": 1, "port": 4207, "secret": "s" * 32, **values}))
        path.chmod(0o600)
        return path

    def test_a_record_without_a_usable_process_or_ai_still_reads(self) -> None:
        for extra in ({}, {"pid": True}, {"pid": 1}, {"pid": "12"}, {"provider": "x" * 41}):
            with self.subTest(extra=extra):
                record = running.read_record(self.record(self.root / "a", **extra))
                assert record is not None
                self.assertIsNone(record["pid"])
                self.assertIsNone(record["provider"])

    def test_a_record_others_can_read_is_ignored(self) -> None:
        path = self.record(self.root / "b", pid=4321)
        path.chmod(0o644)
        # The rule for Mac and Linux permission bits. Windows reports every writable file as 0o666,
        # which this rule rejects too; Windows itself skips it (the next test).
        with mock.patch.object(running.places, "WINDOWS", False):
            self.assertIsNone(running.read_record(path))

    def test_windows_records_are_read_despite_their_permission_bits(self) -> None:
        # Windows reports every writable file as 0o666; its access lists keep the data folder private.
        path = self.record(self.root / "w", pid=4321)
        path.chmod(0o644)
        with mock.patch.object(running.places, "WINDOWS", True):
            record = running.read_record(path)
        self.assertIsNotNone(record)
        self.assertEqual(record["pid"], 4321)

    def test_windows_stop_asks_clipen_to_close_itself(self) -> None:
        instance = {"port": 4207, "secret": "s" * 32, "pid": 4321}
        with (
            mock.patch.object(running.places, "WINDOWS", True),
            mock.patch.object(running.places, "alive", return_value=False),
            mock.patch("clipen.running._request_stop", return_value=True) as request,
            mock.patch("clipen.running.os.kill") as kill,
        ):
            self.assertTrue(running.stop(instance, wait=1))
        request.assert_called_once_with(4207, "s" * 32)
        kill.assert_not_called()
        with (
            mock.patch.object(running.places, "WINDOWS", True),
            mock.patch("clipen.running._request_stop", return_value=False),
        ):
            self.assertFalse(running.stop(instance, wait=1))

    def test_only_records_whose_clipen_answers_are_listed(self) -> None:
        instances = self.root / "workspace-instances"
        self.record(instances / ("wsp_" + "1" * 32), pid=4321, port=4207)
        (instances / ("wsp_" + "1" * 32) / "workspace.json").write_text(json.dumps({"path": "/Users/a/footage"}))
        self.record(instances / ("wsp_" + "2" * 32), pid=4322, port=4208)
        with mock.patch("clipen.running.answers", side_effect=lambda port, secret: port == 4207):
            found = running.running_instances(self.root)
        self.assertEqual([(each["port"], each["folder"]) for each in found], [(4207, "/Users/a/footage")])

    def test_stop_ends_the_process_as_ctrl_c_would(self) -> None:
        # Like Clipen, the process tidies up on Ctrl+C before it ends.
        script = "import time\ntry:\n    time.sleep(60)\nexcept KeyboardInterrupt:\n    print('tidied', flush=True)"
        process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        time.sleep(0.5)
        instance = {"port": 4207, "secret": "s" * 32, "pid": process.pid}
        reaper = threading.Thread(target=process.wait)
        reaper.start()
        self.assertTrue(running.stop(instance, wait=10))
        reaper.join(5)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stdout.read().strip(), "tidied")

    def test_nothing_running_is_said_plainly(self) -> None:
        output = io.StringIO()
        self.assertEqual(running.stop_all(self.root, Terminal(output)), 0)
        self.assertIn("Clipen 沒有在執行", output.getvalue())

    def test_a_clipen_that_will_not_close_is_reported(self) -> None:
        output = io.StringIO()
        instance = {"port": 4207, "secret": "s" * 32, "pid": None, "folder": None}
        with mock.patch("clipen.running.running_instances", return_value=[instance]):
            self.assertEqual(running.stop_all(self.root, Terminal(output)), 1)
        self.assertIn("Ctrl+C", output.getvalue())


if __name__ == "__main__":
    unittest.main()
