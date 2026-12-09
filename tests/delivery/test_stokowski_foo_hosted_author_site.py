from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import digest
from uif.native_model_adapter import TurnKey, Unavailable
from uif.openai_quota_admission import ApiCreditEvidence, ApiRoute
from uif.provider_discovery import NormalProviderDiscovery
from uif.provider_pool import (
    IncludedResponsesGrant, IncludedResponsesRequest, PoolRequest, PoolSelection, ProviderRoute, RouteAvailability,
    responses_request_binding,
)
from uif.quota_handoff import LinearKey
from uif.stokowski_author_work_shape import BOUNDED_TEXT_EDIT, GENERAL_CODING
from uif.stokowski_cloudflare.account_admission import FreeRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from uif.stokowski_foo_author_roster_site import compose_foo_author_sender_ports
from uif.stokowski_foo_hosted_author_site import FooHostedAuthorOwner, hosted_author_release_ports
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_openai_responses_author import OpenAIResponsesAuthorSender
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_openai_responses_sender import ResponsesRequest
from uif.stokowski_workers_ai_author import WorkersAIWritableSender, bind_workers_ai_text_editor


W = "a0f493a0-b39f-4eaf-a9b4-ed11debdf98c"
P = "afb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
I = "aadab0c6-a2a9-4c58-82b6-229e9b6e093f"


class FooHostedAuthorSiteTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 100.0
        self.clock = lambda: self.now
        self.roster = QualifiedModelRoster(clock=self.clock)
        self.stage = NativeStage(I, "UIF-42", "investigate", "author", 1, 0,
                                 "a" * 64, "workspace-write", Path("/native/UIF-42"))
        self.base = MixedRoutingRelease(
            NormalProviderDiscovery((), clock=self.clock, interval=10, timeout=5),
            OrdinaryRouteOwner(Path("/native"), W, P, "maldous/uif", "a" * 40, ()),
            model_roster=self.roster,
        )
        self.core_check = AsyncMock()
        self.grant_check = AsyncMock(return_value=True)
        self.read_sender = AsyncMock()
        self.project = Mock(side_effect=lambda route, request: self.observed(
            route, request, None
        ))
        self.direct = FreeRoute("b" * 32, "@cf/openai/gpt-oss-20b", None, "e" * 64)
        self.route = ProviderRoute(
            "workers-author", "cloudflare", "workers-ai", self.direct.model, "c" * 64,
            digest({"account_id": self.direct.account_id}), "e" * 64, digest(asdict(self.direct)),
            W, P, "maldous/uif", frozenset({"author"}),
        )
        self.instant = datetime.fromtimestamp(self.now, timezone.utc)
        self.request = PoolRequest(LinearKey(W, P, I), "maldous/uif", "a" * 64, "a" * 64,
                                   "a" * 32, "ordinary-software", "author", "new", (self.route.route_id,))
        self.read = AsyncMock(return_value=(QualifiedModel(self.route, self.route, 120),))

    def observed(self, route, request, grant):
        return RouteAvailability(route, request, "available", 100, 120, "d" * 64, True, True, True, grant)

    @staticmethod
    def enrollment(route):
        return ProviderEnrollment(route.provider, route.client, route.client_build_sha256, route.account_sha256,
                                  route.credential_epoch_sha256, route.workspace_id, route.project_id,
                                  route.repository, route.roles)

    def mount(self, route, capabilities=None):
        owner = FooHostedAuthorOwner(self.enrollment(route), self.read, self.project, self.read_sender,
                                     self.grant_check, lambda *_: route, capabilities)
        prepare, _ = compose_foo_author_sender_ports((hosted_author_release_ports(owner),))
        site = prepare(self.base, None)
        return site, self.roster.enrolled_sources()[-1]

    async def test_workers_mount_refresh_and_select_do_not_dispatch(self):
        self.read_sender.return_value = WorkersAIWritableSender(
            self.direct, self.route, self.instant + timedelta(seconds=9), None,
            Mock(), bind_workers_ai_text_editor(self.route, self.direct), AsyncMock(), 1024,
        )
        site, source = self.mount(self.route)
        self.read.assert_not_called()
        self.read_sender.assert_not_called()
        self.assertEqual(await site.discovery.diagnostics[-1].read(), {"qualified_models": 1})
        observation = self.observed(self.route, self.request, None)
        choice = PoolSelection(self.route, observation, None)
        reserved = await self.roster.reserve(self.stage, choice)
        self.assertEqual((reserved.selected_route, reserved.invocation), (self.route, self.request.operation_id))
        self.grant_check.assert_not_called()
        sender = self.read_sender.return_value
        sender.reserve.assert_not_called()

        # With a distinct credential epoch, no handler can be returned for this route.
        self.read_sender.return_value = replace(sender, route=replace(self.direct, credential_epoch_sha256="d" * 64))
        self.assertIsNone(await source.reserve(self.stage, choice, None))
        # There is also no dispatch if the protected grant changes after reserve.
        self.grant_check.return_value = False
        turn = TurnKey(I, "investigate", 1, 0, self.request.operation_id, self.route.client, self.route.model)
        with self.assertRaises(Unavailable):
            await reserved.invoke(ModelCall(turn, self.stage, "fixture", None, None, self.core_check))
        sender.reserve.assert_not_called()

    async def test_hosted_sender_never_claims_general_coding_from_model_metadata(self):
        claim = Mock(return_value=frozenset({GENERAL_CODING, "provider-feature"}))
        _, source = self.mount(self.route, capabilities=claim)
        self.assertEqual(source.capabilities(self.route, self.request),
                         frozenset({BOUNDED_TEXT_EDIT, "provider-feature"}))
        claim.assert_called_once_with(self.route, self.request)
        claim.return_value = (GENERAL_CODING,)
        self.assertIsNone(source.capabilities(self.route, self.request))

    async def test_role_or_scope_confused_snapshot_is_not_published(self):
        site, source = self.mount(self.route)
        forged = replace(self.route, roles=frozenset({"assess"}))
        self.read.return_value = (QualifiedModel(forged, forged, 120),)
        self.assertIsNone(await site.discovery.diagnostics[-1].read())
        self.assertEqual(self.roster._current(), {})
        self.assertIsNone(source.project(self.route, replace(self.request, role="assess")))
        self.assertIsNone(source.project(self.route, replace(self.request, intent="retry")))
        self.project.assert_not_called()

    async def test_responses_requires_exact_author_owner_and_quote(self):
        api = ApiRoute("org", "owner-project", "e" * 64, "fixture-model", "responses.create")
        route = replace(self.route, route_id="openai-author", provider="openai-responses", client="responses",
                        model=api.model, account_sha256=digest({"organization": api.organization}),
                        adapter_route_sha256=digest(asdict(api)))
        site, source = self.mount(route)
        deadline = self.instant + timedelta(seconds=8)
        self.read_sender.return_value = OpenAIResponsesAuthorSender(
            route, api, "owned.py", deadline, 100, AsyncMock(), Mock(),
        )
        quote = IncludedResponsesRequest(True, sha256(b"quoted payload").hexdigest(), deadline.timestamp(), 1)
        request = replace(self.request, responses=quote, route_ids=(route.route_id,))
        observation = self.observed(route, request, None)
        self.assertIsNone(await source.reserve(self.stage, PoolSelection(route, observation, None), None))
        credit = ApiCreditEvidence(api, self.instant, self.instant + timedelta(seconds=20),
                                   self.instant + timedelta(seconds=30), 1000, 900, True, True, True)
        grant = IncludedResponsesGrant(api, credit, "d" * 64, responses_request_binding(request, route), 0)
        observation = replace(observation, responses_grant=grant)
        choice = PoolSelection(route, observation, None)
        reserved = await source.reserve(self.stage, choice, None)
        self.assertEqual(reserved.selected_route, route)
        turn = TurnKey(I, "investigate", 1, 0, request.operation_id, route.client, route.model)

        async def propose_wrong_payload(sender, call):
            async with sender.reserve_author(ResponsesRequest(call.turn, api, deadline, b"not the quote")):
                self.fail("A mismatched payload reached reservation")

        with patch.object(OpenAIResponsesAuthorSender, "__call__", propose_wrong_payload):
            with self.assertRaisesRegex(Unavailable, "differs from the included quote"):
                await reserved.invoke(ModelCall(turn, self.stage, "fixture", None, None, self.core_check))
        self.read_sender.return_value.reserve_author.assert_not_called()
        self.read_sender.return_value = replace(self.read_sender.return_value, api_route=replace(api, project="assess"))
        self.assertIsNone(await source.reserve(self.stage, choice, None))
        self.assertEqual(len(site.discovery.diagnostics), 1)
