import asyncio
from dataclasses import asdict
import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_loop import HeldNativeLoop


try:
    from stokowski.models import RetryEntry, RunAttempt
    from stokowski.orchestrator import MultiOrchestrator
    from stokowski.pool import ConcurrencyPool
except ModuleNotFoundError:
    MultiOrchestrator = None


@unittest.skipUnless(MultiOrchestrator is not None, 'requires pinned Native Core')
class HeldLoopTests(unittest.TestCase):
    def setUp(self):
        from uif import stokowski_foo_effect_feed as feed
        from uif.stokowski_cloudflare.retained_failed_holds import HeldFailedReservation

        self.issue = '4d77dd5b-3953-471f-aecc-a0ba78deeef1'
        self.pins = {name: char * 64 for name, char in zip(
            ('claim_sha256', 'fence_sha256', 'journal_sha256', 'replay_fence_sha256',
             'owner_sha256', 'workspace_sha256', 'original_sha256'), '1234567')}
        manager = object.__new__(MultiOrchestrator)
        manager.pool = ConcurrencyPool(global_cap=8, per_project_caps={'UIF': 8, 'Other': 1},
            running_per_project={'UIF': 1}, paused={'UIF', 'Other'})
        failed = RunAttempt(issue_id=self.issue, issue_identifier='UIF-2', attempt=None,
            state_name='investigate', status='failed', session_id=None, error='held')
        saved = HeldFailedReservation(issue_id=failed.issue_id,
            issue_identifier=failed.issue_identifier, attempt=failed.attempt,
            state_name=failed.state_name, status=failed.status,
            session_id=failed.session_id, error=failed.error, **self.pins)
        failed._uif_retained_failed, failed._uif_retained_recipient = saved, True
        settled = RunAttempt(issue_id='00000000-0000-4000-8000-000000000001',
            issue_identifier='UIF-1', status='settling', session_id='attempt-one', state_name='investigate')
        self.workspace = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.workspace / settled.issue_identifier
        self.directory.mkdir(mode=0o700)
        (self.directory / '.stokowski').mkdir(mode=0o700)
        self.file = self.directory / '.stokowski/settlement.json'
        settled.settlement_record = dict(issue_id=settled.issue_id, identifier=settled.issue_identifier,
            state=settled.state_name, session_id=settled.session_id, attempt=settled.attempt,
            phase='report-unknown', result_text='original result')
        self.file.write_bytes(wire(settled.settlement_record))
        self.file.chmod(0o600)
        retry = RetryEntry(issue_id='5d77dd5b-3953-471f-aecc-a0ba78deeef1',
            identifier='UIF-3', attempt=2, error='paused')
        uif = SimpleNamespace(project_name='UIF', pool=manager.pool, _running=True,
            running={self.issue: failed, settled.issue_id: settled}, claimed={self.issue},
            _slot_held={self.issue}, _tasks={}, _retry_timers={},
            retry_attempts={retry.issue_id: retry}, _retained_startup_failed_ids=frozenset({self.issue}),
            _retained_startup_retry_ids=frozenset({retry.issue_id}),
            get_state_snapshot=lambda: {'counts': {'tracked_tasks': 0}})
        uif.cfg = SimpleNamespace(workspace=SimpleNamespace(resolved_root=lambda: self.workspace))
        other = SimpleNamespace(project_name='Other', pool=manager.pool, _tasks={}, _slot_held=set(),
            running={}, claimed=set(), get_state_snapshot=lambda: {'counts': {'tracked_tasks': 0}})
        manager.orchestrators = {'UIF': uif, 'Other': other}
        self.manager, self.uif = manager, uif
        self.selection = dict(schema='uif.stokowski-commissioned-normal/1', mode='normal',
            unit='native.service', launcher_sha256='a'*64, release_sha256='b'*64)
        self.destination = SimpleNamespace(selection_path='/fixture/selection', unit='native.service')
        self.native = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.feed_identity = ControlProcessIdentity(os.getpid() + 1, 'b'*32)
        left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.enterContext(left); self.enterContext(right)
        self.stream = feed.EventStream(left, path='/fixture/feed', feed=lambda: self.feed_identity,
            feed_uid=os.getuid(), selected=self.feed_identity)
        self.enterContext(patch.object(feed, '_stream', self.stream))
        self.enterContext(patch('uif.stokowski_cloudflare.remote_authority.protected_record',
            return_value=self.selection))
        self.enterContext(patch('uif.stokowski_cloudflare.ordinary_owner_transport._peer_equals'))
        self.enterContext(patch('uif.stokowski_foo_production_readbacks.bind_foo_live_destination_observer',
            return_value=lambda _: (self.native, 'c'*64, 'a'*64)))
        self.bridge = HeldNativeLoop(destination=self.destination, installation_sha256='1'*64,
            operation_sha256='2'*64, selection_sha256=digest(self.selection),
            verify_exclusion=lambda: True, read_custody=lambda issue: dict(self.pins))
        self.original = MultiOrchestrator.start

    def tearDown(self):
        MultiOrchestrator.start = self.original
        MultiOrchestrator.__dict__.get('_uif_held_native_loop') and delattr(MultiOrchestrator, '_uif_held_native_loop')

    def test_foreign_thread_read_uses_actual_core_loop_and_stable_held_rows(self):
        ready, release = threading.Event(), threading.Event()

        async def prior(manager):
            ready.set()
            await asyncio.to_thread(release.wait)

        MultiOrchestrator.start = prior
        self.bridge.install(MultiOrchestrator)
        thread = threading.Thread(target=lambda: asyncio.run(MultiOrchestrator.start(self.manager)), daemon=True)
        thread.start()
        self.addCleanup(release.set)
        self.assertTrue(ready.wait(2))
        activity, checkpoint, retries = self.bridge.read()
        self.assertEqual((activity.active_workers, activity.active_writes), (0, 0))
        self.assertRegex(activity.settlements_sha256, r'^[a-f0-9]{64}$')
        self.assertEqual(checkpoint.row['issue_id'], self.issue)
        self.assertEqual(retries, (dict(issue_id='5d77dd5b-3953-471f-aecc-a0ba78deeef1',
            issue_identifier='UIF-3', attempt=2, error='paused', status=None,
            state_name=None, session_id=None),))
        release.set(); thread.join(3)
        self.assertFalse(thread.is_alive())
        with self.assertRaisesRegex(Hold, 'unavailable'):
            self.bridge.read()

    def test_same_loop_and_changed_retained_rows_refuse(self):
        async def prior(manager):
            with self.assertRaisesRegex(Hold, 'same_loop'):
                self.bridge.read()

        MultiOrchestrator.start = prior
        self.bridge.install(MultiOrchestrator)
        asyncio.run(MultiOrchestrator.start(self.manager))
        self.assertIsNone(self.bridge.loop)

    def test_isolated_mode_reads_exact_unavailable_hold_and_normal_mode_refuses_it(self):
        from uif.stokowski_foo_held_activity import bind_native_held_sample
        from uif.stokowski_foo_isolated_hold import (
            Unavailable,
            authenticate_inert_unavailable_hold,
        )

        row = dict(issue_id=self.issue, issue_identifier='UIF-2',
            attempt=Unavailable('attempt'), state_name='investigate', status='failed',
            session_id=None, error=Unavailable('error'), **self.pins)
        expected = {'direction': 'forward', **row}
        hold = authenticate_inert_unavailable_hold('forward', row,
                                                   verify=lambda observed: observed == expected)
        self.uif.running.pop(self.issue)
        self.uif.claimed = set(self.uif.running) | {self.issue}
        self.uif._retained_startup_failed_ids = frozenset()
        self.uif._uif_isolated_unavailable_holds = {self.issue: hold}
        self.uif._slot_held = {self.issue}
        with self.assertRaisesRegex(Hold, 'isolated_hold'):
            bind_native_held_sample(manager=self.manager, destination=self.destination,
                installation_sha256='1'*64, operation_sha256='2'*64,
                selection_sha256=digest(self.selection), verify_exclusion=lambda: True)()

        bridge = HeldNativeLoop(destination=self.destination, installation_sha256='1'*64,
            operation_sha256='2'*64, selection_sha256=digest(self.selection),
            verify_exclusion=lambda: True, read_custody=lambda issue: dict(self.pins),
            isolated_direction='forward')
        ready, release = threading.Event(), threading.Event()

        async def prior(manager):
            ready.set()
            await asyncio.to_thread(release.wait)

        MultiOrchestrator.start = prior
        bridge.install(MultiOrchestrator)
        thread = threading.Thread(target=lambda: asyncio.run(MultiOrchestrator.start(self.manager)), daemon=True)
        thread.start()
        self.addCleanup(release.set)
        self.assertTrue(ready.wait(2))
        activity, observed, retries = bridge.read()
        self.assertIs(observed, hold)
        self.assertEqual(retries[0]['error'], 'paused')
        from uif.handoff_store import decode
        from uif.stokowski_foo_isolated_hold import encode_inert_hold
        projection = digest(dict(operation_sha256='2'*64, invocation=activity.native.invocation,
            project='UIF', failed_sha256=digest([decode(encode_inert_hold(hold))['hold']]),
            retrying_sha256=digest(list(retries))))
        self.assertEqual(activity.retained_projection_sha256, projection)
        release.set(); thread.join(3)
        self.assertFalse(thread.is_alive())

    def test_retry_that_overlaps_live_owner_state_refuses(self):
        self.uif.claimed.add('5d77dd5b-3953-471f-aecc-a0ba78deeef1')
        with self.assertRaisesRegex(Hold, 'loop_retries'):
            self.bridge._retry_rows(self.uif)

    def test_settlement_digest_survives_cold_replacement_and_rejects_drift(self):
        before, objects = self.bridge._settled_rows(self.manager)
        prior = self.uif.running['00000000-0000-4000-8000-000000000001']
        replacement = RunAttempt(issue_id=prior.issue_id, issue_identifier=prior.issue_identifier,
            attempt=prior.attempt, state_name=prior.state_name, status='settling',
            session_id=prior.session_id, error=prior.error)
        replacement.settlement_record = dict(prior.settlement_record)
        self.uif.running[prior.issue_id] = replacement
        after, replacement_objects = self.bridge._settled_rows(self.manager)
        self.assertEqual(digest(list(before)), digest(list(after)))
        self.assertNotEqual(objects, replacement_objects)
        replacement.settlement_record['result_text'] = 'changed'
        with self.assertRaisesRegex(Hold, 'settlement_original'):
            self.bridge._settled_rows(self.manager)
        self.file.write_bytes(wire(replacement.settlement_record))
        changed, _ = self.bridge._settled_rows(self.manager)
        self.assertNotEqual(digest(list(after)), digest(list(changed)))

    def test_null_session_settlement_emits_only_scoped_author_original(self):
        attempt = self.uif.running['00000000-0000-4000-8000-000000000001']
        marker = {key: char * 64 for key, char in zip(
            ('attempt_id', 'scope_sha256', 'workspace_sha256'), 'abc')}
        record = dict(issue_id=attempt.issue_id, identifier=attempt.issue_identifier,
            state='investigate', attempt=attempt.attempt, session_id=None,
            kind='worker', phase='report-unknown', original_status='failed',
            scoped_author_delivery=True, scoped_author_original=marker,
            scope_sha256=marker['scope_sha256'], report_posted=False, report=None,
            result_text='', publication_event=None, event=None, target=None)
        attempt.state_name, attempt.session_id, attempt.settlement_record = 'investigate', None, record
        self.file.write_bytes(wire(record))
        self.uif.claimed.add(attempt.issue_id)
        with self.assertRaisesRegex(Hold, 'scoped_slot'):
            self.bridge._settled_rows(self.manager)
        self.uif._slot_held.add(attempt.issue_id)
        self.manager.pool.running_per_project['UIF'] += 1
        rows, _ = self.bridge._settled_rows(self.manager)
        self.assertIs(rows[0]['slot_held'], True)
        self.assertIsNone(rows[0]['session_id'])
        self.assertEqual(rows[0]['status'], 'settling')
        self.assertEqual(rows[0]['scoped_author_original'], marker)
        self.assertNotIn('no_start', rows[0])
        self.assertNotIn('release', rows[0])

    def test_rewritten_bytes_or_workspace_replacement_changes_the_digest(self):
        before, _ = self.bridge._settled_rows(self.manager)
        self.file.write_bytes(self.file.read_bytes() + b'\n')
        changed, _ = self.bridge._settled_rows(self.manager)
        self.assertNotEqual(before[0]['settlement_sha256'], changed[0]['settlement_sha256'])
        prior = self.directory.rename(self.workspace / 'prior')
        self.directory.mkdir(mode=0o700)
        (prior / '.stokowski').rename(self.directory / '.stokowski')
        moved, _ = self.bridge._settled_rows(self.manager)
        self.assertNotEqual(changed[0]['workspace_sha256'], moved[0]['workspace_sha256'])

    def test_duplicate_settlement_identifier_refuses(self):
        duplicate = RunAttempt(issue_id='00000000-0000-4000-8000-000000000002',
            issue_identifier='UIF-1', status='settling')
        self.uif.running[duplicate.issue_id] = duplicate
        with self.assertRaisesRegex(Hold, 'loop_settlements'):
            self.bridge._settled_rows(self.manager)
