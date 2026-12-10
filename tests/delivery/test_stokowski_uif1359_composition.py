import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from uif.native_model_adapter import OpenCodeProcess, OpenCodeTransport, TurnKey, Unavailable, UnconfirmedTurn
from uif.opencode_admission import FreeEvidence, Route
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.handoff_store import digest
from uif.stokowski_llamacpp_sender import LlamaCppSender
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority, encode_native_author_receipt
from uif.stokowski_native_provider_runner import (
    ModelCall, NativeIssueObservation, NativeReviewReservation, NativeStage,
    ProviderSnapshot, provider_pool_reserver,
)
from uif.stokowski_uif1359_composition import (
    EnrolledAuthorLineage,
    LocalReviewerPort,
    OpenRouterAuthorPort,
    ProtectedPublisherPort,
    UIF1359CompositionPorts,
    install_uif1359_provider_composition,
    reserve_uif1359_sender,
    native_review_context,
)

_PINNED_CORE = Path("/opt/uif-stokowski/native-core-20261113-a1/python")


class UIF1359CompositionTests(unittest.IsolatedAsyncioTestCase):
    issue_id = "00000000-0000-0000-0000-000000000003"
    workspace_id = "00000000-0000-0000-0000-000000000001"
    project_id = "00000000-0000-0000-0000-000000000002"
    scope = "a" * 64
    operation = "1" * 32
    model = "baidu/ernie-5.5-flash-preview:free"
    historical_generation = "baidu/ernie-5.5-flash-preview-20261110:free"

    def setUp(self):
        self.now = datetime(2026, 12, 4, tzinfo=UTC)
        self.adapter_route = {
            "schema": "uif.openrouter-author-route/1", "provider": "openrouter",
            "upstream": "baidu", "endpoint": "https://openrouter.ai/api/v1/chat/completions",
            "submitted_model": "baidu/ernie-5.5-flash-preview:free",
            "historical_resolved_model": self.historical_generation, "provider_id": "openrouter-baidu",
            "configuration_sha256": "a" * 64,
        }
        self.author_route = ProviderRoute(
            "openrouter-baidu-author", "openrouter", "opencode", self.model,
            "b" * 64, digest({"provider": "openrouter", "account": "openrouter-account"}),
            "d" * 64, digest(self.adapter_route),
            self.workspace_id, self.project_id, "maldous/uif", frozenset({"author"}),
        )
        self.review_route = ProviderRoute(
            "local-independent-review", "local-review", "llama.cpp", "qwen3-review",
            "f" * 64, "1" * 64, "2" * 64, "3" * 64,
            self.workspace_id, self.project_id, "maldous/uif", frozenset({"review"}),
        )
        self.publisher_route = ProviderRoute(
            "protected-github", "github", "github", "protected-native-git",
            "5" * 64, "6" * 64, "7" * 64, "8" * 64,
            self.workspace_id, self.project_id, "maldous/uif", frozenset({"publish"}),
        )
        self.source_free_route = replace(
            self.publisher_route, route_id="native-source-free", provider="native",
            client="native", model="source-free-publication",
        )
        self.admission_route = Route(
            "openrouter", self.model, "b" * 64, "openrouter-account", "baidu",
        )
        self.transport = OpenCodeTransport(
            "/opt/opencode/opencode", "b" * 64, "a" * 64, "openrouter", self.model,
            "https://openrouter.ai/api/v1/chat/completions", 60, "openrouter-baidu",
            "openrouter-account", 128,
        )

    def _choice(self, route, role, *, author_account=None, source=None, scope=None,
                operation=None):
        request = PoolRequest(
            LinearKey(self.workspace_id, self.project_id, self.issue_id), "maldous/uif",
            source or self.scope, scope or self.scope, operation or self.operation, "ordinary-software", role, "new",
            (route.route_id,), author_account_sha256=author_account,
        )
        now = self.now.timestamp()
        availability = RouteAvailability(route, request, "available", now, now + 10, "9" * 64,
                                         True, True, True)
        return PoolSelection(route, availability, None)

    async def _pooled(self, stage, choice, publication, ports, review=None):
        observation = choice.observation
        # Only the exact fixture route is registered. The real pool validates
        # scope, observation freshness, route identity and account separation.
        snapshot = ProviderSnapshot(
            observation.request, (choice.route,), (observation,),
            {choice.route.provider: choice.route.client}, self.now.timestamp(), False, False,
        )

        async def reserve_route(selected_stage, selected_choice, selected_review=None):
            return await reserve_uif1359_sender(
                selected_stage, selected_choice, selected_review, publication=publication, ports=ports,
            )

        other_role = AsyncMock(side_effect=AssertionError("Unexpected legacy model fallback"))
        reserve = provider_pool_reserver(
            AsyncMock(return_value=snapshot), reserve_route, other_role,
            pooled_lifecycle_roles=("publish",),
        )
        sender = await (reserve(stage, review) if review else reserve(stage))
        other_role.assert_not_awaited()
        return sender

    def _stage(self, name, role, mode):
        return NativeStage(self.issue_id, "UIF-1359", name, role, 4, 0, self.scope,
                           mode, Path("/tmp/uif1359-fixture"))

    def _ports(self, execute, sender=None):
        evidence = FreeEvidence(
            self.admission_route, self.now, self.now + timedelta(seconds=30), True, True,
        )
        sender = sender or LlamaCppSender("127.0.0.1", 1, self.review_route.model,
                                          "review", 64, 1)
        return UIF1359CompositionPorts(
            OpenRouterAuthorPort(self.author_route, self.admission_route, AsyncMock(return_value=evidence),
                                 lambda: self.now,
                                 "b" * 64, "a" * 64, self.transport, execute, 128,
                                 self.adapter_route["submitted_model"], self.adapter_route["historical_resolved_model"],
                                 self.adapter_route),
            LocalReviewerPort(self.review_route, sender, 8192),
            ProtectedPublisherPort(self.publisher_route, AsyncMock()), self.source_free_route,
        )

    async def test_ordinary_author_only_mount_uses_exact_protected_relay_without_other_roles(self):
        from unittest.mock import Mock
        from uif import stokowski_mixed_routing as mixed
        from uif.openrouter_catalogue import OpenRouterCatalogueReader
        from uif.provider_discovery import NormalProviderDiscovery
        from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
        from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
        from uif.stokowski_trial_core_binding import OrdinaryCoreAuthorScope
        from uif.stokowski_trial_openrouter_readback import KEY_SHA256

        root = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
        route = replace(self.author_route, credential_epoch_sha256=KEY_SHA256)
        port = replace(self._ports(AsyncMock(side_effect=AssertionError("Ambient author sender"))).author, route=route)
        scope = OrdinaryCoreAuthorScope(
            root / "UIF-1359", self.issue_id, "UIF-1359", self.scope,
            route.route_id, ("src/file.py",), 1000, route,
        )
        clock = lambda: self.now.timestamp()
        owner = OrdinaryRouteOwner(root, route.workspace_id, route.project_id, route.repository,
                                   "a" * 40, (), frozenset({"assess", "author", "review", "publish"}))
        existing = mixed.MixedRoutingRelease(
            NormalProviderDiscovery((), clock=clock, interval=30, timeout=5), owner,
            openrouter_catalogue=OpenRouterCatalogueReader(clock=clock, planner=ProviderCatalogueRefresh("openrouter", 1800)),
        )
        release = mixed.enroll_foo_openrouter_author(existing, scope=scope, port=port)
        self.assertEqual(existing.observe_owner.routes, ())
        self.assertIs(release.openrouter_catalogue, existing.openrouter_catalogue)
        self.assertIs(release.discovery, existing.discovery)
        self.assertEqual(release.observe_owner.native_roles, frozenset({"assess", "review", "publish"}))
        publication = Mock()
        orchestrator = Mock()
        with patch.object(mixed, "install_provider_roster") as roster, \
             patch.object(mixed, "retain_trial_original") as retain, \
             patch.object(mixed, "bind_trial_publisher_custody") as publish, \
             patch.object(mixed, "bind_ordinary_reviewer_port") as review, \
             patch.object(mixed, "install_prepared_author") as prepare:
            mixed.bind_mixed_routing(release)(orchestrator, publication)
            roster.assert_called_once()
            _, _, discovery, _, reserve, _ = roster.call_args.args
            self.assertEqual(tuple(adapter.route for adapter in discovery.adapters), (route,))
            retain.assert_called_once_with(orchestrator, publication, issue_id=self.issue_id,
                                           workspace=scope.workspace, scope=self.scope, route=route, ordinary=True)
            prepare.assert_called_once()
            publish.assert_not_called()
            review.assert_not_called()

        stage = replace(self._stage("investigate", "author", "workspace-write"), workspace=scope.workspace)
        offer = ExactOpenRouterOffer(
            route.model, route.model.removesuffix(":free"), "baidu", "baidu", "baidu-free", "author",
            "a" * 64, clock(), clock() + 10,
        )
        choice = self._choice(route, "author")
        choice = replace(choice, observation=replace(choice.observation, openrouter_offer=offer))
        for invalid in (
            replace(stage, permission_mode="plan"), replace(stage, scope_sha256="c" * 64),
            replace(stage, workspace=root / "UIF-1360"),
        ):
            self.assertIsNone(await reserve(invalid, choice))
        wrong = replace(choice, observation=replace(choice.observation, openrouter_offer=replace(offer, provider_slug="another")))
        self.assertIsNone(await reserve(stage, wrong))
        port.evidence_for.assert_not_awaited()
        sender = await reserve(stage, choice)
        self.assertEqual(sender.stage, stage)
        self.assertIsNotNone(sender.invoke)
        port.execute.assert_not_awaited()

    async def test_exact_baidu_author_uses_one_injected_opencode_turn(self):
        stage = self._stage("investigate", "author", "plan")
        execute = AsyncMock(return_value=_opencode_receipt("exact result", session="session"))
        ports = self._ports(execute)
        authority = AsyncMock(side_effect=AssertionError("plan cannot ask for writable custody"))
        ports = replace(ports, author=replace(ports.author, source_authority=authority,
                                              writable_stage=replace(stage, run=stage.run + 1)))
        sender = await reserve_uif1359_sender(
            stage, self._choice(self.author_route, "author"), None,
            publication=object(), ports=ports,
        )
        current = AsyncMock()
        turn = TurnKey(self.issue_id, "investigate", 4, 0, self.operation, "opencode", self.model)
        result = await sender.invoke(ModelCall(turn, stage, "fixture prompt", None, None, current))
        self.assertEqual((result.session_id, result.text), ("session", "exact result"))
        authority.assert_not_awaited()
        execute.assert_awaited_once()
        current.assert_awaited_once()
        command = execute.await_args.args[0]
        self.assertEqual(command.provider, "openrouter")
        self.assertEqual(command.model, self.model)
        self.assertEqual(command.endpoint, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(command.argv[5:7], ("--model", "openrouter-baidu/" + self.model))

    async def test_writable_author_without_source_custody_does_not_reserve(self):
        stage = self._stage("investigate", "author", "auto")
        execute = AsyncMock()
        sender = await reserve_uif1359_sender(
            stage, self._choice(self.author_route, "author"), None,
            publication=object(), ports=self._ports(execute),
        )
        self.assertIsNone(sender)
        execute.assert_not_awaited()

    async def test_started_author_failure_is_not_retried_or_replaced(self):
        stage = self._stage("investigate", "author", "plan")
        execute = AsyncMock(return_value=OpenCodeProcess(True, 1, ""))
        sender = await reserve_uif1359_sender(
            stage, self._choice(self.author_route, "author"), None,
            publication=object(), ports=self._ports(execute),
        )
        call = ModelCall(
            TurnKey(self.issue_id, "investigate", 4, 0, self.operation, "opencode", self.model),
            stage, "fixture prompt", None, None, AsyncMock(),
        )
        with self.assertRaises(UnconfirmedTurn):
            await sender.invoke(call)
        execute.assert_awaited_once()

    async def test_author_availability_can_refresh_for_a_later_reservation(self):
        stage = self._stage("investigate", "author", "plan")
        choice = self._choice(self.author_route, "author")
        stale = FreeEvidence(self.admission_route, self.now - timedelta(seconds=45),
                             self.now - timedelta(seconds=1), True, True)
        fresh = FreeEvidence(self.admission_route, self.now, self.now + timedelta(seconds=30), True, True)
        execute = AsyncMock(return_value=_opencode_receipt("fresh result"))
        ports = self._ports(execute)
        issuer = AsyncMock(side_effect=[stale, fresh])
        ports = replace(ports, author=replace(ports.author, evidence_for=issuer))
        self.assertIsNone(await self._pooled(stage, choice, object(), ports))
        execute.assert_not_awaited()
        sender = await self._pooled(stage, choice, object(), ports)
        self.assertEqual([call.args for call in issuer.await_args_list], [(choice.observation,)] * 2)
        turn = TurnKey(self.issue_id, "investigate", 4, 0, self.operation, "opencode", self.model)
        result = await sender.invoke(ModelCall(turn, stage, "Native prompt", None, None, AsyncMock()))
        self.assertEqual(result.text, "fresh result")
        execute.assert_awaited_once()

    @unittest.skipUnless(_PINNED_CORE.is_dir() and os.getuid() == 1000, "pinned Foo Core and UID 1000 required")
    async def test_source_free_author_review_and_publish_use_one_retained_settlement(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            self._source_free_git_workspace(workspace)
            sys.path.insert(0, str(_PINNED_CORE))
            try:
                from stokowski import publication as core_publication
                from stokowski import report as core_report
            finally:
                sys.path.remove(str(_PINNED_CORE))
            issue = NativeIssueObservation(self.issue_id, "UIF-1359", "In Progress", "Title", "Scope")
            comments = [{"id": "human-1", "body": "Review the exact retained author output."}]
            publication = core_publication
            scope = publication.scope(issue)
            author_stage = NativeStage(self.issue_id, issue.identifier, "investigate", "author", 4, 0,
                                       scope, "plan", workspace)
            author_execute = AsyncMock(return_value=_opencode_receipt("retained author evidence"))
            ports = self._ports(author_execute)
            author = await self._pooled(
                author_stage, self._choice(self.author_route, "author", scope=scope), publication, ports,
            )
            author_call = ModelCall(
                TurnKey(self.issue_id, "investigate", 4, 0, self.operation, "opencode", self.model),
                author_stage, "author prompt", None, None, AsyncMock(),
            )
            author_result = await author.invoke(author_call)
            with _core_git_environment():
                checkpoint = core_publication.source_free_checkpoint(workspace, issue, 4, comments)
            self.assertEqual(publication.scope(issue), scope)
            self.assertEqual(checkpoint["human_context_sha256"], publication.human_context(comments))
            self.assertEqual(json.loads((workspace / publication.BINDING).read_text()), checkpoint)
            settlement = _author_settlement(issue, scope, self.author_route, self.operation, author_result)
            review_stage = NativeStage(self.issue_id, issue.identifier, "independent-review", "review", 4, 0,
                                       scope, "plan", workspace)
            review_choice = self._choice(
                self.review_route, "review", author_account=self.author_route.account_sha256,
                source=hashlib.sha256(json.dumps(checkpoint, sort_keys=True).encode()).hexdigest(),
                scope=scope, operation="4" * 32,
            )
            received = []
            server = await _review_server(self.review_route.model, checkpoint, received)
            port = server.sockets[0].getsockname()[1]
            ports = self._ports(author_execute, LlamaCppSender("127.0.0.1", port,
                                                                 self.review_route.model, "review", 64, 2))
            reservation = NativeReviewReservation(
                review_stage, issue, json.dumps(checkpoint).encode(), json.dumps(comments).encode(),
                json.dumps({"role": "review"}).encode(), json.dumps(settlement).encode(),
                checkpoint["human_context_sha256"], AsyncMock(),
            )
            reviewer = await self._pooled(review_stage, review_choice, publication, ports, reservation)
            review_call = ModelCall(
                TurnKey(self.issue_id, "independent-review", 4, 0, "4" * 32,
                        "llama.cpp", self.review_route.model),
                review_stage, "native review prompt", None, None, AsyncMock(),
            )
            try:
                result = await reviewer.invoke(review_call)
            finally:
                server.close()
                await server.wait_closed()
            self.assertIn("retained author evidence", received[0])
            self.assertIn("```json", result.text)
            author_execute.assert_awaited_once()
            with _core_git_environment():
                report = core_report.load(workspace, result.text)
                self.assertTrue(core_publication.retain_acceptance(workspace, issue, 4, report))
                record = core_publication.accepted(workspace, issue, 4, {"role": "publish"})
            self.assertEqual(record["binding"], checkpoint)
            self.assertEqual(record["accepted_review"], report)
            intent = publication.publication_intent(record)
            publication.save(workspace, publication.RECORD, {**record, "publication_intent": intent})
            publish_stage = NativeStage(self.issue_id, issue.identifier, "publish", "publish", 4, 0,
                                        scope, "plan", workspace)
            publish_choice = self._choice(self.source_free_route, "publish", scope=scope,
                                          operation=intent["operation"])
            with _core_git_environment():
                publisher = await self._pooled(publish_stage, publish_choice, publication, ports)
                publish_call = ModelCall(
                    TurnKey(self.issue_id, "publish", 4, 0, intent["operation"],
                            "native", self.source_free_route.model),
                    publish_stage, "Native publish prompt", None, None, AsyncMock(),
                )
                published = await publisher.invoke(publish_call)
            self.assertEqual(core_report.load(workspace, published.text), report)
            self.assertTrue(publication.full_accept(report, checkpoint))
            ports.publisher.publish.assert_not_awaited()

    @unittest.skipUnless(_PINNED_CORE.is_dir() and os.getuid() == 1000, "pinned Foo Core and UID 1000 required")
    async def test_git_checkpoint_requires_the_scoped_writer_receipt(self):
        """A synthetic writer changes one file inside its correlated author operation."""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            wrapper, baseline = self._git_candidate_workspace(workspace)
            sys.path.insert(0, str(_PINNED_CORE))
            try:
                from stokowski import publication as core_publication
                from stokowski import report as core_report
            finally:
                sys.path.remove(str(_PINNED_CORE))
            issue = NativeIssueObservation(self.issue_id, "UIF-1359", "In Progress", "Title", "Scope")
            comments = [{"id": "human-1", "body": "Review the exact committed candidate."}]
            publication = core_publication
            scope = publication.scope(issue)
            author_stage = NativeStage(self.issue_id, issue.identifier, "investigate", "author", 4, 0,
                                       scope, "plan", workspace)
            async def write_during_author(command):
                self.assertEqual(command.permission_mode, "workspace-write")
                (workspace / "candidate.txt").write_text("sealed committed candidate\n")
                return _opencode_receipt("independent author report")

            author_execute = AsyncMock(side_effect=write_during_author)
            ports = self._ports(author_execute)
            source_authority = AsyncMock(return_value=AuthorCaptureAuthority(
                baseline, ("candidate.txt",), self.operation, True, True,
            ))
            ports = replace(ports, author=replace(ports.author, source_authority=source_authority, writable_stage=author_stage))
            author = await self._pooled(
                author_stage, self._choice(self.author_route, "author", scope=scope), publication, ports,
            )
            author_result = await author.invoke(ModelCall(
                TurnKey(self.issue_id, "investigate", 4, 0, self.operation, "opencode", self.model),
                author_stage, "author prompt", None, None, AsyncMock(),
            ))
            self.assertIsNotNone(author_result.author_receipt)
            authority = {
                "role": "review", "repo": "maldous/uif", "base": "develop",
                "origin": "https://github.com/maldous/uif.git",
            }
            with _core_git_environment(wrapper, baseline):
                checkpoint = core_publication.checkpoint(workspace, issue, 4, authority, comments)
            self.assertEqual(checkpoint["kind"], "git")
            self.assertEqual(checkpoint["integration_baseline"], baseline)
            self.assertNotEqual(checkpoint["candidate"], baseline)
            settlement = _author_settlement(issue, scope, self.author_route, self.operation, author_result)
            settlement["attempt"] = None  # Core stores None for the first author attempt.
            retained = encode_native_author_receipt(author_result.author_receipt).decode("ascii")
            review_stage = NativeStage(self.issue_id, issue.identifier, "independent-review", "review", 4, 0,
                                       scope, "plan", workspace)
            review_choice = self._choice(
                self.review_route, "review", author_account=self.author_route.account_sha256,
                source=hashlib.sha256(json.dumps(checkpoint, sort_keys=True).encode()).hexdigest(),
                scope=scope, operation="4" * 32,
            )
            received = []
            server = await _review_server(self.review_route.model, checkpoint, received)
            port = server.sockets[0].getsockname()[1]
            ports = self._ports(author_execute, LlamaCppSender("127.0.0.1", port,
                                                                 self.review_route.model, "review", 64, 2))
            reservation = NativeReviewReservation(
                review_stage, issue, json.dumps(checkpoint).encode(), json.dumps(comments).encode(),
                json.dumps(authority).encode(), json.dumps(settlement).encode(),
                checkpoint["human_context_sha256"], AsyncMock(),
            )
            reviewer = await self._pooled(review_stage, review_choice, publication, ports, reservation)
            review_call = ModelCall(
                TurnKey(self.issue_id, "independent-review", 4, 0, "4" * 32,
                        "llama.cpp", self.review_route.model),
                review_stage, "native review prompt", None, None, AsyncMock(),
            )
            try:
                with self.assertRaisesRegex(Unavailable, "actual author's workspace receipt"):
                    await reviewer.invoke(review_call)
                self.assertEqual(received, [])
                settlement["provider_receipt"]["author_workspace_receipt"] = retained
                wrong_attempt = {**settlement, "attempt": 2}
                wrong_reservation = replace(reservation, author_settlement_json=json.dumps(wrong_attempt).encode())
                wrong = await self._pooled(review_stage, review_choice, publication, ports, wrong_reservation)
                with self.assertRaisesRegex(Unavailable, "settled writer attempt"):
                    await wrong.invoke(review_call)
                self.assertEqual(received, [])
                bound = replace(reservation, author_settlement_json=json.dumps(settlement).encode())
                enrolled = await native_review_context(
                    publication, review_call, bound, review_choice.observation,
                    EnrolledAuthorLineage(self.author_route),
                )
                self.assertEqual(enrolled.author_route, self.author_route)
                with self.assertRaisesRegex(Unavailable, 'enrolled author identity'):
                    await native_review_context(
                        publication, review_call, bound, review_choice.observation,
                        EnrolledAuthorLineage(replace(self.author_route, account_sha256='0'*64)),
                    )
                reviewer = await self._pooled(review_stage, review_choice, publication, ports, bound)
                result = await reviewer.invoke(review_call)
            finally:
                server.close()
                await server.wait_closed()
            self.assertIn("sealed committed candidate", received[0])
            self.assertNotIn("independent author report", received[0])
            with _core_git_environment(wrapper, baseline):
                report = core_report.load(workspace, result.text)
                self.assertTrue(core_publication.retain_acceptance(workspace, issue, 4, report))
                record = core_publication.accepted(workspace, issue, 4, {**authority, "role": "publish"})
            self.assertEqual(record["binding"], checkpoint)
            self.assertEqual(record["accepted_review"], report)

    async def test_tampered_or_aliased_settlement_never_reaches_local_reviewer(self):
        for mutation in ("session", "alias", "identity", "author-account"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                workspace = Path(directory)
                self._source_free_git_workspace(workspace)
                issue = NativeIssueObservation(self.issue_id, "UIF-1359", "In Progress", "Title", "Scope")
                comments = [{"id": "human-1", "body": "Review retained output."}]
                publication = _FixturePublication()
                scope = publication.scope(issue)
                checkpoint = {
                    "issue": issue.identifier, "issue_id": issue.id, "state": "independent-review",
                    "run": 4, "scope_sha256": scope, "kind": "source-free", "candidate": issue.id,
                    "invocation": "f" * 32, "human_context_sha256": publication.human_context(comments),
                }
                (workspace / publication.BINDING).parent.mkdir()
                (workspace / publication.BINDING).write_text(json.dumps(checkpoint))
                result = SimpleNamespace(session_id="author-session", text="retained author evidence")
                settlement = _author_settlement(issue, scope, self.author_route, self.operation, result)
                if mutation == "session":
                    settlement["provider_receipt"]["session_id"] = "aliased-session"
                elif mutation == "alias":
                    settlement["provider_receipt"]["selected_route"]["model"] = "another-model"
                elif mutation == "author-account":
                    settlement["provider_receipt"]["selected_route"]["account_sha256"] = "e" * 64
                else:
                    settlement["issue_id"] = "00000000-0000-0000-0000-000000000099"
                stage = NativeStage(self.issue_id, issue.identifier, "independent-review", "review", 4, 0,
                                    scope, "plan", workspace)
                choice = self._choice(
                    self.review_route, "review", author_account=self.author_route.account_sha256,
                    source=hashlib.sha256(json.dumps(checkpoint, sort_keys=True).encode()).hexdigest(),
                    scope=scope, operation="4" * 32,
                )
                received = []
                server = await _review_server(self.review_route.model, checkpoint, received)
                port = server.sockets[0].getsockname()[1]
                reservation = NativeReviewReservation(
                    stage, issue, json.dumps(checkpoint).encode(), json.dumps(comments).encode(),
                    json.dumps({"role": "review"}).encode(), json.dumps(settlement).encode(),
                    checkpoint["human_context_sha256"], AsyncMock(),
                )
                ports = self._ports(AsyncMock(), LlamaCppSender("127.0.0.1", port,
                                                                  self.review_route.model, "review", 64, 2))
                reviewer = await reserve_uif1359_sender(
                    stage, choice, reservation, publication=publication, ports=ports,
                )
                call = ModelCall(
                    TurnKey(self.issue_id, "independent-review", 4, 0, "4" * 32,
                            "llama.cpp", self.review_route.model),
                    stage, "native review prompt", None, None, AsyncMock(),
                )
                try:
                    with self.assertRaises(Exception):
                        await reviewer.invoke(call)
                finally:
                    server.close()
                    await server.wait_closed()
                self.assertEqual(received, [])

    def _source_free_git_workspace(self, workspace):
        env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        def git(*args):
            subprocess.run(["git", *args], cwd=workspace, env=env, check=True, capture_output=True)
        git("init", "-q", "-b", "develop")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        (workspace / "README.md").write_text("fixture\n")
        git("add", "README.md")
        git("commit", "-qm", "baseline")
        git("update-ref", "refs/remotes/origin/develop", "HEAD")

    def _git_candidate_workspace(self, workspace):
        env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        def git(*args):
            return subprocess.run(["git", *args], cwd=workspace, env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()
        git("init", "-q", "-b", "develop")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        (workspace / "README.md").write_text("baseline\n")
        git("add", "README.md")
        git("commit", "-qm", "baseline")
        baseline = git("rev-parse", "HEAD")
        git("remote", "add", "origin", "https://github.com/maldous/uif.git")
        git("update-ref", "refs/remotes/origin/develop", baseline)
        wrapper = workspace / ".git" / "git-wrapper"
        wrapper.mkdir()
        (wrapper / "git").write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = ls-remote ]; then printf '%s\\t%s\\n' \"$UIF_GIT_BASELINE\" \"$4\"; exit 0; fi\n"
            "exec /usr/bin/git \"$@\"\n",
        )
        (wrapper / "git").chmod(0o700)
        return wrapper, baseline

    async def test_launcher_factory_binds_current_owner_observer(self):
        from uif.provider_discovery import NormalProviderDiscovery
        from uif.stokowski_native_provider_runner import NativeRunner
        from uif.stokowski_uif1359_composition import bind_uif1359_model_runner

        stage = self._stage("investigate", "author", "plan")
        owner = AsyncMock(return_value=NativeRunner.CONFIGURED)
        discovery = NormalProviderDiscovery((), clock=lambda: 2, interval=2, timeout=1)
        callback = bind_uif1359_model_runner(discovery, owner, AsyncMock(), self._ports(AsyncMock()))
        orchestrator, publication = object(), object()
        with patch("uif.stokowski_uif1359_composition.install_provider_roster") as install:
            callback(orchestrator, publication)
        self.assertEqual(install.call_args.args[:3], (orchestrator, publication, discovery))
        self.assertIs(await install.call_args.args[3](stage), NativeRunner.CONFIGURED)
        owner.assert_awaited_once_with(stage)

    async def test_release_binds_real_ports_and_refuses_trial_fallback(self):
        from uif.provider_discovery import Adapter, NormalProviderDiscovery
        from uif.stokowski_github_publisher_runtime import (
            GitHubPublisherExecutionBinding, UIFCheckRequirementsSource,
        )
        from uif.stokowski_native_provider_runner import NativeRunner
        from uif.stokowski_opencode_systemd_credential import SystemdOpenCodeBinding
        from uif.stokowski_uif1359_release import UIF1359Release, bind_release
        from uif.stokowski_provider_observer import OwnerProviderRequest

        stage = self._stage("investigate", "author", "plan")
        ports = self._ports(AsyncMock())
        ports = replace(ports, author=replace(ports.author, source_authority=AsyncMock()))
        discovery = NormalProviderDiscovery(tuple(
            Adapter(route, AsyncMock(), lambda *_: None)
            for route in (self.author_route, self.review_route, self.publisher_route)
        ), clock=lambda: 2, interval=2, timeout=1)
        opencode = SystemdOpenCodeBinding(
            "fixture.service", "key", "a" * 64, 1000, 1000, stage.workspace,
            Path("/fixture/home"), Path("/fixture/config"), "a" * 64,
            Path(self.transport.executable), "b" * 64, "/usr/bin", 1024, 1024, 1, "e" * 64,
        )
        github = GitHubPublisherExecutionBinding(
            1000, stage.workspace.parent, Path("/fixture/home"), "/usr/bin",
            Path("/usr/bin/git"), "1" * 64, Path("/usr/bin/gh"), "2" * 64,
            Path("/fixture/gitconfig"), "3" * 64, "4" * 64,
        )
        owner = AsyncMock(return_value=NativeRunner.CONFIGURED)
        release = UIF1359Release(discovery, owner, AsyncMock(), ports, opencode, github,
                                 UIFCheckRequirementsSource(b"fixture", "5" * 64), AsyncMock(),
                                 self.issue_id, self.scope)
        with (
            patch("uif.stokowski_uif1359_release.bind_systemd_opencode_executor") as author,
            patch("uif.stokowski_uif1359_release.build_native_uif_github_publisher") as publisher,
            patch("uif.stokowski_uif1359_release.bind_uif1359_model_runner") as assemble,
            patch("uif.stokowski_uif1359_release.original_for_stage", return_value=None) as original,
        ):
            with self.assertRaises(ValueError):
                bind_release(replace(release, opencode=replace(opencode,
                                                               configuration_sha256="9" * 64)))
            author.assert_not_called()
            with self.assertRaises(ValueError):
                bind_release(replace(release, repository_custody=None))
            self.assertTrue(callable(bind_release(release)))
            author.assert_called_once_with(opencode)
            publisher.assert_called_once_with(github, release.check_requirements,
                                              release.repository_custody)
            _, observe, _, bound = assemble.call_args.args
            self.assertIs(bound.author.execute, author.return_value)
            self.assertIs(bound.publisher.publish, publisher.return_value)
            self.assertIsNone(await observe(stage))
            self.assertIs(await observe(replace(stage, issue_id="other")), NativeRunner.CONFIGURED)
            self.assertFalse(bound.author.is_writable_stage(stage))
            author_request = self._choice(self.author_route, "author").observation.request
            owner.return_value = OwnerProviderRequest(stage, author_request, (self.author_route,),
                                                      False, True)
            self.assertIsNone(await observe(stage))
            self.assertFalse(bound.author.is_writable_stage(stage))
            owner.return_value = replace(owner.return_value, pending_original=False)
            self.assertIs(await observe(stage), owner.return_value)
            self.assertTrue(bound.author.is_writable_stage(stage))
            original.return_value = {"disposition": "unresolved", "run": stage.run}
            self.assertIsNone(await observe(stage))
            original.return_value = None
            retry = replace(stage, attempt=stage.attempt + 1)
            owner.return_value = replace(owner.return_value, stage=retry)
            self.assertIsNone(await observe(retry))
            self.assertFalse(bound.author.is_writable_stage(retry))
            review = replace(stage, stage="independent-review", role="review")
            review_request = self._choice(self.review_route, "review").observation.request
            owner.return_value = OwnerProviderRequest(review, review_request, (self.review_route,),
                                                      False, False)
            self.assertIsNone(await observe(review))
            original.return_value = {"disposition": "complete", "run": stage.run}
            self.assertIs(await observe(review), owner.return_value)

    def test_rendered_installer_executes_only_the_pinned_configuration(self):
        from uif.stokowski_uif1359_release import render_installer

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "release.py"
            raw = b"release = 'fixture'\n"
            config.write_bytes(raw)
            namespace = {}
            exec(render_installer(config, hashlib.sha256(raw).hexdigest()), namespace)
            with patch("uif.stokowski_uif1359_release.bind_release") as bind:
                # The generated launcher imports the binding when it is loaded.
                exec(render_installer(config, hashlib.sha256(raw).hexdigest()), namespace)
                namespace["install_model_runner"]("core", "publication")
                bind.assert_called_once_with("fixture")
                bind.return_value.assert_called_once_with("core", "publication")
                config.write_bytes(b"raise AssertionError('must not execute')\n")
                with self.assertRaisesRegex(ValueError, "digest differs"):
                    namespace["install_model_runner"]("core", "publication")

    def test_rendered_trial_installer_selects_native_activation_binding(self):
        from uif.stokowski_uif1359_release import render_installer

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "release.py"
            raw = b"release = 'fixture'\n"
            config.write_bytes(raw)
            launcher = render_installer(config, hashlib.sha256(raw).hexdigest(), native_trial=True)
            namespace = {}
            with patch("uif.stokowski_trial_activation.bind_trial_activation_release") as bind:
                exec(launcher, namespace)
                namespace["install_model_runner"]("core", "publication")
                bind.assert_called_once_with("fixture")
                bind.return_value.assert_called_once_with("core", "publication")

    def test_install_uses_existing_roster_with_protected_publish_pooling_only(self):
        ports = self._ports(AsyncMock())
        with patch("uif.stokowski_uif1359_composition.install_provider_roster") as install:
            install_uif1359_provider_composition(
                object(), object(), object(), object(), object(), ports,
            )
        self.assertEqual(install.call_args.kwargs["pooled_lifecycle_roles"], ("publish",))
        self.assertTrue(callable(install.call_args.args[4]))


class _FixturePublication:
    BINDING = Path(".stokowski/review-binding.json")

    @staticmethod
    def scope(issue):
        return hashlib.sha256(json.dumps(
            [issue.id, issue.identifier, issue.title, issue.description], ensure_ascii=False,
        ).encode()).hexdigest()

    @staticmethod
    def human_context(comments):
        return hashlib.sha256(json.dumps([
            [comment.get("id", ""), comment.get("createdAt", ""), comment.get("updatedAt", ""), comment.get("body", "")]
            for comment in comments
        ], sort_keys=True).encode()).hexdigest()

    @staticmethod
    def full_accept(report, binding):
        return (
            report.get("verdict") == "approve"
            and report.get("routing", {}).get("scope") == "full-original-issue"
            and report["routing"].get("scope_complete") is True
            and report["routing"].get("remaining_human_decision") is False
            and report["routing"].get("unresolved_findings") == []
        )

    @staticmethod
    def _open_scoped_directory(path, parts):
        return os.open(path.joinpath(*parts), os.O_RDONLY | os.O_DIRECTORY)

    @staticmethod
    def _read_regular_bytes(name, *, max_bytes, dir_fd):
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        try:
            value = os.read(descriptor, max_bytes + 1)
        finally:
            os.close(descriptor)
        if len(value) > max_bytes:
            raise ValueError("fixture evidence exceeds bound")
        return value


def _opencode_receipt(text, *, session="author-session"):
    def event(name, kind, **contents):
        part = {"type": kind, "sessionID": session, "messageID": "author-message", **contents}
        return json.dumps({"type": name, "sessionID": session, "part": part})

    return OpenCodeProcess(True, 0, "\n".join((
        event("step_start", "step-start"),
        event("text", "text", text=text),
        event("step_finish", "step-finish", reason="stop", cost=0),
    )))


def _author_settlement(issue, scope, route, invocation, result):
    selected = {
        "route_id": route.route_id, "provider": route.provider, "client": route.client,
        "model": route.model, "client_build_sha256": route.client_build_sha256,
        "account_sha256": route.account_sha256,
        "credential_epoch_sha256": route.credential_epoch_sha256,
        "adapter_route_sha256": route.adapter_route_sha256,
        "workspace_id": route.workspace_id, "project_id": route.project_id,
        "repository": route.repository, "roles": sorted(route.roles),
    }
    return {
        "issue_id": issue.id, "identifier": issue.identifier, "scope_sha256": scope,
        "run": 4, "state": "investigate", "kind": "worker", "phase": "complete",
        "target": "independent-review", "report_posted": True,
        "session_id": result.session_id, "result_text": result.text,
        "provider_receipt": {
            "route_id": route.route_id, "client": route.client, "model": route.model,
            "role": "author", "invocation": invocation, "session_id": result.session_id,
            "selected_route": selected,
        },
    }


async def _review_server(model, binding, received):
    async def handle(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        content_length = next(
            int(line.split(b":", 1)[1].strip()) for line in headers.split(b"\r\n")
            if line.lower().startswith(b"content-length:")
        )
        request = json.loads((await reader.readexactly(content_length)).decode())
        received.append(request["messages"][0]["content"])
        report = {
            "summary": "Fixture independently reviewed the exact retained author artifact.",
            "verdict": "approve",
            "claims": [{"claim": "retained artifact", "evidence": "fixture", "source": "settlement"}],
            "routing": {**binding, "scope": "full-original-issue", "scope_complete": True,
                        "remaining_human_decision": False, "unresolved_findings": []},
        }
        response = json.dumps({
            "id": "review-session", "model": model,
            "choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(report),
            }}],
        }).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                     + str(len(response)).encode() + b"\r\nConnection: close\r\n\r\n" + response)
        await writer.drain()
        writer.close()
    return await asyncio.start_server(handle, "127.0.0.1", 0)


class _core_git_environment:
    """Avoid inherited connector Git configs when exercising pinned Core only."""

    def __init__(self, git_wrapper=None, baseline=None):
        self.git_wrapper = git_wrapper
        self.baseline = baseline

    def __enter__(self):
        self.values = {
            key: value for key, value in os.environ.items()
            if key == "GIT_CONFIG_COUNT" or key.startswith("GIT_CONFIG_KEY_")
            or key.startswith("GIT_CONFIG_VALUE_")
        }
        for key in self.values:
            os.environ.pop(key, None)
        self.path = os.environ.get("PATH")
        if self.git_wrapper is not None:
            os.environ["PATH"] = str(self.git_wrapper) + ":" + self.path
            os.environ["UIF_GIT_BASELINE"] = self.baseline

    def __exit__(self, exc_type, exc, traceback):
        os.environ.update(self.values)
        if self.git_wrapper is not None:
            os.environ["PATH"] = self.path
            os.environ.pop("UIF_GIT_BASELINE", None)
