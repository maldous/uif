import asyncio
import io
import json
import os
import socket
import threading
import time
import unittest
from contextlib import asynccontextmanager, contextmanager, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from unittest.mock import patch

from uif.ops_auth import Auth
from uif.ops_cli import main

HAS_TRANSPORT = all(find_spec(name) for name in ("fastapi", "httpx", "mcp", "uvicorn"))
APPROVED_ORIGIN = "https://ops.example"
ADMIN_SECRET = "temporary isolated administrator"
OPERATOR_SECRET = "temporary isolated operator"


class FixtureCore:
    specs: ClassVar = {
        "get_system_status": {},
        "get_pull_request": {"number": int},
        "get_audit_history": {},
        "list_operations": {},
        "get_provider_capacity": {},
        "search_logs": {"query": str | None, "limit": int | None},
        "ask": {"question": str, "project": str},
        "prepare_issue": {"title": str, "labels": list[str] | None},
        "confirm_action": {"confirmation": str},
    }

    def __init__(self):
        self.calls = []
        self.history = [{"seq": index, "stage": "tests"} for index in range(1, 4)]

    def call(self, actor, name, args):
        self.calls.append((actor, name, args))
        if args.get("query") == "private fixture secret":
            raise ValueError("private fixture secret")
        return {"name": name, "items": [args]}

    def events(self, after):
        if after > 9:
            return [
                {
                    "seq": 3,
                    "stage": "history",
                    "outcome": "gap",
                    "gap": {"kind": "refresh_required", "first": 4, "last": after},
                }
            ]
        return [row for row in self.history if row["seq"] > after]


def authorization(token):
    return {"Authorization": f"Bearer {token}"}


