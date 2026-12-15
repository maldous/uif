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

    def test_elapsed_postflight_does_not_create_a_second_startup_decision(self):
        now = [101]
        def effective(intent, original, direction):
            if direction == 'forward':
                now[0] = 115
            return True
        self.ops.update(clock=lambda:now[0],
            artifacts=IsolationArtifacts(lambda *args:True,effective))
        tx = coupled.bind_coupled_isolation(**self.ops).transaction
        tx.stop()
        self.assertEqual(tx.apply(), self.current)
        self.assertEqual(self.switches,['forward'])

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

    def resume_owner(self, real_lock=False, activity=None):
        from uif.stokowski_foo_held_installer import SuccessorControl
        from uif.stokowski_foo_writer_barrier import SuccessorSendReadback
        from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
        self.resume_calls, self.resume_receipts = [], {}
        self.resume_lost = False
        self.admitted = False
        if real_lock:
            from test_stokowski_foo_writer_barrier import owner_directory
            self.barrier = owner_directory(self, self.directory.parent/'writer', self.intent)
            for direction in ('forward', 'rollback'):
                self.bindings[direction+'_owners'].binding.barrier = self.barrier
        else:
            self.barrier.successor_entered = lambda:self.admitted
        def activate(intent, manifest, selection, *, expected_projects, read_successor, verify_exclusion):
            self.assertTrue(verify_exclusion())
            first = read_successor()
            self.assertEqual(read_successor(), first)
            self.admitted = True
            return first
        if not real_lock:
            self.barrier.activate_successor = activate
        def resume(intent, manifest, entry):
            self.assertTrue((self.directory/'held-resume.json').exists())
            self.resume_calls.append(entry)
            self.current = replace(self.current, paused_projects=tuple(p for p in self.projects if p!='UIF'))
            self.resume_receipts[entry] = dict(operation_sha256=intent.operation_sha256,
                entry_sha256=entry, invocation=self.current.invocation, project='UIF',
                selection_sha256='a'*64, accounting_epoch=self.current.accounting_epoch, user_stop=False)
            if self.resume_lost:
                raise TimeoutError
        def successor():
            return SuccessorSendReadback(self.intent.operation_sha256,'a'*64,
                self.intent.successor_release_sha256,ControlProcessIdentity(123,self.current.invocation),
                self.current.paused_projects,self.current.reservations)
        control = self.control = SuccessorControl('f'*64,lambda *a:True,resume,
            lambda op,entry:self.resume_receipts.get(entry),successor,activity if activity is not None else lambda:self.current)
        (self.directory/'intent.json').unlink()  # Discard the unentered fixture only.
        owner = coupled.bind_coupled_isolation(**self.ops, successor_control=control)
        owner.issue()
        owner.transaction.stop()
        self.preentry_observe = Mock(side_effect=lambda:self.current)
        self.enterContext(patch.object(coupled, 'bind_foo_isolated_startup_reads',
                          return_value=(Mock(), self.preentry_observe)))
        owner.transaction.apply()
        self.current = replace(self.current,invocation='f'*32,
                               retained_projection_sha256='9'*64,settlements_sha256='8'*64)
        for receipt in self.start_receipts.values():
            receipt['invocation'] = 'f'*32
        return owner

    def test_event_refusal_after_resume_entry_preserves_original(self):
        activity = Mock(side_effect=lambda:self.current)
        owner = self.resume_owner(real_lock=True, activity=activity)
        # The event read is only reached after the retained resume original is
        # published. A refusal cannot resend it or enter the successor.
        activity.side_effect = Hold('activity_held')
        with self.assertRaisesRegex(Hold, 'activity_held'):
            owner.resume()
        entry = self.directory/'held-resume.json'
        prior = entry.read_bytes()
        pin = digest(json.loads(prior))
        self.assertEqual(activity.call_count, 1)
        activity.side_effect = None
        activity.return_value = self.current
        self.assertEqual(owner.inspect_resume_activity(pin), self.current)
        with self.assertRaisesRegex(Hold, 'resume_replay'):
            owner.resume()
        self.assertEqual(self.resume_calls, [])
        self.assertFalse(self.barrier.successor_entered())
        self.assertEqual(entry.read_bytes(), prior)

    def test_current_apply_uses_preentry_reader_before_resume_original_exists(self):
        # The event client authenticates against held-resume.json, which is
        # deliberately absent during the post-switch confirmation.  The
        # pre-entry reader is therefore the only valid read in this order.
        activity = Mock(side_effect=lambda:replace(self.current, observed_at=1))
        self.resume_owner(activity=activity)
        self.preentry_observe.assert_called_once_with()
        activity.assert_not_called()
        self.assertFalse((self.directory/'held-resume.json').exists())
        self.assertEqual(self.switches, ['forward'])

    def test_delayed_event_uses_actual_activity_not_age_for_refusal(self):
        activity = Mock(side_effect=lambda:replace(self.current, observed_at=1, active_writes=1))
        owner = self.resume_owner(real_lock=True, activity=activity)
        with self.assertLogs('uif.native.observation', level='INFO') as logs:
            with self.assertRaisesRegex(Hold, 'foo_coupled_isolation_resume_activity'):
                owner.resume()
        events = [json.loads(r.getMessage()) for r in logs.records]
        self.assertTrue(any(e.get('reason') == 'activity_writes'
                            and e.get('operation') == self.intent.operation_sha256 for e in events))
        self.assertFalse(self.resume_calls)
        self.assertFalse(self.barrier.successor_entered())
        self.assertTrue((self.directory/'held-resume.json').exists())

    def test_delayed_authenticated_event_and_ack_complete_once(self):
        activity = Mock(side_effect=lambda:replace(self.current, observed_at=1))
        owner = self.resume_owner(real_lock=True, activity=activity)
        owner.resume()
        self.assertEqual(len(self.resume_calls), 1)
        self.assertTrue(self.barrier.successor_entered())
        self.assertGreaterEqual(activity.call_count, 2)

    def test_activity_read_does_not_authorize_resend_after_submitted_action(self):
        owner = self.resume_owner(real_lock=True)
        self.resume_lost = True
        with self.assertRaises(TimeoutError):
            owner.resume()
        self.current = replace(self.current, paused_projects=self.projects)
        pin, = self.resume_calls
        self.assertEqual(owner.inspect_resume_activity(pin), self.current)
        with self.assertRaisesRegex(Hold, 'resume_replay'):
            owner.resume()
        self.assertFalse(self.barrier.successor_entered())
        self.assertEqual(self.resume_calls, [pin])

    def test_resume_with_real_writer_lock_and_immutable_admission(self):
        owner = self.resume_owner(real_lock=True)
        owner.resume()
        self.assertTrue(self.barrier.successor_entered())
        self.assertTrue(self.barrier.sealed(self.intent, self.bindings['manifest_sha256']))
        self.assertEqual(len(self.resume_calls), 1)
        owner.reconcile_resume()
        self.assertEqual(len(self.resume_calls), 1)

    def test_substituted_control_cannot_resume_or_reconstruct(self):
        self.resume_owner()
        original = json.loads((self.directory/'intent.json').read_bytes())
        self.assertEqual(original['successor_control_sha256'], self.control.enrollment_sha256)
        other = replace(self.control, enrollment_sha256='6'*64)
        with self.assertRaises(Hold):
            coupled.bind_coupled_isolation(**self.ops, successor_control=other).resume()
        with self.assertRaises(Hold):
            coupled.bind_coupled_isolation_resume(artifacts=self.ops['artifacts'],
                **self.bindings, expected_original_sha256=digest(original),
                read_reservations=self.ops['read_reservations'],
                verify_installer_exclusion=self.ops['verify_installer_exclusion'],
                verify_persistent_exclusion=self.ops['verify_persistent_exclusion'],
                successor_control=other,clock=self.ops['clock'])
        self.assertFalse(self.resume_calls)

    def test_resume_only_uif_after_postflight_preserves_all_originals(self):
        owner = self.resume_owner()
        before = {p.name:p.read_bytes() for p in self.directory.iterdir()}
        result = owner.resume()
        self.assertEqual(result.paused_projects,tuple(p for p in self.projects if p!='UIF'))
        self.assertTrue(self.admitted)
        self.assertEqual(len(self.resume_calls),1)
        for name, raw in before.items():
            self.assertEqual((self.directory/name).read_bytes(),raw)
        with self.assertRaisesRegex(Hold,'replay'):
            owner.resume()
        with self.assertRaises(Hold):
            owner.transaction.stop_for_rollback()
        self.assertEqual(len(self.resume_calls),1)

    def test_lost_resume_ack_reconstructed_read_only_without_paused_binders(self):
        owner = self.resume_owner()
        self.resume_lost = True
        with self.assertRaises(TimeoutError):
            owner.resume()
        self.assertFalse(self.admitted)
        original = json.loads((self.directory/'intent.json').read_bytes())
        reader = coupled.bind_coupled_isolation_resume(artifacts=self.ops['artifacts'],
            **self.bindings, expected_original_sha256=digest(original),
            read_reservations=self.ops['read_reservations'],
            verify_installer_exclusion=self.ops['verify_installer_exclusion'],
            verify_persistent_exclusion=self.ops['verify_persistent_exclusion'],
            successor_control=self.control,clock=self.ops['clock'])
        self.assertEqual(reader.reconcile_resume().identity.invocation,'f'*32)
        self.assertTrue(self.admitted)
        with self.assertRaisesRegex(Hold,'recovery_only'):
            reader.resume()
        self.assertEqual(len(self.resume_calls),1)

    def test_resume_refuses_unreviewed_or_changed_preservation_before_effect(self):
        owner = self.resume_owner()
        self.current = replace(self.current,epoch_live_effects=1)
        with self.assertRaises(Hold):
            owner.resume()
        self.assertFalse((self.directory/'held-resume.json').exists())
        self.assertFalse(self.resume_calls)
        self.current = replace(self.current,epoch_live_effects=0)
        self.packages = False
        with self.assertRaises(Hold):
            owner.resume()
        self.assertFalse(self.resume_calls)

    def test_resume_readback_refuses_other_lane_open_or_epoch_drift(self):
        owner = self.resume_owner()
        self.resume_lost = True
        with self.assertRaises(TimeoutError):
            owner.resume()
        self.current = replace(self.current,paused_projects=('CIX',))
        with self.assertRaisesRegex(Hold,'unverified'):
            owner.reconcile_resume()
        self.current = replace(self.current,paused_projects=tuple(p for p in self.projects if p!='UIF'),
                               accounting_epoch='0'*64)
        with self.assertRaises(Hold):
            owner.reconcile_resume()
        self.assertFalse(self.admitted)
        self.assertEqual(len(self.resume_calls),1)

    def test_missing_resume_receipt_never_admits_or_resends(self):
        owner = self.resume_owner()
        self.resume_lost = True
        with self.assertRaises(TimeoutError):
            owner.resume()
        self.resume_receipts.clear()
        with self.assertRaisesRegex(Hold,'unverified'):
            owner.reconcile_resume()
        with self.assertRaisesRegex(Hold,'replay'):
            owner.resume()
        self.assertFalse(self.admitted)
        self.assertEqual(len(self.resume_calls),1)

    def test_resume_control_cannot_alias_stop_effect(self):
        self.resume_owner()
        with self.assertRaisesRegex(Hold,'control_ports'):
            coupled.bind_coupled_isolation(**self.ops,
                successor_control=replace(self.control, observe_resume=self.control.read_successor))
        aliased = replace(self.control,resume_uif=self.stop)
        before = list(self.calls)
        with self.assertRaisesRegex(Hold,'ports'):
            coupled.bind_coupled_isolation(**self.ops,successor_control=aliased)
        self.assertEqual(self.calls,before)
        self.assertFalse(self.resume_calls)
