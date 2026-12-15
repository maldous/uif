import json
import unittest
from unittest.mock import Mock, patch

from uif import stokowski_foo_isolation_observer as observer


class ObserverServerLoggerTests(unittest.TestCase):
    operation = 'a' * 64

    def _terminal(self, direction):
        observer._terminal(direction=direction, role='native', kind='scope',
                           operation=self.operation, request_sha256='b' * 64,
                           started=0.0)

    def test_disabled_terminal_logger_uses_enabled_server_route_once(self):
        terminal = Mock()
        terminal.isEnabledFor.return_value = False
        server = Mock()
        server.isEnabledFor.return_value = True
        with (patch.object(observer, '_LOG', terminal),
              patch.object(observer, '_SERVER_LOG', server)):
            self._terminal('server')
        terminal.info.assert_not_called()
        server.info.assert_called_once()
        event = json.loads(server.info.call_args.args[1])
        self.assertEqual(event['event'], 'foo_isolation_observer_terminal')
        self.assertEqual((event['direction'], event['outcome'], event['reason']),
                         ('server', 'authenticated', 'response_verified'))
        self.assertNotIn('error', event)

    def test_enabled_terminal_logger_remains_the_only_server_route(self):
        terminal = Mock()
        terminal.isEnabledFor.return_value = True
        server = Mock()
        server.isEnabledFor.return_value = True
        with (patch.object(observer, '_LOG', terminal),
              patch.object(observer, '_SERVER_LOG', server)):
            self._terminal('server')
        terminal.info.assert_called_once()
        server.info.assert_not_called()

    def test_client_never_falls_back_to_server_route(self):
        terminal = Mock()
        terminal.isEnabledFor.return_value = False
        server = Mock()
        server.isEnabledFor.return_value = True
        with (patch.object(observer, '_LOG', terminal),
              patch.object(observer, '_SERVER_LOG', server)):
            self._terminal('client')
        terminal.info.assert_called_once()
        server.info.assert_not_called()


if __name__ == '__main__':
    unittest.main()
