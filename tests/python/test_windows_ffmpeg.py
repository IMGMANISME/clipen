"""Windows gets Clipen's own ffmpeg too, from a pinned build, instead of being told to run winget."""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from clipen import own_ffmpeg, places

FOLDER = "ffmpeg-8.0.1-essentials_build"


def bundle():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{FOLDER}/bin/ffmpeg.exe", b"MZ ffmpeg")
        archive.writestr(f"{FOLDER}/bin/ffprobe.exe", b"MZ ffprobe")
        archive.writestr(f"{FOLDER}/bin/ffplay.exe", b"MZ ffplay")
        archive.writestr(f"{FOLDER}/doc/readme.txt", b"docs")
    return buffer.getvalue()


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class WindowsFfmpegTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data"
        self.archive = bundle()
        self.pin_file = self.root / "ffmpeg_windows.json"
        self.pin = {
            "version": "8.0.1",
            "url": "https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.zip",
            "size": len(self.archive),
            "sha256": hashlib.sha256(self.archive).hexdigest(),
            "members": {"ffmpeg.exe": f"{FOLDER}/bin/ffmpeg.exe", "ffprobe.exe": f"{FOLDER}/bin/ffprobe.exe"},
        }
        self.write_pin(self.pin)
        for patch in (
            mock.patch.object(places, "WINDOWS", True),
            mock.patch.object(own_ffmpeg, "WINDOWS_PIN", self.pin_file),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.asked = []

    def write_pin(self, pin):
        self.pin_file.write_text(json.dumps(pin), encoding="utf-8")

    def serve(self, request, timeout):
        self.asked.append(request.full_url)
        return Response(self.archive)

    def test_a_pinned_build_is_downloaded_checked_and_only_its_two_tools_kept(self):
        self.assertTrue(own_ffmpeg.downloadable())
        self.assertEqual(own_ffmpeg.download_bytes(), len(self.archive))
        progress = []
        with mock.patch.object(own_ffmpeg, "urlopen", side_effect=self.serve):
            folder = own_ffmpeg.install(self.data, lambda done, total: progress.append((done, total)))
        self.assertEqual(self.asked, [self.pin["url"]])
        self.assertEqual(folder, own_ffmpeg.installed(self.data))
        self.assertEqual(folder.name, "windows-8.0.1")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["ffmpeg.exe", "ffprobe.exe", "files.json"])
        self.assertEqual((folder / "ffmpeg.exe").read_bytes(), b"MZ ffmpeg")
        self.assertEqual(progress[-1], (len(self.archive), len(self.archive)))
        self.assertFalse(own_ffmpeg.needed(self.data, {"PATH": ""}))
        self.assertTrue(own_ffmpeg.on_path(self.data, {"PATH": "C:/Windows"})["PATH"].startswith(str(folder)))

    def test_a_download_that_fails_its_digest_leaves_nothing(self):
        self.write_pin({**self.pin, "sha256": "0" * 64})
        with mock.patch.object(own_ffmpeg, "urlopen", side_effect=self.serve):
            with self.assertRaises(own_ffmpeg.FfmpegUnavailable):
                own_ffmpeg.install(self.data, lambda *_: None)
        self.assertIsNone(own_ffmpeg.installed(self.data))
        self.assertEqual(list((self.data / "ffmpeg").iterdir()), [])

    def test_an_archive_missing_a_tool_is_refused(self):
        self.write_pin({**self.pin, "members": {**self.pin["members"], "ffprobe.exe": f"{FOLDER}/bin/missing.exe"}})
        with mock.patch.object(own_ffmpeg, "urlopen", side_effect=self.serve):
            with self.assertRaises(own_ffmpeg.FfmpegUnavailable):
                own_ffmpeg.install(self.data, lambda *_: None)
        self.assertIsNone(own_ffmpeg.installed(self.data))

    def test_without_a_pin_windows_is_told_to_use_winget(self):
        self.pin_file.unlink()
        self.assertFalse(own_ffmpeg.downloadable())
        self.assertEqual(own_ffmpeg.download_bytes(), 0)
        self.assertIn("winget", own_ffmpeg.missing_message())

    def test_a_pin_from_anywhere_else_is_not_trusted(self):
        for bad in (
            {**self.pin, "url": "https://example.com/ffmpeg.zip"},
            {**self.pin, "members": {"ffmpeg.exe": "../ffmpeg.exe", "ffprobe.exe": "x/ffprobe.exe"}},
            {**self.pin, "sha256": "short"},
        ):
            self.write_pin(bad)
            self.assertIsNone(own_ffmpeg.windows_build())


class ShippedPinTests(unittest.TestCase):
    def test_the_shipped_pin_is_one_clipen_accepts(self):
        if not own_ffmpeg.WINDOWS_PIN.exists():
            self.skipTest("the Windows build is pinned on Windows with scripts/pin_ffmpeg_windows.py")
        self.assertIsNotNone(own_ffmpeg.windows_build())


if __name__ == "__main__":
    unittest.main()
