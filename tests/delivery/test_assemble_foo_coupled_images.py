"""Measured inventory assembly and real verifier compatibility, entirely offline."""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import importlib.util
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_artifacts import ROLES, DIRECTIONS, bind_foo_isolation_artifacts

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('coupled_images', ROOT / 'tools/delivery/assemble_foo_coupled_images.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class CoupledImagesTests(TestCase):
    def setUp(self):
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'old', '4'*64, '5'*64, '6'*64)
        self.meta = dict(uid=0, gid=1000, mode=0o440, acl=None)
        self.inventory = dict(schema='uif.foo-measured-predecessor/1', complete=True,
            installation_sha256='1'*64, release_sha256='2'*64, operation_sha256='4'*64,
            measurement_sha256='7'*64, members={})
        self.replacements = dict(forward={}, inverse={})
        self.directions = {}
        for direction, release in (('predecessor','2'*64), ('forward','3'*64), ('inverse','6'*64)):
            bindings = {}
            for role in ROLES:
                launcher = self.add(direction, role, 'code', b'# real supplied ' + role.encode())
                config = self.add(direction, role, 'configuration', wire(dict(
                    installation_sha256='1'*64, release_sha256=release, role=role)))
                service = self.add(direction, role, 'service', b'[Service]\n# retained real wrapper')
                startup = None if direction == 'predecessor' else self.add(direction, role, 'startup', b'provided startup')
                readers = [] if direction == 'predecessor' else [self.add(direction, role, 'reader', b'provided reader')]
                sockets = [] if role != 'publisher' else [self.add(direction, role, 'socket', b'provided socket unit')]
                bindings[role] = dict(launcher=launcher, configuration=config, service=service,
                                      startup=startup, readers=readers, sockets=sockets)
            launcher_pin = sha256(b'# real supplied native').hexdigest()
            selector = self.add(direction, 'shared', 'selector', wire(dict(
                launcher_sha256=launcher_pin, release_sha256=release)))
            configuration = self.add(direction, 'shared', 'configuration', wire(dict(
                installation_sha256='1'*64, release_sha256=release)))
            self.directions[direction] = dict(release_sha256=release, roles=bindings,
                selector=selector, configuration=configuration)

    def image(self, raw):
        return dict(raw=raw, sha256=sha256(raw).hexdigest(), custody=deepcopy(self.meta))

    def add(self, direction, role, kind, raw):
        target = '/installed/' + role + '/' + kind
        row = self.inventory['members'].setdefault(target, dict(role=role, kind=kind, image=None))
        if direction == 'predecessor':
            row['image'] = self.image(raw)
        else:
            self.replacements[direction][target] = self.image(raw)
        return target

    def assemble(self, **overrides):
        args = dict(intent=self.intent, predecessor_inventory=self.inventory,
            predecessor_inventory_sha256=M.inventory_sha256(self.inventory),
            replacements=self.replacements, directions=self.directions, artifact_root=Path('/protected/stage'))
        args.update(overrides)
        return M.assemble(**args)

    def unchanged_anchor(self, role, *, shared_launcher=None):
        """Make one real predecessor role wholly inherited in both directions."""
        predecessor = deepcopy(self.directions['predecessor']['roles'][role])
        config = predecessor['configuration']
        self.inventory['members'][config]['image'] = self.image(wire(dict(role=role)))
        if shared_launcher is not None:
            predecessor['launcher'] = shared_launcher
        for direction in DIRECTIONS:
            self.directions[direction]['roles'][role] = deepcopy(predecessor)
        owned = {target for target, row in self.inventory['members'].items() if row['role'] == role}
        targets = {target for target in owned if self.inventory['members'][target]['image'] is not None}
        if shared_launcher is not None:
            targets.add(shared_launcher)
        for direction in ('forward', 'inverse'):
            for target in owned | targets:
                self.replacements[direction].pop(target, None)
        return dict(members=sorted(targets), service_plan_sha256='b'*64)

    def test_receiver_original_never_enters_detached_payloads(self):
        path = '/installed/authority/receiver.json'
        self.inventory['members'][path] = dict(role='authority',kind='configuration',
                                                 image=self.image(b'original receiver'))
        files, manifest = self.assemble()
        self.assertFalse(any(record['raw'] == b'original receiver' for record in files.values()))
        for direction in DIRECTIONS:
            self.assertEqual(manifest['members'][path][direction]['artifact']['path'], path)
        self.replacements['inverse'][path] = self.image(b'changed')
        with self.assertRaisesRegex(Hold, 'receiver_replacement'):
            self.assemble()

    def test_measured_predecessor_load_checks_live_archive_and_manager(self):
        from tools.delivery import read_foo_coupled_predecessor as reader
        bindings = deepcopy(self.directions['predecessor'])
        bindings.update(members={},units={})
        stores, managers = {}, {}
        first = dict(schema='uif.operator-preimage-bytes/1',payloads={})
        private = []
        for target, row in self.inventory['members'].items():
            if row['image'] is None:
                continue
            image = row['image']
            bindings['members'][target] = dict(row,image=dict(sha256=image['sha256'],custody=image['custody']))
            stores[target] = image['raw']
            if row['kind'] == 'configuration' and row['role'] in ('authority','standby'):
                private.append(target)
            else:
                name = sha256(target.encode()).hexdigest()
                first['payloads'][target] = name
                stores['/archive/'+name] = image['raw']
        second = dict(schema='uif.operator-preimage-config/1',code_index_sha256=digest(first),files={})
        for role, row in bindings['roles'].items():
            state = dict(ExecStart=row['launcher'], FragmentPath=row['service'], DropInPaths='',
                         NeedDaemonReload='no',LoadState='loaded',TriggeredBy='')
            row['sockets'] = []
            managers[role+'.service'] = state
            from uif.stokowski_foo_isolation_effective import _unit_digest
            bindings['units'][role] = dict(unit=role+'.service', execstart_sha256=_unit_digest(state), socket_units=[])
        doc = dict(schema='uif.foo-effective-predecessor/1',installation_sha256='1'*64,
                   operation_sha256='4'*64,measurement_sha256=digest(bindings),effective=bindings,
                   in_place=sorted(private),archives=[dict(path='/archive',index_sha256=digest(first)),
                   dict(path='/config',index_sha256=digest(second))])
        stores.update({'/archive/index.json':wire(first),'/config/index.json':wire(second),'/plan':wire(doc)})
        def read(path,pin,custody=None):
            raw = stores[str(path)]
            if sha256(raw).hexdigest() != pin:
                raise Hold('changed')
            return raw
        def load():
            return reader.read_predecessor(path='/plan',pin=digest(doc),installation_sha256='1'*64,
                operation_sha256='4'*64,predecessor_release_sha256='2'*64,additions={},
                verify_installer_exclusion=lambda:True,read_unit=managers.__getitem__)
        with patch.object(reader,'_read',side_effect=read):
            inventory, pin, roles, units = load()
            self.assertEqual(pin, M.inventory_sha256(inventory))
            self.assertEqual(roles['roles'],bindings['roles'])
            self.assertEqual(units,bindings['units'])
            for path in ('/archive/'+next(iter(first['payloads'].values())), private[0]):
                with patch.dict(stores,{path:b'changed'}), self.assertRaises(Hold):
                    load()
            managers['native.service']['ExecStart'] = '/other'
            with self.assertRaisesRegex(Hold,'unit'):
                load()
            managers['native.service']['ExecStart'] = bindings['roles']['native']['launcher']
            managers['native.service']['TriggeredBy'] = 'unmeasured.socket'
            with self.assertRaisesRegex(Hold,'unit'):
                load()

    def test_complete_images_pass_existing_protected_verifier_shape(self):
        payloads, manifest = self.assemble()
        records = {'/protected/manifest': wire(manifest)}
        pin = digest(manifest)
        review = dict(schema='uif.foo-isolation-package-review/1', manifest_sha256=pin,
            operation_sha256='4'*64, held_intent_sha256=digest(asdict(self.intent)),
            reviewer='review-owner', installer='installer-owner', scope='ordinary', accepted=True)
        records['/protected/review'] = wire(review)
        def read(path, expected, custody=None):
            name = str(path)
            if name in records:
                raw = records[name]
            else:
                image = payloads[str(Path(name).relative_to('/protected/stage'))]
                self.assertEqual(custody, image['custody'])
                raw = image['raw']
            self.assertEqual(expected, sha256(raw).hexdigest())
            return raw
        with patch('uif.stokowski_foo_isolation_artifacts.os.getresuid', return_value=(0,0,0)), \
             patch('uif.stokowski_foo_isolation_artifacts._read', side_effect=read):
            ports = bind_foo_isolation_artifacts(manifest_path=Path('/protected/manifest'), manifest_sha256=pin,
                review_path=Path('/protected/review'), review_sha256=digest(review),
                installer_enrollment_sha256='8'*64, verify_enrolled_review=lambda request: True,
                observe_effective=lambda direction: self.fail('No live observer during assembly verification'))
            self.assertTrue(ports.verify_reviewed_packages(self.intent, dict(
                manifest=pin, held_intent_sha256=digest(asdict(self.intent)))))

    def test_unchanged_members_preserve_bytes_metadata_and_independent_inverse(self):
        target = '/installed/control/code'
        before = self.inventory['members'][target]['image']
        before['custody'] = dict(uid=0, gid=777, mode=0o640, acl='02000000')
        del self.replacements['forward'][target]
        del self.replacements['inverse'][target]
        payloads, manifest = self.assemble()
        for direction in DIRECTIONS:
            selected = manifest['members'][target][direction]
            artifact = payloads[str(Path(selected['artifact']['path']).relative_to('/protected/stage'))]
            self.assertEqual(artifact, dict(raw=before['raw'], custody=before['custody']))
        self.replacements['forward'][target] = self.image(b'forward-only')
        _, manifest = self.assemble()
        self.assertEqual(manifest['members'][target]['inverse']['artifact']['sha256'], before['sha256'])
        self.assertNotEqual(manifest['members'][target]['forward']['artifact']['sha256'], before['sha256'])

    def test_no_input_mutation_no_manifest_in_payloads(self):
        snapshot = deepcopy((self.inventory, self.replacements, self.directions))
        payloads, manifest = self.assemble()
        self.assertEqual(snapshot, (self.inventory, self.replacements, self.directions))
        self.assertTrue(all(name.startswith('payloads/') for name in payloads))
        manifest['directions']['forward']['roles'].clear()
        self.assertEqual(len(self.directions['forward']['roles']), 11)

    def test_incomplete_inventory_and_missing_role_rejected(self):
        self.inventory['complete'] = False
        with self.assertRaisesRegex(Hold, 'full_inventory'):
            self.assemble()
        self.inventory['complete'] = True
        for target in list(self.inventory['members']):
            if self.inventory['members'][target]['role'] == 'standby':
                del self.inventory['members'][target]
        with self.assertRaisesRegex(Hold, 'inventory_roles'):
            self.assemble()

    def test_unmeasured_destination_and_changed_bytes_or_inventory_rejected(self):
        self.replacements['forward']['/new/unmeasured'] = self.image(b'new')
        with self.assertRaisesRegex(Hold, 'unmeasured_target'):
            self.assemble()
        del self.replacements['forward']['/new/unmeasured']
        pin = M.inventory_sha256(self.inventory)
        self.inventory['measurement_sha256'] = '9'*64
        with self.assertRaisesRegex(Hold, 'inventory_changed'):
            self.assemble(predecessor_inventory_sha256=pin)
        image = self.inventory['members']['/installed/native/code']['image']
        image['raw'] += b'changed'
        with self.assertRaisesRegex(Hold, 'image_changed'):
            self.assemble()

    def test_new_files_require_measured_absence_and_inverse_is_explicit(self):
        target = '/installed/control/new-code'
        self.inventory['members'][target] = dict(role='control', kind='code', image=None)
        self.replacements['forward'][target] = self.image(b'explicit new module')
        _, manifest = self.assemble()
        self.assertIsNone(manifest['members'][target]['predecessor'])
        self.assertIsNone(manifest['members'][target]['inverse'])
        self.assertIsNotNone(manifest['members'][target]['forward'])

    def test_real_schema_mismatches_report_without_inventing_owner_images(self):
        direction = self.directions['forward']
        direction['roles']['feed']['readers'] = []
        direction['roles']['accounting']['startup'] = None
        self.replacements['forward']['/installed/source/configuration'] = self.image(b'original non-JSON configuration')
        with self.assertRaises(M.ImageSchemaMismatch) as raised:
            self.assemble()
        problems = raised.exception.problems
        self.assertTrue(any('feed' in problem and 'reader' in problem for problem in problems))
        self.assertTrue(any('accounting-startup' in problem for problem in problems))
        self.assertTrue(any('source-configuration' in problem and 'JSON' in problem for problem in problems))
        self.assertEqual(self.replacements['forward']['/installed/source/configuration']['raw'],
                         b'original non-JSON configuration')

    def test_legacy_overlay_configuration_keeps_original_release_but_wrong_selector_rejects(self):
        self.inventory['members']['/installed/control/configuration']['image'] = self.image(wire(dict(
            installation_sha256='1'*64, release_sha256='0'*64)))
        self.assemble()
        self.replacements['inverse']['/installed/shared/selector'] = self.image(wire(dict(
            release_sha256='0'*64, launcher_sha256=sha256(b'# real supplied native').hexdigest())))
        with self.assertRaisesRegex(M.ImageSchemaMismatch, 'selector'):
            self.assemble()

    def test_feed_accounting_shared_launcher_and_selected_configuration_supported(self):
        for direction in DIRECTIONS:
            launcher = self.add(direction, 'shared', 'code', b'# shared feed owner launch')
            selected = self.directions[direction]
            for role in ('feed', 'accounting'):
                selected['roles'][role]['launcher'] = launcher
            for role in ROLES:
                selected['roles'][role]['configuration'] = selected['configuration']
        _, manifest = self.assemble()
        for direction in DIRECTIONS:
            bindings = manifest['directions'][direction]['roles']
            self.assertEqual(bindings['feed']['launcher'], bindings['accounting']['launcher'])
            self.assertEqual(bindings['source']['configuration'], manifest['directions'][direction]['configuration'])

    def test_shared_launcher_requires_paired_feed_accounting_and_no_other_role_alias(self):
        shared = self.add('predecessor', 'shared', 'code', b'# shared feed owner launch')
        self.directions['predecessor']['roles']['feed']['launcher'] = shared
        with self.assertRaisesRegex(M.ImageSchemaMismatch, 'feed-launcher'):
            self.assemble()
        self.directions['predecessor']['roles']['accounting']['launcher'] = shared
        self.directions['predecessor']['roles']['source']['launcher'] = shared
        with self.assertRaisesRegex(M.ImageSchemaMismatch, 'source-launcher'):
            self.assemble()

    def test_shared_configuration_must_be_exact_selected_configuration(self):
        extra = '/installed/shared/other-configuration'
        self.inventory['members'][extra] = dict(role='shared', kind='configuration', image=self.image(wire(dict(
            installation_sha256='1'*64, release_sha256='2'*64))))
        self.directions['predecessor']['roles']['control']['configuration'] = extra
        with self.assertRaisesRegex(M.ImageSchemaMismatch, 'control-configuration'):
            self.assemble()

    def test_absence_of_changed_role_bindings_is_not_filled_in(self):
        del self.directions['inverse']['roles']['authority']
        with self.assertRaisesRegex(M.ImageSchemaMismatch, 'eleven'):
            self.assemble()

    def test_measured_unchanged_anchors_stay_in_place_without_synthetic_readers(self):
        shared = '/installed/shared/effect-launcher'
        self.inventory['members'][shared] = dict(role='shared', kind='code', image=self.image(b'observer'))
        anchors = {
            'authority': self.unchanged_anchor('authority'),
            'standby': self.unchanged_anchor('standby'),
            'accounting': self.unchanged_anchor('accounting', shared_launcher=shared),
            'feed': self.unchanged_anchor('feed', shared_launcher=shared),
        }
        payloads, manifest = self.assemble(unchanged_anchors=anchors)
        self.assertEqual(set(manifest['unchanged_anchors']), set(anchors))
        for role, anchor in anchors.items():
            self.assertIsNone(manifest['directions']['forward']['roles'][role]['startup'])
            self.assertEqual(manifest['directions']['inverse']['roles'][role]['readers'], [])
            for target in anchor['members']:
                selected = manifest['members'][target]
                self.assertNotEqual(selected['forward']['artifact']['path'], target)
                self.assertEqual(selected['predecessor']['artifact']['sha256'],
                                 selected['forward']['artifact']['sha256'])
                self.assertEqual(selected['forward']['custody'], selected['inverse']['custody'])

    def test_anchor_replacement_or_changed_binding_refuses(self):
        anchors = {'authority': self.unchanged_anchor('authority')}
        target = anchors['authority']['members'][0]
        self.replacements['forward'][target] = self.image(b'replacement')
        with self.assertRaisesRegex(Hold, 'anchor_replacement'):
            self.assemble(unchanged_anchors=anchors)
        self.replacements['forward'].pop(target)
        self.directions['forward']['roles']['authority']['readers'] = ['/installed/authority/code']
        with self.assertRaisesRegex(M.ImageSchemaMismatch, 'authority'):
            self.assemble(unchanged_anchors=anchors)
