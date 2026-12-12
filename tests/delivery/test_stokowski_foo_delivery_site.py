from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.native_model_adapter import Unavailable
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_foo_delivery_site import (
    FooDeliveryPorts, FooGitPublisher, FooIndependentReviewer,
    FooDynamicReviewer,
    bind_foo_git_publisher, bind_foo_independent_reviewer, compose_foo_delivery_release,
)
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_native_git_publisher import NativeGitPublisherSender
from uif.stokowski_native_provider_runner import NativeStage, NativeStagePolicy
from uif.stokowski_native_provider_runner import NativeIssueObservation, NativeReviewReservation
from uif.stokowski_hosted_readonly import HostedReadOnlySender
from uif.stokowski_local_candidate_review import LocalCandidateReview
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from uif.stokowski_provider_observer import OwnerProviderRequest
from uif.provider_pool import select_route


class FooDeliverySiteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.route = ProviderRoute(
            'protected-github', 'github', 'github', 'protected-native-git',
            'a'*64, 'b'*64, 'c'*64, 'd'*64, '00000000-0000-0000-0000-000000000001',
            '00000000-0000-0000-0000-000000000002', 'maldous/uif', frozenset({'publish'}),
        )
        self.adapter = Adapter(self.route, AsyncMock(), lambda *_: None)
        self.publisher = FooGitPublisher(self.adapter, object(), object(), AsyncMock())
        self.owner = OrdinaryRouteOwner(Path('/workspaces'), self.route.workspace_id, self.route.project_id, 'maldous/uif',
                                        'a'*40, (), frozenset({'author', 'publish'}))
        self.discovery = NormalProviderDiscovery((), clock=lambda:10, interval=30, timeout=2)
        self.base = MixedRoutingRelease(self.discovery, self.owner)
        self.stage = NativeStage('00000000-0000-0000-0000-000000000003', 'UIF-1', 'publish', 'publish', 1, 0, 'e'*64,
                                 'plan', Path('/workspaces/UIF-1'))
        self.operation = 'f'*32

    def choice(self, operation=None, stage=None):
        stage = stage or self.stage
        request = PoolRequest(LinearKey(self.route.workspace_id, self.route.project_id, stage.issue_id), 'maldous/uif',
                              'a'*64, stage.scope_sha256, operation or self.operation,
                              'ordinary-software', stage.role, 'new', (self.route.route_id,))
        observed = RouteAvailability(self.route, request, 'available', 10, 20, 'a'*64, True, True, True)
        return PoolSelection(self.route, observed, None)

    async def test_publisher_mount_is_independent_of_author_and_keeps_existing_owner(self):
        publish = AsyncMock()
        with patch('uif.stokowski_foo_delivery_site.build_native_uif_github_publisher', return_value=publish):
            mounted = compose_foo_delivery_release(self.base, object(), FooDeliveryPorts(publisher=self.publisher))
        self.assertIsNone(mounted.ordinary_author)
        self.assertIsNone(mounted.composition)
        self.assertEqual(mounted.observe_owner.routes, (self.route,))
        self.assertEqual(mounted.observe_owner.native_roles, frozenset({'author'}))
        self.assertEqual(mounted.discovery.adapters, (self.adapter,))
        self.assertEqual(self.base.discovery.adapters, ())
        self.assertEqual(self.base.observe_owner.routes, ())
        publish.assert_not_awaited()

    async def test_selected_delivery_registers_refill_after_terminal_install_only(self):
        from uif.stokowski_foo_refill import FooReleaseRefill
        from uif.stokowski_native_terminal_settlement import ProtectedNativeTerminalPort

        callbacks = []
        terminal = ProtectedNativeTerminalPort("UIF", "maldous/uif", AsyncMock(), AsyncMock())
        ports = FooReleaseRefill(
            remote=SimpleNamespace(historical_release_request=Mock(), observe_release_in_realm=Mock()),
            read_retained=AsyncMock(return_value=None), observe_refresh=AsyncMock(),
            refresh_source=AsyncMock(), select_standing_source=AsyncMock(), can_refill=lambda: True,
            request_refill=Mock(return_value=True), subscribe_release=callbacks.append,
        )
        base = replace(self.base, native_managed_projects=frozenset({"UIF"}),
                       native_stage_policies={"publish": NativeStagePolicy("publish")})
        with self.assertRaisesRegex(ValueError, "terminal owner"):
            bind_mixed_routing(replace(base, delivery_ports=FooDeliveryPorts(refill=ports)))
        self.assertEqual(callbacks, [])
        bound = bind_mixed_routing(replace(base, delivery_ports=FooDeliveryPorts(terminal=terminal, refill=ports)))
        self.assertEqual(callbacks, [])
        targets = 'uif.stokowski_native_terminal_settlement.install_native_terminal_settlement'
        with patch('uif.stokowski_mixed_routing.install_provider_roster'), patch(
                'uif.stokowski_mixed_routing.install_prepared_author'), patch(targets) as install:
            install.side_effect = ValueError("terminal mount failed")
            with self.assertRaisesRegex(ValueError, "terminal mount failed"):
                bound(SimpleNamespace(Orchestrator=object()), object())
            self.assertEqual(callbacks, [])
            install.side_effect = None
            bound(SimpleNamespace(Orchestrator=object()), object())
        self.assertEqual(len(callbacks), 1)
        self.assertFalse(await callbacks[0]("c"*64))
        ports.read_retained.assert_awaited_once_with("c"*64)
        ports.refresh_source.assert_not_called()
        ports.request_refill.assert_not_called()

    async def test_conflicting_or_foreign_route_cannot_replace_existing_routing(self):
        for base, port in [
            (replace(self.base, observe_owner=replace(self.owner, routes=(self.route,))), self.publisher),
            (self.base, replace(self.publisher, adapter=replace(self.adapter,
                route=replace(self.route, project_id='other-project')))),
        ]:
            with self.subTest(base=base), patch(
                'uif.stokowski_foo_delivery_site.build_native_uif_github_publisher', return_value=AsyncMock(),
            ):
                with self.assertRaisesRegex(ValueError, 'conflicts'):
                    compose_foo_delivery_release(base, object(), FooDeliveryPorts(publisher=port))

    async def test_publisher_requires_core_original_operation_before_reservation(self):
        publication = object()
        registered = SimpleNamespace(operation=self.operation)
        with patch('uif.stokowski_foo_delivery_site.build_native_uif_github_publisher', return_value=AsyncMock()), \
                patch('uif.stokowski_foo_delivery_site.register_native_git_publication', return_value=registered):
            reserve = bind_foo_git_publisher(publication, self.publisher)
            self.assertIsNone(await reserve(self.stage, self.choice('0'*32)))
            selected = await reserve(self.stage, self.choice())
        self.assertIs(type(selected.invoke), NativeGitPublisherSender)
        self.assertEqual(selected.invocation, self.operation)
        self.assertEqual(selected.selected_route, self.route)

    async def test_undeclared_reviewer_sender_refuses_before_any_model_call(self):
        route = replace(self.route, route_id='review', roles=frozenset({'review'}))
        sender = AsyncMock()
        port = FooIndependentReviewer(replace(self.adapter, route=route),
                                      AsyncMock(return_value=sender), AsyncMock())
        reserve = bind_foo_independent_reviewer(object(), port)
        stage = replace(self.stage, stage='review-alias', role='review')
        self.route = route
        # A missing exact Core review reservation cannot become a free-standing
        # review, even when the role is mapped by the enclosing release.
        self.assertIsNone(await reserve(stage, self.choice(stage=stage)))
        sender.assert_not_awaited()

    async def test_hosted_reviewer_preserves_exact_core_reservation(self):
        route = replace(self.route, route_id='review', roles=frozenset({'review'}))
        self.route = route
        stage = replace(self.stage, stage='review-alias', role='review')
        choice = self.choice(stage=stage)
        review = NativeReviewReservation(stage,
            NativeIssueObservation(stage.issue_id, 'UIF-1', 'Active', 'Title', None),
            b'{}', b'[]', b'{}', b'{}', 'a'*64, AsyncMock())

        class Recipient:
            pass

        recipient = Recipient()
        recipient.route = replace(route, route_id='wrong-review')
        sender, author = AsyncMock(), AsyncMock(return_value=object())
        port = FooIndependentReviewer(replace(self.adapter, route=route), sender, author,
                                      read_hosted_reviewer=lambda *_: recipient)
        publication = object()
        reserve = bind_foo_independent_reviewer(publication, port)
        module = 'uif.stokowski_ordinary_hosted_ports'
        with patch(module + '.OrdinaryStockReviewerPort', Recipient), patch(
            module + '.reserve_ordinary_stock_openrouter_review', new_callable=AsyncMock,
        ) as register:
            self.assertIsNone(await reserve(stage, choice, review))
            register.assert_not_awaited()
            author.assert_not_awaited()

            recipient.route = route
            register.return_value = None
            self.assertIsNone(await reserve(stage, choice, review))
            register.assert_awaited_once_with(stage, choice, review,
                publication=publication, author_port=author.return_value, reviewer=recipient)
            author.assert_awaited_once_with(stage, review)
            sender.assert_not_awaited()

    async def test_release_mount_passes_explicit_stage_policy_to_existing_runner(self):
        policy = {'publish':NativeStagePolicy('publish')}
        configured = replace(self.base, native_stage_policies=policy)
        with patch('uif.stokowski_mixed_routing.install_provider_roster') as install, \
                patch('uif.stokowski_mixed_routing.install_prepared_author'):
            bind_mixed_routing(configured)(object(), object())
        self.assertIs(install.call_args.kwargs['stage_policies'], policy)

    async def test_actual_mixed_binder_mounts_publisher_and_alias_review_without_author(self):
        route = replace(self.route, route_id='hosted-review', provider='cloudflare', client='workers-ai',
                        model='review-model', account_sha256='9'*64, roles=frozenset({'review'}))
        sender = HostedReadOnlySender(route, 'review', AsyncMock())
        reviewer = FooIndependentReviewer(replace(self.adapter, route=route),
                                          AsyncMock(return_value=sender), AsyncMock())
        policy = {'review-alias':NativeStagePolicy('review'), 'publish':NativeStagePolicy('publish')}
        mounted = replace(self.base, delivery_ports=FooDeliveryPorts((reviewer,), self.publisher),
                          native_stage_policies=policy)
        with patch('uif.stokowski_foo_delivery_site.build_native_uif_github_publisher', return_value=AsyncMock()), \
                patch('uif.stokowski_mixed_routing.install_provider_roster') as install, \
                patch('uif.stokowski_mixed_routing.install_prepared_author'):
            bind_mixed_routing(mounted)(object(), object())
        reserve = install.call_args.args[4]
        author = replace(route, route_id='original-author', provider='cloudflare', client='workers-ai',
                         model='original-author-model', account_sha256='8'*64, roles=frozenset({'author'}))
        stage = replace(self.stage, stage='review-alias', role='review')
        self.route = route
        choice = self.choice(stage=stage)
        choice = replace(choice, observation=replace(choice.observation,
            request=replace(choice.observation.request, author_account_sha256=author.account_sha256,
                            author_model=author.model)))
        original = {
            'route_id':author.route_id, 'provider':author.provider, 'client':author.client, 'model':author.model,
            'client_build_sha256':author.client_build_sha256, 'account_sha256':author.account_sha256,
            'credential_epoch_sha256':author.credential_epoch_sha256,
            'adapter_route_sha256':author.adapter_route_sha256, 'workspace_id':author.workspace_id,
            'project_id':author.project_id, 'repository':author.repository, 'roles':['author'],
        }
        retained = json.dumps({'provider_receipt':{
            'selected_route':original, 'route_id':author.route_id, 'client':author.client,
            'model':author.model, 'role':'author',
        }}).encode()
        review = NativeReviewReservation(stage, NativeIssueObservation(stage.issue_id,'UIF-1','In Progress','Title',None),
            b'{}',b'[]',b'{}',retained,'a'*64,AsyncMock())
        selected_review = await reserve(stage,choice,review)
        self.assertIs(type(selected_review.invoke),LocalCandidateReview)
        self.assertEqual(selected_review.stage.stage,'review-alias')
        self.route = self.publisher.adapter.route
        with patch('uif.stokowski_foo_delivery_site.register_native_git_publication',
                   return_value=SimpleNamespace(operation=self.operation)):
            selected_publish = await reserve(self.stage,self.choice())
        self.assertIs(type(selected_publish.invoke),NativeGitPublisherSender)
        self.assertIs(install.call_args.kwargs['stage_policies'],policy)
        sender.invoke.assert_not_awaited()

    async def test_dynamic_review_membership_add_drop_return_preserves_reserved_original(self):
        now = [10]
        route = replace(self.route, route_id='dynamic-review-model', provider='cloudflare', client='workers-ai',
                        model='independent-model', account_sha256='9'*64, roles=frozenset({'review'}))
        enrollment = ProviderEnrollment(route.provider, route.client, route.client_build_sha256,
            route.account_sha256, route.credential_epoch_sha256, route.workspace_id,
            route.project_id, route.repository, frozenset({'review'}))
        rows = [()]
        roster = QualifiedModelRoster(clock=lambda:now[0])
        discovery = NormalProviderDiscovery((), clock=lambda:now[0], interval=30, timeout=2)

        def project(evidence, request):
            return RouteAvailability(evidence, request, 'available', now[0], now[0]+20,
                                     'a'*64, True, True, True)

        read_sender = AsyncMock(side_effect=lambda stage, choice:
            HostedReadOnlySender(choice.route, 'review', AsyncMock()))
        source = FooDynamicReviewer(enrollment, AsyncMock(side_effect=lambda:rows[0]), project,
                                    read_sender, AsyncMock())
        base = replace(self.base, discovery=discovery, model_roster=roster,
                       authorize_dynamic_routes=AsyncMock(side_effect=lambda _,stage,routes:routes))
        mounted = compose_foo_delivery_release(base, object(), FooDeliveryPorts(reviewer_sources=(source,)))
        diagnostic = mounted.discovery.diagnostics[0]
        stage = replace(self.stage, stage='review-alias', role='review')
        self.route = route
        request = replace(self.choice(stage=stage).observation.request,
                          author_account_sha256='8'*64,author_model='original-author')

        async def owner(stage, routes):
            return OwnerProviderRequest(stage, replace(request,route_ids=tuple(r.route_id for r in routes)),
                                        routes,False,False)

        observe = roster.bind_observer(owner)
        await diagnostic.read()
        self.assertEqual((await observe(stage)).routes,())
        now[0] += 1
        rows[0] = (QualifiedModel(route,route,now[0]+20),)
        await diagnostic.read()
        snapshot = await observe(stage)
        selected = select_route(snapshot.request,routes=snapshot.routes,observations=snapshot.observations,
                                now=now[0],owner_paused=False,pending_original=False,
                                registered_clients=snapshot.registered_clients)
        self.assertEqual(selected.route,route)
        # The real reservation retains the complete immutable Core review input.
        review = NativeReviewReservation(stage,NativeIssueObservation(stage.issue_id,'UIF-1','Active','Title',None),
                                         b'{}',b'[]',b'{}',b'{}','a'*64,AsyncMock())
        original = await roster.reserve(stage,selected,review)
        self.assertEqual(original.invocation,self.operation)
        now[0] += 1
        rows[0] = ()
        await diagnostic.read()
        self.assertEqual((await observe(stage)).routes,())
        self.assertIsNone(await roster.reserve(stage,selected,review))
        self.assertEqual(original.invocation,self.operation)
        self.assertEqual(original.selected_route,route)
        now[0] += 1
        rows[0] = (QualifiedModel(route,route,now[0]+20),)
        await diagnostic.read()
        self.assertEqual((await observe(stage)).routes,(route,))
        # The same current model is still ineligible to review its own author.
        request = replace(request,author_account_sha256=route.account_sha256,author_model=route.model)
        snapshot = await observe(stage)
        denied = select_route(snapshot.request,routes=snapshot.routes,observations=snapshot.observations,
                              now=now[0],owner_paused=False,pending_original=False,
                              registered_clients=snapshot.registered_clients)
        self.assertIsNone(denied.route)
        read_sender.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
