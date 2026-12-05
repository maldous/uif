import json
import os
from pathlib import Path
import socket
import unittest
from unittest.mock import patch
from hashlib import sha256

from uif.stokowski_trial_author_transport import TrialAuthorEndpoint, _encode
from uif.stokowski_trial_hosted_transport import serve_hosted_trial


class HostedTransportTests(unittest.TestCase):
    def test_current_kernel_peer_and_prompt_binding(self):
        endpoint = TrialAuthorEndpoint(Path("/unused"), 883, os.getuid(), "fixture", "a" * 64)
        model = "nvidia/nemotron-3.5-super-vl-20261015:free"
        prompt = "synthetic candidate"
        packet = {
            "turn": {"issue_id": "fixture", "stage": "independent-review", "run": 7, "attempt": 0,
                     "invocation": "b" * 32, "runner": "opencode", "model": model},
            "scope": endpoint.scope_sha256, "prompt": prompt,
            "prompt_sha256": sha256(prompt.encode()).hexdigest(),
        }
        with patch("uif.stokowski_trial_hosted_transport.run_readonly",
                   return_value=({"id": "gen-fixture"}, {"id": "gen-fixture"})) as run:
            for altered, owner, error in (
                (packet, os.getpid() + 1, PermissionError),
                ({**packet, "prompt": "changed"}, os.getpid(), ValueError),
                (packet, os.getpid(), None),
            ):
                client, server = socket.socketpair()
                with client, server:
                    client.sendall(_encode(altered))
                    client.shutdown(socket.SHUT_WR)
                    if error is not None:
                        with self.assertRaises(error):
                            serve_hosted_trial(server, endpoint, "review", model, lambda: owner, lambda: True)
                        run.assert_not_called()
                    else:
                        serve_hosted_trial(server, endpoint, "review", model, lambda: owner, lambda: True)
                        result = json.loads(client.recv(4096))
                        self.assertEqual(result["turn"], packet["turn"])
                        self.assertEqual(result["prompt_sha256"], packet["prompt_sha256"])
                        self.assertEqual(result["generation"]["id"], "gen-fixture")
            run.assert_called_once_with("review", prompt)
