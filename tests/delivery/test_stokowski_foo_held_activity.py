from dataclasses import asdict, replace
from types import SimpleNamespace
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

    def test_future_sample_is_inconsistent_with_the_read(self):
        self.sample = replace(self.sample, observed_at=self.now + 1)
        with self.assertRaisesRegex(Hold, "activity_future"):
            self.reader()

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

    def test_rejects_drift_lost_exclusion_and_multiple_samples(self):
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

    def test_delayed_request_bound_accounting_event_does_not_refuse_at_45_seconds(self):
        def delayed(sample, continuation, deployment):
            selected, observation = sample()
            self.now = 145
            return BoundedReadTrace(observation, continuation, deployment, selected,
                                    0, False, '7' * 64), '8'*64, '9'*64, 7, 11

        self.now = 101
        reader = bind_foo_held_activity_readback(
            installation_sha256=self.pins[0], release_sha256=self.pins[1],
            operation_sha256=self.pins[2], continuation_sha256=self.pins[3],
            deployment_sha256=self.pins[4], read_native_activity=self.read,
            observe_accounted_trace=delayed, verify_installer_exclusion=lambda: True,
            clock=lambda: self.now)
        self.assertEqual(reader().invocation, self.native.invocation)

    def test_replayed_prior_trace_cannot_qualify_a_new_native_sample(self):
        prior = self.sample.observation_sha256
        self.sample = replace(self.sample, observed_at=145)

        def replayed(sample, continuation, deployment):
            selected, _current = sample()
            return (BoundedReadTrace(prior, continuation, deployment, selected,
                                     0, False, '7' * 64),
                    '8'*64, '9'*64, 7, 11)

        reader = bind_foo_held_activity_readback(
            installation_sha256=self.pins[0], release_sha256=self.pins[1],
            operation_sha256=self.pins[2], continuation_sha256=self.pins[3],
            deployment_sha256=self.pins[4], read_native_activity=self.read,
            observe_accounted_trace=replayed, verify_installer_exclusion=lambda: True,
            clock=lambda: 145)
        with self.assertRaisesRegex(Hold, 'activity_accounting'):
            reader()


