import base64
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    import receiver
finally:
    sys.path.remove(str(ROOT))


class RetirementFenceTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / 'fence'
        self.path.write_bytes(b'fixture lock inode')
        self.fd = os.open(self.path, os.O_RDONLY | os.O_CLOEXEC)
        self.source_fd = os.open(self.path, os.O_RDONLY | os.O_CLOEXEC)
        self.addCleanup(os.close, self.source_fd)
        self.fence = receiver.RetirementFence(self.path, self.fd, os.fstat(self.fd), 'a' * 64)
        self.addCleanup(self.fence.abandon)

    def test_enrollment_absence_and_partial_enrollment(self):
        self.assertIsNone(receiver.RetirementFence.from_environment({}))
        for environment in ({'UIF_FOO_RETIREMENT_FENCE': str(self.path)},
                            {'UIF_FOO_RETIREMENT_FENCE_SHA256': 'a' * 64}):
            with self.assertRaisesRegex(ValueError, 'fence enrollment'):
                receiver.RetirementFence.from_environment(environment)

    def test_source_exclusive_and_receiver_shared_are_nonblocking(self):
        with self.fence.shared():
            with self.assertRaises(BlockingIOError):
                fcntl.flock(self.source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(self.source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(receiver.RetirementFenceBusy), self.fence.shared():
            self.fail('mutation passed exclusive retirement')

    def test_replacement_inode_holds_mutations(self):
        self.path.rename(self.directory / 'old-fence')
        self.path.write_bytes(b'fixture lock inode')
        with self.assertRaisesRegex(ValueError, 'fence changed'), self.fence.shared():
            self.fail('mutation passed replacement fence')

    def test_abandon_keeps_shared_flock_with_inherited_engine_descriptor(self):
        with self.fence.shared():
            with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'],
                                  stdin=subprocess.PIPE, pass_fds=(self.fd,)) as engine:
                self.fence.abandon()
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(self.source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                engine.stdin.close()
                self.assertEqual(engine.wait(timeout=5), 0)
        fcntl.flock(self.source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_partial_engine_reply_times_out_with_writer_still_open(self):
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, 'rb') as reader, os.fdopen(write_fd, 'wb', buffering=0) as writer:
            writer.write(b'{"status":')
            with ThreadPoolExecutor(max_workers=1) as pool:
                reply = pool.submit(receiver.engine_reply, SimpleNamespace(stdout=reader), 0.05, 4096)
                try:
                    with self.assertRaisesRegex(TimeoutError, 'local engine response timed out'):
                        reply.result(timeout=2)
                finally:
                    writer.close()

    def test_engine_reply_refuses_unterminated_frame_at_byte_limit(self):
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, 'rb') as reader, os.fdopen(write_fd, 'wb', buffering=0) as writer:
            writer.write(b'{"status":200}\n')
            with self.assertRaisesRegex(ValueError, 'local engine response exceeds limit'):
                receiver.engine_reply(SimpleNamespace(stdout=reader), 2, 8)

    @unittest.skipUnless(shutil.which('node'), 'requires local Node SQLite')
    def test_receiver_serves_read_only_status_and_refuses_mutations_during_retirement(self):
        config = {'configuration': {'workspace_id': '00000000-0000-4000-8000-000000000001',
            'project_id': '00000000-0000-4000-8000-000000000002', 'repository_id': 'fixture',
            'authority_id': 'fixture-authority', 'deployment_sha256': 'a' * 64,
            'policy_sha256': 'b' * 64, 'quota_authority_id': 'quota',
            'quota_verification_sha256': 'c' * 64, 'lease_seconds': 300,
            'peers': {role: {'role': role, 'session_id': role + '-session'}
                      for role in ('native', 'control', 'quota')}}, 'trust': None}
        raw = json.dumps(config, sort_keys=True, separators=(',', ':')).encode()
        cfg_path = self.directory / 'receiver.json'
        cfg_path.write_bytes(raw)
        self.fence.installation = hashlib.sha256(raw).hexdigest()
        self.enterContext(patch.dict(os.environ, {'UIF_FOO_RETIREMENT_FENCE': str(self.path),
            'UIF_FOO_RETIREMENT_FENCE_SHA256': hashlib.sha256(self.path.read_bytes()).hexdigest()}))
        fcntl.flock(self.source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(receiver.RetirementFenceBusy):
            receiver.start_engine(shutil.which('node'), self.directory, cfg_path, self.fence)
        self.assertFalse((self.directory / 'authority.sqlite').exists())
        fcntl.flock(self.source_fd, fcntl.LOCK_UN)
        engine = receiver.start_engine(shutil.which('node'), self.directory, cfg_path, self.fence)

        def stop_engine():
            engine.stdin.close()
            try:
                engine.wait(timeout=5)
            finally:
                engine.stdout.close()
                if engine.poll() is None:
                    engine.kill()
                    engine.wait(timeout=5)

        self.addCleanup(stop_engine)
        server = SimpleNamespace(caller_uid=os.getuid(), role_peer='control',
                                 role_session='control-session', retirement_fence=self.fence)
        self.enterContext(patch.multiple(receiver, child=engine, lock=threading.Lock(), create=True))

        def request(method, path, body=None):
            payload = json.dumps(body).encode() if body is not None else b''
            headers = (f'{method} {path} HTTP/1.0\r\nContent-Type: application/json\r\n'
                       f'Content-Length: {len(payload)}\r\n\r\n').encode()
            accepted = Mock()
            accepted.makefile.return_value = BytesIO(headers + payload)
            output = BytesIO()
            accepted.sendall.side_effect = output.write
            receiver.Handler(accepted, None, server)
            output.seek(0)
            with http.client.HTTPResponse(SimpleNamespace(makefile=lambda *args: output)) as reply:
                reply.begin()
                return reply.status, json.loads(reply.read())

        def read_only_engine_mutation(body):
            # Check the bridge's database write guard independently of the
            # receiver's HTTP route classification.
            wire = json.dumps({'peer': 'control', 'path': '/v1/control', 'read_only': True,
                               'body': base64.b64encode(json.dumps(body).encode()).decode()})
            with receiver.lock:
                engine.stdin.write(wire + '\n')
                engine.stdin.flush()
                reply = receiver.engine_reply(engine, 5, 4096)
            return reply['status'], json.loads(base64.b64decode(reply['body']))

        stop = {'request_id': 'fixture-stop', 'expected_coordinator_epoch': 1, 'stopped': True}
        fcntl.flock(self.source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        status, body = request('GET', '/v1/status')
        self.assertEqual(status, 200)
        self.assertEqual(body['installation_sha256'], self.fence.installation)
        self.assertEqual(request('POST', '/v1/control', stop), (503, {'error': 'retirement_fence_busy'}))
        self.assertEqual(read_only_engine_mutation(stop), (503, {'error': 'local_authority_unavailable'}))
        fcntl.flock(self.source_fd, fcntl.LOCK_UN)
        self.assertEqual(request('POST', '/v1/control', stop)[0], 200)
