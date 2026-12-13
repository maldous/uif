"""Exercise detached protected SOURCE inputs through the existing consumers."""
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import asdict, replace
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

import test_stokowski_foo_metadata_startup as startup
import test_stokowski_foo_plan_adoption as adoption
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_plan_ready import Selection

spec = importlib.util.spec_from_file_location('metadata_approval_importer',
    Path(__file__).resolve().parents[2] / 'tools/delivery/adopt_foo_metadata_approval.py')
importer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(importer)


class ApprovalImport(IsolatedAsyncioTestCase):
    put_approval = adoption.Adoption.put_approval
    read = adoption.Adoption.read
    publish = adoption.Adoption.publish

    def setUp(self):
        adoption.Adoption.setUp(self)
        async def inline(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        self.enterContext(patch('asyncio.to_thread', inline))
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        source_root = Path('/protected-source')
        self.first_root = Path('/source-approvals')
        self.journal = self.tmp / 'publication'
        self.journal.mkdir()
        self.first_path = self.first_root / 'first-standing-source.json'
        checkout = self.fixture.source()
        source = checkout.source
        self.selected = source_root / 'UIF.json'
        prior = replace(source, base='c'*40, head='c'*40)
        self.previous = dict(schema='uif.ordinary-standing-source/1', project='UIF', source=asdict(prior))
        self.files[self.selected] = wire(self.previous)
        self.checkout = checkout
        self.observe_source = Mock(return_value=checkout)
        self.native_client = self.enterContext(patch.object(importer,
            'bind_native_publisher_source_client', return_value=self.observe_source))
        self.config_path, self.profile_path, self.metadata_path, self.decision_path = (
            Path('/enrollment') / name for name in ('config', 'profile', 'metadata', 'decision'))
        directory_fields = ('workspace_root', 'plan_heads', 'plan_records', 'stage_policies',
                            'admission_leaves', 'publisher_journal')
        config = asdict(self.config) | {'schema': 'uif.foo-normal-owner-configuration/1'}
        self.assertIsNone(config.pop('writer_barrier'))  # Version 1 has no writer enrollment.
        self.assertIsNone(config.pop('physical_release_sha256'))  # Only the isolated v3 profile carries this.
        for key in directory_fields:
            config[key] = str(config[key])
        for key in ('publisher_endpoint', 'control_endpoint', 'native_workspace_endpoint'):
            config[key]['path'] = str(config[key]['path'])
        profile = dict(schema='uif.foo-normal-source-owner-profile/1',
            installation_sha256=self.config.installation_sha256, release_sha256=self.config.release_sha256,
            socket='/native/source.sock', source_unit='source.service', native_unit='native.service',
            native_gid=1000, source_root=str(source_root), approval_root=str(self.first_root),
            publication_journal=str(self.journal), refresh_journal='/source-refresh')
        metadata = dict(schema='uif.foo-source-metadata/1', owner_sha256=digest(config),
            source_profile_sha256=digest(profile), approval_root=str(self.plan_root),
            stage_approval_root=str(self.stage_root), outbox='/outbox', event_root='/release-events')
        self.name = 'approved-' + self.subject + '.json'
        self.plan_path, self.stage_path = self.plan_root / self.name, self.stage_root / self.name
        plan, stage = self.read(self.plan_path), self.read(self.stage_path)
        del self.files[self.plan_path], self.files[self.stage_path]
        f = self.fixture
        self.selection = Selection(f.installation, 'UIF', f.hint.issue_id, f.hint.scope_sha256,
            digest(asdict(source)), plan['approved_policy_sha256'], stage['approved_policy_sha256'])
        first = dict(schema='uif.foo-approved-first-standing-source/1',
            installation_sha256=f.installation, release_sha256=self.config.release_sha256,
            selection=asdict(self.selection), predecessor_sha256=digest(self.previous), source=asdict(source))
        self.decision = dict(schema='uif.foo-source-metadata-approval/1', metadata_sha256=digest(metadata),
                             plan=plan, stage=stage, first_standing_source=first)
        self.files.update({self.config_path: wire(config), self.profile_path: wire(profile),
                           self.metadata_path: wire(metadata), self.decision_path: wire(self.decision)})
        self.args = dict(configuration=self.config_path, configuration_sha256=digest(config),
            source_profile=self.profile_path, source_profile_sha256=digest(profile),
            metadata=self.metadata_path, metadata_sha256=digest(metadata),
            decision=self.decision_path, decision_sha256=digest(self.decision))
        self.writes = []
        for symbol, value in (
            ('protected_record', self.read),
            ('_protected_directory', lambda path, uid: nullcontext(path)),
            ('_read_record_at', lambda path, name, uid: self.files.get(path / name)),
            ('_publish_at', self.retain),
            ('_retain', lambda root, name, raw: self.retain(root, name, raw, 0)),
        ):
            self.enterContext(patch.object(importer, symbol, side_effect=value))
        self.enterContext(patch('uif.stokowski_foo_normal_owner_configuration.protected_record',
                                side_effect=self.read))
        self.enterContext(patch.object(importer.fcntl, 'flock'))
        self.clock = self.enterContext(patch.object(importer.time, 'time', return_value=1000))

    def retain(self, fd, name, raw, uid):
        created = self.publish(fd, name, raw, uid)
        if created:
            self.writes.append(fd / name)
        return created

    def adopt_approval(self, **change):
        return importer.adopt(**(self.args | change))

    def replace_decision(self, decision):
        self.files[self.decision_path] = wire(decision)
        self.args['decision_sha256'] = digest(decision)

    async def test_exact_approval_is_adoptable_by_both_existing_consumers(self):
        result = self.adopt_approval()
        self.assertEqual([self.first_path, self.stage_path, self.plan_path], self.writes)
        self.native_client.assert_called_once_with(endpoint=self.config.native_workspace_endpoint,
                                                   release_sha256=self.config.release_sha256)
        self.assertEqual(2, self.observe_source.call_count)
        self.assertEqual(self.args['decision_sha256'], result['decision_sha256'])
        self.assertTrue(result['plan_created'])
        self.assertTrue(result['stage_created'])
        self.assertIsNone(await self.adopt(None, self.fixture.hint))
        self.assertIn(self.config.plan_heads / (self.fixture.hint.issue_id + '.json'), self.files)
        self.assertEqual('notice', await self.adopt('3'*64, self.fixture.hint))

        first_consumer = startup.FirstStandingSource()
        first_consumer.addCleanup = self.addCleanup
        first_consumer.setUp()
        first_consumer.path.write_bytes(self.files[self.first_path])
        source = startup.owner.bind_first_standing_source(
            config=self.config, source_root=first_consumer.source_root,
            approval_root=first_consumer.approvals, journal_root=first_consumer.journal,
            observe_source=lambda _: self.checkout, verify_configuration=Mock())
        self.assertTrue(source(self.selection, Mock()))
        self.assertEqual(self.decision['first_standing_source']['source'],
                         startup.owner.protected_record(first_consumer.pointer)['source'])

    def test_pins_for_all_protected_enrollment_and_decision_records_are_independent(self):
        for name in ('configuration_sha256', 'source_profile_sha256', 'metadata_sha256', 'decision_sha256'):
            with self.subTest(name=name), self.assertRaises(Hold):
                self.adopt_approval(**{name: '9'*64})
        self.assertEqual([], self.writes)
        proposal = dict(schema='uif.foo-metadata-proposal/1', effects=False, policies={})
        self.replace_decision(proposal)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_decision'):
            self.adopt_approval()
        self.assertEqual([], self.writes)

    def test_wrong_first_source_stage_pair_and_checkout_never_enter_inbox(self):
        first = deepcopy(self.decision)
        first['first_standing_source']['selection']['writable'] = '9'*64
        self.replace_decision(first)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_first'):
            self.adopt_approval()
        bad_stage = deepcopy(self.decision)
        stage = bad_stage['stage']
        stage['policy']['entries'][0]['author_grant_sha256'] = '9'*64
        stage['approved_policy_sha256'] = digest(stage['policy'])
        self.replace_decision(bad_stage)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_pair'):
            self.adopt_approval()
        self.replace_decision(self.decision)
        self.observe_source.return_value = replace(self.checkout, bundle_sha256='9'*64)
        with self.assertRaisesRegex(Hold, 'foo_writable_policy_decision'):
            self.adopt_approval()
        self.observe_source.return_value = replace(self.checkout, current_develop='9'*40)
        with self.assertRaisesRegex(Hold, 'foo_writable_policy_source'):
            self.adopt_approval()
        self.assertEqual([], self.writes)

    def test_expired_and_conflicting_approvals_preserve_existing_bytes(self):
        self.clock.return_value = 2000
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_expired'):
            self.adopt_approval()
        self.clock.return_value = 1000
        self.files[self.stage_path] = b'older approval'
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_inbox_conflict'):
            self.adopt_approval()
        self.assertEqual(b'older approval', self.files[self.stage_path])
        self.assertEqual([], self.writes)

    async def test_interrupted_pair_replays_same_original_and_committed_retry_can_read_back(self):
        def interrupt(fd, name, raw, uid):
            if fd == self.plan_root:
                raise OSError('synthetic interruption')
            return self.retain(fd, name, raw, uid)

        with patch.object(importer, '_publish_at', side_effect=interrupt), self.assertRaises(OSError):
            self.adopt_approval()
        self.assertEqual([self.first_path, self.stage_path], self.writes)
        self.assertIsNone(await self.adopt(None, self.fixture.hint))
        self.assertNotIn(self.config.plan_heads / (self.fixture.hint.issue_id + '.json'), self.files)
        self.assertTrue(self.adopt_approval()['plan_created'])
        originals = dict(self.files)
        self.clock.return_value = 2000
        self.observe_source.reset_mock()
        reply = self.adopt_approval()
        self.observe_source.assert_not_called()
        self.assertFalse(reply['plan_created'])
        self.assertFalse(reply['stage_created'])
        self.assertEqual(originals, self.files)

    def test_changed_standing_source_or_normal_publication_journal_excludes_first_import(self):
        self.files[self.selected] = wire(self.previous | {'source': asdict(self.checkout.source)})
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_first_original'):
            self.adopt_approval()
        self.files[self.selected] = wire(self.previous)
        (self.journal / ('7'*64 + '.publish-intent')).write_bytes(b'synthetic')
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_first_original'):
            self.adopt_approval()
        self.assertEqual([], self.writes)

    async def test_approved_normal_pair_import_does_not_supply_first_transition(self):
        self.replace_decision(self.decision | {'first_standing_source': None})
        result = self.adopt_approval()
        self.assertFalse(result['first_standing_source'])
        self.assertEqual([self.stage_path, self.plan_path], self.writes)
        self.assertEqual('notice', await self.adopt('3'*64, self.fixture.hint))
        self.assertNotIn(self.first_path, self.files)

    def test_unenrolled_process_cannot_write_from_matching_pins(self):
        with patch.object(importer.os, 'getresuid', return_value=(1000, 1000, 1000)):
            with self.assertRaisesRegex(Hold, 'foo_metadata_import_owner'):
                self.adopt_approval()
        self.assertEqual([], self.writes)

    def setup_rotation(self):
        from hashlib import sha256
        from uif.stokowski_cloudflare.ordinary_control_inputs import _plan
        from uif.stokowski_foo_expired_plan import _head, rotation_successor_leaf

        decision = deepcopy(self.decision)
        decision['first_standing_source'] = None
        self.replace_decision(decision)
        old_plan, old_stage = deepcopy(decision['plan']), deepcopy(decision['stage'])
        item = old_plan['policy']['entries'][0]
        item['ordinary']['grant']['valid_until'] = 999
        old_grant = _plan(item['ordinary']).grant
        item['decision_sha256'] = digest(replace(self.fixture.approved, grant=old_grant).proof())
        old_stage['policy']['entries'][0]['author_grant_sha256'] = digest(old_grant.body()['grant'])
        for row in (old_plan, old_stage):
            row['approved_policy_sha256'] = digest(row['policy'])
        self.files[self.plan_path] = wire(old_plan)
        self.files[self.stage_path] = wire(old_stage)
        plan_pin, stage_pin = (row['approved_policy_sha256'] for row in (old_plan, old_stage))
        hint, installation = self.fixture.hint, self.config.installation_sha256
        self.plan_head = self.config.plan_heads / (hint.issue_id + '.json')
        self.stage_head = self.config.stage_policies / ('head-' + hint.issue_id + '.json')
        self.files[self.plan_head] = _head(hint, installation, plan_pin, plan_records=self.config.plan_records)
        self.files[self.stage_head] = _head(hint, installation, stage_pin)
        self.files[self.config.plan_records / ('policy-' + plan_pin + '.json')] = wire(old_plan['policy'])
        self.files[self.config.stage_policies / ('policy-' + stage_pin + '.json')] = wire(old_stage['policy'])
        rotation = dict(schema='uif.foo-approved-expired-plan-rotation/1',
            installation_sha256=installation, release_sha256=self.config.release_sha256,
            subject_sha256=self.subject, prior_plan_head_sha256=sha256(self.files[self.plan_head]).hexdigest(),
            prior_stage_head_sha256=sha256(self.files[self.stage_head]).hexdigest(), prior_valid_until=999,
            plan_policy_sha256=decision['plan']['approved_policy_sha256'],
            stage_policy_sha256=decision['stage']['approved_policy_sha256'], valid_until=1500)
        self.rotation_path = self.plan_root / ('rotation-' + self.subject + '.json')
        self.files[self.rotation_path] = wire(rotation)
        self.leaf = rotation_successor_leaf(rotation)
        self.rotated_plan = self.plan_root / self.leaf / self.name
        self.rotated_stage = self.stage_root / self.leaf / self.name
        return rotation

    def test_same_scope_pair_stages_separately_without_moving_heads_or_incumbent(self):
        rotation = self.setup_rotation()
        before = dict(self.files)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_inbox_conflict'):
            self.adopt_approval()
        reply = self.adopt_approval(rotation_sha256=digest(rotation))
        self.assertEqual(self.leaf, reply['rotation_inbox'])
        self.assertEqual([self.rotated_stage, self.rotated_plan], self.writes)
        self.assertEqual(before, {path: self.files[path] for path in before})
        staged = self.read(self.decision_path)
        self.assertEqual(before[self.rotation_path], self.files[self.rotation_path])
        self.assertEqual(wire(staged['plan']), self.files[self.rotated_plan])
        self.assertEqual(wire(staged['stage']), self.files[self.rotated_stage])

        # An already retained pair is a readback even after SOURCE moves a
        # prior head. This importer still cannot replay or replace anything.
        del self.files[self.plan_head]
        self.clock.return_value = 2000
        retry = self.adopt_approval(rotation_sha256=digest(rotation))
        self.assertFalse(retry['plan_created'])
        self.assertFalse(retry['stage_created'])
        self.assertEqual([self.rotated_stage, self.rotated_plan], self.writes)

    def test_rotation_rejects_independent_pin_wrong_pair_and_changed_prior_head(self):
        rotation = self.setup_rotation()
        pin = digest(rotation)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_rotation'):
            self.adopt_approval(rotation_sha256='f'*64)
        changed = rotation | {'stage_policy_sha256': 'f'*64}
        self.files[self.rotation_path] = wire(changed)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_rotation'):
            self.adopt_approval(rotation_sha256=digest(changed))
        self.files[self.rotation_path] = wire(rotation)
        self.files[self.stage_head] += b'\n'
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_rotation_head'):
            self.adopt_approval(rotation_sha256=pin)
        self.assertEqual([], self.writes)

    def test_rotation_cannot_stage_before_the_exact_prior_expiry(self):
        rotation = self.setup_rotation()
        self.clock.return_value = 998
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_rotation_window'):
            self.adopt_approval(rotation_sha256=digest(rotation))
        self.assertEqual([], self.writes)

    def test_interrupted_rotation_retains_matches_without_touching_incumbents(self):
        rotation = self.setup_rotation()
        pin = digest(rotation)
        before = dict(self.files)

        def interrupt(fd, name, raw, uid):
            if fd == self.rotated_plan.parent:
                raise OSError('synthetic rotation interruption')
            return self.retain(fd, name, raw, uid)

        with patch.object(importer, '_publish_at', side_effect=interrupt), self.assertRaises(OSError):
            self.adopt_approval(rotation_sha256=pin)
        self.assertEqual([self.rotated_stage], self.writes)
        self.assertNotIn(self.rotated_plan, self.files)
        self.assertTrue(self.adopt_approval(rotation_sha256=pin)['plan_created'])
        self.assertEqual(before, {path: self.files[path] for path in before})
        self.assertEqual([self.rotated_stage, self.rotated_plan], self.writes)

    def test_rotation_requires_both_exact_discoverable_incumbent_approvals(self):
        rotation = self.setup_rotation()
        pin = digest(rotation)
        prior_plan = self.files.pop(self.plan_path)
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_rotation_incumbent'):
            self.adopt_approval(rotation_sha256=pin)
        self.files[self.plan_path] = prior_plan
        self.files[self.stage_path] += b'\n'
        with self.assertRaisesRegex(Hold, 'foo_metadata_import_rotation_incumbent'):
            self.adopt_approval(rotation_sha256=pin)
        self.assertEqual([], self.writes)

    def test_rotation_creates_only_canonical_child_directories_under_the_enrolled_roots(self):
        import os
        import stat

        rotation = self.setup_rotation()
        first, second = (self.tmp / name for name in ('plan-inbox', 'stage-inbox'))
        for root in (first, second):
            root.mkdir()
        descriptors = [os.open(root, os.O_RDONLY | os.O_DIRECTORY) for root in (first, second)]
        for fd in descriptors:
            self.addCleanup(os.close, fd)
        old_umask = os.umask(0o077)
        try:
            importer._make_rotation_directories(*descriptors, self.leaf)
        finally:
            os.umask(old_umask)
        staged = {root / self.leaf: (root / self.leaf).stat() for root in (first, second)}
        self.assertTrue(all(stat.S_IMODE(info.st_mode) == 0o755 for info in staged.values()))
        importer._make_rotation_directories(*descriptors, self.leaf)
        self.assertEqual(staged, {path: path.stat() for path in staged})
        self.assertEqual(self.leaf, importer._rotation_input(path=self.rotation_path,
            original_pin=digest(rotation), config=self.config, hint=self.fixture.hint,
            plan_pin=rotation['plan_policy_sha256'], stage_pin=rotation['stage_policy_sha256'])[1])

    def test_changed_scope_pair_uses_empty_canonical_inboxes_not_the_rotation_directory(self):
        self.setup_rotation()
        decision = self.read(self.decision_path)
        old = self.fixture.approved
        scope_pin = '4'*64
        attempt = replace(old.checkout.plan.attempt, scope_sha256=scope_pin)
        checkout = replace(old.checkout, plan=replace(old.checkout.plan, attempt=attempt))
        checkout = replace(checkout, approved_workspace_sha256=digest(checkout.preimage()))
        ordinary = decision['plan']['policy']['entries'][0]['ordinary']
        ordinary['plan']['attempt']['scope_sha256'] = scope_pin
        ordinary['approved_workspace_sha256'] = checkout.approved_workspace_sha256
        decision['plan']['policy']['entries'][0]['decision_sha256'] = digest(
            replace(old, checkout=checkout).proof())
        decision['stage']['policy']['entries'][0]['scope_sha256'] = scope_pin
        hint = replace(self.fixture.hint, scope_sha256=scope_pin)
        subject = digest(asdict(hint))
        for row in (decision['plan'], decision['stage']):
            row['subject_sha256'] = subject
            row['approved_policy_sha256'] = digest(row['policy'])
        self.replace_decision(decision)
        before = dict(self.files)
        reply = self.adopt_approval()
        name = 'approved-' + subject + '.json'
        self.assertEqual(name, reply['inbox_name'])
        self.assertNotIn('rotation_inbox', reply)
        self.assertEqual([self.stage_root / name, self.plan_root / name], self.writes)
        self.assertEqual(before, {path: self.files[path] for path in before})