class NativeSampleTests(TestCase):
    def setUp(self):
        import os
        import socket
        from types import SimpleNamespace
        from unittest.mock import patch
        from uif import stokowski_foo_effect_feed as events
        from uif.stokowski_foo_held_activity import bind_native_held_sample
        try:
            from stokowski.orchestrator import MultiOrchestrator
            from stokowski.pool import ConcurrencyPool
        except ModuleNotFoundError:
            self.skipTest('requires pinned Native Core')
        manager = object.__new__(MultiOrchestrator)
        manager.pool = ConcurrencyPool(global_cap=3, per_project_caps={'UIF': 2, 'Other': 1},
                                       running_per_project={'UIF': 1}, paused={'Other', 'UIF'})
        self.workers = 0
        manager.orchestrators = {
            name: SimpleNamespace(project_name=name, pool=manager.pool, _tasks={}, _slot_held=set(),
                get_state_snapshot=lambda n=name: dict(counts=dict(tracked_tasks=self.workers if n == 'UIF' else 0)))
            for name in manager.pool.per_project_caps}
        self.manager = manager
        self.selected = dict(schema='uif.stokowski-commissioned-normal/1', mode='normal',
                             unit='native.service', launcher_sha256='a'*64, release_sha256='b'*64)
        target = SimpleNamespace(selection_path='/fixture/selection', unit='native.service')
        native = ControlProcessIdentity(os.getpid(), 'a'*32)
        fake = ControlProcessIdentity(os.getpid()+1, 'b'*32)
        s, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.enterContext(s)
        self.enterContext(other)
        self.stream = events.EventStream(s, path='/fixture/feed', feed=lambda: fake,
                                         feed_uid=os.getuid(), selected=fake)
        self.enterContext(patch.object(events, '_stream', self.stream))
        self.enterContext(patch('uif.stokowski_cloudflare.remote_authority.protected_record',
                                return_value=self.selected))
        self.enterContext(patch('uif.stokowski_cloudflare.ordinary_owner_transport._peer_equals'))
        self.enterContext(patch('uif.stokowski_foo_production_readbacks.bind_foo_live_destination_observer',
                               return_value=lambda _: (native, 'c'*64, 'a'*64)))
        self.read = bind_native_held_sample(manager=manager, destination=target, installation_sha256='1'*64,
            operation_sha256='2'*64, selection_sha256=digest(self.selected), verify_exclusion=lambda: True)

    def test_reservation_is_distinct_from_tasks_and_pending_writes(self):
        from uif.stokowski_foo_effect_feed import observe_attempt
        row = self.read()
        self.assertEqual((row.active_workers, row.active_writes, row.paused_projects), (0, 0, ('Other', 'UIF')))
        self.workers = 1
        with observe_attempt():
            row = self.read()
            self.assertEqual((row.active_workers, row.active_writes), (1, 1))
        self.assertEqual(self.manager.pool.total_running(), 1)

    def test_disconnected_stream_never_counts_as_zero(self):
        self.stream._disconnect_locked()
        with self.assertRaisesRegex(Hold, 'native_reporter'):
            self.read()

    def test_changed_selection_refused(self):
        self.selected['release_sha256'] = 'c'*64
        with self.assertRaisesRegex(Hold, 'native_selection'):
            self.read()

    def test_an_unpaused_extra_lane_is_not_omitted(self):
        from types import SimpleNamespace
        self.manager.orchestrators['Extra'] = SimpleNamespace(project_name='Extra', pool=self.manager.pool,
            _tasks={}, get_state_snapshot=lambda: dict(counts=dict(tracked_tasks=0)))
        with self.assertRaisesRegex(Hold, 'native_unpaused'):
            self.read()

    def test_measured_projection_requires_exact_object_and_capacity(self):
        from stokowski.models import RetryEntry, RunAttempt
        from uif.stokowski_cloudflare.retained_failed_holds import HeldFailedReservation
        owner = self.manager.orchestrators['UIF']
        key = '4d77dd5b-3953-471f-aecc-a0ba78deeef1'
        fields = dict(issue_id=key, issue_identifier='UIF-1', attempt=None, session_id=None,
                      state_name='investigate', status='failed', error='unresolved')
        item = RunAttempt(**fields)
        saved = HeldFailedReservation(**fields, **{name+'_sha256': c*64 for name, c in zip(
            ('claim', 'fence', 'journal', 'replay_fence', 'owner', 'workspace', 'original'), '1234567')})
        item._uif_retained_failed, item._uif_retained_recipient = saved, True
        owner._retained_startup_failed_ids = frozenset({key})
        owner._slot_held, owner.claimed, owner.running = {key}, {key}, {key:item}
        retry_key = '5d77dd5b-3953-471f-aecc-a0ba78deeef1'
        retry = RetryEntry(issue_id=retry_key, identifier='UIF-3', attempt=2, error='paused')
        retry_row = dict(issue_id=retry_key, issue_identifier='UIF-3', attempt=2, error='paused',
                         status=None, state_name=None, session_id=None)
        owner._retained_startup_retry_ids = frozenset({retry_key})
        owner._retry_timers, owner.retry_attempts = {}, {retry_key: retry}
        row = self.read()
        self.assertEqual(row.retained_projection_sha256, digest(dict(operation_sha256='2'*64,
            invocation=row.native.invocation, project='UIF', failed_sha256=digest([asdict(saved)]),
            retrying_sha256=digest([retry_row]))))
        owner.retry_attempts.clear()
        with self.assertRaisesRegex(Hold, 'retained_retries'):
            self.read()
        owner.retry_attempts[retry_key] = replace(retry, due_at_ms=1)
        with self.assertRaisesRegex(Hold, 'retained_retry_row'):
            self.read()
        owner.retry_attempts[retry_key] = replace(retry, attempt=3)
        self.assertNotEqual(self.read().retained_projection_sha256, row.retained_projection_sha256)
        owner.retry_attempts[retry_key] = retry
        owner._retry_timers[retry_key] = object()
        with self.assertRaisesRegex(Hold, 'retained_retries'):
            self.read()
        owner._retry_timers.clear()
        owner.claimed.add('settling-original')
        with self.assertRaisesRegex(Hold, 'retained_slots'):
            self.read()
        owner.running['settling-original'] = RunAttempt(issue_id='settling-original',
            issue_identifier='UIF-2', status='settling')
        self.assertEqual(self.read().retained_projection_sha256, row.retained_projection_sha256)
        self.manager.orchestrators['Other']._slot_held.add('extra')
        with self.assertRaisesRegex(Hold, 'retained_slots'):
            self.read()
        self.manager.orchestrators['Other']._slot_held.clear()
        item.attempt = 1
        with self.assertRaisesRegex(Hold, 'retained_row'):
            self.read()
        item.attempt = None
        owner._slot_held.clear()
        with self.assertRaisesRegex(Hold, 'retained_slots'):
            self.read()

    def test_isolated_projection_requires_explicit_direction_and_hashes_encoded_hold(self):
        from stokowski.models import RetryEntry, RunAttempt
        from uif.stokowski_foo_held_activity import _retained_projection
        from uif.stokowski_foo_isolated_hold import (
            Unavailable,
            authenticate_inert_unavailable_hold,
            encode_inert_hold,
        )
        from uif.handoff_store import decode

        owner = self.manager.orchestrators['UIF']
        issue_id = '4d77dd5b-3953-471f-aecc-a0ba78deeef1'
        row = dict(issue_id=issue_id, issue_identifier='UIF-1',
            attempt=Unavailable('attempt'), state_name='investigate', status='failed',
            session_id=None, error=Unavailable('error'), **{
                name + '_sha256': value * 64
                for name, value in zip(
                    ('claim', 'fence', 'journal', 'replay_fence', 'owner', 'workspace', 'original'),
                    '1234567',
                )
            })
        hold = authenticate_inert_unavailable_hold('rollback', row,
            verify=lambda observed: observed == {'direction': 'rollback', **row})
        settling_id = '00000000-0000-4000-8000-000000000001'
        retry_id = '5d77dd5b-3953-471f-aecc-a0ba78deeef1'
        owner.running = {settling_id: SimpleNamespace(status='settling', session_id='legacy')}
        owner.claimed = {settling_id, issue_id}
        owner._slot_held = {issue_id}
        owner._tasks = {}
        owner._retry_timers = {}
        owner.retry_attempts = {retry_id: RetryEntry(issue_id=retry_id, identifier='UIF-2',
                                                      attempt=1, error='paused')}
        owner._retained_startup_retry_ids = frozenset({retry_id})
        owner._retained_startup_failed_ids = frozenset()
        owner._uif_isolated_unavailable_holds = {issue_id: hold}
        native = ControlProcessIdentity(99, 'f'*32)
        with self.assertRaisesRegex(Hold, 'isolated_hold'):
            _retained_projection(self.manager, '2'*64, native)
        retry_row = dict(issue_id=retry_id, issue_identifier='UIF-2', attempt=1, error='paused',
                         status=None, state_name=None, session_id=None)
        expected = digest(dict(operation_sha256='2'*64, invocation=native.invocation, project='UIF',
            failed_sha256=digest([decode(encode_inert_hold(hold))['hold']]),
            retrying_sha256=digest([retry_row])))
        self.assertEqual(_retained_projection(self.manager, '2'*64, native,
                                               isolated_direction='rollback'), expected)

        scoped_id = '00000000-0000-4000-8000-000000000002'
        marker = {'attempt_id': 'a' * 64, 'scope_sha256': 'b' * 64,
                  'workspace_sha256': 'c' * 64}
        scoped = RunAttempt(issue_id=scoped_id, issue_identifier='UIF-9', attempt=None,
                            state_name='investigate', status='settling', session_id=None)
        scoped.settlement_record = {
            'issue_id': scoped_id, 'identifier': 'UIF-9', 'state': 'investigate', 'attempt': None,
            'kind': 'worker', 'phase': 'report-unknown', 'original_status': 'failed',
            'session_id': None, 'scoped_author_delivery': True,
            'scoped_author_original': marker, 'scope_sha256': marker['scope_sha256'],
            'report_posted': False, 'report': None, 'result_text': '', 'assessed_input': None,
            'publication_event': None, 'event': None, 'target': None,
        }
        owner.running[scoped_id] = scoped
        owner.claimed.add(scoped_id)
        owner._slot_held.add(scoped_id)
        self.manager.pool.running_per_project['UIF'] = 2
        self.assertEqual(_retained_projection(self.manager, '2'*64, native,
                                               isolated_direction='rollback'), expected)
        owner._slot_held.add('unapproved-slot')
        with self.assertRaisesRegex(Hold, 'retained_slots'):
            _retained_projection(self.manager, '2'*64, native, isolated_direction='rollback')
