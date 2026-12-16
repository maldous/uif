"""Offline original issuance and loss/replay boundaries; no service effects."""
from contextlib import nullcontext, contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
from functools import partial
from itertools import chain, repeat

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_held_transport import HeldReadBinding
from uif.stokowski_foo_isolated_startup import IsolatedStartupOwners
from uif.stokowski_foo_isolation_issuer import (
    IsolationStopEvidence, IsolationProjectInventory, bind_foo_isolation_installer, issue_foo_isolation_operation,
    validate_isolation_entry,
)


class Barrier:
    pin = '9' * 64
    sealed_value = False
    def seal(self, *args):
        self.sealed_value = True
    def sealed(self, *args):
        return self.sealed_value
    def successor_entered(self):
        return False


class IsolationIssuerTests(TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.directory = Path(self.temp) / 'operation'
        self.directory.mkdir(mode=0o700)
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'old',
            sha256(b'operation').hexdigest(), '4'*64, '5'*64)
        self.barrier = Barrier()
        self.projects = ('ANQR', 'CIX', 'CQ', 'Cloud', 'OffMenu', 'UIF')
        def owner(direction, release, pin):
            binding = object.__new__(HeldReadBinding)
            binding.row = dict(isolated_direction=direction, operation_sha256=self.intent.operation_sha256,
                installation_sha256=self.intent.installation_sha256, release_sha256=release,
                selection_sha256=pin*64)
            binding.pin, binding.barrier = pin*64, self.barrier
            binding.verify, binding.observe = lambda: True, lambda: ()
            return IsolatedStartupOwners(Path('/unused'), pin*64, binding,
                                         lambda: None, lambda: None, lambda: None, lambda: True)
        self.bindings = dict(intent=self.intent, manifest_sha256='6'*64,
            operation_directory=self.directory, projects=self.projects,
            forward_owners=owner('forward', '3'*64, 'a'), rollback_owners=owner('rollback', '5'*64, 'b'))
        self.excluded = self.packages = True
        self.inventory = IsolationProjectInventory('1'*64, '7'*64, self.projects, self.projects, True, 100)
        self.persistent = True
        self.ports = dict(verify_installer_exclusion=lambda: self.excluded,
                          verify_reviewed_packages=lambda *a: self.packages,
                          read_project_inventory=lambda: self.inventory, clock=lambda: 100)
        self.evidence = IsolationStopEvidence('c'*64, '4'*64, 'old', 100, self.projects,
                                              None, None, 'd'*64, 'e'*64, 0, 0, '2'*64)
        self.receipts, self.calls = {}, []
        self.lost = False
        self.enterContext(patch('uif.stokowski_foo_isolation_issuer.os.getresuid', return_value=(0,0,0)))
        self.enterContext(patch('uif.stokowski_foo_isolation_issuer.protected_record',
                                side_effect=lambda path: json.loads(path.read_bytes())))
        issue_foo_isolation_operation(stop=self.stop, **self.bindings, **self.ports)

    def bind(self, **overrides):
        arguments = dict(**self.bindings, **self.ports,
            read_pre_stop=lambda direction: self.evidence, read_successor_invocation=lambda: 'forward',
            quiesce_effects=lambda *a: nullcontext(lambda: self.excluded),
            stop=self.stop, observe_stop=lambda op,d,pin: self.receipts.get((d,pin)),
            verify_persistent_exclusion=lambda *a: self.persistent)
        return bind_foo_isolation_installer(**(arguments | overrides))

    def stop(self, intent, manifest, direction, pin):
        self.assertTrue(self.barrier.sealed(intent, manifest))
        self.assertTrue((self.directory / ('held-apply.json' if direction == 'forward'
                                           else 'held-rollback.json')).is_file())
        self.calls.append(direction)
        self.receipts[direction, pin] = dict(operation_sha256=intent.operation_sha256,
            direction=direction, entry_sha256=pin, stopped=True, custody_sha256=intent.custody_sha256,
            predecessor_invocation=self.evidence.predecessor_invocation)
        if self.lost:
            raise TimeoutError

    def test_unknown_original_and_inverse_survive_lost_ack_without_replay(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.bind().apply()
        record = json.loads((self.directory/'held-apply.json').read_bytes())
        self.assertIsNone(record['accounting_epoch'])
        self.assertEqual(record['accounting_gap_sha256'], 'd'*64)
        self.assertTrue(self.bind().reconcile_apply()['stopped'])
        with self.assertRaisesRegex(Hold, 'replay'):
            self.bind().apply()
        self.evidence = replace(self.evidence, predecessor_invocation='forward', accounting_epoch='f'*64,
                                accounting_baseline='8'*64, accounting_gap_sha256=None, release_sha256='3'*64)
        with self.assertRaises(TimeoutError):
            self.bind().rollback()
        self.assertTrue(self.bind().reconcile_rollback()['stopped'])
        with self.assertRaisesRegex(Hold, 'replay'):
            self.bind().rollback()
        self.assertEqual(self.calls, ['forward', 'rollback'])

    def test_unknown_inverse_and_changed_custody_refused(self):
        self.bind().apply()
        with self.assertRaisesRegex(Hold, 'evidence'):
            self.bind().rollback()
        self.evidence = replace(self.evidence, custody_sha256='0'*64)
        with self.assertRaisesRegex(Hold, 'evidence'):
            self.bind().rollback()
        self.assertEqual(self.calls, ['forward'])

    def test_missing_receipt_never_means_stopped(self):
        self.bind().apply()
        self.receipts.clear()
        with self.assertRaisesRegex(Hold, 'unverified'):
            self.bind().reconcile_apply()
        self.assertEqual(self.calls, ['forward'])

    def test_changed_packages_exclusion_and_original_block_effect(self):
        self.packages = False
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.bind().apply()
        self.packages = True
        self.excluded = False
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.bind().apply()
        self.excluded = True
        path = self.directory/'intent.json'
        row = json.loads(path.read_bytes()); row['manifest'] = '0'*64
        path.write_text(json.dumps(row))
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.bind().apply()
        self.assertEqual(self.calls, [])

    def test_issue_is_exclusive_and_unknown_requires_original_gap(self):
        with self.assertRaises(FileExistsError):
            issue_foo_isolation_operation(stop=self.stop, **self.bindings, **self.ports)
        with self.assertRaises(Hold):
            replace(self.evidence, accounting_gap_sha256=None)
        with self.assertRaises(Hold):
            replace(self.evidence, accounting_baseline='a'*64)

    def test_entry_parser_rejects_unknown_rollback_and_extra_fields(self):
        self.bind().apply()
        value = json.loads((self.directory/'held-apply.json').read_bytes())
        original = json.loads((self.directory/'intent.json').read_bytes())
        args = dict(intent=self.intent, manifest='6'*64, original=original, barrier=self.barrier)
        self.assertEqual(validate_isolation_entry(value, phase='apply', **args), value)
        with self.assertRaises(Hold):
            validate_isolation_entry(dict(value, direction='rollback'), phase='rollback', **args)
        with self.assertRaises(Hold):
            validate_isolation_entry(dict(value, settled=True), phase='apply', **args)

    def test_existing_isolated_reader_accepts_issued_unknown_original(self):
        from uif.stokowski_foo_held_installer import bind_foo_isolated_startup_reads
        self.bind().apply()
        with patch('uif.stokowski_foo_held_installer.protected_record',
                   side_effect=lambda path: json.loads(path.read_bytes())), \
             patch.object(IsolatedStartupOwners, '_bind', return_value='cold-server'), \
             patch.object(IsolatedStartupOwners, '_observe',
                          side_effect=lambda i,m,p,d,entries: entries()):
            serve, observe = bind_foo_isolated_startup_reads(intent=self.intent,
                manifest_sha256='6'*64, operation_directory=self.directory, projects=self.projects,
                owners=self.bindings['forward_owners'], verify_installer_exclusion=lambda: self.excluded)
            self.assertEqual(serve, 'cold-server')
            self.assertIsNone(observe()[0]['accounting_epoch'])
            self.assertEqual(observe()[0]['accounting_gap_sha256'], 'd'*64)
            self.excluded = False
            with self.assertRaises(Hold):
                observe()

    def test_effect_aliases_rejected_before_verifier_or_entry(self):
        for name in ('verify_installer_exclusion', 'verify_reviewed_packages', 'read_pre_stop',
                     'read_successor_invocation', 'quiesce_effects', 'observe_stop', 'clock',
                     'read_project_inventory', 'verify_persistent_exclusion'):
            with self.subTest(port=name), self.assertRaisesRegex(Hold, 'ports'):
                self.bind(**{name: partial(self.stop)})
        with self.assertRaisesRegex(Hold, 'ports'):
            issue_foo_isolation_operation(stop=self.stop, **self.bindings,
                verify_installer_exclusion=partial(self.stop), verify_reviewed_packages=lambda *a: True,
                read_project_inventory=lambda: self.inventory, clock=lambda: 101)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.barrier.sealed_value)
        self.assertFalse((self.directory/'held-apply.json').exists())

    def test_activity_requires_integer_zero_before_sealing(self):
        for field in ('active_workers', 'active_writes'):
            for value in (1, -1, True, None):
                with self.subTest(field=field,value=value), self.assertRaisesRegex(Hold, 'active'):
                    replace(self.evidence, **{field: value})
        self.assertFalse(self.barrier.sealed_value)
        self.assertEqual(self.calls, [])

    def test_slow_consistent_observations_pass_by_read_bounds_not_elapsed_age(self):
        stamp = [100]
        observations = chain((100,145), repeat(145))
        def read(_direction):
            stamp[0] = next(observations)
            return replace(self.evidence, observed_at=stamp[0])
        self.bind(read_pre_stop=read, clock=lambda: stamp[0],
                  read_project_inventory=lambda: replace(self.inventory, observed_at=stamp[0])).apply()
        self.assertEqual(self.calls, ['forward'])

    def test_cached_or_future_evidence_never_authorizes_stop(self):
        for observed_at, now in ((1, 100), (105, 104)):
            with self.subTest(observed_at=observed_at), self.assertRaisesRegex(Hold, 'evidence'):
                self.bind(read_pre_stop=lambda d, observed_at=observed_at:
                          replace(self.evidence, observed_at=observed_at),
                          clock=lambda now=now: now,
                          read_project_inventory=lambda now=now: replace(self.inventory, observed_at=now)).apply()
            self.assertFalse((self.directory/'held-apply.json').exists())
            self.assertEqual(self.calls, [])

    def test_equal_timestamp_distinct_read_events_are_accepted(self):
        self.bind(read_pre_stop=lambda d: self.evidence, clock=lambda: 100).apply()
        self.assertEqual(self.calls, ['forward'])

    def test_wrong_successor_release_invocation_and_receipt_refused(self):
        self.bind().apply()
        self.evidence = replace(self.evidence, predecessor_invocation='wrong', accounting_epoch='f'*64,
                                accounting_baseline='8'*64, accounting_gap_sha256=None, release_sha256='3'*64)
        with self.assertRaisesRegex(Hold, 'evidence'):
            self.bind().rollback()
        self.evidence = replace(self.evidence, predecessor_invocation='forward', release_sha256='5'*64)
        with self.assertRaisesRegex(Hold, 'evidence'):
            self.bind().rollback()
        self.evidence = replace(self.evidence, release_sha256='3'*64)
        receipt = next(iter(self.receipts.values()))
        receipt['predecessor_invocation'] = 'wrong'
        with self.assertRaisesRegex(Hold, 'unverified'):
            self.bind().rollback()
        self.assertFalse((self.directory/'held-rollback.json').exists())
        self.assertEqual(self.calls, ['forward'])

    def test_backwards_timestamp_rejected_without_entry_or_stop(self):
        observations = iter((101,100))
        with self.assertRaisesRegex(Hold, 'evidence'):
            self.bind(read_pre_stop=lambda d: replace(self.evidence, observed_at=next(observations)),
                      clock=lambda: 104,
                      read_project_inventory=lambda: replace(self.inventory, observed_at=104)).apply()
        self.assertFalse((self.directory/'held-apply.json').exists())
        self.assertEqual(self.calls, [])

    def test_effect_alias_as_quiescence_verifier_refused_before_seal(self):
        with self.assertRaisesRegex(Hold, 'ports'):
            self.bind(quiesce_effects=lambda *a: nullcontext(partial(self.stop))).apply()
        self.assertFalse(self.barrier.sealed_value)
        self.assertFalse((self.directory/'held-apply.json').exists())
        self.assertEqual(self.calls, [])

    def test_reopened_quiescence_context_refuses_success_and_lost_ack_readback(self):
        @contextmanager
        def reopens(*args):
            try:
                yield lambda: True
            finally:
                self.persistent = False
        with self.assertRaisesRegex(Hold, 'persistent_exclusion'):
            self.bind(quiesce_effects=reopens).apply()
        with self.assertRaisesRegex(Hold, 'persistent_exclusion'):
            self.bind().reconcile_apply()
        self.persistent = True
        self.assertTrue(self.bind().reconcile_apply()['stopped'])
        self.assertEqual(self.calls, ['forward'])

    def test_lost_ack_reconciliation_requires_persistent_exclusion(self):
        @contextmanager
        def reopens(*args):
            try:
                yield lambda: True
            finally:
                self.persistent = False
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.bind(quiesce_effects=reopens).apply()
        with self.assertRaisesRegex(Hold, 'persistent_exclusion'):
            self.bind().reconcile_apply()
        with self.assertRaisesRegex(Hold, 'replay'):
            self.bind().apply()
        self.assertEqual(self.calls, ['forward'])

    def test_full_inventory_required_at_issue_sample_and_reconciliation(self):
        with self.assertRaisesRegex(Hold, 'inventory'):
            issue_foo_isolation_operation(stop=self.stop, **(self.bindings | {'projects': ('UIF',)}),
                                          **self.ports)
        with self.assertRaisesRegex(Hold, 'inventory'):
            replace(self.inventory, projects=('UIF',), paused_projects=('UIF',))
        with self.assertRaisesRegex(Hold, 'inventory'):
            replace(self.inventory, admission_closed=False)
        self.bind().apply()
        original = json.loads((self.directory/'intent.json').read_bytes())
        self.assertEqual(original['project_inventory_sha256'], self.inventory.pin)
        self.inventory = replace(self.inventory, enrollment_sha256='0'*64)
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.bind().reconcile_apply()
        self.assertEqual(self.calls, ['forward'])

    def test_inventory_drift_during_last_sample_blocks_stop(self):
        reads = 0
        def sample(direction):
            nonlocal reads
            reads += 1
            if reads == 2:
                self.inventory = replace(self.inventory, enrollment_sha256='0'*64)
            return self.evidence
        with self.assertRaisesRegex(Hold, 'exclusion'):
            self.bind(read_pre_stop=sample).apply()
        self.assertFalse((self.directory/'held-apply.json').exists())
        self.assertEqual(self.calls, [])

    def test_capability_binding_is_immutable_and_tracks_original_owner_pair(self):
        from dataclasses import FrozenInstanceError
        installer = self.bind()
        self.assertEqual(installer.binding.operation_directory, str(self.directory))
        self.assertEqual(installer.binding.intent_sha256, digest(asdict(self.intent)))
        self.assertEqual(installer.binding.original_sha256,
                         digest(json.loads((self.directory/'intent.json').read_bytes())))
        with self.assertRaises(FrozenInstanceError):
            installer.binding.original_sha256 = '0'*64
        self.bindings['forward_owners'].binding.row['selection_sha256'] = '0'*64
        with self.assertRaisesRegex(Hold, 'exclusion'):
            installer.apply()
        self.assertEqual(self.calls, [])
