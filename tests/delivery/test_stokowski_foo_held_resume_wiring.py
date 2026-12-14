"""Only explicitly enrolled forward bootstrap readers install the resume owner."""
import asyncio
from dataclasses import asdict,replace
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock,patch

from uif.handoff_store import Hold,digest
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_held_loop import HeldNativeLoop,NativeResumeHandoff
from uif.stokowski_foo_held_transport import HeldReadBinding,HeldNativePort
from uif import stokowski_foo_held_transport as transport
from uif import stokowski_foo_isolation_resume_owner as resume


class HeldResumeWiringTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.projects = ('ANQR','CIX','CQ','Cloud','OffMenu','UIF')
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,'4'*64,'5'*64,'6'*64)
        self.binding = b = object.__new__(HeldReadBinding)
        b.path = Path('/reader');b.destination = SimpleNamespace(selection_path=Path('/selection'))
        b.units = ('native.service','probe.service','bootstrap.service');b.uids = (1000,0,0)
        b.verify = lambda:True
        b.row = dict(schema='uif.foo-isolated-readers/3',isolated_direction='forward',
            operation_sha256='4'*64,installation_sha256='1'*64,release_sha256='3'*64,
            selection_sha256='7'*64,delivery_installer_unit='delivery.service')
        b.pin = digest(b.row)
        self.profile = dict(schema='uif.foo-isolation-native-resume-owner/1',
            installation_sha256='1'*64,operation_sha256='4'*64,intent_sha256=digest(asdict(self.intent)),
            manifest_sha256='8'*64,original_sha256='9'*64,selection_sha256='7'*64,control_sha256='a'*64,
            projects=list(self.projects),native_uid=1000,native_unit='native.service',installer_unit='bootstrap.service',
            journal_directory='/native/journal',user_stop_generation=4)
        self.enrollment = Path('/resume-enrollment')
        self.activity = Mock()
        self.factory = Mock(return_value=self.activity)
        self.handoff = NativeResumeHandoff(self.enrollment,digest(self.profile),self.intent,'8'*64,b.pin,
            self.projects,self.factory,Mock(),Mock())
        def records(path):
            return b.row if path==b.path else self.profile
        self.enterContext(patch.object(transport,'protected_record',side_effect=records))
        self.enterContext(patch.object(resume,'protected_record',side_effect=records))

    async def test_absent_handoff_does_not_expose_resume_on_any_socket(self):
        port = HeldNativePort(self.binding,read_custody=Mock())
        self.assertFalse(port.ingress(Mock(),b'',{'schema':resume.SCHEMA}))
        self.assertIsNone(port.bridge.resume_handoff)
        self.factory.assert_not_called()

    async def test_forward_v3_handoff_binds_on_actual_captured_native_loop(self):
        port = HeldNativePort(self.binding,read_custody=Mock(),resume_handoff=self.handoff)
        bridge = port.bridge
        manager = SimpleNamespace(resume=Mock())
        manager_type = type('Manager',(),{'_uif_held_native_loop':bridge})
        bridge.manager_type = manager_type
        receiver = Mock(return_value=True)
        with patch('uif.stokowski_foo_held_activity.bind_native_held_sample',return_value=Mock()), \
             patch.object(resume,'bind_native_isolation_resume_owner',return_value=receiver) as bind:
            bridge._capture(manager,asyncio.get_running_loop(),manager_type)
            self.factory.assert_called_once_with(manager,asyncio.get_running_loop())
            self.assertIs(bind.call_args.kwargs['read_activity_on_loop'],self.activity)
            self.assertIs(bind.call_args.kwargs['manager'],manager)
            scope = bind.call_args.kwargs['verify_scope_on_loop']
            self.handoff.verify_scope_on_loop.return_value = True
            self.assertTrue(scope({}))
            peer = Mock();raw=b'request';record={'schema':resume.SCHEMA}
            self.assertTrue(port.ingress(peer,raw,record))
            receiver.assert_called_once_with(peer,raw,record)
            bridge._close(manager,asyncio.get_running_loop())
            self.assertFalse(scope({}))
            with self.assertRaisesRegex(Hold,'unavailable'):
                port.ingress(peer,raw,record)

    async def test_ordinary_old_schema_and_inverse_cannot_enable_receiver(self):
        for changed in (dict(schema='uif.foo-held-readers/2'),dict(schema='uif.foo-isolated-readers/1'),
                        dict(schema='uif.foo-isolated-readers/2'),dict(isolated_direction='rollback')):
            with self.subTest(changed=changed):
                original = self.binding.row
                self.binding.row = dict(original,**changed)
                self.binding.pin = digest(self.binding.row)
                with self.assertRaisesRegex(Hold,'enrollment'):
                    HeldNativePort(self.binding,read_custody=Mock(),resume_handoff=replace(
                        self.handoff,binding_sha256=self.binding.pin))
                self.binding.row = original;self.binding.pin=digest(original)
        self.factory.assert_not_called()

    async def test_delivery_installer_cannot_substitute_for_enrolled_bootstrap(self):
        self.profile['installer_unit'] = 'delivery.service'
        handoff = replace(self.handoff,enrollment_sha256=digest(self.profile))
        with self.assertRaisesRegex(Hold,'enrollment'):
            HeldNativePort(self.binding,read_custody=Mock(),resume_handoff=handoff)
        self.factory.assert_not_called()

    async def test_enrollment_drift_before_ingress_never_reaches_receiver(self):
        port = HeldNativePort(self.binding,read_custody=Mock(),resume_handoff=self.handoff)
        receiver = port.bridge.resume_receiver = Mock(return_value=True)
        self.profile['selection_sha256'] = '0'*64
        with self.assertRaises(Hold):
            port.ingress(Mock(),b'',{'schema':resume.SCHEMA})
        receiver.assert_not_called()
