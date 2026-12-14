"""Offline physical layout; fixture bytes are synthetic and never executed."""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import importlib.util
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from tools.delivery.assemble_foo_coupled_images import inventory_sha256, assemble
from tests.delivery import test_assemble_foo_coupled_images as fixtures

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('coupled_layout',ROOT/'tools/delivery/assemble_foo_coupled_layout.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class CoupledLayoutTests(TestCase):
    def setUp(self):
        fixture = fixtures.CoupledImagesTests()
        fixture.setUp()
        self.inventory = fixture.inventory
        self.operation = 'layout-test-operation'
        operation_pin = sha256(self.operation.encode()).hexdigest()
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'old',operation_pin,'5'*64,'6'*64)
        self.inventory['operation_sha256'] = operation_pin
        self.prior = fixture.directions['predecessor']
        self.units = {role:dict(unit=role+'.service',execstart_sha256=digest(role),socket_units=[])
                      for role in M.ROLES}
        self.install = Path('/var/lib/uif/operations') / self.operation
        self.base = Path('/opt/native-stage')
        self.author = Path('/opt/owner-site/ordinary_author_runtime_site.normal-v1.py')
        self.sources = {'uif/__init__.py':b'"""package"""\n',
                        'uif/stokowski_cloudflare/__init__.py':b'"""package"""\n',
                        'uif/helper.py':b'value = 1\n'}
        self.metadata = dict(uid=0,gid=1000,mode=0o440,acl=None)
        def measured(target,raw,role='shared',kind='code'):
            self.inventory['members'][str(target)] = dict(role=role,kind=kind,
                image=dict(raw=raw,sha256=sha256(raw).hexdigest(),custody=deepcopy(self.metadata)))
        launcher = self.base/'launch.py'
        old = self.inventory['members'].pop(self.prior['roles']['native']['launcher'])
        self.inventory['members'][str(launcher)] = old
        self.prior['roles']['native']['launcher'] = str(launcher)
        measured(self.author,b'# old real author site\n','native')
        packages = {}
        for module,relative in (('uif','uif/__init__.py'),('uif.stokowski_cloudflare','uif/stokowski_cloudflare/__init__.py')):
            target = '/old-src/' + relative
            raw = self.sources[relative]
            measured(target,raw)
            packages[module] = dict(path=target,sha256=sha256(raw).hexdigest(),package=True)
        control = ('MODULES = ' + repr(packages) + '\n').encode()
        measured(self.prior['roles']['control']['launcher'],control,'control')
        # Preserve the legacy application grant, distinct from physical release.
        self.old_owner = dict(schema='uif.foo-normal-owner-configuration/1',installation_sha256='1'*64,release_sha256='0'*64)
        measured(self.prior['configuration'],wire(self.old_owner),'shared','configuration')
        # Real anchor profiles carry no release identity and remain byte-exact.
        for role in M.UNCHANGED_ANCHOR_ROLES:
            measured(self.prior['roles'][role]['configuration'],wire(dict(role=role)),role,'configuration')
        self.files = {'control-directory.json':wire(dict(path='/run/measured-control',device=1,inode=2,gid=1000,operation_sha256=operation_pin)),
            'owners/tools/delivery/run_foo_install_owner.py':b'from uif.helper import value\n',
            M._SITE+'uif/helper.py':self.sources['uif/helper.py']}
        self.projected = {}
        self.readers = {}
        self.additional = {}
        self.custodies = {role:deepcopy(self.metadata) for role in (*M._CHANGED,'shared','service')}
        self.custodies['service'] = dict(uid=0,gid=0,mode=0o444,acl=None)
        for direction,release in (('forward','3'*64),('inverse','6'*64)):
            folder = self.install/direction
            launch = (repr(str(self.base)) + '\n' + repr(str(self.author.parent)) + '\n').encode()
            self.files[direction+'/launch.py'] = launch
            owner = dict(self.old_owner,schema='uif.foo-normal-owner-configuration/3',
                physical_release_sha256=release,writer_barrier=dict(directory='/var/lib/uif/barrier',device=1,inode=2,operation_sha256=operation_pin))
            self.files[direction+'/normal-owner.json'] = wire(owner)
            self.files[direction+'/profile.json'] = wire(dict(direction=direction))
            self.files[direction+'/checkpoint.json'] = wire(dict(installer_unit='bootstrap.service'))
            self.files[direction+'/native-launcher.json'] = wire(dict(owner=str(folder/'normal-owner.json')))
            for role in M._WRAPPED:
                self.files[direction+'/roles/'+role+'.json'] = wire(dict(
                    role_unit=self.units[role]['unit'],installer_unit='bootstrap.service',
                    handoff_path=str(folder/'handoff.json')))
                self.files[direction+'/roles/'+role+'.py'] = b'from uif.helper import value\n'
            self.projected[direction+'/control-entry.py'] = control
            self.projected[direction+'/import-map.json'] = wire({})
            self.projected[direction+'/selection.json'] = wire(dict(stage=str(self.base),release_sha256=release,
                launcher_sha256=sha256(launch).hexdigest()))
            self.projected[direction+'/installer.json'] = wire(dict(ordinary_installer=self.units['installer']['unit']))
            plan = {}
            for role in M._SERVICE:
                raw = b'[Service]\n# explicit pinned override\n'
                self.projected[direction+'/'+role+'.conf'] = raw
                plan[role] = dict(target='/etc/systemd/system/'+self.units[role]['unit']+'.d/99-isolated.conf',
                    sha256=sha256(raw).hexdigest(),predecessor_unit_sha256=self.units[role]['execstart_sha256'],
                    effective_unit_sha256=digest((direction,role)))
            self.projected[direction+'/service-plan.json'] = wire(plan)
            raw = wire(dict(schema='uif.foo-isolated-readers/3',operation_sha256=operation_pin,
                release_sha256=release,installer_unit='bootstrap.service',delivery_installer_unit=self.units['installer']['unit']))
            self.readers[direction] = dict(raw=raw,sha256=sha256(raw).hexdigest())
            self.additional[direction] = {role:[] for role in M._CHANGED}

    def build(self, **overrides):
        inventory_pin = inventory_sha256(self.inventory)
        manifest = dict(schema='uif.foo-isolated-role-package/1',files=M._pins(self.files),
            payload_sha256=digest(M._pins(self.files)),operation_sha256=self.intent.operation_sha256,
            original_operation=self.operation)
        for direction in ('forward','inverse'):
            manifest[direction] = dict(launcher_sha256=sha256(self.files[direction+'/launch.py']).hexdigest(),
                author_site_sha256=sha256(self.files[direction+'/roles/native.py']).hexdigest())
        projection = dict(schema='uif.foo-coupled-profile-projection/1',files=M._pins(self.projected),
            operation_sha256=self.intent.operation_sha256,held_intent_sha256=digest(asdict(self.intent)),
            role_manifest_sha256=digest(manifest),predecessor_inventory_sha256=inventory_pin)
        args = dict(intent=self.intent,predecessor_inventory=self.inventory,
            predecessor_inventory_sha256=inventory_pin,predecessor_direction=self.prior,predecessor_units=self.units,
            role_files=self.files,role_manifest=manifest,role_manifest_sha256=digest(manifest),
            projected_files=self.projected,projection=projection,projection_sha256=digest(projection),
            source_files=self.sources,source_files_sha256=M.source_files_sha256(self.sources),
            install_root=self.install,author_site_target=self.author,custodies=self.custodies,
            held_readers=self.readers,additional_readers=self.additional)
        return M.build_layout(**(args|overrides))

    def measured_args(self, role, owner, flags):
        from uif.stokowski_foo_isolation_effective import _unit_digest
        row = dict(LoadState='loaded',NeedDaemonReload='no',FragmentPath='/etc/'+role+'.service',
            DropInPaths='',ExecStart='{ path=/bin/python ; argv[]=/bin/python /old.py --configuration '+
            self.prior['configuration']+' --configuration-sha256 '+digest(owner)+' '+flags+' ; ignore_errors=no }')
        self.units[role]['execstart_sha256'] = _unit_digest(row)
        for way in ('forward','inverse'):
            plan = M._record(self.projected[way+'/service-plan.json'])
            plan[role]['predecessor_unit_sha256'] = self.units[role]['execstart_sha256']
            self.projected[way+'/service-plan.json'] = wire(plan)
        return {role:row}

    def test_unpaired_source_owner_or_stale_metadata_refused(self):
        from tests.delivery.test_render_foo_coupled_profiles import source_metadata_inputs, source_profile
        from tools.delivery.render_foo_coupled_profiles import render_source_metadata
        fixture = source_metadata_inputs()
        previous = fixture['prior_owner']
        profile = source_profile()
        fixture['profile_sha256'] = fixture['metadata']['source_profile_sha256'] = digest(profile)
        def measured(key, row):
            self.inventory['members'][key] = dict(role='shared',kind='configuration',
                image=dict(raw=wire(row),sha256=digest(row),custody=deepcopy(self.metadata)))
        measured(self.prior['configuration'],previous)
        measured('/prior/source-metadata.json',fixture['metadata'])
        measured('/prior/profile.json',profile)
        flags = ' --profile /prior/profile.json --profile-sha256 '+digest(profile)
        states = self.measured_args('source',previous,'--metadata /prior/source-metadata.json --metadata-sha256 '+
            digest(fixture['metadata'])+flags)
        def update(way,command):
            self.projected[way+'/source.conf'] = command
            plan = M._record(self.projected[way+'/service-plan.json'])
            plan['source']['sha256'] = sha256(command).hexdigest()
            self.projected[way+'/service-plan.json'] = wire(plan)
        for way,release in (('forward','3'*64),('inverse','6'*64)):
            selected = fixture['selected_owner']
            selected['physical_release_sha256'] = release
            selected['writer_barrier']['operation_sha256'] = self.intent.operation_sha256
            self.files[way+'/normal-owner.json'] = wire(selected)
            metadata = render_source_metadata(**fixture)
            folder = self.install/way
            path = str(folder/'source-metadata.json')
            command = ('[Service]\nExecStart=/source --configuration '+str(folder/'normal-owner.json')+
                ' --configuration-sha256 '+digest(selected)+' --metadata '+path+
                ' --metadata-sha256 '+sha256(metadata).hexdigest()+flags+'\n').encode()
            update(way,command)
            self.projected[way+'/source-metadata.json'] = metadata
        result = self.build(profile_commands=states)
        self.assertIn(path,result['directions'][way]['roles']['source']['readers'])
        self.assertEqual(result['replacements'][way][path]['raw'],metadata)
        with self.assertRaisesRegex(Hold,'source_metadata'):
            self.build()
        wrong = deepcopy(states)
        wrong['source']['ExecStart'] = wrong['source']['ExecStart'].replace('/prior/','/archive/')
        with self.assertRaisesRegex(Hold,'source_metadata'):
            self.build(profile_commands=wrong)
        measured('/prior/unrelated.json',fixture['metadata'])
        held = self.inventory['members'].pop('/prior/source-metadata.json')
        with self.assertRaisesRegex(Hold,'source_metadata'):
            self.build(profile_commands=states)
        self.inventory['members']['/prior/source-metadata.json'] = held
        update(way,command.replace(sha256(metadata).hexdigest().encode(),digest(fixture['metadata']).encode()))
        with self.assertRaisesRegex(Hold,'source_metadata'):
            self.build(profile_commands=states)

    def test_layout_has_physical_aliases_real_tools_and_service_plan(self):
        result = self.build()
        for direction in ('forward','inverse'):
            rows = result['replacements'][direction]
            self.assertEqual(rows[str(self.base/'launch.py')]['raw'],self.files[direction+'/launch.py'])
            self.assertEqual(rows[str(self.author)]['raw'],self.files[direction+'/roles/native.py'])
            self.assertEqual(rows[str(self.install/direction/'tools/delivery/installer.py')]['raw'],
                self.files['owners/tools/delivery/run_foo_install_owner.py'])
            self.assertIn(str(self.base/M._SITE/'uif/helper.py'),rows)
            self.assertIn(str(self.base/M._SITE/'uif/__init__.py'),rows)
            self.assertEqual(result['service_plan'][direction]['custody']['socket_units'],self.units['custody']['socket_units'])
            for role in M._SERVICE:
                self.assertIn('/etc/systemd/system/'+role+'.service.d/99-isolated.conf',rows)
            self.assertTrue(result['directions'][direction]['roles']['control']['readers'])
            self.assertNotIn(str(self.install/direction/'handoff.json'),rows)
        self.assertEqual(set(result['unchanged_anchors']),set(M.UNCHANGED_ANCHOR_ROLES))

    def test_result_assembles_with_measured_absences_and_no_fake_reader_objects(self):
        result = self.build()
        inventory = deepcopy(self.inventory)
        for target,metadata in result['additions'].items():
            inventory['members'][target] = dict(metadata,image=None)
        payloads,manifest = assemble(intent=self.intent,predecessor_inventory=inventory,
            predecessor_inventory_sha256=inventory_sha256(inventory),replacements=result['replacements'],
            directions=result['directions'],artifact_root=Path('/protected/stage'),
            unchanged_anchors=result['unchanged_anchors'])
        self.assertTrue(payloads)
        self.assertEqual(set(manifest['directions']['forward']['roles']),set(M.ROLES))
        for direction in ('forward','inverse'):
            for role in M._CHANGED:
                target = str(self.install/direction/'readers'/(role+'.json'))
                self.assertEqual(result['replacements'][direction][target]['raw'],self.readers[direction]['raw'])

    def test_missing_source_dependency_and_conflicting_pin_rejected(self):
        self.sources['uif/unselected_extra.py'] = b'import uif.missing_private_dependency\n'
        with self.assertRaisesRegex(Hold,'missing_source'):
            self.build()
        del self.sources['uif/unselected_extra.py']
        with self.assertRaisesRegex(Hold,'source_pin'):
            self.build(source_files_sha256='f'*64)

    def test_bootstrap_scope_and_literal_locations_are_not_invented(self):
        self.files['forward/checkpoint.json'] = wire(dict(installer_unit='installer.service'))
        with self.assertRaisesRegex(Hold,'checkpoint_installer'):
            self.build()
        self.files['forward/checkpoint.json'] = wire(dict(installer_unit='bootstrap.service'))
        with self.assertRaisesRegex(Hold,'launcher_locations'):
            self.build(author_site_target=Path('/arbitrary/ordinary_author_runtime_site.normal-v1.py'))

    def test_control_mapping_covers_source_and_preserves_measured_packages(self):
        result = self.build()
        control = result['control_entries']['forward']
        self.assertIn('uif.helper',control['modules'])
        self.assertNotIn('uif',control['modules'])
        table = M._table(control['raw'])
        self.assertTrue(table['uif']['package'])
        self.assertEqual(table['uif.helper']['path'],str(self.install/'forward/src/uif/helper.py'))
        self.inventory['members']['/old-src/uif/__init__.py']['image']['sha256'] = 'e'*64
        with self.assertRaisesRegex(Hold,'image_changed'):
            self.build()

    def test_nonexec_custody_and_exact_anchor_preservation(self):
        result = self.build()
        for role in M.UNCHANGED_ANCHOR_ROLES:
            targets = result['unchanged_anchors'][role]['members']
            for direction in ('forward','inverse'):
                self.assertFalse(set(targets)&set(result['replacements'][direction]))
        self.custodies['shared']['mode'] = 0o555
        with self.assertRaisesRegex(Hold,'nonexecuting'):
            self.build()

    def test_layout_does_not_mutate_input_or_forge_handoff(self):
        before = deepcopy((self.files,self.sources,self.projected,self.inventory,self.prior,self.units))
        result = self.build()
        self.assertEqual(before,(self.files,self.sources,self.projected,self.inventory,self.prior,self.units))
        self.assertEqual(set(result['outside_manifest_handoffs']['forward'].values()),
                         {str(self.install/'forward/handoff.json')})


    def test_custody_socket_and_socket_unit_are_retained_exactly(self):
        target = '/etc/systemd/system/custody.socket'
        raw = b'[Socket]\nListenStream=/run/custody.sock\n'
        self.inventory['members'][target] = dict(role='custody',kind='socket',image=dict(
            raw=raw,sha256=sha256(raw).hexdigest(),custody=deepcopy(self.metadata)))
        self.prior['roles']['custody']['sockets'] = [target]
        self.units['custody']['socket_units'] = [dict(unit='custody.socket',fragment=target,state_sha256=digest(raw.hex()))]
        result = self.build()
        for direction in ('forward','inverse'):
            self.assertEqual(result['directions'][direction]['roles']['custody']['sockets'],[target])
            self.assertEqual(result['service_plan'][direction]['custody']['socket_units'],self.units['custody']['socket_units'])
            self.assertNotIn(target,result['replacements'][direction])

    def test_projected_control_body_cannot_change_owner_code(self):
        self.projected['forward/control-entry.py'] += b'raise RuntimeError("not the measured owner")\n'
        with self.assertRaisesRegex(Hold,'projected_control_body'):
            self.build()

    def test_custody_uses_pinned_original_writer_and_new_directional_owners(self):
        from tests.delivery.test_render_foo_coupled_custody import CoupledCustodyTests
        fixture = CoupledCustodyTests()
        fixture.setUp()
        profile = '/prior/custody.json'
        def measured(target,row):
            self.inventory['members'][target] = dict(role='shared',kind='configuration',
                image=dict(raw=wire(row),sha256=digest(row),custody=deepcopy(self.metadata)))
        measured(profile,fixture.profile)
        measured(self.prior['configuration'],fixture.prior)
        ref = dict(prior_launcher=fixture.launcher)
        states = self.measured_args('custody',fixture.prior,'--custody-profile '+profile+
            ' --custody-profile-sha256 '+digest(fixture.profile))
        for way, release in [('forward','3'*64),('inverse','6'*64)]:
            folder = self.install/way
            current = dict(fixture.selected,physical_release_sha256=release,
                writer_barrier=dict(fixture.selected['writer_barrier'],operation_sha256=self.intent.operation_sha256))
            launcher = dict(fixture.launcher,owner=dict(path=str(folder/'normal-owner.json'),sha256=digest(current)))
            self.files[way+'/normal-owner.json'] = wire(current)
            self.files[way+'/native-launcher.json'] = wire(launcher)
            updated = dict(fixture.profile,writer_launcher_profile=str(folder/'native-launcher.json'),
                           writer_launcher_profile_sha256=digest(launcher))
            self.projected[way+'/custody-profile.json'] = wire(updated)
            cmd = ('[Service]\nExecStart=/custody --configuration '+str(folder/'normal-owner.json')+
                ' --configuration-sha256 '+digest(current)+' --custody-profile '+str(folder/'custody-profile.json')+
                ' --custody-profile-sha256 '+digest(updated)+'\n').encode()
            self.projected[way+'/custody.conf'] = cmd
            plan = M._record(self.projected[way+'/service-plan.json'])
            plan['custody']['sha256'] = sha256(cmd).hexdigest()
            self.projected[way+'/service-plan.json'] = wire(plan)

        result = self.build(profile_commands=states,custody_reference=ref)
        for way in ('forward','inverse'):
            self.assertIn(str(self.install/way/'custody-profile.json'),
                          result['directions'][way]['roles']['custody']['readers'])
        with self.assertRaisesRegex(Hold,'custody_profile'):
            self.build()
        with self.assertRaises(Hold):
            self.build(profile_commands=states,custody_reference=dict(ref,prior_launcher=fixture.selected_launcher))
        bad = deepcopy(states)
        bad['custody']['ExecStart'] = bad['custody']['ExecStart'].replace(profile,'/elsewhere')
        with self.assertRaisesRegex(Hold,'custody_profile'):
            self.build(profile_commands=bad,custody_reference=ref)

    def test_forward_control_is_bound_to_real_checkpoint_and_dedicated_probe_directory(self):
        from tests.delivery.test_render_foo_successor_control import successor_control_inputs
        f = successor_control_inputs()
        op = self.intent.operation_sha256
        name = 'uif-resume-'+op[:16]
        checkpoint = dict(f['checkpoint'],operation_sha256=op,predecessor_invocation=self.intent.predecessor_invocation)
        self.files['forward/checkpoint.json'] = wire(checkpoint)
        for role,row in f['role_enrollments'].items():
            self.files['forward/roles/'+role+'.json'] = wire(dict(row,operation_sha256=op,
                handoff_path=str(self.install/'forward/handoff.json')))
        reader = dict(f['forward_reader'],operation_sha256=op,continuation_sha256=digest(checkpoint),
                      delivery_installer_unit='installer.service')
        self.readers['forward'] = dict(raw=wire(reader),sha256=digest(reader))
        prospective = dict(f['prospective_control'],operation_sha256=op,socket='/run/'+name+'/observer.sock')
        options = dict(prospective_control=prospective,prospective_control_sha256=digest(prospective),
                       projects=f['projects'])
        with self.assertRaisesRegex(Hold,'control_listener'):
            self.build(successor_control=options)
        raw = self.projected['forward/probe.conf'] + ('RuntimeDirectory='+name+
            '\nRuntimeDirectoryMode=0710\nRuntimeDirectoryPreserve=no\n').encode()
        self.projected['forward/probe.conf'] = raw
        plan = M._record(self.projected['forward/service-plan.json'])
        plan['probe']['sha256'] = sha256(raw).hexdigest()
        self.projected['forward/service-plan.json'] = wire(plan)
        result = self.build(successor_control=options)
        target = str(self.install/'forward/readers/successor-control.json')
        self.assertIn(target,result['directions']['forward']['roles']['control']['readers'])
        self.assertNotIn(target,result['directions']['inverse']['roles']['control']['readers'])
        self.assertEqual(M._record(result['replacements']['forward'][target]['raw'])['binding_sha256'],digest(reader))
        with self.assertRaisesRegex(Hold,'control_listener'):
            self.build()
