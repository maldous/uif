"""Offline composed crash-boundary rehearsal for scoped Author no-start settlement.

This imports the current recovery checkout.  It uses the real writable Author
runtime and the real scoped-launcher wrappers; only the Control and authority
edges are deterministic in-memory test ports.
"""
import asyncio
from contextvars import ContextVar
from copy import deepcopy
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import AuthorityIdentity, ClaimFence, Completion, Lease, ReleaseReceipt, ReleaseRequest, Scope, SourcePin
from uif.handoff_store import Hold, decode, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import configure
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_writable_author_runtime import AuthorControlCompletion, bind_writable_author_runtime
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class ComposedScopedAuthorCrashBoundaryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.issue = NS(id="00000000-0000-4000-8000-000000000042", identifier="UIF-42",
                        state="In Progress", blocked_by=[])
        self.workspace = self.root / self.issue.identifier
        self.workspace.mkdir(mode=0o700)
        (self.workspace / ".git").mkdir(mode=0o700)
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
        info = self.workspace.stat()
        workspace = {"path": str(self.workspace), "device": info.st_dev, "inode": info.st_ino,
                     "git_config_sha256": "1" * 64, "prepared_tree_sha256": "2" * 64}
        self.admission = WritableNativeAuthorAdmission("UIF", self.issue.identifier, self.assignment,
            self.workspace, (info.st_dev, info.st_ino), ("src/owned.py",), digest(workspace))
        self.workspace_receipt = {"workspace": workspace,
                                  "workspace_receipt_sha256": self.admission.placement_sha256}
        self.remote = NS(
            identity=identity,
            read_claim=Mock(side_effect=lambda _project, _key, active: self.claim if active else None),
            acquire=Mock(return_value=self.claim), verify_claim=Mock(return_value=True),
            clock=Mock(return_value=datetime.fromtimestamp(1000, timezone.utc)),
            submit_journaled_historical_release=Mock(), observe_release_in_realm=Mock(),
            status=Mock(return_value={"installation_sha256": "1" * 64,
                                      "commissioned_sha256": "1" * 64}),
            transport=NS(request=Mock()),
        )
        self.remote.historical_release_request = lambda completion: ReleaseRequest(
            identity, completion, digest({"release": asdict(completion)}))
        self.composition = NS(remote=self.remote, _running=ContextVar("running", default=None),
                              _private_postimages={}, _seen_fences={})
        self.read_control = AsyncMock(return_value=None)
        self._new_runtime()

    def _new_runtime(self):
        self.runtime = bind_writable_author_runtime(
            composition=self.composition, native_uid=1000,
            read_admission=Mock(return_value=self.admission),
            read_retained_decision=Mock(return_value=self.admission),
            observe_workspace=Mock(return_value=self.workspace_receipt),
            resolve_terminal_route=self._unexpected_route,
            read_control_completion=self.read_control,
        )
        self._install_launcher()

    def _unexpected_route(self, *_):
        self.fail("no-start terminal must not resolve a provider route")

    def _install_launcher(self):
        test = self

        class Owner:
            project_name = "UIF"
            pool = NS(is_paused=lambda _: False)
            cfg = NS(linear_states=NS(active="In Progress"), hooks=NS(before_run=None),
                     terminal_linear_states=lambda: ["Done"],
                     workspace=NS(resolved_root=lambda: test.root))
            _release_slot = Mock()
            _announce_state = AsyncMock()
            _publish_run_report = AsyncMock()
            _handle_retry = AsyncMock()

            def __init__(self):
                self.running = {}
                self._tasks = {}
                self._pending_gates = {}
                self._issue_current_state = {}
                self._issue_state_runs = {test.issue.id: 3}
                self.retry_attempts = {}
                self._input_hold_repairs = {}
                self._slot_held = {test.issue.id}
                self.claimed = set()
                self._finish_worker_bookkeeping = Mock(side_effect=lambda issue, _: self.running.pop(issue.id))
                self._uif_request_refill = Mock()

            def _save_settlement(self, _issue, record):
                return record

            def _states_for(self, _issue):
                return {"investigate": NS(type="agent", permission_mode="plan", hooks=None,
                                           session="fresh", publication=None, runner="codex")}

            def _is_eligible(self, _issue, **_kwargs):
                return True

            def _dispatch(self, issue, _attempt_num=None):
                attempt = NS(state_name="investigate", attempt=0, status="failed",
                    native_author_no_start="no-route", workspace_path=str(test.workspace),
                    settlement_record={"kind": "worker", "phase": "report-unknown",
                        "state": "investigate", "issue_id": issue.id,
                        "scope_sha256": test.assignment.scope_sha256, "original_status": "failed"})
                self.running[issue.id] = attempt
                self.claimed.add(issue.id)
                self._tasks[issue.id] = asyncio.create_task(self._run_worker(issue, attempt))
                return "registered"

            async def _run_worker(self, issue, attempt):
                self._save_settlement(issue, attempt.settlement_record)
                return await self._on_worker_exit(issue, attempt)

            async def _on_worker_exit(self, _issue, _attempt):
                raise AssertionError("launcher did not install scoped settlement")

            async def _resume_settlement(self, _issue, _attempt):
                raise AssertionError("launcher did not install scoped resume")

        self.owner = Owner()
        lifecycle = NativeComposition(NS(routes={}), "/unused", managed_codex=None)
        lifecycle.managed_codex = object()
        lifecycle.assess_only_admission = Mock(return_value=None)
        lifecycle.ordinary_admissions = Mock(return_value={})
        lifecycle.selected = Mock(return_value=False)
        lifecycle.current = lambda issue_id: self.claim if self.composition._running.get() else None
        policy = {"provider_mode": "codex", "accounts": dict(zip(
            ("UIF", "OffMenu", "ANQR", "CIX", "CQ"), (part * 32 for part in "abcde"))),
            "projects": ["UIF"], "admissions": {}}
        orchestration = NS(Orchestrator=Owner, MultiOrchestrator=type("Multi", (), {"start": AsyncMock()}),
                           logger=Mock(), state_key=str.lower)
        publication = NS(scope=lambda _issue: self.assignment.scope_sha256)
        async def unexpected_continuation(*_args):
            self.fail("failed no-start original must not enter delivery continuation")
        protected = patch("uif.stokowski_cloudflare.launcher._protected_json", return_value=policy)
        runner = patch("uif.stokowski_cloudflare.launcher.install_native_runner")
        protected.start()
        runner.start()
        self.addCleanup(protected.stop)
        self.addCleanup(runner.stop)
        configure(NS(), orchestration, publication, policy=Path("/unused"),
            database=self.root / "fixture.sqlite", authority_lifecycle=lifecycle, assess_only=False,
            author_admission=lambda *_: self.admission,
            bind_author_dispatch=self.runtime.bind_author_dispatch,
            settle_author_dispatch=self.runtime.settle_author_dispatch,
            continue_author_dispatch=unexpected_continuation,
            normal_delivery_ready=lambda *_: True)

    def _cold_restore(self, original):
        self._new_runtime()
        cold = NS(state_name="investigate", attempt=0, status="settling", workspace_path=None,
                  settlement_record=deepcopy(original.settlement_record))
        self.owner.running[self.issue.id] = cold
        self.owner.claimed.add(self.issue.id)
        return cold

    async def test_live_terminal_read_refusal_rejoins_same_attempt_without_another_send(self):
        # Hold the first terminal write after the admission has been retained.
        from uif import stokowski_writable_author_runtime as runtime
        retain = runtime._retain_handoff_original
        def interrupted(directory, name, *args, **kwargs):
            if name.endswith(".author-only-terminal"):
                raise OSError("private transport detail")
            return retain(directory, name, *args, **kwargs)
        with patch.object(runtime, "_retain_handoff_original", side_effect=interrupted):
            self.assertEqual(self.owner._dispatch(self.issue, 0), "registered")
            await self.owner._tasks[self.issue.id]
        attempt = self.owner.running[self.issue.id]
        self.assertEqual(attempt.status, "settling")
        self.assertNotIn("scoped_author_no_start", attempt.settlement_record)
        self.read_control.assert_not_awaited()
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        terminal, = (self.workspace / ".git/uif-original-effects").glob("*.author-only-terminal")
        self._approve_exact(terminal)
        self.assertTrue(await self.owner._resume_settlement(self.issue, attempt))
        self.owner._uif_request_refill.assert_called_once()
        self.remote.submit_journaled_historical_release.assert_called_once()
        self.remote.acquire.assert_called_once()

    async def _dispatch_failed_no_start(self):
        self.assertTrue(self.owner._is_eligible(self.issue))
        self.assertEqual(self.owner._dispatch(self.issue, 0), "registered")
        await self.owner._tasks[self.issue.id]
        attempt = self.owner.running[self.issue.id]
        terminal, = (self.workspace / ".git/uif-original-effects").glob("*.author-only-terminal")
        return attempt, terminal

    def _approve_exact(self, terminal):
        original = decode(terminal.read_bytes())
        original_sha = digest(original)
        expected = digest({"schema": "uif.author-only-completion/1",
            "fence": asdict(self.claim.lease.fence), "attempt_id": self.claim.attempt_id,
            "claim_request_id": self.assignment.claim(self.remote.identity).request_id,
            "grant_sha256": self.assignment.expected_grant_sha256,
            "original_sha256": original_sha, "candidate_sha256": original["candidate_sha256"],
            "successor": None})
        completion = Completion(self.claim.lease.fence, True, expected)
        self.read_control.side_effect = lambda _claim, sha: (
            AuthorControlCompletion(completion, original_sha) if sha == original_sha else None)
        self.remote.transport.request.return_value = asdict(completion)
        self.remote.submit_journaled_historical_release.return_value = ReleaseReceipt(
            "uif.shared-lease.release/3", "original", "8" * 64, completion)
        return completion

    async def test_warm_terminal_then_lost_release_reply_cold_reconciles_once(self):
        attempt, terminal = await self._dispatch_failed_no_start()
        original = terminal.read_bytes()
        self.assertEqual(decode(original)["schema"], "uif.native-author-only-no-start/1")
        self.assertEqual(self.read_control.await_count, 1)
        self._approve_exact(terminal)
        self.remote.submit_journaled_historical_release.side_effect = Hold("lost reply")
        attempt = self._cold_restore(attempt)
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.assertEqual(terminal.read_bytes(), original)
        self.remote.submit_journaled_historical_release.assert_called_once()
        completion = self.remote.submit_journaled_historical_release.call_args.args[0].completion
        self.remote.observe_release_in_realm.return_value = ReleaseReceipt(
            "uif.shared-lease.release/3", "original", "8" * 64, completion)
        self.assertTrue(await self.owner._resume_settlement(self.issue, attempt))
        self.remote.submit_journaled_historical_release.assert_called_once()
        self.remote.observe_release_in_realm.assert_called_once()
        self.remote.acquire.assert_called_once()
        self.assertEqual(attempt.status, "controller-settled")
        self.owner._uif_request_refill.assert_called_once()

    async def test_warm_control_refusal_then_same_original_reconciles_without_route(self):
        attempt, terminal = await self._dispatch_failed_no_start()
        original = terminal.read_bytes()
        self._approve_exact(terminal)
        attempt = self._cold_restore(attempt)
        self.assertTrue(await self.owner._resume_settlement(self.issue, attempt))
        self.assertEqual(terminal.read_bytes(), original)
        self.assertEqual(self.read_control.await_count, 2)
        self.remote.submit_journaled_historical_release.assert_called_once()
        self.remote.acquire.assert_called_once()

    async def test_cold_hint_without_terminal_or_expired_lease_never_releases(self):
        attempt = NS(state_name="investigate", attempt=0, status="settling", workspace_path=None,
            settlement_record={"kind": "worker", "phase": "report-unknown", "state": "investigate",
                "issue_id": self.issue.id, "scope_sha256": self.assignment.scope_sha256,
                "original_status": "failed", "scoped_author_delivery": True,
                "scoped_author_original": {"attempt_id": self.claim.attempt_id,
                    "scope_sha256": self.assignment.scope_sha256,
                    "workspace_sha256": self.admission.placement_sha256},
                "scoped_author_no_start": "no-route"})
        self.owner.running[self.issue.id] = attempt
        self.owner.claimed.add(self.issue.id)
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.remote.submit_journaled_historical_release.assert_not_called()
        self.read_control.assert_not_awaited()
        self.owner.running.clear()
        self.owner.claimed.clear()
        attempt, terminal = await self._dispatch_failed_no_start()
        self.remote.clock.return_value = datetime.fromtimestamp(1200, timezone.utc)
        attempt = self._cold_restore(attempt)
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.assertTrue(terminal.is_file())
        self.remote.submit_journaled_historical_release.assert_not_called()
