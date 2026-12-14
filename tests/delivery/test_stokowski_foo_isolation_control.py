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
        self.binding = SimpleNamespace(row=b,pin=digest(b),units=('native.service','probe.service','install.service'),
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
            read_original_reservations=lambda:self.held,roots=self.roots,workspace_root=self.base/'workspace',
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
