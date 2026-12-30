"""Monitor-only Operations capabilities through private ASGI and startup."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import patch

from test_ops_remote import CONFIG as REMOTE_CONFIG
from test_ops_transport import ADMIN_SECRET, APPROVED_ORIGIN, HAS_TRANSPORT

from uif import ops_runtime
from uif.ops_auth import ADMIN_OPERATIONS, Auth
from uif.ops_core import Core

REVISION = "a" * 40
PROJECT = {"id": "fixture", "enrolled": True, "repository": "maldous/uif"}


@skipUnless(HAS_TRANSPORT, "Optional Operations transports unavailable")
class MonitoringOperationsTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stop = Event()

    def test_monitor_signed_in_browser_exposes_reads_only(self):
        import httpx

        auth = Auth(self.root / "operations/auth")
        auth.set_secret("admin", ADMIN_SECRET)
        evidence = {}

        async def browser(app):
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url=APPROVED_ORIGIN
                ) as client,
            ):
                signed_in = await client.post(
                    "/api/v1/login",
                    json={"secret": ADMIN_SECRET},
                    headers={"Origin": APPROVED_ORIGIN},
                )
                evidence["login"] = signed_in.status_code
                headers = {
                    "Origin": APPROVED_ORIGIN,
                    "X-CSRF-Token": signed_in.json()["csrf"],
                }
                evidence["schema"] = (await client.get("/openapi.json")).json()["paths"]
                ordinary = await client.post("/api/v1/get_system_status", json={}, headers=headers)
                evidence["status"] = ordinary.status_code, ordinary.json().get("release")
                for name, payload in (
                    ("ask", {"question": "Where is the overview?", "project": PROJECT["id"]}),
                    ("get_audit_history", {}),
                    ("pause_delivery", {}),
                    ("confirm_action", {"confirmation": "fixture"}),
                    ("get_configuration_summary", {}),
                ):
                    response = await client.post(f"/api/v1/{name}", json=payload, headers=headers)
                    evidence[name] = response.status_code

        def serve(app, port, stop):
            try:
                asyncio.run(browser(app))
            finally:
                stop.set()

        with (
            patch("uif.ops_runtime.observe"),
            patch("uif.ops_http.serve", side_effect=serve),
            patch.object(Core, "status", return_value={"release": REVISION}),
            patch.object(ops_runtime, "_failure") as failure,
        ):
            ops_runtime.run(
                self.root / "operations",
                self.root / "state.db",
                PROJECT,
                REVISION,
                self.root,
                34999,
                [APPROVED_ORIGIN],
                self.stop,
                monitor_only=True,
            )
        failure.assert_not_called()
        self.assertEqual(evidence["login"], 200)
        self.assertEqual(evidence["status"], (200, REVISION))
        self.assertEqual(evidence["get_configuration_summary"], 200)
        self.assertEqual(
            {name: evidence[name] for name in ("ask", "get_audit_history", "pause_delivery", "confirm_action")},
            {"ask": 404, "get_audit_history": 404, "pause_delivery": 404, "confirm_action": 404},
        )
        hidden = (ADMIN_OPERATIONS - {"get_configuration_summary"}) | {"ask"}
        self.assertFalse(evidence["schema"].keys() & {f"/api/v1/{name}" for name in hidden})
        self.assertTrue(hidden <= Core.specs.keys())

    def test_monitor_rejects_malformed_remote_operator_grants(self):
        core = Core(None, REVISION, PROJECT, None, None, None, None)
        remote = self.root / "operations-remote.json"
        for invalid in ({"ask": "bad"}, ["ask", "ask"]):
            with (
                self.subTest(invalid=invalid),
                patch.object(Path, "home", return_value=self.root),
                patch.object(
                    ops_runtime,
                    "remote_options",
                    return_value=(3829, REMOTE_CONFIG | {"operator_tools": invalid}),
                ),
                patch("uif.ops_http.serve") as serve,
                patch.object(ops_runtime, "_failure") as failure,
            ):
                ops_runtime._remote(core, remote, 34999, self.stop, True)
                serve.assert_not_called()
                self.assertEqual(failure.call_args.args[0], "remote_mcp")

    def test_monitor_mode_survives_degraded_bundle_without_http_assets(self):
        config = self.root / "operations.json"
        config.touch(mode=0o600)
        config.write_text(json.dumps({
            "release": REVISION,
            "manifest": "b" * 64,
            "port": 34999,
            "origins": ["http://localhost:34999"],
            "read_only": True,
        }))
        with (
            patch("uif.ops_bundle.verify", side_effect=ValueError("bundle unavailable")),
            patch.object(ops_runtime, "run") as run,
            patch.object(ops_runtime, "_failure") as failure,
        ):
            ops_runtime._launch(config, self.root / "state", REVISION, PROJECT, self.stop, False, True)
        run.assert_called_once()
        self.assertIsNone(run.call_args.args[4])
        self.assertTrue(run.call_args.kwargs.get("monitor_only"))
        self.assertNotIn("remote_path", run.call_args.kwargs)
        self.assertEqual(failure.call_args.args[0], "operations_bundle")
