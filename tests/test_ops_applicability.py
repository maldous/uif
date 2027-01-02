"""Private source grants, exact journal evidence and process-bound read observation."""

import io
import json
import sqlite3
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

from test_ops_remote import CONFIG, HAS_REMOTE

from uif import ops_applicability as claims
from uif.engine import Journal
from uif.ops_adapters import ReadGrants
from uif.ops_bundle import manifest_bytes
from uif.ops_connector import dependency_digest
from uif.ops_continuity import receipt_sha256
from uif.ops_core import Core
from uif.ops_runtime import _remote, options, remote_options

CANCEL = claims.CANCELLATION
ORDINARY = claims.ORDINARY
INERT = "morgan-29-inert-correspondence"


class ApplicabilityTests(TestCase):
    def write(self, name, value):
        path = self.root / name
        path.write_bytes(
            value if isinstance(value, bytes) else json.dumps(value).encode()
        )
        path.chmod(0o600)
        return path

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.now = datetime.now(UTC)
        self.project = {
            "repository": "example/uif",
            "id": str(uuid4()),
            "enrolled": True,
        }
        self.revision = "a" * 40
        self.target = {
            "repository": self.project["repository"],
            "branch": "develop",
            "revision": self.revision,
            "artifact": "b" * 64,
            "deployment": "instance.1",
        }
        self.authority = {
            "required": [CANCEL, ORDINARY, INERT, "D27", "go-live"],
            "link_hosts": [],
            "target": self.target,
        }
        self.config = {
            "release": self.revision,
            "expires": self.stamp(3600),
            "acceptance": self.authority,
        }
        self.witness = {"observed_at": self.stamp(), "target": self.target}
        self.write("operations-destination.json", self.witness)
        self.write("sources.json", self.config)
        self.journal = Journal(self.root, {}, bootstrap=True)
        self.addCleanup(self.journal.close)
        self.journal.activate(
            {"server_time": self.stamp(), "cursor": self.stamp(), "existing_ids": []}
        )
        self.op = {
            "id": str(uuid4()),
            "op": str(uuid4()),
            "owner": self.journal.generation,
            "stage": "canceled",
            "attempt": 0,
            "effects": {},
            "origin_project": self.project["id"],
        }
        self.subject = {"issue": self.op["id"], "operation": self.op["op"], "seq": 1}
        with self.journal.db as db:
            db.execute("update activation set last_sync=?, scans=1", (self.stamp(),))
            db.execute(
                "insert into operations values (?,?,?)",
                (self.op["id"], "canceled", json.dumps(self.op)),
            )
        self.journal.event(self.op, stage="canceled", outcome="confirmed")
        self.receipts = [
            dict(
                self.target,
                criterion=name,
                id=f"receipt.{name}",
                verdict="passed",
                observed_at=self.stamp(-600),
            )
            for name in self.authority["required"][:-1]
        ]
        self.write("operations-acceptance.json", self.receipts)
        self.install_fixture()
        self.start()

    def stamp(self, seconds=0):
        return (self.now + timedelta(seconds=seconds)).isoformat()

    def install_fixture(self):
        bundle = self.root / ".local/lib/uif-operations" / self.revision
        bundle.mkdir(mode=0o700, parents=True)
        files = {}
        for name in ("assets/index.html", "site-packages/fixture.py"):
            (bundle / name).parent.mkdir(mode=0o700)
            self.write(bundle / name, b"fixture")
            files[name] = {"size": 7, "sha256": sha256(b"fixture").hexdigest()}
        manifest = manifest_bytes(self.revision, files)
        self.write(bundle / "manifest.json", manifest)
        self.local_path = self.write(
            "operations.json",
            {
                "release": self.revision,
                "manifest": sha256(manifest).hexdigest(),
                "port": 3828,
                "origins": ["http://localhost:3828"],
                "read_only": True,
            },
        )
        self.remote = CONFIG | {
            "release": self.revision,
            "port": 3829,
            "operator_tools": ["get_acceptance"],
        }
        self.remote_path = self.write("operations-remote.json", self.remote)
        code = b"API_VERSION = 1\ndef create_remote(host, config): return host\n"
        self.pin = {
            "api": 1,
            "revision": "e" * 40,
            "sha256": sha256(code).hexdigest(),
            "dependencies": dependency_digest(files),
        }
        self.write("mcp-connector.json", self.pin)
        connector = self.root / ".local/lib/uif-mcp"
        connector.mkdir(mode=0o700)
        directory = connector / self.pin["sha256"]
        directory.mkdir(mode=0o700)
        self.connector = self.write(directory / "connector.py", code)

    def start(self):
        self.stop = Event()
        self.grants = ReadGrants(self.root, self.revision, self.project)
        self.grants.loaded_local = options(self.local_path, self.revision)
        self.core = Core(
            self.root / "state.db",
            self.revision,
            self.project,
            None,
            None,
            self.grants,
            None,
        )
        claims.bind(self.core, self.target.copy(), self.stop)

    def review(self):
        policy = {}
        loaded = (
            self.grants.loaded_local,
            *remote_options(self.remote_path, self.revision, 3828),
            self.pin,
        )
        for row in self.receipts:
            name = row["criterion"]
            subject = self.subject if name == CANCEL else None
            facts = claims.inputs(
                name, self.core, subject, loaded, self.pin["dependencies"]
            )
            decision = {
                "receipt_sha256": receipt_sha256(row),
                "fingerprint": receipt_sha256(facts),
                "owner": "fixture.owner",
                "reference": f"review.{name}",
                "reviewed_at": self.stamp(-300),
                "expires_at": self.stamp(1800),
            }
            policy[name] = {"decision": decision}
            if subject:
                policy[name]["subject"] = subject
        self.authority["continuity"] = policy
        self.write("sources.json", self.config)

    def states(self, host=None):
        read = host.read if host else self.grants.call
        result = read("get_acceptance", {})
        self.assertFalse(result["accepted"])
        return {item["criterion"]: item["state"] for item in result["items"]}

    def test_rollover_requires_private_exact_previously_pinned_original(self):
        self.review()
        original = claims.cancellation(self.core, self.subject)
        db = self.journal.db
        with db:
            db.execute("delete from events")
            db.executemany("insert into events values(?,?,null,'{}')",
                           ((i, self.stamp()) for i in range(2, 10002)))
        self.assertEqual(self.states()[CANCEL], "invalidated")
        name = "operations-cancellation.json"
        path = self.write(name, original)
        self.assertEqual(self.states()[CANCEL], "passed")
        with self.assertRaises(RuntimeError):
            claims.cancellation(self.core, self.subject)
        path.chmod(0o644)
        self.assertEqual(self.states()[CANCEL], "invalidated")
        for bad in ([self.subject, original[1], original[2] + " "],
                    [dict(self.subject, seq=2), *original[1:]], b"not-json"):
            self.write(name, bad)
            self.assertEqual(self.states()[CANCEL], "invalidated")
        self.write(name, original)
        with db:
            db.execute("insert into events values(1,?,null,'{}')", (self.stamp(),))
        self.assertEqual(self.states()[CANCEL], "invalidated")
        with db:
            db.execute("delete from events where seq=1")
            db.execute("insert into builds values(?,1,'fixture','{}')", (self.op["op"],))
        self.assertEqual(self.states()[CANCEL], "invalidated")
        with db:
            db.execute("delete from builds")
            db.execute("delete from events where seq=2")
        self.assertEqual(self.states()[CANCEL], "invalidated")
        self.assertEqual(self.states()["D27"], "passed")

    def test_coordinated_readback_uses_loaded_ports_connector_and_current_grant(self):
        from uif.engine import Hold

        local = self.grants.loaded_local
        self.grants.listener = (local, *remote_options(self.remote_path, self.revision, 3828), self.pin)

        def check():
            return claims.verify_running(self.root, self.target, local["manifest"])

        self.assertEqual(check(), (3828, 3829))
        self.write("operations-remote.json", self.remote | {"port": 3828})
        with self.assertRaises(Hold):
            check()
        self.write("operations-remote.json", self.remote)
        self.write("sources.json", self.config | {"expires": self.stamp(-1)})
        with self.assertRaises(Hold):
            check()
        self.write("sources.json", self.config)
        self.connector.write_bytes(b"changed")
        with self.assertRaises(Hold):
            check()

    def test_legacy_direct_receipts_do_not_require_any_continuity_inputs(self):
        self.connector.unlink()
        with patch.object(claims, "inputs", side_effect=AssertionError):
            self.assertEqual(self.states()[ORDINARY], "passed")
            self.target["deployment"] = "instance.2"
            self.write("sources.json", self.config)
            self.write("operations-destination.json", self.witness)
            self.assertEqual(self.states()[ORDINARY], "invalidated")

    def test_live_target_requires_fresh_matching_witness_and_bound_startup(self):
        self.review()
        self.assertEqual(self.states()[CANCEL], "passed")
        for change in (
            {"observed_at": self.stamp(-120)},
            {"observed_at": self.stamp(120)},
            {"target": dict(self.target, artifact="f" * 64)},
        ):
            with self.subTest(change=change):
                self.write("operations-destination.json", self.witness | change)
                self.assertEqual(self.states(), {})
        self.write("operations-destination.json", self.witness)
        self.assertEqual(self.states()["D27"], "passed")
        self.target["deployment"] = "instance.2"
        self.write("operations-destination.json", self.witness)
        self.write("sources.json", self.config)
        self.assertEqual(self.states()["D27"], "invalidated")
        self.start()
        self.assertEqual(self.states()["D27"], "passed")
        self.stop.set()
        self.assertEqual(self.states()["D27"], "invalidated")

    def test_removed_or_expired_grant_cannot_preserve_prior_authority(self):
        self.review()
        self.assertEqual(self.states()[INERT], "passed")
        del self.authority["continuity"][INERT]
        self.write("sources.json", self.config)
        states = self.states()
        self.assertEqual(states[INERT], "invalidated")
        self.assertEqual(states[CANCEL], "passed")
        self.write("sources.json", self.config | {"expires": self.stamp(-10)})
        with self.assertRaisesRegex(
            RuntimeError, "Observation grant or source unavailable"
        ):
            self.states()
        (self.root / "sources.json").unlink()
        self.assertEqual(self.states(), {})

    def test_cancellation_requires_original_journal_and_zero_effects(self):
        self.review()
        self.assertEqual(self.states()[CANCEL], "passed")
        for change in (
            {"op": str(uuid4())},
            {"owner": str(uuid4())},
            {"attempt": 1},
            {"attempt": False},
            {"effects": {"push": {"intent": "unknown"}}},
        ):
            with self.subTest(change=change):
                self.journal.save(self.op | change)
                states = self.states()
                self.assertEqual(states[CANCEL], "invalidated")
                self.assertEqual(states["D27"], "passed")
        self.journal.save(
            {key: value for key, value in self.op.items() if key != "owner"}
        )
        self.assertEqual(self.states()[CANCEL], "passed")
        with self.journal.db as db:
            db.execute("update activation set generation=?", (str(uuid4()),))
        self.assertEqual(self.states()[CANCEL], "invalidated")

    def test_another_operation_event_or_build_invalidates_cancellation(self):
        self.review()
        with self.journal.db as db:
            db.execute(
                "insert into builds values(?,1,'fixture','{}')", (self.op["op"],)
            )
        self.assertEqual(self.states()[CANCEL], "invalidated")
        with self.journal.db as db:
            db.execute("delete from builds")
        self.assertEqual(self.states()[CANCEL], "passed")
        self.journal.event(self.op, stage="canceled", outcome="confirmed")
        self.assertEqual(self.states()[CANCEL], "invalidated")

    def test_signed_status_overlap_keeps_only_uninterrupted_matching_evidence(self):
        self.review()
        port, config = remote_options(self.remote_path, self.revision, 3828)
        self.grants.listener = port
        host = Mock()
        current = {"state": "current", "release": self.revision}
        read = host.read
        read.return_value = current
        claims.observe_listener(self.grants, host, config, self.pin)

        def signed():
            host.read("get_system_status", {})

        def during(action):
            observe = claims.observe

            def overlap(*args):
                result = observe(*args)
                action()
                return result

            with patch.object(claims, "observe", overlap):
                states = self.states()
            for name in (CANCEL, INERT, "D27"):
                self.assertEqual(states[name], "passed")
            self.assertEqual(states["go-live"], "missing")
            return states[ORDINARY]

        signed()
        self.assertEqual(during(signed), "passed")
        for bad in ({"state": "stale"}, dict(current, release="f" * 40)):
            read.return_value = bad
            self.assertEqual(during(signed), "invalidated")
            read.return_value = current
            signed()

        def deny_then_restore():
            read.side_effect = [PermissionError(), current]
            with self.assertRaises(PermissionError):
                signed()
            signed()

        self.assertEqual(during(deny_then_restore), "invalidated")
        self.assertEqual(self.states()[ORDINARY], "passed")

        def disconnect():
            self.grants.listener = None

        self.assertEqual(during(disconnect), "invalidated")
        with self.assertRaises(PermissionError):
            signed()
        self.assertEqual(self.states()[ORDINARY], "invalidated")

    def listen(self, inspect):
        # Exercise the pinned connector and scoped host port. Never open a socket.
        with (
            patch(
                "uif.ops_http.serve", side_effect=lambda host, *_: inspect(host)
            ) as serve,
            patch(
                "uif.ops_runtime._failure",
                side_effect=lambda stage, exc: self.fail((stage, exc)),
            ),
        ):
            _remote(
                self.core, self.remote_path, 3828, self.stop, target=self.target.copy()
            )
        serve.assert_called_once()
        self.assertEqual(self.states()[ORDINARY], "invalidated")

    @skipUnless(HAS_REMOTE, "Optional Operations transports unavailable")
    def test_new_listener_needs_its_own_successful_observation_and_current_grants(self):
        self.review()
        self.assertEqual(self.core.status()["state"], "current")
        self.assertEqual(self.states()[ORDINARY], "invalidated")

        def check(host):
            self.assertEqual(self.states(host)[ORDINARY], "invalidated")
            self.assertEqual(host.read("get_system_status", {})["state"], "current")
            self.assertEqual(self.states(host)[ORDINARY], "passed")
            self.write("operations-remote.json", self.remote | {"port": 3830})
            self.assertEqual(self.states(host)[ORDINARY], "invalidated")
            self.write("operations-remote.json", self.remote)
            self.assertEqual(self.states(host)[ORDINARY], "invalidated")
            host.read("get_system_status", {})
            self.assertEqual(self.states(host)[ORDINARY], "passed")
            self.assertEqual(self.states(host)[INERT], "passed")
            self.write("operations-window.json", {})
            self.assertEqual(self.states(host)[ORDINARY], "invalidated")
            (self.root / "operations-window.json").unlink()

        self.listen(check)
        self.target["deployment"] = "instance.2"
        self.write("sources.json", self.config)
        self.write("operations-destination.json", self.witness)
        self.start()
        self.listen(check)

    @skipUnless(HAS_REMOTE, "Optional Operations transports unavailable")
    def test_failed_port_read_and_connector_change_remove_only_affected_credit(self):
        self.review()

        def check(host):
            host.read("get_system_status", {})
            self.assertEqual(self.states()[ORDINARY], "passed")
            with self.assertRaises(ValueError):
                host.read("get_system_status", {"invalid": True})
            self.assertEqual(self.states()[ORDINARY], "invalidated")
            host.read("get_system_status", {})
            self.assertEqual(self.states()[ORDINARY], "passed")
            self.connector.write_bytes(b"changed")
            states = self.states()
            self.assertEqual(states[ORDINARY], "invalidated")
            self.assertEqual(states[INERT], "invalidated")
            self.assertEqual(states[CANCEL], "passed")
            self.assertEqual(states["D27"], "passed")

        self.listen(check)

    def test_unrelated_release_keeps_originals_and_recovers_after_interruption(self):
        self.review()
        original = (self.root / "operations-acceptance.json").read_bytes()
        self.revision = "c" * 40
        self.target.update(
            revision=self.revision, artifact="d" * 64, deployment="instance.3"
        )
        self.config["release"] = self.revision
        self.write("sources.json", self.config)
        self.write("operations-destination.json", self.witness)
        # Publish a second fixture manifest without replacing the pinned connector.
        bundle = self.root / ".local/lib/uif-operations" / self.revision
        bundle.mkdir(mode=0o700)
        files = {
            "assets/index.html": {"size": 7, "sha256": sha256(b"changed").hexdigest()},
            "site-packages/fixture.py": {
                "size": 7,
                "sha256": sha256(b"fixture").hexdigest(),
            },
        }
        manifest = manifest_bytes(self.revision, files)
        self.write(bundle / "manifest.json", manifest)
        local = self.grants.loaded_local | {
            "release": self.revision,
            "manifest": sha256(manifest).hexdigest(),
        }
        self.write("operations.json", local)
        self.remote["release"] = self.revision
        self.write("operations-remote.json", self.remote)
        self.start()
        with patch.object(self.core, "_read", side_effect=sqlite3.OperationalError):
            states = self.states()
            self.assertEqual(states[CANCEL], "invalidated")
            self.assertEqual(states["D27"], "passed")
        for name in (CANCEL, "D27", INERT):
            self.assertEqual(self.states()[name], "passed")
        self.assertEqual(self.states()[ORDINARY], "invalidated")
        self.assertEqual(self.states()["go-live"], "missing")
        self.assertEqual(
            (self.root / "operations-acceptance.json").read_bytes(), original
        )
        if HAS_REMOTE:

            def fresh(host):
                host.read("get_system_status", {})
                self.assertEqual(self.states(host)[ORDINARY], "passed")
                self.config["github"] = {"public_uif": True}
                self.write("sources.json", self.config)
                self.assertEqual(self.states(host)[ORDINARY], "invalidated")
                self.assertEqual(self.states(host)[CANCEL], "passed")

            self.listen(fresh)
