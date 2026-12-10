from contextvars import ContextVar
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import AuthorityIdentity, ClaimFence, Completion, Lease, ReleaseReceipt, ReleaseRequest, Scope, SourcePin
from uif.handoff_store import Hold, decode, digest
from uif.provider_pool import ProviderRoute
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission
from uif.stokowski_writable_author_runtime import AuthorControlCompletion, bind_writable_author_runtime

_MODULE = "uif.stokowski_writable_author_runtime"


class WritableAuthorRuntimeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.workspace = self.root / "UIF-42"
        self.workspace.mkdir(mode=0o700)
        (self.workspace / ".git").mkdir(mode=0o700)
        self.issue = SimpleNamespace(id="00000000-0000-4000-8000-000000000042", identifier="UIF-42")
        identity = AuthorityIdentity("authority", "a" * 64, "b" * 64, "native")
        key = LinearKey("670a0a00-5534-469a-86d8-ed1077cd0000",
                        "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", self.issue.id)
        scope = Scope("1447590493", key)
        source = SourcePin("maldous/uif", "develop", "a" * 40, "b" * 40, "c" * 40)
        fence = ClaimFence(scope, source, identity.session_id, 4, 1, "lease", identity.authority_id,
                           identity.deployment_sha256, identity.policy_sha256)
        self.claim = NativeClaim("UIF", "opaque-attempt", Lease(fence, 1100))
        self.assignment = NativeAssignment(scope, source, "c" * 64, "d" * 64, 4,
                                           (self.claim.attempt_id,), expected_grant_sha256="e" * 64)
        st = self.workspace.stat()
        inode = st.st_dev, st.st_ino
        self.admission = WritableNativeAuthorAdmission("UIF", self.issue.identifier, self.assignment,
                                                        self.workspace, inode, ("src/owned.py",), "f" * 64)
        self.route = ProviderRoute("exact", "codex", "codex", "writer", "1" * 64, "2" * 64, "3" * 64,
                    "4" * 64, key.workspace_id, key.project_id, source.repository, frozenset({"author"}))
        self.remote = SimpleNamespace(
            identity=identity, read_claim=Mock(return_value=self.claim), acquire=Mock(return_value=self.claim),
            verify_claim=Mock(return_value=True), clock=Mock(return_value=datetime.fromtimestamp(1000, timezone.utc)),
            submit_journaled_historical_release=Mock(), observe_release_in_realm=Mock(return_value=None),
            status=Mock(return_value={"installation_sha256": "1" * 64, "commissioned_sha256": "1" * 64}),
            transport=SimpleNamespace(request=Mock()))
        self.remote.historical_release_request = lambda completion: ReleaseRequest(
            identity, completion, digest({"release": asdict(completion)}))
        self.composition = SimpleNamespace(remote=self.remote, _running=ContextVar("running", default=None),
                                           _private_postimages={}, _seen_fences={})
        self.owner = SimpleNamespace(project_name="UIF", running={}, retry_attempts={}, claimed=set(),
            _issue_state_runs={self.issue.id: 3}, _finish_worker_bookkeeping=Mock(), _save_settlement=Mock(),
            cfg=SimpleNamespace(workspace=SimpleNamespace(resolved_root=lambda: self.root)),
            pool=SimpleNamespace(is_paused=Mock(return_value=False)))
        self.read_admission = Mock(return_value=self.admission)
        self.retained_admission = Mock(return_value=self.admission)
        self.observe_workspace = Mock()
        self.read_control = AsyncMock(return_value=None)
        self.callbacks = self.restart()
        self.provider = {"route_id": self.route.route_id, "client": self.route.client, "model": self.route.model,
                         "role": "author", "invocation": "0" * 32, "session_id": "provider-session",
                         "author_workspace_receipt": "{}"}
        self.attempt = SimpleNamespace(attempt=0, status="succeeded", state_name="investigate",
            workspace_path=str(self.workspace), native_provider_receipt=self.provider,
            settlement_record={"provider_receipt": self.provider, "scope_sha256": self.assignment.scope_sha256,
                "scoped_author_original": {"attempt_id": self.claim.attempt_id,
                    "scope_sha256": self.assignment.scope_sha256,
                    "workspace_sha256": self.admission.placement_sha256}})
        self.receipt = SimpleNamespace(issue_id=self.issue.id, identifier=self.issue.identifier,
            scope_sha256=self.assignment.scope_sha256, stage="investigate", role="author", run=3, attempt=0,
            base_commit=source.head, workspace_directory=inode, preimage=(SimpleNamespace(path="src/owned.py"),))
        self.evidence = self.workspace / ".git/uif-original-effects"

    def restart(self, **kwargs):
        return bind_writable_author_runtime(composition=self.composition, native_uid=1000,
            read_admission=self.read_admission, observe_workspace=self.observe_workspace,
            resolve_terminal_route=lambda admission, provider: self.route, read_control_completion=self.read_control,
            read_retained_decision=self.retained_admission, **kwargs)

    def enter(self):
        self.remote.read_claim.side_effect = (None, self.claim)
        with patch(_MODULE + "._placement"):
            with self.callbacks.bind_author_dispatch(self.owner, self.issue, self.admission):
                pass
        self.remote.read_claim.side_effect = None

    async def settle(self, *, cold=False, verify=False):
        self.owner.running[self.issue.id] = self.attempt
        self.owner.claimed.add(self.issue.id)
        with patch(_MODULE + ".restore_native_author_receipt", return_value=self.receipt), patch(
                _MODULE + ".observe_author_candidate", return_value="b" * 64):
            args = (self.owner, self.issue, self.attempt, None if cold else self.admission)
            if verify:
                return await self.callbacks.settle_author_dispatch(*args)
            def proof(*_, **__):
                original, = self.evidence.glob("*.author-only-terminal")
                return decode(original.read_bytes())["candidate_sha256"]
            with patch(_MODULE + ".read_author_terminal_proof", side_effect=proof):
                return await self.callbacks.settle_author_dispatch(*args)

    async def test_bind_acquires_exact_original_and_restores_core_context(self):
        self.assertIsNone(self.callbacks.resolve_author_admission(self.claim))
        self.remote.read_claim.side_effect = (None, self.claim)
        with patch(_MODULE + "._placement") as placement:
            with patch(_MODULE + ".workspace_recovery_digest", return_value="a" * 64):
                with self.callbacks.bind_author_dispatch(self.owner, self.issue, self.admission):
                    self.assertEqual(self.composition._running.get(), (self.assignment, self.claim))
        self.remote.acquire.assert_called_once_with(self.assignment, self.claim.attempt_id, project="UIF")
        self.assertEqual(placement.call_count, 2)
        self.assertIsNone(self.composition._running.get())
        with patch(_MODULE + "._placement"):
            self.assertEqual(self.callbacks.resolve_author_admission(self.claim), self.admission)
        self.assertIsNone(self.callbacks.resolve_author_admission(
            replace(self.claim, attempt_id="wrong-attempt")))
        self.assertIsNone(self.callbacks.resolve_author_admission(
            replace(self.claim, lease=replace(self.claim.lease,
                fence=replace(self.claim.lease.fence, generation=2)))))

    async def test_same_live_unentered_original_restores_without_acquire_or_new_marker(self):
        self.enter()
        before = {p.name:p.read_bytes() for p in self.evidence.iterdir()}
        self.read_admission.return_value = None
        self.remote.acquire.reset_mock()
        for cold in (False, True):
            if cold:
                self.callbacks = self.restart()
            with patch(_MODULE + "._placement"):
                self.assertEqual(self.callbacks.read_dispatch_admission("UIF", self.issue.id,
                    self.assignment.scope_sha256), self.admission)
                with self.callbacks.bind_author_dispatch(self.owner, self.issue, self.admission):
                    self.assertEqual(self.composition._running.get(), (self.assignment, self.claim))
        self.remote.acquire.assert_not_called()
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.evidence.iterdir()})
        self.assertFalse((self.workspace / ".stokowski").exists())

    async def test_retained_original_denies_changed_fence_expiry_or_unproven_workspace(self):
        self.enter()
        self.read_admission.return_value = None
        self.remote.acquire.reset_mock()
        reader = lambda:self.callbacks.read_dispatch_admission("UIF", self.issue.id,
                                                              self.assignment.scope_sha256)
        with patch(_MODULE + "._placement"):
            for claim in (replace(self.claim, lease=replace(self.claim.lease, expires_at=999)),
                          replace(self.claim, lease=replace(self.claim.lease,
                              fence=replace(self.claim.lease.fence, generation=2))), None):
                self.remote.read_claim.return_value = claim
                self.assertIsNone(reader())
            self.remote.read_claim.return_value = self.claim
            (self.workspace / "changed.txt").write_text("changed")
            self.assertIsNone(reader())
            (self.workspace / "changed.txt").unlink()
            (self.evidence / "possible-provider-original").write_text("unknown")
            self.assertIsNone(reader())
            (self.evidence / "possible-provider-original").unlink()
            (self.workspace / ".stokowski").mkdir()
            (self.workspace / ".stokowski/settlement.json").write_text('{"provider_intent":{}}')
            self.assertIsNone(reader())
        self.remote.acquire.assert_not_called()

    async def test_retained_original_never_takes_over_active_task(self):
        self.enter()
        self.owner._tasks = {self.issue.id:SimpleNamespace(done=lambda:False)}
        self.remote.acquire.reset_mock()
        with patch(_MODULE + "._placement"), self.assertRaisesRegex(Hold,"writable_author_existing_native_original"):
            with self.callbacks.bind_author_dispatch(self.owner,self.issue,self.admission):
                self.fail("active task was taken over")
        self.remote.acquire.assert_not_called()

    async def test_normal_selection_reenters_live_original_and_reaches_worker(self):
        from test_stokowski_scoped_author_launcher import ScopedAuthorLauncherTests
        from uif.stokowski_cloudflare.native_composition import NativeComposition
        from types import MethodType
        self.enter()
        self.read_admission.return_value = None
        self.remote.acquire.reset_mock()
        mounted = ScopedAuthorLauncherTests()
        mounted._setupAsyncioRunner()
        self.addCleanup(mounted._tearDownAsyncioRunner)
        mounted.setUp()
        self.addCleanup(mounted.doCleanups)
        self.issue.state, self.issue.blocked_by = "Todo", []
        mounted.issue, mounted.author, mounted.root = self.issue, self.admission, self.root
        mounted.publication.scope = lambda _:self.assignment.scope_sha256
        self.remote.routes = {}
        mounted.lifecycle.remote = self.remote
        mounted.lifecycle.current = MethodType(NativeComposition.current,mounted.lifecycle)
        mounted.lifecycle.installation = lambda:{"assignments":{}, "coordinator_epoch":4,
            "workspace_id":self.assignment.scope.key.workspace_id}
        self.remote.observe_native_assignment = Mock(return_value={"authority":asdict(self.remote.identity),
            "installation_sha256":"1"*64,"coordinator_epoch":4,"state":"owned"})
        self.composition = mounted.lifecycle
        self.callbacks = self.restart()
        mounted.lifecycle.install_writable_author_runtime(self.callbacks)
        mounted.admit, mounted.bind = self.callbacks.read_dispatch_admission, self.callbacks.bind_author_dispatch
        mounted.owner._slot_held = {self.issue.id}
        mounted.owner.claimed = set()
        entered = []
        async def worker(owner, issue, attempt):
            self.assertIs(owner.running[issue.id],attempt)
            self.assertEqual(self.composition.current(issue.id),self.claim)
            entered.append(attempt.state_name)
        mounted.orchestration.Orchestrator._run_worker = worker
        with patch(_MODULE + "._placement"):
            mounted.authorize = mounted.mount(assess_only=False)
            self.assertTrue(mounted.owner._is_eligible(self.issue))
            self.assertEqual(mounted.owner._dispatch(self.issue),"registered")
            await mounted.owner._tasks[self.issue.id]
        self.assertEqual(entered,["investigate"])
        self.remote.acquire.assert_not_called()

    async def test_second_issue_initial_admission_never_uses_first_issue_reclaim_source(self):
        from uif.stokowski_writable_author_runtime import ReclaimedAuthorAdmissionSource
        second = "3d53f929-d54c-47ec-8266-88b10d26ea81"
        key = replace(self.assignment.scope.key, issue_id=second)
        assignment = replace(self.assignment, scope=replace(self.assignment.scope,key=key))
        admission = replace(self.admission, issue_identifier="UIF-1383", assignment=assignment,
                            workspace=self.root/"UIF-1383")
        self.read_admission.return_value = admission
        forbidden = Mock(side_effect=AssertionError("first issue successor was queried"))
        inputs = ReclaimedAuthorAdmissionSource(forbidden,forbidden,forbidden)
        self.callbacks = self.restart(read_reclaimed_admission=inputs)
        self.assertEqual(self.callbacks.read_dispatch_admission("UIF",second,assignment.scope_sha256),admission)
        forbidden.assert_not_called()
        self.remote.acquire.assert_not_called()

    async def test_generation_two_reclaims_then_restores_exact_original(self):
        from uif.stokowski_writable_author_runtime import ReclaimedAuthorAdmissionSource
        self.enter()
        previous = self.admission
        old_bytes = {p.name:p.read_bytes() for p in self.evidence.iterdir()}
        assignment = replace(self.assignment, attempts=("successor-author",), reconstruction_sha256="8"*64,
            previous=self.claim.lease, previous_completion_sha256="9"*64, expected_grant_sha256=None)
        admission = replace(self.admission, assignment=assignment)
        claim = replace(self.claim, attempt_id="successor-author", lease=replace(self.claim.lease,
            fence=replace(self.claim.lease.fence, generation=2, lease_id="successor-lease")))
        inputs = ReclaimedAuthorAdmissionSource(lambda *a:admission, lambda *a:admission, lambda *a:previous)
        self.callbacks = self.restart(read_reclaimed_admission=inputs)
        self.read_admission.return_value = None
        self.remote.original_lease = Mock(side_effect=Hold("authority_original_reclaim_unverified"))
        self.remote.acquire.reset_mock()
        def acquire(*args,**kwargs):
            self.remote.read_claim.return_value = claim
            return claim
        self.remote.acquire.side_effect = acquire
        with patch(_MODULE + "._placement"):
            self.assertEqual(self.callbacks.read_dispatch_admission("UIF",self.issue.id,
                assignment.scope_sha256),admission)
            with self.callbacks.bind_author_dispatch(self.owner,self.issue,admission):
                self.assertEqual(self.composition._running.get(),(assignment,claim))
            self.remote.acquire.assert_called_once_with(assignment,"successor-author",project="UIF")
            self.remote.acquire.reset_mock()
            self.remote.original_lease.side_effect = None
            self.remote.original_lease.return_value = claim.lease
            self.callbacks = self.restart(read_reclaimed_admission=inputs)
            self.assertEqual(self.callbacks.read_dispatch_admission("UIF",self.issue.id,
                assignment.scope_sha256),admission)
            with self.callbacks.bind_author_dispatch(self.owner,self.issue,admission):
                self.assertEqual(self.callbacks.resolve_author_admission(claim),admission)
            self.remote.acquire.assert_not_called()
            reviewed = replace(claim,attempt_id="independent-review")
            self.assertEqual(self.callbacks.observe_author_workspace(reviewed,assignment),
                             (admission,self.observe_workspace.return_value))
        self.assertEqual(old_bytes,{p.name:p.read_bytes() for p in self.evidence.iterdir()
                                   if p.name in old_bytes})
        self.assertEqual(len(list(self.evidence.iterdir())),2)
        self.second_admission,self.second_claim=admission,claim

    async def test_third_generation_keeps_exact_root_marker_ancestry(self):
        await self.test_generation_two_reclaims_then_restores_exact_original()
        from uif.stokowski_writable_author_runtime import ReclaimedAuthorAdmissionSource,AuthorAncestorMarker
        import hashlib
        second=self.second_admission;prior=self.second_claim
        third=replace(second,assignment=replace(second.assignment,attempts=('third-author',),
            reconstruction_sha256='7'*64,previous=prior.lease,previous_completion_sha256='6'*64))
        claim=replace(prior,attempt_id='third-author',lease=replace(prior.lease,
            fence=replace(prior.lease.fence,generation=3,lease_id='third-lease')))
        markers=[]
        for path in self.evidence.iterdir():
            raw=path.read_bytes();row=decode(raw)
            markers.append(AuthorAncestorMarker(row['fence']['generation'],path.name.split('.')[0],
                hashlib.sha256(raw).hexdigest(),row['baseline_sha256']))
        ancestors=Mock(return_value=tuple(sorted(markers,key=lambda m:m.generation)))
        inputs=ReclaimedAuthorAdmissionSource(lambda *a:third,lambda *a:third,lambda *a:second,ancestors)
        self.callbacks=self.restart(read_reclaimed_admission=inputs)
        self.remote.original_lease.side_effect=Hold('authority_original_reclaim_unverified')
        def acquire(*a,**k):self.remote.read_claim.return_value=claim;return claim
        self.remote.acquire.side_effect=acquire
        with patch(_MODULE+'._placement'):
            with self.callbacks.bind_author_dispatch(self.owner,self.issue,third):pass
        self.remote.acquire.assert_called_once_with(third.assignment,'third-author',project='UIF')
        self.remote.acquire.reset_mock();self.remote.original_lease.side_effect=None
        self.remote.original_lease.return_value=claim.lease
        self.callbacks=self.restart(read_reclaimed_admission=inputs)
        with patch(_MODULE+'._placement'):
            with self.callbacks.bind_author_dispatch(self.owner,self.issue,third):pass
            ancestors.return_value=ancestors.return_value[1:]
            self.callbacks=self.restart(read_reclaimed_admission=inputs)
            with self.assertRaises(Hold):
                with self.callbacks.bind_author_dispatch(self.owner,self.issue,third):pass
        self.remote.acquire.assert_not_called()
        self.assertEqual(len(list(self.evidence.iterdir())),3)

    async def test_bad_admission_or_prior_claim_inhibits_acquisition(self):
        self.read_admission.return_value = None
        with self.assertRaises(Hold):
            with self.callbacks.bind_author_dispatch(self.owner, self.issue, self.admission):
                self.fail("unexpected dispatch")
        self.read_admission.return_value = self.admission
        with patch(_MODULE + "._placement"):
            with self.assertRaises(Hold):
                with self.callbacks.bind_author_dispatch(self.owner, self.issue, self.admission):
                    self.fail("unexpected dispatch")
        self.remote.acquire.assert_not_called()

    async def test_unknown_control_retains_terminal_without_release_or_transition(self):
        self.enter()
        self.assertFalse(await self.settle())
        saved, = self.evidence.glob("*.author-only-terminal")
        self.assertIsNone(decode(saved.read_bytes())["successor"])
        self.assertEqual(self.attempt.status, "settling")
        self.remote.submit_journaled_historical_release.assert_not_called()
        self.owner._finish_worker_bookkeeping.assert_not_called()

    async def test_acceptance_without_exact_shared_receipt_does_not_release(self):
        self.enter()
        completion = Completion(self.claim.lease.fence, True, "9" * 64)
        self.read_control.side_effect = lambda _, sha: AuthorControlCompletion(completion, sha)
        self.remote.transport.request.return_value = None
        self.assertFalse(await self.settle())
        self.remote.submit_journaled_historical_release.assert_not_called()

    async def test_exact_control_and_verified_shared_completion_release_original(self):
        self.remote.read_claim.side_effect = (None, self.claim)
        with patch(_MODULE + "._placement"), patch(_MODULE + ".workspace_recovery_digest", return_value="a" * 64):
            with self.callbacks.bind_author_dispatch(self.owner, self.issue, self.admission):
                pass
        self.remote.read_claim.side_effect = None
        completed = self.approve_exact()
        self.assertTrue(await self.settle())
        completion, = completed
        self.remote.submit_journaled_historical_release.assert_called_once_with(
            self.remote.historical_release_request(completion), "1" * 64)
        released, = self.evidence.glob("*.author-only-release")
        self.assertEqual(decode(released.read_bytes())["completion"], asdict(completion))
        self.owner._finish_worker_bookkeeping.assert_called_once_with(self.issue, self.attempt)
        self.assertEqual(self.attempt.status, "controller-settled")
        self.assertIsNone(self.callbacks.resolve_author_admission(self.claim))
        self.assertNotIn(self.issue.id, self.owner.claimed)

    def approve_exact(self):
        completed = []
        def approve(claim, original_sha):
            candidate_sha = digest({"schema": "uif.author-only-completion/1",
                "fence": asdict(claim.lease.fence), "attempt_id": claim.attempt_id,
                "claim_request_id": self.assignment.claim(self.remote.identity).request_id,
                "grant_sha256": self.assignment.expected_grant_sha256,
                "original_sha256": original_sha, "candidate_sha256": decode(next(self.evidence.glob("*.author-only-terminal")).read_bytes())["candidate_sha256"], "successor": None})
            completion = Completion(claim.lease.fence, True, candidate_sha)
            completed.append(completion)
            self.remote.transport.request.return_value = asdict(completion)
            self.remote.submit_journaled_historical_release.return_value = ReleaseReceipt(
                "uif.shared-lease.release/3", "original", "8" * 64, completion)
            return AuthorControlCompletion(completion, original_sha)
        self.read_control.side_effect = approve
        return completed

    async def test_cold_retained_author_result_recovers_without_provider_or_new_claim(self):
        self.enter()
        self.assertFalse(await self.settle())
        acquire_count = self.remote.acquire.call_count
        self.callbacks = self.restart()
        self.attempt.native_provider_receipt = None
        self.attempt.workspace_path = None
        self.approve_exact()
        self.assertTrue(await self.settle(cold=True))
        self.assertEqual(self.remote.acquire.call_count, acquire_count)
        self.assertEqual(self.attempt.status, "controller-settled")

    async def test_release_lost_reply_is_observed_after_restart_without_resubmit(self):
        self.enter()
        self.remote.submit_journaled_historical_release.side_effect = Hold("lost reply")
        completion = self.approve_exact()
        self.assertFalse(await self.settle())
        self.remote.read_claim.reset_mock()
        self.remote.read_claim.side_effect = Hold("original no longer active")
        self.remote.observe_release_in_realm.return_value = ReleaseReceipt(
            "uif.shared-lease.release/3", "original", "8" * 64, completion[0])
        self.callbacks = self.restart()
        self.assertTrue(await self.settle(cold=True))
        self.remote.read_claim.assert_not_called()
        self.remote.submit_journaled_historical_release.assert_called_once()
        self.remote.observe_release_in_realm.assert_called_once_with(
            self.remote.historical_release_request(completion[0]), "1" * 64)

    async def test_exact_no_route_without_provider_receipt_can_settle(self):
        self.enter()
        self.attempt.status = "failed"
        self.attempt.native_provider_no_start = "no-route"  # Wrong role does not qualify.
        self.attempt.native_provider_receipt = None
        self.attempt.settlement_record.pop("provider_receipt")
        self.assertFalse(await self.settle())
        self.attempt.native_author_no_start = "no-route"
        self.approve_exact()
        self.assertTrue(await self.settle(verify=True))
        terminal = decode(next(self.evidence.glob("*.author-only-terminal")).read_bytes())
        self.assertEqual(terminal["schema"], "uif.native-author-only-no-start/1")
        self.assertNotIn("provider_receipt", terminal)

    async def test_confirmed_no_start_with_checkout_change_stays_held(self):
        self.enter()
        self.attempt.status = "failed"
        self.attempt.native_author_no_start = "confirmed-not-invoked"
        self.attempt.native_provider_receipt = None
        self.attempt.settlement_record.pop("provider_receipt")
        self.attempt.settlement_record.update(provider_intent={"role": "author"}, provider_outcome="not-invoked")
        (self.workspace / "unexpected").write_text("possible effect")
        self.assertFalse(await self.settle(verify=True))
        self.read_control.assert_not_awaited()
        self.remote.submit_journaled_historical_release.assert_not_called()
