from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

from uif import stokowski_foo_isolation_roles as roles
from uif.handoff_store import digest, Hold
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from uif.stokowski_foo_writer_barrier import DeferredSuccessor, SuccessorSendReadback
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from test_stokowski_foo_writer_barrier import owner_directory
from tempfile import TemporaryDirectory


class RoleTests(TestCase):
    def setUp(self):
        self.projects = ('ANQR','CIX','CQ','Cloud','OffMenu','UIF')
        item = HeldReservation(*[k*64 for k in '2345'])
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'a'*32, '4'*64,
            digest(dict(projects=self.projects, reservations=[asdict(item)])), '6'*64)
        self.b = b = object.__new__(roles.HeldReadBinding)
        b.path = Path('/binding')
        b.units = ('native.service','probe.service','install.service')
        b.destination = SimpleNamespace(selection_path=Path('/selection'))
        self.sel = dict(launcher_sha256='7'*64, release_sha256='3'*64, mode='normal',unit=b.units[0])
        b.row = dict(isolated_direction='forward',operation_sha256='4'*64,installation_sha256='1'*64,
                     release_sha256='3'*64,selection_sha256=digest(self.sel))
        b.pin = digest(b.row)
        b.barrier = owner_directory(self, Path(self.enterContext(TemporaryDirectory()))/'seal', self.intent)
        b.barrier.seal(self.intent, '8'*64, lambda: True)
        self.enterContext(patch.object(roles, 'protected_record',
            side_effect=lambda p: {b.path:b.row, b.destination.selection_path:self.sel}[p]))
        self.subject = SuccessorSendReadback('4'*64,digest(self.sel),'3'*64,
            ControlProcessIdentity(123,'b'*32),self.projects[:-1],(item,))
        self.reader = Mock(return_value=self.subject)
        self.entry = roles.IsolatedRoleLaunch(b,self.intent,'8'*64,self.projects,self.reader,lambda:True)
        self.live = Mock(return_value=(self.subject.identity,'9'*64,'7'*64))
        self.enterContext(patch.object(roles, 'bind_foo_live_destination_observer',return_value=self.live))

    def test_every_owner_starts_sealed_and_reopens_only_for_live_selection(self):
        def start(**kw):
            return kw
        probe = self.entry.probe(start)
        control = self.entry.writer(start, assembly='assembly')
        with patch.object(roles,'HeldNativePort'), patch(
                'uif.stokowski_foo_configured_normal_launcher.bind_configured_normal_launcher',
                side_effect=start):
            native = self.entry.native(profile_path=Path('/profile'),profile_sha256='0'*64,
                                       read_custody=Mock())
        for port in (probe['successor_writer'], control['successor'][1], native['successor_writer']):
            self.assertIs(type(port), DeferredSuccessor)
            with self.assertRaises(Hold), port.sending():
                self.fail('unadmitted send')
        self.reader.assert_not_called()
        self.b.barrier.activate_successor(self.intent, '8'*64, digest(self.sel),
            expected_projects=self.projects, read_successor=self.reader, verify_exclusion=lambda: True)
        with probe['successor_writer'].sending(), control['successor'][1].sending():
            pass
        self.sel['launcher_sha256'] = '0'*64
        with self.assertRaisesRegex(Hold,'role_selection'), native['successor_writer'].sending():
            self.fail('entry drift')

    def test_rollback_and_changed_original_never_enroll(self):
        self.b.row.update(isolated_direction='rollback',release_sha256='6'*64)
        with self.assertRaises(Hold):
            self.entry._deferred()
        self.b.pin=digest(self.b.row)
        self.assertIsNone(replace(self.entry)._deferred())
        with self.assertRaises(Hold):
            replace(self.entry,projects=('UIF',))

    def test_native_resume_handoff_only_enters_forward_v3_launcher(self):
        from uif.stokowski_foo_held_loop import NativeResumeHandoff
        self.b.row.update(schema='uif.foo-isolated-readers/3',delivery_installer_unit='delivery.service')
        self.b.pin = digest(self.b.row)
        handoff = NativeResumeHandoff(Path('/resume'), '0'*64,self.intent,'8'*64,self.b.pin,
            self.projects,Mock(),Mock(),Mock())
        with patch.object(roles,'HeldNativePort') as port, patch(
            'uif.stokowski_foo_configured_normal_launcher.bind_configured_normal_launcher',return_value='native'):
            self.assertEqual(self.entry.native(profile_path=Path('/profile'),profile_sha256='0'*64,
                                               read_custody=Mock(),resume_handoff=handoff),'native')
            self.assertIs(port.call_args.kwargs['resume_handoff'],handoff)
        self.b.row['schema'] = 'uif.foo-isolated-readers/2';self.b.pin=digest(self.b.row)
        with self.assertRaisesRegex(Hold,'role_resume'):
            self.entry.native(profile_path=Path('/profile'),profile_sha256='0'*64,
                              read_custody=Mock(),resume_handoff=replace(handoff,binding_sha256=self.b.pin))
