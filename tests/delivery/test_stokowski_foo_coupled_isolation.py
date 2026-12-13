from contextlib import nullcontext
from dataclasses import replace
import json
from unittest import TestCase
from unittest.mock import patch, Mock

import test_stokowski_foo_isolation_transaction as transaction
from uif import stokowski_foo_coupled_isolation as coupled
from uif.handoff_store import digest, Hold
from uif.stokowski_foo_isolation_artifacts import IsolationArtifacts


class IntegratedInstallerTests(TestCase):
    stop = transaction.IsolationTransactionTests.stop
    effect = transaction.IsolationTransactionTests.effect
    switch = transaction.IsolationTransactionTests.switch
    restore = transaction.IsolationTransactionTests.restore

    def setUp(self):
        transaction.IsolationTransactionTests.setUp(self)
        self.effective = []
        self.enterContext(patch.object(coupled, 'protected_record',
            side_effect=lambda path:json.loads(path.read_bytes())))
        self.ops = dict(self.bindings, **self.ports)
        self.ops['artifacts'] = IsolationArtifacts(self.ops.pop('verify_reviewed_packages'),
            lambda intent, original, direction:self.effective.append(direction) is None)
        self.ops.update(read_reservations=lambda:self.current.reservations,
            read_pre_stop=lambda d:self.evidence, read_successor_invocation=lambda:'forward',
            quiesce_effects=lambda *args:nullcontext(lambda:self.excluded), stop=self.stop,
            observe_stop=lambda op,d,pin:self.receipts.get((d,pin)),
            verify_persistent_exclusion=lambda *args:self.persistent, switch=self.switch, restore=self.restore,
            observe_start=lambda op,d,pin:self.start_receipts.get((d,pin)))

    def test_bind_before_issuance_stop_switch_and_inverse(self):
        path = self.directory/'intent.json'
        original = json.loads(path.read_bytes())
        path.unlink()
        owner = coupled.bind_coupled_isolation(**self.ops)
        self.assertEqual(owner.check(),digest(original))
        self.assertFalse(path.exists())
        self.assertEqual(owner.issue(),digest(original))
        with self.assertRaises(Hold):
            owner.issue()
        owner.preflight()
        self.assertEqual(self.calls,[])
        tx = owner.transaction
        tx.stop()
        tx.apply()
        self.evidence = replace(self.evidence,predecessor_invocation='forward',
            release_sha256=self.intent.successor_release_sha256,accounting_gap_sha256=None,
            accounting_baseline='e'*64,accounting_epoch='c'*64)
        tx.stop_for_rollback()
        tx.rollback()
        self.assertEqual(self.effective[-1],'inverse')
        self.assertEqual(self.switches,['forward','rollback'])
        self.assertEqual(tx.reconcile_rollback(),self.current)

    def test_original_can_only_be_reconciled_after_lost_reply(self):
        owner = coupled.bind_coupled_isolation(**self.ops)
        owner.transaction.stop()
        self.start_lost = True
        with self.assertRaises(TimeoutError):
            owner.transaction.apply()
        after = coupled.bind_coupled_isolation(**self.ops)
        with self.assertRaises(Hold):
            after.transaction.apply()
        self.assertEqual(after.transaction.reconcile_apply(),self.current)
        self.assertEqual(self.switches,['forward'])

    def test_changed_custody_before_stop_or_unreviewed_package_holds(self):
        ports = self.ops
        for change in (dict(read_reservations=lambda:()), dict(
                artifacts=IsolationArtifacts(lambda *a:False,lambda *a:True)),
                dict(artifacts=IsolationArtifacts(lambda *a:True,lambda *a:False))):
            with self.assertRaises(Hold):
                coupled.bind_coupled_isolation(**(ports|change)).transaction.stop()
            self.assertFalse(self.calls)
            self.assertFalse(self.barrier.sealed_value)

    def test_mismatched_journals_or_changed_second_inventory_refuse(self):
        args = dict(authority_path='/authority',authority_sha256='a'*64,observe_authority=Mock(),
            journal_owners_path='/owners',journal_owners_sha256='b'*64,owner_readers=(),
            installation_sha256='c'*64,verify_installer_exclusion=lambda:True)
        row = self.current.reservations[0]
        journals = ((row.fence_sha256,row.journals_sha256,row.replay_fence_sha256),)
        with patch.object(coupled,'bind_foo_held_authority_readback',return_value=lambda:(
                    (row.fence_sha256,row.claim_sha256),)), \
             patch.object(coupled,'bind_foo_held_journal_owners',return_value=Mock(
                    side_effect=[journals,journals,journals,(),(('x','y','z'),)])):
            observe = coupled.bind_installer_reservations(**args)
            self.assertEqual(observe(),self.current.reservations)
            for _ in range(2):
                with self.assertRaises(Hold):
                    observe()
