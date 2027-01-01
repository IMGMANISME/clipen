"""Downloads go on where they broke, wait for the internet, and never keep a file that is not the pinned one."""

import hashlib
import http.server
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError

from clipen.fetch import FetchError, fetch, patiently, trouble

BODY = bytes(range(256)) * 12_000


class Server(http.server.ThreadingHTTPServer):
    """Sends `cut` bytes of an answer and hangs up, `times` times; then whole answers."""

    cut, times, ranges, status = 0, 0, True, 200

    def __init__(self):
        self.asked = []
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        server = self.server
        asked = self.headers.get("Range")
        server.asked.append(asked)
        if server.status != 200:
            self.send_error(server.status)
            return
        start = int(asked.removeprefix("bytes=").removesuffix("-")) if asked and server.ranges else 0
        body = BODY[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if server.times:
            server.times -= 1
            body = body[: server.cut]
        try:
            self.wfile.write(body)
        except OSError:
            pass  # The one asking had enough.

    def log_message(self, *_):
        pass


class FetchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.file = Path(temporary.name) / "model.bin"
        self.part = self.file.with_name("model.bin.part")
        self.server = Server()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, **options):
        options = {"waits": (0, 0, 0), **options}
        url = f"http://127.0.0.1:{self.server.server_port}/model.bin"
        fetch(url, self.file, len(BODY), hashlib.sha256(BODY).hexdigest(), **options)

    def test_a_dropped_connection_only_costs_what_was_missing(self):
        self.server.cut, self.server.times = 1_000_000, 2
        waits = []
        self.get(waiting=waits.append)
        self.assertEqual(self.server.asked, [None, "bytes=1000000-", "bytes=2000000-"])
        self.assertEqual(self.file.read_bytes(), BODY)
        self.assertEqual(waits, [True, False, True, False])
        self.assertFalse(self.part.exists())

    def test_what_arrived_is_kept_for_the_next_time(self):
        self.server.cut, self.server.times = 1_000_000, 1
        with self.assertRaises(FetchError) as raised:
            self.get(waiting=lambda waits: setattr(self.server, "status", 503))
        self.assertEqual((raised.exception.kind, self.part.stat().st_size), ("offline", 1_000_000))
        self.server.status = 200
        self.server.asked.clear()
        self.get()
        self.assertEqual(self.server.asked, ["bytes=1000000-"])
        self.assertEqual(self.file.read_bytes(), BODY)

    def test_cancelling_keeps_what_arrived_too(self):
        done = []
        with self.assertRaises(FetchError) as raised:
            self.get(progress=done.append, cancelled=lambda: bool(done) and done[-1] > 0)
        self.assertEqual(raised.exception.kind, "cancelled")
        self.assertGreater(self.part.stat().st_size, 0)

    def test_a_server_that_always_starts_over_does_not_go_on_for_ever(self):
        self.server.cut, self.server.times, self.server.ranges = 1_000_000, 99, False
        with self.assertRaises(FetchError) as raised:
            self.get()
        self.assertEqual(raised.exception.kind, "offline")
        self.assertLess(len(self.server.asked), 8)

    def test_a_damaged_part_is_downloaded_once_more_from_the_start(self):
        self.part.write_bytes(b"x" * 1_000_000)
        self.get()
        self.assertEqual(self.server.asked, ["bytes=1000000-", None])
        self.assertEqual(self.file.read_bytes(), BODY)

    def test_another_file_is_never_kept(self):
        with self.assertRaises(FetchError) as raised:
            fetch(f"http://127.0.0.1:{self.server.server_port}/", self.file, len(BODY), "0" * 64)
        self.assertEqual(raised.exception.kind, "invalid")
        self.assertFalse(self.file.exists() or self.part.exists())

    def test_the_server_saying_no_is_not_called_offline(self):
        self.server.status = 404
        with self.assertRaises(FetchError) as raised:
            self.get()
        self.assertEqual((raised.exception.kind, len(self.server.asked)), ("server", 1))
        self.server.status = 503
        with self.assertRaises(FetchError) as raised:
            self.get()
        self.assertEqual((raised.exception.kind, len(self.server.asked)), ("offline", 5))

    def test_no_internet_and_a_full_disk_are_told_apart(self):
        def unplugged(request, timeout):
            raise URLError("[Errno 8] nodename nor servname provided")

        with self.assertRaises(FetchError) as raised:
            self.get(open_url=unplugged)
        self.assertEqual(raised.exception.kind, "offline")
        self.part.mkdir()  # Nothing can be written there.
        with self.assertRaises(FetchError) as raised:
            self.get()
        self.assertEqual(raised.exception.kind, "disk")
        self.assertIsInstance(HTTPError("", 500, "", {}, None), OSError)  # Why it is caught before OSError.

    def test_programs_that_download_for_themselves_are_run_again(self):
        self.assertEqual(trouble("ERROR: ... NewConnectionError(...): Failed to establish"), "offline")
        self.assertEqual(trouble("OSError: [Errno 28] No space left on device"), "disk")
        self.assertIsNone(trouble("ERROR: No matching distribution found for clipen"))
        tries = []

        def work():
            tries.append(1)
            if len(tries) < 3:
                raise FetchError("offline")

        patiently(work, waits=(0, 0, 0))
        self.assertEqual(len(tries), 3)


if __name__ == "__main__":
    unittest.main()