@unittest.skipUnless(
    HAS_TRANSPORT, "Optional operations transport dependencies unavailable"
)
class TransportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        path = Path(self.temporary.name)
        self.assets = path / "dist"
        self.assets.mkdir()
        (self.assets / "assets").mkdir()
        (self.assets / "assets" / "site.js").write_text("console.log('fixture')")
        (self.assets / "index.html").write_text("<title>Operations sign in</title>")
        (self.assets / "private-state.json").write_text("fixture outside asset surface")
        (self.assets / "assets" / "elsewhere.js").symlink_to(path / "outside.js")
        (path / "outside.js").write_text("fixture outside asset root")
        self.auth = Auth(path / "auth")
        self.auth.set_secret("admin", ADMIN_SECRET)
        self.auth.set_secret("operator", OPERATOR_SECRET)
        self.core = FixtureCore()
        self.token = self.auth.issue_token(
            "fixture", ["get_system_status", "get_pull_request"]
        )
        self.stream_token = self.auth.issue_token("stream", ["events"])

    def app(self, *origins):
        from uif.ops_http import create_app

        return create_app(
            self.core, self.auth, self.assets, [APPROVED_ORIGIN, *origins]
        )

    @asynccontextmanager
    async def asgi_client(self, app=None):
        import httpx

        if app is None:
            app = self.app()
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url=APPROVED_ORIGIN) as client,
        ):
            yield client

    @contextmanager
    def live_server(self):
        import httpx

        from uif.ops_http import serve

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        stop = threading.Event()
        thread_errors = []

        def run():
            try:
                serve(self.app(f"http://127.0.0.1:{port}"), port, stop)
            except BaseException as exc:  # noqa: BLE001 - Retain process and thread startup failures.
                thread_errors.append(exc)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with httpx.Client(trust_env=False, timeout=2) as client:
                for _ in range(100):
                    try:
                        if client.get(url + "/").status_code == 200:
                            break
                    except httpx.ConnectError:
                        if not thread.is_alive():
                            self.fail(
                                f"Listener stopped during startup: {thread_errors}"
                            )
                    time.sleep(0.02)
                else:
                    self.fail("Isolated listener did not start")
            yield url, stop
        finally:
            stop.set()
            thread.join(timeout=7)
            self.assertFalse(thread.is_alive())
            self.assertEqual(thread_errors, [])

    async def test_draft_review_requires_private_admin_and_matching_revision(self):
        from uif.ops_drafts import Drafts

        self.core.project = {
            "repository": "maldous/uif",
            "id": "fixture",
            "enrolled": True,
        }
        self.core.revision = "a" * 40
        drafts = Drafts(["draft_restart_uif"], self.core.project, self.core.revision)
        raw = drafts.compose("draft_restart_uif", {})["review_document"]
        url = "/api/v1/review_uif_draft"
        async with self.asgi_client() as client:

            async def check(headers, status, document=raw):
                response = await client.post(
                    url, json={"document": document}, headers=headers
                )
                self.assertEqual(response.status_code, status)
                if status == 200:
                    self.assertFalse(response.json()["executed"])

            await check(authorization(self.token), 403)
            for secret, code in ((OPERATOR_SECRET, 403), (ADMIN_SECRET, 200)):
                headers = {"Origin": APPROVED_ORIGIN}
                login = await client.post(
                    "/api/v1/login", json={"secret": secret}, headers=headers
                )
                await check(headers, 403)
                headers["X-CSRF-Token"] = login.json()["csrf"]
                await check(headers, code)
            await check(headers, 422, raw.replace("fixture", "other"))
            await check(
                headers, 422, raw.replace("restart_uif", "restore_operations_service")
            )
            await check(headers, 422, raw.replace("{}", '{"extra":1}'))
            self.assertFalse(self.core.calls)

    async def test_browser_session_origin_csrf_human_role_and_asset_surface(self):
        async with self.asgi_client() as client:
            headers = {"Origin": APPROVED_ORIGIN}
            self.assertIn("Operations sign in", (await client.get("/")).text)
            self.assertEqual((await client.get("/assets/site.js")).status_code, 200)
            self.assertEqual(
                (await client.get("/assets/elsewhere.js")).status_code, 404
            )
            self.assertEqual((await client.get("/private-state.json")).status_code, 404)
            self.assertEqual((await client.get("/api/v1/session")).status_code, 401)

            for origin in (None, "https://different.example"):
                response = await client.post(
                    "/api/v1/login",
                    json={"secret": ADMIN_SECRET},
                    headers={"Origin": origin} if origin else {},
                )
                self.assertEqual(response.status_code, 403)
            response = await client.post(
                "/api/v1/login", json={"secret": OPERATOR_SECRET}, headers=headers
            )
            self.assertEqual(response.status_code, 200)
            for attribute in (
                "Secure",
                "HttpOnly",
                "SameSite=strict",
                "Path=/",
                "Max-Age=",
            ):
                self.assertIn(attribute, response.headers["Set-Cookie"])
            csrf = response.json()["csrf"]
            self.assertEqual(
                (await client.get("/api/v1/session")).json()["role"], "operator"
            )
            self.assertEqual(
                (
                    await client.post(
                        "/api/v1/get_system_status", json={}, headers=headers
                    )
                ).status_code,
                403,
            )
            headers["X-CSRF-Token"] = csrf
            result = await client.post(
                "/api/v1/get_system_status", json={}, headers=headers
            )
            self.assertEqual(result.status_code, 200)
            self.assertTrue(self.core.calls[-1][0]["human"])
            denied = await client.post(
                "/api/v1/confirm_action",
                json={"confirmation": "fixture"},
                headers=headers,
            )
            self.assertEqual(denied.status_code, 403)

            response = await client.post(
                "/api/v1/login", json={"secret": ADMIN_SECRET}, headers=headers
            )
            headers["X-CSRF-Token"] = response.json()["csrf"]
            accepted = await client.post(
                "/api/v1/confirm_action",
                json={"confirmation": "fixture"},
                headers=headers,
            )
            self.assertEqual(accepted.status_code, 200)
            self.assertEqual(self.core.calls[-1][0]["role"], "admin")
            self.assertEqual(
                (await client.post("/api/v1/logout", headers=headers)).status_code, 204
            )
            self.assertEqual((await client.get("/api/v1/session")).status_code, 401)

    async def test_http_schema_bounded_validation_and_machine_permissions(self):
        async with self.asgi_client() as client:
            headers = authorization(self.token)
            self.assertEqual((await client.get("/openapi.json")).status_code, 401)
            schema = (await client.get("/openapi.json", headers=headers)).json()
            self.assertEqual(schema["openapi"], "3.1.0")
            self.assertEqual(
                set(schema["paths"]),
                {"/api/v1/get_system_status", "/api/v1/get_pull_request"},
            )
            self.assertIn("MachineToken", schema["components"]["securitySchemes"])
            self.assertEqual(
                (await client.get("/api/v1/session", headers=headers)).status_code, 401
            )
            self.assertEqual(
                (await client.get("/api/v1/events", headers=headers)).status_code, 403
            )
            self.assertEqual(
                (
                    await client.get("/", headers={"Host": "outside.example"})
                ).status_code,
                403,
            )
            self.assertEqual(
                (
                    await client.get("/", headers={"Host": "localhost:invalid"})
                ).status_code,
                403,
            )
            for inputs in (
                {"number": True},
                {"number": "1"},
                {"number": 1, "extra": 2},
                {},
            ):
                response = await client.post(
                    "/api/v1/get_pull_request", json=inputs, headers=headers
                )
                self.assertEqual(response.status_code, 422)
            permitted = await client.post(
                "/api/v1/get_pull_request", json={"number": 3}, headers=headers
            )
            self.assertEqual(
                permitted.json(), {"name": "get_pull_request", "items": [{"number": 3}]}
            )
            self.assertEqual(self.core.calls[-1][0]["actor"], "machine:fixture")
            response = await client.post(
                "/api/v1/confirm_action",
                headers=headers,
                json={"confirmation": "fixture"},
            )
            self.assertEqual(response.status_code, 403)

            search = self.auth.issue_token("search", ["search_logs"])
            response = await client.post(
                "/api/v1/search_logs",
                headers=authorization(search),
                json={"query": "private fixture secret"},
            )
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private fixture secret", response.text)
            self.assertEqual(
                (
                    await client.post("/api/v1/not_available", json={}, headers=headers)
                ).status_code,
                404,
            )

            async def chunks():
                yield b" " * (64 * 1024)
                yield b"{}"

            oversized = await client.post(
                "/api/v1/get_system_status",
                content=chunks(),
                headers={**headers, "Content-Type": "application/json"},
            )
            self.assertEqual(oversized.status_code, 413)
            self.assertEqual(
                (
                    await client.post(
                        "/api/v1/get_system_status", content="{}", headers=headers
                    )
                ).status_code,
                415,
            )
            malformed = await client.post(
                "/mcp",
                headers=headers,
                json={
                    "jsonrpc": "private fixture secret",
                    "method": "tools/list",
                },
            )
            self.assertEqual(malformed.status_code, 400)
            self.assertNotIn("private fixture secret", malformed.text)
            with self.assertNoLogs(level="WARNING"):
                malformed_tool = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": ["private fixture secret"]},
                    },
                )
            self.assertEqual(malformed_tool.status_code, 400)
            self.assertNotIn("private fixture secret", malformed_tool.text)

    async def test_global_login_rate_limit_is_bounded(self):
        async with self.asgi_client() as client:
            for _ in range(12):
                denied = await client.post("/api/v1/login", json={})
                self.assertEqual(denied.status_code, 422)
            blocked = await client.post("/api/v1/login", json={})
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("Retry-After", blocked.headers)

    async def test_stop_rejects_queued_and_new_work(self):
        finished = threading.Event()
        reached_capacity = threading.Event()
        lock = threading.Lock()
        original = self.core.call
        started = 0

        def blocking_call(*args):
            nonlocal started
            with lock:
                started += 1
                if started == 8:
                    reached_capacity.set()
            if not finished.wait(3):
                raise RuntimeError("Fixture did not release admitted work")
            return original(*args)

        self.core.call = blocking_call
        app = self.app()
        async with self.asgi_client(app) as client:
            headers = authorization(self.token)
            requests = [
                asyncio.create_task(
                    client.post("/api/v1/get_system_status", json={}, headers=headers)
                )
                for _ in range(12)
            ]
            try:
                async with asyncio.timeout(2):
                    while not reached_capacity.is_set():
                        await asyncio.sleep(0.01)
                app.state.stop.set()
                response = await client.post(
                    "/api/v1/get_system_status", json={}, headers=headers
                )
                self.assertEqual(response.status_code, 503)
            finally:
                finished.set()
                results = await asyncio.gather(*requests)
        self.assertEqual(started, 8)
        self.assertCountEqual(
            [response.status_code for response in results], [200] * 8 + [503] * 4
        )

    async def test_private_validation_requires_exact_scope_admin_and_loopback(self):
        from uif.ops_core import Core
        from uif.ops_validation import CHECKS, PLACEHOLDER

        self.core.specs = Core.specs
        name = "validate_restart_uif"
        admin = self.auth.issue_token("fixture", [name], role="admin")
        operator = self.auth.issue_token("operator", [name])
        async with self.asgi_client() as client:

            async def request(token, method, *, local=True, **params):
                response = await client.post(
                    ("http://127.0.0.1" if local else APPROVED_ORIGIN) + "/mcp",
                    headers=authorization(token)
                    | {"Accept": "application/json, text/event-stream"},
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": method,
                        "params": params,
                    },
                )
                self.assertEqual(response.status_code, 200)
                return response.json()["result"]

            for token, local in [(admin, False), (operator, True), (self.token, True)]:
                tools = (await request(token, "tools/list", local=local))["tools"]
                self.assertFalse({t["name"] for t in tools} & set(CHECKS))
                self.assertTrue(
                    (
                        await request(
                            token, "tools/call", local=local, name=name, arguments={}
                        )
                    )["isError"]
                )
            tools = (await request(admin, "tools/list"))["tools"]
            self.assertEqual([t["name"] for t in tools], [name])
            verdict = (await request(admin, "tools/call", name=name, arguments={}))[
                "structuredContent"
            ]
            self.assertTrue(verdict["inputs_valid"])
            self.assertFalse(
                verdict["authorized"]
                or verdict["executed"]
                or verdict["target_verified"]
            )
            for other in ("restart_uif", "validate_shutdown_uif", "confirm_action"):
                self.assertTrue(
                    (await request(admin, "tools/call", name=other, arguments={}))[
                        "isError"
                    ]
                )
            all_checks = self.auth.issue_token("fixture", CHECKS, role="admin")
            tools = (await request(all_checks, "tools/list"))["tools"]
            self.assertEqual(len(tools), 59)
            self.assertIn("validate_get_sentry", CHECKS)
            self.assertEqual({t["name"] for t in tools}, set(CHECKS))
            for tool in tools:
                self.assertTrue(tool["annotations"]["readOnlyHint"])
                self.assertFalse(tool["inputSchema"]["additionalProperties"])
            for value in (PLACEHOLDER, "private fixture secret"):
                result = await request(
                    all_checks,
                    "tools/call",
                    name="validate_confirm_action",
                    arguments={"confirmation": value},
                )
                self.assertEqual(result.get("isError", False), value != PLACEHOLDER)
                self.assertNotIn(value, json.dumps(result))
            self.assertEqual(self.core.calls, [])

    async def test_admin_machine_grant_cannot_expand_mcp(self):
        from uif.ops_admin import Capability
        from uif.ops_auth import ADMIN_OPERATIONS, CONFIRMATIONS

        # Deliberately register every name, so the fixture itself cannot explain denial.
        denied = ADMIN_OPERATIONS | {c.value for c in Capability} | {"future_operation"}
        self.core.specs = self.core.specs | {key: {} for key in denied}
        token = self.auth.issue_token(
            "private", (denied - CONFIRMATIONS) | {"get_system_status"}, role="admin"
        )
        headers = authorization(token) | {
            "Accept": "application/json, text/event-stream"
        }
        async with self.asgi_client() as client:

            async def invoke(method, **params):
                response = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": method,
                        "params": params,
                    },
                )
                self.assertEqual(response.status_code, 200)
                return response.json()["result"]

            tools = (await invoke("tools/list"))["tools"]
            self.assertEqual([t["name"] for t in tools], ["get_system_status"])
            self.assertIs(tools[0]["annotations"]["readOnlyHint"], True)
            for name in sorted(denied):
                result = await invoke("tools/call", name=name, arguments={})
                self.assertIs(result["isError"], True, name)
            self.assertEqual(self.core.calls, [])

    async def test_real_sdk_and_typed_cli_parity_reconnect_denial_and_revocation(self):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        @asynccontextmanager
        async def sdk(url, token):
            async with (
                httpx.AsyncClient(
                    headers=authorization(token), trust_env=False, timeout=4
                ) as client,
                streamable_http_client(url + "/mcp", http_client=client) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                yield session

        with self.live_server() as (url, _stop):
            async with sdk(url, self.token) as session:
                listed = await session.list_tools()
                self.assertEqual(
                    {tool.name for tool in listed.tools},
                    {"get_system_status", "get_pull_request"},
                )
                result = await session.call_tool("get_pull_request", {"number": 7})
                self.assertFalse(result.isError)
                denied = await session.call_tool(
                    "confirm_action", {"confirmation": "fixture"}
                )
                self.assertTrue(denied.isError)
                invalid = await session.call_tool("get_pull_request", {"number": True})
                self.assertTrue(invalid.isError)
            arguments = ["--url", url, "get_pull_request", "--number", "7"]
            output = io.StringIO()
            with (
                patch.dict(os.environ, {"UIF_OPERATIONS_TOKEN": self.token}),
                redirect_stdout(output),
            ):
                self.assertEqual(main(arguments), 0)
            self.assertEqual(result.structuredContent, json.loads(output.getvalue()))

            with self.assertRaises(ExceptionGroup) as failure:
                async with sdk(url, self.token) as reconnected:
                    again = await reconnected.call_tool(
                        "get_pull_request", {"number": 7}
                    )
                    self.assertEqual(again.structuredContent, result.structuredContent)
                    self.assertTrue(self.auth.revoke_token(self.token))
                    await reconnected.list_tools()
            group = failure.exception.subgroup(
                lambda error: (
                    isinstance(error, httpx.HTTPStatusError)
                    and error.response.status_code == 401
                )
            )
            self.assertIsNotNone(group)

    async def test_ask_requires_evidence_scopes_in_http_and_sdk_discovery(self):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        denied = self.auth.issue_token("ask-alone", ["ask"])
        allowed = self.auth.issue_token(
            "ask-with-evidence",
            [
                "ask",
                "get_system_status",
                "list_operations",
                "get_provider_capacity",
                "search_logs",
            ],
        )
        with self.live_server() as (url, _stop):
            for token, expected in ((denied, False), (allowed, True)):
                async with httpx.AsyncClient(
                    headers=authorization(token),
                    trust_env=False,
                    timeout=4,
                ) as client:
                    schema = (await client.get(url + "/openapi.json")).json()
                    self.assertEqual("/api/v1/ask" in schema["paths"], expected)
                    response = await client.post(
                        url + "/api/v1/ask",
                        json={"project": "fixture", "question": "Status?"},
                    )
                    self.assertEqual(response.status_code, 200 if expected else 403)
                    async with (
                        streamable_http_client(url + "/mcp", http_client=client) as (
                            read,
                            write,
                            _,
                        ),
                        ClientSession(read, write) as session,
                    ):
                        await session.initialize()
                        listed = await session.list_tools()
                        self.assertEqual(
                            "ask" in {tool.name for tool in listed.tools}, expected
                        )
                        for tool in listed.tools:
                            self.assertIs(
                                tool.annotations.readOnlyHint, tool.name != "ask"
                            )
                            self.assertIs(
                                tool.annotations.openWorldHint, tool.name == "ask"
                            )

    async def test_real_event_replay_header_gap_revocation_and_explicit_scope(self):
        import httpx

        async def next_frame(lines):
            fields = {}
            async for line in lines:
                if line.startswith("data:"):
                    fields["data"] = json.loads(line[5:])
                    return fields
                if ": " in line:
                    key, value = line.split(": ", 1)
                    fields[key] = value
            return fields

        with self.live_server() as (url, _stop):
            async with httpx.AsyncClient(
                base_url=url, trust_env=False, timeout=4
            ) as client:
                permitted_headers = authorization(self.stream_token)
                async with client.stream(
                    "GET", "/api/v1/events?after=1", headers=permitted_headers
                ) as response:
                    self.assertEqual(response.status_code, 200)
                    first = await next_frame(response.aiter_lines())
                    self.assertEqual(first["id"], "2")
                async with client.stream(
                    "GET",
                    "/api/v1/events?after=0",
                    headers={**permitted_headers, "Last-Event-ID": "2"},
                ) as response:
                    lines = response.aiter_lines()
                    self.assertEqual((await next_frame(lines))["id"], "3")
                    self.assertTrue(self.auth.revoke_token(self.stream_token))
                    self.assertEqual(await next_frame(lines), {})
                denied = await client.get(
                    "/api/v1/events", headers=authorization(self.token)
                )
                self.assertEqual(denied.status_code, 403)
                token = self.auth.issue_token("gap", ["events"])
                async with client.stream(
                    "GET", "/api/v1/events?after=99", headers=authorization(token)
                ) as response:
                    gap = await next_frame(response.aiter_lines())
                    self.assertEqual(gap["event"], "gap")
                    self.assertEqual(gap["data"]["gap"]["kind"], "refresh_required")

    async def test_stop_closes_open_event_stream_before_grace_timeout(self):
        import httpx

        with self.live_server() as (url, stop):
            async with (
                httpx.AsyncClient(base_url=url, trust_env=False, timeout=2) as client,
                client.stream(
                    "GET",
                    "/api/v1/events?after=3",
                    headers=authorization(self.stream_token),
                ) as response,
            ):
                self.assertEqual(response.status_code, 200)
                lines = response.aiter_lines()
                self.assertEqual(await anext(lines), "retry: 2000")
                started = time.monotonic()
                stop.set()
                async with asyncio.timeout(2):
                    self.assertEqual([line async for line in lines if line], [])
        self.assertLess(time.monotonic() - started, 3)
