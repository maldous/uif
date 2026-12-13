from dataclasses import asdict
from unittest import TestCase

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_activity import (
    NativeHeldActivity, bind_foo_held_activity_readback,
)
from uif.stokowski_foo_independent_health import BoundedReadTrace


class HeldActivityTests(TestCase):
    def setUp(self):
        self.pins = tuple(char * 64 for char in '12345')
        self.native = ControlProcessIdentity(123, 'a' * 32)
        self.sample = NativeHeldActivity(self.pins[0], self.pins[1], self.pins[2], 100,
            ('ANQR', 'CIX', 'CQ', 'Cloud', 'OffMenu', 'UIF'), 0, 0, self.native)
        self.locked, self.calls, self.now = True, 0, 101
        self.reader = bind_foo_held_activity_readback(
            installation_sha256=self.pins[0], release_sha256=self.pins[1],
            operation_sha256=self.pins[2], continuation_sha256=self.pins[3],
            deployment_sha256=self.pins[4], read_native_activity=self.read,
            observe_accounted_trace=self.trace, verify_installer_exclusion=lambda: self.locked,
            clock=lambda: self.now)

    def read(self):
        self.calls += 1
        return self.sample

    def trace(self, sample, continuation, deployment):
        selected, observation = sample()
        return BoundedReadTrace(observation, continuation, deployment, selected, 0, False, '7' * 64), '8'*64, '9'*64, 7, 11

    def test_returns_sampler_counts_and_all_projects_after_accounted_read(self):
        result = self.reader()
        self.assertEqual(self.calls, 1)
        self.assertEqual(result.installation_sha256, self.pins[0])
        self.assertEqual(result.release_sha256, self.pins[1])
        self.assertEqual(result.invocation, self.native.invocation)
        self.assertEqual(result.paused_projects, self.sample.paused_projects)
        self.assertEqual((result.active_workers, result.active_writes, result.reservations), (0, 0, ()))
        self.assertEqual(self.sample.observation_sha256, digest(asdict(self.sample)))

    def test_never_substitutes_unaccounted_or_changed_activity(self):
        cases = (
            lambda observed: BoundedReadTrace('9' * 64, self.pins[3], self.pins[4], observed, 0, False, '7' * 64),
            lambda observed: BoundedReadTrace(self.sample.observation_sha256, self.pins[3], self.pins[4], observed, 1, False, '7' * 64),
            lambda observed: BoundedReadTrace(self.sample.observation_sha256, self.pins[3], self.pins[4], observed, 0, True, '7' * 64),
            lambda observed: BoundedReadTrace(self.sample.observation_sha256, self.pins[3], self.pins[4],
                                               ControlProcessIdentity(124, 'b' * 32), 0, False, '7' * 64),
        )
        for make_trace in cases:
            with self.subTest(trace=make_trace):
                calls = self.calls
                def accounted(sample, continuation, deployment):
                    selected, _ = sample()
                    return make_trace(selected), '8'*64, '9'*64, 7, 11
                self.reader = bind_foo_held_activity_readback(
                    installation_sha256=self.pins[0], release_sha256=self.pins[1],
                    operation_sha256=self.pins[2], continuation_sha256=self.pins[3],
                    deployment_sha256=self.pins[4], read_native_activity=self.read,
                    observe_accounted_trace=accounted,
                    verify_installer_exclusion=lambda: True, clock=lambda: self.now)
                with self.assertRaisesRegex(Hold, 'activity_accounting'):
                    self.reader()
                self.assertEqual(self.calls, calls + 1)

    def test_rejects_drift_lost_exclusion_stale_and_multiple_samples(self):
        changed = NativeHeldActivity('8' * 64, self.pins[1], self.pins[2], 100,
            self.sample.paused_projects, 0, 0, self.native)
        reader = bind_foo_held_activity_readback(
            installation_sha256=self.pins[0], release_sha256=self.pins[1],
            operation_sha256=self.pins[2], continuation_sha256=self.pins[3],
            deployment_sha256=self.pins[4], read_native_activity=lambda: changed,
            observe_accounted_trace=self.trace, verify_installer_exclusion=lambda: True, clock=lambda: 101)
        with self.assertRaisesRegex(Hold, 'binding_changed'):
            reader()
        self.locked = False
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.reader()
        self.locked = True
        self.now = 106
        with self.assertRaisesRegex(Hold, 'activity_changed'):
            self.reader()
        self.now = 101.25
        self.assertEqual(self.reader().invocation, self.native.invocation)
        def twice(sample, continuation, deployment):
            sample()
            return self.trace(sample, continuation, deployment)
        self.now = 101
        reader = bind_foo_held_activity_readback(
            installation_sha256=self.pins[0], release_sha256=self.pins[1],
            operation_sha256=self.pins[2], continuation_sha256=self.pins[3],
            deployment_sha256=self.pins[4], read_native_activity=self.read,
            observe_accounted_trace=twice, verify_installer_exclusion=lambda: True, clock=lambda: 101)
        with self.assertRaisesRegex(Hold, 'multiple_samples'):
            reader()
