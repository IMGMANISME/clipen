"""Folders on drives whose device or file numbers are above SQLite's signed 64-bit range.

Windows gives a drive's serial as an unsigned 64-bit number; a D: drive measured at
14002354712244610151 made saving a footage folder fail with OverflowError.
"""

import asyncio
import tempfile
import unittest
from pathlib import Path

from clipen import places
from clipen.controller.app import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
from clipen.media import InventoryRepository
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError, ProjectRepository

WINDOWS_D_DRIVE = 14002354712244610151


class StoredIdTests(unittest.TestCase):
    def test_every_unsigned_64_bit_number_survives_the_round_trip(self) -> None:
        for value in (0, 1, (1 << 63) - 1, 1 << 63, WINDOWS_D_DRIVE, (1 << 64) - 1):
            with self.subTest(value=value):
                stored = places.stored_id(value)
                self.assertGreaterEqual(stored, -(1 << 63))
                self.assertLess(stored, 1 << 63)
                self.assertEqual(places.read_id(stored), value)

    def test_numbers_beyond_64_bits_are_refused(self) -> None:
        for value in (-1, 1 << 64, 1 << 100):
            with self.subTest(value=value), self.assertRaises(ValueError):
                places.stored_id(value)


class LargeFolderIdTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.projects = ProjectRepository(self.root / "projects")
        self.created = self.projects.create_project("request-create-large-ids", "D 槽素材")

    def reference(self, device: int, inode: int) -> DirectoryReference:
        return DirectoryReference(
            DirectoryRole.SOURCE,
            str(self.source.resolve()),
            str(self.source),
            "source",
            device,
            inode,
            "2026-12-21T00:00:00+00:00",
        )

    def test_a_folder_on_such_a_drive_is_saved_and_read_back_unchanged(self) -> None:
        project = self.projects.set_directory(
            self.created.project_id,
            "request-set-large-ids",
            "a" * 64,
            self.created.revision,
            self.reference(WINDOWS_D_DRIVE, (1 << 63) + 5),
        )
        for snapshot in (project, self.projects.get_project(project.project_id)):
            directory = snapshot.directories[0]
            self.assertEqual((directory.device, directory.inode), (WINDOWS_D_DRIVE, (1 << 63) + 5))
        run = InventoryRepository(self.projects).create_run(
            project.project_id, "request-inventory-large", project.revision
        )
        self.assertEqual((run.roots[0].device, run.roots[0].inode), (WINDOWS_D_DRIVE, (1 << 63) + 5))

    def test_a_number_beyond_64_bits_gets_a_clear_reason(self) -> None:
        with self.assertRaises(ProjectError) as raised:
            self.projects.set_directory(
                self.created.project_id,
                "request-set-huge-ids",
                "b" * 64,
                self.created.revision,
                self.reference(1, 1 << 70),
            )
        self.assertEqual(raised.exception.code, "directory_identity_unsupported")


class UnexpectedErrorTests(unittest.TestCase):
    def test_an_unexpected_error_is_answered_in_json_and_logged(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            static_root = Path(folder) / "web"
            static_root.mkdir()
            (static_root / "index.html").write_text("<main>Clipen</main>", encoding="utf-8")
            log = Path(folder) / "logs" / "server-errors.log"

            class BrokenWorkspace:
                def list_projects(self):
                    raise OverflowError("Python int too large to convert to SQLite INTEGER")

            authority = LocalSessionAuthority()
            app = create_app(
                ControllerConfig(static_root, error_log=log),
                ProviderStatus("Codex", ProviderState.READY, "AI 已連接"),
                authority,
                BrokenWorkspace(),
            )
            sent: list[dict] = []

            async def call(method: str, path: str, headers: dict[str, str]) -> None:
                scope = {
                    "type": "http",
                    "asgi": {"version": "3.0", "spec_version": "2.3"},
                    "http_version": "1.1",
                    "method": method,
                    "scheme": "http",
                    "path": path,
                    "raw_path": path.encode(),
                    "query_string": b"",
                    "root_path": "",
                    "headers": [(b"host", b"localhost:4200")]
                    + [(key.encode(), value.encode()) for key, value in headers.items()],
                    "client": ("127.0.0.1", 50000),
                    "server": ("127.0.0.1", 4200),
                }

                async def receive() -> dict:
                    return {"type": "http.request", "body": b"", "more_body": False}

                async def send(message: dict) -> None:
                    sent.append(message)

                await app(scope, receive, send)

            asyncio.run(
                call(
                    "POST", "/api/session/connect", {"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"}
                )
            )
            cookie = next(
                value.decode().split(";", 1)[0]
                for message in sent
                if message["type"] == "http.response.start"
                for key, value in message["headers"]
                if key == b"set-cookie"
            )
            sent.clear()
            # Starlette sends the handler's answer, then raises the error on for the server to see.
            with self.assertRaises(OverflowError):
                asyncio.run(call("GET", "/api/projects", {"cookie": cookie}))
            start = next(message for message in sent if message["type"] == "http.response.start")
            body = b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body")
            self.assertEqual(start["status"], 500)
            self.assertIn(b'"internal_error"', body)
            logged = log.read_text(encoding="utf-8")
            self.assertIn("GET /api/projects", logged)
            self.assertIn("OverflowError: Python int too large", logged)


if __name__ == "__main__":
    unittest.main()
