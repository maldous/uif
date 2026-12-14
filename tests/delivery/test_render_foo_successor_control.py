"""Pure Control enrollment projection, never authenticating synthetic fixture state."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_control import _validate_control, _stop
from uif.stokowski_foo_isolation_site import ROLES, role_enrollment
from tools.delivery.render_foo_successor_control import render_successor_control


def successor_control_inputs():
    """Synthetic data only; no protected operator intent or authorization proof."""
    intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,'4'*64,'5'*64,'6'*64)
    projects = ('ANQR','CIX','CQ','Cloud','OffMenu','UIF')
    checkpoint = dict(schema='uif.foo-held-startup-checkpoint/2',operation_sha256='4'*64,
        native_unit='native.service',native_uid=1000,installer_unit='bootstrap.service',
        socket='/run/bootstrap/held.sock',project='UIF',failed_sha256='7'*64,retrying_sha256='8'*64,
        settlements_sha256=digest([]),settlements=[],settlement_originals=[],predecessor_invocation='a'*32)
    reader = dict(schema='uif.foo-isolated-readers/3',installation_sha256='1'*64,operation_sha256='4'*64,
        release_sha256='3'*64,owner_release_binding_sha256='9'*64,selection_sha256='a'*64,
        continuation_sha256=digest(checkpoint),deployment_sha256='b'*64,accounting_sha256='c'*64,
        isolated_direction='forward',native_uid=1000,native_socket='/run/native/native.sock',
        probe_socket='/run/probe/probe.sock',probe_unit='probe.service',installer_unit='bootstrap.service',
        delivery_installer_unit='ordinary-installer.service',accounting_path='/private/accounting.json',
        writer_directory='/private/writer-barrier',writer_device=1,writer_inode=2,
        destination=dict(repository='maldous/uif',unit='native.service',selection_path='/private/selection.json',
                         receipt_root='/private/receipts',entry_path='/opt/native/launch.py'))
    sites = {role:role_enrollment(role=role,role_unit=role+'.service',role_uid=1000 if role=='native' else (983 if role=='control' else 0),
        installer_unit='bootstrap.service',observer_socket='/run/role-observers/'+role+'.sock',
        operation_sha256='4'*64,installation_sha256='1'*64,direction='forward',projects=projects,
        custody_issue_id='00000000-0000-0000-0000-000000000001',handoff_path='/private/forward/handoff.json')
        for role in ROLES}
    prospective = dict(schema='uif.foo-successor-control-input/1',project='UIF',installation_sha256='1'*64,
        operation_sha256='4'*64,generation=7,user_stop=False,user_stop_path='/private/control-stop/stop.json',
        journal_directory='/private/resume-journal',socket='/run/unique-resume/observer.sock',peer_gid=1000)
    return dict(intent=intent,forward_reader=reader,forward_reader_sha256=digest(reader),projects=projects,
        prospective_control=prospective,prospective_control_sha256=digest(prospective),
        role_enrollments=sites,checkpoint=checkpoint)


class SuccessorControlRendererTests(TestCase):
    def setUp(self):
        self.args = successor_control_inputs()

    def render(self, repin=False):
        if repin:
            self.args['forward_reader_sha256'] = digest(self.args['forward_reader'])
            self.args['prospective_control_sha256'] = digest(self.args['prospective_control'])
        return render_successor_control(**self.args)

    def test_exact_output_satisfies_real_control_and_stop_validators(self):
        before = deepcopy(self.args)
        raw = self.render()
        row = decode(raw)
        self.assertEqual(raw,wire(row))
        binding = SimpleNamespace(row=self.args['forward_reader'],pin=self.args['forward_reader_sha256'],
            endpoints=(Path('/run/native/native.sock'),Path('/run/probe/probe.sock')))
        self.assertEqual(_validate_control(row,digest(row),binding,self.args['intent'],self.args['projects']),row)
        supplied_stop_fixture = dict(schema='uif.foo-control-user-stop/1',project='UIF',
            installation_sha256='1'*64,operation_sha256='4'*64,generation=7,user_stop=False)
        with patch('uif.stokowski_foo_isolation_control.protected_record',return_value=supplied_stop_fixture):
            result = _stop(row)
        self.assertEqual(result.generation,7)
        self.assertFalse(result.user_stop)
        self.assertNotIn('user_stop',row)
        self.assertEqual(before,self.args)

    def test_generation_and_false_are_explicit_and_strict_not_startup_defaults(self):
        for field,value in (('generation',True),('generation',-1),('user_stop',0),('user_stop',True)):
            self.args = successor_control_inputs()
            self.args['prospective_control'][field] = value
            with self.subTest(field=field,value=value),self.assertRaises(Hold):
                self.render(repin=True)
        self.args = successor_control_inputs()
        del self.args['prospective_control']['generation']
        with self.assertRaisesRegex(Hold,'input'):
            self.render(repin=True)

    def test_independent_input_pins_and_exact_scopes_required(self):
        self.args['prospective_control']['generation'] = 8
        with self.assertRaisesRegex(Hold,'input'):
            self.render()
        for field,value in (('project','CIX'),('installation_sha256','e'*64),('operation_sha256','f'*64)):
            self.args = successor_control_inputs()
            self.args['prospective_control'][field] = value
            with self.subTest(field=field),self.assertRaisesRegex(Hold,'input'):
                self.render(repin=True)
        self.args = successor_control_inputs()
        self.args['prospective_control']['extra_proof'] = 'fabricated'
        with self.assertRaisesRegex(Hold,'input'):
            self.render(repin=True)

    def test_forward_only_and_reader_pin_binding(self):
        self.args['forward_reader']['probe_unit'] = 'another-probe.service'
        with self.assertRaisesRegex(Hold,'forward_reader'):
            self.render()
        for field,value in (('isolated_direction','rollback'),('schema','uif.foo-isolated-readers/2'),
                            ('release_sha256','6'*64)):
            self.args = successor_control_inputs()
            self.args['forward_reader'][field] = value
            with self.subTest(field=field),self.assertRaisesRegex(Hold,'forward_reader'):
                self.render(repin=True)

    def test_checkpoint_and_role_inputs_must_match_original_bootstrap_scope(self):
        self.args['checkpoint']['socket'] = '/run/changed/held.sock'
        with self.assertRaisesRegex(Hold,'checkpoint'):
            self.render()
        self.args = successor_control_inputs()
        self.args['role_enrollments']['control']['installer_unit'] = 'ordinary-installer.service'
        with self.assertRaisesRegex(Hold,'role_scope'):
            self.render()
        self.args = successor_control_inputs()
        self.args['role_enrollments']['source']['projects'] = list(reversed(self.args['projects']))
        with self.assertRaises(Hold):
            self.render()

    def test_resume_socket_directory_cannot_be_shared_with_any_role_or_held_reader(self):
        for socket in ('/run/native/resume.sock','/run/probe/resume.sock',
                       '/run/bootstrap/resume.sock','/run/role-observers/resume.sock'):
            self.args = successor_control_inputs()
            self.args['prospective_control']['socket'] = socket
            with self.subTest(socket=socket),self.assertRaises(Hold):
                self.render(repin=True)

    def test_paths_peer_group_and_six_projects_are_strict(self):
        for field,value in (('socket','/outside/observer.sock'),('socket','/run/dir/../observer.sock'),
                            ('user_stop_path','/private/resume-journal/stop.json'),
                            ('journal_directory','/private/control-stop/stop.json/subdir'),
                            ('user_stop_path','/run/unique-resume/stop.json'),('peer_gid',True),('peer_gid',0)):
            self.args = successor_control_inputs()
            self.args['prospective_control'][field] = value
            with self.subTest(field=field,value=value),self.assertRaises(Hold):
                self.render(repin=True)
        self.args = successor_control_inputs()
        self.args['projects'] = self.args['projects'][:-1]
        with self.assertRaisesRegex(Hold,'projects'):
            self.render()

    def test_no_host_reads_or_runtime_identity_calls_during_projection(self):
        with patch('uif.stokowski_foo_isolation_control.protected_record',side_effect=AssertionError('no reads')), \
             patch('subprocess.check_output',side_effect=AssertionError('no manager calls')), \
             patch('builtins.open',side_effect=AssertionError('no file I/O')):
            self.assertIsInstance(self.render(),bytes)
