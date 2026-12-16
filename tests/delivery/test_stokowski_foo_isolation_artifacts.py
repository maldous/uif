"""Synthetic protected-reader fixtures; no installation or runtime effects."""
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from io import BytesIO
import stat
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import (
    ROLES, DIRECTIONS, bind_foo_isolation_artifacts, _read,
)

MODULE = 'uif.stokowski_foo_isolation_artifacts.'


class IsolationArtifactsTests(TestCase):
    def setUp(self):
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'old', '4'*64, '5'*64, '6'*64)
        self.files = {}
        self.file_metadata = {}
        self.enrollment = '7'*64
        self.authenticated_request = None
        self.members = {}
        self.directions = {}
        self.sequence = 0
        self.metadata = dict(uid=0, gid=1000, mode=0o440, acl=None)
        releases = dict(predecessor='2'*64, forward='3'*64, inverse='6'*64)
        for direction in DIRECTIONS:
            release = releases[direction]
            roles = {}
            for role in ROLES:
                launcher = self.add(direction, role, 'code', b'print("' + role.encode() + b'")\n')
                config = self.add(direction, role, 'configuration', wire(dict(role=role,
                    installation_sha256='1'*64,
                    release_binding_sha256='0'*64 if direction == 'predecessor' else release)))
                service = self.add(direction, role, 'service', ('[Service]\nExecStart=/usr/bin/python3 ' + launcher + '\n').encode())
                startup = None if direction == 'predecessor' else self.add(
                    direction, role, 'startup', b'protected startup')
                readers = [] if direction == 'predecessor' else [self.add(direction, role, 'reader', b'reader')]
                sockets = [] if role != 'publisher' else [self.add(direction, role, 'socket', b'[Socket]\nListenStream=/run/publisher.sock\n')]
                roles[role] = dict(launcher=launcher, configuration=config, service=service,
                                   startup=startup, readers=readers, sockets=sockets)
            native = self.members[roles['native']['launcher']][direction]['artifact']['sha256']
            selector = self.add(direction, 'shared', 'selector', wire(dict(launcher_sha256=native, release_sha256=release)))
            configuration = self.add(direction, 'shared', 'configuration', wire(dict(
                installation_sha256='1'*64, release_sha256='0'*64 if direction == 'predecessor' else release)))
            self.directions[direction] = dict(release_sha256=release, roles=roles,
                                             selector=selector, configuration=configuration)
        self.manifest = dict(schema='uif.foo-isolation-coupled-artifacts/1',
            installation_sha256='1'*64, operation_sha256='4'*64,
            held_intent_sha256=digest(asdict(self.intent)), custody_sha256='5'*64,
            members=self.members, directions=self.directions)
        self.review = dict(schema='uif.foo-isolation-package-review/1',
            manifest_sha256='', operation_sha256='4'*64,
            held_intent_sha256=digest(asdict(self.intent)), reviewer='review-owner',
            installer='installer-owner', scope='ordinary', accepted=True)
        self.enterContext(patch(MODULE + 'os.getresuid', return_value=(0, 0, 0)))
        self.reader = self.enterContext(patch(MODULE + '_read', side_effect=self.read))
        self.live = Mock(side_effect=self.observe)
        self.live_direction = 'predecessor'
        self.now = 100
        self.clock_values = None

    def add(self, direction, role, kind, raw):
        # Reuse one target across all three images, retaining exact preimages.
        target = '/opt/test/' + role + '/' + kind
        self.sequence += 1
        artifact = '/protected/payload-' + str(self.sequence)
        self.files[artifact] = raw
        self.file_metadata[artifact] = deepcopy(self.metadata)
        member = self.members.setdefault(target, dict(role=role, kind=kind,
                                                      **dict.fromkeys(DIRECTIONS)))
        member[direction] = dict(artifact=dict(path=artifact, sha256=sha256(raw).hexdigest()),
                                 custody=deepcopy(self.metadata))
        return target

    def read(self, path, pin, custody=None):
        raw = self.files[str(path)]
        if custody is not None and custody != self.file_metadata[str(path)]:
            raise Hold('foo_isolation_artifact_custody_mismatch')
        if sha256(raw).hexdigest() != pin:
            raise Hold('foo_isolation_artifact_changed')
        return raw

    def authenticate_review(self, request):
        return request == self.authenticated_request

    def clock(self):
        if self.clock_values is not None:
            return self.clock_values.pop(0)
        return self.now

    def bind(self, enroll=True):
        raw = wire(self.manifest)
        self.pin = sha256(raw).hexdigest()
        self.files['/protected/manifest.json'] = raw
        self.review['manifest_sha256'] = self.pin
        review_raw = wire(self.review)
        self.files['/protected/review.json'] = review_raw
        self.original = dict(manifest=self.pin, held_intent_sha256=digest(asdict(self.intent)))
        if enroll:
            self.authenticated_request = dict(installer_enrollment_sha256=self.enrollment,
                installation_sha256=self.intent.installation_sha256,
                operation_sha256=self.intent.operation_sha256, manifest_sha256=self.pin,
                held_intent_sha256=digest(asdict(self.intent)), review_sha256=sha256(review_raw).hexdigest(),
                scope=self.review['scope'], reviewer=self.review['reviewer'], installer=self.review['installer'])
        return bind_foo_isolation_artifacts(manifest_path=Path('/protected/manifest.json'),
            manifest_sha256=self.pin, review_path=Path('/protected/review.json'),
            review_sha256=sha256(review_raw).hexdigest(), observe_effective=self.live,
            installer_enrollment_sha256=self.enrollment, verify_enrolled_review=self.authenticate_review,
            clock=self.clock)

    def observe(self, direction):
        selected = self.manifest['directions'][self.live_direction]
        result = dict(installation_sha256='1'*64, manifest_sha256=self.pin,
            direction=self.live_direction, release_sha256=selected['release_sha256'],
            roles=selected['roles'], selector=selected['selector'], configuration=selected['configuration'],
            members={target: None if member[self.live_direction] is None else dict(
                sha256=member[self.live_direction]['artifact']['sha256'],
                custody=member[self.live_direction]['custody']) for target, member in self.members.items()},
            observed_at=100)
        if self.manifest.get('unchanged_anchors'):
            result['unchanged_anchor_service_plans'] = {
                role: anchor['service_plan_sha256']
                for role, anchor in self.manifest['unchanged_anchors'].items()}
        return result

    def effective_observation(self, direction, observed_at, *, release=None):
        """Return a synthetic authenticated effective read without elapsed time."""
        previous = self.live_direction
        try:
            self.live_direction = direction
            result = self.observe(direction)
        finally:
            self.live_direction = previous
        result['observed_at'] = observed_at
        if release is not None:
            result['release_sha256'] = release
        return result

    def unchanged_anchor(self, role):
        binding = deepcopy(self.directions['predecessor']['roles'][role])
        config = binding['configuration']
        raw = wire(dict(role=role))
        for direction in DIRECTIONS:
            self.add(direction, role, 'configuration', raw)
            self.directions[direction]['roles'][role] = deepcopy(binding)
        for target in [target for target, row in self.members.items()
                       if row['role'] == role and row['predecessor'] is None]:
            del self.members[target]
        targets = [target for target, row in self.members.items()
                   if row['role'] == role and row['predecessor'] is not None]
        for target in targets:
            row = self.members[target]
            raw = self.files[row['predecessor']['artifact']['path']]
            for direction in DIRECTIONS:
                artifact = '/protected/anchored-' + direction + '-' + sha256(target.encode()).hexdigest()
                self.files[artifact] = raw
                self.file_metadata[artifact] = deepcopy(self.metadata)
                row[direction] = dict(artifact=dict(path=artifact, sha256=sha256(raw).hexdigest()),
                                      custody=deepcopy(self.metadata))
        self.manifest['unchanged_anchors'] = {role: dict(members=sorted(targets),
                                                          service_plan_sha256='b'*64)}

    def test_successor_control_is_bound_to_reviewed_forward_reader(self):
        ports = self.bind()
        self.original['successor_control_sha256'] = sha256(b'reader').hexdigest()
        self.assertTrue(ports.verify_reviewed_packages(self.intent, self.original))
        self.original['successor_control_sha256'] = '1'*64
        with self.assertRaisesRegex(Hold, 'control_enrollment'):
            ports.verify_reviewed_packages(self.intent, self.original)

    def test_measured_unchanged_anchor_stays_in_place_and_rejects_release_field(self):
        self.unchanged_anchor('authority')
        self.assertTrue(self.bind().verify_reviewed_packages(self.intent, self.original))
        config = self.directions['predecessor']['roles']['authority']['configuration']
        raw = wire(dict(role='authority', release_sha256='3'*64))
        for direction in DIRECTIONS:
            artifact = self.members[config][direction]['artifact']['path']
            self.files[artifact] = raw
            self.file_metadata[artifact] = deepcopy(self.metadata)
            self.members[config][direction] = dict(artifact=dict(path=artifact,
                sha256=sha256(raw).hexdigest()), custody=deepcopy(self.metadata))
        with self.assertRaisesRegex(Hold, 'anchor_configuration'):
            self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_pair_binds_same_legacy_owner_and_distinct_physical_releases(self):
        base = dict(schema='uif.foo-normal-owner-configuration/1',
                    installation_sha256='1'*64, release_sha256='a'*64, control_unit='old.service')
        self.add('predecessor', 'shared', 'configuration', wire(base))
        gate = dict(directory='/writers', device=1, inode=2, operation_sha256='4'*64)
        for direction, pin in (('forward', '3'*64), ('inverse', '6'*64)):
            new = dict(base, schema='uif.foo-normal-owner-configuration/3',
                       writer_barrier=gate, physical_release_sha256=pin)
            self.add(direction, 'shared', 'configuration', wire(new))
            for role in ('control', 'native', 'publisher', 'source', 'probe', 'custody'):
                self.directions[direction]['roles'][role]['configuration'] = '/opt/test/shared/configuration'
        self.assertTrue(self.bind().verify_reviewed_packages(self.intent, self.original))
        for drift in (dict(release_sha256='b'*64), dict(physical_release_sha256='3'*64),
                      dict(control_unit='other.service'), dict(writer_barrier=dict(gate,operation_sha256='c'*64))):
            self.add('inverse', 'shared', 'configuration', wire(dict(new, **drift)))
            with self.assertRaisesRegex(Hold, 'release_binding'):
                self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_shared_observer_and_configuration_bind_actual_targets(self):
        selected = self.directions['forward']
        roles = selected['roles']
        for role in ('accounting', 'feed'):
            roles[role]['launcher'] = self.add('forward', 'shared', 'code', b'run_observer()')
        for role in ('source', 'installer'):
            roles[role]['configuration'] = selected['configuration']
        self.assertTrue(self.bind().verify_reviewed_packages(self.intent, self.original))
        roles['probe']['launcher'] = roles['feed']['launcher']
        with self.assertRaisesRegex(Hold, 'role_member'):
            self.bind().verify_reviewed_packages(self.intent, self.original)
        roles['probe']['launcher'] = '/opt/test/probe/code'
        roles['feed']['launcher'] = '/opt/test/feed/code'
        with self.assertRaisesRegex(Hold, 'role_member'):
            self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_shared_configuration_cannot_alias_another_roles_private_file(self):
        roles = self.directions['forward']['roles']
        roles['source']['configuration'] = roles['installer']['configuration']
        with self.assertRaisesRegex(Hold, 'role_member'):
            self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_complete_packages_verify_before_and_after_switch_without_live_reads(self):
        ports = self.bind()
        for direction in DIRECTIONS:
            self.live_direction = direction
            self.assertTrue(ports.verify_reviewed_packages(self.intent, self.original))
        self.live.assert_not_called()
        for direction in DIRECTIONS:
            self.live_direction = direction
            self.assertTrue(ports.verify_effective_state(self.intent, self.original, direction))
        self.assertEqual(self.live.call_count, 6)

    def test_every_preimage_and_inverse_artifact_is_read_and_pin_checked(self):
        ports = self.bind()
        for direction in DIRECTIONS:
            member = self.members['/opt/test/control/code'][direction]
            path = member['artifact']['path']
            original = self.files[path]
            self.files[path] = b'changed'
            with self.subTest(direction=direction), self.assertRaisesRegex(Hold, 'changed'):
                ports.verify_reviewed_packages(self.intent, self.original)
            self.files[path] = original

    def test_partial_overlay_and_missing_role_rejected(self):
        self.manifest['schema'] = 'uif.foo-isolated-launch-package/2'
        with self.assertRaisesRegex(Hold, 'manifest'):
            self.bind().verify_reviewed_packages(self.intent, self.original)
        self.manifest['schema'] = 'uif.foo-isolation-coupled-artifacts/1'
        del self.directions['inverse']['roles']['custody']
        with self.assertRaisesRegex(Hold, 'roles'):
            self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_custody_and_role_identity_and_selector_rejected(self):
        target = '/opt/test/control/code'
        self.members[target]['inverse']['custody']['mode'] = 0o666
        with self.assertRaisesRegex(Hold, 'metadata'):
            self.bind().verify_reviewed_packages(self.intent, self.original)
        self.members[target]['inverse']['custody']['mode'] = 0o440
        self.directions['forward']['roles']['control']['launcher'] = '/opt/test/native/code'
        with self.assertRaisesRegex(Hold, 'role_member'):
            self.bind().verify_reviewed_packages(self.intent, self.original)
        self.directions['forward']['roles']['control']['launcher'] = target
        self.add('forward', 'shared', 'selector', wire(dict(launcher_sha256='f'*64, release_sha256='3'*64)))
        with self.assertRaisesRegex(Hold, 'selector'):
            self.bind().verify_reviewed_packages(self.intent, self.original)


    def test_legacy_predecessor_retains_overlay_config_and_no_new_readers(self):
        self.assertTrue(self.bind().verify_reviewed_packages(self.intent, self.original))
        self.add('inverse', 'control', 'configuration', wire(dict(
            installation_sha256='1'*64, release_sha256='2'*64)))
        with self.assertRaisesRegex(Hold, 'release_binding'):
            self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_ordinary_self_review_rejected_scoped_bootstrap_allowed(self):
        self.review['reviewer'] = self.review['installer']
        with self.assertRaisesRegex(Hold, 'review'):
            self.bind().verify_reviewed_packages(self.intent, self.original)
        self.review['scope'] = 'bootstrap-isolation'
        self.assertTrue(self.bind().verify_reviewed_packages(self.intent, self.original))

    def test_review_pin_and_operation_original_must_match(self):
        ports = self.bind()
        self.files['/protected/review.json'] += b' '
        with self.assertRaisesRegex(Hold, 'changed'):
            ports.verify_reviewed_packages(self.intent, self.original)
        ports = self.bind()
        self.original['held_intent_sha256'] = 'f'*64
        with self.assertRaisesRegex(Hold, 'original'):
            ports.verify_reviewed_packages(self.intent, self.original)

    def test_effective_drift_and_stale_read_fail_without_changing_artifact_result(self):
        ports = self.bind()
        self.live_direction = 'forward'
        with self.assertRaisesRegex(Hold, 'effective'):
            ports.verify_effective_state(self.intent, self.original, 'inverse')
        self.now = 106
        with self.assertRaisesRegex(Hold, 'effective'):
            ports.verify_effective_state(self.intent, self.original, 'forward')
        self.assertTrue(ports.verify_reviewed_packages(self.intent, self.original))

    def test_delayed_effective_check_uses_two_read_bound_observations_in_every_direction(self):
        ports = self.bind()
        for direction in DIRECTIONS:
            with self.subTest(direction=direction):
                # Four clock samples bracket independent A and B observations.
                # Both reads and the intervening review take over 30 simulated seconds.
                self.clock_values = [100.4, 145.2, 190.1, 235.9]
                self.live.reset_mock()
                self.live.side_effect = [
                    self.effective_observation(direction, 100),
                    self.effective_observation(direction, 190),
                ]
                self.assertTrue(ports.verify_effective_state(self.intent, self.original, direction))
                self.assertEqual([call.args for call in self.live.call_args_list], [(direction,), (direction,)])
                self.assertEqual(self.clock_values, [])
        self.clock_values = None

    def test_same_second_distinct_observations_are_accepted(self):
        ports = self.bind()
        self.clock_values = [100.1, 100.4, 100.5, 100.9]
        self.live.side_effect = [self.effective_observation('forward', 100),
                                 self.effective_observation('forward', 100)]
        self.assertTrue(ports.verify_effective_state(self.intent, self.original, 'forward'))
        self.assertEqual([call.args for call in self.live.call_args_list], [('forward',), ('forward',)])
        self.assertEqual(self.clock_values, [])
        self.clock_values = None

    def test_second_observation_refuses_replay_future_nonmonotonic_or_drift(self):
        ports = self.bind()
        cases = (
            ('replay', [100, 100, 106, 106], self.effective_observation('forward', 100)),
            ('future', [100, 100, 106, 106], self.effective_observation('forward', 107)),
            ('nonmonotonic', [106, 106, 106, 106], self.effective_observation('forward', 100)),
            ('drift', [100, 100, 106, 106], self.effective_observation('forward', 106, release='f'*64)),
        )
        for name, samples, refresh in cases:
            with self.subTest(name=name):
                first_at = samples[0]
                self.clock_values = list(samples)
                self.live.reset_mock()
                self.live.side_effect = [self.effective_observation('forward', first_at), refresh]
                with self.assertRaisesRegex(Hold, 'effective_refresh'):
                    ports.verify_effective_state(self.intent, self.original, 'forward')
                self.assertEqual([call.args for call in self.live.call_args_list], [('forward',), ('forward',)])
                self.assertEqual(self.clock_values, [])
        self.clock_values = None

    def test_manifest_must_stay_outside_its_payload_graph(self):
        self.members['/opt/test/control/code']['forward']['artifact']['path'] = '/protected/manifest.json'
        with self.assertRaisesRegex(Hold, 'cycle'):
            self.bind().verify_reviewed_packages(self.intent, self.original)

    def test_reviewed_custody_must_match_opened_artifact_metadata(self):
        image = self.members['/opt/test/control/code']['inverse']
        for key, value in (('gid', 1001), ('mode', 0o400), ('acl', '0000')):
            with self.subTest(key=key):
                saved = image['custody'][key]
                image['custody'][key] = value
                with self.assertRaisesRegex(Hold, 'custody_mismatch'):
                    self.bind().verify_reviewed_packages(self.intent, self.original)
                image['custody'][key] = saved

    def test_selector_release_must_match_reviewed_direction_including_predecessor(self):
        for direction in DIRECTIONS:
            selector = self.members[self.directions[direction]['selector']][direction]
            raw = self.files[selector['artifact']['path']]
            from uif.handoff_store import decode
            changed = decode(raw)
            changed['release_sha256'] = 'f'*64
            self.add(direction, 'shared', 'selector', wire(changed))
            with self.subTest(direction=direction), self.assertRaisesRegex(Hold, 'selector_release'):
                self.bind().verify_reviewed_packages(self.intent, self.original)
            self.add(direction, 'shared', 'selector', raw)

    def test_names_and_accepted_record_are_not_authenticated_review(self):
        self.bind()
        self.review['reviewer'] = 'invented-independent-reviewer'
        ports = self.bind(enroll=False)
        with self.assertRaisesRegex(Hold, 'review_authentication'):
            ports.verify_reviewed_packages(self.intent, self.original)
        # Even unchanged bytes fail after the enrollment owner withdraws its grant.
        ports = self.bind()
        self.authenticated_request = None
        with self.assertRaisesRegex(Hold, 'review_authentication'):
            ports.verify_reviewed_packages(self.intent, self.original)

    def test_bootstrap_self_review_grant_cannot_authorize_another_operation(self):
        self.review['reviewer'] = self.review['installer']
        self.review['scope'] = 'bootstrap-isolation'
        ports = self.bind()
        self.assertTrue(ports.verify_reviewed_packages(self.intent, self.original))
        self.intent = replace(self.intent, operation_sha256='8'*64)
        self.manifest['operation_sha256'] = self.review['operation_sha256'] = '8'*64
        self.manifest['held_intent_sha256'] = self.review['held_intent_sha256'] = digest(asdict(self.intent))
        ports = self.bind(enroll=False)
        with self.assertRaisesRegex(Hold, 'review_authentication'):
            ports.verify_reviewed_packages(self.intent, self.original)

    def test_installer_root_required_even_with_correct_bytes(self):
        ports = self.bind()
        with patch(MODULE + 'os.getresuid', return_value=(1000, 1000, 1000)):
            with self.assertRaisesRegex(Hold, 'root'):
                ports.verify_reviewed_packages(self.intent, self.original)


