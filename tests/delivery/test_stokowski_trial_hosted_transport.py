import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import AsyncMock, patch
from hashlib import sha256

from uif.handoff_store import digest
from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
from uif.stokowski_trial_author_transport import TrialAuthorEndpoint, _encode
from uif.stokowski_trial_hosted_capture import CompletionCapture
from uif.stokowski_trial_hosted_transport import (
    OrdinaryHostedEndpoint, OrdinaryHostedReviewBinding, _DUPLEX, _exchange_current_challenge,
    _read_frame, _send_frame, bind_hosted_trial_sender, serve_hosted_trial,
)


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

    def test_account_readback_requires_current_core_before_and_after(self):
        endpoint = TrialAuthorEndpoint(Path("/unused"), 883, os.getuid(), "fixture", "a" * 64)
        model = "nvidia/nemotron-3.5-super-vl-20261015:free"
        pid = os.getpid()
        for owners, expected_calls, accepted in (
            ([pid + 1], 0, False), ([pid, pid + 1], 1, False), ([pid, pid], 1, True),
        ):
            calls = []
            observations = iter(owners)
            client, server = socket.socketpair()
            with client, server:
                client.sendall(_encode({"action": "account-readback"}))
                client.shutdown(socket.SHUT_WR)

                def handle():
                    serve_hosted_trial(server, endpoint, "review", model, lambda: next(observations),
                                       lambda: True, lambda: calls.append(True) or {"same_key": True})

                if accepted:
                    handle()
                    self.assertEqual(json.loads(client.recv(4096)), {"account": {"same_key": True}})
                else:
                    with self.assertRaises(PermissionError):
                        handle()
                self.assertEqual(len(calls), expected_calls)

    def test_post_submission_fence_loss_is_uncertain(self):
        """A lost current fence after the protected send is never not-invoked."""
        now = 10_000
        model = "fixture/review-20261205:free"
        offer = ExactOpenRouterOffer(
            model, model.removesuffix(":free"), "Fixture", "fixture", "review-eid", "review",
            "a" * 64, now, now + 90,
        )
        route = ProviderRoute(
            "ordinary-review", "openrouter", "opencode", model, "b" * 64, "c" * 64, "d" * 64,
            digest({"model": model, "canonical": offer.canonical, "upstream": "Fixture",
                    "provider_slug": "fixture", "endpoint_id": "review-eid", "role": "review"}),
            "foo", "uif", "maldous/uif", frozenset({"review"}),
        )
        binding = OrdinaryHostedReviewBinding(route, "e" * 64)
        endpoint = OrdinaryHostedEndpoint(Path("/run/uif-ordinary-hosted/review/worker.sock"), "review")
        stage = NativeStage(
            "00000000-0000-0000-0000-000000000001", "UIF-FIXTURE", "independent-review", "review",
            1, 0, "f" * 64, "plan", Path("/disposable"),
        )
        from uif.native_model_adapter import TurnKey

        turn = TurnKey(stage.issue_id, stage.stage, stage.run, stage.attempt, "1" * 32, "opencode", model)
        calls = 0

        async def current():
            nonlocal calls
            calls += 1
            if calls >= 3:
                raise Unavailable("custody changed after send")

        call = ModelCall(turn, stage, "synthetic review", None, None, current)
        response = {
            "id": "gen-fixture", "model": model, "provider": "Fixture", "usage": {"cost": 0},
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
        }
        generation = {"id": "gen-fixture", "model": offer.canonical, "provider_name": "Fixture", "total_cost": 0}
        sender = bind_hosted_trial_sender(endpoint, route, "review", ordinary_offer=offer, enrollment=binding)
        with patch("uif.stokowski_hosted_readonly.time.time", return_value=now), patch(
            "uif.stokowski_trial_hosted_transport._exchange_current_challenge",
            new=AsyncMock(return_value={"turn": asdict(turn), "prompt_sha256": sha256(call.prompt.encode()).hexdigest(),
                                        "response": response, "generation": generation}),
        ) as exchange:
            with self.assertRaisesRegex(UnconfirmedTurn, "current fence"):
                asyncio.run(sender(call))
        exchange.assert_called_once()

    def test_lost_ack_return_is_uncertain_without_replay(self):
        """Once ACK transmission begins, a closed reply is an original hold."""
        packet = {
            "turn": {"issue_id": "00000000-0000-0000-0000-000000000001", "stage": "independent-review",
                     "run": 1, "attempt": 0, "invocation": "a" * 32, "runner": "opencode",
                     "model": "fixture/review:free"},
            "scope": "b" * 64, "prompt_sha256": "c" * 64,
            "offer": {"fixture": "offer"}, "enrollment": {"fixture": "binding"},
        }
        async def current():
            return None

        class Call:
            assert_current = staticmethod(current)

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.sock"
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(str(path))
            listener.listen(1)

            def server():
                with listener:
                    connection, _ = listener.accept()
                    with connection:
                        self.assertEqual(connection.recv(1), _DUPLEX)
                        received = _read_frame(connection, timeout=2)
                        challenge = {
                            "action": "assert-current", "turn": received["turn"], "scope": received["scope"],
                            "prompt_sha256": received["prompt_sha256"], "offer": received["offer"],
                            "enrollment": received["enrollment"], "nonce": "d" * 32,
                        }
                        _send_frame(connection, challenge, timeout=2)
                        self.assertEqual(_read_frame(connection, timeout=2), {**challenge, "action": "current"})
                        # Drop the final result after consuming the ACK: no
                        # second send is safe even though no reply arrived.

            thread = threading.Thread(target=server)
            thread.start()
            endpoint = type("Endpoint", (), {"path": path, "owner_uid": os.getuid()})()
            with self.assertRaises(UnconfirmedTurn):
                asyncio.run(_exchange_current_challenge(endpoint, packet, Call()))
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())

    def test_raw_ordinary_review_packet_cannot_skip_current_challenge(self):
        model, now = "fixture/review-20261205:free", 1
        offer = ExactOpenRouterOffer(model, model.removesuffix(":free"), "Fixture", "fixture", "review-eid",
                                     "review", "a" * 64, now, now + 90)
        route = ProviderRoute(
            "ordinary-review", "openrouter", "opencode", model, "b" * 64, "c" * 64, "d" * 64,
            digest({"model": model, "canonical": offer.canonical, "upstream": "Fixture",
                    "provider_slug": "fixture", "endpoint_id": "review-eid", "role": "review"}),
            "foo", "uif", "maldous/uif", frozenset({"review"}),
        )
        binding = OrdinaryHostedReviewBinding(route, "e" * 64)
        endpoint = OrdinaryHostedEndpoint(Path("/run/uif-ordinary-hosted/review/worker.sock"), "review")
        prompt = "synthetic reviewer prompt"
        packet = {
            "turn": {"issue_id": "00000000-0000-0000-0000-000000000001", "stage": "independent-review",
                     "run": 1, "attempt": 0, "invocation": "f" * 32, "runner": "opencode", "model": model},
            "scope": "0" * 64, "prompt": prompt, "prompt_sha256": sha256(prompt.encode()).hexdigest(),
            "offer": asdict(offer), "enrollment": binding.evidence(),
        }

        class Peer:
            def __init__(self, server):
                self.server = server

            def __getattr__(self, name):
                return getattr(self.server, name)

            def getsockopt(self, *args):
                return struct.pack("iII", os.getpid(), 1000, 1000)

        with TemporaryDirectory() as tmp:
            client, server = socket.socketpair()
            with client, server:
                client.sendall(_encode(packet))
                client.shutdown(socket.SHUT_WR)
                with patch("uif.stokowski_trial_hosted_transport.run_ordinary_readonly") as send:
                    with self.assertRaises(Unavailable):
                        serve_hosted_trial(Peer(server), endpoint, "review", model, os.getpid, lambda: True,
                                           capture=CompletionCapture(Path(tmp)), ordinary_enrollment=binding)
                    send.assert_not_called()
