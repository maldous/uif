import os
import socket
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.assess_only_completion import (
    _wake_packet, bind_assess_control_wake_ingress,
)


class AssessWakeTests(TestCase):
    def test_exact_enrolled_locator_only(self):
        for uid, release, accepted in ((1000, 'e' * 64, True),
                                       (1001, 'e' * 64, False),
                                       (1000, 'f' * 64, False)):
            with self.subTest(uid=uid, release=release):
                calls = []
                read, write = socket.socketpair()
                with write, patch.object(os, 'getuid', return_value=983), patch.object(
                    os, 'geteuid', return_value=983
                ), patch('uif.stokowski_cloudflare.ordinary_owner_transport._peer_equals',
                         side_effect=lambda _conn, expected: None if uid == expected else (
                             _ for _ in ()).throw(Hold('test_wrong_uid'))):
                    serve = bind_assess_control_wake_ingress(
                        release_sha256='e' * 64, process=lambda *args: calls.append(args))
                    write.sendall(_wake_packet(release, 'attempt-12', 'a' * 64))
                    write.shutdown(socket.SHUT_WR)
                    if accepted:
                        serve(read)
                        self.assertEqual(calls, [('attempt-12', 'a' * 64)])
                    else:
                        with self.assertRaises(Hold):
                            serve(read)
                        self.assertEqual(calls, [])
