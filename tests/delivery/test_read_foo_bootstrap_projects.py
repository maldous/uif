"""Read-only Foo bootstrap project inventory tests."""
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import importlib.util

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('bootstrap_projects', ROOT/'tools/delivery/read_foo_bootstrap_projects.py')
M = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(M)


class BootstrapProjectsTests(TestCase):
    def setUp(self):
        self.projects = ('ANQR','CIX','CQ','Cloud','OffMenu','UIF')
        self.intent = HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,'4'*64,'5'*64,'6'*64)
        selected = dict(unit='native.service', release_sha256='3'*64)
        row = dict(schema='uif.foo-isolated-readers/3',installation_sha256='1'*64,operation_sha256='4'*64,
            isolated_direction='forward',release_sha256='3'*64,selection_sha256=digest(selected),
            accounting_path='/account',accounting_sha256='7'*64,continuation_sha256='8'*64,
            deployment_sha256='9'*64,native_uid=1000,probe_unit='probe.service',destination={})
        self.binding = SimpleNamespace(row=row,pin=digest(row),units=('native.service',),
            endpoints=(Path('/run/native.sock'),Path('/run/probe.sock')))
        self.enrollment = dict(schema='uif.foo-isolated-successor-control/1',installation_sha256='1'*64,
            operation_sha256='4'*64,binding_sha256=digest(row),intent_sha256=digest(asdict(self.intent)),
            projects=list(self.projects),user_stop_path='/stop',user_stop_generation=1,journal_directory='/journals',
            socket='/run/observe/stop.sock',peer_gid=1000)
        self.pin = digest(self.enrollment); self.path = Path('/etc/successor.json')
        self.identity = ControlProcessIdentity(42,'b'*32)
        self.manager = M.NativeManagerState('active',self.identity)
        self.state = {'projects':[{'name':name,'paused':True} for name in self.projects]}
        self.enterContext(patch.object(M,'protected_record',return_value=self.enrollment))

    def bind(self, **more):
        values=dict(enrollment_path=self.path,enrollment_sha256=self.pin,binding=self.binding,intent=self.intent,
            projects=self.projects,native_unit='native.service',read_manager=lambda unit:self.manager,
            sample=lambda identity:self.state,clock=lambda:100)
        return M.bind_foo_bootstrap_projects(**(values|more))

    def test_active_loopback_sample_is_pid_bound_and_fresh(self):
        inventory, paused = self.bind()
        self.assertEqual(paused(),self.projects)
        result=inventory()
        self.assertEqual((result.projects,result.paused_projects,result.observed_at),(self.projects,self.projects,100))

    def test_refuses_partial_or_stale_active_sample(self):
        inventory,_=self.bind(); self.state['projects'][0]['paused']=False
        with self.assertRaisesRegex(Hold,'not_paused'): inventory()
        self.state['projects'][0]['paused']=True
        calls=0
        def manager(unit):
            nonlocal calls; calls+=1
            return self.manager if calls == 1 else M.NativeManagerState('active',ControlProcessIdentity(43,'c'*32))
        with self.assertRaisesRegex(Hold,'changed'):
            self.bind(read_manager=manager)[0]()
        self.state['projects'].pop()
        with self.assertRaisesRegex(Hold,'sample'):
            inventory()

    def test_startup_or_missing_listener_never_uses_old_sample(self):
        self.manager=M.NativeManagerState('activating',None)
        with self.assertRaisesRegex(Hold,'startup'): self.bind()[0]()
        self.manager=M.NativeManagerState('active',self.identity)
        with self.assertRaisesRegex(Hold,'listener'):
            self.bind(sample=lambda identity: (_ for _ in ()).throw(Hold('foo_bootstrap_native_listener')))[0]()

    def test_stopped_native_requires_receipt_and_persistent_exclusion(self):
        self.manager=M.NativeManagerState('inactive',None)
        receipt=dict(operation_sha256='4'*64,direction='forward',entry_sha256='a'*64,stopped=True,
                     custody_sha256='5'*64,predecessor_invocation='a'*32)
        inventory,_=self.bind(read_stop_receipt=lambda:receipt,verify_persistent_exclusion=lambda intent,pin:True)
        self.assertEqual(inventory().paused_projects,self.projects)
        with self.assertRaisesRegex(Hold,'stopped'):
            self.bind(read_stop_receipt=lambda:receipt,verify_persistent_exclusion=lambda intent,pin:False)[0]()
        with self.assertRaisesRegex(Hold,'startup'):
            self.bind()[0]()

    def test_stop_must_cover_held_custody_and_exact_native_generation(self):
        self.manager=M.NativeManagerState('inactive',None)
        receipt=dict(operation_sha256='4'*64,direction='rollback',entry_sha256='a'*64,stopped=True,
                     custody_sha256='5'*64,predecessor_invocation='c'*32)
        inventory,_=self.bind(read_stop_receipt=lambda:dict(receipt),
            verify_persistent_exclusion=lambda intent,pin:intent == self.intent and pin == 'a'*64,
            read_forward_invocation=lambda:'c'*32)
        self.assertEqual(inventory().projects,self.projects)
        for key,value in [('custody_sha256','0'*64),('entry_sha256','2'*64),
                          ('predecessor_invocation','a'*32),('predecessor_invocation','b'*32)]:
            with self.subTest(key=key),patch.dict(receipt,{key:value}),self.assertRaisesRegex(Hold,'stopped'):
                inventory()
