"""Installed Core stock-author and hosted-review integration, entirely disposable."""

import asyncio
from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from uif import stokowski_mixed_routing as mixed
from uif import stokowski_ordinary_openrouter_worker as worker
from uif import stokowski_trial_hosted_transport as transport
from uif import stokowski_trial_openrouter_readback as metadata
from uif.handoff_store import digest
from uif.native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.ordinary_owner_transport import _peer_equals
from uif.stokowski_native_author_receipt import (
    AuthorCaptureAuthority, capture_author_postimage, encode_native_author_receipt, prepare_author_workspace,
)
from uif.stokowski_native_git_publisher import register_native_git_publication
from uif.stokowski_native_provider_runner import NativeIssueObservation, NativeStage, _owns_stage
from uif.stokowski_native_stock_author import StockNativeAuthorPort, StockNativeAuthorProof
from uif.stokowski_ordinary_hosted_ports import bind_ordinary_stock_reviewer_port
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_trial_hosted_capture import CompletionCapture

try:
    from stokowski import orchestrator as core, publication, report as core_report
    from stokowski.models import RunAttempt
except ModuleNotFoundError as error:
    if error.name != "stokowski":
        raise
    publication = None


SETTLEMENT = Path(".stokowski/settlement.json")
MODEL = "fixture/reviewer-20261205:free"
CANONICAL = MODEL.removesuffix(":free")
GENERATION = "gen-joined-fixture"


