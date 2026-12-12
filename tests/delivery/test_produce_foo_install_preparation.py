"""Join synthetic protected originals through the producer and real consumers."""
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from tools.delivery import apply_foo_dynamic_release as helper_source
from tools.delivery import prepare_foo_install_original as prepare_cli
from tools.delivery import produce_foo_install_preparation as producer
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from uif.stokowski_foo_install_source import read_prepared_install
from uif.stokowski_foo_normal_install_handoff import _canonical
from uif.stokowski_foo_release_preparation_owner import _mapping
from uif.stokowski_normal_delivery_transport import continuation_document
from uif.stokowski_normal_terminal_completion import continuation_fingerprint
import test_stokowski_foo_install_preparation as preparation_fixture
import test_stokowski_foo_publication_completion as publication_fixture

PRODUCER = 'tools.delivery.produce_foo_install_preparation.'
CONSUMER = 'uif.stokowski_foo_release_preparation_owner.'


def pin(raw):
    return sha256(raw).hexdigest()


class ProductionPreparationTests(TestCase):
    def setUp(self):
        f = self.fixture = preparation_fixture.PreparationTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        p = publication_fixture.PublicationCompletion()
        p.addCleanup = self.addCleanup
        p.setUp()
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.prepared_root = root / 'prepared'
        self.prepared_root.mkdir(mode=0o700)
        self.production_profile = Path('/synthetic/production.json')
        self.consumer_profile = Path('/synthetic/reviewed-profile.json')
        build_path = Path('/synthetic/build.json')
        canonical_path = Path('/synthetic/canonical.json')
        input_root = Path('/synthetic/publisher-input')
        self.publication_path = input_root / ('publish-' + p.operation + '.json')
        self.target = self.prepared_root / ('prepared-' + p.operation + '.json')
        self.records = f.records
        self.operation = p.operation
        witness = _canonical(p.proof, p.canonical)
        f.locator = replace(f.locator, operation=p.operation,
            continuation_sha256=continuation_fingerprint(p.proof),
            canonical_sha256=digest(witness))
        f.destination = replace(f.destination, repository=p.proof.candidate.binding.repo,
            unit=helper_source.UNIT, entry_path=helper_source.target('launch.py'))
        before_entry = b'# previous launcher\n'
        def raw_selector(entry):
            return wire(dict(schema='uif.stokowski-commissioned-normal/1',
                stage=str(helper_source.STAGE), unit=helper_source.UNIT, launcher_sha256=pin(entry),
                interpreter_sha256='b'*64, authority_config_sha256='c'*64))
        f.selector, f.old_selector = raw_selector(f.entry), raw_selector(before_entry)
        f.prior = replace(f.prior, entry_sha256=pin(before_entry))
        f.prepared = replace(f.prepared, source_commit=witness['merge_commit'], prior=f.prior,
                             selection_sha256=pin(f.selector))
        metadata = dict(uid=0, gid=1000, mode=0o440, acl=None)
        effects = []
        for member, forward, rollback in (
                ('launch.py', f.entry, before_entry),
                ('selection.json', f.selector, f.old_selector),
                ('assess/ordinary_assessment_site.test.py', b'# Assess site\n', None)):
            f.files[f.inputs.bundle / 'forward' / member] = forward
            if rollback is not None:
                f.files[f.inputs.bundle / 'rollback' / member] = rollback
            effects.append(dict(member=member, target=str(helper_source.target(member)),
                before_sha256=None if rollback is None else pin(rollback), after_sha256=pin(forward),
                before_metadata=None if rollback is None else metadata, after_metadata=metadata,
                rollback='restore-verified-absence' if rollback is None else 'restore-preimage'))
        manifest = wire(dict(schema='uif.foo-dynamic-release/1', installed=False,
                             state_effects=False, effects=effects))
        helper = b'# pinned helper original\n'
        f.files[f.inputs.bundle / 'manifest.json'] = manifest
        f.files[f.inputs.helper] = helper
        f.inputs = replace(f.inputs, helper_sha256=pin(helper), manifest_sha256=pin(manifest))
        b = p.proof.candidate.binding
        checkpoint = wire(dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256, run=b.run,
            state='publish', phase='transition', normal_delivery_control_request_id=p.proof.control_request_id,
            normal_delivery_receipt_sha256=p.proof.receipt_sha256,
            normal_delivery_authority_attempt_id=p.proof.claim.attempt_id))
        f.files[f.pins.checkpoint_path] = checkpoint
        f.source_row = f.source_record(f.prior, pin(f.old_selector))
        f.successor_row = f.source_record(f.prepared, pin(f.selector))
        f.pins = replace(f.pins, checkpoint_sha256=pin(checkpoint), source_sha256=digest(f.source_row),
                         successor_source_sha256=digest(f.successor_row))
        f.helper.SELECTION = helper_source.SELECTION
        f.helper.bundle.side_effect = helper_source.bundle
        f.live.return_value = (f.prior.process, f.prior.argv_sha256, f.prior.entry_sha256)
        self.processes = {
            'release.service': ControlProcessIdentity(os.getpid(), 'a'*32),
            'installer.service': f.owner.return_value.process, helper_source.UNIT: f.prior.process}
        pins = _mapping(f.pins)
        pins.pop('review_sha256')
        profile = dict(schema='uif.foo-release-preparation-owner/1', owner_unit='release.service',
            installer_unit='installer.service', native_unit=helper_source.UNIT,
            preparation_root=str(self.prepared_root), install_root='/synthetic/installer',
            input_root=str(input_root), publisher_enrollment_sha256='f'*64,
            canonical_path=str(canonical_path), canonical_sha256=digest(p.canonical),
            destination=_mapping(f.destination), inputs=_mapping(f.inputs), pins=pins)
        publication = decode(wire(dict(schema='uif.foo-protected-publish-probe-input/1',
            operation=p.operation, publisher_enrollment_sha256=profile['publisher_enrollment_sha256'],
            continuation_sha256=f.locator.continuation_sha256,
            continuation=continuation_document(p.proof))))
        self.build = dict(schema=producer.RELEASE_SCHEMA, locator=asdict(f.locator),
            repository=f.destination.repository, source_commit=witness['merge_commit'],
            inputs=profile['inputs'], prepared={k: getattr(f.prepared, k) for k in
                ('release_sha256', 'artifact_sha256', 'recipe_sha256', 'source_tree', 'argv_sha256')})
        self.row = dict(schema=producer.SCHEMA, profile=profile, locator=asdict(f.locator),
            publication_sha256=digest(publication), build_path=str(build_path),
            build_sha256=digest(self.build))
        self.records.update({self.production_profile: self.row, self.publication_path: publication,
            canonical_path: p.canonical, build_path: self.build, f.pins.source_path: f.source_row,
            f.destination.selection_path: f.final})

        def protected(path, *, secret=False):
            if path == self.target:
                return decode(path.read_bytes(), limit=65536)
            try:
                return deepcopy(self.records[path])
            except KeyError:
                raise FileNotFoundError(path) from None

        def systemd(unit):
            return lambda: self.processes[unit]

        for stub in (patch(PRODUCER+'protected_record', side_effect=protected),
            patch(CONSUMER+'protected_record', side_effect=protected),
            patch('uif.stokowski_foo_independent_probe_owner.protected_record', side_effect=protected),
            patch('uif.stokowski_foo_install_source.protected_record', side_effect=protected),
            patch(PRODUCER+'bind_control_systemd_identity', side_effect=systemd),
            patch(CONSUMER+'bind_control_systemd_identity', side_effect=systemd),
            patch(PRODUCER+'bind_foo_live_destination_observer', return_value=f.live),
            patch(PRODUCER+'os.getresuid', return_value=(0, 0, 0)),
            patch.object(helper_source, 'read', f.helper.read)):
            self.enterContext(stub)

    def produce(self):
        return producer.produce_foo_install_preparation(profile_path=self.production_profile,
                                                        profile_sha256=digest(self.row))

    def test_canonical_sibling_round_trip(self):
        profile = self.row['profile']
        sibling = self.publication_path.with_name('canonical-' + self.operation + '.json')
        self.records[sibling] = self.records.pop(Path(profile['canonical_path']))
        profile['canonical_path'] = str(sibling)
        self._round_trip()

    def test_denies_wrong_sibling_and_other_overlapping_inputs(self):
        profile = self.row['profile']
        root = self.publication_path.parent
        leaf = 'canonical-' + self.operation + '.json'
        other = 'a' * 32 if self.operation != 'a' * 32 else 'b' * 32
        for path in (self.publication_path, root / 'canonical-other.json', root / 'other' / leaf,
                     root / ('canonical-' + other + '.json'), root):
            with self.subTest(path=path), self.assertRaisesRegex(Hold, 'foo_install_site_separation'):
                profile['canonical_path'] = str(path)
                self.produce()
        profile['canonical_path'] = str(root / leaf)
        self.row['build_path'] = str(root / 'build.json')
        with self.assertRaisesRegex(Hold, 'foo_install_site_separation'):
            self.produce()

    def test_only_provisions_through_real_reviewed_preparation_consumer(self):
        self._round_trip()

    def _round_trip(self):
        files = self.produce()
        self.assertEqual(files, self.produce())
        review = decode(files['review-proposal.json'], limit=65536)
        profile = decode(files['profile-proposal.json'], limit=65536)
        f = self.fixture
        self.assertEqual(review['prepared']['prior']['selection_sha256'], digest(f.final))
        self.assertNotIn('approval_sha256', review['prepared'])
        self.assertFalse(self.target.exists())
        args = ['--profile', str(self.consumer_profile), '--profile-sha256', digest(profile),
            '--production-profile', str(self.production_profile), '--production-profile-sha256',
            digest(self.row)]
        with redirect_stdout(StringIO()) as out:
            with self.assertRaises(FileNotFoundError):
                prepare_cli.main(args)
            self.assertFalse(self.target.exists())

            # Simulate the independent keeper's separate approval/provisioning step.
            self.records[self.consumer_profile] = profile
            f.files[f.pins.review_path] = files['review-proposal.json']
            self.records[f.pins.successor_source_path] = decode(files['successor-source-proposal.json'])
            with self.assertRaisesRegex(Hold, 'foo_preparation_production_profile_changed'):
                prepare_cli.main([*args, '--profile-sha256', 'f'*64])
            self.assertFalse(self.target.exists())
            prepare_cli.main([*args, '--check'])
            self.assertFalse(self.target.exists())
            prepare_cli.main(args)
        self.assertIn('"status": "prepared"', out.getvalue())
        retained = self.target.stat()
        self.assertEqual(retained.st_mode & 0o777, 0o600)
        with redirect_stdout(StringIO()):
            prepare_cli.main(args)
        self.assertEqual(self.target.stat().st_ino, retained.st_ino)
        locator = ProbeOriginalLocator(self.operation, f.locator.continuation_sha256)
        inputs, pins = read_prepared_install(preparation_root=self.prepared_root, locator=locator,
            install_enrollment_sha256=f.pins.enrollment_sha256)
        self.assertEqual(inputs, f.inputs)
        self.assertEqual(pins.review_sha256, pin(files['review-proposal.json']))
        f.helper.live.assert_not_called()
        f.helper.process.assert_not_called()

    def test_preserves_absent_predecessor_final_evidence(self):
        del self.records[self.fixture.destination.selection_path]
        review = decode(self.produce()['review-proposal.json'])
        self.assertIsNone(review['prepared']['prior']['selection_sha256'])

    def test_missing_original_and_foreign_build_rejected(self):
        publication = self.records.pop(self.publication_path)
        with self.assertRaises(FileNotFoundError):
            self.produce()
        self.records[self.publication_path] = publication
        self.build['source_commit'] = 'f'*40
        self.row['build_sha256'] = digest(self.build)
        with self.assertRaisesRegex(Hold, 'foo_production_build'):
            self.produce()
        self.assertEqual(list(self.prepared_root.iterdir()), [])

    def test_rehashed_checkpoint_must_match_the_current_publish_original(self):
        f = self.fixture
        stale = decode(f.files[f.pins.checkpoint_path])
        stale['normal_delivery_authority_attempt_id'] = 'another-publish-attempt'
        f.files[f.pins.checkpoint_path] = wire(stale)
        self.row['profile']['pins']['checkpoint_sha256'] = pin(wire(stale))
        with self.assertRaisesRegex(Hold, 'foo_production_checkpoint'):
            self.produce()

    def test_changed_owner_or_unexpected_pin_refuses(self):
        with self.assertRaisesRegex(Hold, 'foo_production_profile'):
            producer.produce_foo_install_preparation(profile_path=self.production_profile,
                                                    profile_sha256='0'*64)
        f = self.fixture
        f.live.side_effect = [f.live.return_value,
            (ControlProcessIdentity(999, '7'*32), f.prior.argv_sha256, f.prior.entry_sha256)]
        with self.assertRaisesRegex(Hold, 'foo_production_owner_changed'):
            self.produce()
        self.assertFalse(self.target.exists())

    def test_forward_and_rollback_byte_drift_refused(self):
        f = self.fixture
        for member in ('forward/launch.py', 'rollback/launch.py'):
            path = f.inputs.bundle / member
            original = f.files[path]
            f.files[path] = original + b' drift'
            with self.subTest(member=member), self.assertRaisesRegex(ValueError, 'payload pin differs'):
                self.produce()
            f.files[path] = original
