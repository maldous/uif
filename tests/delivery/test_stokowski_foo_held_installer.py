"""Offline coupled switch and recovery, with real private files and SQLite."""
from contextlib import nullcontext
from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_stokowski_foo_held_authority_readback as fixtures
from test_stokowski_foo_held_native_original import native_pair, spec as native_spec
from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_cutover import (
    HeldCutoverIntent, HeldOverlayIntent, HeldReadback, HeldReservation, custody_sha256,
)
from uif.stokowski_foo_held_installer import bind_foo_held_installer
from uif import stokowski_foo_held_installer as installer
from uif.stokowski_foo_held_journal_readback import bind_foo_held_native_journal_readback
from uif.stokowski_foo_held_journal_owners import HeldJournalOwnerObservation, HeldJournalOwnerRow


@skipIf(os.geteuid() == 0, 'journal reader requires the enrolled non-root identity')
class HeldInstallerTests(TestCase):
    def setUp(self):
        db = self.db = fixtures.HeldAuthorityTests()
        db.setUp()
        self.addCleanup(db.doCleanups)
        self.root = db.path.parent.resolve()
        self.operation = self.root / 'operation'
        self.operation.mkdir(mode=0o700)
        self.original = dict(operation=self.operation.name, manifest='7'*64)
        self.enterContext(patch('uif.stokowski_foo_held_installer.protected_record',
                                side_effect=lambda _: dict(self.original)))
        self.live = self.root / 'selected'
        self.live.write_bytes(b'previous')
        self.images = {sha256(b).hexdigest(): b for b in (b'previous', b'next')}
        previous, successor = self.images
        self.locked = self.artifacts = True
        self.lost = self.missing = False
        self.calls, self.receipts = [], {}
        self.projects = ('ANQR', 'CIX', 'CQ', 'Cloud', 'OffMenu', 'UIF')
        installation = db.manifest['installation_sha256']
        fence, claim = db.observe()[0]
        author = fixtures.stopped.StoppedAuthorTest()
        author.setUp()
        self.addCleanup(author.doCleanups)
        journal, replay = native_pair(self.root, author)
        self.admission = author.retained
        self.marker = next(replay.iterdir())
        spec = dict(fence_sha256=fence, journal=native_spec(journal), replay=native_spec(replay))
        enrollment = dict(schema='uif.foo-held-journal-enrollment/1', installation_sha256=installation,
                          owner_uid=os.geteuid(), rows=[spec])
        module = 'uif.stokowski_foo_held_'
        self.enterContext(patch(module+'journal_readback.protected_record', return_value=enrollment))
        self.enterContext(patch(module+'authority_readback.protected_record', return_value=db.manifest))
        self.enterContext(patch(module+'authority_readback._files', side_effect=lambda p: p.stat().st_ino))
        self.journals = bind_foo_held_native_journal_readback(
            read_retained_admission=lambda *_: author.retained,
            enrollment_path=self.root/'journals.json', enrollment_sha256=digest(enrollment),
            installation_sha256=installation, verify_owner=lambda: True,
            verify_installer_exclusion=lambda: self.locked)
        self.current = HeldReadback(installation, previous, 'a'*32, 100, self.projects, 0, 0, (), 'a'*64, '4'*64, 7, 11)
        row = HeldReservation(fence, claim, digest(spec['journal']), digest(spec['replay']))
        self.intent = HeldCutoverIntent(installation, previous, successor, self.current.invocation,
            sha256(self.operation.name.encode()).hexdigest(), custody_sha256(replace(self.current, reservations=(row,))))
        self.original['held_intent_sha256'] = digest(asdict(self.intent))
        self.owner = self.bind()

    def bind(self, **overrides):
        kwargs = dict(intent=self.intent, expected_projects=self.projects, operation_directory=self.operation,
            manifest_sha256='7'*64, authority_path=self.root/'authority.json',
            authority_sha256=digest(self.db.manifest), observe_authority=lambda _: self.db.owner,
            read_journal_inventory=self.journals, read_activity=lambda: self.current,
            verify_installer_exclusion=lambda: self.locked, verify_artifacts=self.verify,
            observe_installer_original=lambda op, phase: self.receipts.get((op, phase)),
            quiesce_effects=lambda i, p: nullcontext(lambda: self.locked),
            switch=lambda *args: self.restart(False, *args), restore=lambda *args: self.restart(True, *args),
            clock=lambda: 100)
        return bind_foo_held_installer(**(kwargs | overrides))

    def test_accounted_resume_activity_uses_two_read_bound_observations(self):
        """A long consistent authenticated read is not an elapsed-time failure."""
        samples = iter((self.current,))
        ticks = iter((100.1, 145.9))
        self.assertIs(installer._fresh_readback(lambda: next(samples), clock=lambda: next(ticks),
                                                 refusal='foo_held_installer_return_stale'), self.current)
        repeated = iter((replace(self.current, observed_at=99),))
        ticks = iter((100, 100))
        with self.assertRaisesRegex(Hold, 'foo_held_installer_return_stale'):
            installer._fresh_readback(lambda: next(repeated), clock=lambda: next(ticks),
                                      refusal='foo_held_installer_return_stale')

    def multi_owner_binding(self):
        """Build a protected one-role enrollment from the existing Native port."""
        fence, claim = self.db.observe()[0]
        custody = dict(schema='uif.foo-held-journal-owners/1',
                       installation_sha256=self.intent.installation_sha256,
                       owners=[dict(role='native', owner_sha256='2' * 64,
                                    enrollment_sha256='3' * 64)],
                       fences=[dict(fence_sha256=fence, roles=['native'])])
        rows = tuple(HeldJournalOwnerRow(*row) for row in self.journals())
        reservation = HeldReservation(fence, claim, digest([('native', rows[0].journals_sha256)]),
                                      digest([('native', rows[0].replay_fence_sha256)]))
        self.intent = replace(self.intent, custody_sha256=custody_sha256(
            replace(self.current, reservations=(reservation,))))
        self.original['held_intent_sha256'] = digest(asdict(self.intent))
        observation = lambda: HeldJournalOwnerObservation('native', '2' * 64, '3' * 64, rows)
        return custody, dict(read_journal_inventory=None,
                             journal_owners_path=self.root/'journal-owners.json',
                             journal_owners_sha256=digest(custody),
                             journal_owner_readers=(observation,))

    def verify(self, intent, manifest, release):
        return (self.artifacts and manifest == '7'*64 and intent == self.intent
                and self.images[release] == self.live.read_bytes()
                and all(sha256(v).hexdigest() == k for k, v in self.images.items()))

    def restart(self, rollback, intent, manifest, previous, pin_record, serve=None):
        self.assertEqual(callable(serve), type(intent) is HeldOverlayIntent)
        phase = 'rollback-started' if rollback else 'successor-started'
        self.calls.append(phase)
        direction = 'rollback' if rollback else 'apply'
        self.assertTrue((self.operation / ('held-' + direction + '.json')).is_file())
        self.assertEqual(manifest, '7'*64)
        pin = intent.inverse_release if rollback else intent.successor_release_sha256
        barrier = dict(epoch=self.current.accounting_epoch, baseline=self.current.accounting_baseline,
                       entry_sha256=pin_record)
        self.live.write_bytes(self.images[pin])
        invocation = ('c' if rollback else 'b')*32
        self.current = replace(self.current, invocation=invocation, release_sha256=pin,
                               accounting_epoch=invocation * 2, accounting_baseline=digest(invocation),
                               epoch_live_effects=0, epoch_model_calls=0)
        if serve is not None and getattr(self, 'projected', None):
            self.current = replace(self.current, retained_projection_sha256=digest(dict(
                operation_sha256=intent.operation_sha256, invocation=invocation,
                project='UIF', failed_sha256=self.projected,
                retrying_sha256=self.retries_projected)))
        if not self.missing:
            self.receipts[intent.operation_sha256, phase] = dict(phase=phase, invocation=invocation, before_stop=barrier,
                operation_sha256=intent.operation_sha256, intent_sha256=digest(asdict(intent)))
        if self.lost:
            raise TimeoutError

    def test_lost_both_replies_readback_after_reconstruction_never_replays(self):
        before = self.owner.preflight()
        original = self.db.path.read_bytes()
        self.lost = True
        for action, read, expected in (('apply', 'reconcile_apply', b'next'),
                                        ('rollback', 'reconcile_rollback', b'previous')):
            with self.assertRaises(TimeoutError):
                getattr(self.bind(), action)()
            observed = getattr(self.bind(), read)()
            self.assertEqual(before.reservations, observed.reservations)
            self.assertEqual(self.live.read_bytes(), expected)
            self.assertEqual(self.db.path.read_bytes(), original)
            with self.assertRaisesRegex(Hold, 'replay'):
                getattr(self.bind(), action)()
        with self.assertRaisesRegex(Hold, 'replay'):
            self.bind().apply()
        self.assertEqual(self.calls, ['successor-started', 'rollback-started'])

    def test_both_cold_owners_restore_exact_failed_slot_across_lost_replies(self):
        try:
            from stokowski.orchestrator import Orchestrator
            from stokowski.pool import ConcurrencyPool
        except ModuleNotFoundError:
            self.skipTest('requires pinned Native Core')
        from uif.stokowski_cloudflare.retained_retry_holds import bind_retained_startup

        initial = self.owner.preflight()
        reservation, = initial.reservations
        failed = dict(issue_id=self.admission.assignment.scope.key.issue_id,
                      issue_identifier=self.admission.issue_identifier,
                      state_name='investigate', status='failed', session_id=None, attempt=None, error=None,
                      owner_sha256=digest(initial.invocation), original_sha256=sha256(self.marker.read_bytes()).hexdigest(),
                      workspace_sha256=self.admission.placement_sha256, fence_sha256=reservation.fence_sha256,
                      claim_sha256=reservation.claim_sha256, journal_sha256=reservation.journals_sha256,
                      replay_fence_sha256=reservation.replay_fence_sha256)
        retry = dict(issue_id='00000000-0000-4000-8000-000000000043', issue_identifier='UIF-43',
                     attempt=2, session_id=None, state_name=None, status=None, error='paused')
        checkpoint = dict(schema='uif.native-retained-startup/2', project='UIF',
                          checkpoint_sha256=self.intent.custody_sha256, paused_projects=list(self.projects),
                          retrying=[retry], failed=[failed])
        restored = []
        def verify(row):
            return (row == failed and self.locked
                    and self.db.observe() == ((row['fence_sha256'], row['claim_sha256']),)
                    and self.journals() == ((row['fence_sha256'], row['journal_sha256'],
                                             row['replay_fence_sha256']),)
                    and sha256(self.marker.read_bytes()).hexdigest() == row['original_sha256'])

        def cold_start(rollback, *args):
            pool = ConcurrencyPool(global_cap=2)
            with patch('uif.stokowski_cloudflare.remote_authority.protected_record', return_value=checkpoint):
                bind = bind_retained_startup(self.root/'retained.json', digest(checkpoint), verify_failed=verify)
            owners = {}
            for name in ('UIF', *[n for n in self.projects if n != 'UIF']):
                owners[name] = Orchestrator(self.root/'workflow', name, pool)
                bind(owners[name])
            owner = owners['UIF']
            self.assertEqual(pool.paused, set(self.projects))
            self.assertEqual(pool.total_running(), 1)
            self.assertEqual(owner._slot_held, {failed['issue_id']})
            self.assertEqual(owner.claimed, owner._slot_held)
            self.assertFalse(owner._tasks or owner._retry_timers)
            self.assertEqual(set(owner.retry_attempts), {retry['issue_id']})
            attempt = owner.running[failed['issue_id']]
            self.assertEqual(asdict(attempt._uif_retained_failed), failed)
            restored.append(attempt)
            self.restart(rollback, *args)

        self.lost = True
        bound = self.bind(switch=lambda *args: cold_start(False, *args),
                          restore=lambda *args: cold_start(True, *args))
        for action, read in ((bound.apply, bound.reconcile_apply), (bound.rollback, bound.reconcile_rollback)):
            with self.assertRaises(TimeoutError):
                action()
            self.assertEqual(read().reservations, initial.reservations)
            with self.assertRaisesRegex(Hold, 'replay'):
                action()
        self.assertEqual(len(restored), 2)
        self.assertIsNot(restored[0], restored[1])
        self.assertEqual(restored[0]._uif_retained_failed, restored[1]._uif_retained_failed)

    def test_running_successor_without_original_cannot_authorize_rollback_or_retry(self):
        self.missing = True
        with self.assertRaisesRegex(Hold, 'cutover_original'):
            self.owner.apply()
        for action in ('apply', 'reconcile_apply', 'rollback'):
            with self.assertRaises(Hold):
                getattr(self.bind(), action)()
        self.assertEqual(self.calls, ['successor-started'])

    def test_custody_drift_blocks_reverse_switch(self):
        self.owner.apply()
        self.marker.write_bytes(self.marker.read_bytes().replace(b'e'*64, b'0'*64))
        with self.assertRaisesRegex(Hold, 'original_changed'):
            self.owner.rollback()
        self.assertEqual(self.calls, ['successor-started'])

    def test_unverified_inputs_never_enter_switch(self):
        for field, value in (('active_workers', 1), ('active_writes', 1), ('paused_projects', ())):
            with self.assertRaisesRegex(Hold, 'cutover_custody'):
                self.bind(read_activity=lambda: replace(self.current, **{field: value})).apply()
        self.images[self.intent.predecessor_release_sha256] = b'wrong'
        with self.assertRaisesRegex(Hold, 'installer_artifacts'):
            self.owner.apply()
        self.images[self.intent.predecessor_release_sha256] = b'previous'
        with sqlite3.connect(self.db.path) as db:
            db.execute("INSERT INTO effects(id,state) VALUES ('x','sending')")
        with self.assertRaisesRegex(Hold, 'unresolved_effect'):
            self.owner.apply()
        self.assertFalse(list(self.operation.iterdir()))
        self.assertFalse(self.calls)

    def test_role_inventory_drift_refuses_through_coupled_binder(self):
        fence, _ = self.db.observe()[0]
        custody = dict(schema='uif.foo-held-journal-owners/1',
                       installation_sha256=self.intent.installation_sha256,
                       owners=[dict(role='native', owner_sha256='2' * 64,
                                    enrollment_sha256='3' * 64)],
                       fences=[dict(fence_sha256=fence, roles=['native'])])
        first = self.journals()
        changed = ((fence, '0' * 64, first[0][2]),)
        reads = iter((first, changed))
        reader = lambda: HeldJournalOwnerObservation(
            'native', '2' * 64, '3' * 64,
            tuple(HeldJournalOwnerRow(*row) for row in next(reads)))
        with patch('uif.stokowski_foo_held_journal_owners.protected_record',
                   return_value=custody):
            owner = self.bind(read_journal_inventory=None,
                              journal_owners_path=self.root/'journal-owners.json',
                              journal_owners_sha256=digest(custody),
                              journal_owner_readers=(reader,))
            with self.assertRaisesRegex(Hold, 'journal_owners_changed'):
                owner.preflight()
        self.assertFalse(self.calls)

    def test_wrong_authority_installation_and_changed_original_refused(self):
        with self.assertRaisesRegex(Hold, 'authority_installation'):
            self.bind(intent=replace(self.intent, installation_sha256='9'*64))
        self.owner.apply()
        with self.assertRaisesRegex(Hold, 'installer_operation'):
            self.bind(manifest_sha256='9'*64).reconcile_apply()
        self.locked = False
        with self.assertRaisesRegex(Hold, 'installer_exclusion'):
            self.owner.rollback()

    def test_old_epoch_and_intervening_effect_are_refused(self):
        self.owner.apply()
        self.current = replace(self.current, accounting_epoch='a'*64)
        with self.assertRaisesRegex(Hold, 'installer_epoch'):
            self.owner.reconcile_apply()
        self.current = replace(self.current, accounting_epoch='b'*64)
        samples = iter([self.current, replace(self.current, accounting_baseline='f'*64)])
        with self.assertRaisesRegex(Hold, 'activity_changed'):
            self.bind(read_activity=lambda: next(samples)).rollback()
        self.assertEqual(self.calls, ['successor-started'])

    def test_cross_operation_rebinding_fails_before_attempt(self):
        with self.assertRaisesRegex(Hold, 'installer_operation'):
            self.bind(intent=replace(self.intent, operation_sha256='0'*64))
        self.original['manifest'] = '1'*64
        with self.assertRaisesRegex(Hold, 'installer_exclusion'):
            self.owner.apply()
        self.assertFalse(self.calls)

    def test_final_check_refusal_before_entry_does_not_consume_original(self):
        for advance in (False, True):
            if advance:
                self.owner.apply()
            action = 'rollback' if advance else 'apply'
            earlier = self.current
            blocked = replace(earlier, active_workers=1)
            samples = iter([earlier, earlier, blocked, blocked])
            with self.assertRaisesRegex(Hold, 'cutover_custody'):
                getattr(self.bind(read_activity=lambda: next(samples)), action)()
            self.assertFalse((self.operation / ('held-' + action + '.json')).exists())
            self.assertEqual(len(self.calls), int(advance))
        self.bind().rollback()
        self.assertEqual(self.calls, ['successor-started', 'rollback-started'])

    def test_old_epoch_write_at_stop_cannot_hide_behind_clean_successor(self):
        def intervening_effect(*args):
            self.current = replace(self.current, accounting_baseline='f'*64)
            self.restart(False, *args)
        with self.assertRaisesRegex(Hold, 'installer_stop_barrier'):
            self.bind(switch=intervening_effect).apply()
        for action in ('reconcile_apply', 'rollback'):
            with self.assertRaisesRegex(Hold, 'installer_stop_barrier'):
                getattr(self.bind(), action)()
        self.assertEqual(self.calls, ['successor-started'])

    def test_quiescence_unavailable_refuses_before_marker(self):
        with self.assertRaisesRegex(Hold, 'installer_exclusion'):
            self.bind(quiesce_effects=lambda *_: nullcontext(lambda: False)).apply()
        self.assertFalse(self.calls)
        self.assertFalse(list(self.operation.iterdir()))

    def test_completed_calls_before_first_post_start_read_are_not_silence(self):
        self.owner.apply()
        for field in ('epoch_model_calls', 'epoch_live_effects'):
            with self.subTest(field=field):
                active = replace(self.current, **{field: 1})
                with self.assertRaisesRegex(Hold, 'startup_activity'):
                    self.bind(read_activity=lambda: active).reconcile_apply()
                with self.assertRaisesRegex(Hold, 'startup_activity'):
                    self.bind(read_activity=lambda: active).rollback()
        self.owner.rollback()
        self.current = replace(self.current, epoch_live_effects=1)
        with self.assertRaisesRegex(Hold, 'startup_activity'):
            self.owner.reconcile_rollback()

    def test_reviewed_inverse_identity_survives_lost_ack_and_rejects_bare_predecessor(self):
        self.exercise_overlay(resume=False)

    def test_successor_resume_lost_reply_is_reconciled_without_replay(self):
        self.exercise_overlay(resume=True)

    def exercise_overlay(self, *, resume):
        previous = self.intent.predecessor_release_sha256
        inverse = sha256(b'previous with retained startup').hexdigest()
        self.images[inverse] = b'previous with retained startup'
        custody, binding = self.multi_owner_binding()
        self.intent = HeldOverlayIntent(**asdict(self.intent), inverse_release_sha256=inverse)
        self.original['held_intent_sha256'] = digest(asdict(self.intent))
        if resume:
            self.original['successor_control_sha256'] = '9'*64
        from uif.stokowski_foo_held_startup import HeldStartupOwners
        from uif.stokowski_foo_held_checkpoint import HeldNativeFailedCheckpoint
        self.enterContext(patch('uif.stokowski_foo_held_journal_owners.protected_record', return_value=custody))
        with self.assertRaisesRegex(Hold, 'installer_startup_owners'):
            self.bind(**binding)
        fence, claim = self.db.observe()[0]
        _, journal, replay = self.journals()[0]
        pins = dict(claim_sha256=claim, fence_sha256=fence, journal_sha256=digest([('native', journal)]),
                    replay_fence_sha256=digest([('native', replay)]), owner_sha256='1'*64,
                    original_sha256=sha256(self.marker.read_bytes()).hexdigest(),
                    workspace_sha256=self.admission.placement_sha256)
        capture = HeldNativeFailedCheckpoint(dict(issue_id=self.admission.assignment.scope.key.issue_id,
            issue_identifier=self.admission.issue_identifier, state_name='investigate',
            status='failed', session_id=None, attempt=None, error=None, **pins))
        retrying = [dict(issue_id='04c15ed4-5893-4561-a2f0-61970af302dd', issue_identifier='UIF-2',
                         attempt=1, session_id=None, state_name=None, status=None, error='paused')]
        self.current = replace(self.current, settlements_sha256=digest([]))
        record = dict(schema='uif.foo-held-startup-checkpoint/2', settlements=[],
                      settlement_originals=[], settlements_sha256=digest([]), operation_sha256=self.intent.operation_sha256,
                      native_unit='native.service', native_uid=1000, installer_unit='installer.service',
                      socket='/fixture/installer.sock', project='UIF', failed_sha256=digest([capture.row]),
                      retrying_sha256=digest(sorted(retrying, key=lambda row: row['issue_id'])),
                      predecessor_invocation=self.intent.predecessor_invocation)
        from uif.stokowski_foo_held_capture import HeldCapture
        from uif.stokowski_foo_held_transport import HeldObservation
        owners = HeldStartupOwners(self.root/'checkpoint', digest(record),
            lambda invocation: (capture,) if invocation == record['predecessor_invocation'] else (),
            lambda key: dict(pins) if key == capture.row['issue_id'] else {})
        receipt = HeldObservation(self.current, capture, tuple(retrying))
        binding['held_capture'] = HeldCapture(self.fail, owners, lambda: receipt, self.operation)
        with self.assertRaisesRegex(Hold, 'installer_activity_binding'):
            self.bind(**binding)
        with self.assertRaisesRegex(Hold, 'installer_activity_binding'):
            self.bind(**binding, read_activity=None)
        with self.assertRaisesRegex(Hold, 'measured_directions'):
            self.bind(**binding, read_activity=None, activity_bindings=())

        from types import SimpleNamespace
        from uif import stokowski_foo_held_transport as ports
        from uif.handoff_store import decode, wire

        def select(path):
            return record if path == owners.checkpoint_path else {'release': self.current.release_sha256}

        from test_stokowski_foo_writer_barrier import owner_directory
        gate = owner_directory(self, self.root/'writers', self.intent)

        def direction(release):
            # Substitute only the wire exchange. The installer must still
            # choose the correct one of the three measured readers.
            reader = object.__new__(ports.HeldReadBinding)
            reader.barrier = gate
            reader.row = dict(operation_sha256=self.intent.operation_sha256,
                installation_sha256=self.intent.installation_sha256,
                selection_sha256=digest({'release': release}), release_sha256=release)
            reader.pin = digest(reader.row)
            reader.destination = SimpleNamespace(selection_path=self.live)
            reader.units = ('native.service', 'probe.service', 'installer.service')
            reader.uids = (1000, 0, 0)
            reader.verify = lambda: self.locked

            def current(_role):
                return (ports.ControlProcessIdentity(100, self.current.invocation),
                        ports.ControlProcessIdentity(101, 'd' * 32),
                        ports.ControlProcessIdentity(102, 'e' * 32))
            reader.current = current

            def read(role):
                self.assertEqual(role, 1)
                self.assertEqual(release, self.current.release_sha256)
                return (ports.ControlProcessIdentity(100, self.current.invocation),
                        dict(activity=decode(wire(asdict(self.current))), failed=capture.row, retrying=retrying))
            reader.read = read
            return reader

        readers = tuple(direction(release) for release in self.images)
        self.enterContext(patch.object(ports, 'protected_record', side_effect=select))
        with self.assertRaisesRegex(Hold, 'installer_activity_binding'):
            self.bind(**binding, activity_bindings=readers)
        binding.update(read_activity=None, activity_bindings=readers)
        with patch('uif.stokowski_foo_held_startup.protected_record', return_value=record):
            with self.assertRaisesRegex(Hold, 'installer_operation'):
                self.bind(**binding)
            self.original['writer_barrier_sha256'] = gate.pin
            with self.assertRaisesRegex(Hold, 'installer_startup_owners'):
                self.bind(**(binding | dict(held_capture=replace(binding['held_capture'],
                    operation_directory=self.root/'unrelated'))))
            pins['claim_sha256'] = '0'*64
            with self.assertRaisesRegex(Hold, 'checkpoint_custody_changed'):
                self.bind(**binding).apply()
            self.assertFalse(self.calls or list(self.operation.iterdir()))
            pins['claim_sha256'] = claim
            self.assertEqual(self.bind(**binding).preflight().release_sha256, previous)
            with self.assertRaisesRegex(Hold, 'startup_projection'):
                self.bind(**binding).apply()
            with self.assertRaisesRegex(Hold, 'startup_projection'):
                self.bind(**binding).rollback()
            # A fresh Native read of the original now attests its projection.
            self.projected = record['failed_sha256']
            self.retries_projected = record['retrying_sha256']
            self.current = replace(self.current, retained_projection_sha256=digest(dict(
                operation_sha256=self.intent.operation_sha256, invocation=self.current.invocation,
                project='UIF', failed_sha256=self.projected, retrying_sha256=self.retries_projected)))
            self.current = replace(self.current, settlements_sha256='f'*64)
            with self.assertRaisesRegex(Hold, 'measured_original|installer_read_changed'):
                self.bind(**binding).reconcile_apply()
            self.current = replace(self.current, settlements_sha256=digest([]))
            self.bind(**binding).reconcile_apply()
            with self.assertRaisesRegex(Hold, 'writer_sealed'), gate.sending():
                self.fail()
            if resume:
                from uif.stokowski_foo_held_installer import SuccessorControl
                from uif.stokowski_foo_writer_barrier import SuccessorSendReadback
                with self.assertRaisesRegex(Hold, 'installer_control'):
                    self.bind(**binding).resume()
                held = self.bind(**binding).reconcile_apply()
                selected = readers[1].row['selection_sha256']
                control_reads = {}
                def resume_uif(intent, manifest, key):
                    self.calls.append('resume')
                    self.assertTrue((self.operation/'held-resume.json').is_file())
                    self.current = replace(self.current, paused_projects=self.projects[:-1])
                    control_reads[key] = dict(operation_sha256=intent.operation_sha256, entry_sha256=key,
                        invocation=self.current.invocation, project='UIF', selection_sha256=selected,
                        accounting_epoch=self.current.accounting_epoch, user_stop=False)
                    raise TimeoutError
                def observe():
                    return SuccessorSendReadback(self.intent.operation_sha256, selected,
                        self.current.release_sha256, ports.ControlProcessIdentity(100, self.current.invocation),
                        self.current.paused_projects, held.reservations)
                binding['successor_control'] = SuccessorControl('9'*64, lambda *_: self.locked,
                    resume_uif, lambda op, key: control_reads.get(key), observe,
                    lambda: replace(self.current, reservations=held.reservations))
                from functools import partial
                class Misbound:
                    def resume(self, *args):
                        raise AssertionError('resume must never run as a reader')
                control = Misbound()
                bad_ports = replace(binding['successor_control'], resume_uif=control.resume)
                for name in ('verify_control', 'observe_resume', 'read_successor'):
                    for alias in (bad_ports.resume_uif, control.resume, partial(control.resume, 'UIF')):
                        with self.subTest(port=name), self.assertRaisesRegex(Hold, 'installer_control'):
                            self.bind(**(binding | dict(successor_control=replace(bad_ports, **{name: alias}))))
                self.assertFalse((self.operation/'held-resume.json').exists())
                with self.assertRaisesRegex(Hold, 'return_missing'):
                    self.bind(**binding).reconcile_resume()
                with self.assertRaises(TimeoutError):
                    self.bind(**binding).resume()
                self.assertFalse(gate.successor_entered())
                owner = self.bind(**binding)
                for action in (owner.resume, owner.rollback):
                    with self.assertRaisesRegex(Hold, 'admission_entered'):
                        action()
                key, = control_reads
                original = control_reads.pop(key)
                with self.assertRaisesRegex(Hold, 'return_unverified'):
                    owner.reconcile_resume()
                self.assertFalse(gate.successor_entered())
                control_reads[key] = dict(original, user_stop=True)
                with self.assertRaisesRegex(Hold, 'return_unverified'):
                    owner.reconcile_resume()
                control_reads[key] = original
                quiet = self.current
                for drift in (dict(active_workers=1), dict(active_writes=1), dict(epoch_live_effects=1),
                              dict(epoch_model_calls=1), dict(accounting_epoch='9'*64)):
                    self.current = replace(quiet, **drift)
                    with self.assertRaisesRegex(Hold, 'return_activity'):
                        owner.reconcile_resume()
                    self.assertFalse(gate.successor_entered())
                self.current = replace(quiet, paused_projects=self.projects[1:-1])
                with self.assertRaisesRegex(Hold, 'successor_eligibility'):
                    owner.reconcile_resume()
                self.current = replace(self.current, paused_projects=self.projects[:-1])
                owner.reconcile_resume()
                self.assertTrue(gate.successor_entered())
                with self.assertRaisesRegex(Hold, 'admission_entered'):
                    self.bind(**binding).rollback()
                with self.assertRaisesRegex(Hold, 'writer_sealed'), gate.sending():
                    self.fail()
                self.assertEqual(self.calls, ['successor-started', 'resume'])
                return
            self.lost = True
            with self.assertRaises(TimeoutError):
                self.bind(**binding).rollback()
            good_receipt = receipt
            receipt = replace(receipt, activity=replace(receipt.activity, observed_at=99))
            with self.assertRaisesRegex(Hold, 'installer_intent'):
                self.bind(**binding).reconcile_rollback()
            receipt = good_receipt
            self.current = replace(self.current, settlements_sha256=None)
            with self.assertRaisesRegex(Hold, 'measured_original|installer_read_changed'):
                self.bind(**binding).reconcile_rollback()
            self.current = replace(self.current, settlements_sha256=digest([]))
            self.assertEqual(self.bind(**binding).reconcile_rollback().release_sha256, inverse)
            with self.assertRaisesRegex(Hold, 'installer_replay'):
                self.bind(**binding).rollback()
            self.live.write_bytes(self.images[previous])
            self.current = replace(self.current, release_sha256=previous)
            with self.assertRaisesRegex(Hold, 'installer_artifacts'):
                self.bind(**binding).reconcile_rollback()
        self.assertEqual(self.calls, ['successor-started', 'rollback-started'])

    def test_overlay_cannot_bypass_multi_owner_enrollment(self):
        inverse = sha256(b'inverse').hexdigest()
        self.images[inverse] = b'inverse'
        self.intent = HeldOverlayIntent(**asdict(self.intent), inverse_release_sha256=inverse)
        self.original['held_intent_sha256'] = digest(asdict(self.intent))
        with self.assertRaisesRegex(Hold, 'overlay_journal_owners'):
            self.bind()
