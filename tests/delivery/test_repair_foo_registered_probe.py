import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch, Mock

from tools.delivery import repair_foo_registered_probe as m
from uif.handoff_store import Hold,digest
from uif.stokowski_foo_isolation_service_owner import read_service_group


class ProbeReaderRepair(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.payloads={name:b'corrected' for name in m.MODULES}
        files={}
        for name in m.MODULES:
            target=root/name
            target.write_bytes(b'prior')
            files[name]=dict(target=str(target),custody={},before=sha256(b'prior').hexdigest(),
                            after=sha256(b'corrected').hexdigest())
        self.files=files
        units={k:k+'.service' for k in ('accounting','feed','probe','native')}
        live={k:[i,str(i)*32] for i,k in enumerate(units,1)}
        self.c=NS(live=live,phase='native',qualified=False,passed=True,consumed=True,correction=None,
            parked={},folder=root/'cold',directory=root/'operation',terminal_sha256='a'*64,
            pins={'registered':'b'*64},_guard=lambda:True,group=NS(units=units),probe_started=Event())
        approval=dict(operation='operation',schema='uif.foo-probe-correction/1',authorization='test',
            registered='b'*64,repair='a'*64,images=files,order=list(m.PAIR),previous=dict(live))
        self.params=self.c,root/'correction',approval,digest(approval),files
        self.repair=m.ProbeCorrection(*self.params)
        self.calls=[]
        def read(path,pin,_):
            value=Path(path).read_bytes()
            m.require(sha256(value).hexdigest()==pin,'test_changed')
            return value
        def record(path):
            return json.loads(path.read_bytes())
        for mod in (m, __import__('tools.delivery.repair_foo_partial_start',fromlist=[''])):
            self.enterContext(patch.object(mod,'protected_record',side_effect=record))
        self.enterContext(patch.object(m,'_read',side_effect=read))
        self.enterContext(patch.object(m,'_write',side_effect=lambda p,b,c:p.write_bytes(b)))
        def manager(u):
            k=u.split('.')[0]
            pid,inv=live[k]
            up=('start',u) in self.calls
            return NS(unit=u,pid=pid+20 if up else 0,invocation=inv if not up else 'd'*31+str(pid),
                      processes=(pid+20,) if up else (),active='active' if up else 'inactive',
                      sub='running' if up else 'dead',job='')
        self.args=dict(payloads=self.payloads,ready=lambda:True,check_scope=lambda:True,
            qualify=lambda _:True,wait_ready=lambda k,v:True,read=manager,
            start=lambda u:self.calls.append(('start',u)),stop=lambda u:self.calls.append(('stop',u)))

    def test_minimal_group_and_replay_refusal(self):
        self.repair.run(**self.args)
        self.assertEqual(self.calls,[('stop','feed.service'),('start','feed.service'),('start','probe.service')])
        self.assertEqual(self.c.parked,{})
        self.assertEqual(self.c.live['native'],[4,'4'*32])
        self.assertEqual(self.c.live['accounting'],[1,'1'*32])
        self.assertEqual(self.c.terminal_sha256,self.repair.receipts['terminal'])
        expected={v['target']:dict(sha256=v['before'],custody={}) for v in self.files.values()}
        result=self.repair.project(expected)
        self.assertEqual({r['sha256'] for r in result.values()},{sha256(b'corrected').hexdigest()})
        with self.assertRaises(Hold): self.repair.run(**self.args)
        with self.assertRaises(Hold): m.ProbeCorrection(*self.params)
        (self.repair.folder/'stop.json').write_bytes(b'{}')
        with self.assertRaises(Hold): self.repair.verify()

    def test_refuse_preimage_or_scope_change_before_stop(self):
        self.args['check_scope']=lambda:False
        with self.assertRaises(Hold): self.repair.run(**self.args)
        self.args['check_scope']=lambda:True
        Path(next(iter(self.files.values()))['target']).write_bytes(b'drift')
        with self.assertRaises(Hold): self.repair.run(**self.args)
        self.assertEqual(self.calls,[])

    def test_indeterminate_start_never_reissued(self):
        start=Mock(side_effect=TimeoutError)
        self.args['start']=start
        with self.assertRaises(TimeoutError): self.repair.run(**self.args)
        self.assertTrue((self.repair.folder/'start-feed.json').exists())
        self.assertFalse((self.repair.folder/'started-feed.json').exists())
        with self.assertRaises(Hold): self.repair.run(**self.args)
        start.assert_called_once_with('feed.service')

    def test_batch_requires_complete_identity_observation(self):
        units=('one.service','two.service')
        row='Id={}\nInvocationID='+'7'*32+'\nActiveState=active\nSubState=running\nControlGroup=\nJob=\nPartOf=\nMainPID=15'
        with patch('subprocess.check_output') as show:
            show.return_value='\n\n'.join(row.format(k) for k in units)
            self.assertEqual(tuple(read_service_group(units)),units)
            show.assert_called_once()
            for invalid in (row.format(units[0]),row.format(units[1])+'\n\n'+row.format(units[1])):
                show.return_value=invalid
                with self.assertRaises(Hold): read_service_group(units)
