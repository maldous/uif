"""Synthetic source-reader checks; no host access or installation."""
from dataclasses import asdict
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from uif.stokowski_foo_install_source import (
    bind_observed_install_source, read_prepared_install,
)
from uif.stokowski_foo_normal_install_handoff import Active, Intent
from test_stokowski_foo_install_preparation import PreparationTests

MODULE = 'uif.stokowski_foo_install_source.'


def mapping(value):
    return {k: str(v) if isinstance(v, Path) else v for k, v in asdict(value).items()}


class PreparedReaderTests(TestCase):
    def setUp(self):
        # Reuse the existing synthetic release fixture without running any host ports.
        self.fixture = PreparationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.locator = ProbeOriginalLocator(f.locator.operation, f.locator.continuation_sha256)
        self.row = dict(schema='uif.foo-prepared-install/1', operation=self.locator.operation,
            continuation_sha256=self.locator.continuation_sha256,
            inputs=mapping(f.inputs), pins=mapping(f.pins))
        self.records = {Path('/private/prepared') / ('prepared-' + self.locator.operation + '.json'): self.row,
                        f.pins.enrollment_path: f.enrollment}
        stub = patch(MODULE + 'protected_record', side_effect=lambda path, **kw: self.records[path])
        self.reader = stub.start()
        self.addCleanup(stub.stop)

    def read(self):
        return read_prepared_install(preparation_root=Path('/private/prepared'),
            locator=self.locator, install_enrollment_sha256=self.fixture.pins.enrollment_sha256)

    def test_exact_private_preparation(self):
        self.assertEqual(self.read(), (self.fixture.inputs, self.fixture.pins))
        self.assertTrue(self.reader.call_args.kwargs['secret'])

    def test_operation_continuation_schema_and_unknown_fields_rejected(self):
        for key in ('schema', 'operation', 'continuation_sha256', 'extra'):
            old = dict(self.row)
            self.row[key] = 'foreign'
            with self.subTest(key=key), self.assertRaises(Hold):
                self.read()
            self.row.clear()
            self.row.update(old)

    def test_every_digest_and_path_is_validated(self):
        for group in ('inputs', 'pins'):
            for key in self.row[group]:
                old = self.row[group][key]
                self.row[group][key] = 'relative-or-invalid'
                with self.subTest(key=key), self.assertRaises(Hold):
                    self.read()
                self.row[group][key] = old

    def test_independent_enrollment_is_required(self):
        self.records[self.fixture.pins.enrollment_path] = {'foreign': True}
        with self.assertRaises(Hold):
            self.read()


