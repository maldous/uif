import asyncio
import json
import socket
import threading
import time
import unittest
from contextlib import asynccontextmanager
from importlib.util import find_spec
from unittest.mock import patch

from uif.ops_core import Core

HAS_REMOTE = all(
    find_spec(name)
    for name in ("cryptography", "fastapi", "httpx", "jwt", "mcp", "uvicorn")
)
CONFIG = {
    "issuer": "https://synthetic-review.cloudflareaccess.com",
    "audience": "a" * 64,
    "email": "operator@example.invalid",
    "origin": "https://remote.example.invalid",
}
HEADER = "Cf-Access-Jwt-Assertion"
HOST = CONFIG["origin"].removeprefix("https://")
TOOLS = {
    "get_system_status",
    "get_health_report",
    "list_projects",
    "get_project_status",
    "get_issue_status",
    "get_history",
    "search_logs",
    "inspect_error",
    "get_operation_timeline",
}
PRIVATE = "fixture private payload"


class FixtureCore:
    specs = Core.specs

    def __init__(self):
        self.calls = []

    def call(self, actor, name, args):
        self.calls.append((actor, name, args))
        if name in {"search_logs", "get_operation_timeline", "inspect_error"}:
            if args.get("query") == PRIVATE:
                raise ValueError(PRIVATE)
            if args.get("query") == "fixture HTTP error":
                from starlette.exceptions import HTTPException

                raise HTTPException(503, PRIVATE)
            return {
                "items": [
                    {
                        "seq": 1,
                        "stage": "build",
                        "outcome": "WorkerError",
                        "issue": PRIVATE,
                        "message": PRIVATE,
                        "attempt": 1,
                    }
                ],
                "gaps": [{"seq": 2, "kind": "journal_missing", "secret": PRIVATE}],
                "raw": PRIVATE,
            }
        if name == "get_history":
            return {
                "state": "observed",
                "archives": [{"first": 1, "last": 2, "name": PRIVATE}],
                "incidents": [{"stage": "build", "outcome": "WorkerError", "total": 1}],
            }
        if name == "get_health_report":
            return {
                "state": "degraded",
                "baseline": {"id": args.get("finding"), "details": PRIVATE},
                "comparison": "insufficient_evidence",
                "items": [
                    {
                        "id": "history",
                        "component": "history",
                        "state": "degraded",
                        "reference": "get_history",
                        "link": "#health/history",
                        "release": "b" * 40,
                        "details": PRIVATE,
                    }
                ],
            }
        if name == "get_issue_status":
            if not actor.get("remote"):
                raise AssertionError("Journal-only principal required")
            return {
                "issue": args["issue"],
                "stage": "build",
                "linear": {"title": PRIVATE},
                "assignee": PRIVATE,
                "error": "WorkerError",
            }
        if name == "list_projects":
            return {"state": "observed", "items": [self.project()], "truncated": True}
        if name == "get_project_status":
            return self.project()
        return {"state": "current", "release": "b" * 40, "secret": PRIVATE}

    @staticmethod
    def project():
        return {
            "name": "Example",
            "state": "observed",
            "enrolled": False,
            "holds": [PRIVATE],
            "token": PRIVATE,
        }


