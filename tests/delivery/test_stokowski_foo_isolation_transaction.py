"""Offline composition boundaries with real one-use files and issuer actions."""
from dataclasses import asdict, replace
from functools import partial
import json
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_foo_isolation_issuer as issuer_fixtures
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldReadback, HeldReservation, custody_sha256
from uif.stokowski_foo_isolation_transaction import bind_foo_isolation_transaction


class IsolationTransactionTests(TestCase):
    stop = issuer_fixtures.IsolationIssuerTests.stop
    bind_stop = issuer_fixtures.IsolationIssuerTests.bind

    def setUp(self):
        issuer_fixtures.IsolationIssuerTests.setUp(self)
        reservation = HeldReservation('1'*64,'2'*64,'3'*64,'4'*64)
        self.current = HeldReadback('1'*64,'2'*64,'old',100,self.projects,0,0,(reservation,),
                                   None,None,None,None)
        self.intent = replace(self.intent, custody_sha256=custody_sha256(self.current))
        self.bindings['intent'] = self.intent
        self.evidence = replace(self.evidence, custody_sha256=self.intent.custody_sha256)
        path = self.directory/'intent.json'
        original = json.loads(path.read_bytes())
        original['held_intent_sha256'] = digest(asdict(self.intent))
        path.write_bytes(wire(original))
        for direction in ('forward','rollback'):
            self.bindings[direction+'_owners'].binding.row['selection_sha256'] = ('a' if direction=='forward' else 'b')*64
        self.start_receipts, self.switches = {}, []
        self.start_lost = False
        self.start_missing = False
        self.enterContext(patch('uif.stokowski_foo_isolation_transaction.os.getresuid', return_value=(0,0,0)))
        self.enterContext(patch('uif.stokowski_foo_isolation_transaction.protected_record',
                                side_effect=lambda path: json.loads(path.read_bytes())))
        self.enterContext(patch('uif.stokowski_foo_isolation_transaction.bind_foo_isolated_startup_reads',
                                side_effect=lambda **kw: (lambda: 'cold', lambda: self.current)))

    def effect(self, direction, intent, manifest, pin, serve):
        self.assertEqual(serve(), 'cold')
        path = self.directory/('held-switch-'+direction+'.json')
        record = json.loads(path.read_bytes())
        self.assertEqual(digest(record), pin)
        self.switches.append(direction)
        invocation = 'forward' if direction == 'forward' else 'inverse'
        self.current = replace(self.current, invocation=invocation,
            release_sha256=record['release_sha256'], accounting_epoch=('c' if direction=='forward' else 'd')*64,
            accounting_baseline='e'*64, epoch_model_calls=0, epoch_live_effects=0)
        if not self.start_missing:
            self.start_receipts[direction,pin] = dict(operation_sha256=intent.operation_sha256,
                direction=direction, entry_sha256=pin, invocation=invocation,
                **{key:record[key] for key in ('release_sha256','selection_sha256','binding_sha256',
                    'checkpoint_sha256','stop_entry_sha256','stop_receipt_sha256')})
        self.saved_server = serve
        if self.start_lost:
            raise TimeoutError

    def switch(self, *args):
        self.effect('forward', *args)

    def restore(self, *args):
        self.effect('rollback', *args)

    def transaction(self, **overrides):
        arguments = dict(**self.bindings, **self.ports,
            isolation_installer=self.bind_stop(), verify_persistent_exclusion=lambda *a: self.persistent,
            switch=self.switch, restore=self.restore,
            observe_start=lambda op,d,p: self.start_receipts.get((d,p)))
        return bind_foo_isolation_transaction(**(arguments | overrides))

    def test_lost_both_direction_replies_only_reconcile_after_reconstruction(self):
        self.transaction().stop()
        self.start_lost = True
        with self.assertRaises(TimeoutError):
            self.transaction().apply()
        self.assertEqual(self.transaction().reconcile_apply().invocation, 'forward')
        with self.assertRaisesRegex(Hold, 'replay'):
            self.transaction().apply()
        with self.assertRaises(Hold):
            self.saved_server()
        self.evidence = replace(self.evidence, predecessor_invocation='forward', release_sha256='3'*64,
            accounting_epoch='c'*64, accounting_baseline='e'*64, accounting_gap_sha256=None)
        self.transaction().stop_for_rollback()
        with self.assertRaises(TimeoutError):
            self.transaction().rollback()
        self.assertEqual(self.transaction().reconcile_rollback().invocation, 'inverse')
        with self.assertRaisesRegex(Hold, 'replay'):
            self.transaction().rollback()
        self.assertEqual(self.switches, ['forward','rollback'])

    def test_missing_original_stop_refuses_before_switch_entry(self):
        with self.assertRaises(Hold):
            self.transaction().apply()
        self.assertFalse((self.directory/'held-switch-forward.json').exists())
        self.assertEqual(self.switches, [])

    def test_continue_placed_refuses_without_service_stop_and_never_calls_switch(self):
        self.transaction().stop()
        self.transaction().apply()
        called=[]
        tx=self.transaction(continue_placed=lambda *args: called.append(args))
        with self.assertRaisesRegex(Hold,'continue_scope'):
            tx.continue_placed()
        self.assertEqual(called,[])
        self.assertEqual(self.switches,['forward'])

    def test_repair_uses_group_start_action_without_terminal(self):
        self.transaction().stop(); self.transaction().apply()
        (self.directory/'service-group-stop-forward.json').write_bytes(b'{}')
        action={'action':'existing'}
        (self.directory/'service-group-start-forward.json').write_bytes(wire(action))
        repair=type('Repair',(),{'group_start_sha256':digest(action),'verify':lambda self:True})()
        called=[]
        def continued(*args):
            called.append(args); self.effect('forward',*args)
        tx=self.transaction(continue_placed=continued,repair=repair)
        self.assertEqual(tx.continue_placed().invocation,'forward')
        self.assertEqual(len(called),1)

    def test_first_start_after_placement_and_lost_response(self):
        self.transaction().stop()
        def placed(*args):
            (self.directory/'service-group-stop-forward.json').write_bytes(wire({}))
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            self.transaction(switch=placed).apply()
        pin = (self.directory/'held-switch-forward.json').read_bytes()
        def start(*args):
            (self.directory/'service-group-start-forward.json').write_bytes(wire({}))
            self.effect('forward',*args)
        tx = self.transaction(continue_placed=start)
        self.start_lost = True
        with self.assertRaises(TimeoutError):
            tx.continue_placed()
        with self.assertRaises(Hold):
            self.saved_server()
        with self.assertRaisesRegex(Hold,'continue_scope'):
            tx.continue_placed()
        self.assertEqual(tx.reconcile_apply().invocation,'forward')
        self.assertEqual(self.switches,['forward'])
        self.assertEqual((self.directory/'held-switch-forward.json').read_bytes(),pin)
        with self.assertRaises(Hold):
            self.transaction(continue_placed=self.switch)

    def test_slow_consistent_start_observation_is_accepted_by_read_bounds(self):
        self.current = replace(self.current, observed_at=100)
        self.transaction().stop()
        stamp = [100]
        observations = iter((100, 145))
        def observe():
            stamp[0] = next(observations)
            return replace(self.current, observed_at=stamp[0])
        with patch('uif.stokowski_foo_isolation_transaction.bind_foo_isolated_startup_reads',
                   return_value=(lambda:'cold', observe)):
            self.assertEqual(self.transaction(clock=lambda: stamp[0],
                                              read_project_inventory=lambda: replace(self.inventory, observed_at=stamp[0])).apply(),
                             replace(self.current, invocation='forward', observed_at=145))
        self.assertEqual(self.switches, ['forward'])

    def test_cached_start_observation_does_not_accept_or_replay_switch(self):
        self.current = replace(self.current, observed_at=1)
        self.transaction().stop()
        with self.assertRaisesRegex(Hold, 'preservation'):
            self.transaction().apply()
        # The start effect has an original before its readback; stale evidence
        # cannot accept it or permit a second start.
        self.assertEqual(self.switches, ['forward'])
        with self.assertRaises(Hold):
            self.transaction().apply()
        self.assertEqual(self.switches, ['forward'])

    def test_unknown_start_cannot_retry_switch_or_stop_inverse(self):
        self.transaction().stop()
        self.start_missing = True
        with self.assertRaisesRegex(Hold, 'start'):
            self.transaction().apply()
        with self.assertRaisesRegex(Hold, 'start'):
            self.transaction().stop_for_rollback()
        with self.assertRaisesRegex(Hold, 'replay'):
            self.transaction().apply()
        self.assertEqual(self.switches, ['forward'])

    def test_changed_preservation_or_selection_refuses_reconciliation(self):
        self.transaction().stop()
        self.transaction().apply()
        self.current = replace(self.current, active_workers=1)
        with self.assertRaisesRegex(Hold, 'preservation'):
            self.transaction().reconcile_apply()
        self.current = replace(self.current, active_workers=0)
        receipt = next(iter(self.start_receipts.values()))
        receipt['selection_sha256'] = '0'*64
        with self.assertRaisesRegex(Hold, 'start'):
            self.transaction().reconcile_apply()
        self.assertEqual(self.switches, ['forward'])

    def test_reopened_persistent_exclusion_blocks_effect_and_readback(self):
        self.transaction().stop()
        self.persistent = False
        with self.assertRaisesRegex(Hold, 'persistent_exclusion'):
            self.transaction().apply()
        self.assertFalse((self.directory/'held-switch-forward.json').exists())
        self.persistent = True
        self.transaction().apply()
        self.persistent = False
        with self.assertRaisesRegex(Hold, 'persistent_exclusion'):
            self.transaction().reconcile_apply()
        self.assertEqual(self.switches, ['forward'])

    def test_effect_alias_rejected_before_reader(self):
        for reader in ('verify_installer_exclusion','verify_reviewed_packages','observe_start',
                       'read_project_inventory','verify_persistent_exclusion','clock'):
            with self.subTest(reader=reader), self.assertRaisesRegex(Hold,'ports'):
                self.transaction(**{reader:partial(self.switch)})
        self.assertEqual(self.switches, [])

    def test_foreign_installer_rejected_before_any_stop_capability_runs(self):
        foreign = self.bind_stop(manifest_sha256='0'*64)
        with self.assertRaisesRegex(Hold, 'misbinding'):
            self.transaction(isolation_installer=foreign)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.switches, [])
        self.assertFalse(self.barrier.sealed_value)
        self.assertFalse((self.directory/'held-apply.json').exists())

    def test_selection_binding_drift_refused_before_stop(self):
        transaction = self.transaction()
        self.bindings['forward_owners'].binding.row['selection_sha256'] = '0'*64
        with self.assertRaisesRegex(Hold, 'misbinding'):
            transaction.stop()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.barrier.sealed_value)

    def test_inventory_enrollment_drift_refused_before_stop(self):
        transaction = self.transaction()
        self.inventory = replace(self.inventory, enrollment_sha256='0'*64)
        with self.assertRaisesRegex(Hold, 'misbinding'):
            transaction.stop()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.barrier.sealed_value)
