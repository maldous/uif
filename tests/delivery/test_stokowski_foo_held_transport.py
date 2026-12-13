"""Offline exercise of the two Unix reads with isolated role identities."""
from dataclasses import asdict, replace
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
from time import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif import stokowski_foo_held_transport as ports
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_held_startup import HeldStartupOwners
from uif.stokowski_foo_independent_health import BoundedReadTrace


class HeldTransportTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / 'binding'
        self.selection = root / 'selection'
        self.units = ('native.service', 'probe.service', 'installer.service')
        self.owners = [ports.ControlProcessIdentity(pid, c*32) for pid,c in zip((101,102,103), 'abc')]
        self.state = threading.local()
        self.state.role = 2
        self.locked = True
        self.documents = {self.selection: {'release':'current'}}
        self.row = dict(schema='uif.foo-held-readers/2', native_uid=1000, native_socket=str(root/'native'),
            writer_directory=str(root/'writers'), writer_device=1, writer_inode=2,
            probe_socket=str(root/'probe'), probe_unit=self.units[1], installer_unit=self.units[2],
            accounting_path=str(root/'accounting'), destination=dict(repository='maldous/uif',
            unit=self.units[0], selection_path=str(self.selection), entry_path=str(root/'entry'),
            receipt_root=str(root/'receipts')), **{k:c*64 for k,c in zip(ports._PINS,'1234567')})
        self.row['selection_sha256'] = digest(self.documents[self.selection])
        self.documents[self.path] = self.row
        fake_os = SimpleNamespace(getpid=lambda:self.owners[self.state.role].pid,
            getresuid=lambda: ((1000,0,0)[self.state.role],)*3)
        self.enterContext(patch.object(ports,'os',fake_os))
        self.enterContext(patch.object(ports,'protected_record',side_effect=self.documents.__getitem__))
        self.enterContext(patch.object(ports,'_bind_identity_batch',
            return_value=lambda:tuple(self.owners)))
        self.peer = self.enterContext(patch.object(ports,'_peer',side_effect=lambda conn,uid,observe:observe()))
        self.binding = ports.HeldReadBinding(path=self.path,sha256=digest(self.row),
                                            verify_exclusion=lambda:self.locked)
        self.port = ports.HeldNativePort(self.binding,read_custody=Mock())
        self.failed = ports.HeldNativeFailedCheckpoint(dict(issue_id='4d77dd5b-3953-471f-aecc-a0ba78deeef1',
            issue_identifier='UIF-1', attempt=None, state_name='investigate', status='failed', session_id=None,
            error='unresolved', **{k+'_sha256':c*64 for k,c in zip(
            ('claim','fence','journal','replay_fence','owner','workspace','original'),'1234567')}))
        self.retries = (dict(issue_id='5d77dd5b-3953-471f-aecc-a0ba78deeef1', issue_identifier='UIF-2',
                          attempt=2, error='paused', session_id=None, status=None, state_name=None),)
        self.sample = ports.NativeHeldActivity('1'*64,'3'*64,'2'*64,int(time()),('Other','UIF'),0,0,self.owners[0],
            settlements_sha256='7'*64)
        self.port.bridge.read = Mock(return_value=(self.sample,self.failed,self.retries))
        self.trace = self.enterContext(patch.object(ports,'bind_foo_accounted_read_trace',return_value=self.measure))
        self.probe = ports.bind_held_probe_read(self.binding)
        self.reader = ports.bind_installer_held_read(self.binding)

    def measure(self, sample, continuation, deployment):
        selected, observed = sample()
        calculated = digest(dict(failed=ports._failed_row(self.failed), retrying=self.retries))
        self.assertEqual(observed,replace(self.sample,capture_sha256=calculated).observation_sha256)
        return BoundedReadTrace(observed,continuation,deployment,selected,0,False,'8'*64),'9'*64,'a'*64,0,0

    def test_split_owner_release_is_required_on_both_directions(self):
        for direction in ('forward', 'rollback'):
            self.row.update(schema='uif.foo-isolated-readers/2', isolated_direction=direction,
                            owner_release_binding_sha256='f'*64)
            def load():
                return ports.HeldReadBinding(path=self.path,sha256=digest(self.row),
                                             verify_exclusion=lambda:self.locked)
            self.assertEqual(load().row['owner_release_binding_sha256'], 'f'*64)
            self.row['owner_release_binding_sha256'] = self.row['release_sha256']
            with self.assertRaisesRegex(Hold, 'release_scope'):
                load()
            self.row.pop('owner_release_binding_sha256')
            with self.assertRaisesRegex(Hold, 'enrollment'):
                load()

    def test_isolated_paired_read_cannot_become_predecessor_capture(self):
        row = dict(self.failed.row, direction='forward', attempt={'unavailable':'attempt'},
                   error={'unavailable':'error'})
        value = dict(failed=row, retrying=list(self.retries))
        for direction in (None, 'rollback'):
            with self.assertRaises(Hold):
                ports._capture(value, direction)
        self.failed, _ = ports._capture(value, 'forward')
        self.row.update(schema='uif.foo-isolated-readers/1', isolated_direction='forward')
        self.binding = ports.HeldReadBinding(path=self.path, sha256=digest(self.row),
                                            verify_exclusion=lambda:self.locked)
        self.port = ports.HeldNativePort(self.binding,read_custody=Mock())
        self.port.bridge.read = Mock(return_value=(self.sample,self.failed,self.retries))
        self.probe = ports.bind_held_probe_read(self.binding)
        self.reader = ports.bind_installer_held_read(self.binding)
        self.exercise_read()

    def test_two_hops_bracket_exact_capture_no_retry(self):
        self.exercise_read()

    def exercise_read(self):
        servers = []
        errors = []
        def respond(index, server):
            try:
                self.state.role = index
                conn,_ = server.accept()
                with conn:
                    raw = ports._read_deadline(conn,3,limit=4096)
                    if index == 0:
                        self.assertTrue(self.port.ingress(conn,raw,decode(raw)))
                    else:
                        conn.sendall(self.probe(conn,raw))
            except Exception as error:
                errors.append(error)
        for index, endpoint in enumerate(self.binding.endpoints):
            server = self.enterContext(socket.socket(socket.AF_UNIX,socket.SOCK_STREAM))
            server.settimeout(4)
            server.bind(str(endpoint))
            server.listen(1)
            t = threading.Thread(target=respond,args=(index,server))
            servers.append(t)
            t.start()
        try:
            seen = self.reader()
        finally:
            for t in servers:
                t.join(5)
            if errors:
                raise errors[0]
        self.assertEqual((seen.failed, seen.retrying), (self.failed,self.retries))
        self.assertEqual(seen.activity.accounting_epoch,'9'*64)
        self.assertTrue(self.trace.call_args.kwargs['include_coverage'])
        self.port.bridge.read.assert_called_once_with()

    def test_no_caller_target_or_unverified_peer(self):
        b = self.binding
        self.state.role = 0
        conn = Mock(family=socket.AF_UNIX,type=socket.SOCK_STREAM)
        observe = Mock(return_value={})
        request = b._request(0,self.owners,'1'*64)
        for data in ([],dict(request,target='UIF-2'),dict(request,operation_sha256='f'*64)):
            with self.assertRaises(Hold):
                b.serve(0,conn,wire(data),observe)
        self.peer.side_effect = Hold('wrong_peer')
        with self.assertRaisesRegex(Hold,'wrong_peer'):
            b.serve(0,conn,wire(request),observe)
        observe.assert_not_called()
        self.assertFalse(self.port.ingress(conn,b'',{'schema':'other'}))

    def test_post_observation_exclusion_or_owner_drift_fails(self):
        b = self.binding
        self.state.role = 1
        request = wire(b._request(1,self.owners,'1'*64))
        conn = Mock(family=socket.AF_UNIX,type=socket.SOCK_STREAM)
        def change(_):
            self.owners[0] = ports.ControlProcessIdentity(107,'d'*32)
            return {}
        with self.assertRaisesRegex(Hold,'identity'):
            b.serve(1,conn,request,change)
        self.locked = False
        with self.assertRaisesRegex(Hold,'exclusion'):
            b.serve(1,conn,request,change)

    def test_installer_requires_matching_nonce_and_unmodified_retry(self):
        b = self.binding
        connection = Mock(family=socket.AF_UNIX,type=socket.SOCK_STREAM)
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        reply = wire(dict(schema=ports._PROBE,request_sha256='1'*64,result={}))
        with patch.object(ports.socket,'socket',return_value=connection), \
             patch.object(ports,'_read_deadline',return_value=reply):
            with self.assertRaisesRegex(Hold,'response'):
                self.reader()
            connection.connect.assert_called_once()
        with self.assertRaisesRegex(Hold,'retries'):
            ports._capture(dict(failed=self.failed.row,retrying=[dict(self.retries[0], error='unpaused')]))

    def test_all_directions_match_the_predecessor_checkpoint(self):
        checkpoint = self.path.parent/'checkpoint'
        record = dict(operation_sha256='2'*64, predecessor_invocation='a'*32, native_unit=self.units[0],
            native_uid=1000, installer_unit=self.units[2], failed_sha256=digest([self.failed.row]),
            retrying_sha256=digest(self.retries), settlements_sha256='7'*64)
        self.documents[checkpoint] = record
        startup = HeldStartupOwners(checkpoint,digest(record),Mock(),Mock())
        intent = HeldOverlayIntent('1'*64,'3'*64,'b'*64,'a'*32,'2'*64,'c'*64,'d'*64)
        bindings = [self.binding]
        for c in 'bd':
            path = self.path.parent/c
            doc = dict(self.row,release_sha256=c*64,selection_sha256=digest(dict(release=c)))
            self.documents[path] = doc
            bindings.append(ports.HeldReadBinding(path=path,sha256=digest(doc),verify_exclusion=lambda:True))
        with patch('uif.stokowski_foo_held_startup._binding',return_value=(record,None)):
            readers = []
            for b in bindings:
                result = ports.HeldReadback('1'*64,b.row['release_sha256'],'a'*32,int(time()),('UIF',),0,0,(),
                    'e'*64,'f'*64,0,0,settlements_sha256='7'*64)
                observed = dict(activity=decode(wire(asdict(result))),failed=self.failed.row,retrying=list(self.retries))
                b.read = Mock(return_value=(self.owners[0],observed))
                readers.append(observed)
            read = ports.bind_measured_held_activity(intent=intent,startup_owners=startup,bindings=tuple(bindings))
            for c,b in zip(('current','b','d'),bindings):
                self.documents[self.selection] = dict(release=c)
                self.assertEqual(read().release_sha256,b.row['release_sha256'])
                with patch.dict(b.read.return_value[1]['activity'], settlements_sha256='0'*64):
                    with self.assertRaisesRegex(Hold, 'original'):
                        read()
            readers[-1]['retrying'] = [dict(self.retries[0],attempt=3)]
            with self.assertRaisesRegex(Hold,'original'):
                read()
            self.documents[self.selection] = dict(release='unknown')
            with self.assertRaisesRegex(Hold,'selection'):
                read()
