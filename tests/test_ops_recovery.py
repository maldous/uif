import json
import sqlite3
import subprocess
import unittest
from contextlib import contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from uif.ops_controls import EffectReceipt, Intent
from uif.ops_recovery import (
    DeliveryState,
    DiagnosticWindow,
    Lifecycle,
    LifecycleProof,
    OperationKey,
    OperationRecovery,
    Recovery,
    RecoveryHost,
    RecoveryState,
    StartRequest,
)


class Host:
    def __init__(self):
        self.state = RecoveryState(
            "synthetic",
            1000,
            "boot",
            "release",
            "manifest",
            "generation",
            "configuration",
            12,
            "inactive",
            "dead",
            uuid4().hex,
            0,
        )
        self.alone = True
        self.locked = False
        self.starts = 0
        self.timeout = False
        self.before_start = lambda: None
        self.linked = None
        self.request = StartRequest("bus", "manager", "/unit", "/job/123")

    def observe(self):
        return self.state

    @contextmanager
    def original_owner_exited(self):
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def exclusive(self):
        return self.alone

    def start(self, before_submit):
        self.before_start()
        before_submit()
        if self.locked:
            raise AssertionError("Coordinator ownership lock held across the start")
        self.starts += 1
        if self.timeout:
            raise subprocess.TimeoutExpired("busctl", 15)
        return self.request

    def invocation_for(self, request):
        if request == self.request:
            return self.linked
        return None

    def successor(self, predecessor, observed):
        return (
            observed.active == "active"
            and observed.generation == predecessor.generation
        )


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.directory = Path(self.workspace.name)
        self.host = Host()
        self.recovery = Recovery(self.host, self.directory)

    def test_requires_stopped_original_and_exclusive_custody(self):
        proof = self.host.state
        self.host.state = replace(proof, revision="another-release")
        with self.assertRaises(RuntimeError):
            self.recovery.recover("original", "owner-authorization", proof)
        self.host.state = proof
        self.host.alone = False
        with self.assertRaises(RuntimeError):
            self.recovery.recover("original", "owner-authorization", proof)
        self.assertEqual(self.host.starts, 0)

    def test_uncertain_start_blocks_replay_and_requires_original_successor_readback(
        self,
    ):
        self.host.timeout = True
        result = self.recovery.recover(
            "original", "owner-authorization", self.host.state
        )
        self.assertEqual(result["state"], "uncertain")
        restored = Recovery(self.host, self.directory)
        for identity in ("original", "new-identity"):
            with self.assertRaises(RuntimeError):
                restored.recover(identity, "owner-authorization", self.host.state)
        self.assertEqual(restored.reconcile("original")["state"], "uncertain")
        self.host.state = replace(
            self.host.state, active="active", generation="new-owner"
        )
        self.assertEqual(restored.reconcile("original")["state"], "uncertain")
        self.host.state = replace(self.host.state, generation="generation")
        self.host.linked = self.host.state.invocation
        self.assertEqual(restored.reconcile("original")["state"], "uncertain")
        self.assertEqual(self.host.starts, 1)

    def test_reconcile_abandoned_preparation_before_changed_authority(self):
        with self.recovery._writer():
            self.recovery._prepare("original", "authority", self.host.state)
        restored = Recovery(self.host, self.directory)
        self.host.state = replace(self.host.state, generation="changed")
        self.assertEqual(restored.reconcile("original")["state"], "known-unsent")
        self.assertEqual(self.host.starts, 0)
        result = restored.recover("later", "new-owner-authorization", self.host.state)
        self.assertEqual(result["state"], "submitted")
        self.assertEqual(self.host.starts, 1)

    def test_stale_final_observation_records_known_unsent_without_blocking_later_recovery(
        self,
    ):
        predecessor = self.host.state

        def conflicting_writer():
            self.host.alone = False

        self.host.before_start = conflicting_writer
        result = self.recovery.recover("original", "owner-authorization", predecessor)
        self.assertEqual(result["state"], "known-unsent")
        self.assertEqual(self.host.starts, 0)
        restored = Recovery(self.host, self.directory)
        self.host.state = replace(predecessor, active="active", invocation=uuid4().hex)
        self.assertEqual(restored.reconcile("original")["state"], "known-unsent")
        self.host.state = predecessor
        self.host.alone = True
        self.host.before_start = lambda: None
        result = restored.recover("later", "new-owner-authorization", predecessor)
        self.assertEqual(result["state"], "submitted")
        self.assertEqual(self.host.starts, 1)

    def test_submitted_job_only_accepts_its_linked_invocation(self):
        predecessor = self.host.state
        self.assertEqual(
            self.recovery.recover("original", "owner-authorization", predecessor)[
                "state"
            ],
            "submitted",
        )
        wrong = uuid4().hex
        right = uuid4().hex
        self.host.state = replace(predecessor, active="active", invocation=wrong)
        self.assertEqual(self.recovery.reconcile("original")["state"], "uncertain")
        self.host.linked = right
        self.assertEqual(self.recovery.reconcile("original")["state"], "uncertain")
        self.host.linked = None  # The asynchronous systemd job no longer exists.
        self.host.state = replace(self.host.state, invocation=right)
        restored = Recovery(self.host, self.directory)
        self.assertEqual(restored.reconcile("original")["state"], "verified")
        self.assertEqual(self.host.starts, 1)

    def test_user_manager_start_and_invocation_link_use_exact_original_job(self):
        bus = uuid4().hex
        manager = ":1.21"
        job = "/org/freedesktop/systemd1/job/42"
        unit = "/org/freedesktop/systemd1/unit/uif_2eservice"
        invocation = uuid4().hex
        events = []

        def call(signature, *args):
            events.append((signature, args))
            if "GetUnit" in args:
                return unit
            if "StartUnit" in args:
                return job
            raise AssertionError(args)

        host = RecoveryHost(self.directory)
        with (
            patch("uif.ops_recovery._bus_identity", return_value=(bus, manager)),
            patch("uif.ops_recovery._bus_value", side_effect=call),
            patch.object(
                host,
                "_job_and_invocation",
                side_effect=[
                    (0, "/", ""),
                    (43, job, invocation),
                    (42, job, invocation),
                ],
            ),
        ):
            request = host.start(lambda: events.append("submitted"))
            self.assertEqual(request, StartRequest(bus, manager, unit, job))
            self.assertEqual(events[1], "submitted")
            self.assertEqual(
                events[2][1],
                (
                    manager,
                    "/org/freedesktop/systemd1",
                    "org.freedesktop.systemd1.Manager",
                    "StartUnit",
                    "ss",
                    "uif.service",
                    "fail",
                ),
            )
            self.assertIsNone(host.invocation_for(request))
            self.assertEqual(host.invocation_for(request), invocation)
        with patch(
            "uif.ops_recovery._bus_identity", return_value=(uuid4().hex, manager)
        ):
            self.assertIsNone(host.invocation_for(request))

    def test_real_successor_verifier_requires_fresh_startup_and_successful_poll(self):
        directory = self.directory
        meta = {"commit": "release", "uif.service": "unit-digest"}
        manifest = directory / "release.json"
        manifest.write_text(json.dumps(meta))
        before = replace(
            self.host.state, manifest=sha256(manifest.read_bytes()).hexdigest()
        )
        after = replace(
            before,
            active="active",
            substate="running",
            invocation=uuid4().hex,
            pid=42,
            sequence=14,
        )
        with sqlite3.connect(":memory:") as db:
            db.execute(
                "CREATE TABLE events(seq INTEGER PRIMARY KEY, op TEXT, data TEXT)"
            )

            class Fixture(RecoveryHost):
                def _installation(self):
                    return directory, meta

                def _unit(self, *args):
                    return {
                        "InvocationID": after.invocation,
                        "MainPID": str(after.pid),
                        "ActiveState": "active",
                        "SubState": "running",
                    }

                def exclusive(self):
                    return True

                @contextmanager
                def _db(self):
                    yield db

            host = Fixture(directory)
            self.assertFalse(host.successor(before, after))
            common = {"generation": before.generation, "source": meta, "pid": after.pid}
            db.execute(
                "INSERT INTO events VALUES(13,NULL,?)",
                (json.dumps({**common, "stage": "startup", "outcome": "running"}),),
            )
            self.assertFalse(host.successor(before, after))
            db.execute(
                "INSERT INTO events VALUES(14,NULL,?)",
                (json.dumps({**common, "stage": "poll", "outcome": "success"}),),
            )
            self.assertTrue(host.successor(before, after))
            db.executemany(
                "INSERT INTO events VALUES(?,NULL,?)",
                [
                    (seq, json.dumps({**common, "stage": "poll", "outcome": "success"}))
                    for seq in range(15, 115)
                ],
            )
            after = replace(after, sequence=114)
            self.assertTrue(host.successor(before, after))
            db.execute(
                "INSERT INTO events VALUES(115,NULL,?)",
                (json.dumps({**common, "stage": "poll", "outcome": "unverified"}),),
            )
            self.assertFalse(host.successor(before, replace(after, sequence=115)))
            self.assertFalse(
                host.successor(before, replace(after, invocation=before.invocation))
            )
            self.assertFalse(host.successor(before, replace(after, revision="wrong")))


