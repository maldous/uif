"""Monitor-only Operations capabilities through private ASGI and startup."""

import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from test_ops_remote import CONFIG as REMOTE_CONFIG
from test_ops_requests import example
from test_ops_transport import ADMIN_SECRET, APPROVED_ORIGIN, HAS_TRANSPORT

from uif import ops_runtime
from uif.engine import Hold
from uif.ops_controls import Controls
from uif.ops_auth import ADMIN_OPERATIONS, Auth
from uif.ops_core import Core
from uif.ops_history import History
from uif.ops_requests import Inbox, STATUS, TOOLS

REVISION = "a" * 40
PROJECT = {"id": "fixture", "enrolled": True, "repository": "maldous/uif"}


@skipUnless(HAS_TRANSPORT, "Optional Operations transports unavailable")
class FencedQualificationTests(TestCase):
    """Exercise the private host port with synthetic identity and disposable storage."""

    def setUp(self):
        from uif.ops_adapters import ReadGrants

        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stop = Event()
        self.project = PROJECT | {"id": str(uuid4())}
        self.invocation = "c" * 32
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.target = dict(repository=PROJECT["repository"], revision=REVISION, branch="develop",
                           artifact="d" * 64, deployment="foo-" + sha256(self.invocation.encode()).hexdigest())
        self.future = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
        self.ids = {name: str(uuid4()) for name in TOOLS}
        self.grant = dict(deployment=self.target["deployment"], expires=self.future, requests=self.ids)
        self.options = REMOTE_CONFIG | dict(release=REVISION, port=3829, qualification={},
                                           request_tools=sorted(TOOLS), operator_tools=["ask"])
        self.path = self.root / "operations-remote.json"
        self.write(self.path.name, self.options)
        self.write("mcp-connector.json", {})
        self.write("operations-destination.json", dict(target=self.target, observed_at=datetime.now(UTC).isoformat()))
        self.write("sources.json", dict(release=REVISION, expires=self.future, acceptance=dict(target=self.target)))
        self.controls = Controls(self.root / "receipts")
        self.owner = Inbox(self.controls)
        self.core = Core(None, REVISION, self.project, History(self.root / "history"), None,
                         ReadGrants(self.root, REVISION, self.project), None)

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value, separators=(",", ":")))
        path.chmod(0o600)
        return path

    def port(self):
        from uif.ops_connector import backend

        def connect(core, options, directory, *, qualification):
            self.assertNotIn("qualification", options)
            self.assertEqual(options["operator_tools"], [])
            self.assertIsNone(core.controls)
            host = backend(core, options, qualification=qualification)
            return host.requests(REMOTE_CONFIG, options["request_tools"])

        with (patch("uif.ops_connector.create", side_effect=connect),
              patch("uif.ops_http.serve") as serve, patch.object(ops_runtime, "_failure") as failure):
            self.assertNotIn("INVOCATION_ID", os.environ)
            ops_runtime._remote(self.core, self.path, 3828, self.stop, True, target=self.target)
        failure.assert_not_called()
        return serve.call_args.args[0]

    def test_named_inert_pairs_are_the_only_records_and_never_enter_the_work_queue(self):
        restricted = self.port()
        self.write(self.path.name, self.options | {"qualification": self.grant})
        schemas = {t.name: t.inputSchema for t in restricted.tools()}
        self.assertEqual(schemas.keys(), TOOLS.keys() | {STATUS})
        self.assertEqual(len(TOOLS), 29)
        references = set()
        for name, definition in TOOLS.items():
            schema = schemas[name]
            self.assertIn("qualification_only", schema["required"])
            self.assertIs(schema["properties"]["qualification_only"]["const"], True)
            args = example(schema) | {"request_id": self.ids[name], "qualification_only": True}
            result = restricted.call(name, args)
            ref = result["reference"]
            self.assertEqual(result, dict(reference=ref, state="qualification", release=REVISION,
                                          capability=definition.capability.value, source="manual_owner_review",
                                          execution_authority=False))
            self.assertEqual(result, restricted.call(STATUS, {"reference": ref}))
            self.assertEqual(result, restricted.call(name, args))
            references.add(ref)
        self.assertEqual(len(references), 29)
        self.assertIsNone(self.core.controls)
        self.assertFalse(self.owner.inspect())
        with self.controls._db() as db:
            self.assertEqual(db.execute("select count(*) from owner_requests").fetchone()[0], 29)
            for table in ("owner_reports", "controls", "control_events"):
                self.assertEqual(db.execute(f"select count(*) from {table}").fetchone()[0], 0)

    def test_malformed_expired_changed_or_withdrawn_grants_cannot_create_or_expose_requests(self):
        restricted = self.port()
        name = "request_restart_uif"
        args = dict(request_id=self.ids[name], qualification_only=True)
        full = self.options | {"qualification": self.grant}
        with self.assertRaises(Hold):
            restricted.call(name, args)
        self.write(self.path.name, full)
        for invalid in (dict(request_id=self.ids[name]), args | {"qualification_only": False},
                        args | {"qualification_only": 1}, args | {"request_id": str(uuid4())}):
            with self.assertRaises((ValueError, Hold)):
                restricted.call(name, invalid)
        for altered in (
            full | {"email": "different@example.invalid"},
            full | {"qualification": self.grant | {"deployment": "foo-" + "e" * 64}},
            full | {"qualification": self.grant | {"expires": "2000-01-01T00:00:00Z"}},
            full | {"qualification": self.grant | {"requests": dict.fromkeys(self.ids, self.ids[name])}},
        ):
            self.write(self.path.name, altered)
            with self.assertRaises(Hold):
                restricted.call(name, args)
        self.write(self.path.name, full)
        window = self.write("operations-window.json", {})
        with self.assertRaises(Hold):
            restricted.call(name, args)
        window.unlink()
        with self.controls._db() as db:
            self.assertEqual(db.execute("select count(*) from owner_requests").fetchone()[0], 0)
        result = restricted.call(name, args)
        self.write(self.path.name, self.options)
        with self.assertRaises(Hold):
            restricted.call(STATUS, {"reference": result["reference"]})
        self.write(self.path.name, full)
        self.write("operations-destination.json", dict(target=self.target, observed_at="2000-01-01T00:00:00Z"))
        with self.assertRaises(Hold):
            restricted.call(name, args)

    def test_revocation_before_commit_rolls_back_the_disposable_record(self):
        restricted = self.port()
        self.write(self.path.name, self.options | {"qualification": self.grant})
        name = "request_restart_uif"
        with patch.object(self.core.sources, "_target", side_effect=(self.target, None)):
            with self.assertRaises(Hold):
                restricted.call(name, dict(request_id=self.ids[name], qualification_only=True))
        with self.controls._db() as db:
            self.assertEqual(db.execute("select count(*) from owner_requests").fetchone()[0], 0)

    def test_matching_local_files_cannot_redefine_the_running_target(self):
        restricted = self.port()
        name = "request_restart_uif"
        args = dict(request_id=self.ids[name], qualification_only=True)
        self.write(self.path.name, self.options | {"qualification": self.grant})
        for key, other in (("branch", "main"), ("artifact", "e" * 64)):
            for altered in (self.target | {key: other},
                            {k: v for k, v in self.target.items() if k != key}):
                self.write("sources.json", dict(release=REVISION, expires=self.future,
                                                acceptance=dict(target=altered)))
                self.write("operations-destination.json",
                           dict(target=altered, observed_at=datetime.now(UTC).isoformat()))
                with self.assertRaises(Hold):
                    restricted.call(name, args)
        with self.controls._db() as db:
            self.assertEqual(db.execute("select count(*) from owner_requests").fetchone()[0], 0)

    def test_clean_service_environment_threads_manager_target_to_pinned_listener(self):
        from uif.ops_connector import backend

        listener, ready = ops_runtime.Listener(), Event()
        config = self.write("operations.json", dict(release=REVISION, manifest="f" * 64,
                              port=3828, origins=["http://localhost:3828"], read_only=True))
        binding = dict(project_id=self.project["id"], project_name="Fixture")
        (self.root / "uif-operations").mkdir(mode=0o700)
        Inbox(Controls(self.root / "uif-operations" / "receipts"))
        seen = []

        def capture(core, options, directory, *, qualification):
            host = backend(core, options, qualification=qualification)
            seen.append((host, host.requests(REMOTE_CONFIG, options["request_tools"])))
            return seen[-1]

        def serve(app, port, stop):
            if port == 3829:
                ready.set()

        with (patch.object(Path, "home", return_value=self.root),
              patch.object(sys, "path", sys.path.copy()),
              patch.object(sys, "dont_write_bytecode", True),
              patch("uif.ops_bundle.verify", return_value=(self.root, self.root)),
              patch("uif.ops_connector.create", side_effect=capture), patch("uif.ops_runtime.observe"),
              patch("uif.ops_http.create_app"), patch("uif.ops_http.serve", side_effect=serve),
              patch.object(ops_runtime, "_failure") as failure):
            try:
                self.assertNotIn("INVOCATION_ID", os.environ)
                listener.start(config, self.root / "state", REVISION, binding, self.project["repository"],
                               monitor_only=True, target=self.target)
                self.assertTrue(ready.wait(5), failure.call_args)
                (host, restricted), = seen
                self.assertIn("get_system_status", host.specs)
                self.assertNotIn("ask", host.specs)
                self.write(self.path.name, self.options | {"qualification": self.grant})
                name = "request_restart_uif"
                result = restricted.call(name, dict(request_id=self.ids[name], qualification_only=True))
                self.assertEqual(result["state"], "qualification")
                self.assertFalse(result["execution_authority"])
            finally:
                listener.close()
            failure.assert_not_called()

    def test_requires_pinned_fenced_profile_and_current_grant(self):
        with (patch("uif.ops_connector.create") as create, patch("uif.ops_http.serve") as serve,
              patch.object(ops_runtime, "_failure") as failure):
            ops_runtime._remote(self.core, self.path, 3828, self.stop, False, target=self.target)
            ops_runtime._remote(self.core, self.path, 3828, self.stop, True)
            self.write(self.path.name, self.options | {"request_tools": []})
            ops_runtime._remote(self.core, self.path, 3828, self.stop, True, target=self.target)
            self.write(self.path.name, self.options)
            (self.root / "mcp-connector.json").unlink()
            ops_runtime._remote(self.core, self.path, 3828, self.stop, True, target=self.target)
        self.assertEqual(failure.call_count, 4)
        create.assert_not_called()
        serve.assert_not_called()


@skipUnless(HAS_TRANSPORT, "Optional Operations transports unavailable")
class MonitoringOperationsTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stop = Event()

    def test_monitor_signed_in_browser_exposes_reads_only(self):
        import httpx

        (self.root / "operations").mkdir(mode=0o700)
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
