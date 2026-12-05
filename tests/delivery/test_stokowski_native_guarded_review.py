from dataclasses import asdict, replace
import asyncio
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_native_guarded_review as guarded
from uif import stokowski_native_guarded_review_transport as transport
from uif.effect_authority import AuthorityIdentity
from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from uif.stokowski_native_guarded_review import (
    GuardedNativeReviewPort, GuardedNativeReviewRequest, GuardedNativeReviewResult,
    GuardedNativeReviewState, bind_guarded_native_review_worker, install_guarded_review_recovery,
    bind_current_guarded_review_assertion, bind_guarded_native_review_site_port,
    reserve_guarded_native_review,
)
from uif.stokowski_native_git_publisher import register_native_git_publication
from uif.stokowski_native_provider_runner import ModelCall, NativeIssueObservation, NativeReviewReservation, NativeStage

try:
    from stokowski import publication, report as core_report
    from stokowski.orchestrator import Orchestrator as InstalledCore
except ModuleNotFoundError as error:
    if error.name != "stokowski":
        raise
    publication = None


class GuardedNativeReviewTests(IsolatedAsyncioTestCase):
    issue_id = "00000000-0000-4000-8000-000000000003"
    model = "gpt-6.1-sol"
    profile = "f" * 64
    account = "b" * 64

    def worker(self, directory, evaluate, terminal):
        custody = ReviewCustody(directory, AuthorityIdentity("fixture", "a" * 64, "a" * 64, "reviewer"),
                                883, 1000)
        module = "uif.stokowski_native_guarded_review"
        self.enterContext(patch(module + ".os", SimpleNamespace(geteuid=lambda: 883)))
        self.enterContext(patch(module + ".read_registered_guarded_profile",
                                return_value=SimpleNamespace(model=self.model)))
        self.enterContext(patch(module + ".verify_registered_guarded_runner"))
        return bind_guarded_native_review_worker(
            custody, self.profile, reviewer_account_sha256=self.account, host_runner=object(),
            assert_current=AsyncMock(), evaluate=evaluate, observe_terminal=terminal,
        )

    async def test_current_assertion_is_exact_and_does_not_need_ordinary_claims(self):
        workspace = Path(self.enterContext(TemporaryDirectory()))
        stage = NativeStage(self.issue_id, "UIF-1", "independent-review", "review",
                            8, 1, "a" * 64, "plan", workspace)
        turn = TurnKey(self.issue_id, stage.stage, stage.run, stage.attempt,
                       "4" * 32, "codex", self.model)
        prompt = "review this fixture"
        checkpoint = json.dumps({"issue": stage.issue_identifier, "issue_id": stage.issue_id,
                                 "run": stage.run, "state": stage.stage,
                                 "scope_sha256": stage.scope_sha256, "candidate": "f" * 40}).encode()
        settlement = json.dumps({"issue_id": stage.issue_id, "identifier": stage.issue_identifier,
                                 "run": stage.run, "scope_sha256": stage.scope_sha256,
                                 "state": "investigate", "kind": "worker", "phase": "complete",
                                 "target": stage.stage, "report_posted": True, "session_id": "author",
                                 "report": {"routing": {"issue": stage.issue_identifier,
                                                         "state": "investigate", "run": stage.run}}}).encode()
        authority, comments = b'{"role":"review"}', b'[]'
        request = GuardedNativeReviewRequest(
            turn, stage.scope_sha256, *(sha256(raw).hexdigest() for raw in
                                         (checkpoint, settlement, authority, comments)),
            "f" * 40, "author", self.profile, self.account,
            sha256(prompt.encode()).hexdigest(),
        )
        call_current, reservation_current = AsyncMock(), AsyncMock()
        call = ModelCall(turn, stage, "", None, None, call_current)
        reservation = NativeReviewReservation(stage, None, checkpoint, comments, authority, settlement,
                                              "0" * 64, reservation_current)
        assert_current = bind_current_guarded_review_assertion(call, reservation, request)
        await assert_current(request)
        call_current.assert_awaited_once()
        reservation_current.assert_awaited_once()
        changed = replace(request, candidate="0" * 40)
        with self.assertRaises(Unavailable):
            await assert_current(changed)
        self.assertEqual(call_current.await_count, 1)
        self.assertEqual(reservation_current.await_count, 1)
        for field in ("checkpoint_sha256", "author_settlement_sha256", "authority_sha256", "comments_sha256"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                bind_current_guarded_review_assertion(call, reservation, replace(request, **{field: "0" * 64}))

    async def test_unacknowledged_attempt_is_observed_after_reopening_without_a_second_send(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        prompt = "fixture only"
        turn = TurnKey(self.issue_id, "independent-review", 8, 1, "4" * 32, "codex", self.model)
        request = GuardedNativeReviewRequest(turn, "a" * 64, "b" * 64, "c" * 64, "e" * 64, "f" * 64, "d" * 40,
                                             "author-1", self.profile, self.account,
                                             sha256(prompt.encode()).hexdigest())
        terminal = AsyncMock(return_value=None)
        evaluate = AsyncMock(side_effect=OSError("lost reply"))
        submit, observe = self.worker(directory, evaluate, terminal)
        self.assertIsNone(await observe(request))
        with self.assertRaises(OSError):
            await submit(request, prompt)
        reopened_submit, reopened_observe = self.worker(directory, evaluate, terminal)
        self.assertIs(await reopened_observe(request), GuardedNativeReviewState.PENDING)
        await reopened_submit(request, prompt)
        switched = replace(request, turn=replace(turn, invocation="5" * 32))
        with self.assertRaises(UnconfirmedTurn):
            await reopened_submit(switched, prompt)
        evaluate.assert_awaited_once()
        terminal.return_value = GuardedNativeReviewResult(request, "reviewer-1", '{"fixture":true}')
        self.assertEqual(await reopened_observe(request), terminal.return_value)
        terminal.reset_mock()
        self.assertEqual(await observe(request), terminal.return_value)
        terminal.assert_not_awaited()

    def test_site_factory_keeps_recovery_client_plain_and_binds_active_client(self):
        route = ProviderRoute("guarded", "codex", "codex", self.model, "a" * 64, self.account,
                              "c" * 64, "d" * 64, "00000000-0000-4000-8000-000000000001",
                              "00000000-0000-4000-8000-000000000002", "maldous/uif", frozenset({"review"}))
        calls = []
        def factory(*args, **kwargs):
            calls.append((args, kwargs))
            return GuardedNativeReviewPort(route, self.profile, AsyncMock(), AsyncMock())
        port = bind_guarded_native_review_site_port(
            route, self.profile, timeout_seconds=5, client_factory=factory,
        )
        self.assertEqual(calls, [((route, self.profile), {"timeout_seconds": 5})])
        request = GuardedNativeReviewRequest(
            TurnKey(self.issue_id, "independent-review", 8, 1, "4" * 32, "codex", self.model),
            "a" * 64, "b" * 64, "c" * 64, "d" * 64, "e" * 64, "f" * 40,
            "author", self.profile, self.account, "0" * 64,
        )
        assertion = AsyncMock()
        active = port.bind_current(request, assertion)
        self.assertIsNot(active, port)
        self.assertEqual(calls[1], ((route, self.profile), {
            "timeout_seconds": 5, "assert_current": assertion,
        }))
        base = GuardedNativeReviewPort(route, self.profile, AsyncMock(), AsyncMock())
        with patch.object(transport, "bind_native_guarded_review_client", return_value=base) as default:
            default_port = bind_guarded_native_review_site_port(
                route, self.profile, timeout_seconds=5,
            )
        self.assertIsNotNone(default_port.bind_current)
        default.assert_called_once_with(route, self.profile, timeout_seconds=5)

    async def test_reservation_binds_the_active_port_factory_before_submit(self):
        workspace = Path(self.enterContext(TemporaryDirectory()))
        stage = NativeStage(self.issue_id, "UIF-1", "independent-review", "review",
                            8, 1, "a" * 64, "plan", workspace)
        turn = TurnKey(self.issue_id, stage.stage, stage.run, stage.attempt,
                       "4" * 32, "codex", self.model)
        checkpoint = {"issue": stage.issue_identifier, "issue_id": stage.issue_id,
                      "run": stage.run, "state": stage.stage, "scope_sha256": stage.scope_sha256,
                      "candidate": "f" * 40}
        settlement = {"issue_id": stage.issue_id, "identifier": stage.issue_identifier,
                      "run": stage.run, "scope_sha256": stage.scope_sha256,
                      "state": "investigate", "kind": "worker", "phase": "complete",
                      "target": stage.stage, "report_posted": True, "session_id": "author",
                      "report": {"routing": {"issue": stage.issue_identifier,
                                              "state": "investigate", "run": stage.run}}}
        authority, comments = {"role": "review"}, []
        checkpoint_raw, settlement_raw = json.dumps(checkpoint).encode(), json.dumps(settlement).encode()
        authority_raw = json.dumps(authority, separators=(",", ":")).encode()
        comments_raw = json.dumps(comments, separators=(",", ":")).encode()
        reservation_current, call_current = AsyncMock(), AsyncMock()
        reservation = NativeReviewReservation(stage, None, checkpoint_raw, comments_raw, authority_raw,
                                              settlement_raw, "0" * 64, reservation_current)
        route = ProviderRoute("guarded", "codex", "codex", self.model, "a" * 64, self.account,
                              "c" * 64, "d" * 64, "00000000-0000-4000-8000-000000000001",
                              "00000000-0000-4000-8000-000000000002", "maldous/uif", frozenset({"review"}))
        source = sha256(json.dumps(checkpoint, sort_keys=True).encode()).hexdigest()
        pool = PoolRequest(LinearKey(route.workspace_id, route.project_id, self.issue_id), "maldous/uif",
                           source, stage.scope_sha256, turn.invocation, "fixture", "review", "new",
                           (route.route_id,), author_account_sha256="e" * 64)
        choice = PoolSelection(route, RouteAvailability(route, pool, "available", 1, 1, "a" * 64,
                                                         True, True, True), None)
        prompt = "sealed prompt"
        request = GuardedNativeReviewRequest(
            turn, stage.scope_sha256, *(sha256(raw).hexdigest() for raw in
                                         (checkpoint_raw, settlement_raw, authority_raw, comments_raw)),
            checkpoint["candidate"], settlement["session_id"], self.profile, self.account,
            sha256(prompt.encode()).hexdigest())
        submit, factory = AsyncMock(), Mock()
        derived = GuardedNativeReviewPort(route, self.profile, submit,
            AsyncMock(return_value=GuardedNativeReviewResult(request, "reviewer", "{}")))
        factory.return_value = derived
        port = GuardedNativeReviewPort(route, self.profile, AsyncMock(), AsyncMock(), factory)
        call = ModelCall(turn, stage, "", None, None, call_current, Mock())
        with patch.object(guarded, "review_route_is_distinct", return_value=True), \
             patch.object(guarded, "validated_git_publication_binding",
                          return_value=SimpleNamespace(candidate=checkpoint["candidate"], repo="maldous/uif")), \
             patch.object(guarded, "_read_binding", return_value=checkpoint), \
             patch.object(guarded, "_full_git_input", new=AsyncMock(return_value=b"")), \
             patch.object(guarded, "_review_prompt", return_value=prompt), \
             patch.object(guarded, "_validate_review_report", return_value={"verdict": "approve"}):
            sender = await reserve_guarded_native_review(object(), stage, choice, reservation, port)
            result = await sender.invoke(call)
        self.assertEqual(result.session_id, "reviewer")
        factory.assert_called_once()
        bound_request, assertion = factory.call_args.args
        self.assertEqual(bound_request, request)
        await assertion(request)
        submit.assert_not_awaited()

    @skipUnless(publication, "requires pinned installed Native Core")
    async def test_full_report_crosses_the_real_git_publication_boundary(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        env = {"PATH": "/usr/bin:/bin", "HOME": str(root),
               "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
               "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        def git(*args):
            return subprocess.check_output(["/usr/bin/git", *args], cwd=root, env=env, text=True).strip()

        git("init", "-q", "--initial-branch=fixture")
        origin = "https://github.com/maldous/uif.git"
        git("remote", "add", "origin", origin)
        (root / "proof.md").write_text("baseline\n")
        git("add", "proof.md")
        git("commit", "-qm", "baseline")
        baseline = git("rev-parse", "HEAD")
        git("update-ref", "refs/remotes/origin/develop", baseline)
        (root / "proof.md").write_text("reviewed change\n")
        git("commit", "-qam", "candidate")
        candidate = git("rev-parse", "HEAD")

        issue = NativeIssueObservation(self.issue_id, "UIF-1", "In Progress", "Review fixture", "")
        scope = publication.scope(issue)
        stage = NativeStage(issue.id, issue.identifier, "independent-review", "review", 3, 0, scope, "plan", root)
        binding = {
            "issue": issue.identifier, "issue_id": issue.id, "state": stage.stage,
            "run": stage.run, "scope_sha256": scope, "candidate": candidate,
            "branch": "fixture", "repo": "maldous/uif", "base": "develop", "kind": "git",
            "invocation": "e" * 32, "integration_baseline": baseline,
            "human_context_sha256": publication.human_context([]),
        }
        (root / ".stokowski").mkdir()
        (root / publication.BINDING).write_text(json.dumps(binding))
        author = {"issue_id": issue.id, "identifier": issue.identifier, "state": "investigate",
                  "run": 3, "scope_sha256": scope, "kind": "worker", "phase": "complete",
                  "target": "independent-review", "report_posted": True, "session_id": "stock-author",
                  "report": {"routing": {"issue": issue.identifier, "state": "investigate", "run": 3}}}
        authority = {"role": "review", "repo": "maldous/uif", "base": "develop", "origin": origin}
        current = AsyncMock()
        review = NativeReviewReservation(stage, issue, json.dumps(binding).encode(), b"[]",
                                         json.dumps(authority).encode(), json.dumps(author).encode(),
                                         binding["human_context_sha256"], current)
        workspace, project = ("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002")
        route = ProviderRoute("guarded-review", "codex", "codex", self.model, "a" * 64,
                              self.account, "c" * 64, "d" * 64, workspace, project, "maldous/uif", frozenset({"review"}))
        turn = TurnKey(issue.id, stage.stage, stage.run, stage.attempt, "1" * 32, "codex", self.model)
        pool = PoolRequest(LinearKey(workspace, project, issue.id), "maldous/uif",
                           sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest(), scope,
                           turn.invocation, "ordinary-software", "review", "new", (route.route_id,),
                           author_account_sha256="e" * 64)
        offer = RouteAvailability(route, pool, "available", 1, 3, "a" * 64, True, True, True)
        choice = PoolSelection(route, offer, None)
        complete = {"summary": "Checked the exact candidate", "verdict": "approve",
                    "claims": [{"claim": "File changed", "evidence": "Exact diff", "source": "proof.md"}],
                    "routing": {**binding, "scope": "full-original-issue", "scope_complete": True,
                                "unresolved_findings": [], "remaining_human_decision": False}}
        terminal = AsyncMock(return_value=GuardedNativeReviewState.PENDING)
        submit = AsyncMock()
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        sock_path = root / ".stokowski/reviewer.sock"
        listener.bind(str(sock_path))
        listener.listen()
        self.enterContext(patch.object(transport, "REVIEW_SOCKET", sock_path))
        self.enterContext(patch.object(transport, "_current_core_peer", return_value=os.getpid()))
        self.enterContext(patch.object(transport, "installed_core_main_pid", return_value=os.getpid()))
        self.enterContext(patch.object(transport, "_peer_equals"))
        self.enterContext(patch.object(transport, "bind_guarded_native_review_worker",
                                      return_value=(submit, terminal)))
        enrolled_listener = self.enterContext(patch.object(
            transport, "open_enrolled_listener", return_value=nullcontext(listener),
        ))
        server = asyncio.create_task(transport.run_native_guarded_review(
            None, self.profile, reviewer_account_sha256=self.account, host_runner=None,
            assert_current=current, evaluate=None, observe_terminal=None,
        ))

        async def stop_listener():
            server.cancel()
            await asyncio.gather(server, return_exceptions=True)

        self.addAsyncCleanup(stop_listener)
        port = transport.bind_native_guarded_review_client(route, self.profile, timeout_seconds=5)
        sender = await reserve_guarded_native_review(publication, stage, choice, review, port)
        retained = Mock()
        call = ModelCall(turn, stage, "unused", None, None, current, retained)
        competing_report = root / ".stokowski/report.json"
        competing_report.write_text(json.dumps(complete))
        with self.assertRaises(Unavailable):
            await sender.invoke(call)
        terminal.assert_not_awaited()
        competing_report.unlink()
        with self.assertRaises(UnconfirmedTurn):
            await sender.invoke(call)
        submit.assert_not_awaited()
        terminal.reset_mock()
        submit.side_effect = OSError("acknowledgment lost")
        responses = iter((None, True))
        terminal.side_effect = lambda request: (
            GuardedNativeReviewResult(request, "reviewer-1", json.dumps(complete)) if next(responses) else None
        )
        result = await sender.invoke(call)
        submit.assert_awaited_once()
        report = core_report.load(root, result.text)
        self.assertTrue(publication.full_accept(report, binding))

        intent = {"binding": binding, "operation": "2" * 32}
        record = {"binding": binding, "accepted_review": report, "publication_intent": intent}
        publisher = SimpleNamespace(
            RECORD=publication.RECORD, read=lambda *_: record,
            full_accept=publication.full_accept, clean_head=publication.clean_head,
        )
        registered = register_native_git_publication(
            replace(stage, stage="publish", role="publish", permission_mode="workspace-write"),
            runner="github", model="protected-native-git", publication=publisher,
        )
        self.assertEqual(registered.binding.candidate, candidate)
        complete["routing"]["candidate"] = "4" * 40
        submit.reset_mock()
        terminal.side_effect = lambda request: GuardedNativeReviewResult(request, "reviewer-1", json.dumps(complete))
        with self.assertRaises(UnconfirmedTurn):
            await sender.invoke(call)
        submit.assert_not_awaited()
        await self.recover_on_new_controller(
            root, issue, stage, review, port, retained.call_args.args[0], current, complete, binding,
            submit, terminal,
        )
        enrolled_listener.assert_called_once_with(
            endpoint=transport.OwnerEndpoint(sock_path, 883), group_id=883, approved_peer_uid=1000,
        )


    async def recover_on_new_controller(self, root, issue, stage, review, port, request, current,
                                        complete, binding, submit, terminal):
        complete["routing"]["candidate"] = binding["candidate"]
        path = root / ".stokowski/settlement.json"
        receipt = {"issue_id": issue.id, "identifier": issue.identifier, "scope_sha256": stage.scope_sha256,
                   "state": stage.stage, "run": stage.run, "attempt": stage.attempt, "phase": "report-unknown",
                   "kind": "worker", "provider_intent": {"invocation": request["turn"]["invocation"],
                   "route_id": port.route.route_id, "client": port.route.client,
                   "model": port.route.model, "role": "review",
                   "selected_route": asdict(port.route) | {"roles": sorted(port.route.roles)}},
                   "guarded_review_request": request}
        path.write_text(json.dumps(receipt))
        posted = Mock()
        report_bodies = []

        class CoreOwner:
            _resume_settlement = InstalledCore._resume_settlement
            project_name = "UIF"
            pool = None
            _pending_gates = {}

            def __init__(self):
                self.attempt = SimpleNamespace(
                    state_name=stage.stage, attempt=stage.attempt, workspace_path=None,
                    settlement_record=json.loads(path.read_text()),
                )
                self.running = {issue.id: self.attempt}
                self.claimed = {issue.id}
                self._tasks = {issue.id: asyncio.current_task()}
                self._issue_state_runs = {issue.id: stage.run}
                self._issue_current_state = {issue.id: stage.stage}
                self.authority = json.loads(review.authority_json)
                self._publication_receipts = {}
                self.finished = Mock()

            def _settlement_path(self, _issue):
                return root

            def _save_settlement(self, _issue, record):
                self.assert_owns(record)
                path.write_text(json.dumps(record))

            def assert_owns(self, record):
                if record is not self.attempt.settlement_record:
                    raise AssertionError("wrong attempt")

            def _states_for(self, _issue):
                return {stage.stage: SimpleNamespace(publication=self.authority,
                                                        transitions={"full-accept": "publish"}),
                        "publish": SimpleNamespace(type="agent")}

            def _delivery_authority(self, authority):
                return authority

            async def _publication_current_issue(self, _issue):
                await current()
                return issue

            async def _publication_comments(self, _issue):
                return [{"body": body} for body in report_bodies]

            async def _publish_run_report(self, _issue, attempt, workspace, state):
                assert state == stage.stage and workspace == root
                report = core_report.load(root, attempt.result_text)
                assert publication.full_accept(report, binding)
                posted()
                attempt.settlement_record.update(
                    expected_report_body=attempt.result_text,
                    post_disposition={"report": report, "publication_event": "full-accept",
                                      "error": None, "event": "full-accept", "target": "publish"},
                )
                self._save_settlement(issue, attempt.settlement_record)
                report_bodies.append(attempt.result_text)
                raise OSError("lost Core report acknowledgment")

            async def _transition(self, _issue, event, *, assessed_input, settlement):
                assert event == "full-accept" and settlement is self.attempt.settlement_record
                return True

            def _finish_worker_bookkeeping(self, issue, attempt):
                self.finished(issue, attempt)

        install_guarded_review_recovery(SimpleNamespace(Orchestrator=CoreOwner), publication, port)
        terminal.side_effect = None
        terminal.return_value = GuardedNativeReviewState.PENDING
        first = CoreOwner()
        self.assertFalse(await first._resume_settlement(issue, first.attempt))
        posted.assert_not_called()

        terminal.side_effect = lambda req: GuardedNativeReviewResult(req, "reviewer-1", json.dumps(complete))
        changed = CoreOwner()
        changed.authority["finite_source_contributions"] = True
        self.assertFalse(await changed._resume_settlement(issue, changed.attempt))
        posted.assert_not_called()

        second = CoreOwner()
        self.assertFalse(await second._resume_settlement(issue, second.attempt))
        posted.assert_called_once()
        held = json.loads(path.read_text())
        self.assertEqual(held["guarded_review_request"], request)
        self.assertEqual(held["provider_receipt"]["session_id"], "reviewer-1")
        self.assertTrue(held["guarded_review_report_started"])

        terminal.reset_mock()
        third = CoreOwner()
        self.assertTrue(await third._resume_settlement(issue, third.attempt))
        third.finished.assert_called_once_with(issue, third.attempt)
        self.assertEqual(json.loads(path.read_text())["phase"], "complete")
        posted.assert_called_once()
        terminal.assert_not_awaited()
        submit.assert_not_awaited()

        # A lost report before Core could retain its expected body is held.
        # The safe recovery must not guess that the report writer did nothing.
        del held["expected_report_body"]
        path.write_text(json.dumps(held))
        fourth = CoreOwner()
        self.assertFalse(await fourth._resume_settlement(issue, fourth.attempt))
        posted.assert_called_once()
        terminal.assert_not_awaited()
        submit.assert_not_awaited()
