from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_isolation_control as control
from uif.handoff_store import digest, Hold
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from uif.stokowski_foo_held_loop import NativeResumeHandoff


class ControlTests(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.base/'forward'
        self.path = self.folder/'readers/successor-control.json'
        self.projects = ('A','B','C','D','E','UIF')
        self.paused = self.projects[:-1]
        self.original = (HeldReservation(*[k*64 for k in 'abcd']),)
        self.held = self.original
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,'4'*64,
            digest(dict(projects=self.projects,reservations=[asdict(r) for r in self.held])), '6'*64)
        selected = dict(unit='native.service',release_sha256='3'*64)
        b = dict(schema='uif.foo-isolated-readers/3', installation_sha256='1'*64,operation_sha256='4'*64,
            isolated_direction='forward',release_sha256='3'*64,selection_sha256=digest(selected),
            accounting_path='/account',accounting_sha256='7'*64,continuation_sha256='8'*64,
            deployment_sha256='9'*64,native_uid=1000,probe_unit='probe.service',destination={})
        self.binding = SimpleNamespace(barrier=SimpleNamespace(directory=self.base,successor_leaf='admitted'),row=b,pin=digest(b),units=('native.service','probe.service','install.service'),
            uids=(1000,0,0), endpoints=(Path('/run/held/native.sock'),Path('/run/held/probe.sock')),
            destination=SimpleNamespace(selection_path=Path('/selection')))
        self.row = dict(schema='uif.foo-isolated-successor-control/1',installation_sha256='1'*64,
            operation_sha256='4'*64,binding_sha256=digest(b),intent_sha256=digest(asdict(self.intent)),
            projects=list(self.projects),user_stop_path='/stop',user_stop_generation=7,
            journal_directory='/journals',socket='/run/observation/resume.sock',peer_gid=123)
        self.pin = digest(self.row)
        self.stop = dict(schema='uif.foo-control-user-stop/1',project='UIF',installation_sha256='1'*64,
            operation_sha256='4'*64,generation=7,user_stop=False)
        self.records = {self.path:self.row,Path('/selection'):selected, Path('/stop'):self.stop}
        self.enterContext(patch.object(control,'protected_record',side_effect=lambda path:self.records[Path(path)]))
        self.identity = ControlProcessIdentity(32,'b'*32)
        self.enterContext(patch.object(control,'bind_foo_live_destination_observer',
            return_value=lambda destination:(self.identity,'a'*64,'b'*64)))
        self.roots = {name:self.base/name for name in ('control-decisions','control-writer','control-completions',
            'native','native-source','publisher','admissions','plans','heads','stage')}
        for root in self.roots.values():
            root.mkdir()
        (self.base/'workspace').mkdir()

    def bind(self):
        return control.bind_foo_successor_control(enrollment_path=self.path,enrollment_sha256=self.pin,
            binding=self.binding,intent=self.intent,manifest_sha256='9'*64,operation_directory=self.base,
            folder=self.folder,projects=self.projects,read_paused_projects=lambda:self.paused,
            read_authority=lambda:tuple((r.fence_sha256,r.claim_sha256) for r in self.held),
            read_original_reservations=lambda:self.held,read_inventory_roots=lambda:(self.roots,self.base/'workspace'),
            read_authenticated_roots=lambda:(),read_authenticated_successors=lambda:(),
            verify_installer_exclusion=lambda:True)

    def test_dedicated_record_is_mandatory(self):
        path = str(self.path)
        layout = dict(roles=dict(control=dict(readers=['/native.json']),
            native=dict(startup=str(self.folder/'roles/native.json'))),members={path:dict(sha256=self.pin)})
        with self.assertRaisesRegex(Hold,'artifact_control_enrollment'):
            control.control_member(layout,None)
        layout['roles']['control']['readers'].append(path)
        with self.assertRaisesRegex(Hold,'artifact_control_enrollment'):
            control.control_member(layout,self.binding.pin)
        self.assertEqual(control.control_member(layout,self.pin),self.path)

    def test_successor_rechecks_stop_pause_and_original_inventory(self):
        owner = self.bind()
        self.assertEqual(owner.read_successor().reservations,self.original)
        for key,value in [('generation',8),('user_stop',True)]:
            with patch.dict(self.stop,{key:value}),self.assertRaisesRegex(Hold,'user_stop'):
                owner.read_successor()
        self.paused = self.projects
        with self.assertRaisesRegex(Hold,'control_changed'):
            owner.read_successor()
        self.paused = self.projects[:-1]
        (self.roots['native']/'unknown').write_bytes(b'unmatched')
        with self.assertRaisesRegex(Hold,'unclassified'):
            owner.read_successor()

    def test_admitted_read_uses_authenticated_native_ingress_instead_of_loop(self):
        owner = self.bind()
        (self.base/'admitted').touch()
        self.records[self.base/'intent.json'] = dict(manifest='9'*64,successor_control_sha256=self.pin)
        self.paused = self.projects
        with patch.object(control, 'bind_isolation_resume_client') as bind:
            read = bind.return_value.read_paused_projects
            read.return_value = self.projects[:-1]
            self.assertEqual(owner.read_successor().paused_projects,self.projects[:-1])
            self.assertEqual(read.call_count,2)
            self.assertTrue(bind.call_args.kwargs['separate_observation'])
            read.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                owner.read_successor()

    def test_rebinding_the_inventory_is_not_an_authenticated_addition(self):
        owner = self.bind()
        self.roots['native'] = self.roots['publisher']
        with self.assertRaisesRegex(Hold, 'exclusion'):
            owner.read_successor()

    def test_cannot_rebaseline_after_authority_drift(self):
        self.held = (HeldReservation(*[k*64 for k in 'abce']),)
        with self.assertRaisesRegex(Hold,'control_custody'):
            self.bind()

    def test_post_manifest_native_handoff_rechecks_original_and_scope(self):
        original = dict(manifest='9'*64, held_intent_sha256=digest(asdict(self.intent)),
            successor_control_sha256=self.pin, isolated_readers=dict(forward=dict(binding_sha256=self.binding.pin)))
        def publish(path,data,verify):
            self.assertTrue(verify())
            self.assertNotIn(path,self.records)
            self.records[path] = data
        with patch('uif.stokowski_foo_isolation_listener._publish',side_effect=publish):
            control.publish_resume_inputs(folder=self.folder,binding=self.binding,intent=self.intent,
                manifest='9'*64,original=original,projects=self.projects,verify=lambda:True)
        self.assertEqual(self.records[self.folder/'resume-owner.json']['original_sha256'],digest(original))
        from uif import stokowski_foo_isolation_listener as listener
        with patch.object(listener,'_publish',side_effect=AssertionError), \
                patch.object(listener,'_verify_existing') as verify:
            control.publish_resume_inputs(folder=self.folder,binding=self.binding,intent=self.intent,
                manifest='9'*64,original=original,projects=self.projects,verify=lambda:True,
                verify_existing=True)
            self.assertEqual(verify.call_count,2)
            for call in verify.call_args_list:
                path, value, check = call.args
                self.assertTrue(check())
                self.assertEqual(value,self.records[path])
        launch = SimpleNamespace(binding=self.binding,intent=self.intent,projects=self.projects,
            manifest_sha256='9'*64,verify_writer_scope=lambda:True)
        entry = dict(operation='existing')
        native = control.bind_role_resume(launch=launch,role='native',folder=self.folder,
            read_custody=lambda issue:None,read_resume=lambda:(digest(entry),self.original))
        self.assertIsInstance(native,NativeResumeHandoff)
        self.assertTrue(native.verify_scope_on_loop(entry))
        self.assertFalse(native.verify_scope_on_loop({}))
        self.records[self.folder/'resume-observation.json'] = {}
        self.assertFalse(native.verify_scope_on_loop(entry))

    def test_check_all_staged_socket_parents_before_placement(self):
        from uif import stokowski_foo_isolation_artifacts as artifacts
        from uif.handoff_store import wire
        from uif.stokowski_foo_isolation_site import ROLES

        def check(collision):
            inputs = {self.path:self.row}
            roles = {}
            for role in ROLES:
                target = self.folder/'roles'/(role+'.json')
                roles[role] = dict(startup=str(target))
                parent = 'observation' if role == collision else 'custody'
                inputs[target] = {'observer_socket':f'/run/{parent}/{role}.sock'}
            roles['control']['readers'] = [str(self.path)]
            parent = 'observation' if collision == 'cold' else 'custody'
            inputs[self.folder/'checkpoint.json'] = {'socket':f'/run/{parent}/held.sock'}
            members = {str(k):dict(sha256=digest(v)) for k,v in inputs.items()}
            manifest = dict(members={k:dict(forward=dict(artifact=dict(path=k,**v),custody={}))
                                     for k,v in members.items()})
            path = self.base/'manifest.json'
            inputs[path] = manifest
            def read(p,pin,custody=None):
                self.assertEqual(digest(inputs[p]),pin)
                return wire(inputs[p])
            with patch.object(artifacts,'_read',side_effect=read):
                control.verify_staged_control(layout=dict(roles=roles,members=members),
                    manifest_path=path,manifest_sha256=digest(manifest),pin=self.pin,
                    binding=self.binding,intent=self.intent,projects=self.projects)

        check(None)
        for key in (*ROLES,'cold'):
            with self.subTest(key=key), self.assertRaisesRegex(Hold,'shared_directory'):
                check(key)
        self.stop['user_stop'] = True
        with self.assertRaisesRegex(Hold,'user_stop'):
            check(None)

    def test_installer_roots_recheck_both_protected_documents(self):
        from tools.delivery.run_foo_install_owner import _bind_inventory_roots
        directory = self.base/'owner'
        path = directory/'reservations.json'
        inventory = directory/'inventory.json'
        common = dict(installation_sha256=self.intent.installation_sha256,operation_sha256=self.intent.operation_sha256)
        current = dict(schema='uif.foo-bootstrap-inventory/1',**common,
                       roots={k:str(v) for k,v in self.roots.items()},workspace_root=str(self.base/'workspace'))
        enrollment = dict(schema='uif.foo-bootstrap-reservations/1',**common,
                          inventory=dict(path=str(inventory),sha256=digest(current)))
        records = {path:enrollment,inventory:current}
        with patch('uif.stokowski_cloudflare.remote_authority.protected_record',side_effect=records.__getitem__):
            read = _bind_inventory_roots(path,digest(enrollment),self.intent,lambda:True)
            self.assertEqual(read(),(self.roots,self.base/'workspace'))
            with patch.dict(current,workspace_root='/changed'),self.assertRaisesRegex(Hold,'bootstrap_inventory'):
                read()
            with patch.dict(enrollment,inventory={}),self.assertRaisesRegex(Hold,'bootstrap_reservations'):
                read()


class RetainedHandoffTests(TestCase):
    def test_existing_is_canonical_immutable_and_never_repaired(self):
        from uif import stokowski_foo_isolation_listener as listener
        from uif.handoff_store import wire
        from os import stat_result
        root = Path(self.enterContext(TemporaryDirectory()))
        path = root/'handoff.json'
        value = dict(operation='existing')
        source = wire(value)
        path.write_bytes(source)
        path.chmod(0o444)
        original = path.lstat()
        attrs = list(original)
        attrs[4] = 0
        with patch.object(listener.os,'getresuid',return_value=(0,)*3), \
                patch.object(listener,'protected_record',return_value=value), \
                patch.object(Path,'lstat',return_value=stat_result(attrs)):
            listener._verify_existing(path,value,lambda:True)
            with self.assertRaises(Hold):
                listener._verify_existing(path,dict(operation='replaced'),lambda:True)
            with self.assertRaises(Hold):
                listener._verify_existing(path,value,lambda:False)
        self.assertEqual(path.read_bytes(),source)
        self.assertEqual(original.st_ino,path.lstat().st_ino)
