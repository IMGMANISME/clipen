import asyncio
import errno
import http.client
import io
import json
import os
import socket
import struct
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from clipen import running
from clipen.controller import LocalSessionAuthority, ProviderState, ProviderStatus
from clipen.controller.server import (
    ExistingController,
    PortUnavailable,
    ServerPaths,
    _announce,
    _bind_socket,
    _InstanceLease,
    _print_ui_url,
    _read_instance_record,
    _serve,
    _terminal_reopen_loop,
    probe_codex,
    run_server,
)
from clipen.running import read_record


class FakeCapabilities:
    def __init__(self, supported: bool) -> None:
        self.supports_bounded_attempts = supported


class FakeProbe:
    def __init__(
        self,
        *,
        authenticated: bool = True,
        supported: bool = True,
        confined: bool = True,
    ) -> None:
        self.authenticated = authenticated
        self.capabilities = FakeCapabilities(supported)
        self.confinement_verified = confined


class ControllerServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.attempt_root = self.root / "attempts"
        self.attempt_root.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_provider_probe_maps_product_states(self) -> None:
        cases = (
            (FakeProbe(), ProviderState.READY),
            (FakeProbe(authenticated=False), ProviderState.LOGIN_REQUIRED),
            (FakeProbe(supported=False), ProviderState.UNSUPPORTED),
            (FakeProbe(confined=False), ProviderState.CONFINEMENT_FAILED),
        )
        for result, expected in cases:
            with self.subTest(expected=expected):
                adapter = mock.Mock()
                adapter.probe.return_value = result
                with mock.patch("clipen.controller.server.CodexExecAdapter", return_value=adapter):
                    status = probe_codex(self.attempt_root)
                self.assertEqual(status.state, expected)

    def test_occupied_primary_port_uses_an_os_assigned_port(self) -> None:
        occupied = mock.Mock()
        occupied.bind.side_effect = OSError(errno.EADDRINUSE, "already in use")
        available = mock.Mock()
        available.getsockname.return_value = ("127.0.0.1", 53127)
        with mock.patch(
            "clipen.controller.server.socket.socket",
            side_effect=(occupied, available),
        ):
            listener, port = _bind_socket()

        self.assertIs(listener, available)
        self.assertEqual(port, 53127)
        occupied.close.assert_called_once_with()
        available.setsockopt.assert_called_once_with(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1,
        )
        available.bind.assert_called_once_with(("127.0.0.1", 0))
        available.listen.assert_called_once_with(2048)

    def test_port_search_never_terminates_the_occupying_process(self) -> None:
        listeners = (mock.Mock(), mock.Mock())
        for listener in listeners:
            listener.bind.side_effect = OSError(errno.EADDRINUSE, "already in use")
        with mock.patch("clipen.controller.server.socket.socket", side_effect=listeners):
            with self.assertRaises(PortUnavailable):
                _bind_socket()
        for listener in listeners:
            listener.close.assert_called_once_with()

    def test_primary_port_is_preferred_when_available(self) -> None:
        available = mock.Mock()
        available.getsockname.return_value = ("127.0.0.1", 4200)
        with mock.patch("clipen.controller.server.socket.socket", return_value=available) as factory:
            listener, port = _bind_socket()
        self.assertIs(listener, available)
        self.assertEqual(port, 4200)
        factory.assert_called_once()
        available.bind.assert_called_once_with(("127.0.0.1", 4200))

    def test_restricted_preferred_port_also_falls_back(self) -> None:
        restricted, available = mock.Mock(), mock.Mock()
        restricted.bind.side_effect = OSError(errno.EACCES, "restricted")
        available.getsockname.return_value = ("127.0.0.1", 53127)
        with mock.patch("clipen.controller.server.socket.socket", side_effect=(restricted, available)):
            listener, port = _bind_socket()
        self.assertIs(listener, available)
        self.assertEqual(port, 53127)
        restricted.close.assert_called_once_with()

    def test_unexpected_socket_failure_is_reported_and_closed(self) -> None:
        failed = mock.Mock()
        failed.bind.side_effect = OSError(errno.EMFILE, "too many files")
        with mock.patch("clipen.controller.server.socket.socket", return_value=failed):
            with self.assertRaises(PortUnavailable):
                _bind_socket()
        failed.close.assert_called_once_with()

    def test_instance_lease_is_private_exclusive_and_removes_its_registry(self) -> None:
        lease = _InstanceLease.acquire(self.root)
        self.assertIsNotNone(lease)
        assert lease is not None
        self.assertIsNone(_InstanceLease.acquire(self.root))
        lease.publish(53127)
        self.assertEqual(
            _read_instance_record(self.root / ".controller.json"),
            (53127, lease.secret),
        )
        self.assertEqual((self.root / ".controller.json").stat().st_mode & 0o777, 0o600)

        lease.close()
        self.assertFalse((self.root / ".controller.json").exists())
        replacement = _InstanceLease.acquire(self.root)
        self.assertIsNotNone(replacement)
        assert replacement is not None
        replacement.close()

    def test_one_controller_holds_the_folder_until_it_closes(self) -> None:
        first = _InstanceLease.acquire(self.root)
        assert first is not None
        self.assertIsNone(_InstanceLease.acquire(self.root))
        first.close()
        second = _InstanceLease.acquire(self.root)
        self.assertIsNotNone(second)
        assert second is not None
        second.close()

    def test_dynamic_port_serves_sessions_and_second_launch_reopens_it(self) -> None:
        # Reserve a real port without interfering with an existing user server.
        occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(occupied.close)
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        occupied_port = occupied.getsockname()[1]
        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("clipen", encoding="utf-8")
        paths = ServerPaths(static, self.attempt_root)
        lease = _InstanceLease.acquire(self.root)
        assert lease is not None
        provider = ProviderStatus("Codex", ProviderState.LOGIN_REQUIRED, "請登入")

        def request(port, method, path, headers=None):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                connection.request(method, path, headers={"Host": f"localhost:{port}", **(headers or {})})
                response = connection.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            finally:
                connection.close()

        async def exercise():
            from clipen.controller import server as module

            ready = asyncio.Event()
            opened = []
            servers = []
            server_class = module.uvicorn.Server

            def server_factory(config):
                server = server_class(config)
                servers.append(server)
                return server

            def browser_open(url):
                opened.append(url)
                ready.set()
                return True

            with (
                mock.patch.object(module, "_bind_socket", side_effect=lambda: _bind_socket(occupied_port)),
                mock.patch.object(module.uvicorn, "Server", side_effect=server_factory),
                mock.patch.object(sys, "stdin", io.StringIO()),
                mock.patch.object(sys, "stdout", io.StringIO()),
            ):
                serving = asyncio.create_task(
                    _serve(paths, provider, LocalSessionAuthority(), browser_open=browser_open, lease=lease)
                )
                try:
                    await asyncio.wait_for(ready.wait(), 5)
                    record = _read_instance_record(self.root / ".controller.json")
                    assert record is not None
                    port, _ = record
                    self.assertNotEqual(port, occupied_port)
                    url = f"http://localhost:{port}"
                    self.assertEqual(opened, [url])
                    self.assertEqual(servers[0].config.port, port)
                    status, _, body = await asyncio.to_thread(request, port, "GET", "/")
                    self.assertEqual((status, body), (200, b"clipen"))
                    mutation = {"Origin": url, "Sec-Fetch-Site": "same-origin"}
                    status, headers, _ = await asyncio.to_thread(
                        request, port, "POST", "/api/session/connect", mutation
                    )
                    self.assertEqual(status, 200)
                    cookie = headers["set-cookie"].split(";", 1)[0]
                    status, _, body = await asyncio.to_thread(request, port, "GET", "/api/status", {"Cookie": cookie})
                    self.assertEqual(status, 200)
                    csrf = json.loads(body)["session"]["csrf_token"]
                    status, _, _ = await asyncio.to_thread(
                        request,
                        port,
                        "POST",
                        "/api/future-command",
                        {**mutation, "Cookie": cookie, "X-Clipen-CSRF": csrf},
                    )
                    self.assertEqual(status, 405)  # Passed authentication and CSRF.
                    status, _, _ = await asyncio.to_thread(
                        request,
                        port,
                        "POST",
                        "/api/session/connect",
                        {**mutation, "Origin": f"http://localhost:{occupied_port}"},
                    )
                    self.assertEqual(status, 403)
                    status, _, _ = await asyncio.to_thread(
                        request, port, "GET", "/api/health", {"Host": f"localhost:{occupied_port}"}
                    )
                    self.assertEqual(status, 400)
                    status, _, _ = await asyncio.to_thread(
                        request, port, "POST", "/api/instance/reopen", {"X-Clipen-Instance": "incorrect"}
                    )
                    self.assertEqual(status, 404)
                    result = await asyncio.to_thread(
                        run_server, paths, provider, LocalSessionAuthority(), browser_open=browser_open
                    )
                    self.assertEqual(result, 0)
                    self.assertEqual(opened, [url, url])
                    self.assertEqual(len(servers), 1)
                finally:
                    for server in servers:
                        server.should_exit = True
                    await asyncio.wait_for(serving, 5)

        try:
            asyncio.run(exercise())
        finally:
            lease.close()
        self.assertFalse((self.root / ".controller.json").exists())
        self.assertEqual(occupied.getsockname()[1], occupied_port)

    def test_stop_closes_clipen_even_while_a_page_holds_a_response_open(self) -> None:
        # After a production the page keeps the film playing: a response the browser stops reading. Closing
        # Clipen must not wait on it forever (seen on Windows: `clipen stop` said closed, the process stayed).
        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("clipen", encoding="utf-8")
        (static / "film.bin").write_bytes(b"x" * (64 * 1024 * 1024))
        paths = ServerPaths(static, self.attempt_root)
        lease = _InstanceLease.acquire(self.root)
        assert lease is not None
        provider = ProviderStatus("Codex", ProviderState.LOGIN_REQUIRED, "請登入")

        async def exercise():
            from clipen.controller import server as module

            ready = asyncio.Event()
            with (
                mock.patch.object(module, "GRACEFUL_SHUTDOWN_SECONDS", 1),
                mock.patch.object(sys, "stdin", io.StringIO()),
                mock.patch.object(sys, "stdout", io.StringIO()),
            ):
                serving = asyncio.create_task(
                    _serve(
                        paths,
                        provider,
                        LocalSessionAuthority(),
                        browser_open=lambda url: ready.set() or True,
                        lease=lease,
                    )
                )
                await asyncio.wait_for(ready.wait(), 5)
                port, secret = _read_instance_record(self.root / ".controller.json")
                # A download the client never reads past its first bytes.
                stalled = socket.create_connection(("127.0.0.1", port))
                self.addCleanup(stalled.close)
                stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                stalled.sendall(f"GET /film.bin HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n".encode())
                await asyncio.to_thread(stalled.recv, 1024)
                # And one the browser drops mid-download, as Windows reports with WinError 10054.
                dropped = socket.create_connection(("127.0.0.1", port))
                dropped.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                dropped.sendall(f"GET /film.bin HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n".encode())
                await asyncio.to_thread(dropped.recv, 1024)
                dropped.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                dropped.close()
                status = await asyncio.to_thread(running._request_stop, port, secret)
                self.assertTrue(status)
                await asyncio.wait_for(serving, 15)

        try:
            asyncio.run(exercise())
        finally:
            lease.close()
        self.assertFalse((self.root / ".controller.json").exists())

    def test_a_finished_film_is_there_without_an_ai_and_only_asking_one_is_refused(self) -> None:
        from clipen.projects import ProjectWorkspace

        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("clipen", encoding="utf-8")
        projects = self.root / "projects"
        projects.mkdir()
        project = ProjectWorkspace(projects).repository.create_project(str(uuid.uuid4()), "剪過的片")
        lease = _InstanceLease.acquire(self.root)
        assert lease is not None
        gone = ProviderStatus("Codex", ProviderState.UNAVAILABLE, "找不到可用的 Codex CLI")

        async def exercise():
            from clipen.controller import server as module

            ready, looked = asyncio.Event(), []
            with (
                mock.patch.object(module, "_bind_socket", side_effect=lambda: _bind_socket(0)),
                mock.patch.object(module, "probe_codex", side_effect=lambda root: looked.append(root) or gone),
                mock.patch.object(sys, "stdin", io.StringIO()),
                mock.patch.object(sys, "stdout", io.StringIO()),
            ):
                serving = asyncio.create_task(
                    _serve(ServerPaths(static, self.attempt_root, projects), gone, LocalSessionAuthority(), browser_open=lambda url: ready.set() or True, lease=lease)
                )
                await asyncio.wait_for(ready.wait(), 10)
                port, secret = _read_instance_record(self.root / ".controller.json")
                held = {"Host": f"localhost:{port}", "Origin": f"http://localhost:{port}", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}

                def ask(method, path, body=None):
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    try:
                        connection.request(method, path, None if body is None else json.dumps(body), held)
                        response = connection.getresponse()
                        if "set-cookie" in (headers := {k.lower(): v for k, v in response.getheaders()}):
                            held["Cookie"] = headers["set-cookie"].split(";", 1)[0]
                        return response.status, json.loads(response.read() or b"{}")
                    finally:
                        connection.close()

                try:
                    await asyncio.to_thread(ask, "POST", "/api/session/connect")
                    _, status = await asyncio.to_thread(ask, "GET", "/api/status")
                    held["X-Clipen-CSRF"] = status["session"]["csrf_token"]
                    self.assertEqual(status["provider"]["state"], "unavailable")
                    self.assertTrue(status["provider"]["next"])
                    of = f"/api/projects/{project.project_id}"
                    for path in ("/edit-agent", "/production/music", "/production/music/footage"):
                        self.assertEqual((await asyncio.to_thread(ask, "GET", of + path))[0], 200, path)
                    code, said = await asyncio.to_thread(ask, "POST", f"{of}/production/commands/resume/editrun_{'0' * 32}", {"consent": True})
                    self.assertEqual((code, said["error"]["code"]), (503, "provider_not_ready"))
                    self.assertTrue(looked, "the person may have put it right since the last look")
                    self.assertEqual((await asyncio.to_thread(ask, "POST", "/api/provider/commands/look", {"surely": True}))[1]["provider"]["state"], "unavailable")
                finally:
                    await asyncio.to_thread(running._request_stop, port, secret)
                    await asyncio.wait_for(serving, 20)

        try:
            asyncio.run(exercise())
        finally:
            lease.close()

    def test_record_names_the_process_and_its_ai_for_a_later_launch_or_stop(self) -> None:
        lease = _InstanceLease.acquire(self.root)
        assert lease is not None
        self.addCleanup(lease.close)
        lease.publish(53127, ProviderStatus("Claude", ProviderState.LOGIN_REQUIRED, "請登入", "claude"))
        record = read_record(self.root / ".controller.json")
        assert record is not None
        self.assertEqual(
            {key: record[key] for key in ("port", "pid", "provider", "state")},
            {"port": 53127, "pid": os.getpid(), "provider": "claude", "state": "login_required"},
        )

    def test_ready_line_is_printed_for_an_ai_but_not_at_a_terminal(self) -> None:
        provider = ProviderStatus("Claude", ProviderState.READY, "AI 已連接", "claude")
        for live in (False, True):
            output = io.StringIO()
            with (
                self.subTest(live=live),
                mock.patch("sys.stdout", output),
                mock.patch.object(output, "isatty", return_value=live),
            ):
                _announce(provider, "http://localhost:4201", opened=True, interactive=False)
            ready = "CLIPEN_READY url=http://localhost:4201 provider=claude state=ready"
            self.assertEqual(ready in output.getvalue(), not live)

    def test_a_detached_clipen_says_how_to_close_it(self) -> None:
        output = io.StringIO()
        with mock.patch("sys.stdout", output), mock.patch.dict("os.environ", {"CLIPEN_DETACHED": "1"}):
            _announce(
                ProviderStatus("Codex", ProviderState.READY, "AI 已連接"),
                "http://localhost:4201",
                opened=False,
                interactive=False,
            )
        self.assertIn("clipen stop", output.getvalue())

    def test_registry_rejects_invalid_tcp_ports(self) -> None:
        path = self.root / ".controller.json"
        for port in (0, -1, 65536, True, "53127"):
            with self.subTest(port=port):
                path.write_text(json.dumps({"schema": 1, "port": port, "secret": "s" * 32}))
                path.chmod(0o600)
                self.assertIsNone(_read_instance_record(path))

    def test_one_clipen_at_a_time_works_on_the_projects_of_a_folder(self) -> None:
        projects = self.root / "films" / ".clipen" / "projects"
        projects.mkdir(parents=True)
        output, served = io.StringIO(), []

        async def serve(paths, *_args, **_options):
            served.append(paths.attempt_root)
            # The other kind of Clipen, with its own things, is asked to open the same folder meanwhile.
            if len(served) == 1:
                other = ServerPaths(self.root, self.root / "other" / "attempts", projects_root=projects)
                self.assertEqual(await asyncio.to_thread(run_server, other, ready, LocalSessionAuthority()), 1)

        ready = ProviderStatus("Codex", ProviderState.READY, "AI 已連接")
        with mock.patch("clipen.controller.server._serve", serve), mock.patch("sys.stdout", output), mock.patch("sys.stderr", output):
            first = ServerPaths(self.root, self.attempt_root, projects_root=projects)
            self.assertEqual(run_server(first, ready, LocalSessionAuthority()), 0)
            self.assertEqual(len(served), 1)
            self.assertIn("正由另一個 Clipen 開著", output.getvalue())
            self.assertEqual(run_server(first, ready, LocalSessionAuthority()), 0)  # Closed: free again.
        self.assertEqual(len(served), 2)

    def test_second_launch_reopens_the_authenticated_existing_controller(self) -> None:
        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("clipen", encoding="utf-8")
        existing = ExistingController("http://localhost:4207")
        opened: list[str] = []
        output = io.StringIO()
        with (
            mock.patch("clipen.controller.server._InstanceLease.acquire", return_value=None),
            mock.patch(
                "clipen.controller.server._find_existing_controller",
                return_value=existing,
            ),
            mock.patch("sys.stdout", output),
        ):
            result = run_server(
                ServerPaths(static, self.attempt_root),
                ProviderStatus("Codex", ProviderState.READY, "AI 已連接"),
                LocalSessionAuthority(),
                browser_open=lambda url: opened.append(url) is None,
            )

        self.assertEqual(result, 0)
        self.assertEqual(opened, [existing.public_url])
        self.assertIn("Clipen 已在執行", output.getvalue())
        self.assertIn("網址  http://localhost:4207\n", output.getvalue())
        self.assertIn("CLIPEN_READY url=http://localhost:4207 provider=unknown state=unknown", output.getvalue())

    def test_asking_for_another_ai_says_which_one_runs_and_how_to_switch(self) -> None:
        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("clipen", encoding="utf-8")
        existing = ExistingController("http://localhost:4207", "claude", "ready")
        output = io.StringIO()
        with (
            mock.patch("clipen.controller.server._InstanceLease.acquire", return_value=None),
            mock.patch("clipen.controller.server._find_existing_controller", return_value=existing),
            mock.patch("sys.stdout", output),
        ):
            result = run_server(
                ServerPaths(static, self.attempt_root),
                ProviderStatus("Codex", ProviderState.READY, "AI 已連接", provider_id="codex"),
                LocalSessionAuthority(),
                browser_open=lambda url: True,
            )
        self.assertEqual(result, 0)
        text = output.getvalue()
        self.assertIn("已經在用 Claude Code 執行，不是你要的 Codex", text)
        self.assertIn("clipen stop", text)
        self.assertIn("clipen codex", text)
        self.assertIn("CLIPEN_READY url=http://localhost:4207 provider=claude state=ready requested=codex", text)

    def test_pressing_enter_reopens_the_fixed_ui_url(self) -> None:
        opened: list[str] = []
        input_stream = io.StringIO("\n")
        with mock.patch.object(sys, "stdin", input_stream):
            _terminal_reopen_loop(
                "http://localhost:4201",
                lambda url: opened.append(url) is None,
                lambda: False,
            )
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0], "http://localhost:4201")

    def test_terminal_prints_the_fixed_url_as_a_clickable_link(self) -> None:
        output = io.StringIO()
        with (
            mock.patch("sys.stdout", output),
            mock.patch.object(output, "isatty", return_value=True),
        ):
            _print_ui_url("http://localhost:4201")

        rendered = output.getvalue()
        self.assertIn("\033]8;;http://localhost:4201\033\\", rendered)
        self.assertIn("http://localhost:4201", rendered)

    def test_server_paths_reject_symlink_attempt_root(self) -> None:
        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("clipen", encoding="utf-8")
        real_attempts = self.root / "real-attempts"
        real_attempts.mkdir()
        linked = self.root / "linked-attempts"
        linked.symlink_to(real_attempts, target_is_directory=True)

        with self.assertRaises(ValueError):
            ServerPaths(static, linked).prepare()


if __name__ == "__main__":
    unittest.main()


class DroppedConnectionLogTests(unittest.TestCase):
    def _handler(self, windows: bool):
        from clipen.controller import server

        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        with mock.patch.object(server.places, "WINDOWS", windows):
            server._quiet_dropped_connections(loop)
        return loop

    def test_windows_leaves_out_only_the_dropped_connection_noise(self):
        loop = self._handler(True)
        noise = {
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host"),
        }
        other_reset = {"message": "Exception in callback something_else()", "exception": ConnectionResetError()}
        other_error = {
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": ValueError("real problem"),
        }
        with mock.patch.object(loop, "default_exception_handler") as default:
            loop.call_exception_handler(noise)
            default.assert_not_called()
            loop.call_exception_handler(other_reset)
            loop.call_exception_handler(other_error)
        self.assertEqual([call.args[0] for call in default.call_args_list], [other_reset, other_error])

    def test_other_systems_keep_the_default_handler(self):
        loop = self._handler(False)
        self.assertIsNone(loop.get_exception_handler())
