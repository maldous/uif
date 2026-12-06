"""Current Core review against disposable Git and the Foo Symphony Pool."""

import asyncio
from contextlib import closing
from dataclasses import asdict, replace
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, decode, digest
from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare import ordinary_pool_owner_review as pool_owner
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import GuardedEvaluatorProfile
from uif.stokowski_cloudflare.ordinary_pool_owner_review import (
    OrdinaryPoolReviewOwner, OrdinaryPoolReviewTrust,
)
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from uif.stokowski_native_git_publisher import register_native_git_publication
from uif.stokowski_native_guarded_review import (
    GuardedNativeReviewPort, GuardedNativeReviewRequest, GuardedNativeReviewResult,
    GuardedNativeReviewState, bind_guarded_native_review_site_port,
    reserve_guarded_native_review,
)
from uif.stokowski_native_provider_runner import (
    ModelCall, NativeIssueObservation, NativeStage, _capture_native_review, _owns_stage,
)

try:
    from stokowski import publication, report as core_report
    from stokowski.orchestrator import Orchestrator
except ModuleNotFoundError as error:
    if error.name != "stokowski":
        raise
    publication = None


POOL_SOURCE = (
    Path("/opt/uif-stokowski/releases") / "2d2782862330fdc738ebce6d125a9e254ca80f44"
    / "capacity/symphony_capacity.py"
)
RENDERER = Path(__file__).resolve().parents[2] / "tools/delivery/render_foo_review_capacity.py"