class AdapterTests(unittest.TestCase):
    def test_debug_window_expires_and_zero_disables(self):
        now = 0
        window = DiagnosticWindow(lambda: now)
        calls = []
        for value in (1, 0):
            args = {"debug_minutes": value}
            action = "prepare_configuration_change"
            target = window.preview("actor", action, args, "release")
            intent = Intent("intent", "actor", action, "release", args, target)
            receipt = window.execute(intent, lambda value=value: calls.append(value))
            self.assertEqual(receipt.intent, "intent")
            self.assertEqual(window.enabled(), bool(value))
            if value:
                now = 59
                self.assertTrue(window.enabled())
                now = 60
                self.assertFalse(window.enabled())
        self.assertEqual(calls, [1, 0])

    def test_repair_reads_original_and_never_replays_uncertain_step(self):
        key = OperationKey(
            "operation", "issue", "generation", 2, "publication", "release"
        )
        readback = "possibly-sent"
        sequence = []

        def resume(intent, original, before_effect):
            self.assertEqual(original, key)
            before_effect()
            return EffectReceipt(intent.id, original.operation)

        adapter = OperationRecovery(
            lambda *_: key, lambda *_: True, lambda *_: readback, resume
        )
        intent = Intent(
            "repair",
            "actor",
            "prepare_repair",
            "release",
            {"operation": key.operation},
            asdict(key),
        )
        with self.assertRaises(PermissionError):
            adapter.execute(intent, lambda: sequence.append("write"))
        self.assertEqual(sequence, [])
        readback = "unsent"
        self.assertEqual(
            adapter.execute(intent, lambda: sequence.append("write")).reference,
            key.operation,
        )
        self.assertEqual(sequence, ["write"])
        readback = "verified"
        self.assertEqual(adapter.readback(intent).reference, key.operation)

    def test_pause_drain_restart_and_verified_successor_require_distinct_evidence(self):
        original = DeliveryState(
            "release", "generation", "original", "admit", 2, 1, True
        )
        state = original
        witness = None
        effects = []
        can_resume = False

        def change(mode, expected):
            nonlocal state
            self.assertEqual(state, expected)
            state = replace(state, mode=mode)
            effects.append(mode)

        def intent(action):
            return Intent("lifecycle", "actor", action, "release", {}, asdict(state))

        lifecycle = Lifecycle(
            lambda: state,
            lambda *_: can_resume,
            change,
            lambda *_: effects.append("handoff"),
            lambda _: witness,
        )
        lifecycle.execute(intent("pause_delivery"), lambda: None)
        self.assertEqual(state.mode, "pause")
        with self.assertRaises(PermissionError):
            lifecycle.execute(
                intent("resume_authorized_delivery"),
                lambda: self.fail("unverified resume"),
            )
        with self.assertRaises(PermissionError):
            lifecycle.execute(
                intent("drain_delivery"), lambda: self.fail("paused hold relaxed")
            )
        can_resume = True
        with self.assertRaises(PermissionError):
            lifecycle.execute(
                intent("drain_delivery"), lambda: self.fail("unsettled effects resumed")
            )
        state = replace(state, unsettled=0)
        lifecycle.execute(intent("drain_delivery"), lambda: None)
        with self.assertRaises(RuntimeError):
            lifecycle.execute(
                intent("restart_uif"), lambda: self.fail("incomplete drain")
            )
        state = replace(state, active=0, unsettled=0)
        restart = intent("restart_uif")
        self.assertIsNone(lifecycle.execute(restart, lambda: None))
        witness = LifecycleProof(restart.id, state, state, True, True)
        self.assertIsNone(lifecycle.readback(restart))
        successor = replace(state, identity="new-owner")
        witness = replace(witness, successor=successor, successor_ready=False)
        self.assertIsNone(lifecycle.readback(restart))
        witness = replace(witness, successor_ready=True)
        self.assertEqual(lifecycle.readback(restart).reference, successor.identity)
        stop = intent("shutdown_uif")
        self.assertIsNone(lifecycle.readback(stop))
        witness = replace(witness, successor=None, successor_ready=False)
        self.assertEqual(lifecycle.readback(stop).reference, state.identity)
        can_resume = True
        lifecycle.execute(intent("resume_authorized_delivery"), lambda: None)
        self.assertEqual(effects, ["pause", "drain", "handoff", "admit"])
