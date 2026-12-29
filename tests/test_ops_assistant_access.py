"""Exercise assistant authority through the Operations ASGI transports."""

import time
import unittest
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from test_ops_core import PRIVATE_MARKER, fixture
from test_ops_remote import CONFIG as REMOTE_CONFIG
from test_ops_remote import HAS_REMOTE, HEADER
from test_ops_transport import (
    APPROVED_ORIGIN,
    HAS_TRANSPORT,
    OPERATOR_SECRET,
    authorization,
)

from uif.ops_auth import Auth
from uif.ops_chat import Admission, Answer, Chat, Route
from uif.ops_core import Core

ASK = "/api/v1/ask"
PROJECT = "sample-project"
REVISION = "a" * 40
ANSWER = "Open Overview and compare the scan and observation times."
OPERATOR_QUESTION = "Where is the overview? PrivateFixtureCanary"
MACHINE_SCOPES = frozenset(
    {
        "ask",
        "get_system_status",
        "list_operations",
        "get_provider_capacity",
        "search_logs",
    }
)


@unittest.skipUnless(HAS_TRANSPORT, "Optional Operations transports unavailable")
class AssistantAccessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        journal, self.operation = fixture(self.root)
        self.addCleanup(journal.close)
        self.assets = self.root / "dist"
        self.assets.mkdir()
        self.auth = Auth(self.root / "auth", session_seconds=60)
        self.auth.set_secret("operator", OPERATOR_SECRET)
        self.admit = Mock(
            return_value=Admission(
                "available", True, 65_536, frozenset({"text", "max_tokens"})
            )
        )
        self.complete = Mock(return_value=Answer(ANSWER, ("overview",), cost=0))
        route = Route(
            "fixture",
            "Fixture provider",
            "fixture-model",
            "fixture-account",
            frozenset({PROJECT}),
            Mock(return_value=True),
            self.admit,
            self.complete,
        )
        chat = Chat((route,))
        self.chat = Mock(wraps=chat)
        self.core = Core(
            self.root / "state.db",
            REVISION,
            {"id": PROJECT, "name": "Sample project"},
            Mock(),
            Mock(),
            Mock(),
            self.chat,
        )

    @asynccontextmanager
    async def browser_clients(self, count=1):
        import httpx

        from uif.ops_http import create_app

        app = create_app(self.core, self.auth, self.assets, [APPROVED_ORIGIN])
        async with app.router.lifespan_context(app), AsyncExitStack() as stack:
            clients = []
            for _ in range(count):
                clients.append(
                    await stack.enter_async_context(
                        httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app),
                            base_url=APPROVED_ORIGIN,
                            trust_env=False,
                        )
                    )
                )
            yield clients

    async def login(self, client):
        origin = {"Origin": APPROVED_ORIGIN}
        response = await client.post(
            "/api/v1/login", json={"secret": OPERATOR_SECRET}, headers=origin
        )
        self.assertEqual(response.status_code, 200)
        session = response.json()
        self.assertEqual(session["role"], "operator")
        self.assertNotIn("conversation", session)
        return {**origin, "X-CSRF-Token": session["csrf"]}

    async def ask(self, client, headers, **values):
        return await client.post(
            ASK,
            headers=headers,
            json={"project": PROJECT, "question": OPERATOR_QUESTION, **values},
        )

    def assert_no_chat(self):
        self.chat.ask.assert_not_called()
        self.admit.assert_not_called()
        self.complete.assert_not_called()

    async def test_anonymous_origin_csrf_and_project_denials_stop_before_chat(self):
        async with self.browser_clients() as (browser,):
            anonymous = await self.ask(browser, {"Origin": APPROVED_ORIGIN})
            self.assertEqual(anonymous.status_code, 401)
            headers = await self.login(browser)
            for case, request_headers in (
                ("missing origin", {"X-CSRF-Token": headers["X-CSRF-Token"]}),
                (
                    "different origin",
                    {**headers, "Origin": "https://outside.example.invalid"},
                ),
                ("missing CSRF", {"Origin": APPROVED_ORIGIN}),
                ("different CSRF", {**headers, "X-CSRF-Token": "incorrect"}),
            ):
                with self.subTest(case=case):
                    self.assertEqual(
                        (await self.ask(browser, request_headers)).status_code, 403
                    )
            forbidden = await self.ask(browser, headers, project="outside-project")
            self.assertEqual(forbidden.status_code, 403)
        self.assert_no_chat()

    async def test_expired_browser_and_machine_credentials_stop_before_chat(self):
        async with self.browser_clients() as (browser,):
            with patch("uif.ops_auth.time", wraps=time) as clock:
                clock.monotonic.return_value = 1000
                clock.time.return_value = 1000
                headers = await self.login(browser)
                token = self.auth.issue_token("fixture", MACHINE_SCOPES, ttl_seconds=60)
                self.assertEqual(
                    (await browser.get("/api/v1/session")).status_code, 200
                )
                self.assertIsNotNone(self.auth.machine(token))
                clock.monotonic.return_value = 1060
                clock.time.return_value = 1060
                self.assertEqual((await self.ask(browser, headers)).status_code, 401)
                self.assertEqual(
                    (await self.ask(browser, authorization(token))).status_code, 401
                )
        self.assert_no_chat()

    async def test_machine_requires_every_existing_scope_and_returns_local_evidence_only(
        self,
    ):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with self.browser_clients() as (client,):
            headers = await self.login(client)
            for absent in sorted(MACHINE_SCOPES):
                with self.subTest(absent=absent):
                    token = self.auth.issue_token("limited", MACHINE_SCOPES - {absent})
                    self.assertEqual(
                        (await self.ask(client, authorization(token))).status_code, 403
                    )
            token = self.auth.issue_token("permitted", MACHINE_SCOPES)
            response = await self.ask(client, headers | authorization(token))
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertFalse(result["generated"])
            self.assertIsNone(result["session"])
            self.assertIsNone(result.get("provider"))
            self.assertIsNone(result.get("model"))
            self.assertNotEqual(result["answer"], ANSWER)
            self.assertIn("overview", result["references"])
            self.assertEqual(result["observation"]["release"], REVISION)
            self.assertEqual(result["observation"]["scans"], 7)

            client.headers.update(authorization(token))
            async with (
                streamable_http_client(
                    APPROVED_ORIGIN + "/mcp", http_client=client
                ) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                self.assertIn(
                    "ask", {tool.name for tool in (await session.list_tools()).tools}
                )
                mcp_result = await session.call_tool(
                    "ask", {"question": OPERATOR_QUESTION, "project": PROJECT}
                )
                self.assertFalse(mcp_result.isError)
                self.assertEqual(mcp_result.structuredContent, result)
        self.assert_no_chat()

    async def test_authenticated_operator_gets_generated_answer_and_separate_local_evidence(
        self,
    ):
        async with self.browser_clients() as (browser,):
            response = await self.ask(browser, await self.login(browser))
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["generated"])
        self.assertEqual(result["answer"], ANSWER)
        self.assertEqual(result["references"], ["overview"])
        self.assertIn("overview", result["destinations"])
        self.assertRegex(result["session"], r"^[a-f0-9]{48}$")
        local = self.core.status()
        self.assertEqual(
            result["observation"],
            {
                key: local[key]
                for key in (
                    "scans",
                    "last_sync",
                    "active",
                    "state",
                    "release",
                )
            },
        )
        self.assertNotIn(PRIVATE_MARKER, response.text)
        self.chat.ask.assert_called_once()
        self.admit.assert_called_once()
        self.complete.assert_called_once()
        prompt = self.complete.call_args.args[0]
        self.assertTrue(prompt.sources)
        self.assertTrue(all(source.visibility == "public" for source in prompt.sources))
        for private in (
            OPERATOR_QUESTION,
            "PrivateFixtureCanary",
            PRIVATE_MARKER,
            REVISION,
            self.operation["op"],
            self.operation["id"],
            PROJECT,
        ):
            self.assertNotIn(private, repr(prompt))

    async def test_same_role_browser_sessions_cannot_share_conversation(self):
        async with self.browser_clients(2) as (first, other):
            first_headers = await self.login(first)
            other_headers = await self.login(other)
            started = await self.ask(first, first_headers)
            self.assertEqual(started.status_code, 200)
            conversation = started.json()["session"]
            wrong_csrf = await self.ask(other, first_headers, session=conversation)
            self.assertEqual(wrong_csrf.status_code, 403)
            self.chat.ask.assert_called_once()
            denied = await self.ask(other, other_headers, session=conversation)
            self.assertEqual(denied.status_code, 404)
            self.assertNotIn(ANSWER, denied.text)
            self.complete.assert_called_once()

            continued = await self.ask(first, first_headers, session=conversation)
            self.assertEqual(continued.status_code, 200)
            self.assertEqual(continued.json()["session"], conversation)
            self.assertTrue(continued.json()["generated"])
            self.assertEqual(self.complete.call_count, 2)
            self.assertEqual(self.complete.call_args.args[0].summary[0].answer, ANSWER)

    @unittest.skipUnless(
        HAS_REMOTE, "Optional remote Operations transports unavailable"
    )
    async def test_authenticated_remote_read_transport_has_no_assistant(self):
        import httpx
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        from uif.ops_remote import create_remote

        app = create_remote(self.core, REMOTE_CONFIG)
        signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(time.time())
        assertion = jwt.encode(
            {
                "aud": [REMOTE_CONFIG["audience"]],
                "iss": REMOTE_CONFIG["issuer"],
                "email": REMOTE_CONFIG["email"],
                "sub": "assistant-access-test",
                "type": "app",
                "exp": now + 60,
                "iat": now - 10,
            },
            signer,
            algorithm="RS256",
            headers={"kid": "local-fixture"},
        )
        origin = REMOTE_CONFIG["origin"]
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                base_url=origin,
                headers={HEADER: assertion},
                transport=httpx.ASGITransport(app=app),
                trust_env=False,
            ) as client,
        ):
            app.state.access_keys.for_id = AsyncMock(return_value=signer.public_key())
            async with (
                streamable_http_client(origin + "/mcp", http_client=client) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                self.assertNotIn(
                    "ask", {tool.name for tool in (await session.list_tools()).tools}
                )
                status = await session.call_tool("get_system_status", {})
                self.assertFalse(status.isError)
                self.assertEqual(status.structuredContent["release"], REVISION)
                denied = await session.call_tool(
                    "ask", {"project": PROJECT, "question": OPERATOR_QUESTION}
                )
                self.assertTrue(denied.isError)
                self.assertIsNone(denied.structuredContent)
        self.assert_no_chat()

    async def test_browser_rotation_discards_inflight_answer(self):
        from uif.ops_inference import browser_active

        def complete(_prompt):
            active = browser_active.get()
            self.assertTrue(active())
            self.auth.set_secret("operator", OPERATOR_SECRET)
            self.assertFalse(active())
            return Answer(ANSWER, ("overview",), cost=0)

        self.complete.side_effect = complete
        async with self.browser_clients() as (browser,):
            response = await self.ask(browser, await self.login(browser))
        self.assertEqual(response.status_code, 401)
        self.assertNotIn(ANSWER, response.text)
        self.complete.assert_called_once()

    async def test_settled_answer_survives_missing_observation(self):
        async with self.browser_clients() as (browser,):
            headers = await self.login(browser)
            with patch.object(self.core, "status", side_effect=OSError("local failure")):
                response = await self.ask(browser, headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], ANSWER)
        self.assertIsNone(response.json()["observation"])
        self.assertTrue(response.json()["partial"])
        self.complete.assert_called_once()