class ProtectedArtifactReadTests(TestCase):
    def test_non_installer_root_cannot_read_protected_artifacts(self):
        with patch(MODULE + 'os.getresuid', return_value=(1000, 1000, 1000)):
            with self.assertRaisesRegex(Hold, 'root'):
                _read(Path('/unused'), '1'*64)


class OpenedArtifactCustodyTests(TestCase):
    def read_fixture(self, custody, *, gid=1000, mode=0o440, acl=None):
        raw = b'reviewed payload'
        info = SimpleNamespace(st_mode=stat.S_IFREG | mode, st_uid=0, st_gid=gid,
            st_nlink=1, st_size=len(raw), st_dev=1, st_ino=2, st_mtime_ns=3, st_ctime_ns=4)
        class Stream(BytesIO):
            def fileno(self):
                return 20
        with patch(MODULE + 'os.getresuid', return_value=(0, 0, 0)), \
             patch(MODULE + 'os.open', side_effect=(10, 20)), \
             patch(MODULE + 'os.close'), \
             patch(MODULE + 'os.fdopen', return_value=Stream(raw)), \
             patch(MODULE + 'os.fstat', return_value=info), \
             patch(MODULE + 'os.stat', return_value=info), \
             patch(MODULE + '_acl', return_value=acl):
            return _read(Path('/artifact'), sha256(raw).hexdigest(), custody)

    def test_fd_metadata_matches_reviewed_custody(self):
        custody = dict(uid=0, gid=1000, mode=0o440, acl=None)
        self.assertEqual(self.read_fixture(custody), b'reviewed payload')
        for actual in (dict(gid=1001), dict(mode=0o400), dict(acl='0000')):
            with self.subTest(actual=actual), self.assertRaisesRegex(Hold, 'custody_mismatch'):
                self.read_fixture(custody, **actual)
