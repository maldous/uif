from dataclasses import replace
from pathlib import Path
import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import Hold, digest
from uif.native_model_adapter import TurnKey, Unavailable
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_ordinary_hosted_ports import (
    bind_ordinary_reviewer_port, bind_ordinary_stock_reviewer_port, ordinary_openrouter_adapter,
    reserve_ordinary_stock_openrouter_review, with_ordinary_openrouter_readers,
)
from uif.stokowski_native_provider_runner import ModelCall, NativeIssueObservation, NativeReviewReservation, NativeStage
from uif.stokowski_native_stock_author import StockNativeAuthorPort
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
from uif.stokowski_trial_hosted_transport import OrdinaryHostedReviewBinding


class OrdinaryStockReviewerTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = time.time()
        self.issue = NativeIssueObservation('00000000-0000-4000-8000-000000000001', 'UIF-1', 'In Progress',
                                            'Disposable document change', None)
        self.stage = NativeStage(self.issue.id, self.issue.identifier, 'independent-review', 'review', 1, 0,
                                 '1'*64, 'plan', Path('/fixture/UIF-1'))
        self.reservation = NativeReviewReservation(self.stage, self.issue, b'{}', b'[]', b'{}', b'{}',
                                                   '2'*64, AsyncMock())
        workspace_id = '00000000-0000-4000-8000-000000000002'
        project_id = '00000000-0000-4000-8000-000000000003'
        self.author = ProviderRoute('stock-writer', 'codex', 'codex', 'fixture-stock-model', 'a'*64,
                                    'b'*64, 'c'*64, 'd'*64, workspace_id, project_id, 'maldous/uif',
                                    frozenset({'author'}))
        self.author_port = StockNativeAuthorPort(self.author, Mock(), Mock(), Mock(), Mock(), Mock(), 'limit', 60)
        model = 'fixture/review-20261206:free'
        self.offer = ExactOpenRouterOffer(model, model.removesuffix(':free'), 'Fixture', 'fixture',
                                         'endpoint', 'review', 'd'*64, self.now - 1, self.now + 60)
        endpoint_pin = digest({'model':model, 'canonical':self.offer.canonical, 'upstream':self.offer.upstream,
                               'provider_slug':self.offer.provider_slug, 'endpoint_id':self.offer.endpoint_id,
                               'role':'review'})
        self.route = replace(self.author, route_id='hosted-review', provider='openrouter', client='opencode',
                             model=model, account_sha256='e'*64, credential_epoch_sha256='f'*64,
                             adapter_route_sha256=endpoint_pin, roles=frozenset({'review'}))
        self.enrollment = OrdinaryHostedReviewBinding(self.route, '3'*64)
        self.reviewer = bind_ordinary_stock_reviewer_port(self.route, enrollment=self.enrollment, max_prompt_bytes=32768)
        key = LinearKey(workspace_id, project_id, self.issue.id)
        self.request = PoolRequest(key, 'maldous/uif', '4'*64, self.stage.scope_sha256, 'a'*32,
                                   'ordinary-software', 'review', 'new', (self.route.route_id,),
                                   author_account_sha256=self.author.account_sha256, author_model=self.author.model)
        self.observed = RouteAvailability(self.route, self.request, 'available', self.now - 1, self.now + 30,
                                          '5'*64, True, True, True, openrouter_offer=self.offer)

    async def reserve(self, observation):
        return await reserve_ordinary_stock_openrouter_review(
            self.stage, PoolSelection(self.route, observation, None), self.reservation, publication=Mock(),
            author_port=self.author_port, reviewer=self.reviewer,
        )

    async def test_explicit_stock_review_accepts_only_the_same_exact_reservation(self):
        with patch('uif.stokowski_trial_hosted_transport.bind_hosted_trial_sender') as sender:
            reserved = await self.reserve(self.observed)
            self.assertEqual(reserved.invocation, self.request.operation_id)
            self.assertEqual(reserved.route_id, self.route.route_id)
            self.assertIs(sender.call_args.kwargs['enrollment'], self.enrollment)
            self.assertEqual(sender.call_args.args[0].role, 'review')
            sender.reset_mock()
            for wrong in (
                replace(self.observed, classification='hard-quota'),
                replace(self.observed, fallback_disabled=False),
                replace(self.observed, expires_at=self.now - 1),
                replace(self.observed, openrouter_offer=replace(self.offer, role='assess')),
                replace(self.observed, openrouter_offer=replace(self.offer, endpoint_id='wrong-endpoint')),
                replace(self.observed, request=replace(self.request, author_account_sha256='0'*64)),
                replace(self.observed, request=replace(self.request, scope_sha256='0'*64)),
                replace(self.observed, request=replace(self.request, intent='reconcile')),
            ):
                with self.subTest(wrong=wrong):
                    self.assertIsNone(await self.reserve(wrong))
            sender.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'independently enrolled'):
            bind_ordinary_stock_reviewer_port(self.route, enrollment=object(), max_prompt_bytes=32768)
        with self.assertRaisesRegex(ValueError, 'independently enrolled'):
            bind_ordinary_stock_reviewer_port(replace(self.route, account_sha256='0'*64),
                                              enrollment=self.enrollment, max_prompt_bytes=32768)

    async def test_offer_evidence_requires_enrolled_account_epoch_and_read_only_role(self):
        row = {'model':self.offer.model, 'canonical':self.offer.canonical, 'endpoint_id':self.offer.endpoint_id,
               'provider_slug':self.offer.provider_slug, 'upstream':self.offer.upstream, 'role':'review',
               'same_key':True, 'zero_cap':True, 'credential_epoch_sha256':self.route.credential_epoch_sha256,
               'account_sha256':self.route.account_sha256, 'source_sha256':self.enrollment.source_sha256,
               'remaining':4, 'observed_at':self.now,
               'expires_at':self.now+30}
        account = AsyncMock(return_value=row)
        with patch('uif.stokowski_ordinary_openrouter.exact_openrouter_offers', return_value=(self.offer,)):
            adapter = ordinary_openrouter_adapter(self.route, catalogue=lambda: {}, account=account,
                                                   clock=lambda: self.now, reviewer_port=self.reviewer)
            current = adapter.project(await adapter.read(), self.request)
            self.assertEqual(current.classification, 'available')
            for change in ({'account_sha256':'0'*64}, {'credential_epoch_sha256':'0'*64},
                           {'source_sha256':'0'*64}, {'role':'assess'}):
                account.return_value = {**row, **change}
                self.assertIsNone(adapter.project(await adapter.read(), self.request))

    async def test_uncertain_original_retention_holds_before_any_hosted_send(self):
        with patch('uif.stokowski_trial_hosted_transport.bind_hosted_trial_sender'), \
             patch('uif.stokowski_ordinary_hosted_review_recovery.retain_ordinary_hosted_review',
                   side_effect=Hold('original_retention_unverified')) as retained:
            reserved = await self.reserve(self.observed)
            sender = AsyncMock()
            invoke = replace(reserved.invoke, sender=sender,
                             current=AsyncMock(return_value=SimpleNamespace(issue=self.issue, comments=[])))
            turn = TurnKey(self.issue.id, self.stage.stage, self.stage.run, self.stage.attempt,
                           self.request.operation_id, self.route.client, self.route.model)
            call = ModelCall(turn, self.stage, 'unused', None, None, AsyncMock())
            with patch('uif.stokowski_local_candidate_review.os.getuid', return_value=1000), \
                 patch('uif.stokowski_local_candidate_review._review_input', new=AsyncMock(return_value=({}, {}))):
                with self.assertRaisesRegex(Unavailable, 'original_retention_unverified'):
                    await invoke(call)
            self.assertEqual(retained.call_args.args, (call, self.reservation))
            self.assertIn('Disposable document change', retained.call_args.kwargs['prompt'])
            sender.assert_not_awaited()

    async def test_sender_rechecks_retained_original_after_metadata_with_the_same_claim(self):
        post = AsyncMock()
        owned = Mock(return_value=True)
        assert_core = AsyncMock()
        turn = TurnKey(self.issue.id, self.stage.stage, self.stage.run, self.stage.attempt,
                       self.request.operation_id, self.route.client, self.route.model)
        call = ModelCall(turn, self.stage, 'exact prompt', None, None, assert_core, owns_review_dispatch=owned)
        original = Mock(side_effect=[None, Hold('durable original changed')])

        async def worker(captured):
            await captured.assert_current()
            await AsyncMock()()  # Protected metadata I/O completes before the duplex challenge.
            await captured.assert_current()
            await post()

        with patch('uif.stokowski_trial_hosted_transport.bind_hosted_trial_sender', return_value=worker), \
             patch('uif.stokowski_ordinary_hosted_ports.native_review_context', new_callable=AsyncMock) as context, \
             patch('uif.stokowski_ordinary_hosted_review_recovery.assert_retained_ordinary_hosted_review', original):
            reserved = await self.reserve(self.observed)
            with self.assertRaisesRegex(Unavailable, 'lost the retained Core original'):
                await reserved.invoke.sender(call)
        post.assert_not_awaited()
        self.assertEqual(context.await_count, 2)
        self.assertEqual(assert_core.await_count, 2)
        self.assertEqual(owned.call_count, 4)
        self.assertEqual(original.call_count, 2)
        self.assertEqual(original.call_args.kwargs['prompt'], call.prompt)

    def test_catalogue_cannot_activate_an_unbound_reviewer(self):
        unbound = replace(self.route, route_id='unbound-review')
        old = Adapter(unbound, AsyncMock(), Mock())
        unaffected = Adapter(self.author, AsyncMock(), Mock())
        discovery = NormalProviderDiscovery((old, unaffected), clock=lambda: self.now, interval=30, timeout=5)
        metadata = object.__new__(OpenRouterCatalogueReader)
        composed = with_ordinary_openrouter_readers(discovery, metadata, (unbound, self.route),
                                                    reviewer_ports=(self.reviewer,), allowed_review_routes={self.route})
        self.assertEqual(tuple(adapter.route for adapter in composed.adapters), (self.author, self.route))
        self.assertIs(composed.adapters[0], unaffected)
        old.read.assert_not_awaited()

    def test_existing_same_key_reviewer_can_carry_exact_role_enrollment(self):
        author = replace(self.route, route_id='existing-openrouter-author',
                         model='fixture/existing-author:free', roles=frozenset({'author'}))
        detached = bind_ordinary_reviewer_port(self.route, shared_key_author=author, max_prompt_bytes=32768)
        bound = bind_ordinary_reviewer_port(self.route, shared_key_author=author, max_prompt_bytes=32768,
                                            enrollment=self.enrollment)
        self.assertIsNone(detached.enrollment)
        self.assertIs(bound.enrollment, self.enrollment)
        with self.assertRaisesRegex(ValueError, 'enrolled ordinary hosted reviewer'):
            bind_ordinary_reviewer_port(self.route, shared_key_author=self.author, max_prompt_bytes=32768,
                                        enrollment=self.enrollment)