class ObservedSourceTests(TestCase):
    def setUp(self):
        f = self.fixture = PreparationTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.locator = ProbeOriginalLocator(f.locator.operation, f.locator.continuation_sha256)
        from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
        self.active = Active(ControlProcessIdentity(987, 'f'*32), f.prepared.source_commit,
            f.prepared.release_sha256, f.prepared.selection_sha256,
            f.prepared.argv_sha256, f.prepared.entry_sha256)
        self.intent = Intent(f.locator, f.prepared)
        self.original = dict(schema='uif.foo-enrolled-install-original/1',
            enrollment_sha256=f.pins.enrollment_sha256, operation=self.locator.operation,
            continuation_sha256=self.locator.continuation_sha256,
            formation=dict(issue_id='synthetic', scope_sha256='b'*64, candidate='c'*40,
                repository=f.destination.repository, run=1, installation_sha256='d'*64,
                source_commit=f.prepared.source_commit, release_sha256=f.prepared.release_sha256),
            previous=asdict(f.prior.process), selected=asdict(self.active.process),
            previous_selection_sha256=f.prior.selection_sha256,
            argv_sha256=self.active.argv_sha256, entry_sha256=self.active.entry_sha256)
        self.rows = {'intent-' + self.locator.operation + '.json':
            dict(schema='uif.foo-normal-install-intent/1', **asdict(self.intent)),
            'install-' + self.locator.operation + '.json': self.original}
        self.preparation = dict(verify_protected_prepared=Mock(return_value=True),
            verify_release_inputs=Mock(return_value=True), observe_active=Mock(return_value=self.active))
        self.release = Mock()
        self.release.read_release_original.return_value = {'synthetic': 'checked phases'}
        patches = [patch(MODULE+'read_prepared_install', return_value=(f.inputs, f.pins)),
            patch(MODULE+'protected_record', side_effect=lambda path, **kw: self.rows[path.name]),
            patch(MODULE+'bind_control_systemd_identity', return_value=f.owner),
            patch(MODULE+'bind_foo_install_preparation', return_value=self.preparation),
            patch(MODULE+'FooReleaseOwner', return_value=self.release)]
        for stub in patches:
            stub.start()
            self.addCleanup(stub.stop)
        self.observe = bind_observed_install_source(destination=f.destination,
            preparation_root=Path('/private/prepared'), install_root=Path('/private/install'),
            install_enrollment_sha256=f.pins.enrollment_sha256,
            installer_unit='installer.service', locator=self.locator, verify_sealed_claim=lambda i: i == self.intent)

    def test_observes_actual_process_without_final_evidence_or_writer_lock(self):
        result = self.observe(self.fixture.destination)
        self.assertEqual(result.selected, self.active.process)
        self.assertEqual(result.install_original_sha256, digest(self.original))
        self.release.read_release_original.assert_called_once_with(self.intent)
        self.release.release_transaction.assert_not_called()
        self.preparation['verify_protected_prepared'].assert_called_with(self.fixture.locator, self.fixture.prepared)

    def test_missing_or_incomplete_release_is_not_success(self):
        self.release.read_release_original.return_value = None
        with self.assertRaises(Hold):
            self.observe(self.fixture.destination)
        self.release.read_release_original.side_effect = RuntimeError('incomplete phases')
        with self.assertRaisesRegex(RuntimeError, 'incomplete phases'):
            self.observe(self.fixture.destination)

    def test_original_process_and_formation_substitution_rejected(self):
        for key in ('selected', 'enrollment_sha256', 'continuation_sha256', 'entry_sha256'):
            old = self.original[key]
            self.original[key] = 'foreign'
            with self.subTest(key=key), self.assertRaises(Hold):
                self.observe(self.fixture.destination)
            self.original[key] = old
        self.original['formation']['source_commit'] = 'f'*40
        with self.assertRaises(Hold):
            self.observe(self.fixture.destination)

    def test_mid_observation_process_drift_rejected(self):
        self.preparation['observe_active'].side_effect = [self.active, self.fixture.prior]
        with self.assertRaises(Hold):
            self.observe(self.fixture.destination)

    def test_real_phase_verifier_checks_exact_process_and_terminal(self):
        from uif.stokowski_foo_release_owner import FooReleaseOwner
        from uif.handoff_store import wire
        from hashlib import sha256
        f = self.fixture
        binding = dict(schema='uif.foo-dynamic-release-binding/1',
            intent=asdict(self.intent), inputs=mapping(f.inputs))
        operation = sha256(wire(binding)).hexdigest()
        self.rows['release-' + self.locator.operation + '.json'] = binding
        process = dict(MainPID=str(self.active.process.pid), InvocationID=self.active.process.invocation)
        phases = dict(intent=dict(manifest_sha256=f.inputs.manifest_sha256,
            baseline_sha256=f.inputs.baseline_sha256, action='apply',
            predecessor=dict(MainPID=str(f.prior.process.pid), InvocationID=f.prior.process.invocation),
            holds=['synthetic pause']), stopped=dict(process=dict(MainPID='0')),
            files=dict(manifest_sha256=f.inputs.manifest_sha256), started=dict(process=process),
            terminal=dict(status='installed-paused', operation_id=operation,
                manifest_sha256=f.inputs.manifest_sha256, baseline_sha256=f.inputs.baseline_sha256,
                holds=['synthetic pause'], process=process))
        with patch(MODULE+'FooReleaseOwner', FooReleaseOwner), \
                patch.object(FooReleaseOwner, '_phases', return_value=phases), \
                patch.object(FooReleaseOwner, '_inputs', return_value=({'holds': ['synthetic pause']}, [])):
            f.helper.process.return_value = process
            self.assertEqual(self.observe(f.destination).selected, self.active.process)
            f.helper.selected_postimages.assert_called_with([], 'apply')
            f.helper.live.assert_called()
            phases['terminal']['operation_id'] = 'e'*64
            with self.assertRaises(Hold):
                self.observe(f.destination)
