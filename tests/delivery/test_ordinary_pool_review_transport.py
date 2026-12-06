import asyncio
from dataclasses import asdict, replace
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, decode, digest, wire
from uif.native_model_adapter import TurnKey
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare import ordinary_pool_review_transport as transport
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import GuardedEvaluatorProfile
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals
from uif.stokowski_cloudflare.ordinary_pool_owner_review import OrdinaryPoolReviewOwner, OrdinaryPoolReviewTrust
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from uif.stokowski_native_guarded_review import GuardedNativeReviewRequest


class CurrentPoolReviewTransportTest(IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.profile = GuardedEvaluatorProfile(
            883, '1'*64, '2'*64, '3'*64, '4'*64, '5'*64, '/work', '/attempts', 'model', 'medium',
        )
        workspace = '00000000-0000-4000-8000-000000000001'
        project = '00000000-0000-4000-8000-000000000002'
        issue = '00000000-0000-4000-8000-000000000003'
        self.route = ProviderRoute(
            'fixture-review', 'codex', 'codex', self.profile.model, 'a'*64, 'b'*64, 'c'*64, 'd'*64,
            workspace, project, 'maldous/uif', frozenset({'review'}),
        )
        self.pin = self.profile.fingerprint()
        self.release = 'e'*64
        self.request = GuardedNativeReviewRequest(
            TurnKey(issue, 'independent-review', 3, 2, '1'*32, 'codex', self.profile.model),
            '6'*64, '7'*64, '8'*64, '9'*64, 'a'*64, 'b'*40, 'author', self.pin,
            self.route.account_sha256, 'c'*64,
        )
        original = self.request.original()
        lease = 'ordinary-review-' + original
        self.runner = dict(lease_id=lease, launch_sha256='d'*64, role_policy_sha256=self.profile.role_policy_sha256,
                           slot=digest({'schema':'uif-role-slot/2', 'lease_id':lease}),
                           workspace_key='ledger-' + digest({'original_id':original}))
        terminal = {'state':'exited-clean', 'request':self.runner['launch_sha256'], 'exit_code':0}
        self.terminal = {'state':terminal['state'], 'request_sha256':terminal['request'], 'exit_code':0,
                         'receipt_sha256':digest(terminal), 'terminal':terminal}
        custody = ReviewCustody(root / 'reviewer', AuthorityIdentity('fixture', 'a'*64, 'b'*64, 'reviewer'),
                                883, 1000)
        trust = OrdinaryPoolReviewTrust(1000, root / 'pool', {}, self.no_effect, self.no_effect, {},
                                        self.profile.role_policy_sha256, self.pin, 883, root / 'operations')
        self.owner = OrdinaryPoolReviewOwner(
            custody=custody, trust=trust, record_root=root / 'records', pool_class=self.no_effect,
            prepare_launch=self.no_effect, core_profile=self.profile, core_route=self.route,
            core_provider=self.no_effect, core_timeout_seconds=10, core_slot_root=root / 'slots',
        )
        self.serve = transport.bind_current_native_pool_review_ingress(
            release_sha256=self.release, profile_sha256=self.pin, core_owner=self.owner, core_route=self.route,
        )
        self.endpoint = OwnerEndpoint(root / 'review-pool.sock', 1000)

    def no_effect(self, *args, **kwargs):
        self.fail('Transport must never prepare, admit or read a provider')

    def packet(self, action, **changes):
        return wire({'schema':'uif.ordinary-pool-review/1', 'release_sha256':self.release,
                     'profile_sha256':self.pin, 'action':action, 'request':asdict(self.request),
                     'terminal':None, **changes})

    async def send(self, packet, serve=None):
        client, server = socket.socketpair()
        with client, server:
            client.sendall(packet)
            client.shutdown(socket.SHUT_WR)
            await (self.serve if serve is None else serve)(server)
            return client.recv(64*1024)

    async def test_round_trip_accepts_only_owner_pins_and_typed_terminal(self):
        actual_uid = os.geteuid()
        loop = asyncio.get_running_loop()
        prepared = []
        settled = []

        def peer(connection, uid):
            self.assertIn(uid, (879, 1000))
            _peer_equals(connection, actual_uid)

        def read(owner, request, *, route):
            self.assertIs(asyncio.get_running_loop(), loop)
            self.assertEqual((owner, request, route), (self.owner, self.request, self.route))
            prepared.append(request.original())
            return self.runner

        def observe_active(owner, request, *, route):
            return None if settled else read(owner, request, route=route)

        def finish(owner, request, terminal, *, route):
            self.assertIs(asyncio.get_running_loop(), loop)
            self.assertEqual((owner, request, route), (self.owner, self.request, self.route))
            settled.append(terminal)

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(self.endpoint.path))
            listener.listen()
            listener.setblocking(False)
            lookup, settle, lookup_active = transport.bind_current_native_pool_review_client(
                endpoint=self.endpoint, controller_uid=879, native_uid=1000,
                release_sha256=self.release, profile_sha256=self.pin, include_active=True,
            )

            def fixture_uid():
                # Verify real kernel peers above; substitute the enrolled role
                # IDs only for these two ends of the disposable test socket.
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    return 879
                return 1000

            with patch.object(transport, '_peer_equals', peer), \
                    patch.object(transport.os, 'getuid', fixture_uid), patch.object(transport.os, 'geteuid', fixture_uid), \
                    patch.object(OrdinaryPoolReviewOwner, 'lookup_core_review', read), \
                    patch.object(OrdinaryPoolReviewOwner, 'lookup_active_core_review', observe_active), \
                    patch.object(OrdinaryPoolReviewOwner, 'settle_core_review', finish):
                for operation, args, expected in (
                    (lookup, (self.request,), self.runner),
                    (lookup_active, (self.request,), self.runner),
                    (settle, (self.request, self.terminal), None),
                    (lookup_active, (self.request,), None),
                    (lookup, (self.request,), self.runner),
                ):
                    client = asyncio.create_task(asyncio.to_thread(operation, *args))
                    connection, _ = await asyncio.wait_for(loop.sock_accept(listener), 2)
                    await self.serve(connection)
                    self.assertEqual(await client, expected)
        self.assertEqual(prepared, [self.request.original()] * 3)
        self.assertEqual(settled, [self.terminal])

    async def test_refuses_wrong_peer_and_legacy_or_invalid_current_packets(self):
        with patch.object(transport.os, 'getuid', return_value=1000), \
                patch.object(transport.os, 'geteuid', return_value=1000), \
                patch.object(OrdinaryPoolReviewOwner, 'lookup_core_review', self.no_effect), \
                patch.object(OrdinaryPoolReviewOwner, 'settle_core_review', self.no_effect):
            with patch.object(transport, '_peer_equals', side_effect=Hold('ordinary_owner_transport_peer')):
                with self.assertRaisesRegex(Hold, 'transport_peer'):
                    await self.send(self.packet('core-lookup'))
            with patch.object(transport, '_peer_equals'):
                for packet, reason in (
                    (self.packet('prepare'), 'core_action'),
                    (self.packet('core-prepare'), 'core_action'),
                    (self.packet('core-lookup', release_sha256='f'*64), 'transport_pin'),
                    (self.packet('core-lookup', request=asdict(replace(self.request, reviewer_profile_sha256='f'*64))),
                     'core_request'),
                    (self.packet('core-lookup', terminal=self.terminal), 'core_request'),
                    (self.packet('core-settle', terminal={**self.terminal, 'receipt_sha256':'f'*64}),
                     'transport_terminal'),
                ):
                    with self.subTest(reason=reason), self.assertRaisesRegex(Hold, reason):
                        await self.send(packet)

    async def test_refuses_nonpublic_or_wrong_slot_owner_reply(self):
        with patch.object(transport.os, 'getuid', return_value=1000), \
                patch.object(transport.os, 'geteuid', return_value=1000), \
                patch.object(transport, '_peer_equals'), \
                patch.object(OrdinaryPoolReviewOwner, 'lookup_core_review') as lookup:
            for runner in ({**self.runner, 'workspace':'/protected'}, {**self.runner, 'slot':'a'*64}):
                lookup.return_value = runner
                with self.assertRaisesRegex(Hold, 'core_runner'):
                    await self.send(self.packet('core-lookup'))

    async def test_retirement_only_reaches_the_enrolled_native_owner(self):
        enrolled = transport.bind_current_native_pool_review_ingress(
            release_sha256=self.release, profile_sha256=self.pin, core_owner=self.owner,
            core_route=self.route, enable_retirement=True,
        )
        packet = self.packet('core-lookup-retirement')
        with patch.object(transport.os, 'getuid', return_value=1000), \
                patch.object(transport.os, 'geteuid', return_value=1000), \
                patch.object(transport, '_peer_equals') as peer, \
                patch.object(OrdinaryPoolReviewOwner, 'retire_core_review', return_value=self.runner) as retire:
            with self.assertRaisesRegex(Hold, 'retirement_not_enrolled'):
                await self.send(packet)
            with self.assertRaisesRegex(Hold, 'core_request'):
                await self.send(self.packet('core-lookup-retirement', terminal=self.terminal), enrolled)
            retire.assert_not_called()
            reply = decode(await self.send(packet, enrolled))
            self.assertEqual(reply['prepared'], self.runner)
            self.assertIsNone(reply['ack'])
            retire.assert_called_once_with(self.request, route=self.route)
            self.assertTrue(all(call.args[1] == 879 for call in peer.call_args_list))