def load_module(name, source):
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CurrentCoreReviewCapacityTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if publication is None or not POOL_SOURCE.is_file() or os.getuid() != 1000:
            self.skipTest("Requires installed Foo Core and Symphony Pool under Native UID 1000")
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="uif-review-capacity-"))).resolve()
        renderer = load_module("current_review_renderer", RENDERER)
        pool_path = self.root / "symphony_capacity.py"
        pool_path.write_bytes(renderer.render_core_review_capacity(
            POOL_SOURCE.read_bytes(), expected_sha256=renderer.TRUSTED_LEGACY_SHA256,
        ))
        self.pool_module = load_module("current_review_capacity_fixture", pool_path)
        self.workspace = self.root / "checkout"
        self.workspace.mkdir()
        self.slots = self.root / "slots"
        self.records = self.root / "records"
        self.records.mkdir(mode=0o700)
        operations = self.root / "operations"
        operations.mkdir(mode=0o700)
        self.enterContext(patch.dict(os.environ, {
            "PATH": "/usr/bin:/bin", "HOME": str(self.root), "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "UIF fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "UIF fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        }, clear=True))
        self.issue = NativeIssueObservation(
            "00000000-0000-4000-8000-000000000003", "UIF-1",
            "In Progress", "Update the disposable proof", "Set the proof text to reviewed.",
        )
        repo = "maldous/uif"
        self.authority = {"repo": repo, "base": "develop", "origin": f"https://github.com/{repo}.git"}
        self.binding = self.checkpoint()
        self.stage = NativeStage(
            self.issue.id, self.issue.identifier, "independent-review", "review",
            self.binding["run"], 1, self.binding["scope_sha256"], "plan", self.workspace,
        )
        self.task = asyncio.current_task()
        self.attempt = SimpleNamespace(state_name=self.stage.stage, attempt=self.stage.attempt)
        self.core = self.fixture_core()
        self.profile = GuardedEvaluatorProfile(
            883, "1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64,
            "/work", "/attempts", "gpt-6.1-sol", "medium",
        )
        workspace = "00000000-0000-4000-8000-000000000001"
        project = "00000000-0000-4000-8000-000000000002"
        self.route = ProviderRoute(
            "fixture-review", "codex", "codex", self.profile.model, "a" * 64, "b" * 64,
            "c" * 64, "d" * 64, workspace, project, repo, frozenset({"review"}),
        )
        self.turn = TurnKey(
            self.issue.id, self.stage.stage, self.stage.run, self.stage.attempt,
            "f" * 32, self.route.client, self.route.model,
        )
        self.author = {
            "issue_id": self.issue.id, "identifier": self.issue.identifier,
            "run": self.stage.run, "attempt": 0, "scope_sha256": self.stage.scope_sha256,
            "state": "investigate", "kind": "worker", "phase": "complete",
            "target": self.stage.stage, "report_posted": True, "session_id": "fixture-author-session",
            "report": {"routing": {
                "issue": self.issue.identifier, "state": "investigate", "run": self.stage.run,
            }},
        }
        self.save_settlement(self.author)
        pool_request = PoolRequest(
            LinearKey(workspace, project, self.issue.id), repo,
            sha256(json.dumps(self.binding, sort_keys=True).encode()).hexdigest(),
            self.stage.scope_sha256, self.turn.invocation, "ordinary-software", "review", "new",
            (self.route.route_id,), author_account_sha256="e" * 64,
        )
        self.choice = PoolSelection(self.route, RouteAvailability(
            self.route, pool_request, "available", 1, 1, "f" * 64, True, True, True,
        ), None)
        self.custody = ReviewCustody(
            self.root / "reviewer", AuthorityIdentity("fixture", "a" * 64, "b" * 64, "reviewer"),
            self.profile.reviewer_uid, os.geteuid(),
        )
        self.trust = OrdinaryPoolReviewTrust(
            os.geteuid(), self.root / "capacity", {
                "symphony": {"provider_proof_ttl_seconds": 60, "max_concurrent_agents": 1,
                             "provider_session_ceiling": 1, "cpu_budget_millis": 2000,
                             "memory_budget_bytes": 10_000, "io_slots": 1},
                "host": {"cpu_reserve": 0, "memory_reserve_bytes": 0, "disk_reserve_bytes": 0},
            },
            Mock(side_effect=AssertionError("Legacy synchronous provider proof was called")),
            lambda: {"cpu_millis": 2000, "available_memory_bytes": 10_000,
                     "available_disk_bytes": 10_000},
            {"cpu_millis": 10, "memory_bytes": 1000, "io_slots": 1, "output_bytes": 100},
            self.profile.role_policy_sha256, self.profile.fingerprint(),
            self.profile.reviewer_uid, operations,
        )

        async def quota():
            self.assertIs(asyncio.current_task(), self.core._tasks[self.issue.id])
            return {"route": "codex-chatgpt", "available": True,
                    "checked_at": time.time(), "session_ceiling": 1}

        self.quota = AsyncMock(side_effect=quota)

    def checkpoint(self):
        upstream = self.root / "origin.git"
        git = publication.git
        git(self.root, "init", "--bare", "-q", str(upstream))
        git(self.workspace, "init", "-q", "--initial-branch=develop")
        (self.workspace / "proof.md").write_text("baseline\n")
        git(self.workspace, "add", "proof.md")
        git(self.workspace, "commit", "-qm", "fixture baseline")
        git(self.workspace, "push", "-q", str(upstream), "HEAD:refs/heads/develop")
        git(self.workspace, "update-ref", "refs/remotes/origin/develop", "HEAD")
        git(self.workspace, "remote", "add", "origin", self.authority["origin"])
        (self.workspace / "proof.md").write_text("reviewed\n")

        def disposable_remote(path, *args):
            if args == ("ls-remote", "--exit-code", "origin", "refs/heads/develop"):
                return git(path, "ls-remote", "--exit-code", str(upstream), "refs/heads/develop")
            return git(path, *args)

        with patch.object(publication, "git", side_effect=disposable_remote):
            return publication.checkpoint(
                self.workspace, self.issue, 3, self.authority | {"role": "review"}, [],
            )

    def fixture_core(self):
        linear = SimpleNamespace(
            fetch_issue=AsyncMock(return_value=self.issue),
            _graphql=AsyncMock(return_value={"issue": {
                "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            }}),
        )
        core = SimpleNamespace(
            cfg=SimpleNamespace(
                tracker=SimpleNamespace(project_slug="fixture"),
                active_linear_states=lambda: [self.issue.state], delivery=self.authority,
            ),
            _ensure_linear_client=lambda: linear,
            _states_for=lambda _: {self.stage.stage: SimpleNamespace(publication={"role": "review"})},
            project_name="UIF", pool=None, claimed={self.issue.id},
            _slot_held={self.issue.id}, _pending_gates={},
            running={self.issue.id: self.attempt}, _tasks={self.issue.id: self.task},
        )
        for name in ("_delivery_authority", "_publication_current_issue", "_publication_comments"):
            setattr(core, name, getattr(Orchestrator, name).__get__(core))
        return core

    def save_settlement(self, value):
        publication.save(self.workspace, Path(".stokowski/settlement.json"), value)

    async def assert_current(self):
        if not _owns_stage(self.core, self.issue, self.attempt, asyncio.current_task()):
            raise Unavailable("Disposable Core owner changed")
        current = await self.core._publication_current_issue(self.issue)
        self.assertEqual(publication.scope(current), self.stage.scope_sha256)

    async def capture(self):
        # IsolatedAsyncioTestCase uses separate tasks for setup and the test.
        self.core._tasks[self.issue.id] = asyncio.current_task()
        return await _capture_native_review(
            self.core, self.issue, self.stage, publication, self.assert_current,
        )

    def model_call(self, retain_request):
        task = asyncio.current_task()

        def owns_review_dispatch():
            return _owns_stage(self.core, self.issue, self.attempt, task)

        return ModelCall(self.turn, self.stage, "", None, None, self.assert_current, retain_request,
                         owns_review_dispatch=owns_review_dispatch)

    def owner(self):
        return OrdinaryPoolReviewOwner(
            custody=self.custody, trust=self.trust, record_root=self.records,
            pool_class=self.pool_module.Pool,
            prepare_launch=Mock(side_effect=AssertionError("Legacy launch used for current Core review")),
            admission_errors=(self.pool_module.AdmissionError,),
            core_profile=self.profile, core_route=self.route, core_provider=self.quota,
            core_timeout_seconds=60, core_slot_root=self.slots,
        )

    def events(self):
        database = self.trust.pool_root / "state.sqlite"
        if not database.exists():
            return []
        with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
            return db.execute("SELECT id, event FROM events ORDER BY sequence").fetchall()

    def approval(self):
        return {
            "summary": "Reviewed the entire change to the disposable proof.",
            "verdict": "approve",
            "claims": [{"claim": "Proof text changed as requested",
                        "source": "proof.md", "evidence": "Exact candidate diff"}],
            "routing": {
                **self.binding, "scope": "full-original-issue", "scope_complete": True,
                "unresolved_findings": [], "remaining_human_decision": False,
            },
        }

    def review_intent(self):
        return {
            "issue_id": self.issue.id, "identifier": self.issue.identifier, "kind": "worker",
            "phase": "report-unknown", "state": self.stage.stage, "run": self.stage.run,
            "scope_sha256": self.stage.scope_sha256, "attempt": self.stage.attempt,
            "provider_intent": {
                "invocation": self.turn.invocation, "route_id": self.route.route_id,
                "client": self.route.client, "model": self.route.model, "role": "review",
                "selected_route": asdict(self.route) | {"roles": ["review"]},
            },
        }

    async def test_posted_author_uses_one_pool_original_and_recovers_for_publication(self):
        reservation = await self.capture()
        self.assertEqual(json.loads(reservation.author_settlement_json), self.author)
        # Core writes the current review intent after capturing the posted author.
        intent = self.review_intent()
        self.save_settlement(intent)
        retained = None
        submitted = Mock()
        terminal_result = None

        def retain(fields):
            nonlocal retained
            retained = GuardedNativeReviewRequest(**(fields | {"turn": self.turn}))
            self.save_settlement(intent | {"guarded_review_request": fields})

        call = self.model_call(retain)

        async def send_via(owner):
            def client_factory(route, profile, *, timeout_seconds, assert_current=None):
                async def submit(request, prompt):
                    await assert_current(request)
                    original = owner.lookup_core_review(request, route=route)
                    submitted(original["slot"])
                    raise OSError("disposable guard acknowledgement lost")

                async def observe(request):
                    if assert_current is not None:
                        await assert_current(request)
                    # The guard challenges Core on its first observation.
                    self.assertIsNotNone(owner.lookup_core_review(request, route=route))
                    if terminal_result is not None:
                        return terminal_result
                    if submitted.called:
                        return GuardedNativeReviewState.PENDING
                    return None

                return GuardedNativeReviewPort(route, profile, submit, observe)

            port = bind_guarded_native_review_site_port(
                self.route, self.profile.fingerprint(), timeout_seconds=5,
                client_factory=client_factory, core_pool_owner=owner,
            )
            sender = await reserve_guarded_native_review(
                publication, self.stage, self.choice, reservation, port,
            )
            self.assertIsNotNone(sender)
            return await sender.invoke(call)

        owner = self.owner()
        store_original = pool_owner._retain_handoff_original

        def interrupt_after_admit(root, name, raw, limit):
            if name.endswith(".core-admitted"):
                raise OSError("disposable owner stopped before persisting the admission marker")
            return store_original(root, name, raw, limit)

        with patch.object(pool_owner, "_retain_handoff_original", side_effect=interrupt_after_admit):
            with self.assertRaises(UnconfirmedTurn):
                await send_via(owner)
        request = retained
        self.assertIsNotNone(request)
        original = request.original()
        lease_id = "ordinary-review-" + original
        self.addCleanup(owner._release_fence, original)
        retained_record = decode((self.records / (original + ".core-review")).read_bytes())
        self.assertEqual(owner.lookup_core_review(request, route=self.route), retained_record["runner_request"])
        self.assertIsNone(owner.lookup_active_core_review(request, route=self.route))
        submitted.assert_not_called()
        self.assertEqual([event for event in self.events() if event[1] == "admitted"], [(lease_id, "admitted")])

        prior_events = self.events()
        reopened = self.owner()
        self.addCleanup(reopened._release_fence, original)
        with self.assertRaises(UnconfirmedTurn):
            await send_via(reopened)
        self.assertEqual(self.events(), prior_events)
        launch = reopened.lookup_core_review(request, route=self.route)
        self.assertEqual(launch["lease_id"], lease_id)
        slot = self.slots / launch["slot"]
        sealed = decode((slot / "launch.json").read_bytes())
        self.assertEqual(sealed["key"]["original_id"], original)
        self.assertEqual(sealed["key"]["lease_id"], lease_id)
        self.assertEqual(sealed["policy_sha256"], self.profile.role_policy_sha256)
        self.assertEqual(launch["launch_sha256"], digest(sealed))
        projected = slot / "projection"
        self.assertEqual((projected / "proof.md").read_text(), "reviewed\n")
        self.assertFalse((projected / ".git").exists())
        self.assertFalse((projected / ".stokowski").exists())

        self.assertTrue(reopened._release_fence(original))
        reopened = self.owner()
        self.addCleanup(reopened._release_fence, original)
        self.assertEqual(reopened.lookup_core_review(request, route=self.route), launch)
        before = self.events()
        for changed, route in (
            (replace(request, reviewer_account_sha256="9" * 64), self.route),
            (request, replace(self.route, credential_epoch_sha256="9" * 64)),
            (replace(request, candidate="9" * 40), self.route),
        ):
            with self.subTest(changed=changed.candidate, route=route.route_id), self.assertRaises(Hold):
                reopened.lookup_core_review(changed, route=route)
        with self.assertRaises(UnconfirmedTurn):
            await send_via(reopened)
        self.assertEqual(self.events(), before)
        self.quota.assert_awaited_once()
        self.trust.provider.assert_not_called()
        submitted.assert_called_once_with(launch["slot"])

        terminal_result = GuardedNativeReviewResult(request, "fixture-review-session", json.dumps(self.approval()))
        terminal = {"state": "exited-clean", "request": launch["launch_sha256"], "exit_code": 0}
        receipt = {"state": terminal["state"], "request_sha256": terminal["request"],
                   "receipt_sha256": digest(terminal), "exit_code": 0, "terminal": terminal}
        with self.assertRaises(Hold):
            reopened.settle_core_review(request, receipt | {"receipt_sha256": "9" * 64}, route=self.route)
        with patch.object(self.pool_module.Pool, "finish", side_effect=OSError("stopped after terminal journal")):
            with self.assertRaisesRegex(OSError, "terminal journal"):
                reopened.settle_core_review(request, receipt, route=self.route)
        terminal_path = self.records / (original + ".core-terminal")
        self.assertEqual(decode(terminal_path.read_bytes()), receipt)
        self.assertEqual(self.events(), before)
        restarted = self.owner()
        self.addCleanup(restarted._release_fence, original)
        wrong_terminal = terminal | {"exit_code": 1}
        with self.assertRaises(Hold):
            restarted.settle_core_review(
                request,
                receipt | {"exit_code": 1, "receipt_sha256": digest(wrong_terminal), "terminal": wrong_terminal},
                route=self.route,
            )
        self.assertEqual(self.events(), before)
        restarted.settle_core_review(request, receipt, route=self.route)
        restarted.settle_core_review(request, receipt, route=self.route)
        result = await send_via(self.owner())
        self.quota.assert_awaited_once()
        submitted.assert_called_once_with(launch["slot"])
        rows = self.pool_module.Pool(self.trust.pool_root, self.trust.capacity).status()
        self.assertEqual([(row["id"], row["status"], row["outcome"]) for row in rows],
                         [(lease_id, "finished", "succeeded")])
        self.assertEqual(rows[0]["binding"]["head"], self.binding["candidate"])
        self.assertEqual(rows[0]["binding"]["branch"], self.binding["branch"])
        self.assertEqual(rows[0]["binding"]["write_roots"], [])
        self.assertEqual(rows[0]["binding"]["read_roots"], [str(self.workspace)])

        report = core_report.load(self.workspace, result.text)
        self.assertFalse(publication.retain_acceptance(
            self.workspace, self.issue, self.stage.run,
            report | {"routing": report["routing"] | {"candidate": "9" * 40}},
        ))
        self.assertTrue(publication.retain_acceptance(self.workspace, self.issue, self.stage.run, report))
        record = publication.accepted(
            self.workspace, self.issue, self.stage.run, self.authority | {"role": "publish"},
        )
        record["publication_intent"] = publication.publication_intent(record)
        publication.save(self.workspace, publication.RECORD, record)
        publish_stage = replace(self.stage, stage="publish", role="publish", permission_mode="workspace-write")
        registration = register_native_git_publication(
            publish_stage, runner="github", model="protected-native-git", publication=publication,
        )
        self.assertEqual(registration.binding.candidate, request.candidate)
        self.assertEqual(registration.operation, record["publication_intent"]["operation"])

    async def test_historical_or_uncertain_author_cannot_enter_current_capacity(self):
        self.save_settlement(self.author | {"phase": "report-unknown", "report_posted": False})
        with self.assertRaisesRegex(Unavailable, "author settlement"):
            await self.capture()
        self.assertEqual(self.events(), [])
        self.assertFalse(self.slots.exists())
        self.quota.assert_not_awaited()

    async def test_changed_candidate_and_lost_current_claim_cannot_enter_capacity(self):
        reservation = await self.capture()
        submit, observe = AsyncMock(), AsyncMock()
        port = GuardedNativeReviewPort(
            self.route, self.profile.fingerprint(), submit, observe, core_pool_owner=self.owner(),
        )
        sender = await reserve_guarded_native_review(publication, self.stage, self.choice, reservation, port)
        call = self.model_call(Mock())
        (self.workspace / "proof.md").write_text("changed after checkpoint\n")
        publication.git(self.workspace, "commit", "-qam", "different candidate")
        with self.assertRaisesRegex(Unavailable, "candidate evidence"):
            await sender.invoke(call)
        self.core.claimed.clear()
        with self.assertRaisesRegex(Unavailable, "owner changed"):
            await sender.invoke(call)
        observe.assert_not_awaited()
        submit.assert_not_awaited()
        self.quota.assert_not_awaited()
        self.assertEqual(self.events(), [])
        self.assertFalse(self.slots.exists())

    async def test_changed_provider_intent_during_quota_read_holds_before_admission(self):
        reservation = await self.capture()
        intent = self.review_intent()
        self.save_settlement(intent)
        retained = {}

        def retain(request):
            retained.update(request)
            self.save_settlement(intent | {"guarded_review_request": request})

        async def quota_with_stale_custody():
            await asyncio.sleep(0)
            drifted = intent["provider_intent"] | {"invocation": "a" * 32}
            self.save_settlement(intent | {"provider_intent": drifted, "guarded_review_request": retained})
            return {"route": "codex-chatgpt", "available": True,
                    "checked_at": time.time(), "session_ceiling": 1}

        self.quota.side_effect = quota_with_stale_custody
        submit, observe = AsyncMock(), AsyncMock()
        port = GuardedNativeReviewPort(
            self.route, self.profile.fingerprint(), submit, observe, core_pool_owner=self.owner(),
        )
        sender = await reserve_guarded_native_review(publication, self.stage, self.choice, reservation, port)
        call = self.model_call(retain)
        with self.assertRaises(UnconfirmedTurn):
            await sender.invoke(call)
        self.quota.assert_awaited_once()
        observe.assert_not_awaited()
        submit.assert_not_awaited()
        self.assertEqual(self.events(), [])
        self.assertFalse(self.slots.exists())
        self.assertEqual(list(self.records.iterdir()), [])
