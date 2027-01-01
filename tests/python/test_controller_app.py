import asyncio
import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from clipen.controller import (
    ControllerConfig,
    LocalSessionAuthority,
    ProviderState,
    ProviderStatus,
    create_app,
)


@dataclass(frozen=True)
class ASGIResponse:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes

    def header(self, name: str) -> str | None:
        lowered = name.lower()
        for key, value in self.headers:
            if key.lower() == lowered:
                return value
        return None

    def json(self) -> object:
        return json.loads(self.body.decode("utf-8"))


async def asgi_request(
    app,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    *,
    body: bytes = b"",
    query: bytes = b"",
) -> ASGIResponse:
    header_items = {
        "host": "localhost:4200",
        **(headers or {}),
    }
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query,
        "root_path": "",
        "headers": [(key.lower().encode("ascii"), value.encode("latin-1")) for key, value in header_items.items()],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 4200),
    }
    received = False
    messages = []

    async def receive():
        nonlocal received
        if received:
            return {"type": "http.disconnect"}
        received = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return ASGIResponse(
        status=start["status"],
        headers=tuple((key.decode("latin-1"), value.decode("latin-1")) for key, value in start["headers"]),
        body=body,
    )


class ControllerAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.static_root = Path(self.temporary.name)
        (self.static_root / "assets").mkdir()
        (self.static_root / "index.html").write_text("<main>Clipen</main>", encoding="utf-8")
        (self.static_root / "assets" / "app.js").write_text("export {}", encoding="utf-8")
        self.authority = LocalSessionAuthority()
        self.provider = ProviderStatus("Codex", ProviderState.READY, "AI 已連接")
        self.app = create_app(ControllerConfig(self.static_root), self.provider, self.authority)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def request(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
    ) -> ASGIResponse:
        return asyncio.run(asgi_request(self.app, method, path, headers))

    def connect(self) -> ASGIResponse:
        return self.request(
            "POST",
            "/api/session/connect",
            {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
            },
        )

    def test_two_clipens_open_at_once_keep_their_own_session(self) -> None:
        # Browsers share cookies across ports, so a second workspace on another port must not overwrite this one's.
        other = create_app(
            ControllerConfig(self.static_root, origin="http://localhost:59641", allowed_hosts=("localhost:59641",)),
            self.provider,
            LocalSessionAuthority(),
        )
        mine = self.connect().header("set-cookie")
        theirs = asyncio.run(
            asgi_request(
                other,
                "POST",
                "/api/session/connect",
                {"host": "localhost:59641", "origin": "http://localhost:59641", "sec-fetch-site": "same-origin"},
            )
        ).header("set-cookie")
        assert mine is not None and theirs is not None
        self.assertNotEqual(mine.split("=", 1)[0], theirs.split("=", 1)[0])
        both = mine.split(";", 1)[0] + "; " + theirs.split(";", 1)[0]
        self.assertEqual(self.request("GET", "/api/status", {"cookie": both}).status, 200)

    def test_local_connection_sets_private_cookie_and_status_requires_it(self) -> None:
        unauthenticated = self.request("GET", "/api/status")
        self.assertEqual(unauthenticated.status, 401)

        connection = self.connect()
        self.assertEqual(connection.status, 200)
        set_cookie = connection.header("set-cookie")
        self.assertIsNotNone(set_cookie)
        assert set_cookie is not None
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=strict", set_cookie)
        cookie = set_cookie.split(";", 1)[0]

        status = self.request("GET", "/api/status", {"cookie": cookie})
        self.assertEqual(status.status, 200)
        payload = status.json()
        assert isinstance(payload, dict)
        self.assertEqual(payload["provider"]["state"], "ready")
        self.assertTrue(payload["session"]["csrf_token"])

    def test_account_endpoint_names_the_model_and_quota_only_for_a_session(self) -> None:
        details = {
            "model": {"id": "gpt-5.6-sol", "name": "GPT-5.6-Sol", "effort": "low"},
            "quota": {"source": "live", "plan": "plus", "windows": [], "limited": False},
        }
        self.app = create_app(
            ControllerConfig(self.static_root), self.provider, self.authority, provider_account=lambda: details
        )
        self.assertEqual(self.request("GET", "/api/provider/account").status, 401)
        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        payload = self.request("GET", "/api/provider/account", {"cookie": cookie}).json()
        assert isinstance(payload, dict)
        self.assertEqual(payload["provider"], {"id": "codex", "name": "Codex"})
        self.assertEqual(payload["model"]["name"], "GPT-5.6-Sol")
        self.assertEqual(payload["quota"]["plan"], "plus")

    def test_only_the_desktop_app_offers_the_other_ais(self) -> None:
        path = "/api/provider/choices/claude"
        self.assertEqual(self.request("GET", path).status, 401)
        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        self.assertEqual(self.request("GET", path, {"cookie": cookie}).status, 404)
        asked = []
        self.app = create_app(
            ControllerConfig(self.static_root),
            self.provider,
            self.authority,
            provider_choices=lambda provider_id: asked.append(provider_id) or {"provider": {"id": provider_id}},
        )
        self.assertEqual(self.request("GET", path, {"cookie": cookie}).json(), {"provider": {"id": "claude"}})
        self.assertEqual(self.request("GET", "/api/provider/choices/other", {"cookie": cookie}).status, 404)
        self.assertEqual(asked, ["claude"])

    def test_a_level_is_only_taken_when_the_model_has_it_and_is_the_models_name_where_that_says_it(self) -> None:
        from clipen.providers.model_selection import model_lock, selected_effort, selected_model

        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        csrf = self.request("GET", "/api/status", {"cookie": cookie}).json()["session"]["csrf_token"]
        headers = {"cookie": cookie, "origin": "http://localhost:4200", "sec-fetch-site": "same-origin", "content-type": "application/json"}

        def choose(provider_id, account, value, token=csrf):
            app = create_app(
                ControllerConfig(self.static_root),
                ProviderStatus(provider_id, ProviderState.READY, "ready", provider_id=provider_id),
                self.authority,
                provider_account=lambda: account,
                provider_model_root=self.static_root,
            )
            sent = {**headers, "x-clipen-csrf": token}
            return asyncio.run(asgi_request(app, "POST", "/api/provider/commands/choose-effort", headers=sent, body=json.dumps({"effort": value}).encode())).status

        codex = {"efforts": ["low", "high"]}
        self.assertEqual(choose("codex", codex, "high", token="other"), 403)
        self.assertEqual(choose("codex", codex, "high"), 204)
        self.assertEqual(selected_effort(self.static_root, "codex"), "high")
        self.assertEqual(choose("codex", codex, "max"), 400)
        with model_lock(self.static_root):
            self.assertEqual(choose("codex", codex, "low"), 409)
        self.assertEqual(selected_effort(self.static_root, "codex"), "high")
        self.assertEqual(choose("codex", codex, None), 204)
        self.assertIsNone(selected_effort(self.static_root, "codex"))
        named = {"efforts": ["medium", "high"], "effort_models": {"medium": "gemini-4-medium", "high": "gemini-4-high"}}
        self.assertEqual(choose("antigravity", named, "high"), 204)
        self.assertEqual(selected_model(self.static_root, "antigravity"), "gemini-4-high")
        self.assertEqual(choose("antigravity", named, None), 400)

    def test_model_selection_is_session_protected_and_persists_for_each_provider(self) -> None:
        from clipen.providers.model_selection import model_lock, selected_model

        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        csrf = self.request("GET", "/api/status", {"cookie": cookie}).json()["session"]["csrf_token"]
        headers = {
            "cookie": cookie,
            "origin": "http://localhost:4200",
            "sec-fetch-site": "same-origin",
            "content-type": "application/json",
        }

        for provider_id, model in (("codex", "gpt-5.6-sol"), ("claude", "sonnet")):
            with self.subTest(provider=provider_id):
                self.app = create_app(
                    ControllerConfig(self.static_root),
                    ProviderStatus(provider_id, ProviderState.READY, "ready", provider_id=provider_id),
                    self.authority,
                    provider_account=lambda: {"models": [{"id": model, "name": model}]},
                    provider_model_root=self.static_root,
                )

                def choose(value, *, token=csrf):
                    return asyncio.run(
                        asgi_request(
                            self.app,
                            "POST",
                            "/api/provider/commands/choose-model",
                            {**headers, "x-clipen-csrf": token},
                            body=json.dumps({"model": value}).encode(),
                        )
                    )

                self.assertEqual(choose(model, token="invalid").status, 403)
                self.assertEqual(choose("unlisted").status, 400)
                self.assertEqual(choose(model).status, 204)
                self.assertEqual(selected_model(self.static_root, provider_id), model)
                status_path = "/api/provider/model-selection"
                with model_lock(self.static_root), model_lock(self.static_root):
                    self.assertTrue(self.request("GET", status_path, {"cookie": cookie}).json()["locked"])
                    self.assertEqual(choose(None).status, 409)
                    self.assertEqual(choose(model).status, 409)
                    self.assertEqual(selected_model(self.static_root, provider_id), model)
                self.assertFalse(self.request("GET", status_path, {"cookie": cookie}).json()["locked"])
        self.assertEqual(selected_model(self.static_root, "codex"), "gpt-5.6-sol")
        self.assertEqual(choose(None).status, 204)
        self.assertIsNone(selected_model(self.static_root, "claude"))
        self.assertEqual(selected_model(self.static_root, "codex"), "gpt-5.6-sol")

    def test_another_ai_takes_over_with_the_page_open(self) -> None:
        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        csrf = self.request("GET", "/api/status", {"cookie": cookie}).json()["session"]["csrf_token"]
        headers = {
            "cookie": cookie,
            "origin": "http://localhost:4200",
            "sec-fetch-site": "same-origin",
            "content-type": "application/json",
        }
        asked, answer = [], {}

        def switch(provider_id, model):
            asked.append((provider_id, model))
            if answer["now"] is None:
                return None
            if answer["now"] == "busy":
                raise BlockingIOError
            status = ProviderStatus(provider_id, ProviderState.READY, "ready", provider_id=provider_id)
            return status, lambda: {"models": [{"id": "theirs", "name": "theirs"}]}

        def app(**more):
            self.app = create_app(
                ControllerConfig(self.static_root),
                ProviderStatus("codex", ProviderState.READY, "ready", provider_id="codex"),
                self.authority,
                provider_account=lambda: {"models": [{"id": "ours", "name": "ours"}]},
                provider_model_root=self.static_root,
                **more,
            )

        def change(provider_id, model=None, *, token=csrf):
            body = json.dumps({"provider": provider_id, "model": model}).encode()
            path = "/api/provider/commands/switch"
            return asyncio.run(asgi_request(self.app, "POST", path, {**headers, "x-clipen-csrf": token}, body=body))

        def current():
            return self.request("GET", "/api/status", {"cookie": cookie}).json()["provider"]["id"]

        app(switch_ai=switch)
        self.assertEqual(change("claude", token="invalid").status, 403)
        self.assertEqual(change("nobody").status, 400)
        self.assertEqual(asked, [])
        for now in (None, "busy"):
            answer["now"] = now
            self.assertEqual(change("claude").json(), {"switched": False})
            self.assertEqual(current(), "codex")
        answer["now"] = "ready"
        self.assertEqual(change("claude", "theirs").json(), {"switched": True})
        self.assertEqual(asked[-1], ("claude", "theirs"))
        self.assertEqual(current(), "claude")
        # Only the desktop app has it.
        app()
        self.assertEqual(change("claude").status, 404)

    def test_the_screen_setting_is_session_protected_and_saved(self) -> None:
        from clipen import i18n

        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        csrf = self.request("GET", "/api/status", {"cookie": cookie}).json()["session"]["csrf_token"]
        headers = {
            "cookie": cookie,
            "origin": "http://localhost:4200",
            "sec-fetch-site": "same-origin",
            "content-type": "application/json",
        }

        def choose(value, *, token=csrf):
            return asyncio.run(
                asgi_request(
                    self.app,
                    "POST",
                    "/api/system/commands/screen-awake",
                    {**headers, "x-clipen-csrf": token},
                    body=json.dumps({"screen_awake": value}).encode(),
                )
            )

        def saved():
            return self.request("GET", "/api/system/power", {"cookie": cookie}).json()

        with patch.object(i18n, "data_root", return_value=self.static_root):
            self.assertEqual(self.request("GET", "/api/system/power").status, 401)
            self.assertEqual(saved()["screen_awake"], "plugged_in")
            self.assertEqual(choose("system", token="invalid").status, 403)
            self.assertEqual(choose("never").status, 400)
            self.assertEqual(choose(False).status, 400)
            self.assertEqual(choose("always").status, 204)
            power = saved()
            self.assertEqual(power["screen_awake"], "always")
            self.assertIn("on_battery", power)
            self.assertEqual(choose("system").status, 204)
            self.assertEqual(saved()["screen_awake"], "system")

    def test_fixed_localhost_url_connects_each_browser_without_fragment_token(self) -> None:
        first = self.request(
            "POST",
            "/api/session/connect",
            {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
            },
        )
        second = self.request(
            "POST",
            "/api/session/connect",
            {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
            },
        )
        self.assertEqual(first.status, 200)
        self.assertEqual(second.status, 200)
        first_cookie = first.header("set-cookie")
        second_cookie = second.header("set-cookie")
        self.assertIsNotNone(first_cookie)
        self.assertEqual(first_cookie, second_cookie)
        assert first_cookie is not None
        status = self.request("GET", "/api/status", {"cookie": first_cookie.split(";", 1)[0]})
        self.assertEqual(status.status, 200)

    def test_rejects_invalid_host_origin_and_cross_site_mutation(self) -> None:
        bad_host = self.request("GET", "/api/health", {"host": "example.com"})
        self.assertEqual(bad_host.status, 400)

        bad_origin = self.request(
            "POST",
            "/api/session/connect",
            {
                "origin": "https://example.com",
                "sec-fetch-site": "cross-site",
            },
        )
        self.assertEqual(bad_origin.status, 403)

        missing_fetch_metadata = self.request(
            "POST",
            "/api/session/connect",
            {
                "origin": "http://localhost:4200",
            },
        )
        self.assertEqual(missing_fetch_metadata.status, 403)

    def test_future_mutations_require_session_and_csrf(self) -> None:
        connection = self.connect()
        set_cookie = connection.header("set-cookie")
        assert set_cookie is not None
        cookie = set_cookie.split(";", 1)[0]

        rejected = self.request(
            "POST",
            "/api/future-command",
            {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
                "cookie": cookie,
            },
        )
        self.assertEqual(rejected.status, 403)
        self.assertEqual(rejected.json()["error"]["code"], "csrf_failed")

    def test_private_instance_reopen_verifies_the_running_controller(self) -> None:
        self.app = create_app(
            ControllerConfig(self.static_root, instance_secret="i" * 32),
            self.provider,
            self.authority,
        )
        rejected = self.request("POST", "/api/instance/reopen")
        self.assertEqual(rejected.status, 404)

        reopened = self.request(
            "POST",
            "/api/instance/reopen",
            {"x-clipen-instance": "i" * 32},
        )
        self.assertEqual(reopened.status, 200)
        self.assertEqual(reopened.json(), {"running": True})

    def test_clipen_stop_closes_only_the_controller_that_holds_the_secret(self) -> None:
        stops = []
        self.app = create_app(
            ControllerConfig(self.static_root, instance_secret="i" * 32, request_stop=lambda: stops.append(True)),
            self.provider,
            self.authority,
        )
        self.assertEqual(self.request("POST", "/api/instance/stop").status, 404)
        self.assertEqual(self.request("POST", "/api/instance/stop", {"x-clipen-instance": "x" * 32}).status, 404)
        self.assertEqual(stops, [])
        stopped = self.request("POST", "/api/instance/stop", {"x-clipen-instance": "i" * 32})
        self.assertEqual(stopped.status, 200)
        self.assertEqual(stopped.json(), {"stopping": True})
        self.assertEqual(stops, [True])

    def test_a_live_design_frame_is_sealed_and_may_load_only_clipens_fonts(self) -> None:
        # A sealed frame has no origin of its own, so it asks for fonts as "null".
        font = self.request("GET", "/component-fonts/anton.ttf", {"origin": "null"})
        self.assertEqual(font.status, 200)
        self.assertEqual(font.header("access-control-allow-origin"), "*")
        self.assertEqual(self.request("GET", "/component-fonts/anton-OFL.txt", {"origin": "null"}).status, 404)
        self.assertEqual(
            self.request("GET", "/component-fonts/anton.ttf", {"origin": "https://example.com"}).status, 403
        )
        self.assertEqual(self.request("GET", "/api/status", {"origin": "null"}).status, 403)

        cookie = self.connect().header("set-cookie").split(";", 1)[0]
        page = self.request("GET", "/api/projects/p/production/r/live/page?revision=x&draft=e30", {"cookie": cookie})
        policy = page.header("content-security-policy") or ""
        self.assertIn("sandbox allow-scripts", policy)
        self.assertIn("default-src 'none'", policy)
        self.assertIn("frame-ancestors 'self'", policy)
        self.assertEqual(page.header("x-frame-options"), "SAMEORIGIN")
        caption = self.request("GET", "/api/projects/p/production/r/live/caption?revision=x&item=c", {"cookie": cookie})
        self.assertIn("sandbox allow-scripts", caption.header("content-security-policy") or "")
        # Everything else keeps Clipen's own policy.
        self.assertEqual(self.request("GET", "/").header("x-frame-options"), "DENY")

    def test_static_and_api_responses_have_security_cache_headers(self) -> None:
        index = self.request("GET", "/")
        self.assertEqual(index.status, 200)
        self.assertEqual(index.header("cache-control"), "no-store")
        self.assertEqual(index.header("x-frame-options"), "DENY")
        self.assertIn("frame-ancestors 'none'", index.header("content-security-policy") or "")

        asset = self.request("GET", "/assets/app.js")
        self.assertEqual(asset.status, 200)
        self.assertEqual(asset.header("cache-control"), "public, max-age=31536000, immutable")

        health = self.request("GET", "/api/health")
        self.assertEqual(health.status, 200)
        self.assertEqual(health.header("cache-control"), "no-store")


if __name__ == "__main__":
    unittest.main()
