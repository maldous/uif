"""Exercise slot drain on a synthetic sealed publication, without a service restart."""
from dataclasses import replace
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock
import test_stokowski_foo_publish_restart as restart
from uif.handoff_store import Hold, wire
from uif.stokowski_foo_quiesce_owner import Quiesce, quiesce_verified_worker
from uif.stokowski_foo_restarted_publish_transport import _request, _parse, _QUIESCE, _RESTORE


class QuiesceTests(unittest.TestCase):
    def setUp(self):
        fixture = restart.Restart()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        self.proof, self.fence = fixture.proof, fixture.fence
        self.fence.seal(fixture.intent, self.proof)
        self.request = Quiesce.from_intent(fixture.intent, self.proof)
        self.key = key = self.request.issue_id
        self.peers = {'p1','p2','p3','p4','p5'}
        paused = set(self.peers)
        slots = {key}
        self.task = Mock(**{'done.return_value': True, 'cancelled.return_value': False,
                            'exception.return_value': None})
        def snapshot():
            return dict(global_running=len(slots), projects=[
                dict(name=n, running=int(n=='UIF' and key in slots)) for n in self.peers | {'UIF'}])
        self.attempt = NS(status='settling', settlement_record=dict(fixture.record, event='complete'))
        self.owner = NS(project_name='UIF', pool=NS(snapshot=snapshot, pause=paused.add,
            is_paused=paused.__contains__), _tasks={key:self.task}, running={key:self.attempt},
            claimed={key}, _slot_held=slots, _release_slot=Mock(side_effect=slots.remove),
            _pending_gates={}, _issue_current_state={key:'publish'}, _issue_state_runs={key:self.request.run})

    def drain(self):
        quiesce_verified_worker(self.owner, self.attempt, self.request, self.proof, self.fence)

    def test_repeated_read_keeps_one_claim_and_one_slot_return(self):
        self.drain()
        self.drain()
        self.owner._release_slot.assert_called_once_with(self.key)
        self.assertEqual(self.owner.claimed, {self.key})
        self.assertIs(self.owner.running[self.key], self.attempt)
        self.assertTrue(all(self.owner.pool.is_paused(p) for p in self.peers | {'UIF'}))

    def test_still_executing_or_foreign_seal_refused(self):
        self.task.done.return_value = False
        with self.assertRaises(Hold):
            self.drain()
        self.task.done.return_value = True
        self.request = replace(self.request, intent_sha256='0'*64)
        with self.assertRaises(Hold):
            self.drain()
        self.owner._release_slot.assert_not_called()
        self.assertFalse(self.owner.pool.is_paused('UIF'))

    def test_peers_and_historical_attempt_untouched(self):
        self.peers.remove('p1')
        with self.assertRaises(Hold):
            self.drain()
        self.peers.add('p1')
        self.attempt.settlement_record['attempted'] = True
        with self.assertRaises(Hold):
            self.drain()
        self.owner._release_slot.assert_not_called()

    def test_failed_author_with_no_worker_cannot_use_sealed_publish_drain(self):
        self.attempt.status = 'failed'
        self.attempt.settlement_record = {}
        self.owner._issue_current_state[self.key] = 'investigate'
        self.owner._tasks.clear()
        with self.assertRaisesRegex(Hold, 'foo_quiesce_custody'):
            self.drain()
        self.owner._release_slot.assert_not_called()
        self.assertEqual(self.owner.pool.snapshot()['global_running'], 1)
        self.assertEqual(self.owner.claimed, {self.key})
        self.assertIs(self.owner.running[self.key], self.attempt)
        self.assertEqual(self.attempt.status, 'failed')
        self.assertFalse(self.owner.pool.is_paused('UIF'))

    def test_restore_and_quiesce_are_distinct_wire_requests(self):
        pin = self.proof.installation_sha256
        raw = wire(_request(pin, self.request, _QUIESCE))
        self.assertEqual(_parse(raw, pin, _QUIESCE), self.request)
        with self.assertRaises(Hold):
            _parse(raw, pin, _RESTORE)

    def test_pinned_core_releases_execution_slot_but_retains_settlement(self):
        import os
        from pathlib import Path
        from hashlib import sha256
        core = os.environ.get('UIF_FULL_NATIVE_CORE')
        if not core:
            self.skipTest('requires pinned Core')
        from stokowski import orchestrator
        from stokowski.pool import ConcurrencyPool
        implementation = Path(orchestrator.__file__).resolve()
        self.assertEqual(implementation, Path(core).resolve() / 'stokowski/orchestrator.py')
        self.assertEqual(sha256(implementation.read_bytes()).hexdigest(),
                         '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352')
        pool = ConcurrencyPool(global_cap=1, per_project_caps={'UIF':1})
        for project in self.peers:
            pool.pause(project)
        real = orchestrator.Orchestrator(Path(core)/'unused-synthetic.yaml', 'UIF', pool=pool)
        self.assertTrue(real._claim_slot(self.key))
        for name in ('running','claimed','_tasks','_issue_current_state','_issue_state_runs'):
            setattr(real, name, getattr(self.owner, name))
        self.owner = real
        self.assertEqual(pool.project_running('UIF'), 1)
        self.drain()
        self.drain()
        self.assertEqual(pool.project_running('UIF'), 0)
        self.assertTrue(pool.is_paused('UIF'))
        self.assertIn(self.key, real.claimed)
        self.assertIs(real.running[self.key], self.attempt)
