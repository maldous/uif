"""Synthetic preparation evidence; no host service, receipt or approval issuance."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
import json

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from uif.stokowski_foo_install_preparation import PreparationPins, bind_foo_install_preparation
from uif.stokowski_foo_normal_install_handoff import Active, DeploymentOwnerIdentity, Intent, Locator, Prepared
from uif.stokowski_foo_production_readbacks import FooSelectedDestination
from uif.stokowski_foo_release_owner import ReleaseInputs

MODULE = 'uif.stokowski_foo_install_preparation.'


def pin(raw):
    return sha256(raw).hexdigest()


class PreparationTests(TestCase):
    def setUp(self):
        root = Path('/synthetic')
        self.destination = FooSelectedDestination('example/project', 'native.service',
            root/'final-selection', root/'receipts', root/'launch.py')
        self.final = {'schema': 'synthetic prior final evidence'}
        self.prior = Active(ControlProcessIdentity(11, '1'*32), '1'*40,
                            '1'*64, digest(self.final), '3'*64, '4'*64)
        self.selector = b'{"source_head":"0000000000000000000000000000000000000000"}'
        self.old_selector = b'synthetic prior raw selector'
        self.entry, self.rollback, self.checkpoint = b'synthetic entry', b'bundle rollback', b'raw settlement'
        self.prepared = Prepared('2'*40, '5'*64, '6'*64, '7'*64, '3'*40,
            pin(self.checkpoint), '8'*64, pin(self.selector), '9'*64, pin(self.entry), self.prior)
        self.locator = Locator('a'*32, 'c'*64, 'd'*64)
        self.enrollment = {'owner': 'synthetic independently enrolled installer'}
        baseline = b'{"schema":"uif.foo-dynamic-baseline/1"}'
        self.inputs = ReleaseInputs(root/'apply_foo_dynamic_release.py', 'a'*64,
            root/'bundle', 'b'*64, root/'baseline', pin(baseline))
        self.source_row = self.source_record(self.prior, pin(self.old_selector))
        self.successor_row = self.source_record(self.prepared, self.prepared.selection_sha256)
        self.pins = PreparationPins(root/'review', 'a'*64, root/'rollback', pin(self.rollback),
            root/'enrollment', digest(self.enrollment), root/'source', digest(self.source_row),
            digest(self.successor_row), root/'successor', root/'settlement', pin(self.checkpoint))
        self.files = {self.pins.rollback_path: self.rollback,
                      self.pins.checkpoint_path: self.checkpoint, self.inputs.baseline: baseline}
        self.reseal()
        self.helper = Mock()
        self.helper.SELECTION = root/'selection'
        self.helper.read.side_effect = lambda path, **kw: self.files[path]
        self.helper.bundle.return_value = [({}, self.helper.SELECTION, self.selector, self.old_selector),
            ({}, self.destination.entry_path, self.entry, b'prior entry')]
        self.owner = Mock(return_value=DeploymentOwnerIdentity(self.pins.enrollment_sha256,
                                                              ControlProcessIdentity(21, '2'*32)))
        self.live = Mock(return_value=(self.prior.process, self.prior.argv_sha256, self.prior.entry_sha256))
        self.records = {self.pins.source_path: self.source_row,
                        self.pins.enrollment_path: self.enrollment,
                        self.destination.selection_path: self.final}
        def record(path):
            if path not in self.records:
                raise FileNotFoundError(path)
            return self.records[path]
        for stub in [patch(MODULE+'protected_record', side_effect=record),
            patch(MODULE+'bind_foo_live_destination_observer', return_value=self.live),
            patch(MODULE+'FooReleaseOwner._helper', return_value=self.helper)]:
            stub.start()
            self.addCleanup(stub.stop)
        self.ports = self.bind()

    def source_record(self, active, selection):
        return dict(schema='uif.foo-preparation-source/1', repository=self.destination.repository,
            unit=self.destination.unit, source_commit=active.source_commit,
            release_sha256=active.release_sha256, argv_sha256=active.argv_sha256,
            entry_sha256=active.entry_sha256, selection_sha256=selection,
            manifest_sha256=self.inputs.manifest_sha256, baseline_sha256=self.inputs.baseline_sha256)

    def reseal(self):
        prepared = asdict(self.prepared)
        del prepared['approval_sha256']
        review = dict(prepared=prepared, locator=asdict(self.locator),
            inputs={k: str(v) if isinstance(v, Path) else v for k, v in asdict(self.inputs).items()},
            **{k: getattr(self.pins, k) for k in ('enrollment_sha256', 'source_sha256',
                'successor_source_sha256', 'rollback_sha256', 'checkpoint_sha256')})
        raw = json.dumps(review, sort_keys=True).encode()
        self.files[self.pins.review_path] = raw
        self.pins = replace(self.pins, review_sha256=pin(raw))
        self.prepared = replace(self.prepared, approval_sha256=pin(raw))

    def bind(self):
        return bind_foo_install_preparation(inputs=self.inputs, pins=self.pins,
            destination=self.destination, originals=ProtectedInstallOriginals(Path('/synthetic/originals')),
            observe_owner=self.owner)

    def prepare(self):
        return self.ports['prepare'](self.locator, self.prepared.source_commit, self.prior)

    def test_predecessor_uses_final_digest_and_raw_rollback_postimages(self):
        self.assertEqual(self.prepare(), self.prepared)
        self.assertTrue(self.ports['verify_release_inputs'](Intent(self.locator, self.prepared), self.inputs))
        self.helper.selected_postimages.assert_called_with(self.helper.bundle.return_value, 'rollback')
        self.assertNotEqual(self.prior.selection_sha256, pin(self.old_selector))
        self.assertNotEqual(self.prepared.checkpoint_sha256, self.pins.rollback_sha256)
        self.helper.live.assert_not_called()
        self.helper.process.assert_not_called()

    def test_successor_has_no_predicted_pid_receipt_or_probe_selection(self):
        process = ControlProcessIdentity(987, 'f'*32)
        self.records[self.pins.successor_source_path] = self.successor_row
        del self.records[self.destination.selection_path]
        self.live.return_value = process, self.prepared.argv_sha256, self.prepared.entry_sha256
        expected = Active(process, self.prepared.source_commit, self.prepared.release_sha256,
            self.prepared.selection_sha256, self.prepared.argv_sha256, self.prepared.entry_sha256)
        self.assertEqual(self.ports['observe_active'](), expected)
        self.helper.selected_postimages.assert_called_with(self.helper.bundle.return_value, 'apply')
        self.assertTrue(self.ports['verify_protected_prepared'](self.locator, self.prepared))
        # The raw selector's base source_head is older than the effective overlay.
        self.assertNotEqual(json.loads(self.selector)['source_head'], expected.source_commit)

    def test_first_install_allows_absent_prior_final_selection(self):
        del self.records[self.destination.selection_path]
        self.prior = replace(self.prior, selection_sha256=None)
        self.prepared = replace(self.prepared, prior=self.prior)
        self.reseal()
        self.ports = self.bind()
        self.assertEqual(self.prepare(), self.prepared)

    def test_every_locator_component_is_bound_for_prepare_and_verify(self):
        for field, value in [('operation', 'b'*32), ('continuation_sha256', 'e'*64),
                             ('canonical_sha256', 'f'*64)]:
            locator = replace(self.locator, **{field: value})
            with self.subTest(field=field):
                with self.assertRaises(Hold):
                    self.ports['prepare'](locator, self.prepared.source_commit, self.prior)
                with self.assertRaises(Hold):
                    self.ports['verify_protected_prepared'](locator, self.prepared)

    def test_retained_original_substitutions_fail(self):
        for path in self.files:
            old = self.files[path]
            self.files[path] = old + b'changed'
            with self.subTest(path=path), self.assertRaises(Hold):
                self.prepare()
            self.files[path] = old

    def test_input_and_checkpoint_pin_substitutions_fail_even_when_rehashed(self):
        for field in ('manifest_sha256', 'baseline_sha256', 'helper_sha256'):
            changed = replace(self.inputs, **{field: 'f'*64})
            with self.subTest(field=field), self.assertRaises(Hold):
                self.ports['verify_release_inputs'](Intent(self.locator, self.prepared), changed)
        self.files[self.pins.checkpoint_path] = b'foreign settlement'
        self.pins = replace(self.pins, checkpoint_sha256=pin(b'foreign settlement'))
        with self.assertRaises(Hold):
            self.bind()['prepare'](self.locator, self.prepared.source_commit, self.prior)

    def test_source_selector_entry_or_final_selection_substitution_fails(self):
        for key in self.source_row:
            old = self.records[self.pins.source_path]
            self.records[self.pins.source_path] = {**old, key: 'foreign'}
            with self.subTest(key=key), self.assertRaises(Hold):
                self.prepare()
            self.records[self.pins.source_path] = old
        self.records[self.destination.selection_path] = {'foreign': True}
        with self.assertRaises(Hold):
            self.prepare()

    def test_helper_rejects_installed_postimage_or_custody_drift(self):
        self.helper.selected_postimages.side_effect = ValueError('installed bytes or metadata differ')
        with self.assertRaisesRegex(ValueError, 'installed bytes'):
            self.prepare()

    def test_owner_process_and_argv_drift_fail(self):
        original = self.owner.return_value
        self.owner.side_effect = [original, replace(original, process=ControlProcessIdentity(22, '3'*32))]
        with self.assertRaises(Hold):
            self.prepare()
        self.owner.side_effect = None
        self.live.return_value = self.prior.process, 'f'*64, self.prior.entry_sha256
        with self.assertRaises(Hold):
            self.prepare()
        self.live.side_effect = [(self.prior.process, self.prior.argv_sha256, self.prior.entry_sha256),
            (ControlProcessIdentity(12, '4'*32), self.prior.argv_sha256, self.prior.entry_sha256)]
        with self.assertRaises(Hold):
            self.ports['observe_active']()

    def test_paths_separate_settlement_from_rollback(self):
        with self.assertRaises(Hold):
            replace(self.pins, checkpoint_path=self.pins.rollback_path)
        with self.assertRaises(Hold):
            replace(self.pins, review_path=Path('relative'))

    def test_bundle_selector_or_launch_entry_substitution_fails(self):
        for index in (0, 1):
            original = self.helper.bundle.return_value
            rows = list(original)
            effect, path, _, rollback = rows[index]
            rows[index] = effect, path, b'foreign payload', rollback
            self.helper.bundle.return_value = rows
            with self.subTest(index=index), self.assertRaises(Hold):
                self.prepare()
            self.helper.bundle.return_value = original

    def test_review_cannot_be_reused_with_other_prepared_or_canonical(self):
        with self.assertRaises(Hold):
            self.ports['prepare'](self.locator, 'f'*40, self.prior)
        with self.assertRaises(Hold):
            self.ports['verify_protected_prepared'](self.locator,
                replace(self.prepared, recipe_sha256='f'*64))

    def test_second_postimage_check_rejects_mid_observation_drift(self):
        self.helper.selected_postimages.side_effect = [None, ValueError('postimage changed')]
        with self.assertRaisesRegex(ValueError, 'postimage changed'):
            self.ports['observe_active']()

    def test_review_binds_enrolled_owner_and_all_input_pins(self):
        for field in ('manifest_sha256', 'baseline_sha256', 'helper_sha256'):
            original = self.inputs
            self.inputs = replace(original, **{field: 'f'*64})
            with self.subTest(field=field), self.assertRaises(Hold):
                self.bind()['verify_protected_prepared'](self.locator, self.prepared)
            self.inputs = original
        self.owner.return_value = replace(self.owner.return_value, enrollment_sha256='f'*64)
        with self.assertRaises(Hold):
            self.prepare()
