"""The existing Native socket may serve a pause while its normal lane waits."""
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
import socket
from threading import Event
import unittest
from unittest.mock import Mock, patch

from uif.stokowski_cloudflare import ordinary_role_driver as driver


class _Listener:
    def __init__(self):
        self.items = Queue()

    def settimeout(self, _timeout):
        pass

    def accept(self):
        try:
            return self.items.get(timeout=.05), None
        except Empty as exc:
            raise TimeoutError from exc


class _CountingListener(_Listener):
    def __init__(self, count):
        super().__init__()
        self.count, self.full = count, Event()

    def accept(self):
        item, address = super().accept()
        self.count -= 1
        if self.count == 0:
            self.full.set()
        return item, address


def _pause():
    # Deliberately omit event_protocol: existing clients use this same action.
    return (b'{"action":"pauses","challenge":"a","entry":{},'
            b'"entry_sha256":"b","manifest_sha256":"c",'
            b'"operation_sha256":"d","schema":"uif.foo-isolation-native-resume/1"}')


class ParallelPauseTest(unittest.TestCase):
    def test_stop_closes_bare_ingress_entries_before_downstream_cleanup(self):
        listener, stop = _CountingListener(3), Event()
        clients = []
        for _ in range(3):
            client, server = socket.socketpair()
            clients.append(client)
            listener.items.put(server)

        @contextmanager
        def assembly(*_, **__):
            yield {'workspace-read': (listener, Mock())}, None

        def bound(_assembly):
            self.assertTrue(listener.full.wait(2))
            stop.set()

        try:
            with patch.object(driver, 'load_enrolled_assembly', return_value=Mock()), \
                 patch.object(driver, 'activate_enrolled_assembly', assembly):
                driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'),
                    manifest_sha256='1' * 64, make_ports=Mock(), stop=stop,
                    recovery_interval=1, on_bound=bound, on_hold=Mock())
        finally:
            stop.set()
            for client in clients:
                client.close()

    def test_quiet_ingress_does_not_block_a_later_pause(self):
        listener = _Listener()
        stop, pause_done = Event(), Event()
        quiet_client, quiet_server = socket.socketpair()
        pause_client, pause_server = socket.socketpair()
        listener.items.put(quiet_server)

        def handler(connection):
            raw = connection.recv(16385)
            if driver._is_native_pause(raw):
                pause_done.set()
                stop.set()

        @contextmanager
        def assembly(*_, **__):
            yield {'workspace-read': (listener, handler)}, None

        def bound(_assembly):
            pause_client.sendall(_pause())
            pause_client.shutdown(socket.SHUT_WR)
            listener.items.put(pause_server)
            self.assertTrue(pause_done.wait(2))

        try:
            with patch.object(driver, 'load_enrolled_assembly', return_value=Mock()), \
                 patch.object(driver, 'activate_enrolled_assembly', assembly), \
                 patch.object(driver, '_peer_equals'):
                driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'),
                    manifest_sha256='1' * 64, make_ports=Mock(), stop=stop,
                    recovery_interval=1, on_bound=bound, on_hold=Mock())
        finally:
            stop.set()
            quiet_client.close()
            pause_client.close()

    def test_pre_reader_treats_idle_as_pending_not_a_timeout_hold(self):
        class DelayedConnection:
            def __init__(self):
                self.responses = iter((socket.timeout, socket.timeout, b'workspace', b''))
                self.timeouts = []
            def settimeout(self, value):
                self.timeouts.append(value)
            def recv(self, _):
                result = next(self.responses)
                if result is socket.timeout:
                    raise socket.timeout()
                return result

        connection = DelayedConnection()
        self.assertEqual(driver._read_request(connection, Event()), b'workspace')
        self.assertEqual(connection.timeouts, [driver._ACCEPT_WAIT] * 4)

    def test_pause_is_live_on_same_listener_while_normal_lane_waits(self):
        listener = _Listener()
        stop, normal_started, release_normal, pause_done = (Event() for _ in range(4))
        clients = []

        def send(raw):
            client, server = socket.socketpair()
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            clients.append(client)
            listener.items.put(server)

        def handler(connection):
            raw = connection.recv(16385)
            if driver._is_native_pause(raw):
                pause_done.set()
                stop.set()
                return
            normal_started.set()
            self.assertTrue(release_normal.wait(2))

        @contextmanager
        def assembly(*_, **__):
            yield {'workspace-read': (listener, handler)}, None

        def bound(_assembly):
            send(b'ordinary-workspace-request')
            self.assertTrue(normal_started.wait(2))
            send(_pause())
            self.assertTrue(pause_done.wait(2))
            release_normal.set()

        peer_uids = []
        try:
            with patch.object(driver, 'load_enrolled_assembly', return_value=Mock()), \
                 patch.object(driver, 'activate_enrolled_assembly', assembly), \
                 patch.object(driver, '_peer_equals', side_effect=lambda _socket, uid: peer_uids.append(uid)):
                driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'),
                    manifest_sha256='1' * 64, make_ports=Mock(), stop=stop,
                    recovery_interval=1, on_bound=bound, on_hold=Mock())
        finally:
            release_normal.set()
            for client in clients:
                client.close()
        self.assertEqual(peer_uids, [0])

    def test_pause_classification_does_not_require_event_protocol(self):
        self.assertTrue(driver._is_native_pause(_pause()))
        self.assertFalse(driver._is_native_pause(b'{"action":"resume"}'))
        self.assertFalse(driver._is_native_pause(b'not-json'))

    def test_misrouted_pause_is_a_request_hold_not_a_role_failure(self):
        listener, stop, held = _Listener(), Event(), []
        client, server = socket.socketpair()
        client.sendall(_pause()); client.shutdown(socket.SHUT_WR)
        listener.items.put(server)

        @contextmanager
        def assembly(*_, **__):
            yield {'workspace-read': (listener, Mock())}, None

        def on_hold(lane):
            held.append(lane)
            stop.set()

        try:
            with patch.object(driver, 'load_enrolled_assembly', return_value=Mock()), \
                 patch.object(driver, 'activate_enrolled_assembly', assembly), \
                 patch.object(driver, '_peer_equals', side_effect=driver.Hold('ordinary_owner_transport_peer')):
                driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'),
                    manifest_sha256='1' * 64, make_ports=Mock(), stop=stop,
                    recovery_interval=1, on_bound=Mock(), on_hold=on_hold)
        finally:
            client.close()
        self.assertEqual(held, ['workspace-read'])

    def test_worker_failure_drains_a_full_queue_before_join(self):
        listener, stop, entered, fail = _CountingListener(9), Event(), Event(), Event()
        clients = []
        for _ in range(9):
            client, server = socket.socketpair()
            client.sendall(b'ordinary-workspace-request')
            client.shutdown(socket.SHUT_WR)
            clients.append(client)
            listener.items.put(server)

        def handler(_connection):
            entered.set()
            self.assertTrue(fail.wait(2))
            raise ValueError('fixture worker fault')

        @contextmanager
        def assembly(*_, **__):
            yield {'workspace-read': (listener, handler)}, None

        failures = []
        def bound(_assembly):
            self.assertTrue(entered.wait(2))
            self.assertTrue(listener.full.wait(2))
            fail.set()

        try:
            with patch.object(driver, 'load_enrolled_assembly', return_value=Mock()), \
                 patch.object(driver, 'activate_enrolled_assembly', assembly):
                with self.assertRaisesRegex(ValueError, 'fixture worker fault'):
                    driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'),
                        manifest_sha256='1' * 64, make_ports=Mock(), stop=stop,
                        recovery_interval=1, on_bound=bound, on_hold=Mock(),
                        on_failure=lambda lane, kind: failures.append((lane, kind)))
        finally:
            fail.set()
            for client in clients:
                client.close()
        self.assertEqual(failures, [('workspace-read', 'ValueError')])
