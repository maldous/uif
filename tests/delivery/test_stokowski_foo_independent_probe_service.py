from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest, wire
from uif.service_identity_readback import IdentityReadbackExpectation
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_independent_probe_service import (
    ProbeServiceCallbacks, bind_foo_probe_service, run_foo_probe_owner_entry,
)

MODULE = "uif.stokowski_foo_independent_probe_service."


class ProbeOwnerServiceTests(unittest.TestCase):
    def setUp(self):
        self.profile = {"schema": "uif.foo-independent-probe-site/1",
            "callback_enrollment_sha256": "1"*64, "probe_enrollment_sha256": "2"*64,
            "publisher_enrollment_sha256": "3"*64, "install_enrollment_sha256": "4"*64,
            "owner_unit": "probe.service", "peer_unit": "verifier.service",
            "peer_uid": 101, "peer_gid": 102, "socket": "/fixture/socket",
            "destination": {"repository": "fixture/repo", "unit": "native.service",
                "selection_path": "/fixture/selection", "receipt_root": "/fixture/deployed",
                "entry_path": "/fixture/entry"},
            "input_root": "/fixture/input", "journal_root": "/fixture/journal",
            "receipt_root": "/fixture/receipts", "health_root": "/fixture/health",
            "install_root": "/fixture/install", "listeners": [["/fixture/control", 103]]}
        identity = AuthorityIdentity("fixture", "5"*64, "6"*64, "native-fixture")
        self.callbacks = ProbeServiceCallbacks("1"*64, IdentityReadbackExpectation(
            "native", identity, 1, "7"*64, True), *(Mock() for _ in range(6)))
        self.reader = self.enterContext(patch(MODULE+"protected_record", return_value=self.profile))
        self.owner = Mock(return_value=ControlProcessIdentity(100, "a"*32))
        self.peer = Mock(return_value=ControlProcessIdentity(101, "b"*32))
        self.enterContext(patch(MODULE+"bind_control_systemd_identity",
            side_effect={"probe.service": self.owner, "verifier.service": self.peer}.__getitem__))
        self.enterContext(patch(MODULE+"os.getresuid", return_value=(0,0,0)))
        self.enterContext(patch(MODULE+"os.getpid", return_value=100))

    def args(self):
        return {"profile_path": Path("/fixture/profile.json"), "profile_sha256": digest(self.profile),
                "callbacks": self.callbacks}

    def test_check_mode_is_no_bind_no_reads_beyond_profile(self):
        with patch(MODULE+"socket.socket", side_effect=AssertionError), \
             patch(MODULE+"_protected_directory", side_effect=AssertionError), \
             patch(MODULE+"bind_foo_protected_probe_owner", side_effect=AssertionError):
            self.assertIsNone(run_foo_probe_owner_entry(**self.args(), check_only=True))
        self.reader.assert_called_once()
        self.owner.assert_not_called()
        self.peer.assert_not_called()
        self.callbacks.observe_effect_trace.assert_not_called()

    def test_bad_callback_enrollment_or_missing_callback_refused_in_check_mode(self):
        for invalid in (replace(self.callbacks, enrollment_sha256="8"*64),
                        replace(self.callbacks, observe_effect_trace=None)):
            with self.assertRaisesRegex(Hold, "service_callbacks"):
                bind_foo_probe_service(**(self.args() | {"callbacks": invalid}), check_only=True)

    def test_wrong_process_refuses_before_creating_owner_binding(self):
        self.owner.return_value = self.peer.return_value
        with patch(MODULE+"bind_foo_protected_probe_owner", side_effect=AssertionError):
            with self.assertRaisesRegex(Hold, "current_owner"):
                bind_foo_probe_service(**self.args())

    def test_lookup_rejects_wrong_peer_and_never_publishes(self):
        with patch(MODULE+"bind_foo_protected_probe_owner") as publish, \
             patch(MODULE+"_peer_equals", side_effect=Hold("wrong_peer")) as peer, \
             patch(MODULE+"bind_protected_probe_original_reader") as input_reader:
            service = bind_foo_probe_service(**self.args())
            with self.assertRaisesRegex(Hold, "wrong_peer"):
                service.lookup(object(), wire({"schema":"uif.foo-independent-probe-lookup/1",
                    "operation":"0"*32, "continuation_sha256":"9"*64}))
            self.assertEqual(peer.call_args.args[1:], (101, 101))
            input_reader.return_value.assert_not_called()
            publish.return_value.assert_not_called()

    def test_matching_retained_lookup_reads_without_probing_and_requires_health(self):
        from contextlib import contextmanager
        from uif.handoff_store import decode
        from uif.stokowski_normal_terminal_completion import continuation_fingerprint
        from test_stokowski_foo_independent_probe import IndependentProbe

        fixture = IndependentProbe()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        fixture.args["probe_enrollment_sha256"] = self.profile["probe_enrollment_sha256"]
        from uif.stokowski_foo_independent_probe import bind_foo_no_effect_probe_original
        prepared = bind_foo_no_effect_probe_original(**fixture.args)(fixture.proof, fixture.operation)
        locator = {"operation": fixture.operation, "continuation_sha256": continuation_fingerprint(fixture.proof)}
        probe, health = decode(prepared.raw), decode(prepared.health_original)
        health_leaf = "health-" + probe["probe"]["receipt_sha256"] + ".json"
        journal_leaf = "pending-" + fixture.operation + ".json"
        pending = wire({"schema": "uif.foo-independent-probe-pending/1", "locator": locator,
            "leaf": prepared.leaf, "probe_original": probe, "health_original": health})
        files = {("journal", journal_leaf): pending, ("receipts", prepared.leaf): prepared.raw,
                 ("health", health_leaf): prepared.health_original}

        @contextmanager
        def open_directory(path, uid):
            self.assertEqual(uid, 0)
            yield path.name

        with patch(MODULE+"bind_foo_protected_probe_owner") as publish, patch(MODULE+"_peer_equals"), \
             patch(MODULE+"bind_protected_probe_original_reader") as source, \
             patch(MODULE+"_protected_directory", side_effect=open_directory), \
             patch(MODULE+"_read_record_at", side_effect=lambda root, name, _: files.get((root, name))):
            source.return_value.return_value = fixture.proof
            service = bind_foo_probe_service(**self.args())
            msg = {"schema": "uif.foo-independent-probe-lookup/1", **locator}
            looked_up = decode(service.lookup(object(), wire(msg)))
            self.assertEqual(looked_up, {"schema": msg["schema"], "request_sha256": digest(msg),
                "owner_invocation": self.owner.return_value.invocation, "probe_sha256": digest(probe)})
            del files["health", health_leaf]
            with self.assertRaisesRegex(Hold, "health_missing"):
                service.lookup(object(), wire(msg))
            publish.return_value.assert_not_called()
            self.callbacks.observe_effect_trace.assert_not_called()
