import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from clipen import own_ffmpeg


def archive(name, body):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(name, body)
    return buffer.getvalue()


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class OwnFfmpegTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data"
        self.archives = {name: archive(name, f"#!/bin/sh\necho {name}\n") for name in own_ffmpeg.TOOLS}
        tools = {name: (len(body), hashlib.sha256(body).hexdigest()) for name, body in self.archives.items()}
        patch = mock.patch.multiple(own_ffmpeg, TOOLS=tools, DOWNLOAD_BYTES=sum(size for size, _ in tools.values()))
        patch.start()
        self.addCleanup(patch.stop)
        # The Mac's build, one archive per tool, whatever computer runs the tests.
        mac = mock.patch.object(own_ffmpeg.places, "WINDOWS", False)
        mac.start()
        self.addCleanup(mac.stop)

    def serve(self, request, timeout):
        return Response(self.archives[request.full_url.rsplit("/", 1)[1].removesuffix(".zip")])

    def test_a_mac_with_ffmpeg_needs_nothing(self):
        tools = self.root / "bin"
        tools.mkdir()
        for name in own_ffmpeg.TOOLS:
            (tools / name).write_text("#!/bin/sh\n")
            (tools / name).chmod(0o755)
        self.assertFalse(own_ffmpeg.needed(self.data, {"PATH": str(tools)}))
        self.assertTrue(own_ffmpeg.needed(self.data, {"PATH": str(self.root / "empty")}))

    def test_install_checks_unpacks_and_puts_it_first_on_clipens_path(self):
        progress = []
        with mock.patch.object(own_ffmpeg, "urlopen", side_effect=self.serve):
            folder = own_ffmpeg.install(self.data, lambda done, total: progress.append((done, total)))

        self.assertEqual(folder, own_ffmpeg.installed(self.data))
        self.assertFalse(own_ffmpeg.needed(self.data, {"PATH": ""}))
        for name in own_ffmpeg.TOOLS:
            self.assertTrue(os.access(folder / name, os.X_OK))
        self.assertEqual([p.name for p in folder.iterdir()].count("ffmpeg.zip"), 0)
        self.assertEqual(progress[-1][0], progress[-1][1])
        self.assertEqual(own_ffmpeg.on_path(self.data, {"PATH": "/usr/bin"})["PATH"], f"{folder}{os.pathsep}/usr/bin")

    def test_a_download_that_fails_its_checksum_leaves_nothing(self):
        self.archives["ffprobe"] = archive("ffprobe", "tampered")[: len(self.archives["ffprobe"])].ljust(
            len(self.archives["ffprobe"]), b"\0"
        )
        with (
            mock.patch.object(own_ffmpeg, "urlopen", side_effect=self.serve),
            self.assertRaises(own_ffmpeg.FfmpegUnavailable),
        ):
            own_ffmpeg.install(self.data)

        self.assertIsNone(own_ffmpeg.installed(self.data))
        # Only the archive that was right is kept, for the next try.
        kept = [path.name for path in (self.data / "ffmpeg").rglob("*") if path.is_file()]
        self.assertEqual(kept, ["ffmpeg.zip"])
        self.assertEqual(own_ffmpeg.on_path(self.data, {"PATH": "/usr/bin"}), {"PATH": "/usr/bin"})

    def test_a_damaged_tool_is_found_and_replaced(self):
        with mock.patch.object(own_ffmpeg, "urlopen", side_effect=self.serve):
            folder = own_ffmpeg.install(self.data)
            self.assertEqual(own_ffmpeg.broken(self.data), [])
            (folder / "ffprobe").write_bytes(b"\0")
            self.assertEqual(own_ffmpeg.broken(self.data), ["ffprobe"])
            (folder / "ffprobe").unlink()
            own_ffmpeg.install(self.data)
        self.assertEqual(own_ffmpeg.broken(self.data), [])

    def test_setup_fetches_it_only_for_a_mac_without_one(self):
        from clipen import bootstrap

        for needed in (False, True):
            with (
                mock.patch.object(own_ffmpeg, "needed", return_value=needed),
                mock.patch.object(own_ffmpeg, "downloadable", return_value=True),
                mock.patch.object(own_ffmpeg, "install") as install,
            ):
                bootstrap._ensure_ffmpeg(self.data, {"PATH": ""}, io.StringIO())
            self.assertEqual(install.called, needed)

    def test_windows_without_ffmpeg_is_told_how_to_get_it(self):
        from clipen import bootstrap

        with (
            mock.patch.object(own_ffmpeg, "needed", return_value=True),
            mock.patch.object(own_ffmpeg, "downloadable", return_value=False),
            mock.patch.object(own_ffmpeg, "install") as install,
            self.assertRaisesRegex(bootstrap.BootstrapError, "winget install Gyan.FFmpeg"),
        ):
            bootstrap._ensure_ffmpeg(self.data, {"PATH": ""}, io.StringIO())
        install.assert_not_called()


if __name__ == "__main__":
    unittest.main()
