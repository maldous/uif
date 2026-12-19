"""Offline Stock Author census using real peer and binary verifier functions."""
import asyncio
from dataclasses import asdict, FrozenInstanceError
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import socket
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity

_SPEC = importlib.util.spec_from_file_location('bootstrap_author_reader',
    Path(__file__).resolve().parents[2] / 'tools/delivery/read_foo_bootstrap_author.py')
M = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = M
_SPEC.loader.exec_module(M)


def frames(result=None):
    return [wire(dict(id=1, result={'capabilities':{}})).decode(),
            wire(dict(id=2, result={'data':[], 'nextCursor':None} if result is None else result)).decode()]


class PeerSocket:
    family = socket.AF_UNIX
    def __init__(self, pid, uid=1000, gid=1234):
        self.credentials = (pid, uid, gid)

    def getsockopt(self, level, option, size):
        assert (level, option, size) == (socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII'))
        return struct.pack('iII', *self.credentials)


class Connection:
    def __init__(self, records, peer):
        self.records = list(records)
        self.sent = []
        self.closed = False
        self.transport = SimpleNamespace(get_extra_info=lambda key: peer if key == 'socket' else None)
        self.response = SimpleNamespace(status_code=101)
        self.subprotocol = None
        self.on_receive = lambda: None

    async def __aenter__(self): return self
    async def __aexit__(self, *_): self.closed = True
    async def send(self, raw): self.sent.append(decode(raw.encode()))
    async def recv(self):
        self.on_receive()
        if not self.records:
            await asyncio.Future()
        return self.records.pop(0)


class StockAuthorCensusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.identity = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.process = self.identity
        # Exercise the real _binary_matches on our own test interpreter only.
        self.binary_pin = sha256(Path('/proc/self/exe').read_bytes()).hexdigest()
        self.profile = dict(schema='uif.foo-configured-normal-launcher/1', stock=dict(
            uid=1000, gid=1234, socket='/enrolled/link/app.sock',
            binary=str(Path('/proc/self/exe').resolve()), build_sha256=self.binary_pin))
        self.connections = []
        self.next_frames = [frames(), frames()]
        self.peer = PeerSocket(self.identity.pid)
        self.scope = Mock(return_value=True)
        self.manager = Mock(side_effect=lambda: self.process)
        self.enterContext(patch.object(M, 'protected_record', side_effect=lambda _: self.profile))
        self.enterContext(patch.object(M, 'bind_control_systemd_identity', return_value=self.manager))
        self.enterContext(patch.object(M.os, 'getresuid', return_value=(1000,)*3))
        self.enterContext(patch.object(M.os, 'uname', return_value=SimpleNamespace(nodename='enrolled-host')))
        self.connector = self.enterContext(patch.object(M, '_connect', side_effect=self.connect))
        self.enterContext(patch.object(M, 'time', return_value=123))

    def connect(self, path):
        self.assertEqual(path, self.profile['stock']['socket'])
        connection = Connection(self.next_frames.pop(0), self.peer)
        self.connections.append(connection)
        return connection

    def bind(self, **more):
        return M.bind_foo_bootstrap_author(**(dict(service_config_path='/protected/config.json',
            service_config_sha256=digest(self.profile), installation_sha256='1'*64,
            operation_sha256='2'*64, author_unit='enrolled-author.service', author_identity=self.identity,
            expected_host='enrolled-host', reader_uid=1000, verify_scope=self.scope) | more))

    async def test_two_fresh_empty_censuses_bound_to_real_peer_and_executable(self):
        observed = await self.bind()()
        self.assertIs(type(observed), M.FooBootstrapAuthorObservation)
        self.assertEqual((observed.operation_sha256, observed.author_identity, observed.loaded_threads,
                          observed.samples, observed.observed_at), ('2'*64,self.identity,(),2,123))
        self.assertEqual(len(self.connections), 2)
        self.assertTrue(all(connection.closed for connection in self.connections))
        for connection in self.connections:
            self.assertEqual([row['method'] for row in connection.sent],
                             ['initialize','initialized','thread/loaded/list'])
            self.assertEqual(connection.sent[-1]['params'], {})
        self.assertNotIn('active_writes', asdict(observed))
        self.assertNotIn('account', repr(asdict(observed)))
        with self.assertRaises(FrozenInstanceError): observed.samples = 3

    async def test_nonempty_duplicate_invalid_and_paginated_lists_refuse(self):
        for reply in ({'data':['thread']}, {'data':['thread','thread']}, {'data':[False]},
                      {'data':[], 'nextCursor':'next'}, {'data':[], 'nextCursor':''},
                      {'data':{}, 'nextCursor':None}, {'data':[], 'extra':False}, {}):
            with self.subTest(reply=reply):
                self.next_frames = [frames(reply)]
                with self.assertRaises(Hold): await self.bind()()

    async def test_second_sample_nonempty_refuses_without_another_request(self):
        self.next_frames = [frames(), frames({'data':['late-thread']})]
        with self.assertRaisesRegex(Hold,'loaded'): await self.bind()()
        self.assertEqual(self.connector.call_count,2)
        self.assertEqual(sum(len(c.sent) for c in self.connections),6)

    async def test_rpc_errors_duplicate_reply_ids_and_requests_refuse(self):
        for malformed in (dict(id=1,error={'message':'private text'}), dict(id=True,result={}),
                          dict(id=4,result={}), dict(id=1,method='exec',params={}),
                          dict(id=1,result=[],extra=True)):
            with self.subTest(malformed=malformed):
                self.next_frames = [[wire(malformed).decode()]]
                with self.assertRaises(Hold) as caught: await self.bind()()
                self.assertNotIn('private text',str(caught.exception))
        self.next_frames = [[frames()[0],frames()[0]]]
        with self.assertRaisesRegex(Hold,'reply'): await self.bind()()

    async def test_status_notifications_never_mask_activity_or_a_malformed_reply(self):
        self.next_frames[0][1:1] = [wire(dict(method=method,params={},emittedAtMs=123)).decode()
            for method in ('configWarning','remoteControl/status/changed')]
        self.assertEqual((await self.bind()()).loaded_threads,())
        for method,stamp in (('turn/started',123),('configWarning',True)):
            self.next_frames = [frames()]
            self.next_frames[0].insert(1,wire(dict(method=method,params={},emittedAtMs=stamp)).decode())
            with self.assertRaisesRegex(Hold,'notification'):
                await self.bind()()

    async def test_only_passive_workspace_routing_ready_is_allowed(self):
        def frames_with_update(reason):
            rows = frames()
            rows.insert(1,wire(dict(method='account/updated',emittedAtMs=123,
                               params=dict(reason=reason,authMode='chatgpt'))).decode())
            return rows
        self.next_frames = [frames_with_update('workspaceRoutingReady'),frames()]
        self.assertEqual((await self.bind()()).samples,2)
        self.next_frames = [frames_with_update('unknown')]
        with self.assertRaisesRegex(Hold,'routing'):
            await self.bind()()

    async def test_duplicate_json_key_and_missing_reply_refuse(self):
        self.next_frames = [['{"id":1,"id":1,"result":{}}']]
        with self.assertRaisesRegex(Hold,'duplicate_json_key'): await self.bind()()
        self.next_frames = [[wire(dict(method='configWarning',params={})).decode()]*16]
        with self.assertRaisesRegex(Hold,'missing'): await self.bind()()

    async def test_scope_process_binary_and_reader_failure_prevent_connection(self):
        self.scope.return_value=False
        with self.assertRaisesRegex(Hold,'scope'): await self.bind()()
        self.scope.return_value=True
        self.process=ControlProcessIdentity(self.identity.pid,'b'*32)
        with self.assertRaisesRegex(Hold,'process'): await self.bind()()
        self.process=self.identity
        self.profile['stock']['build_sha256']='f'*64
        with self.assertRaisesRegex(Hold,'binary'): await self.bind()()
        self.profile['stock']['build_sha256']=self.binary_pin
        with patch.object(M.os,'getresuid',return_value=(0,0,0)):
            with self.assertRaisesRegex(Hold,'reader'): await self.bind()()
        self.connector.assert_not_called()

    async def test_exact_root_reader_mode_has_no_current_gid_assumption(self):
        with patch.object(M.os,'getresuid',return_value=(0,0,0)):
            observed=await self.bind(reader_uid=0)()
        self.assertEqual(observed.peer_gid,1234)

    async def test_wrong_peer_pid_uid_gid_and_websocket_metadata_refuse_before_rpc(self):
        for creds in ((self.identity.pid+1,1000,1234),(self.identity.pid,1001,1234),
                      (self.identity.pid,1000,2345)):
            with self.subTest(creds=creds):
                self.next_frames=[frames()]
                self.peer.credentials=creds
                with self.assertRaises(Hold): await self.bind()()
                self.assertEqual(self.connections[-1].sent,[])
        self.peer.credentials=(self.identity.pid,1000,1234)
        def wrong_metadata(path):
            result=self.connect(path)
            result.response.status_code=200
            return result
        self.connector.side_effect=wrong_metadata
        self.next_frames=[frames()]
        with self.assertRaisesRegex(Hold,'websocket'): await self.bind()()
        self.assertEqual(self.connections[-1].sent,[])

    async def test_incarnation_and_scope_drift_after_reply_refuse(self):
        def drift(path):
            result=self.connect(path)
            result.on_receive=lambda:setattr(self,'process',ControlProcessIdentity(self.identity.pid,'c'*32))
            return result
        self.connector.side_effect=drift
        with self.assertRaisesRegex(Hold,'process'): await self.bind()()
        self.assertEqual(self.connector.call_count,1)

    async def test_timeout_returns_no_observation_or_retry(self):
        self.next_frames=[[]]
        with self.assertRaisesRegex(Hold,'unreadable'): await self.bind(timeout_seconds=0.01)()
        self.assertEqual(self.connector.call_count,1)
        self.assertTrue(self.connections[0].closed)

    async def test_method_allowlist_has_no_control_or_provider_entry(self):
        connection=Connection([],self.peer)
        rpc=M._ReadRPC(connection)
        for method in ('thread/start','thread/resume','turn/start','turn/interrupt','account/read'):
            with self.subTest(method=method):
                with self.assertRaisesRegex(Hold,'method'): await rpc.send(method,{},sequence=1)
        with self.assertRaisesRegex(Hold,'cursor'):
            await rpc.send('thread/loaded/list',{'cursor':'next'},sequence=1)
        self.assertEqual(connection.sent,[])

    async def test_service_pin_drift_and_wrong_operation_inputs_refuse(self):
        read=self.bind()
        self.profile['stock']['socket']='/different.sock'
        with self.assertRaisesRegex(Hold,'config'): await read()
        with self.assertRaises(Hold): self.bind(operation_sha256='bad')
        self.connector.assert_not_called()
