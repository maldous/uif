import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import contextmanager

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif import stokowski_foo_isolation_observer as observer


class ObserverCorrelationTests(unittest.TestCase):
    operation = 'a' * 64
    binding = 'b' * 64
    installer = ControlProcessIdentity(20, 'c' * 32)
    client = ControlProcessIdentity(10, 'd' * 32)

    @contextmanager
    def _serve(self, verify):
        endpoint = OwnerEndpoint(Path('/tmp/observer-correlation.sock'), 0)

        def identity(unit):
            return lambda: self.installer if unit == 'installer.service' else self.client

        with (patch.object(observer, 'bind_control_systemd_identity', side_effect=identity),
              patch.object(observer.os, 'getresuid', return_value=(0, 0, 0)),
              patch.object(observer.os, 'getpid', return_value=20),
              patch.object(observer, '_peer_equals')):
            serve, *_ = observer.bind_isolation_observer(
                endpoint=endpoint, operation_sha256=self.operation, binding_sha256=self.binding,
                role='native', role_unit='native.service', role_uid=1000,
                installer_unit='installer.service', custody_issue_id='issue',
                read_successor=lambda: None, read_custody=lambda _issue: {},
                verify_writer_scope=verify,
            )
            conn = SimpleNamespace(family=observer.socket.AF_UNIX, type=observer.socket.SOCK_STREAM,
                                   getsockname=lambda: str(endpoint.path))
            request = {'schema': observer._SCHEMA, 'operation_sha256': self.operation,
                       'binding_sha256': self.binding, 'role': 'native', 'kind': 'scope',
                       'nonce': '0' * 64}
            yield serve, conn, request

    def test_server_verified_terminal_uses_the_canonical_sixteen_character_request_prefix(self):
        with self._serve(lambda: True) as (serve, conn, request):
            with self.assertLogs(observer._LOG, level='INFO') as logs:
                reply = serve(conn, wire(request))
        event = json.loads(logs.records[0].getMessage())
        self.assertEqual(event['outcome'], 'authenticated')
        self.assertEqual(event['direction'], 'server')
        self.assertEqual(event['reason'], 'response_verified')
        self.assertEqual(event['request_sha256'], digest(request)[:16])
        self.assertEqual(len(event['request_sha256']), 16)
        self.assertEqual(event['kind'], 'scope')
        self.assertEqual(json.loads(reply)['request_sha256'], digest(request))

    def test_server_refusal_is_terminal_and_redacted(self):
        with self._serve(lambda: False) as (serve, conn, request):
            with self.assertLogs(observer._LOG, level='INFO') as logs:
                with self.assertRaises(Hold):
                    serve(conn, wire(request))
        event = json.loads(logs.records[0].getMessage())
        self.assertEqual((event['outcome'], event['reason']), ('hold', 'foo_isolation_observer_result'))
        self.assertEqual(event['direction'], 'server')
        self.assertEqual(event['request_sha256'], digest(request)[:16])
        self.assertNotIn('nonce', event)
        self.assertNotIn('payload', event)

    def test_empty_response_is_held_before_decode_and_timeout_is_distinct(self):
        source = Path(observer.__file__).read_text()
        self.assertLess(source.index("require(False, 'empty_response')"),
                        source.index('reply = decode(raw, limit=65536)'))
        logger = unittest.mock.Mock()
        with patch.object(observer, '_LOG', logger):
            observer._terminal(direction='client', role='native', kind='scope', operation=self.operation,
                               request_sha256='e' * 64, started=0.0,
                               error=TimeoutError())
        timeout = json.loads(logger.info.call_args.args[1])
        self.assertEqual((timeout['direction'], timeout['outcome'], timeout['reason']),
                         ('client', 'timeout', 'socket_deadline'))

    def test_client_reader_keeps_idle_revalidation_after_submission(self):
        source = Path(observer.__file__).read_text()
        self.assertLess(source.index('conn.sendall(wire(value))'),
                        source.index('conn.settimeout(_IO_WAIT)'))
        start = source.index('def _read_peer_bound(')
        end = source.index('\n\ndef bind_isolation_observer', start)
        reader = source[start:end]
        self.assertIn('except socket.timeout:', reader)
        self.assertIn("require(unchanged() is True, 'foo_isolation_observer_changed')", reader)

    def test_client_reader_is_event_bound_not_elapsed_time_bound(self):
        source = Path(observer.__file__).read_text()
        self.assertIn('def _read_peer_bound(connection, *, limit, unchanged):', source)
        self.assertNotIn('conn.settimeout(5)', source)
        self.assertNotIn('_read_deadline(conn, 5', source)
        start = source.index('def _read_peer_bound(')
        end = source.index('\n\ndef bind_isolation_observer', start)
        reader = source[start:end]
        self.assertIn("require(unchanged() is True, 'foo_isolation_observer_changed')", reader)
        self.assertIn('connection.settimeout(_IO_WAIT)', reader)
        self.assertIn('except socket.timeout:', reader)

    def test_reentrant_workspace_hold_is_allowlisted_without_exception_text(self):
        logger = unittest.mock.Mock()
        with patch.object(observer, '_LOG', logger):
            observer._terminal(direction='server', role='native', kind='successor',
                               operation=self.operation, request_sha256='f' * 64, started=0.0,
                               error=Hold('observer_reentrant_workspace_read'))
        event = json.loads(logger.info.call_args.args[1])
        self.assertEqual((event['direction'], event['outcome'], event['reason']),
                         ('server', 'hold', 'observer_reentrant_workspace_read'))
        self.assertNotIn('error', event)


if __name__ == '__main__':
    unittest.main()
