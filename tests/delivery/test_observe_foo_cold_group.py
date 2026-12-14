from dataclasses import asdict,replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tools.delivery import observe_foo_cold_group as m
from uif.handoff_store import digest,Hold
from uif.stokowski_foo_isolation_service_owner import ServiceState


class ColdGroup(TestCase):
    def setUp(self):
        self.state={}
        rows={}
        for i,k in enumerate((*m._ROLES,'native'),10):
            unit=k+'.service'
            self.state[unit]=v=ServiceState(unit,f'{i:032x}','active','running',i,
                '/system.slice/'+unit,(i,),'',('native.service',) if k in m.ORDER[:-1] else ())
            if k!='native':
                rows[k]=[dict(asdict(v),part_of=list(v.part_of),processes=[i])]
            if k in ('custody','publisher'):
                sock=k+'.socket'
                self.state[sock]=v=ServiceState(sock,f'{i+45:032x}','active','running',0,'',(),'',())
                rows[k].append(dict(asdict(v),part_of=[],processes=[]))
        self.group=dict(states=rows,receipt=dict(operation_sha256='a'*64,started=True))
        self.native=dict(process=dict(pid=i,invocation=f'{i:032x}'),
            receipt=dict(operation_sha256='a'*64,invocation=f'{i:032x}'))
        self.enterContext(patch.object(m,'protected_record',side_effect=lambda p:
            self.group if p.name.startswith('service') else self.native))
        self.reader=m.bind_cold_group(operation_directory=Path('/op'),
            group_terminal_sha256=digest(self.group),native_terminal_sha256=digest(self.native),
            native_unit='native.service',read_unit=self.state.__getitem__)

    def test_all_phases_and_unaffected_socket(self):
        self.assertTrue(self.reader.verify('initial',{}))
        old=self.state.copy()
        for k in m.ORDER:
            u=k+'.service'
            self.state[u]=replace(old[u],active='inactive',sub='dead',processes=(),pid=0,group='')
        self.assertTrue(self.reader.verify('stopped',{}))
        feed=self.state['feed.service']
        self.state['feed.service']=replace(feed,active='failed',sub='failed')
        self.assertTrue(self.reader.verify('stopped',{}))
        self.state['feed.service']=replace(self.state['feed.service'],invocation='d'*32)
        with self.assertRaises(Hold):
            self.reader.verify('stopped',{})
        self.state['feed.service']=feed
        live={}
        for i,k in enumerate(m.ORDER,100):
            u=k+'.service'
            live[k]=[i,f'{i:032x}']
            self.state[u]=replace(old[u],pid=i,processes=(i,),invocation=live[k][1])
            self.assertTrue(self.reader.verify(k,live))
        observed=self.state.copy()
        parked={k:live[k] for k in ('probe','feed')}
        for k in parked:
            u=k+'.service'
            self.state[u]=replace(observed[u],active='inactive',sub='dead',pid=0,processes=(),group='')
        self.assertTrue(self.reader.verify('native',live,parked))
        for wrong in ({'native':live['native']},{'probe':live['feed']},{}):
            with self.assertRaises(Hold):
                self.reader.verify('native',live,wrong)
        trio={k:live[k] for k in m.ORDER[:-1]}
        u='accounting.service'
        self.state[u]=replace(observed[u],active='inactive',sub='dead',pid=0,processes=(),group='')
        with self.assertRaises(Hold):
            self.reader.verify('native',live,trio)
        self.assertTrue(self.reader.verify('native',live,trio,accounting_repair=True))
        with self.assertRaises(Hold):
            self.reader.verify('native',live,live,accounting_repair=True)
        self.state.update(observed)
        with self.assertRaises(Hold):
            self.reader.verify('native',live,parked)
        self.state['custody.socket']=replace(old['custody.socket'],sub='listening')
        with self.assertRaises(Hold):
            self.reader.verify('native',live)

    def test_scope_and_child_refusal(self):
        with self.assertRaises(Hold):
            self.reader.verify('stopped',{})
        with self.assertRaises(Hold):
            self.reader.verify('native',{})
        old=self.state['accounting.service']
        self.state[old.unit]=replace(old,processes=(old.pid,333))
        with patch.object(m,'sleep'),self.assertRaises(Hold):
            self.reader.verify('initial',{})
        with patch.object(m,'sleep',side_effect=lambda _:self.state.update({old.unit:old})):
            self.assertTrue(self.reader.verify('initial',{}))
        self.native['process']['pid']=40
        with self.assertRaises(Hold):
            self.reader.verify('initial',{})
