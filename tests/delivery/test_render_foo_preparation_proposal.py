"""Qualify detached proposals with the real preparation owner and release helper."""
from copy import deepcopy
from dataclasses import asdict
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools.delivery import render_foo_preparation_proposal as renderer
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_install_handoff import Active
from uif.stokowski_foo_release_preparation_owner import prepare_foo_install_original
from uif.stokowski_normal_delivery_transport import continuation_document
from uif.stokowski_normal_terminal_completion import continuation_fingerprint
import test_stokowski_normal_terminal_completion as publication_fixture

HELPER = renderer.dynamic_release
PIN = renderer._pin
OWNER = 'uif.stokowski_foo_release_preparation_owner.'
PREPARATION = 'uif.stokowski_foo_install_preparation.'
PUBLISHER = 'uif.stokowski_foo_independent_probe_owner.'
ASSESS = 'assess/ordinary_assessment_site.example.py'


class ProposalTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stage = self.root / 'stage'
        self.maintenance = self.root / 'maintenance'
        self.selector = self.root / 'commissioned' / 'selection.json'
        self.entry = self.stage / 'launch.py'
        self.preparation_root = self.root / 'preparation'
        self.preparation_root.mkdir(mode=0o700)
        self.helper_path = self.root / 'apply_foo_dynamic_release.py'
        self.baseline_path = self.root / 'baseline'
        self.bundle = self.root / 'bundle'
        self.profile_path = self.root / 'profile'
        self.canonical_path = self.root / 'canonical'
        self.final_selection = self.root / 'final-selection'
        self.input_root = self.root / 'publisher-input'
        self.pins = {name: self.root / name for name in (
            'review', 'rollback', 'enrollment', 'source', 'successor_source', 'checkpoint')}
        for name, value in dict(STAGE=self.stage, PACKAGE=self.stage / 'package',
                                MAINTENANCE=self.maintenance, SELECTION=self.selector).items():
            self.enterContext(patch.object(HELPER, name, value))
        p = publication_fixture.Fixture()
        p.setup(self)
        self.proof = p.proof
        candidate = self.proof.candidate.binding
        self.owner = ControlProcessIdentity(os.getpid(), 'a' * 32)
        # Use distinct synthetic peers, separate from this test process.
        self.installer = ControlProcessIdentity(os.getpid() + 1, 'b' * 32)
        self.native = ControlProcessIdentity(os.getpid() + 2, 'c' * 32)
        self.operation = '2' * 32
        self.canonical = {'binding': asdict(candidate), 'pr': {'state': 'MERGED', 'number': 12,
            'url': f'https://github.com/{candidate.repo}/pull/12', 'mergedAt': '2026-12-12T00:00:00Z',
            'headRefOid': candidate.candidate, 'baseRefName': candidate.base,
            'headRefName': candidate.branch, 'headRepository': {'nameWithOwner': candidate.repo},
            'mergeCommit': {'oid': 'a' * 40}}}
        self.final = {'schema': 'synthetic prior final evidence'}
        self.argv = [str(self.stage / 'venv/bin/python3.12'), str(self.entry)]
        self.interpreter = b'synthetic pinned interpreter'
        self.authority = b'{"schema":"synthetic-pinned-authority"}'
        self.old_site, self.new_site = b'# prior assessment site\n', b'# successor assessment site\n'
        self.old_site_name = 'ordinary_assessment_site.prior.py'

        def launcher(site_name, site):
            return f'_mixed_site = _module_bytes({site_name!r}, {PIN(site)!r})\n'.encode()

        def selector(entry):
            return wire(dict(schema='uif.stokowski-commissioned-normal/1', stage=str(self.stage),
                unit=HELPER.UNIT, launcher_sha256=PIN(entry), interpreter_sha256=PIN(self.interpreter),
                authority_config_sha256=PIN(self.authority)))

        self.old_entry = launcher(self.old_site_name, self.old_site)
        self.new_entry = launcher(Path(ASSESS).name, self.new_site)
        self.old_selector, self.new_selector = selector(self.old_entry), selector(self.new_entry)
        self.prior = Active(self.native, '1' * 40, '2' * 64, digest(self.final),
                            digest(self.argv), PIN(self.old_entry))
        self.prepared = dict(release_sha256='3' * 64, artifact_sha256='4' * 64,
            recipe_sha256='5' * 64, source_tree='6' * 40, argv_sha256=digest(self.argv))
        self.destination = dict(repository=p.proof.candidate.binding.repo, unit=HELPER.UNIT,
            selection_path=str(self.final_selection), receipt_root=str(self.root / 'receipts'),
            entry_path=str(self.entry))
        self.artifacts = dict(helper=Path(HELPER.__file__).read_bytes(),
            baseline=wire({'schema': 'uif.foo-dynamic-baseline/1'}), checkpoint=b'settlement',
            rollback_original=b'rollback original', enrollment=wire({'owner': 'synthetic installer'}))
        self.effects = []
        for name, forward, rollback in [('launch.py', self.new_entry, self.old_entry),
                ('selection.json', self.new_selector, self.old_selector),
                (ASSESS, self.new_site, None)]:
            self.artifacts['forward/' + name] = forward
            meta = dict(uid=0, gid=0, mode=0o444, acl=None)
            if rollback is not None:
                self.artifacts['rollback/' + name] = rollback
            self.effects.append(dict(member=name, target=str(HELPER.target(name)),
                after_sha256=PIN(forward), before_sha256=None if rollback is None else PIN(rollback),
                before_metadata=None if rollback is None else meta.copy(),
                after_metadata=meta if rollback is not None else dict(uid=0, gid=1000, mode=0o440, acl=None),
                rollback='restore-verified-absence' if rollback is None else 'restore-preimage'))
        profile = dict(schema='uif.foo-release-preparation-owner/1', owner_unit='release.service',
            installer_unit='installer.service', native_unit=HELPER.UNIT,
            preparation_root=str(self.preparation_root), install_root=str(self.root / 'install'),
            input_root=str(self.input_root), publisher_enrollment_sha256='f' * 64,
            canonical_path=str(self.canonical_path), canonical_sha256=digest(self.canonical),
            inputs=dict(helper=str(self.helper_path), helper_sha256=PIN(self.artifacts['helper']),
                bundle=str(self.bundle), baseline=str(self.baseline_path),
                baseline_sha256=PIN(self.artifacts['baseline']), manifest_sha256=None),
            pins={name + '_path': str(path) for name, path in self.pins.items()},
            destination=self.destination)
        profile['pins'].update(rollback_sha256=PIN(self.artifacts['rollback_original']),
            checkpoint_sha256=PIN(self.artifacts['checkpoint']),
            enrollment_sha256=digest(json.loads(self.artifacts['enrollment'])))
        self.publication = dict(schema='uif.foo-protected-publish-probe-input/1',
            publisher_enrollment_sha256=profile['publisher_enrollment_sha256'], operation=self.operation,
            continuation_sha256=continuation_fingerprint(p.proof),
            continuation=continuation_document(p.proof))
        self.request = dict(profile=profile, publication=self.publication, canonical=self.canonical,
            operation=self.operation, observations=dict(owner=asdict(self.owner),
                installer=asdict(self.installer), prior=asdict(self.prior)), prepared=self.prepared)
        self.bind_manifest(self.effects, self.request, self.artifacts)

    def bind_manifest(self, effects, request, artifacts):
        """Enroll new synthetic pins to give malformed structures a fair contract check."""
        manifest = artifacts['manifest'] = wire(dict(schema='uif.foo-dynamic-release/1',
            effects=effects, installed=False, state_effects=False))
        profile = request['profile']
        profile['inputs']['manifest_sha256'] = PIN(manifest)

        def source(commit, release, argv, entry, selection):
            return dict(schema='uif.foo-preparation-source/1', repository=self.destination['repository'],
                unit=HELPER.UNIT, source_commit=commit, release_sha256=release, argv_sha256=argv,
                entry_sha256=PIN(entry), selection_sha256=PIN(selection), manifest_sha256=PIN(manifest),
                baseline_sha256=profile['inputs']['baseline_sha256'])

        current = source(self.prior.source_commit, self.prior.release_sha256, self.prior.argv_sha256,
                         self.old_entry, self.old_selector)
        successor = source(self.canonical['pr']['mergeCommit']['oid'], self.prepared['release_sha256'],
                           self.prepared['argv_sha256'], self.new_entry, self.new_selector)
        artifacts['source'] = wire(current)
        profile['pins'].update(source_sha256=digest(current), successor_source_sha256=digest(successor))

    def provision_fixture(self, result):
        self.write(self.helper_path, self.artifacts['helper'])
        self.write(self.baseline_path, self.artifacts['baseline'])
        self.write(self.bundle / 'manifest.json', self.artifacts['manifest'])
        for name, raw in self.artifacts.items():
            if '/' in name:
                self.write(self.bundle / name, raw)
        for path, raw in [
            (self.entry, self.old_entry), (self.selector, self.old_selector),
            (self.stage / 'venv/bin/python3.12', self.interpreter),
            (self.stage / 'selector-v1/remote-authority.json', self.authority),
            (self.maintenance / self.old_site_name, self.old_site),
            (self.profile_path, result['profile-proposal.json']),
            (self.canonical_path, wire(self.canonical)),
            (self.final_selection, wire(self.final)),
            (self.input_root / ('publish-' + self.operation + '.json'), wire(self.publication)),
            (self.pins['review'], result['review-proposal.json']),
            (self.pins['successor_source'], result['successor-source-proposal.json']),
            *((self.pins[name], self.artifacts[name]) for name in ('enrollment', 'checkpoint', 'source')),
            (self.pins['rollback'], self.artifacts['rollback_original']),
        ]:
            self.write(path, raw)

    def write(self, path, raw):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        path.chmod(0o444)

    def bind_consumer(self):
        # The unprivileged fixture supplies only OS-bound identity/custody reads.
        # Bundle parsing, protection pin closure, selected postimages, canonical
        # validation, protected-original format and prepared output are production code.
        read = HELPER.read
        metadata = HELPER.metadata

        def fixture_path(path):
            self.assertTrue(path.is_relative_to(self.root))

        def fixture_read(path, *, root=False, **kwargs):
            fixture_path(path)
            return read(path, **kwargs)

        def fixture_metadata(path):
            fixture_path(path)
            return {**metadata(path), 'uid': 0, 'gid': 0}

        def fixture_record(path):
            return json.loads(fixture_read(path))

        processes = {'release.service': self.owner, 'installer.service': self.installer,
                     HELPER.UNIT: self.native}
        for stub in (patch.object(HELPER, 'read', fixture_read),
            patch.object(HELPER, 'metadata', fixture_metadata),
            patch.object(HELPER, 'protected_parents', fixture_path),
            patch(PREPARATION + 'FooReleaseOwner._helper', return_value=HELPER),
            patch(OWNER + 'protected_record', fixture_record),
            patch(PREPARATION + 'protected_record', fixture_record),
            patch(PUBLISHER + 'protected_record', fixture_record),
            patch(OWNER + 'bind_control_systemd_identity', side_effect=lambda unit: lambda: processes[unit]),
            patch(OWNER + 'os.getresuid', return_value=(0, 0, 0)),
            patch('uif.stokowski_foo_production_readbacks._bound_foo_systemd_destination',
                  return_value=(lambda: self.native, lambda pid: self.argv,
                                lambda: PIN(fixture_read(self.entry))))):
            self.enterContext(stub)

    def run_owner(self, result):
        profile = json.loads(result['profile-proposal.json'])
        return prepare_foo_install_original(profile_path=self.profile_path,
            profile_sha256=digest(profile), check_only=True)

    def test_deterministic_output_consumed_by_real_preparation_owner_and_helper(self):
        result = renderer.render(self.request, self.artifacts)
        self.assertEqual(result, renderer.render(deepcopy(self.request), dict(self.artifacts)))
        review = json.loads(result['review-proposal.json'])
        self.assertNotIn('approval_sha256', review['prepared'])
        self.provision_fixture(result)
        self.bind_consumer()
        record = self.run_owner(result)
        self.assertEqual(record['pins'], json.loads(result['profile-proposal.json'])['pins'])
        self.assertEqual(record['operation'], self.operation)
        self.assertEqual(list(self.preparation_root.iterdir()), [])

    def test_consumer_rejects_drift_in_bundle_and_active_postimage(self):
        result = renderer.render(self.request, self.artifacts)
        self.provision_fixture(result)
        self.bind_consumer()
        paths = [self.bundle / 'forward' / ASSESS, self.selector, self.maintenance / self.old_site_name]
        for path in paths:
            raw = path.read_bytes()
            path.chmod(0o600)
            self.write(path, raw + b' changed')
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                self.run_owner(result)
            path.chmod(0o600)
            self.write(path, raw)
        self.entry.chmod(0o400)
        with self.assertRaisesRegex(ValueError, 'custody differs'):
            self.run_owner(result)
        self.assertEqual(list(self.preparation_root.iterdir()), [])

    def test_original_drift_is_rejected(self):
        for name, raw in self.artifacts.items():
            changed = dict(self.artifacts, **{name: raw + b' drift'})
            with self.subTest(name=name), self.assertRaises(ValueError):
                renderer.render(self.request, changed)
        for name in ('forward/' + ASSESS, 'rollback/launch.py'):
            changed = dict(self.artifacts)
            del changed[name]
            with self.subTest(name=name), self.assertRaisesRegex(Hold, 'original_pin'):
                renderer.render(self.request, changed)

    def test_invalid_members_and_custody_are_rejected_with_independent_pins(self):
        mutations = (
            ('foreign target', lambda e: e[0].update(target=str(self.root / 'unrelated'))),
            ('unsupported package', lambda e: e[0].update(member='package/unrelated.py')),
            ('traversal', lambda e: e[2].update(member='assess/../ordinary_assessment_site.example.py')),
            ('duplicate member', lambda e: e.append(deepcopy(e[0]))),
            ('missing assessment', lambda e: e.pop()),
            ('missing before metadata', lambda e: e[0].pop('before_metadata')),
            ('missing after metadata', lambda e: e[1].pop('after_metadata')),
            ('missing absence metadata', lambda e: e[2].pop('before_metadata')),
            ('false absence metadata', lambda e: e[2].update(before_metadata=e[0]['before_metadata'])),
            ('unowned before', lambda e: e[0]['before_metadata'].update(uid=1000)),
            ('unsafe after mode', lambda e: e[0]['after_metadata'].update(mode=0o664)),
            ('malformed ACL', lambda e: e[0]['after_metadata'].update(acl='xyz')),
            ('boolean identity', lambda e: e[0]['after_metadata'].update(uid=False)),
            ('incorrect assessment custody', lambda e: e[2]['after_metadata'].update(gid=0)),
            ('incorrect rollback disposition', lambda e: e[0].update(rollback='restore-verified-absence')),
        )
        for label, mutate in mutations:
            effects, request, artifacts = deepcopy(self.effects), deepcopy(self.request), dict(self.artifacts)
            mutate(effects)
            self.bind_manifest(effects, request, artifacts)
            with self.subTest(label=label), self.assertRaises(ValueError):
                renderer.render(request, artifacts)

    def test_operation_publication_canonical_process_and_successor_drift(self):
        for mutate in (
            lambda r: r.update(operation='f'*32),
            lambda r: r['canonical']['pr'].update(state='OPEN'),
            lambda r: r['observations'].update(owner=r['observations']['installer']),
            lambda r: r['prepared'].update(argv_sha256='f'*64),
            lambda r: r['prepared'].update(approval_sha256='f'*64),
            lambda r: r['publication'].update(continuation_sha256='f'*64),
            lambda r: r['profile']['destination'].update(selection_path=str(self.selector)),
        ):
            changed = deepcopy(self.request)
            mutate(changed)
            with self.assertRaises(Hold):
                renderer.render(changed, self.artifacts)
