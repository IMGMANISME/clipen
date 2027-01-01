"""Which graphics hardware encodes previews and stand-ins on each computer."""

import subprocess
import unittest
from unittest import mock

from clipen.rendering import hardware


class HardwareEncoderTests(unittest.TestCase):
    def setUp(self) -> None:
        hardware._windows_encoder.cache_clear()
        self.addCleanup(hardware._windows_encoder.cache_clear)

    def test_a_mac_uses_videotoolbox_for_both_ways(self) -> None:
        with mock.patch("sys.platform", "darwin"):
            self.assertEqual(hardware.encoder(), "h264_videotoolbox")
            self.assertEqual(hardware.decode_flags(), ["-hwaccel", "videotoolbox"])
            self.assertEqual(hardware.encode_flags("8000k"), ["-c:v", "h264_videotoolbox", "-b:v", "8000k"])

    def test_windows_tries_nvidia_then_intel_then_amd_once(self) -> None:
        tried = []

        def run(command, **options):
            name = command[command.index("-c:v") + 1]
            tried.append(name)
            return subprocess.CompletedProcess(command, 0 if name == "h264_qsv" else 1)

        with (
            mock.patch("sys.platform", "win32"),
            mock.patch.object(hardware.os, "name", "nt"),
            mock.patch("subprocess.run", side_effect=run),
        ):
            self.assertEqual(hardware.encoder(), "h264_qsv")
            self.assertEqual(hardware.encoder(), "h264_qsv")
            self.assertEqual(hardware.decode_flags(), [])
            self.assertEqual(
                hardware.encode_flags("1500k"), ["-c:v", "h264_qsv", "-b:v", "1500k", "-pix_fmt", "yuv420p"]
            )
        self.assertEqual(tried, ["h264_nvenc", "h264_qsv"])

    def test_nvenc_gets_a_middle_preset(self) -> None:
        with mock.patch.object(hardware, "encoder", return_value="h264_nvenc"):
            self.assertEqual(
                hardware.encode_flags("8000k"),
                ["-c:v", "h264_nvenc", "-preset", "p4", "-b:v", "8000k", "-pix_fmt", "yuv420p"],
            )

    def test_a_windows_computer_without_a_working_encoder_stays_on_software(self) -> None:
        with (
            mock.patch("sys.platform", "win32"),
            mock.patch.object(hardware.os, "name", "nt"),
            mock.patch("subprocess.run", side_effect=OSError("no ffmpeg")),
        ):
            self.assertIsNone(hardware.encoder())
            self.assertEqual(hardware.encode_flags("8000k"), [])

    def test_other_systems_use_software(self) -> None:
        with mock.patch("sys.platform", "linux"), mock.patch.object(hardware.os, "name", "posix"):
            self.assertIsNone(hardware.encoder())


if __name__ == "__main__":
    unittest.main()
