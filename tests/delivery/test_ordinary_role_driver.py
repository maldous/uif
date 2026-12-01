from contextlib import contextmanager
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import MagicMock, Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_role_driver as driver
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage


class RoleDriverTest(unittest.TestCase):
    def test_independent_terminal_listener_can_finish_review_while_recovery_runs(self):
        stopped, entered_review, has_receipt, recovered = (Event() for _ in range(4))
        review_socket, terminal_socket = MagicMock(), MagicMock()
        def accept_once():
            first = True
            def accept():
                nonlocal first
                if first:
                    first = False
                    return MagicMock(), None
                stopped.wait(.05)
                raise TimeoutError
            return accept

        review_socket.accept.side_effect = accept_once()
        terminal_socket.accept.side_effect = accept_once()
        observed = []

        def review(_):
            entered_review.set()
            self.assertTrue(has_receipt.wait(2))
            self.assertTrue(recovered.wait(2))
            stopped.set()

        def receive(_):
            self.assertTrue(entered_review.wait(2))
            has_receipt.set()

        def tick(cursor):
            observed.append(cursor)
            recovered.set()
            return CompletionRecoveryPage((), 'next')

        @contextmanager
        def assembly(*_, **__):
            yield {'review':(review_socket,review), 'terminal-receipt':(terminal_socket,receive)}, tick

        bound = Mock()
        with patch.object(driver,'load_enrolled_assembly') as load, \
             patch.object(driver,'activate_enrolled_assembly',assembly):
            driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'), manifest_sha256='1'*64,
                make_ports=Mock(), stop=stopped, recovery_interval=1, on_bound=bound, on_hold=Mock())
        bound.assert_called_once_with(load.return_value)
        self.assertEqual(observed[0],None)

    def test_request_hold_does_not_trigger_retry_or_kill_other_lane(self):
        stopped = Event()
        listener = MagicMock()
        listener.accept.return_value = (MagicMock(),None)
        handler = Mock(side_effect=Hold('fixture'))

        @contextmanager
        def assembly(*_, **__):
            yield {'admission':(listener,handler)}, None

        calls = []
        def on_hold(lane):
            calls.append(lane)
            stopped.set()

        with patch.object(driver,'load_enrolled_assembly'), \
             patch.object(driver,'activate_enrolled_assembly',assembly):
            driver.drive_enrolled_role(manifest=Path('/etc/fixture/role.json'), manifest_sha256='1'*64,
                make_ports=Mock(), stop=stopped, recovery_interval=1, on_bound=Mock(), on_hold=on_hold)
        self.assertEqual(calls,['admission'])
        handler.assert_called_once()
