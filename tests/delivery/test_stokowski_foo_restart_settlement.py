"""Synthetic diagnostics: verified installation never grants unpause authority."""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_restarted_publish_readback as fixtures
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_publication_completion import SCHEMA
from uif.stokowski_normal_terminal_completion import continuation_fingerprint
import uif.stokowski_foo_restart_settlement as mod


class RestartSettlement(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f = fixtures.ReadbackTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f = f
        self.enterContext(patch.object(mod.asyncio, "to_thread",
            new=AsyncMock(side_effect=lambda fn, *args: fn(*args))))
        self.record = dict(f.record, kind='worker', event='complete')
        self.expected = replace(f.expected, checkpoint_sha256=sha256(wire(self.record)).hexdigest())
        self.attempt = NS(status='settling', state_name='publish', settlement_record=self.record)
        key = self.expected.issue_id
        self.paused = {'UIF', 'ANQR', 'OffMenu', 'CircularQuay', 'CIX', 'Cloud'}
        self.pool = Mock(is_paused=Mock(side_effect=self.paused.__contains__))
        self.owner = NS(project_name='UIF', pool=self.pool, running={key:self.attempt},
            claimed={key}, _pending_gates={}, _issue_current_state={key:'publish'},
            _issue_state_runs={key:self.expected.run})
        self.broker = Mock()
        self.composition = NS(ordinary_native_broker=lambda:self.broker,
            remote=NS(clock=lambda:datetime.fromtimestamp(f.clock(), timezone.utc)))
        self.fence = Mock(**{'permits_restore.return_value':True})
        b = f.proof.candidate.binding
        deployment = dict(installation_sha256=f.proof.installation_sha256, release_sha256='4'*64,
            source_commit='a'*40, verification_sha256='5'*64)
        probe = dict(schema='uif.native-issue-readback/1', issue_id=key, candidate=b.candidate,
            source_commit='a'*40, outcome='passed', model_calls=0, live_effects=False,
            receipt_sha256='6'*64, deployment_sha256=digest(deployment))
        self.capture = dict(schema=SCHEMA, project='UIF', issue_id=key, scope_sha256=b.scope_sha256,
            candidate=b.candidate, run=b.run, publish_attempt=f.claim.attempt_id,
            publication_operation='2'*32, continuation_sha256=continuation_fingerprint(f.proof),
            canonical_sha256='3'*64, deployment=deployment, probe=probe)
        self.observe = AsyncMock(return_value=self.capture)
        self.assess = mod.bind_restart_settlement_assessment(composition=self.composition,
            native_uid=1000, observe_native=f.native, fence=self.fence, observe_completion=self.observe)
        self.enterContext(patch.object(mod, 'current_verified_delivery',return_value=(f.proof,f.claim)))
        self.saved = self.enterContext(patch.object(mod, 'read_restarted_publish_settlement',
                                                   return_value=wire(self.record)))

    async def test_installed_and_probed_still_cannot_override_any_pause(self):
        self.broker._owner.return_value = (self.owner, asyncio.get_running_loop())
        before = wire(self.record)
        for _ in range(2):
            result = await self.assess(self.expected)
            self.assertEqual(result.disposition, 'paused-authority-unavailable')
        self.assertEqual(self.pool.method_calls, [unittest.mock.call.is_paused('UIF')]*2)
        self.assertEqual(self.paused, {'UIF','ANQR','OffMenu','CircularQuay','CIX','Cloud'})
        self.assertIs(self.owner.running[self.expected.issue_id], self.attempt)
        self.assertEqual(wire(self.record), before)
        self.assertEqual(self.owner.claimed, {self.expected.issue_id})

    async def test_already_unpaused_defers_to_scheduler_without_replaying(self):
        self.broker._owner.return_value = (self.owner, asyncio.get_running_loop())
        self.paused.remove('UIF')
        self.assertEqual((await self.assess(self.expected)).disposition, 'normal-scheduler')
        self.assertEqual(self.pool.method_calls, [unittest.mock.call.is_paused('UIF')])

    async def test_bad_probe_and_changed_checkpoint_refused(self):
        self.broker._owner.return_value = (self.owner, asyncio.get_running_loop())
        self.capture['probe']['outcome'] = 'failed'
        with self.assertRaisesRegex(Hold, 'probe'):
            await self.assess(self.expected)
        self.capture['probe']['outcome'] = 'passed'
        self.saved.return_value = b'{}'
        with self.assertRaisesRegex(Hold, 'checkpoint_changed'):
            await self.assess(self.expected)
        self.pool.is_paused.assert_not_called()

    async def test_owner_attempt_or_seal_change_refused(self):
        self.broker._owner.return_value = (self.owner, asyncio.get_running_loop())
        async def drift(*_):
            self.owner.running[self.expected.issue_id] = NS(**vars(self.attempt))
            return self.capture
        self.observe.side_effect = drift
        with self.assertRaisesRegex(Hold, 'original'):
            await self.assess(self.expected)
        self.owner.running[self.expected.issue_id] = self.attempt
        self.fence.permits_restore.return_value = False
        with self.assertRaisesRegex(Hold, 'seal'):
            await self.assess(self.expected)
        self.pool.is_paused.assert_not_called()

    async def test_expired_lease_refused_before_evidence(self):
        self.broker._owner.return_value = (self.owner, asyncio.get_running_loop())
        self.f.clock.return_value = self.f.claim.lease.expires_at
        with self.assertRaisesRegex(Hold, 'exact_original'):
            await self.assess(self.expected)
        self.observe.assert_not_awaited()

    def guard(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.broker._owner.return_value = (self.owner, asyncio.get_running_loop())
        self.pool.resume.side_effect = self.paused.discard
        def launch():
            class Manager:
                def pause(_, project_name):
                    self.paused.add(project_name)
                def resume(_, project_name):
                    self.paused.discard(project_name)
                def toggle(_, project_name):
                    self.paused.symmetric_difference_update([project_name])
            guard = mod.RestartPause(self.root, self.assess, self.root)
            guard.install(Manager)
            return guard, Manager()
        b = self.f.proof.candidate.binding
        key = digest(dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256,
                          repository=b.repo, run=b.run, candidate=b.candidate))
        (self.root/('deployment-' + key + '.json')).touch()
        return launch

    async def test_matching_enabled_predecessor_can_resume_only_uif_once(self):
        launch = self.guard()
        predecessor, _ = launch()
        predecessor.remember(self.expected)
        successor, _ = launch()
        successor.restored(self.expected, self.owner, self.f.proof)
        await successor.pending[self.expected]
        self.pool.resume.assert_called_once_with('UIF')
        self.assertEqual(self.paused, {'ANQR','OffMenu','CircularQuay','CIX','Cloud'})
        self.paused.add('UIF')
        successor.restored(self.expected, self.owner, self.f.proof)
        self.assertFalse(successor.pending)

    async def test_operator_pause_overrides_recovery_even_during_assessment(self):
        launch = self.guard()
        prior, _ = launch()
        prior.remember(self.expected)
        guard, manager = launch()
        async def pause(*args):
            manager.pause('UIF')
            return self.capture
        self.observe.side_effect = pause
        guard.restored(self.expected, self.owner, self.f.proof)
        await guard.pending[self.expected]
        self.observe.assert_awaited_once()
        self.pool.resume.assert_not_called()
        self.assertIn('UIF', self.paused)

    async def test_no_maintenance_pause_or_changed_checkpoint_never_wakes(self):
        launch = self.guard()
        guard, manager = launch()
        guard.restored(self.expected, self.owner, self.f.proof)
        guard.remember(replace(self.expected, checkpoint_sha256='d'*64))
        guard.restored(self.expected, self.owner, self.f.proof)
        self.assertFalse(guard.pending)
        self.pool.resume.assert_not_called()
