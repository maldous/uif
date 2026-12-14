from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
import json

from tools.delivery import repair_foo_partial_start as m
from uif.handoff_store import digest, Hold
from uif.stokowski_foo_isolation_service_owner import ServiceState


class PartialRepairTests(TestCase):
    def test_fixed_role_import_order(self):
        for role in m.ORDER:
            template = 'sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))'
            if role in ('custody','publisher'):
                template = template.replace('.parents[2]', '.parent')
            if role == 'installer':
                template = template.replace('"', "'")
            source = (template+'\nimport uif\n').encode()
            result = m.corrected(role,source)
            self.assertIn(b'.parents[2]',result)
            self.assertLess(result.index(b'ordinary_foo_control_site'),result.index(b'import uif'))
            for changed in (result,source+source,b''):
                with self.assertRaises(Hold):
                    m.corrected(role,changed)

    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.folder = base/'repair'
        self.operation = base/'op'
        self.operation.mkdir()
        self.folder.mkdir(mode=0o700)
        self.live = {}
        self.calls = []
        for i,role in enumerate(m.ORDER):
            bad = role in ('custody','installer')
            name = role+'.service'
            self.live[name] = ServiceState(name,str(i)*32,'failed' if bad else 'inactive',
                'failed' if bad else 'dead',0,'',(),'',())
        for name in m.ORIGINALS:
            doc = dict(states={r:[dict(unit=r+'.service')] for r in m.ORDER})
            (self.operation/(name+'.json')).write_bytes(m.wire(doc))
        self.enterContext(patch.object(m,'protected_record',side_effect=lambda path:json.loads(path.read_bytes())))
        rows = {r:dict(target='/opt/'+r,before='b'*64,after='c'*64,custody={}) for r in m.ORDER}
        self.enterContext(patch.object(m,'package',return_value=(rows,{r:b'launch' for r in m.ORDER})))
        self.write = self.enterContext(patch.object(m,'_write'))
        self.enterContext(patch.object(m,'_read'))
        self.enterContext(patch.object(m,'_read_unit',side_effect=self.live.__getitem__))
        approval = dict(schema='uif.foo-owner-repair/1',manifest_sha256='1'*64,order=list(m.ORDER),
            operation_sha256=m.sha256(b'op').hexdigest(),originals=m._scope(self.operation),
            launchers=rows,parked={k[:-8]:v.invocation for k,v in self.live.items()})
        self.scope = dict(manifest_path=base/'manifest',manifest_sha256='1'*64,
            operation_directory=self.operation,folder=self.folder,approval_sha256=digest(approval))
        self.options = dict(**self.scope,approval=approval,check_exclusion=lambda:True,
            qualify=lambda rows:True,read_unit=self.live.__getitem__,start=self.start)

    def start(self,unit):
        self.calls.append(unit)
        self.assertTrue((self.folder/('start-'+unit[:-8]+'.json')).exists())
        pid = 50 + len(self.calls)
        self.live[unit] = replace(self.live[unit],pid=pid,processes=(pid,),active='active',
            sub='running',invocation=f'{pid:032x}')

    def test_one_receipt_per_start_and_reject_drift(self):
        result = m.place_and_start(**self.options)
        self.assertEqual(self.calls,[r+'.service' for r in m.ORDER])
        self.assertEqual(self.write.call_count,5)
        reader = m.bind_owner_repair(**self.scope,terminal_sha256=digest(result),verify_exclusion=lambda:True)
        before = {'/opt/'+r:dict(sha256='b'*64,custody={}) for r in m.ORDER}
        self.assertTrue(all(v['sha256']=='c'*64 for v in reader.project(before).values()))
        with self.assertRaises(Hold):
            reader.project(reader.project(before))
        (self.folder/'start-probe.json').write_text('{}')
        with self.assertRaises(Hold):
            reader.verify()

    def test_only_registered_cold_probe_may_replace_probe_identity(self):
        terminal = m.place_and_start(**self.options)
        probe = self.live['probe.service']
        replacement = replace(probe, pid=901, processes=(901,), invocation='9'*32)
        self.live['probe.service'] = replacement

        with self.assertRaises(Hold):
            m.bind_owner_repair(**self.scope, terminal_sha256=digest(terminal),
                                verify_exclusion=lambda: True)

        cold_probe = Mock(return_value=True)
        reader = m.bind_owner_repair(**self.scope, terminal_sha256=digest(terminal),
                                     verify_exclusion=lambda: True, cold_probe=cold_probe)
        self.assertTrue(reader.verify())
        cold_probe.assert_called_with(replacement, terminal['processes']['probe'])

        cold_probe.reset_mock()
        self.live['probe.service'] = probe
        self.live['source.service'] = replace(self.live['source.service'], pid=902,
                                               processes=(902,), invocation='8'*32)
        with self.assertRaises(Hold):
            reader.verify()
        cold_probe.assert_not_called()

    def test_cold_probe_must_attest_a_new_probe_and_cannot_mask_launcher_drift(self):
        terminal = m.place_and_start(**self.options)
        probe = self.live['probe.service']
        # A new InvocationID without a new process is not a cold replacement.
        self.live['probe.service'] = replace(probe, invocation='9'*32)
        with self.assertRaises(Hold):
            m.bind_owner_repair(**self.scope, terminal_sha256=digest(terminal),
                                verify_exclusion=lambda: True, cold_probe=lambda *_: True)

        self.live['probe.service'] = replace(probe, pid=901, processes=(901,), invocation='9'*32)
        with self.assertRaises(Hold):
            m.bind_owner_repair(**self.scope, terminal_sha256=digest(terminal),
                                verify_exclusion=lambda: True, cold_probe=lambda *_: False)

        cold_probe = Mock(return_value=True)
        reader = m.bind_owner_repair(**self.scope, terminal_sha256=digest(terminal),
                                     verify_exclusion=lambda: True, cold_probe=cold_probe)
        self.assertTrue(reader.verify())
        self.enterContext(patch.object(m, '_read', side_effect=Hold('launcher changed')))
        with self.assertRaises(Hold):
            reader.verify()

    def test_lost_start_refuses_reentry(self):
        self.options['start'] = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            m.place_and_start(**self.options)
        with self.assertRaises(Hold):
            m.place_and_start(**self.options)
        self.options['start'].assert_called_once_with('probe.service')
        self.assertFalse((self.folder/'terminal.json').exists())

    def test_unverified_scope_or_drift_before_placement(self):
        with self.assertRaises(Hold):
            m.place_and_start(**dict(self.options,check_exclusion=lambda:False))
        (self.operation/'held-resume.json').touch()
        with self.assertRaises(Hold):
            m.place_and_start(**self.options)
        self.write.assert_not_called()

    def partial(self):
        def failure(unit):
            if unit!='installer.service':
                return self.start(unit)
            self.live[unit]=replace(self.live[unit],invocation='f'*32)
            raise RuntimeError('cold refusal')
        with self.assertRaises(RuntimeError):
            m.place_and_start(**dict(self.options,start=failure))
        self.enterContext(patch.object(m,'installer_correction',return_value=b'corrected'))
        _,_,receipts,_,_,rows=m._correction_context(**self.scope)
        failed=dict(unit='installer.service',pid=200,invocation='f'*32,status=1,
                    reason='foo_admission_control_process',action_sha256=receipts['start-installer'])
        correction=dict(schema='uif.foo-installer-correction/1',approval_sha256=self.scope['approval_sha256'],
            receipts=receipts,launcher=rows['installer'],failure=failed,authorization='test')
        return dict(**self.scope,correction=correction,correction_sha256=digest(correction),
            read_failure=lambda:failed,check_exclusion=lambda:True,read_unit=self.live.__getitem__,
            start=self.start,qualify=lambda row:True)

    def test_correction_joins_originals_and_rechecks_live_identity(self):
        options=self.partial()
        terminal=m.finish_installer(**options)
        self.assertEqual(self.calls,[role+'.service' for role in m.ORDER])
        self.assertEqual(self.write.call_count,6)
        self.assertFalse((self.folder/'started-installer.json').exists())
        reader=m.bind_owner_repair(**self.scope,terminal_sha256=digest(terminal),verify_exclusion=lambda:True)
        self.assertTrue(reader.verify())
        before={'/opt/'+r:dict(sha256='b'*64,custody={}) for r in m.ORDER}
        self.assertEqual(reader.project(before)['/opt/installer']['sha256'],m.sha256(b'corrected').hexdigest())
        with self.assertRaises(Hold):
            m.finish_installer(**options)
        unit='probe.service'
        saved=self.live[unit]
        self.live[unit]=replace(saved,invocation='e'*32)
        with self.assertRaises(Hold):
            reader.verify()
        self.live[unit]=saved
        (self.folder/'start-installer.json').write_text('{}')
        with self.assertRaises(Hold):
            reader.verify()

    def test_correction_requires_proved_failure_and_refuses_uncertain_start(self):
        options=self.partial()
        with self.assertRaises(Hold):
            m.finish_installer(**dict(options,read_failure=lambda:None))
        self.assertEqual(self.write.call_count,5)
        start=Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            m.finish_installer(**dict(options,start=start))
        with self.assertRaises(Hold):
            m.finish_installer(**dict(options,start=start))
        start.assert_called_once_with('installer.service')
        self.assertFalse((self.folder/'terminal.json').exists())

    def test_installer_gate_preserves_actual_site_constructor(self):
        marker=b'    site = bind_foo_install_site(config=config, profile_path=args.profile,\n        profile_sha256=args.profile_sha256, check_only=args.check)\n'
        corrected=m.installer_correction(b'def main():\n'+marker)
        self.assertTrue(corrected.endswith(marker))
        self.assertIn(b'peer()',corrected)
        for invalid in (b'', corrected, marker+marker):
            with self.assertRaises(Hold):
                m.installer_correction(invalid)
