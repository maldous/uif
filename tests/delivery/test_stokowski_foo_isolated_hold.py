import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.retained_failed_holds import verify_detached_failed_holds
from uif.stokowski_foo_isolated_hold import (
    Unavailable, encode_inert_hold, read_inert_original,
    authenticate_inert_unavailable_hold,
    read_inert_unavailable_hold,
    restore_inert_unavailable_hold,
)

try:
    from stokowski.orchestrator import Orchestrator
    from stokowski.pool import ConcurrencyPool
except ModuleNotFoundError:
    Orchestrator = ConcurrencyPool = None


@unittest.skipUnless(Orchestrator is not None, "requires pinned Native Core")
class IsolatedUnavailableHoldTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(
            issue_id="4d77dd5b-3953-471f-aecc-a0ba78deeef1",
            issue_identifier="UIF-1",
            attempt=Unavailable("attempt"),
            state_name="investigate",
            status="failed",
            session_id=None,
            error=Unavailable("error"),
            **{
                name: value * 64
                for name, value in zip(
                    ("claim_sha256", "fence_sha256", "journal_sha256",
                     "replay_fence_sha256", "owner_sha256", "workspace_sha256",
                     "original_sha256"),
                    "1234567",
                )
            },
        )

    def _owner(self, root):
        pool = ConcurrencyPool(
            global_cap=1,
            per_project_caps={name: 1 for name in ("ANQR", "CIX", "CQ", "Cloud", "OffMenu", "UIF")},
            paused={"ANQR", "CIX", "CQ", "Cloud", "OffMenu", "UIF"},
        )
        owner = Orchestrator(root / "workflow.yaml", "UIF", pool=pool)
        settlements = {
            f"00000000-0000-4000-8000-{number:012d}": SimpleNamespace(status="settling", session_id=f"legacy-{number}")
            for number in range(1, 8)
        }
        owner.running.update(settlements)
        owner.claimed.update(settlements)
        owner.retry_attempts = {
            f"00000000-0000-4000-8001-{number:012d}": SimpleNamespace(
                attempt=number, error="paused"
            )
            for number in (1, 2)
        }
        return owner, settlements

    def _verify(self, direction):
        expected = {"direction": direction, **self.row}
        return lambda observed: observed == expected

    def test_both_cold_directions_preserve_cohort_and_refuse_all_core_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for direction in ("forward", "rollback"):
                with self.subTest(direction=direction):
                    hold = authenticate_inert_unavailable_hold(
                        direction, self.row, verify=self._verify(direction)
                    )
                    raw = encode_inert_hold(hold)
                    self.assertEqual(read_inert_original(raw, direction=direction,
                                     verify=self._verify(direction)), hold)
                    with self.assertRaisesRegex(Hold, "direction"):
                        read_inert_original(raw, direction="rollback" if direction == "forward"
                                            else "forward", verify=lambda _: True)
                    with self.assertRaisesRegex(Hold, "unavailable"):
                        read_inert_original(raw.replace(b'{"unavailable":"error"}', b'null'),
                                            direction=direction, verify=lambda _: True)
                    owner, settlements = self._owner(root)
                    retries = dict(owner.retry_attempts)
                    self.assertIs(
                        restore_inert_unavailable_hold(
                            owner, hold, project="UIF", verify=self._verify(direction)
                        ),
                        hold,
                    )
                    self.assertEqual(owner.running, settlements)
                    self.assertEqual(owner.retry_attempts, retries)
                    self.assertEqual(owner.pool.total_running(), 1)
                    self.assertFalse(owner._is_eligible(SimpleNamespace(id=hold.reservation.issue_id)))
                    self.assertIsNone(owner._dispatch(SimpleNamespace(id=hold.reservation.issue_id)))
                    self.assertIsNone(owner._schedule_retry(SimpleNamespace(id=hold.reservation.issue_id)))
                    self.assertIsNone(asyncio.run(owner._handle_retry(hold.reservation.issue_id)))
                    self.assertFalse(owner._claim_slot(hold.reservation.issue_id))
                    self.assertTrue(owner._retains_recipient_entry(root, hold.reservation.issue_identifier))
                    self.assertIsNone(owner._release_slot(hold.reservation.issue_id))
                    self.assertFalse(owner._observe_terminal(
                        SimpleNamespace(id=hold.reservation.issue_id),
                        SimpleNamespace(id=hold.reservation.issue_id),
                    ))
                    asyncio.run(owner._reconcile())
                    self.assertIs(read_inert_unavailable_hold(owner, hold), hold)
                    self.assertEqual(owner.running, settlements)
                    self.assertEqual(owner.retry_attempts, retries)
                    self.assertEqual(owner.pool.total_running(), 1)

    def test_only_resume_reader_accepts_precisely_resumed_uif(self):
        with tempfile.TemporaryDirectory() as temporary:
            hold = authenticate_inert_unavailable_hold("forward", self.row,
                                                       verify=self._verify("forward"))
            owner, settlements = self._owner(Path(temporary))
            restore_inert_unavailable_hold(owner, hold, project="UIF", verify=self._verify("forward"))
            roster = ("ANQR", "CIX", "CQ", "Cloud", "OffMenu", "UIF")
            owner.pool.per_project_caps = {"UIF": 1}
            self.assertIs(read_inert_unavailable_hold(owner, hold, resume_projects=roster), hold)
            owner.pool.paused.remove("UIF")
            self.assertIs(read_inert_unavailable_hold(owner, hold, resume_projects=roster), hold)
            self.assertEqual(owner.running, settlements)
            self.assertEqual(set(owner.retry_attempts), {
                "00000000-0000-4000-8001-000000000001",
                "00000000-0000-4000-8001-000000000002",
            })
            self.assertFalse(owner._tasks)
            with self.assertRaises(Hold):
                read_inert_unavailable_hold(owner, hold)
            owner.pool.paused.remove("CIX")
            with self.assertRaises(Hold):
                read_inert_unavailable_hold(owner, hold, resume_projects=roster)
            owner.pool.paused = set(roster)
            with self.assertRaises(Hold):
                read_inert_unavailable_hold(owner, hold, resume_projects=("CIX", "CQ", "Cloud", "OffMenu", "UIF"))
            owner.pool.paused.add("Extra")
            with self.assertRaises(Hold):
                read_inert_unavailable_hold(owner, hold, resume_projects=roster)
            rollback = authenticate_inert_unavailable_hold("rollback", self.row,
                                                            verify=self._verify("rollback"))
            owner._uif_isolated_unavailable_holds = {rollback.reservation.issue_id: rollback}
            with self.assertRaises(Hold):
                read_inert_unavailable_hold(owner, rollback, resume_projects=roster)

    def test_reads_only_the_authenticated_scoped_pre_session_slot(self):
        from stokowski.models import RunAttempt

        hold = authenticate_inert_unavailable_hold("forward", self.row,
                                                   verify=self._verify("forward"))
        with tempfile.TemporaryDirectory() as temporary:
            owner, _ = self._owner(Path(temporary))
            scoped_id = "00000000-0000-4000-8002-000000000001"
            marker = {"attempt_id": "a" * 64, "scope_sha256": "b" * 64,
                      "workspace_sha256": "c" * 64}
            scoped = RunAttempt(issue_id=scoped_id, issue_identifier="UIF-99", attempt=None,
                                state_name="investigate", status="settling", session_id=None)
            scoped.settlement_record = {
                "issue_id": scoped_id, "identifier": "UIF-99", "state": "investigate",
                "attempt": None, "kind": "worker", "phase": "report-unknown",
                "original_status": "failed", "session_id": None,
                "scoped_author_delivery": True, "scoped_author_original": marker,
                "scope_sha256": marker["scope_sha256"], "report_posted": False,
                "report": None, "result_text": "", "assessed_input": None,
                "publication_event": None, "event": None, "target": None,
            }
            owner.running[scoped_id] = scoped
            owner.claimed.add(scoped_id)
            restore_inert_unavailable_hold(owner, hold, project="UIF", verify=self._verify("forward"))
            # The separately authenticated startup projection owns the
            # added scoped slot after the historical inert restoration.
            owner.pool.global_cap = owner.pool.per_project_caps["UIF"] = 2
            owner._slot_held.add(scoped_id)
            owner.pool.running_per_project["UIF"] = 2
            self.assertEqual(owner._slot_held, {hold.reservation.issue_id, scoped_id})
            self.assertEqual(owner.pool.project_running("UIF"), 2)
            self.assertIs(read_inert_unavailable_hold(owner, hold), hold)
            scoped.settlement_record["provider_receipt"] = {}
            with self.assertRaises(Hold):
                read_inert_unavailable_hold(owner, hold)

    def test_fresh_verifier_refuses_drift_before_mutating_the_owner(self):
        hold = authenticate_inert_unavailable_hold("forward", self.row,
                                                   verify=self._verify("forward"))
        with tempfile.TemporaryDirectory() as temporary:
            owner, settlements = self._owner(Path(temporary))
            with self.assertRaises(Hold):
                restore_inert_unavailable_hold(
                    owner, hold, project="UIF", verify=self._verify("rollback")
                )
            self.assertEqual(owner.running, settlements)
            self.assertEqual(owner.pool.total_running(), 0)
            self.assertNotIn(hold.reservation.issue_id, owner.claimed)

    def test_normal_v2_never_accepts_typed_unavailable_values(self):
        with self.assertRaises(Hold):
            verify_detached_failed_holds([self.row], lambda _: True)
