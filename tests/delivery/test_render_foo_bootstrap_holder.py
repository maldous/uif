from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
import os

from tools.delivery import render_foo_bootstrap_holder as m
from uif.handoff_store import Hold


class HolderTests(TestCase):
    def setUp(self):
        self.plan = m.BootstrapHolder('a'*64,'b'*64,'bootstrap.service','ordinary.service',
            Path('/opt/retirement'),'c'*64,Path('/opt/installer.json'),'d'*64,Path('/opt/code.zip'),'e'*64)
        self.owner = m.ControlProcessIdentity(444444,'a'*32)
        self.delivery = m.ControlProcessIdentity(444445,'b'*32)
        self.bootstrap = m.ControlProcessIdentity(os.getpid(),'c'*32)
        self.state = NS(pid=self.owner.pid,invocation=self.owner.invocation,
            processes=(self.owner.pid,),job='',part_of=(),active='active',sub='running')
        self.raw = b''.join(os.fsencode(a)+b'\0' for a in self.plan.command())
        self.policy = ('Restart=no\nRuntimeMaxUSec=infinity\nType=exec\nTransient=yes\nPartOf=\n'
            'BindsTo=\nStopWhenUnneeded=no\nNoNewPrivileges=yes\nPrivateNetwork=yes\nProtectSystem=strict\n')
        self.enterContext(patch.object(m.subprocess,'check_output',side_effect=lambda *a,**k:self.policy))
        self.enterContext(patch.object(Path,'read_bytes',side_effect=lambda:self.raw))
        self.enterContext(patch.multiple(m,
            bind_control_systemd_identity=lambda u:lambda:self.bootstrap if u==self.plan.bootstrap_unit else self.owner,
            _selected_installer=lambda *a:self.delivery, _read_unit=lambda u:self.state,
            _pair=lambda **k:('retirement','installer'), _owns_pair=lambda pid,pair:True))

    def test_detached_no_restart_no_timeout(self):
        launch = self.plan.launch()
        self.assertEqual(launch[-len(self.plan.command()):],self.plan.command())
        self.assertIn('--property=Restart=no',launch)
        self.assertIn('--property=RuntimeMaxSec=infinity',launch)
        self.assertIn('--unit='+self.plan.unit,launch)
        self.assertFalse({'--wait','--pipe','--pty'} & set(launch))
        compile(m._LOADER,'holder','exec')
        self.assertEqual(m.observe_holder(self.plan),self.owner)

    def test_reject_mixed_paths_and_owners(self):
        for args in (dict(archive=self.plan.retirement_path),dict(archive=Path('/opt/../bad')),
                dict(installer_profile=Path('/opt/%n')),dict(archive_sha256='unknown'),
                dict(bootstrap_unit=self.plan.installer_unit),dict(installer_unit=self.plan.unit)):
            with self.subTest(args=args),self.assertRaises(Hold):
                replace(self.plan,**args)

    def test_no_substitution(self):
        for args in (dict(archive_sha256='f'*64),dict(installer_profile_sha256='e'*64),
                    dict(operation_sha256='b'*64),dict(installation_sha256='f'*64)):
            with self.subTest(args=args),self.assertRaisesRegex(Hold,'changed'):
                m.observe_holder(replace(self.plan,**args))

    def test_reject_automatic_teardown_or_restart(self):
        good = self.policy
        for old,new in [('infinity','20s'),('Restart=no','Restart=always'),
                        ('PartOf=','PartOf=ordinary.service'),('BindsTo=','BindsTo=ordinary.service'),
                        ('StopWhenUnneeded=no','StopWhenUnneeded=yes')]:
            self.policy = good.replace(old,new)
            with self.subTest(old=old),self.assertRaisesRegex(Hold,'lifetime'):
                m.observe_holder(self.plan)

    def test_missing_lock_on_second_read(self):
        with patch.object(m,'_owns_pair',side_effect=[True,False]),self.assertRaisesRegex(Hold,'changed'):
            m.observe_holder(self.plan)

    def test_wrong_control_group(self):
        self.state.processes += (1234,)
        with self.assertRaisesRegex(Hold,'process'):
            m.observe_holder(self.plan)

    def binding(self):
        binding = object.__new__(m.HeldReadBinding)
        binding.verify = lambda:True
        binding.barrier = object()
        binding.units = ('native.service','probe.service',self.plan.bootstrap_unit)
        binding.row = dict(schema='uif.foo-isolated-readers/3',isolated_direction='forward',
            delivery_installer_unit=self.plan.installer_unit,operation_sha256='a'*64,installation_sha256='b'*64)
        return dict(plan=self.plan,receipt=self.owner,binding=binding,
            intent=NS(operation_sha256='a'*64,installation_sha256='b'*64),
            manifest_sha256='1'*64,original_sha256='2'*64,operation_directory=Path('/opt/op'),
            participant_coverage=lambda *a:False)

    def test_installer_consumes_receipt_without_inventing_coverage(self):
        with patch.object(m,'bind_foo_bootstrap_exclusion',side_effect=lambda **kw:kw):
            ports = m.bind_commissioned_exclusion(**self.binding())
        self.assertEqual(ports['holder_identity'],self.owner)
        self.assertEqual(ports['holder_unit'],self.plan.unit)
        self.assertFalse(ports['participant_coverage'](1,2,3))

    def test_wrong_receipt_or_installer(self):
        args = self.binding()
        with self.assertRaisesRegex(Hold,'handoff'):
            m.bind_commissioned_exclusion(**dict(args,receipt=self.delivery))
        self.bootstrap = self.delivery
        with self.assertRaisesRegex(Hold,'handoff'):
            m.bind_commissioned_exclusion(**args)

    def test_handoff_cannot_change_in_binding(self):
        with patch.object(m,'bind_foo_bootstrap_exclusion'),patch.object(m,'observe_holder',
                side_effect=[self.owner,self.delivery]),self.assertRaisesRegex(Hold,'handoff'):
            m.bind_commissioned_exclusion(**self.binding())

    def test_placed_handoff_requires_same_live_holder_and_parked_installer(self):
        args = self.binding()
        args['binding'].barrier = NS(sealed=lambda *a:True,successor_entered=lambda:False)
        args['participant_coverage'] = lambda *a:True
        entry = dict(entered=True,predecessor_invocation="a"*32)
        switch = dict(original_sha256=args['original_sha256'],stop_entry_sha256=m.digest(entry),
                      operation_sha256=self.plan.operation_sha256)
        group = dict(operation_sha256=self.plan.operation_sha256,switch_intent_sha256=m.digest(switch),
                     states=dict(installer=[dict(unit=self.plan.installer_unit,active='active',
                                            pid=self.delivery.pid,invocation=self.delivery.invocation)]))
        records = {'held-apply':entry,'held-switch-forward':switch,'service-group-stop-forward':group}
        parked = NS(unit=self.plan.installer_unit,pid=0,active='inactive',sub='dead',
                    invocation=self.delivery.invocation,job='',processes=())
        args['recovery_group_stop_sha256'] = m.digest(group)
        with patch.object(m,'protected_record',side_effect=lambda path:records[path.stem]), \
                patch.object(m,'_selected_installer',side_effect=AssertionError), \
                patch.object(m,'_read_unit',side_effect=lambda u:self.state if u==self.plan.unit else parked), \
                patch.object(m,'bind_foo_bootstrap_exclusion',side_effect=lambda **kw:kw):
            self.assertEqual(m.bind_commissioned_exclusion(**args)['holder_identity'], self.owner)
            for change in (dict(receipt=self.delivery),dict(recovery_group_stop_sha256='e'*64),
                           dict(participant_coverage=lambda *a:False)):
                with self.assertRaises(Hold):
                    m.bind_commissioned_exclusion(**dict(args,**change))
            parked.pid = 45
            with self.assertRaises(Hold):
                m.bind_commissioned_exclusion(**args)

            parked.active,parked.sub='active','running'
            parked.invocation,parked.processes='9'*32,(45,)
            records['service-group-start-forward']=dict(entered=True)
            args['recovery_group_start_sha256']=m.digest(records['service-group-start-forward'])
            self.assertEqual(m.bind_commissioned_exclusion(**args)['holder_identity'],self.owner)
            records['service-group-started-forward']=dict(started=True)
            records['native-start-forward']=dict(operation_sha256=self.plan.operation_sha256,
                                                 previous_invocation=entry.get('predecessor_invocation'))
            args.update(recovery_group_terminal_sha256=m.digest(records['service-group-started-forward']),
                recovery_native_start_sha256=m.digest(records['native-start-forward']),
                recovery_native_identity=self.delivery,read_recovery_native_identity=lambda:self.delivery)
            self.assertEqual(m.bind_commissioned_exclusion(**args)['holder_identity'],self.owner)
            for change in (dict(recovery_group_terminal_sha256='d'*64),
                           dict(read_recovery_native_identity=lambda:self.owner)):
                with self.assertRaises(Hold):
                    m.bind_commissioned_exclusion(**dict(args,**change))