@unittest.skipUnless(HAS_REMOTE, "Optional remote Operations dependencies unavailable")
class RemoteTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        cls.signers = {
            name: rsa.generate_private_key(public_exponent=65537, key_size=2048)
            for name in ("active", "rotated")
        }
        cls.jwks = {
            name: dict(
                jwt.algorithms.RSAAlgorithm.to_jwk(signer.public_key(), as_dict=True),
                kid=name,
                alg="RS256",
                use="sig",
            )
            for name, signer in cls.signers.items()
        }

    def setUp(self):
        self.core = FixtureCore()
        self.fetches = []
        self.keys = [self.jwks["active"]]
        self.jwks_status = 200
        self.jwks_body = None

    def assertion(self, *, signing="active", kid="active", omit=(), **patch):
        import jwt

        now = int(time.time())
        claims = {
            "aud": [CONFIG["audience"]],
            "iss": CONFIG["issuer"],
            "email": CONFIG["email"],
            "sub": "synthetic-subject",
            "type": "app",
            "exp": now + 60,
            "iat": now - 10,
            "nbf": now - 10,
        } | patch
        return jwt.encode(
            {name: value for name, value in claims.items() if name not in omit},
            self.signers[signing],
            algorithm="RS256",
            headers={"kid": kid, "jku": "https://keys.invalid/ignore"},
        )

    @asynccontextmanager
    async def client(self, core=None, *, peer="127.0.0.1", config=None):
        import httpx

        from uif.ops_remote import create_remote

        class KeyResponse(httpx.AsyncByteStream):
            def __init__(self, body):
                self.body = body

            async def __aiter__(self):
                for offset in range(0, len(self.body), 1024):
                    yield self.body[offset : offset + 1024]

        def issuer(request):
            self.fetches.append(str(request.url))
            body = self.jwks_body
            if body is None:
                body = json.dumps({"keys": self.keys}).encode()
            return httpx.Response(
                self.jwks_status,
                headers={"Location": "https://keys.invalid/redirect"},
                stream=KeyResponse(body),
            )

        app = create_remote(core or self.core, config or CONFIG)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.MockTransport(issuer)) as cf,
            httpx.AsyncClient(
                base_url=CONFIG["origin"],
                transport=httpx.ASGITransport(app=app, client=(peer, 1234)),
            ) as client,
        ):
            self.cache = app.state.access_keys
            self.cache.client = cf
            self.stop = app.state.stop
            self.limiter = app.state.work
            yield client

    async def post(self, client, headers=None, *, method="tools/list", **params):
        return await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            headers=[
                ("Accept", "application/json, text/event-stream"),
                *(headers or []),
            ],
        )

    async def test_standby_draft_preserves_original_journal_without_live_adapters(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from uuid import uuid4

        from test_ops_core import fixture

        from uif.ops_drafts import DRAFTS, review

        root = Path(self.enterContext(TemporaryDirectory()))
        journal, _ = fixture(root)
        self.addCleanup(journal.close)
        project = {"repository": "maldous/uif", "id": str(uuid4()), "enrolled": True}
        core = Core(
            root / "state.db", "a" * 40, project, None, None, None, None, standby=True
        )
        before = list(journal.db.iterdump())
        config = CONFIG | {"draft_tools": sorted(DRAFTS)}
        async with self.client(core, config=config) as client:
            headers = [(HEADER, self.assertion())]
            listed = (await self.post(client, headers)).json()["result"]["tools"]
            self.assertEqual(len(listed), 34)
            self.assertEqual({tool["name"] for tool in listed}, TOOLS | set(DRAFTS))

            async def call(name, **args):
                response = await self.post(
                    client, headers, method="tools/call", name=name, arguments=args
                )
                return response.json()["result"]

            status = (await call("get_system_status"))["structuredContent"]
            self.assertEqual(status["state"], "standby")
            self.assertEqual(status["scans"], 7)
            name = "draft_prepare_configuration_change"
            doc = (await call(name, debug_minutes=5))["structuredContent"][
                "review_document"
            ]
            result = review(doc, project, core.revision)
            self.assertEqual(result["arguments"], {"debug_minutes": 5})
            self.assertFalse(
                result["submitted"] or result["executed"] or result["authorized"]
            )
            self.assertTrue((await call(name, debug_minutes=61))["isError"])
            self.assertTrue(
                (
                    await call(
                        "draft_set_delivery_concurrency_limit",
                        project="Other",
                        max_active=1,
                    )
                )["isError"]
            )
            self.assertTrue(
                (
                    await call(
                        "confirm_action", confirmation="synthetic-confirmation-only"
                    )
                )["isError"]
            )
            self.assertEqual(
                (await call("get_system_status"))["structuredContent"]["state"],
                "standby",
            )
        self.assertEqual(list(journal.db.iterdump()), before)

    async def test_morgan_drafts_are_separate_from_commands(self):
        from uuid import uuid4

        from uif.ops_admin import DEFINITIONS
        from uif.ops_drafts import DRAFTS, review

        self.core.project = {
            "repository": "maldous/uif",
            "id": str(uuid4()),
            "enrolled": True,
        }
        self.core.revision = "a" * 40
        self.assertEqual(
            set(DRAFTS),
            {"draft_" + n for n, d in DEFINITIONS.items() if not d.local_only},
        )
        config = CONFIG | {"draft_tools": sorted(DRAFTS)}
        async with self.client(config=config) as client:
            headers = [(HEADER, self.assertion())]
            response = await self.post(client, headers)
            descriptors = {t["name"]: t for t in response.json()["result"]["tools"]}
            self.assertEqual(set(descriptors), TOOLS | set(DRAFTS))
            digest = "b" * 64
            examples = {
                "project": "UIF",
                "segment": f"1-10-{digest}.jsonl.gz",
                "archive_sha256": digest,
                "snapshot_sha256": digest,
                "artifact_sha256": digest,
                "release_revision": "a" * 40,
                "operation": str(uuid4()),
            }
            for name in DRAFTS:
                schema = descriptors[name]["inputSchema"]
                args = {
                    k: examples.get(k, f.get("minimum", f.get("enum", ["sample"])[0]))
                    for k, f in schema["properties"].items()
                    if k in schema["required"]
                }
                response = await self.post(
                    client, headers, method="tools/call", name=name, arguments=args
                )
                result = response.json()["result"]
                self.assertFalse(result.get("isError"), (name, result))
                doc = result["structuredContent"]["review_document"]
                parsed = review(doc, self.core.project, self.core.revision)
                self.assertEqual(parsed["arguments"], args)
                self.assertFalse(
                    any(
                        parsed[k]
                        for k in (
                            "target_verified",
                            "submitted",
                            "authorized",
                            "executed",
                        )
                    )
                )
                with self.assertRaises(ValueError):
                    review(doc, self.core.project, "f" * 40)
                response = await self.post(
                    client,
                    headers,
                    method="tools/call",
                    name=name,
                    arguments={"unknown": 1},
                )
                self.assertTrue(response.json()["result"]["isError"])
            self.assertFalse(self.core.calls)
        async with self.client(
            config=CONFIG | {"draft_tools": ["draft_restart_uif"]}
        ) as client:
            for name in (
                "draft_shutdown_uif",
                "restart_uif",
                "draft_confirm_action",
                "draft_restore_operations_service",
            ):
                response = await self.post(
                    client, headers, method="tools/call", name=name, arguments={}
                )
                self.assertTrue(response.json()["result"]["isError"])
        self.assertFalse(self.core.calls)

    async def test_sdk_read_allowlist_output_projection_and_role(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with self.client() as client:
            client.headers[HEADER] = self.assertion()
            client.headers["Authorization"] = "Bearer oauth:synthetic-edge-token"
            async with (
                streamable_http_client(
                    CONFIG["origin"] + "/mcp", http_client=client
                ) as (receive, send, _),
                ClientSession(receive, send) as session,
            ):
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual({tool.name for tool in tools}, TOOLS)
                for tool in tools:
                    self.assertEqual(
                        tool.annotations.model_dump(by_alias=True, exclude_none=True),
                        {
                            "readOnlyHint": True,
                            "destructiveHint": False,
                            "idempotentHint": True,
                            "openWorldHint": False,
                        },
                        tool.name,
                    )
                results = {}
                for name in TOOLS:
                    arguments = {
                        "get_health_report": {"finding": "a" * 20},
                        "get_project_status": {"project": "fixture"},
                        "get_issue_status": {"issue": "fixture"},
                        "get_operation_timeline": {"operation": "fixture"},
                        "inspect_error": {"outcome": "WorkerError"},
                    }.get(name, {})
                    result = await session.call_tool(name, arguments)
                    self.assertFalse(result.isError, name)
                    self.assertNotIn(PRIVATE, result.model_dump_json())
                    results[name] = result.structuredContent
                self.assertEqual(
                    results["search_logs"]["items"],
                    [
                        {
                            "seq": 1,
                            "stage": "build",
                            "outcome": "WorkerError",
                            "attempt": 1,
                        }
                    ],
                )
                self.assertEqual(
                    results["get_history"]["archives"], [{"first": 1, "last": 2}]
                )
                self.assertEqual(
                    results["list_projects"]["items"][0]["name"], "Example"
                )
                self.assertIs(results["list_projects"]["truncated"], True)
                self.assertEqual(
                    results["get_issue_status"],
                    {"issue": "fixture", "stage": "build", "error": "WorkerError"},
                )
                self.assertEqual(
                    results["get_health_report"]["items"][0]["reference"], "get_history"
                )
                self.assertEqual(
                    results["get_health_report"]["items"][0]["link"], "#health/history"
                )
                self.assertEqual(
                    results["get_health_report"]["baseline"], {"id": "a" * 20}
                )
                self.assertEqual(
                    results["get_health_report"]["comparison"], "insufficient_evidence"
                )
                for name in ("validate_restart_uif", "validate_get_system_status"):
                    self.assertTrue((await session.call_tool(name, {})).isError, name)
                for name in self.core.specs.keys() - TOOLS:
                    self.assertTrue((await session.call_tool(name, {})).isError, name)
                comparison = await session.call_tool(
                    "compare_history_releases",
                    {"baseline_release": "a" * 40, "candidate_release": "b" * 40},
                )
                self.assertTrue(comparison.isError)
                invalid = await session.call_tool("search_logs", {"limit": True})
                self.assertTrue(invalid.isError)
                error = await session.call_tool("search_logs", {"query": PRIVATE})
                self.assertTrue(error.isError)
                self.assertNotIn(PRIVATE, error.model_dump_json())
                error = await session.call_tool(
                    "search_logs", {"query": "fixture HTTP error"}
                )
                self.assertTrue(error.isError)
                self.assertNotIn(PRIVATE, error.model_dump_json())
        self.assertEqual({name for _, name, _ in self.core.calls}, TOOLS)
        for actor, _, _ in self.core.calls:
            self.assertEqual(
                actor,
                {
                    "actor": "morgan",
                    "human": False,
                    "remote": True,
                    "role": "operator",
                    "scopes": sorted(TOOLS),
                },
            )
        self.assertEqual(self.fetches, [CONFIG["issuer"] + "/cdn-cgi/access/certs"])

    async def test_assertion_required_and_invalid_claims_denied(self):
        import jwt

        async with self.client() as client:
            valid = self.assertion()
            for headers in (
                [],
                [("Authorization", "Bearer oauth:fixture")],
                [("Authorization", "Bearer " + valid)],
                [("Cf-Access-Authenticated-User-Email", CONFIG["email"])],
                [("Cookie", "CF_Authorization=" + valid)],
                [(HEADER, "not-an-assertion")],
                [(HEADER, "a" * 8193)],
            ):
                self.assertEqual((await self.post(client, headers)).status_code, 401)
            self.assertEqual(self.fetches, [])
            self.assertEqual(
                (await self.post(client, [(HEADER, valid)])).status_code, 200
            )
            missing_claims = ("exp", "iat", "iss", "aud", "sub", "type", "email")
            wrong_claims = (
                {"iss": "https://other.cloudflareaccess.com"},
                {"aud": ["b" * 64]},
                {"aud": [CONFIG["audience"], "b" * 64]},
                {"email": "different@example.invalid"},
                {"email": CONFIG["email"].upper()},
                {"exp": int(time.time()) - 1},
                {"iat": int(time.time()) + 60},
                {"nbf": int(time.time()) + 60},
                {"exp": str(int(time.time()) + 60)},
                {"type": "org"},
                {"sub": ""},
            )
            for assertion in (
                *(self.assertion(omit=(field,)) for field in missing_claims),
                *(self.assertion(**claims) for claims in wrong_claims),
                self.assertion(signing="rotated"),
                jwt.encode({}, "x" * 32, algorithm="HS256", headers={"kid": "active"}),
            ):
                result = await self.post(client, [(HEADER, assertion)])
                self.assertEqual(result.status_code, 401)
                self.assertNotIn(assertion, result.text)
            self.assertEqual((await self.post(client)).status_code, 401)
        self.assertEqual(self.core.calls, [])
        self.assertEqual(len(self.fetches), 1)

    async def test_unknown_keys_refresh_and_expired_cache_fails_closed(self):
        async with self.client() as client:
            active = self.assertion()
            rotated = self.assertion(signing="rotated", kid="rotated")
            self.assertEqual(
                (await self.post(client, [(HEADER, active)])).status_code, 200
            )
            for _ in range(3):
                self.assertEqual(
                    (await self.post(client, [(HEADER, rotated)])).status_code, 401
                )
            self.keys = [self.jwks["rotated"]]
            self.cache.retry_after = 0
            self.assertEqual(
                (await self.post(client, [(HEADER, rotated)])).status_code, 200
            )
            self.assertEqual(
                (await self.post(client, [(HEADER, active)])).status_code, 401
            )
            self.cache.expires = self.cache.retry_after = 0
            self.jwks_status = 302
            self.assertEqual(
                (await self.post(client, [(HEADER, rotated)])).status_code, 401
            )
            self.jwks_status = 200
            self.cache.retry_after = 0
            self.jwks_body = b" " * (33 * 1024)
            self.assertEqual(
                (await self.post(client, [(HEADER, rotated)])).status_code, 401
            )
        self.assertEqual(self.fetches, [CONFIG["issuer"] + "/cdn-cgi/access/certs"] * 4)

    async def test_only_mcp_route_and_bounded_host_origin_peer_and_body(self):

        async with self.client() as client:
            token = self.assertion()
            headers = [(HEADER, token)]
            for path in (
                "/",
                "/mcp/",
                "/%6dcp",
                "/mcp?unused=1",
                "/api/v1/session",
                "/api/v1/login",
                "/api/v1/events",
                "/assets/app.js",
                "/wallboard",
                "/admin",
                "/openapi.json",
                "/.well-known/oauth-protected-resource",
            ):
                response = await client.post(path, headers=headers)
                self.assertEqual(response.status_code, 404, path)
            self.assertEqual(
                (
                    await self.post(client, [*headers, ("Host", "untrusted.invalid")])
                ).status_code,
                403,
            )
            self.assertEqual(
                (
                    await self.post(client, [*headers, ("Host", HOST), ("Host", HOST)])
                ).status_code,
                400,
            )
            self.assertEqual(
                (
                    await self.post(
                        client, [*headers, ("Origin", "https://untrusted.invalid")]
                    )
                ).status_code,
                403,
            )
            self.assertEqual((await self.post(client, headers * 2)).status_code, 400)
            self.assertEqual(
                (
                    await client.post(
                        "/mcp",
                        content=b"x" * (65 * 1024),
                        headers={HEADER: token, "Content-Type": "application/json"},
                    )
                ).status_code,
                413,
            )

            async def chunks():
                for _ in range(65):
                    yield b"x" * 1024

            self.assertEqual(
                (
                    await client.post(
                        "/mcp",
                        content=chunks(),
                        headers={HEADER: token, "Content-Type": "application/json"},
                    )
                ).status_code,
                413,
            )
            self.assertEqual(self.fetches, [])
            response = await self.post(client, [*headers, ("Origin", CONFIG["origin"])])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual((await client.get("/mcp")).status_code, 401)

        async with self.client(peer="192.0.2.1") as client:
            self.assertEqual(
                (
                    await self.post(
                        client, [*headers, ("X-Forwarded-For", "127.0.0.1")]
                    )
                ).status_code,
                403,
            )

    async def test_stopping_rejects_a_read_already_waiting_for_a_worker(self):
        async with self.client() as client:
            headers = [(HEADER, self.assertion())]
            self.limiter.total_tokens = 1
            async with asyncio.TaskGroup() as requests, self.limiter:
                queued = requests.create_task(
                    self.post(
                        client,
                        headers,
                        method="tools/call",
                        name="get_system_status",
                        arguments={},
                    )
                )
                async with asyncio.timeout(2):
                    while not self.limiter.statistics().tasks_waiting:
                        await asyncio.sleep(0.005)
                self.stop.set()
                self.assertEqual((await self.post(client, headers)).status_code, 503)
            result = queued.result().json()["result"]
        self.assertTrue(result["isError"])
        self.assertIn("shutting down", result["content"][0]["text"])
        self.assertEqual(self.core.calls, [])

    async def test_separate_loopback_server_stops_admitting_and_exits(self):
        import httpx

        from uif.ops_http import serve
        from uif.ops_remote import _AccessKeys, create_remote

        app = create_remote(self.core, CONFIG)
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        stop = threading.Event()
        errors = []

        def run():
            try:
                serve(app, port, stop)
            except BaseException as exc:  # noqa: BLE001 - Keep startup failures visible to the test.
                errors.append(exc)

        thread = threading.Thread(target=run, daemon=True)
        with patch.object(
            _AccessKeys,
            "_fetch",
            return_value={"active": self.signers["active"].public_key()},
        ):
            thread.start()
            try:
                async with httpx.AsyncClient(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=2
                ) as client:
                    headers = [("Host", HOST), (HEADER, self.assertion())]
                    for _ in range(100):
                        try:
                            result = await self.post(client, headers)
                        except httpx.ConnectError:
                            if not thread.is_alive():
                                self.fail(f"Listener stopped during startup: {errors}")
                            await asyncio.sleep(0.02)
                        else:
                            self.assertEqual(result.status_code, 200)
                            break
                    else:
                        self.fail("Remote loopback listener did not start")
                    self.assertIs(app.state.stop, stop)
                    stop.set()
                    try:
                        denied = await self.post(client, headers)
                    except (
                        httpx.ConnectError,
                        httpx.ReadError,
                        httpx.RemoteProtocolError,
                    ):
                        pass  # The listener may already have closed its socket.
                    else:
                        self.assertEqual(denied.status_code, 503)
            finally:
                stop.set()
                await asyncio.to_thread(thread.join, 7)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

    def test_bad_or_overbroad_configuration_fails_closed(self):
        from uif.ops_remote import create_remote

        for change in (
            {"issuer": "http://synthetic-review.cloudflareaccess.com"},
            {"issuer": CONFIG["issuer"] + "/"},
            {"issuer": CONFIG["issuer"] + ".invalid"},
            {"issuer": CONFIG["issuer"] + ":443"},
            {"audience": ""},
            {"email": "*.invalid"},
            {"origin": "http://remote.example.invalid"},
            {"origin": "https://*.example.invalid"},
            {"origin": CONFIG["origin"] + "/mcp"},
            {"origin": CONFIG["origin"] + ":443"},
            {"jwks": "https://keys.invalid"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                create_remote(self.core, CONFIG | change)


if __name__ == "__main__":
    unittest.main()