class StockHostedReviewIntegration(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if publication is None or os.getuid() != 1000:
            self.skipTest("Requires installed Foo Core under Native UID 1000")
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="uif-hosted-review-"))).resolve()
        self.issue = NativeIssueObservation(
            "00000000-0000-4000-8000-000000000359", "UIF-1359", "In Progress",
            "Review the disposable document change", "Update candidate.md to record the reviewed text.",
        )
        self.scope = publication.scope(self.issue)
        self.run_number = 3
        self.workspace = self.root / self.issue.identifier
        self.workspace.mkdir()
        self.upstream = self.root / "origin.git"
        self.origin = "https://github.com/maldous/uif.git"
        self.authority = {"role": "review", "repo": "maldous/uif", "base": "develop", "origin": self.origin}
        self.comments = [{"id": "fixture-comment", "body": "Review this exact candidate.",
                          "createdAt": "2026-12-06T00:00:00Z", "updatedAt": "2026-12-06T00:00:00Z"}]
        self.enterContext(patch.dict(os.environ, {
            "PATH": "/usr/bin:/bin", "HOME": str(self.root), "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        }, clear=True))
        self.git(self.root, "init", "-q", "--bare", str(self.upstream))
        self.git(self.workspace, "init", "-q", "-b", "develop")
        (self.workspace / "candidate.md").write_text("baseline\n")
        self.git(self.workspace, "add", "candidate.md")
        self.git(self.workspace, "commit", "-qm", "fixture baseline")
        self.baseline = self.git(self.workspace, "rev-parse", "HEAD")
        self.git(self.workspace, "push", "-q", str(self.upstream), "HEAD:refs/heads/develop")
        self.git(self.workspace, "remote", "add", "origin", self.origin)
        self.git(self.workspace, "update-ref", "refs/remotes/origin/develop", self.baseline)
        self.ws_id, self.project_id = ("00000000-0000-4000-8000-000000000357",
                                      "00000000-0000-4000-8000-000000000358")
        self.stock_route = ProviderRoute(
            "stock-author", "codex", "codex", "gpt-6.2-sol", "a" * 64, digest("stock-account"),
            "b" * 64, "c" * 64, self.ws_id, self.project_id, "maldous/uif", frozenset({"author"}),
        )
        self.author_port = StockNativeAuthorPort(self.stock_route, None, None, None, None, None, "fixture", 30)
        self.author_raw = await self.persist_author()
        self.credential = b"disposable-distinct-ordinary-review-key"
        credentials = self.root / "credentials"
        credentials.mkdir(mode=0o700)
        key_file = credentials / "openrouter-api-key"
        key_file.write_bytes(self.credential)
        key_file.chmod(0o600)
        self.enterContext(patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(credentials)}))
        self.now = time.time()
        self.enrollment = self.reviewer_enrollment()
        self.capture_root = self.root / "capture"
        self.capture_root.mkdir(mode=0o700)
        self.requests = []
        self.server_errors = []
        self.challenges = []
        self.challenge_replies = []
        self.completion_submissions = []
        self.generation_available = False
        self.on_pre_submit_account_read = None

    @staticmethod
    def git(path, *args):
        return subprocess.check_output(["/usr/bin/git", *args], cwd=path, text=True).strip()

    @staticmethod
    def forbidden(*_args, **_kwargs):
        raise AssertionError("An enrolled production effect escaped the fixture")

    async def persist_author(self):
        stage = NativeStage(self.issue.id, self.issue.identifier, "investigate", "author",
                            self.run_number, 0, self.scope, "workspace-write", self.workspace)
        turn = TurnKey(self.issue.id, stage.stage, stage.run, stage.attempt, "d" * 32,
                       self.stock_route.client, self.stock_route.model)
        current = AsyncMock()
        prepared = await prepare_author_workspace(
            self.workspace, stage, turn, self.stock_route,
            AuthorCaptureAuthority(self.baseline, ("candidate.md",), turn.invocation, True, True), current, max_file_bytes=4096,
        )
        (self.workspace / "candidate.md").write_text("reviewed fixture text\n")
        author_session = "00000000-0000-4000-8000-000000000360"
        result = ModelResult(turn, author_session, "Wrote the requested fixture change.")
        receipt = await capture_author_postimage(prepared, result, current)
        route = self.stock_route
        proof = StockNativeAuthorProof(
            turn.invocation, self.issue.id, self.scope, stage.run, turn.attempt, str(self.workspace),
            self.baseline, route.route_id, route.account_sha256, route.credential_epoch_sha256,
            route.client_build_sha256, route.model, author_session, "fixture-author-turn", sha256(result.text.encode()).hexdigest(),
        )
        record = {
            "issue_id": self.issue.id, "identifier": self.issue.identifier, "state": stage.stage,
            "scope_sha256": self.scope, "kind": "worker", "phase": "complete",
            "run": stage.run, "attempt": stage.attempt, "target": "independent-review", "report_posted": True,
            "session_id": author_session, "result_text": result.text,
            "report": {"routing": {"issue": self.issue.identifier, "state": stage.stage, "run": stage.run}},
            "provider_receipt": {
                "route_id": route.route_id, "client": route.client, "model": route.model,
                "invocation": turn.invocation, "role": "author", "session_id": author_session,
                "selected_route": asdict(route) | {"roles": ["author"]},
                "author_workspace_receipt": encode_native_author_receipt(receipt).decode("ascii"),
                "stock_author_proof": asdict(proof),
            },
        }
        publication.save(self.workspace, SETTLEMENT, record)
        return (self.workspace / SETTLEMENT).read_bytes()

    def reviewer_enrollment(self):
        adapter = {"model": MODEL, "canonical": CANONICAL, "upstream": "Fixture", "provider_slug": "fixture",
                   "endpoint_id": "review-endpoint", "role": "review"}
        route = ProviderRoute("hosted-review", "openrouter", "opencode", MODEL, "e" * 64,
                              digest("review-account"), sha256(self.credential).hexdigest(), digest(adapter),
                              self.ws_id, self.project_id, "maldous/uif", frozenset({"review"}))
        return transport.OrdinaryHostedReviewBinding(route, digest("review fixture enrollment"))

    def endpoint_document(self):
        return {"data": {"id": MODEL, "endpoints": [{
            "id": "review-endpoint", "model_id": CANONICAL, "provider_name": "Fixture", "tag": "fixture",
            "supported_parameters": ["response_format", "structured_outputs"],
            "pricing": {"prompt": "0", "completion": "0", "request": "0"},
        }]}}

    async def public_metadata(self, url, *, max_bytes):
        if url == "https://openrouter.ai/api/v1/models?output_modalities=all":
            return {"data": [{"id": MODEL, "canonical_slug": CANONICAL,
                              "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                              "supported_parameters": ["response_format", "structured_outputs"],
                              "pricing": {"prompt": "0", "completion": "0", "request": "0"}}]}
        self.assertEqual(url, f"https://openrouter.ai/api/v1/models/fixture/reviewer-20261205%3Afree/endpoints")
        return self.endpoint_document()

    def https(self, host, *, timeout):
        self.assertEqual(host, "openrouter.ai")

        def request(method, path, *, headers, body=None):
            self.assertEqual(headers["Authorization"], "Bearer " + self.credential.decode("ascii"))
            self.requests.append((method, path))
            if (method, path) == ("GET", "/api/v1/key"):
                if self.on_pre_submit_account_read is not None:
                    retained = publication.read(self.workspace, SETTLEMENT)
                    original = retained.get("ordinary_hosted_review_request")
                    if original and (self.capture_root / (original["turn"]["invocation"] + ".intent")).exists():
                        self.on_pre_submit_account_read()
                return http_reply(200, {"data": {"limit": 0, "include_byok_in_limit": True,
                                                 "free_model_daily_requests": {"remaining": 5}}})
            if (method, path) == ("GET", "/api/v1/models/fixture/reviewer-20261205%3Afree/endpoints"):
                return http_reply(200, self.endpoint_document())
            if (method, path) == ("GET", f"/api/v1/generation?id={GENERATION}"):
                if not self.generation_available:
                    return http_reply(404, {"error": "fixture indexing pending"})
                return http_reply(200, {"data": {"id": GENERATION, "model": CANONICAL,
                                                 "provider_name": "Fixture", "total_cost": 0}})
            self.assertEqual((method, path), ("POST", "/api/v1/chat/completions"))
            return http_reply(200, self.post_completion(json.loads(body)))

        def http_reply(status, response):
            reply.status = status
            reply.read = lambda count: json.dumps(response).encode()[:count]

        reply = SimpleNamespace()
        return SimpleNamespace(request=request, getresponse=lambda: reply, close=lambda: None)

    def post_completion(self, body):
        self.assertEqual(self.completion_submissions, [], "Original completion was submitted twice")
        self.completion_submissions.append(body)
        self.assertEqual(body["provider"], {
            "only": ["fixture"], "allow_fallbacks": False, "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0},
        })
        self.assertNotIn("tools", body)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(body["model"], MODEL)
        prompt = body["messages"][0]["content"]
        binding = publication.read(self.workspace, publication.BINDING)
        settlement = publication.read(self.workspace, SETTLEMENT)
        original = settlement["ordinary_hosted_review_request"]
        self.assertEqual(original["turn"]["invocation"], settlement["provider_intent"]["invocation"])
        self.assertEqual(original["prompt_sha256"], sha256(prompt.encode()).hexdigest())
        self.assertEqual(original["checkpoint_sha256"], sha256((self.workspace / publication.BINDING).read_bytes()).hexdigest())
        self.assertEqual(original["author_sha256"], sha256(self.author_raw).hexdigest())
        author_bytes = self.workspace / ".stokowski/ordinary-hosted-review" / (original["author_sha256"] + ".json")
        self.assertEqual(author_bytes.read_bytes(), self.author_raw)
        self.assertEqual(original["enrollment_sha256"], self.enrollment.source_sha256)
        self.assertIn("reviewed fixture text", prompt)
        report = {
            "summary": "Checked the exact candidate and reviewed text.",
            "verdict": "approve",
            "claims": [{"claim": "Requested text is present", "evidence": "Full candidate diff",
                        "source": "candidate.md"}],
            "routing": {**binding, "scope": "full-original-issue", "scope_complete": True,
                        "unresolved_findings": [], "remaining_human_decision": False},
        }
        return {"id": GENERATION, "model": MODEL, "provider": "Fixture", "usage": {"cost": 0},
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant",
                                                                 "content": json.dumps(report)}}]}

    def start_transport(self):
        fixture = self
        endpoint = transport.OrdinaryHostedEndpoint(Path("/run/uif-ordinary-hosted/review/worker.sock"), "review")
        wire_path = self.root / "review.sock"
        listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        listener.bind(str(wire_path))
        listener.listen()
        listener.setblocking(False)

        class FixtureClient(socket.socket):
            def local_address(self, address):
                fixture.assertEqual(address, str(endpoint.path))
                return str(wire_path)

            def connect(self, address):
                return super().connect(self.local_address(address))

            def connect_ex(self, address):
                return super().connect_ex(self.local_address(address))

        def fixture_peer(connection, required):
            self.assertEqual(required, endpoint.owner_uid)
            _peer_equals(connection, os.getuid())

        self.enterContext(patch.object(transport, "socket", SimpleNamespace(
            socket=FixtureClient, AF_UNIX=socket.AF_UNIX, SOCK_STREAM=socket.SOCK_STREAM,
            SOL_SOCKET=socket.SOL_SOCKET, SO_PEERCRED=socket.SO_PEERCRED, SHUT_WR=socket.SHUT_WR,
            MSG_PEEK=socket.MSG_PEEK,
        )))
        self.enterContext(patch.object(transport, "_peer_equals", side_effect=fixture_peer))
        self.enterContext(patch.object(worker, "os", SimpleNamespace(geteuid=lambda: 883, environ=os.environ)))
        self.enterContext(patch.object(worker, "HTTPSConnection", side_effect=self.https))
        self.enterContext(patch.object(metadata, "HTTPSConnection", side_effect=self.https))
        self.enterContext(patch.object(worker, "time", SimpleNamespace(time=lambda: self.now)))
        self.enterContext(patch.object(metadata, "time", SimpleNamespace(time=lambda: self.now, sleep=lambda _delay: None)))
        send_frame, send_frame_async = transport._send_frame, transport._send_frame_async

        def record_frame(connection, frame, **kwargs):
            if frame.get("action") == "assert-current":
                self.challenges.append(frame)
            return send_frame(connection, frame, **kwargs)

        async def record_reply(connection, frame):
            if frame.get("action") == "current":
                self.challenge_replies.append(frame)
            return await send_frame_async(connection, frame)

        self.enterContext(patch.object(transport, "_send_frame", side_effect=record_frame))
        self.enterContext(patch.object(transport, "_send_frame_async", side_effect=record_reply))

        async def serve():
            loop = asyncio.get_running_loop()
            while True:
                connection, _ = await loop.sock_accept(listener)
                with connection:
                    connection.setblocking(True)
                    try:
                        await asyncio.to_thread(
                            transport.serve_hosted_trial, connection, endpoint, "review", MODEL,
                            os.getpid, lambda: True, capture=CompletionCapture(self.capture_root),
                            ordinary_enrollment=self.enrollment,
                        )
                    except (Unavailable, UnconfirmedTurn, ValueError) as error:
                        self.server_errors.append(str(error))

        task = asyncio.create_task(serve())

        async def stop():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if not task.cancelled():
                task.result()

        self.addAsyncCleanup(stop)

    def fixture_core(self, attempt, *, post_lost=False):
        issue = self.issue
        stage = "independent-review"
        states = {
            stage: SimpleNamespace(publication={"role": "review"}, runner="opencode", hooks=None,
                                   type="agent", admission_review=False, transitions={"full-accept": "publish"}),
            "publish": SimpleNamespace(publication={"role": "publish"}, type="agent"),
        }
        writes = []
        transitions = []

        async def graphql(_query, variables):
            self.assertEqual(variables["issueId"], issue.id)
            return {"issue": {"comments": {"nodes": self.comments[:], "pageInfo": {"hasNextPage": False}}}}

        async def post_comment(issue_id, body):
            self.assertEqual(issue_id, issue.id)
            durable = publication.read(self.workspace, SETTLEMENT)
            self.assertEqual(durable["expected_report_body"], body)
            writes.append(body)
            self.comments.append({"id": "fixture-review-report", "body": body,
                                  "createdAt": "2026-12-06T00:00:01Z", "updatedAt": "2026-12-06T00:00:01Z"})
            if post_lost:
                raise OSError("disposable Linear report acknowledgement lost")
            return self.comments[-1]["id"]

        client = SimpleNamespace(fetch_issue=AsyncMock(return_value=issue), _graphql=graphql, post_comment=post_comment)
        owner = SimpleNamespace(
            project_name="UIF",
            running={issue.id: attempt}, _tasks={issue.id: asyncio.current_task()},
            claimed={issue.id}, _slot_held={issue.id}, _pending_gates={}, pool=None,
            _issue_state_runs={issue.id: self.run_number}, _issue_current_state={issue.id: stage},
            _publication_receipts={}, _last_session_ids={}, _last_completed_at={}, total_seconds_running=0,
            total_input_tokens=0, total_output_tokens=0, total_cache_creation_tokens=0,
            total_cache_read_tokens=0, total_tokens=0, total_cost_usd=0, total_tool_calls=0,
            cfg=SimpleNamespace(
                workspace=SimpleNamespace(resolved_root=lambda: self.root),
                tracker=SimpleNamespace(project_slug="fixture"),
                active_linear_states=lambda: ["In Progress"], terminal_linear_states=lambda: ["Done"],
                delivery=self.authority, claude=SimpleNamespace(permission_mode="plan"),
                hooks=SimpleNamespace(before_run=None, after_run=None), linear_states=SimpleNamespace(todo=None),
                agent_env=dict,
            ),
            ledger=SimpleNamespace(record_stage=lambda **_: None),
            _ensure_linear_client=lambda: client,
            _states_for=lambda _: states,
            _observe_terminal=lambda *_args, **_kwargs: False,
            _workflow_name_for=lambda _: "fixture",
            _render_prompt_async=AsyncMock(return_value="Fixture's real review prologue."),
            _announce_state=AsyncMock(),
            _on_agent_event=self.forbidden, _on_child_pid=self.forbidden,
            _apply_classification_label=AsyncMock(),
        )

        async def transition(current, event, *, assessed_input, settlement):
            self.assertEqual(current.id, issue.id)
            self.assertIs(owner.running[issue.id].settlement_record, settlement)
            self.assertEqual(event, "full-accept")
            transitions.append(event)
            owner._issue_current_state[issue.id] = "publish"
            return True

        owner._transition = transition
        for name in (
            "_publication_current_issue", "_publication_comments", "_delivery_authority",
            "_settlement_path", "_save_settlement", "_new_settlement", "_publish_run_report",
            "_completion_event", "_release_slot", "_finish_worker_bookkeeping",
        ):
            setattr(owner, name, getattr(core.Orchestrator, name).__get__(owner))
        # The checked-out workspace is exactly the normal Core workspace path.
        self.assertEqual(owner._settlement_path(issue), self.workspace)
        return owner, writes, transitions

    def install_fixture(self, patching):
        self.reviewer = bind_ordinary_stock_reviewer_port(
            self.enrollment.route, enrollment=self.enrollment, max_prompt_bytes=65536,
        )
        scope = OrdinaryRouteOwner(
            self.root, self.ws_id, self.project_id, "maldous/uif", self.baseline,
            (self.stock_route, self.enrollment.route),
        )
        discovery = NormalProviderDiscovery(
            (Adapter(self.stock_route, AsyncMock(return_value=None), self.forbidden),),
            clock=lambda: self.now, interval=0.06, timeout=0.03,
        )
        catalogue = OpenRouterCatalogueReader(
            self.public_metadata, clock=lambda: self.now,
            planner=ProviderCatalogueRefresh("openrouter", 90),
        )
        observed = []
        production_install = mixed.install_provider_roster

        def capture_discovery(runtime, publisher, composed, *args, **kwargs):
            observed.append(composed)
            return production_install(runtime, publisher, composed, *args, **kwargs)

        for name in ("_run_worker", "_resume_settlement", "_prepare_working_source"):
            patching.enter_context(patch.object(core.Orchestrator, name, getattr(core.Orchestrator, name)))
        patching.enter_context(patch.object(core.MultiOrchestrator, "start", core.MultiOrchestrator.start))
        patching.enter_context(patch.object(core, "run_turn", AsyncMock(side_effect=self.forbidden)))
        patching.enter_context(patch.object(core, "ensure_workspace",
                                            AsyncMock(return_value=SimpleNamespace(path=self.workspace))))
        patching.enter_context(patch.object(core, "merge_state_config", side_effect=lambda _state, model, hooks: (model, hooks)))
        patching.enter_context(patch.object(mixed, "install_provider_roster", side_effect=capture_discovery))
        patching.enter_context(patch.object(publication, "git", side_effect=self.disposable_git))
        release = mixed.MixedRoutingRelease(discovery, scope, stock_author=self.author_port,
                                            openrouter_catalogue=catalogue, ordinary_hosted_reviews=(self.reviewer,))
        mixed.bind_mixed_routing(release)(core, publication)
        return observed[0]

    def disposable_git(self, path, *args):
        if args == ("ls-remote", "--exit-code", "origin", "refs/heads/develop"):
            return self.git(path, "ls-remote", "--exit-code", str(self.upstream), "refs/heads/develop")
        return self.git(path, *args)

    async def run_review_after_enrollment(self, discovery, owner, attempt):
        async def review():
            async with asyncio.timeout(3):
                while discovery.observed(self.enrollment.route.route_id) is None:
                    await asyncio.sleep(0.02)
            owner._tasks[self.issue.id] = asyncio.current_task()
            await core.Orchestrator._run_worker(owner, self.issue, attempt)

        await discovery.run(review)

    async def test_joined_stock_hosted_review_reconciles_one_generation_and_registers_publish(self):
        self.start_transport()
        stage = "independent-review"
        attempt = RunAttempt(self.issue.id, self.issue.identifier, attempt=1, state_name=stage)
        owner, posts, transitions = self.fixture_core(attempt)

        with ExitStack() as patching:
            discovery = self.install_fixture(patching)
            await self.run_review_after_enrollment(discovery, owner, attempt)
            initial = publication.read(self.workspace, SETTLEMENT)
            binding = publication.read(self.workspace, publication.BINDING)
            original = initial["ordinary_hosted_review_request"]
            invocation = original["turn"]["invocation"]
            self.assertEqual(binding["candidate"], self.git(self.workspace, "rev-parse", "HEAD"))
            self.assertEqual(binding["integration_baseline"], self.baseline)
            self.assertEqual(attempt.status, "settling")
            self.assertEqual(initial["phase"], "report-unknown")
            self.assertEqual(posts, [])
            self.assertEqual(transitions, [])
            self.assertEqual(len(self.completion_submissions), 1)
            self.assertEqual(len(self.challenges), 1)
            self.assertEqual(self.challenge_replies, [self.challenges[0] | {"action": "current"}])
            self.assertEqual(self.server_errors, ["hosted-generation-unconfirmed", "hosted-generation-unconfirmed"])
            self.assertTrue((self.capture_root / (invocation + ".intent")).exists())
            captured_path = self.capture_root / (invocation + ".json")
            captured = captured_path.read_bytes()
            self.assertEqual(json.loads(captured)["identity"]["prompt_sha256"], original["prompt_sha256"])

            # A fresh Core owner reopens the exact original after the offer has
            # expired. Only the credential/account check and generation GET are
            # allowed here. The earlier completion is never resubmitted.
            self.now = original["offer"]["expires_at"] + 1
            self.generation_available = True
            reopened = RunAttempt(self.issue.id, self.issue.identifier, attempt=1,
                                  state_name=stage, status="settling", workspace_path=str(self.workspace))
            reopened.settlement_record = publication.read(self.workspace, SETTLEMENT)
            reopened.model = MODEL
            cold, recovered_posts, recovered_transitions = self.fixture_core(reopened, post_lost=True)
            reads_before_recovery = self.requests[:]
            retained_author = (self.workspace / ".stokowski/ordinary-hosted-review"
                               / (original["author_sha256"] + ".json"))
            try:
                retained_author.write_bytes(self.author_raw + b"\n")
                self.assertFalse(await core.Orchestrator._resume_settlement(cold, self.issue, reopened))
                self.assertEqual(self.requests, reads_before_recovery)
                self.assertEqual(publication.read(self.workspace, SETTLEMENT), initial)
                self.assertEqual(recovered_posts, [])
            finally:
                retained_author.write_bytes(self.author_raw)

            self.assertFalse(await core.Orchestrator._resume_settlement(cold, self.issue, reopened))
            self.assertEqual(self.requests[len(reads_before_recovery):], [
                ("GET", "/api/v1/key"),
                ("GET", f"/api/v1/generation?id={GENERATION}"),
            ])
            frozen = publication.read(self.workspace, SETTLEMENT)
            self.assertEqual(frozen["provider_receipt"]["session_id"], GENERATION)
            self.assertEqual(frozen["provider_receipt"]["invocation"], invocation)
            self.assertEqual(frozen["ordinary_hosted_review_request"], original)
            self.assertEqual(frozen["expected_report_body"], recovered_posts[0])
            self.assertEqual(recovered_transitions, [])
            self.assertEqual(captured_path.read_bytes(), captured)
            account_and_generation_reads = self.requests[:]
            self.assertTrue(await core.Orchestrator._resume_settlement(cold, self.issue, reopened))
            self.assertEqual(self.requests, account_and_generation_reads)
            self.assertEqual(len(recovered_posts), 1)
            self.assertEqual(recovered_transitions, ["full-accept"])

        final = publication.read(self.workspace, SETTLEMENT)
        self.assertEqual(final["phase"], "complete")
        self.assertTrue(final["report_posted"])
        self.assertEqual(final["target"], "publish")
        self.assertNotIn(self.issue.id, cold.running)
        self.assertNotIn(self.issue.id, cold._slot_held)
        report = core_report.load(self.workspace, final["result_text"])
        self.assertTrue(publication.full_accept(report, binding))
        acceptance = publication.accepted(self.workspace, self.issue, self.run_number,
                                          self.authority | {"role": "publish"})
        acceptance["publication_intent"] = publication.publication_intent(acceptance)
        publication.save(self.workspace, publication.RECORD, acceptance)
        stage = NativeStage(self.issue.id, self.issue.identifier, "publish", "publish", self.run_number,
                            1, self.scope, "workspace-write", self.workspace)
        registered = register_native_git_publication(
            stage, runner="github", model="protected-native-git", publication=publication,
        )
        self.assertEqual(registered.binding.candidate, binding["candidate"])
        self.assertEqual(registered.operation, acceptance["publication_intent"]["operation"])
        self.assertEqual(self.requests.count(("POST", "/api/v1/chat/completions")), 1)

    async def assert_protected_account_get_drift_refuses_post(self, change_custody):
        self.start_transport()
        attempt = RunAttempt(self.issue.id, self.issue.identifier, attempt=1, state_name="independent-review")
        owner, posts, transitions = self.fixture_core(attempt)
        owner._publish_run_report = AsyncMock(side_effect=RuntimeError("Disposable issue writes disabled"))
        loop = asyncio.get_running_loop()
        changed = Event()
        effects = []

        def change_during_get():
            if changed.is_set():
                return

            def apply_change():
                try:
                    task = owner._tasks[self.issue.id]
                    was_owned = _owns_stage(owner, self.issue, attempt, task)
                    change_custody(owner)
                    effects.append((was_owned, _owns_stage(owner, self.issue, attempt, task)))
                finally:
                    changed.set()

            loop.call_soon_threadsafe(apply_change)
            self.assertTrue(changed.wait(timeout=2), "Fixture evidence change was not applied during the GET")

        self.on_pre_submit_account_read = change_during_get
        with ExitStack() as patching:
            discovery = self.install_fixture(patching)
            await self.run_review_after_enrollment(discovery, owner, attempt)
            async with asyncio.timeout(3):
                while not self.server_errors:
                    await asyncio.sleep(0.01)

        original = publication.read(self.workspace, SETTLEMENT)
        invocation = original["ordinary_hosted_review_request"]["turn"]["invocation"]
        self.assertEqual(len(self.challenges), 1)
        self.assertEqual(self.challenges[0]["turn"]["invocation"], invocation)
        self.assertEqual(self.challenge_replies, [])
        self.assertEqual(self.server_errors, ["Hosted duplex socket closed"])
        self.assertEqual(self.completion_submissions, [])
        self.assertFalse(any(method == "POST" for method, _ in self.requests))
        self.assertEqual(original["provider_outcome"], "not-invoked")
        self.assertTrue((self.capture_root / (invocation + ".intent")).exists())
        self.assertFalse((self.capture_root / (invocation + ".json")).exists())
        self.assertEqual(posts, [])
        self.assertEqual(transitions, [])
        self.assertFalse((self.workspace / publication.RECORD).exists())
        return effects

    async def test_core_task_lost_during_protected_account_get_never_authorizes_post(self):
        def lose_task(owner):
            owner._tasks.pop(self.issue.id)
            owner.claimed.remove(self.issue.id)

        self.assertEqual(await self.assert_protected_account_get_drift_refuses_post(lose_task), [(True, False)])

    async def test_current_claim_with_changed_comments_during_account_get_never_authorizes_post(self):
        def change_comments(_owner):
            self.comments[0] = self.comments[0] | {"body": "Corrected requirements after review was reserved."}

        self.assertEqual(await self.assert_protected_account_get_drift_refuses_post(change_comments), [(True, True)])

    async def test_current_claim_with_changed_authority_during_account_get_never_authorizes_post(self):
        def change_authority(owner):
            owner.cfg.delivery = owner.cfg.delivery | {"base": "new-fixture-base"}

        self.assertEqual(await self.assert_protected_account_get_drift_refuses_post(change_authority), [(True, True)])

    async def test_current_claim_with_changed_checkpoint_during_account_get_never_authorizes_post(self):
        def change_checkpoint(_owner):
            checkpoint = publication.read(self.workspace, publication.BINDING)
            checkpoint["human_context_sha256"] = digest("different fixture context")
            publication.save(self.workspace, publication.BINDING, checkpoint)

        self.assertEqual(await self.assert_protected_account_get_drift_refuses_post(change_checkpoint), [(True, True)])

    async def test_current_claim_with_changed_author_bytes_during_account_get_never_authorizes_post(self):
        def change_author_bytes(_owner):
            original = publication.read(self.workspace, SETTLEMENT)["ordinary_hosted_review_request"]
            retained = self.workspace / ".stokowski/ordinary-hosted-review" / (original["author_sha256"] + ".json")
            retained.write_bytes(self.author_raw + b"\n")

        self.assertEqual(await self.assert_protected_account_get_drift_refuses_post(change_author_bytes), [(True, True)])
