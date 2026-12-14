from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch
from tempfile import TemporaryDirectory
from tools.delivery import recover_foo_cold as m
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class ColdRecoveryTests(TestCase):
    def setUp(self):
        base=Path(self.enterContext(TemporaryDirectory()))
        self.folder=base/'cold'
        self.op=base/'releases'/'operation'
        self.op.mkdir(parents=True)
        self.old=ControlProcessIdentity(45,'a'*32)
        self.new=ControlProcessIdentity(78,'b'*32)
        self.owner=self.old
        originals={}
        for k in m.TEN:
            record=dict(process=m.asdict(self.old),receipt=dict(invocation=self.old.invocation),
                        argv_sha256='a'*64,launcher_sha256='b'*64)
            (self.op/(k+'.json')).write_bytes(wire(record))
            originals[k]=digest(record)
        approval=dict(operation=self.op.name,originals=originals,schema='uif.foo-cold-recovery/1',
            native_unit='native',authorization='test',linked_roles=list(m.ORDER))
        self.enterContext(patch.object(m,'protected_record',side_effect=lambda p:__import__('json').loads(p.read_bytes())))
        self.enterContext(patch('tools.delivery.repair_foo_partial_start.protected_record',m.protected_record))
        self.enterContext(patch.object(m,'bind_control_systemd_identity',return_value=lambda:self.owner))
        self.enterContext(patch.object(m,'bind_cold_group',return_value=NS(verify=lambda *_:True,
            units={k:k for k in m.ORDER},previous={k:[45,'a'*32] for k in m.ORDER})))
        self.enterContext(patch.object(m,'_binding',return_value=(None,lambda:None)))
        self.enterContext(patch.object(m,'bind_foo_isolated_startup_reads',return_value=(Mock(),Mock())))
        self.enterContext(patch.object(m,'bind_foo_live_destination_observer',
            return_value=lambda d:(self.owner,'a'*64,'b'*64)))
        self.enterContext(patch.object(m,'_read_unit',side_effect=lambda u:NS(
            pid=self.new.pid if u in self.calls else 0,job='',processes=(),active='active' if u in self.calls else 'inactive',invocation=self.new.invocation)))
        self.c=m.ColdRecovery(directory=self.op,folder=self.folder,approval=approval,
            pin=digest(approval),scope=lambda:True)
        self.c.verify=lambda:True
        self.c.prepare(lambda serve:lambda:True)
        self.calls=[]
        def start(role):
            self.calls.append(role)
            self.assertTrue((self.folder/('start-'+role+'.json')).exists())
            if role=='native':
                self.owner=self.new
                self.c._cold(None)
        self.args=dict(intent=Mock(),manifest=Mock(),projects=Mock(),owners=Mock(checkpoint_sha256='f'*64),
            verify_owner=lambda:True,exclusion=lambda:True,check_claims=lambda:True,
            barrier=lambda:True,check_old=lambda:True,wait_ready=lambda *_:True,
            check_restored=lambda:True,stop=lambda _: self.calls.append('stop'),start=start)

    def test_registration_and_non_replay(self):
        self.c.run(**self.args)
        self.assertEqual(self.calls,['stop',*m.ORDER])
        self.assertEqual(self.c.descendant(self.c.old['receipt']),self.new.invocation)
        with self.assertRaises(Hold):
            self.c._cold(None)
        with self.assertRaises(Hold):
            self.c.run(**self.args)
        self.owner=self.old
        with self.assertRaises(Hold):
            self.c.descendant(self.c.old['receipt'])

    def test_lost_stop_reply_is_never_reissued(self):
        stop=Mock(side_effect=TimeoutError)
        self.args['stop']=stop
        with self.assertRaises(TimeoutError):
            self.c.run(**self.args)
        with self.assertRaises(Hold):
            self.c.run(**self.args)
        stop.assert_called_once()
        self.assertTrue((self.folder/'stop.json').exists())
        self.assertFalse((self.folder/'stopped.json').exists())

    def test_lost_start_or_failed_restore_cannot_qualify(self):
        self.args['check_restored']=lambda:False
        with self.assertRaises(Hold):
            self.c.run(**self.args)
        with self.assertRaises(Hold):
            self.c.descendant(self.c.old['receipt'])
        self.assertFalse((self.folder/'registered.json').exists())

    def test_refuse_before_entry_on_scope_or_claim_drift(self):
        self.args['check_claims']=lambda:False
        with self.assertRaises(Hold):
            self.c.run(**self.args)
        self.assertEqual(self.calls,[])
        self.assertFalse(self.folder.exists())

    def test_reconcile_confirmed_exit_once(self):
        stop=Mock(side_effect=TimeoutError)
        self.args['stop']=stop
        with self.assertRaises(TimeoutError):
            self.c.run(**self.args)
        options=dict(directory=self.op,folder=self.folder,approval=self.c.approval,pin=self.c.pin,
            scope=lambda:True,stopped_pin=self.c.pins['stop'],read_exit=lambda:{'verified':True})
        with self.assertRaises(Hold):
            m.ColdRecovery(**dict(options,stopped_pin='b'*64))
        self.c=m.ColdRecovery(**options)
        self.c.verify=lambda:True
        self.c.prepare(lambda serve:lambda:True)
        self.c.exit_reader=lambda:{'verified':False}
        with self.assertRaises(Hold):
            self.c.run(**self.args)
        self.assertFalse(self.calls)
        self.c.exit_reader=options['read_exit']
        self.c.run(**self.args)
        stop.assert_called_once()
        self.assertEqual(self.calls,list(m.ORDER))
        self.assertIn('registered',self.c.pins)
        with self.assertRaises(Hold):
            m.ColdRecovery(**options)

    def test_transient_manager_wait_does_not_resend_stop(self):
        observe=m._read_unit.side_effect
        m._read_unit.side_effect=[Hold('foo_isolation_service_state')]+[observe(k) for k in m.ORDER]
        def wait(_):
            m._read_unit.side_effect=observe
        with patch.object(m,'sleep',side_effect=wait):
            self.c.run(**self.args)
        self.assertEqual(self.calls,['stop',*m.ORDER])

    def test_rebound_observer_has_no_second_handshake(self):
        self.c.run(**self.args)
        # Simulate a fresh controller after re-reading the protected registration.
        del self.c.observe
        calls=[]
        self.c.attach=lambda serve: calls.append(serve) or (lambda:True)
        options={k:self.args[k] for k in ('owners','exclusion','check_claims','barrier','check_restored')}
        self.assertTrue(self.c.reattach(**options)())
        with self.assertRaises(Hold):
            calls[0](None)
        with self.assertRaises(Hold):
            self.c.reattach(**options)
        self.assertEqual(self.calls,['stop',*m.ORDER])

    def test_probe_correction_requires_a_completed_registration(self):
        for pin in (None,'a'*64):
            with self.assertRaisesRegex(Hold,'foo_cold_correction_scope'):
                m.ColdRecovery(directory=self.op,folder=self.folder,approval=self.c.approval,
                    pin=self.c.pin,scope=lambda:True,registered_pin=pin,probe_correction={})
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.calls)

    def test_probe_reconciliation_preserves_repair_and_projects_terminal(self):
        prior='a'*64
        terminal='b'*64
        self.c.approval=dict(self.c.approval,repair_sha256=prior)
        self.c.correction=NS(receipts={'terminal':terminal},verify=lambda:True,
                             project=lambda members:members+['probe'])
        repair=NS(terminal_sha256=prior,group_start_sha256=self.c.originals['service-group-start-forward'],
                  verify=lambda:True,project=lambda members:members+['original'])
        self.assertIs(self.c.bind(repair),self.c)
        self.assertEqual(self.c.terminal_sha256,terminal)
        self.assertEqual(self.c.project([]),['original','probe'])
        self.assertTrue(self.c.verify())
        self.assertEqual(repair.terminal_sha256,prior)

        self.c.accounting_correction=NS(receipts={'terminal':'c'*64},verify=lambda:True,
                                        project=lambda members:members+['accounting'])
        self.assertEqual(self.c.project([]),['original','probe','accounting'])
        self.c.live={k:[i,'d'*32] for i,k in enumerate(m.ORDER,100)}
        units={k:k+'.service' for k in m.ORDER}
        self.c.group.units=units
        states={u:NS(unit=u,invocation=inv,pid=pid,processes=(pid,),active='active',
                     sub='running',job='',part_of=(units['native'],),group='/system.slice/'+u)
                for k,u in units.items() for pid,inv in [self.c.live[k]]}
        with patch.object(m,'read_service_group',return_value=states):
            self.assertTrue(self.c.verify())
            states['feed.service'].invocation='e'*32
            with self.assertRaisesRegex(Hold,'foo_cold_linked_owner'):
                self.c.verify()
        with self.assertRaisesRegex(Hold,'foo_cold_qualification'):
            self.c.qualify(None)
