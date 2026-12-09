from asyncio import run
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest import TestCase

from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.openai_quota_admission import ApiCreditEvidence, ApiRoute
from uif.handoff_store import digest
from uif.provider_pool import (
    IncludedResponsesGrant, PoolRequest, ProviderRoute, RouteAvailability, responses_request_binding,
)
from uif.quota_handoff import LinearKey
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority
from uif.stokowski_native_provider_runner import ModelCall, NativeStage, PreparedAuthorNoStart, ProviderSnapshot, ReservedSender
from uif.stokowski_openai_author_runner_binding import ResponsesAuthorCandidate, bind_responses_author_reserver
from uif.stokowski_openai_responses_author import OpenAIResponsesAuthorSender, ResponsesAuthorReservation
from uif.stokowski_openai_responses_sender import ResponsesReply, ResponsesReservation


class ResponsesAuthorTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.file = self.root / "source.txt"
        self.file.write_text("one task\n")
        self.git("init", "-q")
        self.git("add", "source.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        head = self.git("rev-parse", "HEAD").strip()
        info = self.root.stat()
        self.stage = NativeStage(
            "fixture", "UIF-1389", "investigate", "author", 1, 0, "a" * 64, "workspace-write", self.root,
        )
        epoch = "b" * 64
        self.route = ProviderRoute(
            "fixture-openai", "openai-responses", "responses", "fixture-model", "c" * 64, "d" * 64, epoch, "e" * 64,
            "workspace", "project", "maldous/uif", frozenset({"author"}),
        )
        turn = TurnKey("fixture", "investigate", 1, 0, "a" * 32, "responses", self.route.model)
        self.grant = AuthorCaptureAuthority(
            head, ("source.txt",), turn.invocation, True, True, (info.st_dev, info.st_ino),
        )
        self.instant = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
        self.api = ApiRoute("fixture-org", "fixture-project", epoch, self.route.model, "responses.create")
        self.credit = ApiCreditEvidence(
            self.api, self.instant, self.instant + timedelta(seconds=60), self.instant + timedelta(days=1),
            1000, 750, True, True, True,
        )
        self.call = ModelCall(turn, self.stage, "Change one to two.", None, None, self.current)
        self.sends = []
        self.reserves = 0
        self.sender = OpenAIResponsesAuthorSender(
            self.route, self.api, "source.txt", self.instant + timedelta(seconds=30),
            100, self.authority, self.reserve, lambda: self.instant,
        )

    def git(self, *args):
        return check_output(("git", "-C", str(self.root), *args), text=True)

    async def current(self):
        pass

    async def authority(self, call):
        return self.grant

    @asynccontextmanager
    async def reserve(self, request):
        self.reserves += 1
        yield ResponsesAuthorReservation(self.route, self.transport(request))

    def transport(self, request):
        return ResponsesReservation(request, self.credit, "new", 0, 10, self.send)

    async def send(self, request):
        self.sends.append(request)
        return self.reply(request)

    def reply(self, request):
        return ResponsesReply(request, 200, json.dumps({
            "object": "response", "id": "resp_fixture", "model": self.route.model, "status": "completed",
            "usage": {"output_tokens": 20}, "output": [{"type": "reasoning"}, {
                "type": "function_call", "name": "replace_approved_text", "status": "completed",
                "call_id": "call_fixture", "arguments": '{"old":"one","new":"two"}',
            }],
        }).encode())

    def test_exact_author_edit_and_native_receipt(self):
        result = run(self.sender(self.call))
        self.assertEqual(self.file.read_text(), "two task\n")
        self.assertEqual(result.session_id, "resp_fixture")
        self.assertEqual(result.author_receipt.changed[0].path, "source.txt")
        self.assertEqual(len(self.sends), 1)
        body = json.loads(self.sends[0].body)
        self.assertIs(body["store"], False)
        self.assertIs(body["parallel_tool_calls"], False)
        self.assertEqual(body["tool_choice"], {"type": "function", "name": "replace_approved_text"})
        self.assertEqual(json.loads(body["input"])["source"], "one task\n")

    def test_wrong_bound_route_and_read_only_call_refused_before_reservation(self):
        for sender, call in (
            (replace(self.sender, api_route=replace(self.api, credential_epoch="f" * 64)), self.call),
            (self.sender, replace(self.call, stage=replace(self.stage, permission_mode="plan"))),
            (replace(self.sender, path="unapproved.txt"), self.call),
        ):
            with self.assertRaises(Unavailable):
                run(sender(call))
        self.assertEqual(self.reserves, 0)

    def test_bare_assess_reservation_does_not_send(self):
        @asynccontextmanager
        async def bare(request):
            yield self.transport(request)

        with self.assertRaises(Unavailable):
            run(replace(self.sender, reserve_author=bare)(self.call))
        self.assertEqual(self.sends, [])

    def test_failed_transport_is_unconfirmed_without_retry(self):
        self.reply = lambda request: ResponsesReply(request, 503, b"")
        with self.assertRaises(UnconfirmedTurn):
            run(self.sender(self.call))
        self.assertEqual(self.reserves, 1)
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.file.read_text(), "one task\n")

    def test_malformed_edit_after_send_is_unconfirmed_without_retry(self):
        original = self.reply

        def wrong(request):
            response = original(request)
            data = json.loads(response.body)
            data["output"][1]["arguments"] = '{"old":"one","old":"task","new":"two"}'
            return replace(response, body=json.dumps(data).encode())

        self.reply = wrong
        with self.assertRaises(UnconfirmedTurn):
            run(self.sender(self.call))
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.file.read_text(), "one task\n")

    def quote_fixture(self, model):
        workspace = "11111111-1111-4111-8111-111111111111"
        project = "22222222-2222-4222-8222-222222222222"
        issue = "33333333-3333-4333-8333-333333333333"
        api = replace(self.api, model=model)
        route = replace(self.route, route_id=model, model=model, workspace_id=workspace, project_id=project,
                        account_sha256=digest({"organization": api.organization}),
                        adapter_route_sha256=digest(asdict(api)))
        sender = replace(self.sender, route=route, api_route=api)
        call = replace(self.call, stage=replace(self.stage, issue_id=issue),
                       turn=replace(self.call.turn, issue_id=issue, model=model))
        request = PoolRequest(
            LinearKey(workspace, project, issue), route.repository,
            sha256(self.grant.source_base_commit.encode("ascii")).hexdigest(),
            call.stage.scope_sha256, call.turn.invocation, "ordinary-software", "author", "new",
            ("fixture-a", "fixture-b"),
        )
        return sender, call, request

    def exact_observer(self, sender):
        async def observe(route, request):
            credit = replace(self.credit, route=sender.api_route)
            receipt = "f" * 64
            grant = IncludedResponsesGrant(sender.api_route, credit, receipt,
                                           responses_request_binding(request, route), 0)
            return RouteAvailability(route, request, "available", self.instant.timestamp(),
                                     credit.valid_until.timestamp(), receipt, True, True, True, grant)
        return observe

    def test_post_hook_quote_binds_each_model_and_final_prompt_without_sending(self):
        # Quote the final clean source prepared by the owner.
        self.file.write_text("one updated task\n")
        self.git("add", "source.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "final source")
        self.grant = replace(self.grant, source_base_commit=self.git("rev-parse", "HEAD").strip())
        one, call, pool = self.quote_fixture("fixture-a")
        two, alternate, _ = self.quote_fixture("fixture-b")
        quotes = []
        for sender, incoming in ((one, call), (two, alternate)):
            result = run(sender.quote_post_hook(
                incoming, pool, author_opt_in=True, upper_microusd=10, observe=self.exact_observer(sender)))
            self.assertEqual(result.route, sender.route)
            self.assertEqual(result.observation.request.route_ids, (sender.route.route_id,))
            wire, _, _, _ = run(sender._prepare(incoming))
            self.assertEqual(result.observation.request.responses.payload_sha256, sha256(wire.body).hexdigest())
            self.assertIn("updated task", json.loads(wire.body)["input"])
            quotes.append(result.observation.request.responses)
        self.assertNotEqual(*quotes)
        self.assertEqual(self.sends, [])
        self.assertEqual(self.reserves, 0)

    def test_quote_refuses_cross_attempt_source_or_missing_opt_in_before_observation(self):
        sender, call, pool = self.quote_fixture("fixture-a")

        async def unexpected(*_):
            self.fail("unbound request must not reach the quote owner")

        for request, opt_in in (
            (pool, False), (replace(pool, operation_id="b" * 32), True),
            (replace(pool, source_sha256="b" * 64), True),
        ):
            result = run(sender.quote_post_hook(call, request, author_opt_in=opt_in,
                                               upper_microusd=10, observe=unexpected))
            self.assertIsNone(result.route)
        self.assertEqual(self.sends, [])

    def test_quote_rejects_an_observation_replayed_for_another_payload(self):
        sender, call, pool = self.quote_fixture("fixture-a")
        result = run(sender.quote_post_hook(
            call, pool, author_opt_in=True, upper_microusd=10, observe=self.exact_observer(sender)))

        async def replay(*_):
            return result.observation

        self.assertIsNotNone(result.route)
        refused = run(sender.quote_post_hook(
            replace(call, prompt="A different task"), pool, author_opt_in=True,
            upper_microusd=10, observe=replay))
        self.assertIsNone(refused.route)
        self.assertEqual(self.sends, [])

    def test_dirty_hook_workspace_fails_before_quote_observation(self):
        sender, call, pool = self.quote_fixture("fixture-a")
        self.file.write_text("dirty change\n")

        async def unexpected(*_):
            self.fail("dirty workspace must not reach the quote owner")

        with self.assertRaises(Unavailable):
            run(sender.quote_post_hook(call, pool, author_opt_in=True, upper_microusd=10, observe=unexpected))
        self.assertEqual(self.sends, [])


    def test_prepared_runner_tries_only_exact_quoted_candidates(self):
        first, call, pool = self.quote_fixture("fixture-a")
        second, _, _ = self.quote_fixture("fixture-b")
        snapshot = ProviderSnapshot(pool, (first.route, second.route), (),
                                    {"openai-responses": "responses"},
                                    self.instant.timestamp(), False, False,
                                    frozenset({first.route, second.route}))
        events = []

        async def read(stage):
            return snapshot, (ResponsesAuthorCandidate(first, 10), ResponsesAuthorCandidate(second, 18))

        async def prepare():
            events.append("prepared")

        async def grant(*_):
            return True

        async def observe(route, request):
            self.assertIn("prepared", events)
            events.append(route.model)
            sender = first if route == first.route else second
            return await self.exact_observer(sender)(route, request)

        async def choose(stage, choice):
            self.assertEqual(choice.observation.request.operation_id, pool.operation_id)
            if choice.route == first.route:
                return None
            self.assertEqual(choice.observation.request.responses.upper_microusd, 18)
            return ReservedSender(stage, second.route.route_id, second.route.client, second.route.model,
                                  pool.operation_id, self.send, selected_route=second.route)

        reserve = bind_responses_author_reserver(read_admitted=read, assert_grant=grant,
                                                observe_funded=observe, reserve_exact=choose)
        result = run(reserve(call.stage, call.prompt, self.current, prepare))
        self.assertEqual(result.selected_route, second.route)
        self.assertEqual(events, ["prepared", first.route.model, second.route.model])
        self.assertEqual(self.sends, [])

        async def no_start(*_):
            return None

        decline = bind_responses_author_reserver(read_admitted=read, assert_grant=grant,
                                                observe_funded=observe, reserve_exact=no_start)
        result = run(decline(call.stage, call.prompt, self.current, prepare))
        self.assertIs(type(result), PreparedAuthorNoStart)
        self.assertIs(result.snapshot, snapshot)
        self.assertEqual(self.sends, [])

        async def uncertain(*_):
            raise UnconfirmedTurn("same operation must be reconciled")

        uncertain_reserve = bind_responses_author_reserver(
            read_admitted=read, assert_grant=grant, observe_funded=observe, reserve_exact=uncertain,
        )
        events.clear()
        with self.assertRaises(UnconfirmedTurn):
            run(uncertain_reserve(call.stage, call.prompt, self.current, prepare))
        self.assertEqual(events, ["prepared", first.route.model])
        self.assertEqual(self.sends, [])

        async def unsuitable(stage):
            return replace(snapshot, prequote_capable=frozenset()), (ResponsesAuthorCandidate(first, 10),)

        hold_shape = bind_responses_author_reserver(read_admitted=unsuitable, assert_grant=grant,
                                                   observe_funded=observe, reserve_exact=choose)
        events.clear()
        self.assertIs(run(hold_shape(call.stage, call.prompt, self.current, prepare)), NotImplemented)
        self.assertEqual(events, [])

        async def retained(stage):
            return replace(snapshot, pending_original=True), (ResponsesAuthorCandidate(first, 10),)

        held_reserve = bind_responses_author_reserver(read_admitted=retained, assert_grant=grant,
                                             observe_funded=observe, reserve_exact=choose)
        events.clear()
        with self.assertRaises(UnconfirmedTurn):
            run(held_reserve(call.stage, call.prompt, self.current, prepare))
        self.assertEqual(events, [])
