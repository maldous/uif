"""True Core cold task reconstruction and real pool; synthetic authority only."""
import asyncio
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import subprocess
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

import test_stokowski_normal_settlement_heartbeat as fixture
from stokowski import publication
from stokowski.models import Issue
from stokowski.orchestrator import Orchestrator
from stokowski.pool import ConcurrencyPool
from uif.stokowski_cold_normal_slots import install_cold_normal_delivery_slots
from uif.stokowski_native_terminal_settlement import ProtectedNativeTerminalPort

ISSUE = fixture.ISSUE


class ColdNormalSlotTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.fx = fixture.NormalLeaseTests()
        self.fx.setUp()
        for callback, args, kwargs in self.fx._cleanups:
            self.addCleanup(callback, *args, **kwargs)
        self.fx._cleanups.clear()
        old = self.fx.fx.workspace
        self.workspace = old.with_name("UIF-1382")
        old.rename(self.workspace)
        self.environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.workspace.parent),
            "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.git("init", "-q", "--initial-branch=develop")
        (self.workspace / "owned.py").write_text("baseline\n")
        self.git("add", "owned.py"); self.git("commit", "-qm", "baseline")
        base, tree = self.git("rev-parse", "HEAD"), self.git("rev-parse", "HEAD^{tree}")
        self.git("remote", "add", "origin", "https://github.com/maldous/uif.git")
        self.git("checkout", "-qb", "candidate")
        (self.workspace / "owned.py").write_text("accepted candidate\n")
        self.git("add", "owned.py"); self.git("commit", "-qm", "candidate")
        candidate, candidate_tree = self.git("rev-parse", "HEAD"), self.git("rev-parse", "HEAD^{tree}")
        self.issue = Issue(id=ISSUE, identifier="UIF-1382", title="Synthetic retained delivery",
                           description="No network or model calls", state="In Progress")
        source = replace(self.fx.grant.source, head=base, base=base, tree=tree)
        self.grant = replace(self.fx.grant, source=source, scope_sha256=publication.scope(self.issue))
        self.fx.claim = replace(self.fx.claim, lease=replace(self.fx.claim.lease,
            fence=replace(self.fx.claim.lease.fence, source=source)))
        binding = replace(self.fx.proof.candidate.binding, candidate=candidate, branch="candidate",
                           integration_baseline=base, scope_sha256=self.grant.scope_sha256)
        self.proof = replace(self.fx.proof, assignment=self.grant, workspace=self.workspace,
            claim=replace(self.fx.claim, attempt_id="author"),
            candidate=replace(self.fx.proof.candidate, binding=binding, candidate_tree=candidate_tree))
        self.native, self.remote = self.fx.native, self.fx.remote
        self.native.normal_delivery_proof = Mock(side_effect=lambda _: self.proof)
        admission = replace(self.fx.fx.admission, workspace=self.workspace, issue_identifier="UIF-1382")
        self.native._normal_deliveries[ISSUE] = (self.proof,
            {"git_config_sha256": sha256((self.workspace / ".git/config").read_bytes()).hexdigest()}, admission)
        self.record = dict(self.fx.record, scope_sha256=self.grant.scope_sha256)
        route = dict(workspace_id=self.grant.scope.key.workspace_id, project_id=self.grant.scope.key.project_id,
                     repository="maldous/uif", roles=["publish"])
        intent = dict(route_id="publisher", client="git", model="git", invocation="a" * 32,
                      role="publish", selected_route=route)
        self.record.update(provider_intent=intent, provider_receipt=dict(intent, session_id=self.record["session_id"]))
        publication.save(self.workspace, publication.RECORD, {"binding": asdict(binding)})
        self.persist()
        fixture_case = self
        class Core(Orchestrator):
            async def _tick(self):
                return "ordinary-poll"
            async def _resume_settlement(self, issue, attempt):
                fixture_case.entered.append((issue.id, attempt.state_name,
                    issue.id in self._slot_held, self.pool.project_running("UIF")))
                return False  # Genuine pending witness; no mutation in this fixture.
        self.Core = Core
        self.owner = Core.__new__(Core)
        o = self.owner
        o.project_name = "UIF"
        o.pool = ConcurrencyPool(global_cap=2, per_project_caps={"UIF": 1, "Other": 1})
        o.running = {}; o._tasks = {}; o.claimed = set(); o.completed = set(); o._slot_held = set()
        o._pending_gates = {}; o._issue_current_state = {}; o._issue_state_runs = {}
        o._last_issues = {ISSUE: self.issue}; o._last_session_ids = {}; o._announced_states = set()
        o._adopt_workflow_from_tracking = Mock(); o._delivery_tracking = lambda value: value
        o._states_for = lambda issue: {"publish": NS(), "independent-review": NS()}
        o.workflow = NS(config=NS(workspace=NS(resolved_root=lambda: self.workspace.parent)))
        self.loop = None
        broker = NS(_owner=lambda project: (o, self.loop))
        self.native.ordinary_native_broker = Mock(return_value=broker)
        self.native.request_normal_delivery_restore = Mock(return_value=True)
        self.entered = []
        self.mounted = install_cold_normal_delivery_slots(NS(Orchestrator=Core), self.native, publication)

    def git(self, *args):
        return subprocess.check_output(["/usr/bin/git", "--no-optional-locks", "-C", str(self.workspace), *args],
                                       env=self.environment, text=True, stderr=subprocess.DEVNULL).strip()

    def persist(self):
        publication.save(self.workspace, Path(".stokowski/settlement.json"), self.record)

    async def cold(self):
        self.loop = asyncio.get_running_loop()
        await self.owner._tick()  # Install after all class binders, before the real Core recovery.
        result = await self.owner._resolve_current_state(self.issue, comments=[])
        await self.owner._tasks[ISSUE]
        return result

    async def test_actual_core_cold_task_acquires_one_real_slot_before_existing_body(self):
        checkpoint = (self.workspace / ".stokowski/settlement.json").read_bytes()
        self.assertEqual(await self.cold(), ("publish", 3))
        self.assertEqual(self.entered, [(ISSUE, "publish", True, 1)])
        self.assertEqual(self.owner.pool.total_running(), 1)
        self.assertEqual(self.owner._slot_held, {ISSUE})
        await self.owner._reconcile()
        await self.owner._tasks[ISSUE]
        self.assertEqual(self.owner.pool.total_running(), 1)
        self.assertEqual(len(self.entered), 2)
        self.assertEqual((self.workspace / ".stokowski/settlement.json").read_bytes(), checkpoint)
        self.remote.acquire.assert_not_called(); self.remote.renew.assert_not_called()

    async def test_legitimate_pause_preserved_then_normal_reopen_restores_once(self):
        self.owner.pool.pause("UIF")
        await self.cold()
        self.assertEqual(self.owner.pool.total_running(), 0)
        self.assertEqual(self.entered, [])
        self.remote.read_claim.assert_not_called()
        self.owner.pool.resume("UIF")  # The existing owner's explicit control, never this hook.
        await self.owner._reconcile(); await self.owner._tasks[ISSUE]
        self.assertEqual(self.entered, [(ISSUE, "publish", True, 1)])
        self.assertFalse(self.owner.pool.is_paused("UIF"))

    async def test_restored_slot_enters_real_normal_terminal_wait_maintenance(self):
        self.fx.maintenance.publication = publication
        pending = AsyncMock(return_value=False)
        port = self.fx.maintenance.wrap_terminal(ProtectedNativeTerminalPort("UIF", "maldous/uif",
            AsyncMock(), AsyncMock(), pending), owner_for_original=lambda _: self.owner)
        original = replace(self.fx.original, candidate=self.proof.candidate.binding.candidate,
                           scope_sha256=self.grant.scope_sha256)
        fixture_case = self
        async def terminal_wait(owner, issue, attempt):
            fixture_case.assertIn(ISSUE, owner._slot_held)
            return await port.preflight(original)
        self.Core._resume_settlement = terminal_wait
        self.fx.now = self.fx.claim.lease.expires_at - 80
        fence = self.fx.claim.lease.fence
        await self.cold()
        pending.assert_awaited_once_with(original)
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)
        self.assertEqual(self.fx.claim.lease.fence, fence)
        self.remote.renew.assert_called_once()  # Existing heartbeat, after real slot restoration.
        self.assertNotIn("attempted", self.owner.running[ISSUE].settlement_record)

    async def test_capacity_is_real_and_other_project_reservation_not_stolen(self):
        self.owner.pool.global_cap = 1
        self.assertTrue(self.owner.pool.try_claim("Other"))
        await self.cold()
        self.assertEqual(self.entered, [])
        self.assertEqual(self.owner.pool.project_running("Other"), 1)
        self.assertEqual(self.owner.pool.project_running("UIF"), 0)
        self.owner.pool.release("Other")
        await self.owner._reconcile(); await self.owner._tasks[ISSUE]
        self.assertEqual(self.owner.pool.project_running("UIF"), 1)

    async def test_expired_fence_not_renewed_or_restored(self):
        self.fx.now = self.fx.claim.lease.expires_at + 1
        await self.cold()
        self.assertEqual(self.entered, []); self.assertEqual(self.owner.pool.total_running(), 0)
        self.remote.renew.assert_not_called(); self.remote.acquire.assert_not_called()

    async def test_changed_candidate_or_provider_unknown_is_held(self):
        self.record.pop("provider_receipt")
        self.persist(); await self.cold()
        self.assertEqual(self.entered, []); self.assertEqual(self.owner.pool.total_running(), 0)

    async def test_wrong_candidate_or_run_does_not_acquire_a_slot(self):
        self.record["run"] = 4
        self.persist(); await self.cold()
        self.assertEqual(self.entered, []); self.assertEqual(self.owner.pool.total_running(), 0)
        self.record["run"] = 3
        self.owner._issue_state_runs[ISSUE] = 3
        self.owner.running[ISSUE].settlement_record["run"] = 3
        self.persist()
        publication.save(self.workspace, publication.RECORD,
                         {"binding": asdict(replace(self.proof.candidate.binding, candidate="0" * 40))})
        await self.owner._reconcile(); await self.owner._tasks[ISSUE]
        self.assertEqual(self.entered, []); self.assertEqual(self.owner.pool.total_running(), 0)

    async def test_changed_same_issue_fence_is_not_substituted(self):
        self.fx.claim = replace(self.fx.claim, lease=replace(self.fx.claim.lease,
            fence=replace(self.fx.claim.lease.fence, generation=2, lease_id="unrelated-fence")))
        await self.cold()
        self.assertEqual(self.entered, []); self.assertEqual(self.owner.pool.total_running(), 0)
        self.remote.acquire.assert_not_called(); self.remote.renew.assert_not_called()

    async def test_accepted_source_bytes_are_reverified_before_pool_acquisition(self):
        (self.workspace / "owned.py").write_text("unexpected mutation\n")
        await self.cold()
        self.assertEqual(self.entered, []); self.assertEqual(self.owner.pool.total_running(), 0)

    async def test_existing_control_restore_port_is_used_without_new_grant(self):
        self.native.normal_delivery_proof.side_effect = lambda _: None
        await self.cold()
        self.native.request_normal_delivery_restore.assert_called_once_with(self.owner, self.issue,
                                                                           self.grant.scope_sha256)
        self.assertEqual(self.owner.pool.total_running(), 0)
        self.remote.acquire.assert_not_called()
        self.native.normal_delivery_proof.side_effect = lambda _: self.proof
        await self.owner._reconcile(); await self.owner._tasks[ISSUE]
        self.assertEqual(self.entered, [(ISSUE, "publish", True, 1)])

    async def test_first_author_and_unrelated_history_are_unchanged(self):
        self.loop = asyncio.get_running_loop(); await self.owner._tick()
        attempt = NS(state_name="investigate", settlement_record=dict(self.record, state="investigate"))
        await self.owner._resume_settlement(self.issue, attempt)
        self.assertEqual(self.entered, [(ISSUE, "investigate", False, 0)])
        self.native.normal_delivery_proof.assert_not_called()
        self.remote.read_claim.assert_not_called()
        self.assertIs(self.Core._dispatch, Orchestrator._dispatch)
