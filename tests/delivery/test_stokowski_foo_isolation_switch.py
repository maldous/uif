"""Exercise the operation boundary with real file originals and no manager effects."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, wire
from uif import stokowski_foo_isolation_listener as listener
from uif import stokowski_foo_isolation_switch as switch


class TransferTests(TestCase):
    def setUp(self):
        self.events = []
        self.lifetime = self.enterContext(ExitStack())
        self.ready = {}
        self.group = SimpleNamespace(stop=self.call('stop', {'stopped':True}),
            start=self.call('restart', {'started':True}), reconcile_start=self.call('read services', {'started':True}))
        self.files = SimpleNamespace(apply_files=self.call('files', True))

    def call(self, label, result):
        def action(*args):
            self.events.append(label)
            return result
        return action

    @contextmanager
    def observer(self, cold):
        self.events.append('listen')
        self.cold = cold
        try:
            yield lambda: True
        finally:
            self.events.append('closed')

    def start(self, direction, pin):
        self.events.append('native')
        self.assertEqual(self.ready[direction][0], pin)
        self.assertTrue(self.ready[direction][1]())
        self.cold(object())

    def apply(self, direction='forward', **kwargs):
        prior = self.ready['forward'][2] if direction == 'rollback' else None
        switch._transfer(direction=direction, pin='1'*64, group=self.group, files=self.files,
            lifetime=self.lifetime, listener=self.observer, ready=self.ready,
            start=kwargs.get('start',self.start), startup_server=self.call('answered', None),
            previous=prior, wait_seconds=0)

    def test_observer_survives_until_authenticated_inverse_stop(self):
        self.apply()
        forward = ['stop','files','listen','restart','read services','native','answered']
        self.assertEqual(self.events,forward)
        self.apply('rollback')
        self.assertEqual(self.events,forward+['stop','closed']+forward[1:])
        self.lifetime.close()
        self.assertEqual(self.events[-1],'closed')

    def test_manager_success_is_insufficient_and_not_retried(self):
        with self.assertRaisesRegex(Hold,'cold_unconfirmed'):
            self.apply(start=self.call('native', True))
        self.assertEqual(self.events.count('native'),1)
        self.assertNotIn('closed',self.events)

    def test_failure_at_each_stage_never_advances(self):
        for name,attr,last in [(self.group,'stop','stop'),(self.files,'apply_files','files'),
                               (self.group,'start','restart'),(self.group,'reconcile_start','read services')]:
            self.events.clear()
            def lost(*args):
                self.events.append(last)
                raise TimeoutError()
            with patch.object(name,attr,lost), self.assertRaises(TimeoutError):
                self.apply()
            self.assertEqual(self.events[-1],last)
            self.assertEqual(self.events.count(last),1)
            self.assertNotIn('native',self.events)

    def test_no_unit_can_replace_an_anchor_or_observer(self):
        services = dict(custody=dict(unit='custody.service',socket_units=['custody.socket']))
        units = {role:dict(unit=role+'.service',socket_units=[])
                 for role in ('native','authority','standby','custody')}
        units['custody']['socket_units'] = [dict(unit='custody.socket')]
        plan = dict(directions=dict(predecessor=dict(units=units)))
        switch._units(plan,services,{},'observer.service')
        for change in (dict(unit='authority.service'),dict(socket_units=[])):
            with patch.dict(services['custody'],change), self.assertRaises(Hold):
                switch._units(plan,services,{},'observer.service')
        with self.assertRaises(Hold):
            switch._units(plan,services,{},'custody.service')

    def test_native_cgroup_residue_blocks_placement(self):
        state = SimpleNamespace(active_state='inactive',sub_state='dead',main_pid=0,
            control_pid=0,processes=(21,),invocation='',job='')
        with patch.object(switch,'_read_native_unit', return_value=state), self.assertRaises(Hold):
            switch._stopped(dict(native_unit='native.service',control_group='/x'), 'a'*32)

    def test_handoff_is_readable_without_allowing_replacement(self):
        target = Path(self.enterContext(TemporaryDirectory()))/'handoff.json'
        record = {'schema':'test-original'}
        real = os.fstat
        def rooted(fd):
            return SimpleNamespace(**{key:getattr(real(fd),key) for key in ('st_mode','st_dev','st_ino')},
                                   st_uid=0)
        with patch.object(listener.os,'getresuid',return_value=(0,)*3), \
                patch.object(listener.os,'fstat',rooted), \
                patch.object(listener,'protected_record',side_effect=lambda path:json.loads(path.read_bytes())):
            with self.assertRaises(Hold):
                listener._publish(target, record, lambda:False)
            self.assertFalse(target.exists())
            listener._publish(target,record,lambda:True)
            self.assertEqual(target.stat().st_mode & 0o777,0o444)
            with self.assertRaises(FileExistsError):
                listener._publish(target,{},lambda:True)
            self.assertEqual(target.read_bytes(),wire(record))
