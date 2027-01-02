"""Offline delivery lifecycle tests using isolated journals and synthetic remotes."""

import contextlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlunsplit
from uuid import uuid4

from uif.engine import Engine, Hold, Journal, MonitoredWindow
from uif.rollout import Rollout
from uif.service import select_window
from uif.publisher import MergeReceipt, PublicationNotSubmitted, PublicationPending, PullRequest
from uif.tracker import LinearConflict, LinearRateLimited


EXPECTED_MUTATIONS = {"associate": 1, "started": 1, "review": 1, "push": 1,
                      "pr": 1, "merge": 1, "evidence": 1, "done": 1}


def uid():
    return str(uuid4())


def git_id():
    return hashlib.sha1(uuid4().bytes, usedforsecurity=False).hexdigest()


class Crash(BaseException):
    """Exit the simulated process without the regular error/retry path."""


class DeliveryFixtures:
    def __init__(self):
        self.now = datetime.now(UTC).replace(microsecond=0)
        self.config = {
            "binding": {
                "workspace_id": uid(), "viewer_id": uid(), "team_id": uid(), "project_id": uid(),
                "project_name": "foundation",
                "creator_ids": [uid()],
                "states": {role: uid() for role in
                           ("triage", "backlog", "todo", "started", "review", "done",
                            "canceled", "duplicate")},
            },
            "hold_labels": ["hold delivery"],
            "publisher": {"repository": "synthetic-owner/delivery"},
        }
        self.binding = self.config["binding"]
        self.workspace_key = f"synthetic-{uuid4().hex}"
        self.team_key = f"S{uuid4().hex[:7].upper()}"
        self.tracker_unavailable = False
        self.wrong_identity = False
        self.providers_unavailable = False
        self.destination_unavailable = False
        self.checks_pending = False
        self.issues = {}
        self.integration_tip = git_id()
        self.branches = {}
        self.prs = {}
        self.merges = {}
        self.comments = {}
        self.mutations = Counter()
        self.merge_lookups = []
        self.merge_targets = []
        self.builds = Counter()
        self.preflights = Counter()
        self.destination_checks = Counter()
        self.crash = None
        self.late = set()
        self.return_stale_rows = False

    def add_issue(self, *, project=True, title="Improve foundation scope checks", number=1):
        issue_id = uid()
        key = f"{self.team_key}-{number}"
        issue = {
            "id": issue_id, "title": title,
            "description": (f"Verify reliable completion of scenario {number}."
                            + ("" if project else f"\nProject: {self.binding['project_name']}")),
            "identifier": key,
            "url": urlunsplit(("https", "linear.app", f"/{self.workspace_key}/issue/{key}", "", "")),
            "archived": False, "native_creation": True, "parent_id": None,
            "team_id": self.binding["team_id"],
            "project_id": self.binding["project_id"] if project else None,
            "creator_id": self.binding["creator_ids"][0],
            "assignee_id": None, "delegate_id": None, "labels": [], "blocked_by": [],
            "created_at": self.now.isoformat(), "updated_at": self.now.isoformat(),
            "state_id": self.binding["states"]["todo"], "completed_at": None,
        }
        self.issues[issue_id] = issue
        return issue_id

    def snapshot(self):
        return {"server_time": self.now.isoformat(), "cursor": self.now.isoformat(),
                "existing_ids": list(self.issues)}

    def validate(self, binding):
        if binding != self.binding or self.wrong_identity:
            raise LinearConflict("fixture credentials do not match")
        if self.tracker_unavailable:
            raise LinearRateLimited("fixture throttle")

    def server_time(self, binding):
        self.validate(binding)
        return self.now.isoformat()

    def list_created(self, binding, after, through):
        self.validate(binding)
        selected = [
            issue for uid_, issue in self.issues.items()
            if uid_ not in self.late and (
                self.return_stale_rows or datetime.fromisoformat(after)
                < datetime.fromisoformat(issue["created_at"]) <= datetime.fromisoformat(through)
            )
        ]
        return [
            {key: issue[key] for key in ("id", "team_id", "created_at", "project_id")}
            for issue in selected
        ]

    def get_issue(self, binding, issue_id):
        self.validate(binding)
        return deepcopy(self.issues[issue_id])

    def write(self, name, effect):
        self.mutations[name] += 1
        if self.crash == (name, "before"):
            self.crash = None
            raise Crash(name)
        result = effect()
        if self.crash == (name, "after"):
            self.crash = None
            raise Crash(name)
        return result

    def require_current(self, binding, issue_id, expected):
        if self.get_issue(binding, issue_id) != expected:
            raise LinearConflict("fixture issue changed before mutation")

    def update_reply(self, issue_id, field):
        issue = self.issues[issue_id]
        issue["updated_at"] = self.now.isoformat()
        reply = {key: issue[key] for key in ("id", "team_id", field)}
        if field == "state_id" and issue["state_id"] == self.binding["states"]["done"]:
            reply["completed_at"] = issue["completed_at"]
        return reply

    def set_project(self, binding, issue_id, *, expected, before_transport):
        self.require_current(binding, issue_id, expected)
        before_transport()
        self.write("associate", lambda: self.issues[issue_id].update(project_id=binding["project_id"]))
        return self.update_reply(issue_id, "project_id")

    def set_state(self, binding, issue_id, role, *, expected, before_transport):
        self.require_current(binding, issue_id, expected)

        def apply():
            self.issues[issue_id]["state_id"] = binding["states"][role]
            if role == "done":
                self.issues[issue_id]["completed_at"] = self.now.isoformat()
                self.issues[issue_id]["completion_event"] = uid()
        before_transport()
        self.write(role, apply)
        return self.update_reply(issue_id, "state_id")

    def add_comment(self, binding, issue_id, body, *, expected, comment_id, before_transport):
        self.require_current(binding, issue_id, expected)
        before_transport()
        self.write("evidence", lambda: self.comments.setdefault(issue_id, {}).update({body: comment_id}))

    def find_comment(self, binding, issue_id, body):
        self.validate(binding)
        return self.comments.get(issue_id, {}).get(body)

    def build(self, op, text):
        self.builds[op["id"]] += 1
        if self.providers_unavailable:
            raise RuntimeError("no eligible fixture provider")
        return {
            "target": {
                "repository": self.config["publisher"]["repository"],
                "base_branch": "develop", "branch": f"feature/delivery-{op['op']}",
                "base_sha": self.integration_tip, "candidate_sha": git_id(), "candidate_tree": git_id(),
                "operation_id": op["op"], "previous_sha": op.get("prior", {}).get("candidate_sha"),
            },
            "checkout": "/fixture-only",
            "reviewer": "fixture-reviewer",
            "contract": "fixture-installation",
        }

    def lookup_branch(self, target):
        return self.branches.get(target.branch)

    def base_tip(self, repository, branch):
        return self.integration_tip

    def check_revision(self, target, number):
        assert self.lookup_branch(target) == target.candidate_sha
        pr = self.lookup_pr(target)
        assert (pr.number if pr else None) == number

    def revision_branch(self, target):
        return self.lookup_branch(target)

    def push_branch(self, target, checkout, *, before_submit):
        before_submit()
        self.write("push", lambda: self.branches.update({target.branch: target.candidate_sha}))

    def lookup_pr(self, target):
        return self.prs.get(target.operation_id)

    def create_pr(self, target, title, body, *, before_submit):
        before_submit()
        number = len(self.prs) + 1
        url = f"https://github.com/{target.repository}/pull/{number}"
        self.write("pr", lambda: self.prs.update({target.operation_id: PullRequest(number, url, False)}))

    def pr_base(self, target, number):
        return getattr(self, "pr_snapshot", target.base_sha)

    def refresh_base(self, target, number, history, *, before_submit, before_transport):
        assert self.pr_snapshot in {x.base_sha for x in history}
        before_submit()
        before_transport()
        self.write("refresh_base", lambda: setattr(self, "pr_snapshot", target.base_sha))

    def preflight(self, target, number, review):
        self.preflights[target.operation_id] += 1
        if self.checks_pending:
            raise PublicationPending("fixture required checks pending")
        if review.candidate_sha != target.candidate_sha or review.base_sha != target.base_sha:
            raise AssertionError("review evidence mismatch")
        return {"fixture-checks": "success"}

    def lookup_merge(self, target, number):
        self.merge_lookups.append((target.operation_id, number))
        return self.merges.get((target.operation_id, number))

    def merge_pr(self, target, number, review, *, before_submit, on_verified=None, before_transport=None):
        if on_verified is not None:
            on_verified({"fixture-checks": "success", "final": True})
        before_submit()
        if before_transport:
            before_transport()
        key = (target.operation_id, number)
        self.merge_targets.append((target, number, review))
        if key in self.merges:
            raise AssertionError("already merged fixture pull request")
        pull_request = self.prs[target.operation_id]
        merged = git_id()
        receipt = MergeReceipt(number, pull_request.url, merged, target.candidate_tree, merged)
        self.write("merge", lambda: self.merges.update({key: receipt}))

    def destination(self, op, text):
        self.destination_checks[op["id"]] += 1
        if self.destination_unavailable:
            return None
        return {"tree": op["target"]["candidate_tree"], "commit": op["merged"]["merge_sha"],
                "kind": op["contract"], "observation": "fixture destination responded"}


class EngineTests(unittest.TestCase):
    def setUp(self):
        fixture_dir = tempfile.TemporaryDirectory()
        self.addCleanup(fixture_dir.cleanup)
        self.root = Path(fixture_dir.name)
        self.log = io.StringIO()
        self.fixture = DeliveryFixtures()
        self.journal = None
        self.addCleanup(self.close_journal)

    def close_journal(self):
        if self.journal is not None:
            self.journal.close()
            self.journal = None

    def boot(self, *, bootstrap=False):
        self.close_journal()
        fx = self.fixture
        self.journal = Journal(self.root, fx.config, bootstrap=bootstrap)
        if bootstrap:
            self.journal.activate(fx.snapshot())
        self.engine = Engine(self.journal, fx.config, fx, fx, fx.build, fx.destination)

    def tick(self):
        # Advance the fake monotonic scheduling clock past backoff windows.
        self.fixture.now += timedelta(seconds=1)
        self.scheduler_clock = getattr(self, "scheduler_clock", 10_000) + 1_000
        with patch("uif.engine.time.time", return_value=self.scheduler_clock):
            with contextlib.redirect_stdout(self.log):
                self.engine.tick()

    def operation(self, issue_id):
        row = self.journal.db.execute("select body from operations where id=?", (issue_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def finish(self, issue_id):
        for _ in range(6):
            if (op := self.operation(issue_id)) is not None and op["stage"] == "done":
                return op
            self.tick()
        self.fail(f"delivery did not settle: {self.operation(issue_id)}")

    def throttle_until(self, issue, deadline):
        from uif.worker import CapacityError

        def throttle(op, text):
            request = dict(stage="probe", model="fixture/tool:free", endpoint="fixture",
                           request_id="1" * 32, request_id_source="local")
            self.journal.event(op, outcome="inference_intent", **request)
            self.journal.event(op, outcome="throttled", throttle_signal="retry_after",
                               retry_not_before=deadline, **request)
            self.journal.save(dict(op))  # The scheduling snapshot predates this receipt.
            raise CapacityError("throttled", allow_fallback=False)

        self.engine.build = throttle
        self.tick()
        original = self.operation(issue)
        self.assertEqual(original["error"], "CapacityError")
        self.assertNotIn("inference_pending", original)
        self.boot()
        return original

    def test_throttle_allows_native_cancellation_before_retry_deadline(self):
        self.boot(bootstrap=True)
        fx = self.fixture
        fx.now += timedelta(seconds=1)
        issue = fx.add_issue()
        original = self.throttle_until(issue, 50000)
        fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
        self.tick()
        stopped = self.operation(issue)
        self.assertEqual(stopped["stage"], "canceled")
        self.assertEqual(stopped["attempt"], 1)
        self.assertEqual(stopped["op"], original["op"])
        self.assertNotIn("provider_not_before", stopped)
        self.assertFalse(fx.builds)

    def test_throttle_deadline_is_atomic_scoped_and_survives_stale_saves_and_restart(self):
        self.boot(bootstrap=True)
        fx = self.fixture
        fx.now += timedelta(seconds=1)
        issue = fx.add_issue()
        deadline = 50000
        original = self.throttle_until(issue, deadline)
        self.assertEqual(original["provider_not_before"], deadline)
        self.assertLess(original["retry_at"], deadline)
        fx.now += timedelta(seconds=1)
        other = fx.add_issue(number=2)
        self.finish(other)
        self.assertEqual(self.operation(issue)["attempt"], 1)
        self.assertEqual(self.operation(issue)["provider_not_before"], deadline)
        self.scheduler_clock = deadline - 1001
        self.tick()
        self.assertEqual(self.operation(issue)["attempt"], 1)
        self.assertEqual(dict(fx.builds), {other: 1})
        self.tick()
        self.assertEqual(self.operation(issue)["attempt"], 2)
        self.assertNotIn("provider_not_before", self.operation(issue))
        self.assertEqual(self.finish(issue)["op"], original["op"])

    def test_conflicting_inline_generation_cannot_deliver_after_restart(self):
        self.boot(bootstrap=True)
        self.fixture.now += timedelta(seconds=1)
        issue = self.fixture.add_issue()

        def inline(op, text):
            request = dict(stage="review", model="fixture/tool:free", endpoint="fixture",
                           request_id=op["id"].replace("-", ""), request_id_source="local")
            self.journal.event(op, outcome="inference_intent", **request)
            self.journal.event(op, outcome="tool_response", generation_digest="f"*64, cost=0, **request)
            return self.fixture.build(op, text)

        self.engine.build = inline
        self.finish(issue)
        self.boot()
        self.fixture.now += timedelta(seconds=1)
        second = self.fixture.add_issue(number=2)
        self.engine.build = inline
        self.tick()
        self.assertEqual(self.operation(second)["inference_pending"]["outcome"], "inference_uncertain")
        self.assertEqual(self.fixture.builds[second], 0)

    def test_recover_exact_accounting_after_restart(self):
        from uif.worker import InferenceUncertain

        self.boot(bootstrap=True)
        self.fixture.now += timedelta(seconds=1)
        issue = self.fixture.add_issue()

        def missing_usage(op, text):
            request = dict(stage="review", model="fixture/tool:free", endpoint="fixture",
                           request_id="1" * 32, request_id_source="local")
            self.journal.event(op, outcome="inference_intent", **request)
            self.journal.event(op, outcome="inference_uncertain",
                               lookup={"reference": "gen-12345678", "provider": "fixture"}, **request)
            raise InferenceUncertain()

        self.engine.build = missing_usage
        self.tick()
        self.boot()
        self.engine.confirm_usage = lambda pending: False
        self.tick()
        self.assertEqual(self.operation(issue)["attempt"], 1)
        self.engine.confirm_usage = lambda pending: pending["lookup"]["reference"] == "gen-12345678"
        self.finish(issue)
        self.assertNotIn("inference_pending", self.operation(issue))
        self.assertNotIn("gen-12345678", self.log.getvalue())
        self.assertEqual(self.fixture.builds[issue], 1)
        self.boot()
        self.engine.build = missing_usage
        self.fixture.now += timedelta(seconds=1)
        second = self.fixture.add_issue(number=2)
        self.tick()
        self.assertNotIn("lookup", self.operation(second)["inference_pending"])
        self.assertEqual(len(self.operation(issue)["receipt_claims"]), 1)

    def test_pending_inference_does_not_allocate_attempts_until_cleared_review_can_resume(self):
        from unittest.mock import Mock
        from uif.worker import InferenceUncertain

        self.boot(bootstrap=True)
        fx = self.fixture
        fx.now += timedelta(seconds=1)
        issue = fx.add_issue()

        def lose_response(op, text):
            request = dict(stage="review", model="fixture/tool:free", endpoint="fixture",
                           request_id="1" * 32, request_id_source="local")
            self.journal.event(op, outcome="inference_intent", **request)
            self.journal.event(op, outcome="inference_uncertain", **request)
            raise InferenceUncertain("fixture response lost")

        self.engine.build = lose_response
        self.tick()
        original = self.operation(issue)
        self.assertEqual(original["attempt"], 1)
        self.assertEqual(original["inference_pending"]["outcome"], "inference_uncertain")
        self.boot()
        self.engine.cleared_review = Mock(return_value=False)

        def resume_fixture(op, text):
            # Model Build's final hold check even on the baseline engine.
            if op["id"] == issue and not self.engine.cleared_review.return_value:
                self.journal.require_inference_clear(op)
            return fx.build(op, text)

        self.engine.build = resume_fixture
        fx.now += timedelta(seconds=1)
        independent = fx.add_issue(number=2)
        self.finish(independent)
        for _ in range(3):
            self.tick()
        held = self.operation(issue)
        self.assertEqual(held["attempt"], 1)
        self.assertEqual(held["inference_pending"], original["inference_pending"])
        self.assertEqual(held["error"], "InferenceAccountingPending")
        self.assertEqual(dict(fx.builds), {independent: 1})
        self.engine.cleared_review.return_value = True
        settled = self.finish(issue)
        self.assertEqual(settled["attempt"], 2)
        self.assertEqual(settled["inference_pending"], original["inference_pending"])
        self.assertEqual(dict(fx.builds), {independent: 1, issue: 1})

    def test_unattended_delivery_without_dashboard_or_human_confirmation(self):
        fx = self.fixture
        # No operator, browser, MCP, administrative queue or confirmation service.
        with patch("builtins.input", side_effect=AssertionError("interactive prompt")), (
            patch.dict("sys.modules", {f"uif.ops_{name}": None for name in
                                      ("http", "mcp", "drafts", "controls", "admin")})
        ):
            self.boot(bootstrap=True)
            self.tick()
            held = fx.add_issue(number=1)
            fx.issues[held]["labels"] = ["hold delivery"]
            eligible = fx.add_issue(number=2, project=False)
            fx.checks_pending = True
            self.tick()
            self.tick()
            self.assertEqual(self.operation(eligible)["stage"], "merge")
            self.assertFalse(fx.merges)
            self.boot()
            fx.checks_pending = False
            fx.destination_unavailable = True
            self.tick()
            self.assertEqual(self.operation(eligible)["stage"], "destination")
            self.assertFalse(fx.comments)
            self.boot()
            fx.destination_unavailable = False
            self.finish(eligible)
            self.assertEqual(fx.mutations, EXPECTED_MUTATIONS)
            self.assertEqual(fx.issues[eligible]["state_id"], fx.binding["states"]["done"])
            self.assertFalse(fx.builds[held])
            self.assertEqual(fx.issues[held]["state_id"], fx.binding["states"]["todo"])

    def test_saved_primary_frontend_build_stops_before_review_but_can_be_canceled(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue(title="Improve the project dependency metadata")
        self.engine.build = lambda op, text: dict(
            fx.build(op, text), contract="source", paths=["web/package.json"]
        )
        self.tick()
        original = self.operation(issue)
        self.assertEqual(original["stage"], "review")
        self.boot()
        self.engine.destination = Rollout(self.journal, None, fx, False)
        self.tick()
        held = self.operation(issue)
        self.assertEqual((held["stage"], held.get("error")), ("review", "Hold"))
        self.assertEqual(held["effects"], original["effects"])
        self.assertEqual(fx.mutations, {"started": 1})
        fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
        self.tick()
        stopped = self.operation(issue)
        self.assertEqual(stopped["stage"], "canceled")
        self.assertEqual(stopped["op"], original["op"])
        self.assertEqual(stopped["effects"], original["effects"])
        docs = fx.add_issue(title="Improve instructions in README.md", number=2)
        self.engine.build = lambda op, text: dict(
            fx.build(op, text), contract="source", paths=["README.md"]
        )
        self.assertEqual(self.finish(docs)["proof"]["kind"], "source")

    def test_saved_frontend_push_is_reconciled_before_scope_hold(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.crash = ("push", "after")
        with self.assertRaises(Crash):
            self.tick()
            self.tick()
        original = self.operation(issue)
        # Simulate the path receipt from an older primary build.
        original.update(contract="source", paths=["web/package-lock.json"])
        self.journal.save(original)
        pending = original["effects"]["push"]
        self.assertNotIn("observed", pending)
        self.boot()
        self.engine.destination = Rollout(self.journal, None, fx, False)
        self.tick()
        held = self.operation(issue)
        self.assertEqual((held["stage"], held.get("error")), ("push", "Hold"))
        self.assertEqual(held["op"], original["op"])
        self.assertEqual(held["effects"]["push"]["id"], pending["id"])
        self.assertIn("observed", held["effects"]["push"])
        self.assertEqual(fx.mutations, {"started": 1, "review": 1, "push": 1})

    def test_hold_and_missing_destination_never_acquire_a_claim(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        for title in ("Hold off on changing README.md until I confirm",
                      "Do not implement this change", "Request for discussion only, no changes allowed",
                      "Update README.md and email me the summary"):
            issue = fx.add_issue(title=title)
            fx.issues[issue]["description"] = None
        self.tick()
        self.assertFalse(fx.mutations)
        self.assertFalse(fx.builds)

    def test_cancellation_at_each_publication_transport_stops_before_submission(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        for name, method in (("push", "push_branch"), ("pr", "create_pr"), ("merge", "merge_pr")):
            issue = fx.add_issue(number=len(fx.issues) + 1)
            submit = getattr(fx, method)
            def cancel_then_submit(*args, **kwargs):
                fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
                return submit(*args, **kwargs)
            count = fx.mutations[name]
            with patch.object(fx, method, side_effect=cancel_then_submit):
                self.tick()
                self.tick()
            self.assertEqual(fx.mutations[name], count)
            self.assertNotIn(name, self.operation(issue)["effects"])
            self.tick()
            self.assertEqual(self.operation(issue)["stage"], "canceled")

    def test_polling_continues_during_build_and_resume_consumes_original_result(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first = fx.add_issue()
        started, resume = Event(), Event()
        def slow_build(op, text):
            self.journal.event(op, stage="fixture", outcome="running")
            started.set()
            self.assertTrue(resume.wait(8))
            return fx.build(op, text)
        with ThreadPoolExecutor(max_workers=1) as executor:
            self.engine.executor = executor
            self.engine.build = slow_build
            try:
                self.tick()
                self.assertTrue(started.wait(5))
                original = self.operation(first)
                second = fx.add_issue(number=2)
                self.tick()
                self.assertEqual(self.operation(second)["stage"], "build")
                self.assertEqual(self.operation(second)["attempt"], 0)
                self.assertEqual(fx.mutations["started"], 2)
                self.assertFalse(fx.branches)
            finally:
                resume.set()
        self.boot()
        self.assertEqual(self.finish(first)["op"], original["op"])
        self.finish(second)
        self.assertEqual(fx.builds, {first: 1, second: 1})

    def test_rejected_candidate_cannot_reuse_an_earlier_attempt_on_rebuild(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        fx.integration_tip = git_id()
        fx.providers_unavailable = True
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "build")
        fx.providers_unavailable = False
        self.boot()
        self.assertEqual(self.finish(issue)["target"]["base_sha"], fx.integration_tip)
        self.assertEqual(fx.builds[issue], 3)

    def test_cancel_during_probe_revokes_next_disclosure(self):
        from uif.worker import run_worker, WorkerError
        from unittest.mock import Mock
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first = fx.add_issue()
        started, resume = Event(), Event()
        router = Mock()
        def slow_build(op, text):
            started.set()
            self.assertTrue(resume.wait(8))
            run_worker(router, self.root, text, ["README.md"], lambda: None)
            return fx.build(op, text)
        with ThreadPoolExecutor(max_workers=1) as executor:
            self.engine.executor = executor
            self.engine.build = slow_build
            try:
                self.tick()
                self.assertTrue(started.wait(5))
                fx.issues[first]["state_id"] = fx.binding["states"]["canceled"]
                self.tick()
                self.assertEqual(self.operation(first)["stage"], "canceled")
            finally:
                resume.set()
        self.assertIsInstance(self.engine.running[1].exception(), WorkerError)
        router.ask.assert_not_called()
        self.assertFalse(fx.branches)

    def test_drift_after_interruption_prior_to_merge_guard_can_rebuild(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        with patch.object(fx, "merge_pr", side_effect=Crash), self.assertRaises(Crash):
            self.tick()
        intent = self.operation(issue)["effects"]["merge"]
        self.assertTrue(intent["prepared"])
        fx.integration_tip = git_id()
        self.boot()
        result = self.finish(issue)
        self.assertEqual(result["withdrawn"][0]["intent"], intent)
        self.assertEqual(result["target"]["base_sha"], fx.integration_tip)
        self.assertEqual(fx.mutations["merge"], 1)
        self.assertEqual(fx.mutations["pr"], 1)

    def test_reconcile_original_merge_even_when_authority_is_lost(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        for change in (dict(assignee_id=uid()), dict(labels=["hold delivery"]),
                       dict(blocked_by=[uid()]), dict(description="Different scope")):
            issue = fx.add_issue(number=len(fx.issues) + 1)
            fx.crash = ("merge", "after")
            self.tick()
            with self.assertRaises(Crash):
                self.tick()
            original = self.operation(issue)
            mutations = fx.mutations.copy()
            fx.issues[issue].update(change)
            self.boot()
            self.tick()
            result = self.operation(issue)
            self.assertEqual(result["stage"], "merge")
            self.assertEqual(result["merged"]["number"], original["pr"])
            self.assertIn("observed", result["effects"]["merge"])
            self.assertEqual(fx.mutations, mutations)

    def test_publication_revalidates_binding_independently_of_issue(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        for method, name in (("push_branch", "push"), ("create_pr", "pr"), ("merge_pr", "merge")):
            issue = fx.add_issue(number=len(fx.issues) + 1)
            self.tick()
            count = fx.mutations[name]
            submit = getattr(fx, method)
            def changed(*args, **kwargs):
                with patch.object(fx, "get_issue", return_value=deepcopy(fx.issues[issue])), \
                     patch.object(fx, "validate", side_effect=LinearConflict("enrollment drift")):
                    return submit(*args, **kwargs)
            with patch.object(fx, method, side_effect=changed):
                self.tick()
            self.assertEqual(fx.mutations[name], count)
            self.assertEqual(self.operation(issue)["error"], "LinearConflict")
            self.assertNotIn(name, self.operation(issue)["effects"])
            fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
            self.tick()

    def test_revocation_without_build_stops_current_merge_cycle(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        submit = fx.merge_pr
        def interrupted(*args, **kwargs):
            self.engine.revoke()
            return submit(*args, **kwargs)
        with patch.object(fx, "merge_pr", side_effect=interrupted):
            self.tick()
        self.assertEqual(self.operation(issue)["stage"], "merge")
        self.assertFalse(fx.merges)
        self.assertFalse(fx.comments)
        self.finish(issue)
        self.assertEqual(fx.mutations["merge"], 1)

    def test_shutdown_before_transport_and_final_check_receipt(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        actual = fx.push_branch
        def stop(*args, **kwargs):
            self.engine.stopping.set()
            self.engine.revoke()
            return actual(*args, **kwargs)
        with patch.object(fx, "push_branch", side_effect=stop):
            self.tick()
        self.assertEqual(fx.mutations, {"started": 1, "review": 1})
        self.assertNotIn("push", self.operation(issue)["effects"])
        self.boot()
        self.assertTrue(self.finish(issue)["checks"]["final"])
        self.assertEqual(fx.mutations["push"], 1)

    def test_open_pr_drift_rebuilds_and_reconciles_lost_revision_push(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.checks_pending = True
        self.tick()
        self.tick()
        old = self.operation(issue)
        self.assertEqual(old["stage"], "merge")
        fx.integration_tip = git_id()
        fx.checks_pending = False
        self.tick()
        fx.crash = ("push", "after")
        with self.assertRaises(Crash):
            self.tick()
        self.boot()
        current = self.finish(issue)
        self.assertEqual(old["pr"], current["pr"])
        self.assertEqual(old["op"], current["op"])
        self.assertEqual(old["effects"]["push"], current["revisions"][0]["push"])
        self.assertEqual(old["target"]["candidate_sha"], current["target"]["previous_sha"])
        self.assertEqual(fx.integration_tip, current["target"]["base_sha"])
        self.assertEqual(fx.mutations["pr"], 1)
        self.assertEqual(fx.mutations["merge"], 1)
        self.assertEqual(fx.mutations["push"], 2)

    def test_revised_pr_refresh_reconciles_lost_response_once(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.checks_pending = True
        self.tick()
        self.tick()
        old = self.operation(issue)
        fx.pr_snapshot = fx.integration_tip
        fx.integration_tip = git_id()
        fx.checks_pending = False
        self.tick()
        fx.crash = ("refresh_base", "after")
        with self.assertRaises(Crash):
            self.tick()
        pending = self.operation(issue)
        self.assertIn("submission_boundary", pending["effects"]["refresh_base"])
        self.boot()
        current = self.finish(issue)
        self.assertEqual(current["op"], old["op"])
        self.assertEqual(current["pr"], old["pr"])
        self.assertTrue(current["effects"]["refresh_base"]["observed"])
        self.assertEqual(fx.mutations["refresh_base"], 1)
        self.assertEqual(fx.mutations["merge"], 1)

    def test_two_advances_keep_separate_base_refresh_receipts(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.checks_pending = True
        self.tick()
        self.tick()
        old = self.operation(issue)
        fx.pr_snapshot = fx.integration_tip
        fx.integration_tip = git_id()
        self.tick()
        self.tick()
        first = self.operation(issue)["effects"]["refresh_base"]
        self.assertTrue(first["observed"])
        fx.integration_tip = git_id()
        fx.checks_pending = False
        result = self.finish(issue)
        self.assertEqual(first, result["revisions"][-1]["refresh"])
        self.assertNotEqual(first["id"], result["effects"]["refresh_base"]["id"])
        self.assertEqual(result["pr"], old["pr"])
        self.assertEqual(fx.mutations["refresh_base"], 2)
        self.assertEqual(fx.mutations["merge"], 1)

    def test_observed_refresh_survives_restart_and_new_base(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.checks_pending = True
        self.tick()
        self.tick()
        initial = self.operation(issue)
        fx.pr_snapshot = fx.integration_tip
        fx.integration_tip = git_id()
        self.tick()
        fx.crash = ("refresh_base", "after")
        with self.assertRaises(Crash):
            self.tick()
        self.boot()
        # Interrupt after reconciliation persists the original refresh and
        # before the stage can move to merge.
        with patch.object(fx, "get_issue", side_effect=Crash):
            with self.assertRaises(Crash):
                self.tick()
        confirmed = self.operation(issue)["effects"]["refresh_base"]
        self.assertTrue(confirmed["observed"])
        self.boot()
        fx.pr_snapshot = fx.integration_tip = git_id()
        fx.checks_pending = False
        done = self.finish(issue)
        self.assertEqual(done["op"], initial["op"])
        self.assertEqual(done["pr"], initial["pr"])
        self.assertEqual(done["revisions"][-1]["refresh"], confirmed)
        self.assertEqual(fx.mutations["refresh_base"], 1)
        self.assertEqual(fx.mutations["pr"], 1)
        self.assertEqual(fx.mutations["merge"], 1)

    def test_confirmed_no_launch_preserves_prepared_intent(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()

        def unavailable(target, checkout, *, before_submit):
            before_submit()
            raise PublicationNotSubmitted("fixture executable unavailable")

        self.tick()
        with patch.object(fx, "push_branch", side_effect=unavailable):
            self.tick()
        pending = self.operation(issue)
        prepared = pending["effects"]["push"]
        self.assertTrue(prepared["prepared"])
        self.assertIn("last_non_submission", prepared)
        self.assertNotIn("submission_boundary", prepared)
        self.assertEqual(fx.mutations["push"], 0)
        self.boot()
        done = self.finish(issue)
        self.assertEqual(done["effects"]["push"]["id"], prepared["id"])
        self.assertEqual(fx.mutations["push"], 1)

    def test_window_withdrawal_during_marker_save_keeps_push_unsent(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        lease = Event()
        lease.set()
        self.engine.window_current = lease.is_set
        save = self.engine.j.save

        def withdraw(op):
            save(op)
            if op["effects"].get("push", {}).get("submission_boundary"):
                lease.clear()

        with patch.object(self.engine.j, "save", side_effect=withdraw):
            self.tick()
        pending = self.operation(issue)["effects"]["push"]
        self.assertTrue(pending["prepared"])
        self.assertIn("last_non_submission", pending)
        self.assertNotIn("submission_boundary", pending)
        self.assertEqual(fx.mutations["push"], 0)

    def test_unconfirmed_refresh_survives_another_base_change(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.checks_pending = True
        self.tick()
        self.tick()
        fx.pr_snapshot = fx.integration_tip
        fx.integration_tip = git_id()
        self.tick()
        fx.crash = ("refresh_base", "before")
        with self.assertRaises(Crash):
            self.tick()
        pending = self.operation(issue)
        self.boot()
        fx.integration_tip = git_id()
        fx.checks_pending = False
        self.tick()
        self.tick()
        current = self.operation(issue)
        self.assertEqual(current["stage"], "refresh_base")
        self.assertEqual(current["effects"], pending["effects"])
        self.assertEqual(fx.mutations["refresh_base"], 1)
        self.assertEqual(fx.mutations["merge"], 0)

    def test_historical_exclusion_and_fresh_intake_with_display_key_collision(self):
        fx = self.fixture
        historical = fx.add_issue()
        self.boot(bootstrap=True)
        self.tick()
        self.assertIsNone(self.operation(historical))
        self.assertFalse(fx.mutations)
        fresh = fx.add_issue(project=False)
        # Return an old identity with apparently new creation metadata; the activation ID set wins.
        fx.issues[historical]["created_at"] = fx.issues[fresh]["created_at"]
        fx.return_stale_rows = True
        self.assertEqual(fx.issues[fresh]["identifier"], fx.issues[historical]["identifier"])
        op = self.finish(fresh)
        self.tick()
        self.assertIsNone(self.operation(historical))
        self.assertEqual(self.operation(fresh)["op"], op["op"])
        self.assertEqual(fx.mutations, EXPECTED_MUTATIONS)
        self.assertEqual(fx.builds[fresh], 1)
        self.assertEqual(fx.comments[fresh][op["body"]], op["comment"])

    def test_fresh_issue_arrives_during_downtime_and_another_after_settlement(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        self.close_journal()
        first = fx.add_issue(number=1)
        self.boot()
        first_op = self.finish(first)
        second = fx.add_issue(number=2)
        second_op = self.finish(second)
        self.assertNotEqual(first_op["op"], second_op["op"])
        self.assertNotEqual(first_op["target"]["branch"], second_op["target"]["branch"])
        self.assertEqual(self.operation(first), first_op)
        self.assertEqual(fx.mutations, {k: v * 2 for k, v in EXPECTED_MUTATIONS.items() if k != "associate"})

    def test_full_rescan_discovers_an_old_delayed_event_inside_cutover(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        late = fx.add_issue()
        fx.late.add(late)
        self.tick()
        fx.now += timedelta(seconds=100)
        for _ in range(3):
            self.tick()
        fx.late.clear()
        self.tick()
        self.assertIsNone(self.operation(late))
        for _ in range(31):
            self.tick()
            if self.operation(late):
                break
        self.finish(late)

    def test_exact_overlap_survives_restart_and_releases_when_scope_is_distinct(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first, duplicate = fx.add_issue(), fx.add_issue(number=2)
        fx.issues[duplicate]["description"] = fx.issues[first]["description"]
        self.tick()
        held = self.operation(duplicate)
        self.assertEqual(held["error"], "DuplicateOutcome")
        self.boot()
        self.finish(first)
        self.tick()
        self.assertEqual(self.operation(duplicate)["effects"], {})
        self.assertEqual(fx.mutations["done"], 1)
        fx.issues[duplicate]["description"] += " Cover the additional interrupted request."
        settled = self.finish(duplicate)
        self.assertEqual(settled["op"], held["op"])
        self.assertEqual(fx.mutations["done"], 2)

    def test_same_wording_can_recur_after_distinct_completed_interval(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first = fx.add_issue()
        self.finish(first)
        self.tick()
        later = fx.add_issue(number=2)
        fx.issues[later]["description"] = fx.issues[first]["description"]
        self.finish(later)
        self.assertEqual(fx.mutations["done"], 2)

    def test_canceled_claim_before_publication_allows_other_original(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first, duplicate = fx.add_issue(), fx.add_issue(number=2)
        fx.issues[duplicate]["description"] = fx.issues[first]["description"]
        self.tick()
        self.assertEqual(self.operation(duplicate)["error"], "DuplicateOutcome")
        fx.issues[first]["state_id"] = fx.binding["states"]["canceled"]
        self.finish(duplicate)
        self.assertEqual(self.operation(first)["stage"], "canceled")
        self.assertEqual(fx.mutations["push"], 1)

    def test_cancel_with_an_open_pr_keeps_exact_request_under_original_custody(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first = fx.add_issue()
        fx.checks_pending = True
        self.tick()
        self.tick()
        original = self.operation(first)
        self.assertIn("pr", original)
        fx.issues[first]["state_id"] = fx.binding["states"]["canceled"]
        self.tick()
        self.assertEqual(self.operation(first)["stage"], "canceled")
        duplicate = fx.add_issue(number=2)
        fx.issues[duplicate]["description"] = fx.issues[first]["description"]
        self.boot()
        self.tick()
        self.assertEqual(self.operation(duplicate)["error"], "DuplicateOutcome")
        self.assertEqual(self.operation(duplicate)["effects"], {})
        self.assertEqual(fx.mutations["pr"], 1)

    def test_cancel_after_base_advance_keeps_the_original_published_branch(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        original = fx.add_issue()
        self.tick()
        push = fx.push_branch

        def advance_base(*args, **kwargs):
            push(*args, **kwargs)
            fx.integration_tip = git_id()

        with patch.object(fx, "push_branch", side_effect=advance_base):
            self.tick()
        rebuilt = self.operation(original)
        self.assertNotIn("push", rebuilt["effects"])
        self.assertIn("observed", rebuilt["revisions"][0]["push"])
        self.assertFalse(fx.prs)
        fx.issues[original]["state_id"] = fx.binding["states"]["canceled"]
        duplicate = fx.add_issue(number=2)
        fx.issues[duplicate]["description"] = fx.issues[original]["description"]
        self.boot()
        self.tick()
        self.assertEqual(self.operation(original)["stage"], "canceled")
        self.assertEqual(self.operation(duplicate)["error"], "DuplicateOutcome")
        self.assertEqual(self.operation(duplicate)["effects"], {})
        self.assertEqual(fx.mutations["push"], 1)

    def test_busy_submission_marker_defers_the_original_prepared_intent(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue(project=False)
        intents = {}

        # Release the competing writer before normal progress/defer saves.
        # Reopen the same database between each failed boundary.
        for stage in ("associate", "started", "review", "push", "pr", "merge",
                      "evidence", "done_write"):
            self.journal.db.execute("pragma busy_timeout=0")
            save = self.journal.save

            def contend(op):
                if stage not in intents and op["effects"].get(stage, {}).get("submission_boundary"):
                    intents[stage] = self.operation(issue)["effects"][stage]
                    with contextlib.closing(sqlite3.connect(self.root / "state.db")) as writer:
                        writer.execute("begin immediate")
                        try:
                            return save(op)
                        except sqlite3.OperationalError as exc:
                            self.assertEqual(exc.sqlite_errorcode, sqlite3.SQLITE_BUSY)
                            raise
                return save(op)

            with patch.object(self.journal, "save", side_effect=contend):
                for _ in range(3):
                    self.tick()
                    if stage in intents:
                        break
            held = self.operation(issue)
            self.assertEqual(held["stage"], stage)
            self.assertEqual(held["error"], "OperationalError")
            self.assertTrue(intents[stage]["prepared"])
            self.assertEqual(held["effects"][stage], intents[stage])
            self.assertEqual(fx.mutations["done" if stage == "done_write" else stage], 0)
            self.boot()

        done = self.finish(issue)
        self.assertEqual(done["op"], held["op"])
        for stage, intent in intents.items():
            self.assertEqual(done["effects"][stage]["id"], intent["id"])
            self.assertIn("observed", done["effects"][stage])
        self.assertEqual(fx.mutations, EXPECTED_MUTATIONS)

    def test_process_loss_after_marker_commit_preserves_uncertainty(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        save = self.journal.save

        def interrupted(op):
            save(op)
            if op["effects"].get("started", {}).get("submission_boundary"):
                raise Crash()

        with patch.object(self.journal, "save", side_effect=interrupted), self.assertRaises(Crash):
            self.tick()
        pending = self.operation(issue)["effects"]["started"]
        self.assertIn("submission_boundary", pending)
        self.boot()
        self.tick()
        held = self.operation(issue)
        self.assertEqual(held["error"], "Uncertain")
        self.assertEqual(held["effects"]["started"], pending)
        self.assertFalse(fx.mutations)

    def test_uncertain_recovery_does_not_repeat_any_committed_remote_effect(self):
        for remote, stage in (
            ("associate", "associate"), ("started", "started"), ("review", "review"),
            ("push", "push"), ("pr", "pr"), ("merge", "merge"), ("evidence", "evidence"),
            ("done", "done_write"),
        ):
            with self.subTest(remote=remote):
                self.close_journal()
                with tempfile.TemporaryDirectory() as directory:
                    self.root = Path(directory)
                    fx = self.fixture = DeliveryFixtures()
                    self.boot(bootstrap=True)
                    generation = self.journal.generation
                    self.tick()
                    issue = fx.add_issue(project=False)
                    fx.crash = (remote, "after")
                    with self.assertRaises(Crash):
                        for _ in range(4):
                            self.tick()
                    prior = self.operation(issue)
                    self.assertEqual(prior["stage"], stage)
                    self.assertEqual(fx.mutations[remote], 1)
                    self.assertIn("intent", prior["effects"][stage])
                    self.assertIn("submission_boundary", prior["effects"][stage])
                    self.assertNotIn("prepared", prior["effects"][stage])
                    self.assertNotIn("observed", prior["effects"][stage])
                    self.boot()
                    self.assertEqual(self.journal.generation, generation)
                    if remote in ("associate", "started", "review", "done"):
                        # The server applied this request, but the response
                        # never reached the owner. Its value alone is ambiguous.
                        for _ in range(3):
                            self.tick()
                        held = self.operation(issue)
                        self.assertEqual(held["stage"], stage)
                        self.assertEqual(held["effects"][stage], prior["effects"][stage])
                        self.assertEqual(held["op"], prior["op"])
                        self.assertEqual(held["error"], "Uncertain")
                        self.assertEqual(fx.mutations[remote], 1)
                        continue
                    result = self.finish(issue)
                    self.assertEqual(result["op"], prior["op"])
                    self.assertEqual(result["effects"][stage]["id"], prior["effects"][stage]["id"])
                    self.assertIn("observed", result["effects"][stage])
                    self.assertEqual(fx.mutations, EXPECTED_MUTATIONS)
                    self.assertEqual(fx.builds[issue], 1)
                    self.close_journal()

    def test_acknowledged_linear_writes_recover_after_lost_readback(self):
        for stage in ("associate", "started", "review", "done_write"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as directory:
                self.close_journal()
                self.root = Path(directory)
                fx = self.fixture = DeliveryFixtures()
                self.boot(bootstrap=True)
                self.tick()
                issue = fx.add_issue(project=False)
                save = self.journal.save

                def after_reply(op):
                    save(op)
                    if op["effects"].get(stage, {}).get("reply"):
                        raise Crash(stage)

                with patch.object(self.journal, "save", side_effect=after_reply), self.assertRaises(Crash):
                    for _ in range(4):
                        self.tick()
                prior = self.operation(issue)
                intent = prior["effects"][stage]
                self.assertNotIn("observed", intent)
                self.assertEqual(intent["reply"]["id"], issue)
                fx.issues[issue]["updated_at"] = (fx.now + timedelta(seconds=1)).isoformat()
                self.boot()
                result = self.finish(issue)
                self.assertEqual(result["op"], prior["op"])
                self.assertEqual(result["effects"][stage]["id"], intent["id"])
                self.assertEqual(result["effects"][stage]["reply"], intent["reply"])
                self.assertIn("observed", result["effects"][stage])
                self.assertEqual(fx.mutations, EXPECTED_MUTATIONS)
                self.close_journal()

    def test_successful_noop_after_another_actor_closes_cannot_settle_original(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        send = fx.set_state

        def race(binding, issue_id, role, *, expected, before_transport):
            if role != "done":
                return send(binding, issue_id, role, expected=expected, before_transport=before_transport)
            fx.require_current(binding, issue_id, expected)
            before_transport()
            fx.issues[issue_id].update(state_id=binding["states"]["done"],
                                       completed_at=fx.now.isoformat(), completion_event=None)
            return fx.update_reply(issue_id, "state_id")

        with patch.object(fx, "set_state", side_effect=race):
            self.tick()
            self.tick()
        prior = self.operation(issue)
        self.assertIn("reply", prior["effects"]["done_write"])
        self.boot()
        self.tick()
        held = self.operation(issue)
        self.assertEqual((held["stage"], held["error"]), ("done_write", "Uncertain"))
        self.assertEqual(prior["effects"], held["effects"])
        self.assertNotIn("observed", held["effects"]["done_write"])
        self.assertEqual(fx.mutations["done"], 0)
        self.assertEqual(len(fx.comments[issue]), 1)

    def test_independent_done_after_unknown_transport_cannot_settle_original(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.crash = ("done", "before")
        with self.assertRaises(Crash):
            for _ in range(4):
                self.tick()
        prior = self.operation(issue)
        self.assertEqual(prior["stage"], "done_write")
        self.assertEqual(fx.issues[issue]["state_id"], fx.binding["states"]["review"])
        fx.issues[issue].update(state_id=fx.binding["states"]["done"], completed_at=fx.now.isoformat())
        self.boot()
        fresh = fx.add_issue(number=2)
        self.finish(fresh)
        held = self.operation(issue)
        self.assertEqual(held["stage"], "done_write")
        self.assertEqual(held["effects"], prior["effects"])
        self.assertNotIn("observed", held["effects"]["done_write"])
        self.assertEqual(fx.mutations["done"], 2)  # Interrupted original plus the fresh issue.
        self.assertEqual(len(fx.comments[issue]), 1)

    def test_reopened_and_reclosed_issue_cannot_reuse_a_prior_completion(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        save = self.journal.save

        def after_reply(op):
            save(op)
            if op["effects"].get("done_write", {}).get("reply"):
                raise Crash("before readback")

        with patch.object(self.journal, "save", side_effect=after_reply), self.assertRaises(Crash):
            for _ in range(4):
                self.tick()
        prior = self.operation(issue)
        fx.issues[issue]["completed_at"] = (fx.now + timedelta(seconds=1)).isoformat()
        self.boot()
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "done_write")
        self.assertEqual(self.operation(issue)["effects"], prior["effects"])
        self.assertEqual(fx.mutations["done"], 1)

    def test_linear_crash_before_transport_recovers_original_prepared_intent(self):
        for mutation, stage, method in (
            ("associate", "associate", "set_project"), ("started", "started", "set_state"),
            ("review", "review", "set_state"), ("done", "done_write", "set_state"),
            ("evidence", "evidence", "add_comment"),
        ):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as directory:
                self.close_journal()
                self.root = Path(directory)
                fx = self.fixture = DeliveryFixtures()
                self.boot(bootstrap=True)
                self.tick()
                issue = fx.add_issue(project=False)
                original = getattr(fx, method)

                def interrupt_before_transport(*args, **kwargs):
                    if method != "set_state" or args[2] == mutation:
                        def crash():
                            raise Crash(stage)
                        kwargs["before_transport"] = crash
                    return original(*args, **kwargs)

                with patch.object(fx, method, side_effect=interrupt_before_transport), self.assertRaises(Crash):
                    for _ in range(4):
                        self.tick()
                prior = self.operation(issue)
                intent = prior["effects"][stage]
                self.assertEqual(prior["stage"], stage)
                self.assertIs(intent["prepared"], True)
                self.assertNotIn("submission_boundary", intent)
                self.assertEqual(fx.mutations[mutation], 0)
                self.boot()
                settled = self.finish(issue)
                recorded = settled["effects"][stage]
                self.assertEqual(prior["op"], settled["op"])
                self.assertEqual(prior["comment"], settled["comment"])
                self.assertEqual(recorded["id"], intent["id"])
                self.assertEqual(recorded["intent"], intent["intent"])
                self.assertIn("submission_boundary", recorded)
                self.assertIn("observed", recorded)
                self.assertEqual(fx.mutations, EXPECTED_MUTATIONS)
                self.close_journal()

    def test_continuation_after_merge_reply_loss_uses_original_without_admission(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        original = MonitoredWindow(fx.now, fx.now + timedelta(minutes=1), frozenset([issue]))
        self.engine.window = original
        fx.crash = ("merge", "after")
        self.tick()
        with self.assertRaises(Crash):
            self.tick()
        prior = self.operation(issue)
        self.assertEqual(prior["stage"], "merge")
        self.assertNotIn("observed", prior["effects"]["merge"])
        key = issue, prior["op"]
        activation = "select * from activation"
        baseline = self.journal.db.execute(activation).fetchall()
        fx.now = original.end + timedelta(minutes=1)
        late = fx.add_issue(number=2)
        renewal = MonitoredWindow(fx.now, fx.now + timedelta(minutes=2), frozenset(),
                                  frozenset([key]), original.end)
        with patch.object(fx, "list_created", side_effect=AssertionError("unexpected discovery")):
            # Neither a bad pair nor a premature readback can poison the
            # previously accepted selection or consume any authority.
            for invalid in (renewal._replace(continuations=frozenset([(issue, uid())])),
                            renewal._replace(first_witness=original.start)):
                self.engine.window = invalid
                with self.assertRaises(Hold):
                    self.tick()
                self.assertEqual(self.engine.accepted_window, original)
            with patch("uif.parallel.DeliveryPool") as pool:
                self.engine.window = select_window(self.engine.accepted_window, renewal, pool)
                pool.revoke.assert_called_once_with()
            self.engine.scan(lambda: self.fail("unexpected portfolio poll"))
            self.assertEqual(self.engine.accepted_window, renewal)
            self.boot()
            self.engine.window = renewal
            settled = self.finish(issue)
        self.assertEqual(self.journal.db.execute(activation).fetchall(), baseline)
        self.assertIsNone(self.operation(late))
        self.assertEqual(settled["op"], prior["op"])
        self.assertEqual(settled["effects"]["merge"]["id"], prior["effects"]["merge"]["id"])
        self.assertEqual(fx.mutations, {k: v for k, v in EXPECTED_MUTATIONS.items() if k != "associate"})

    def test_shared_viewer_blocks_all_delivery_modes_before_discovery_or_claim(self):
        from uif.engine import TransitionWriterUnavailable

        fx = self.fixture
        fx.binding["viewer_id"] = fx.binding["creator_ids"][0]
        self.boot(bootstrap=True)
        fx.now += timedelta(seconds=1)
        issue = fx.add_issue()
        start = fx.now
        fresh = MonitoredWindow(start, start + timedelta(minutes=1), frozenset([issue]))
        renewal = fresh._replace(issues=frozenset(), continuations=frozenset([(issue, uid())]))
        baseline = self.journal.db.execute("select * from activation").fetchall()
        with patch.object(fx, "list_created", side_effect=AssertionError("discovery denied")):
            for window in (None, fresh, renewal):
                self.engine.window = window
                with self.assertRaises(TransitionWriterUnavailable):
                    self.tick()
                self.assertEqual(self.journal.db.execute("select * from activation").fetchall(), baseline)
                self.assertIsNone(self.operation(issue))
        self.assertFalse(fx.mutations)
        self.assertFalse(fx.builds)

    def test_writer_collision_before_done_readback_retains_the_original_for_reconciliation(self):
        from uif.engine import TransitionWriterUnavailable

        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        send = fx.set_state

        def race(binding, issue_id, role, *, expected, before_transport):
            if role != "done":
                return send(binding, issue_id, role, expected=expected, before_transport=before_transport)
            before_transport()
            binding["creator_ids"].append(binding["viewer_id"])
            fx.issues[issue_id].update(state_id=binding["states"]["done"],
                                       completed_at=fx.now.isoformat(), completion_event=uid())
            return fx.update_reply(issue_id, "state_id")

        with patch.object(fx, "set_state", side_effect=race):
            self.tick()
            self.tick()
        prior = self.operation(issue)
        self.assertEqual(prior["stage"], "done_write")
        self.assertIn("reply", prior["effects"]["done_write"])
        self.assertNotIn("observed", prior["effects"]["done_write"])
        with self.assertRaises(TransitionWriterUnavailable):
            self.tick()
        self.assertEqual(self.operation(issue), prior)
        self.assertEqual(fx.mutations["done"], 0)

    def test_changed_writer_at_transport_marker_prevents_write(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        save = self.journal.save

        def collision(op):
            save(op)
            if "submission_boundary" in op["effects"].get("started", {}):
                fx.binding["creator_ids"].append(fx.binding["viewer_id"])

        with patch.object(self.journal, "save", side_effect=collision):
            self.tick()
        held = self.operation(issue)
        self.assertIn("last_non_submission", held["effects"]["started"])
        self.assertTrue(held["effects"]["started"]["prepared"])
        self.assertFalse(fx.mutations)
        self.assertFalse(fx.builds)

    def test_ordinary_restart_does_not_resume_a_monitored_original(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        window = MonitoredWindow(fx.now, fx.now + timedelta(minutes=1), frozenset([issue]))
        self.engine.window = window
        self.tick()
        prior = self.operation(issue)
        self.assertIn("admission", prior)
        fx.now = window.end + timedelta(minutes=1)
        self.boot()
        with self.assertRaises(Hold):
            self.engine.step(prior)
        independent = fx.add_issue(number=2)
        self.finish(independent)
        self.assertEqual(self.operation(issue), prior)
        self.assertEqual(fx.mutations["done"], 1)
        self.assertEqual(fx.mutations["push"], 1)
        self.engine.window = MonitoredWindow(fx.now, fx.now + timedelta(minutes=2), frozenset(),
                                             frozenset([(issue, prior["op"])]), window.end)
        self.assertEqual(self.finish(issue)["op"], prior["op"])
        self.assertEqual(fx.mutations["done"], 2)

    def test_new_named_interval_never_inherits_the_prior_batch(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        first = fx.add_issue()
        fx.issues[first]["labels"] = ["hold delivery"]
        prior = MonitoredWindow(fx.now, fx.now + timedelta(minutes=1), frozenset([first]),
                                first_witness=fx.now - timedelta(seconds=30))
        self.engine.window = prior
        self.tick()
        frozen = self.operation(first)
        fx.issues[first]["labels"] = []
        fx.now = prior.end + timedelta(minutes=1)
        later = fx.add_issue(number=2)
        fresh = MonitoredWindow(fx.now, fx.now + timedelta(minutes=1), frozenset([later]),
                                first_witness=fx.now - timedelta(seconds=30))
        with patch("uif.parallel.DeliveryPool") as pool:
            with self.assertRaises(Hold):
                select_window(prior, fresh._replace(first_witness=prior.start), pool)
            self.engine.window = select_window(prior, fresh, pool)
            pool.revoke.assert_called_once_with()
        self.finish(later)
        self.assertEqual(self.operation(first), frozen)
        self.assertEqual(fx.mutations["done"], 1)

    def test_legacy_or_unmonitored_operation_is_never_backfilled_by_a_lease(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.issues[issue]["labels"] = ["hold delivery"]
        self.tick()
        original = self.operation(issue)
        self.assertNotIn("admission", original)
        fx.issues[issue]["labels"] = []
        fresh = MonitoredWindow(fx.now - timedelta(seconds=1), fx.now + timedelta(minutes=1),
                                frozenset([issue]))
        self.engine.window = fresh
        self.tick()
        self.assertEqual(self.operation(issue), original)
        fx.now = fresh.end + timedelta(minutes=1)
        self.engine.window = MonitoredWindow(fx.now, fx.now + timedelta(minutes=1), frozenset(),
                                             frozenset([(issue, original["op"])]), fresh.end)
        with self.assertRaises(Hold):
            self.tick()
        self.assertEqual(self.operation(issue), original)
        self.assertFalse(fx.mutations)

    def test_revocation_during_service_preparation_blocks_switch_after_merge(self):
        fx = self.fixture
        fx.config["service_release"] = True
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        attempted = []

        def build(op, text):
            return dict(fx.build(op, text), contract="service", paths=["src/uif/engine.py"])

        def prepare(op, text, *, before_switch):
            before_switch()
            attempted.append("prepared")
            fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
            before_switch()
            attempted.append("switched")
            return fx.destination(op, text)

        self.engine.build = build
        prepare.preflight = lambda: None
        self.engine.destination = prepare
        self.tick()
        self.tick()
        self.assertEqual(attempted, ["prepared"])
        held = self.operation(issue)
        self.assertEqual(held["stage"], "destination")
        self.assertNotIn("proof", held)
        held["rollout"] = {"fixture": "intent"}
        self.journal.save(held)
        prepare.reconcile_stopped = lambda op: None
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "destination")
        self.assertTrue(self.operation(issue)["stopped"])
        prepare.reconcile_stopped = lambda op: "original_selected"
        self.tick()
        stopped = self.operation(issue)
        self.assertEqual(stopped["stopped_installation"], "original_selected")
        self.assertEqual(stopped["stage"], "canceled")
        self.assertEqual(stopped["merged"], held["merged"])
        self.assertEqual(fx.mutations["merge"], 1)
        self.assertEqual(fx.mutations["evidence"] + fx.mutations["done"], 0)

    def test_original_service_merge_reserves_installation_after_restart(self):
        fx = self.fixture
        fx.config["service_release"] = True
        self.boot(bootstrap=True)
        self.tick()
        first = fx.add_issue(number=1)
        second = None
        deployment_ready = False

        def build(op, text):
            candidate = fx.build(op, text)
            if op["id"] in (first, second):
                return dict(candidate, contract="service", paths=["src/uif/engine.py"])
            return dict(candidate, contract="source", paths=["README.md"])

        def destination(op, text, *, before_switch=None):
            if before_switch is not None:
                before_switch()
            if op["id"] == first and not deployment_ready:
                return None
            return fx.destination(op, text)

        destination.preflight = lambda: None
        self.engine.build, self.engine.destination = build, destination
        self.tick()
        self.tick()
        original = self.operation(first)
        self.assertEqual(original["stage"], "destination")
        self.boot()
        self.engine.build, self.engine.destination = build, destination
        second = fx.add_issue(number=2)
        independent = fx.add_issue(number=3)
        self.finish(independent)
        awaiting = self.operation(second)
        self.assertEqual(awaiting["stage"], "merge")
        self.assertEqual(fx.mutations["merge"], 2)
        self.assertNotIn(
            (awaiting["op"], awaiting["pr"]), fx.merges
        )
        self.assertEqual(self.operation(first)["op"], original["op"])
        deployment_ready = True
        done = self.finish(first)
        self.assertEqual(done["merged"], original["merged"])
        self.finish(second)
        self.assertEqual(fx.mutations["merge"], 3)
        self.assertEqual(fx.mutations["done"], 3)

    def test_same_body_wrong_comment_does_not_reconcile_lost_write(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.crash = ("evidence", "after")
        with self.assertRaises(Crash):
            for _ in range(4):
                self.tick()
        prior = self.operation(issue)
        fx.comments[issue][prior["body"]] = uid()
        self.boot()
        for canceled in (False, True):
            if canceled:
                fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
            self.tick()
            held = self.operation(issue)
            self.assertEqual(held["stage"], "evidence")
            self.assertEqual(held["effects"]["evidence"], prior["effects"]["evidence"])
            self.assertNotIn("observed", held["effects"]["evidence"])
            self.assertEqual(fx.mutations["evidence"], 1)
            self.assertEqual(fx.mutations["done"], 0)

    def test_markerless_linear_intent_remains_uncertain_after_restart(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        with patch.object(fx, "set_state", side_effect=Crash), self.assertRaises(Crash):
            self.tick()
        prior = self.operation(issue)
        legacy = prior["effects"]["started"]
        del legacy["prepared"]
        self.journal.save(prior)
        self.boot()
        self.tick()
        self.assertEqual(self.operation(issue)["effects"]["started"], legacy)
        self.assertFalse(fx.mutations)

    def test_linear_readback_survives_crash_before_stage_advance(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        original = self.engine.advance

        def crash_after_readback(op, stage, **updates):
            if stage == "build":
                raise Crash(stage)
            return original(op, stage, **updates)

        with patch.object(self.engine, "advance", side_effect=crash_after_readback), self.assertRaises(Crash):
            self.tick()
        prior = self.operation(issue)
        self.assertEqual(prior["stage"], "started")
        self.assertIn("observed", prior["effects"]["started"])
        self.boot()
        settled = self.finish(issue)
        self.assertEqual(settled["effects"]["started"], prior["effects"]["started"])
        self.assertEqual(fx.mutations["started"], 1)

    def test_linear_lost_response_stays_uncertain_after_ownership_changes(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.crash = ("started", "after")
        with self.assertRaises(Crash):
            self.tick()
        prior = self.operation(issue)["effects"]["started"]
        owner = uid()
        fx.issues[issue]["assignee_id"] = owner
        self.boot()
        self.tick()
        held = self.operation(issue)
        self.assertEqual(held["stage"], "started")
        self.assertEqual(held["effects"]["started"]["id"], prior["id"])
        self.assertNotIn("observed", held["effects"]["started"])
        self.assertEqual(fx.issues[issue]["assignee_id"], owner)
        self.assertEqual(fx.mutations, {"started": 1})
        self.assertFalse(fx.builds)

    def test_shutdown_at_linear_boundary_leaves_intent_prepared(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        original = fx.require_current

        def stop_after_validation(*args):
            original(*args)
            self.engine.stopping.set()

        with patch.object(fx, "require_current", side_effect=stop_after_validation):
            self.tick()
        original_intent = self.operation(issue)["effects"]["started"]
        self.assertIs(original_intent["prepared"], True)
        self.assertFalse(fx.mutations)
        self.boot()
        settled = self.finish(issue)
        self.assertEqual(settled["effects"]["started"]["id"], original_intent["id"])

    def test_shutdown_after_submission_marker_but_before_transport_recovers(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        save = self.journal.save

        def stop_after_marker(op):
            save(op)
            if op["effects"].get("started", {}).get("submission_boundary"):
                self.engine.stopping.set()

        with patch.object(self.journal, "save", side_effect=stop_after_marker):
            self.tick()
        intent = self.operation(issue)["effects"]["started"]
        self.assertTrue(intent["prepared"])
        self.assertIn("last_non_submission", intent)
        self.assertNotIn("submission_boundary", intent)
        self.assertFalse(fx.mutations)
        self.boot()
        settled = self.finish(issue)
        self.assertEqual(settled["effects"]["started"]["id"], intent["id"])
        self.assertEqual(fx.mutations["started"], 1)

    def test_premerge_interruption_rechecks_and_retries_the_same_conditional_merge(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        interrupted = fx.add_issue(number=1)
        fx.crash = ("merge", "before")
        self.tick()
        with self.assertRaises(Crash):
            self.tick()
        prior = self.operation(interrupted)
        self.assertEqual(prior["stage"], "merge")
        self.assertFalse(fx.merges)
        checks_before_restart = fx.preflights[prior["op"]]
        self.boot()
        fx.checks_pending = True
        self.tick()
        held = self.operation(interrupted)
        self.assertEqual(held["stage"], "merge")
        self.assertEqual(held["effects"]["merge"]["id"], prior["effects"]["merge"]["id"])
        self.assertGreater(fx.preflights[prior["op"]], checks_before_restart)
        self.assertFalse(fx.merges)
        self.assertEqual(fx.mutations["merge"], 1)
        fx.checks_pending = False
        settled = self.finish(interrupted)
        self.assertEqual(prior["op"], settled["op"])
        self.assertEqual(prior["target"], settled["target"])
        self.assertEqual(prior["pr"], settled["pr"])
        self.assertEqual(prior["effects"]["merge"]["id"], settled["effects"]["merge"]["id"])
        self.assertEqual(fx.merge_targets[0], fx.merge_targets[1])
        self.assertEqual(len(fx.merges), 1)
        self.assertEqual(fx.mutations["merge"], 2)
        self.assertEqual(fx.builds[interrupted], 1)

    def test_crash_before_transport_guard_reuses_definitely_unsent_intent(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        with patch.object(fx, "create_pr", side_effect=Crash), self.assertRaises(Crash):
            self.tick()
        intent = self.operation(issue)["effects"]["pr"]
        self.assertTrue(intent["prepared"])
        self.assertEqual(fx.mutations["pr"], 0)
        self.boot()
        done = self.finish(issue)
        self.assertEqual(done["effects"]["pr"]["id"], intent["id"])
        self.assertIn("submission_boundary", done["effects"]["pr"])
        self.assertEqual(fx.mutations["pr"], 1)

    def test_presubmission_crash_on_nonconditional_write_stays_unknown_and_refills(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        uncertain = fx.add_issue(number=1)
        fx.crash = ("pr", "before")
        self.tick()
        with self.assertRaises(Crash):
            self.tick()
        prior = self.operation(uncertain)
        self.assertEqual(prior["stage"], "pr")
        self.assertFalse(fx.prs)
        self.boot()
        next_issue = fx.add_issue(number=2)
        self.finish(next_issue)
        after = self.operation(uncertain)
        self.assertEqual(after["stage"], "pr")
        self.assertEqual(after["effects"]["pr"], prior["effects"]["pr"])
        self.assertEqual(fx.mutations["pr"], 2)
        self.assertEqual(len(fx.prs), 1)
        self.assertNotIn(prior["op"], fx.prs)

    def test_projectless_scope_is_resolved_before_any_effect(self):
        fx = self.fixture
        team = fx.team_key
        fx.binding.update(team_key=team, project_name=team.lower())
        self.boot(bootstrap=True)
        self.tick()
        held = []
        for title, detail in (
            (f"Update {team} team settings", ""),
            (f"Update {team}-42 settings", ""),
            (f"Which {team} project should receive this request?", ""),
            (f"Do not target the {team} project", ""),
            (f"Update {team} docs if this belongs to {team}", ""),
            (f"Update {team} docs", "Project: unknown"),
            (f"Improve the {team} project", "Target: XYZ"),
            (f"Improve {team} docs", "Also update the XyZ dashboard"),
            (f"Improve {team} docs", "Repository: some-other/source"),
            (f"Improve {team} docs", f"Project: {team}\nDo not associate this issue with {team}."),
            (f"Improve {team} docs", f"Project: {team}\nDo not assign to this project."),
            (f"Improve {team} docs", f"Project: {team}\nDo not route to {team}."),
            (f"Improve {team} docs", f"Project: {team}\nNot for this project."),
            (f"Improve {team} docs", f"Project: {team}\n- Project: elsewhere"),
            (f"Improve {team} docs", f"Project: {team}\n**Project:** elsewhere"),
            (f"Improve {team} docs", f"> Project: {team}"),
            (f"Improve {team} docs", f"- > Project: {team}"),
            (f"Improve {team} docs", f"Project: {team}\nDo **not** associate this issue with {team}."),
            (f"Improve {team} docs", f"Project: {team}\nNot for {team}."),
            (f"Improve {team} docs", f"Project: {team}\nDo not use the {team} project."),
            (f"Improve {team} docs", f"Project: {team}\n*Project:* elsewhere"),
            (f"Improve {team} docs", f"Project: {team}\n# Project: elsewhere"),
            (f"Improve {team} docs", f"Project: {team}_"),
            (f"Improve {team} docs", f"~~Project: {team}~~"),
            (f"Improve {team} docs", f"Project: ~~{team}~~"),
            (f"Improve {team} docs", f"```\nProject: {team}\n```"),
        ):
            uid = fx.add_issue(project=False, title=title)
            fx.issues[uid]["description"] = detail
            held.append(uid)
        self.tick()
        self.boot()
        self.tick()
        self.assertFalse(fx.mutations)
        self.assertFalse(fx.builds)
        for uid in held:
            self.assertIsNone(fx.issues[uid]["project_id"])
            self.assertEqual(self.operation(uid)["stage"], "new")
            self.assertFalse(self.operation(uid)["effects"])
        fx.issues[held[0]]["title"] = f"Improve {team} docs"
        fx.issues[held[0]]["description"] = f"~~Project: elsewhere~~\n- **Project:** {team}"
        self.finish(held[0])
        self.assertEqual(fx.mutations["associate"], 1)
        self.assertEqual(set(fx.builds), {held[0]})

    def test_project_binding_takes_precedence_over_legacy_text_aliases(self):
        fx = self.fixture
        fx.config["scope_terms"] = ["old project hint"]
        fx.config["other_scopes"] = ["another product"]
        self.boot(bootstrap=True)
        self.tick()
        bound = fx.add_issue(title="Document Lean terminology and another product")
        self.finish(bound)
        unbound = fx.add_issue(project=False, title="Improve old project hint")
        fx.issues[unbound]["description"] = "Verify reliable completion."
        self.tick()
        self.assertEqual(self.operation(unbound)["stage"], "new")
        self.assertFalse(self.operation(unbound)["effects"])

    def test_wrong_authority_wrong_project_ambiguous_scope_and_dependencies(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        denied = {}
        for name, updates in (
            ("unauthorized creator", {"creator_id": uid()}),
            ("foreign team", {"team_id": uid()}),
            ("wrong project", {"project_id": uid()}),
            ("externally sourced", {"native_creation": False}),
            ("existing owner", {"assignee_id": uid()}),
            ("delegated", {"delegate_id": uid()}),
            ("parent scope", {"parent_id": uid()}),
            ("issue on hold", {"labels": ["Hold Delivery"]}),
            ("ambiguous project", {"project_id": None, "title": "Improve automatic checks"}),
            ("conflicting project", {"description": "Project: sibling"}),
            ("wrong repository", {"description": "repository: some-other/source"}),
        ):
            issue = fx.add_issue()
            fx.issues[issue].update(updates)
            denied[name] = issue
        blocked = fx.add_issue()
        fx.issues[blocked]["blocked_by"] = [uid()]
        self.tick()
        self.assertFalse(fx.mutations)
        self.assertEqual(self.operation(denied["wrong project"])["stage"], "excluded")
        self.assertIsNone(self.operation(denied["foreign team"]))
        self.assertEqual(self.operation(blocked)["stage"], "new")
        fx.issues[blocked]["blocked_by"] = []
        self.finish(blocked)
        self.assertEqual(set(fx.builds), {blocked})
        for name, issue in denied.items():
            self.assertNotIn(issue, fx.comments, name)

    def test_cancellation_during_work_honors_existing_effects_and_allows_next_issue(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        canceled = fx.add_issue(number=1)
        self.tick()
        self.assertEqual(self.operation(canceled)["stage"], "review")
        fx.issues[canceled]["state_id"] = fx.binding["states"]["canceled"]
        next_issue = fx.add_issue(number=2)
        self.finish(next_issue)
        stopped = self.operation(canceled)
        self.assertEqual(stopped["stage"], "canceled")
        self.assertIn("started", stopped["effects"])
        self.assertNotIn(stopped["op"], fx.prs)
        self.assertNotIn(canceled, fx.comments)

    def test_canceled_after_lost_merge_response_reconciles_exact_original_without_writes(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        canceled = fx.add_issue()
        fx.crash = ("merge", "after")
        self.tick()
        with self.assertRaises(Crash):
            self.tick()
        prior = self.operation(canceled)
        pr_key = (prior["op"], prior["pr"])
        receipt = fx.merges[pr_key]
        before = fx.mutations.copy()
        fx.issues[canceled]["state_id"] = fx.binding["states"]["canceled"]
        self.boot()
        fx.merge_lookups.clear()
        self.tick()
        stopped = self.operation(canceled)
        self.assertEqual(stopped["stage"], "canceled")
        self.assertIn(pr_key, fx.merge_lookups)
        self.assertEqual(stopped["merged"]["merge_sha"], receipt.merge_sha)
        self.assertEqual(stopped["merged"]["url"], receipt.url)
        self.assertEqual(stopped["effects"]["merge"]["id"], prior["effects"]["merge"]["id"])
        self.assertIn("observed", stopped["effects"]["merge"])
        self.assertEqual(fx.mutations, before)
        self.assertNotIn(canceled, fx.comments)
        self.assertEqual(fx.issues[canceled]["state_id"], fx.binding["states"]["canceled"])

    def test_vague_project_bound_issue_pauses_until_original_scope_is_clarified(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue(title="Please fix this")
        fx.issues[issue]["description"] = None
        self.tick()
        waiting = self.operation(issue)
        self.assertEqual(waiting["stage"], "new")
        self.assertFalse(waiting["effects"])
        self.assertFalse(fx.builds)
        self.assertFalse(fx.mutations)
        self.assertEqual(fx.issues[issue]["state_id"], fx.binding["states"]["todo"])
        fx.issues[issue]["description"] = (
            "## Dependencies and holds\n\nRecord any permission, operational hold or pending operation."
        )
        self.tick()
        self.assertFalse(self.operation(issue)["effects"])
        fx.issues[issue]["title"] = "Reject partial completion receipts during recovery"
        fx.issues[issue]["description"] += "\n\nVerify that a receipt missing its artifact digest stays pending."
        completed = self.finish(issue)
        self.assertEqual(waiting["op"], completed["op"])

    def test_specific_outcome_in_a_filled_template_can_clarify_a_generic_title(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue(title="Please fix this")
        fx.issues[issue]["description"] = (
            "## Outcome\n\nWho benefits and what can they do afterwards?\n\n"
            "## Dependencies and holds\n\nRecord any permission, operational hold or pending operation."
        )
        self.tick()
        self.assertFalse(fx.mutations)
        fx.issues[issue]["description"] = fx.issues[issue]["description"].replace(
            "Record any permission, operational hold or pending operation.", "No known dependencies."
        )
        self.tick()
        self.assertFalse(fx.mutations)
        fx.issues[issue]["description"] = fx.issues[issue]["description"].replace(
            "Who benefits and what can they do afterwards?", "Explain recovery after a missing build receipt in README.md."
        )
        self.finish(issue)
        self.assertEqual(fx.mutations["done"], 1)

    def test_existing_owner_or_postbuild_scope_change_holds_publication(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        reassigned = fx.add_issue(number=1)
        altered = fx.add_issue(number=2)
        self.tick()
        fx.issues[reassigned]["assignee_id"] = uid()
        fx.issues[altered]["description"] = "Replace accepted scope with another change."
        self.tick()
        self.assertFalse(fx.prs)
        self.assertEqual(self.operation(reassigned)["stage"], "review")
        self.assertEqual(self.operation(altered)["stage"], "review")

    def test_race_before_mutation_preserves_owner_and_prepared_intent(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        original = fx.set_state
        owner = uid()

        def assign_before_write(binding, issue_id, role, *, expected, before_transport):
            fx.issues[issue_id]["assignee_id"] = owner
            original(binding, issue_id, role, expected=expected, before_transport=before_transport)

        with patch.object(fx, "set_state", side_effect=assign_before_write):
            self.tick()
        observed = self.operation(issue)
        self.assertEqual(observed["stage"], "started")
        intent = observed["effects"]["started"]
        self.assertIs(intent["prepared"], True)
        self.assertEqual(fx.issues[issue]["assignee_id"], owner)
        self.assertFalse(fx.mutations)
        fx.issues[issue]["assignee_id"] = None
        self.assertEqual(self.finish(issue)["effects"]["started"]["id"], intent["id"])
        self.assertEqual(fx.mutations["started"], 1)

    def test_throttling_in_prewrite_tracker_read_preserves_definitely_unsent_intent(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()

        def throttle_before_mutation(binding, issue_id, expected):
            raise LinearRateLimited("fixture throttled during pre-write issue verification")

        with patch.object(fx, "require_current", side_effect=throttle_before_mutation):
            with self.assertRaises(LinearRateLimited):
                self.tick()
        unsent = self.operation(issue)
        self.assertEqual(unsent["stage"], "started")
        self.assertIs(unsent["effects"]["started"]["prepared"], True)
        self.assertFalse(fx.mutations)
        self.boot()
        settled = self.finish(issue)
        self.assertEqual(unsent["op"], settled["op"])
        self.assertEqual(unsent["effects"]["started"]["id"], settled["effects"]["started"]["id"])
        self.assertEqual(fx.mutations["started"], 1)

    def test_existing_branch_at_wrong_head_blocks_publication(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        target = self.operation(issue)["target"]
        other_head = git_id()
        fx.branches[target["branch"]] = other_head
        self.tick()
        self.assertEqual(fx.branches[target["branch"]], other_head)
        self.assertEqual(self.operation(issue)["stage"], "push")
        self.assertFalse(fx.prs)
        self.assertEqual(fx.mutations["push"], 0)

    def test_partial_review_never_pushes_and_only_rebuilds_when_safe(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue(title="Update README.md and guide.md")
        self.tick()
        op = self.operation(issue)
        op.update(paths=["README.md"], contract="incomplete")
        self.journal.save(op)
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "push")
        fx.integration_tip = git_id()
        branch = op["target"]["branch"]
        fx.branches[branch] = git_id()
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "push")
        del fx.branches[branch]
        self.tick()
        recovered = self.operation(issue)
        self.assertEqual(recovered["op"], op["op"])
        self.assertIn(op["target"], recovered["superseded"])
        self.assertEqual(fx.mutations["push"], 0)

    def test_base_change_before_push_rebuilds_same_operation_on_current_base(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        self.tick()
        built = self.operation(issue)
        fx.integration_tip = git_id()
        completed = self.finish(issue)
        self.assertEqual(built["op"], completed["op"])
        self.assertIn(built["target"], completed["superseded"])
        self.assertEqual(completed["target"]["base_sha"], fx.integration_tip)
        self.assertNotEqual(completed["target"]["candidate_sha"], built["target"]["candidate_sha"])
        self.assertEqual(fx.builds[issue], 2)
        self.assertEqual(fx.mutations["push"], 1)
        self.assertNotIn(built["target"]["candidate_sha"], fx.branches.values())

    def test_provider_throttle_pending_checks_and_failed_destination_recover(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        fx.tracker_unavailable = True
        with self.assertRaises(LinearRateLimited):
            self.tick()
        fx.tracker_unavailable = False
        fx.wrong_identity = True
        with self.assertRaises(LinearConflict):
            self.tick()
        fx.wrong_identity = False
        fx.providers_unavailable = True
        issue = fx.add_issue()
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "build")
        self.assertFalse(fx.branches)
        fx.providers_unavailable = False
        fx.checks_pending = True
        self.tick()
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "merge")
        self.assertFalse(fx.merges)
        fx.checks_pending = False
        fx.destination_unavailable = True
        self.tick()
        self.assertEqual(self.operation(issue)["stage"], "destination")
        self.assertEqual(fx.issues[issue]["state_id"], fx.binding["states"]["review"])
        self.assertEqual(len(fx.merges), 1)
        self.assertFalse(fx.comments)
        fx.destination_unavailable = False
        self.finish(issue)
        self.assertEqual(fx.mutations["merge"], 1)
        self.assertEqual(fx.mutations["done"], 1)
        self.assertEqual(fx.builds[issue], 2)

    def test_offline_settings_migration_retains_identity_cursor_and_pending_intents(self):
        fx = self.fixture
        self.boot(bootstrap=True)
        self.tick()
        issue = fx.add_issue()
        fx.crash = ("push", "after")
        self.tick()
        with self.assertRaises(Crash):
            self.tick()
        original = self.operation(issue)
        activation = "select generation,cutoff,cursor,last_sync,scans from activation"
        before = self.journal.db.execute(activation).fetchone()
        current = deepcopy(fx.config)
        current.update(service_release=True, debug=True)
        current["publisher"]["ruleset_witnesses"] = []
        for field in ("binding", "hold_labels", "publisher"):
            bad = deepcopy(current)
            bad[field] = {"repository": "another/repository"} if field == "publisher" else None
            with self.assertRaises(Hold):
                self.journal.reconfigure(fx.config, bad)
        with contextlib.redirect_stdout(self.log):
            self.journal.reconfigure(fx.config, current)
        self.close_journal()
        with self.assertRaises(Hold):
            Journal(self.root, fx.config)
        fx.config = current
        self.boot()
        self.assertEqual(self.journal.db.execute(activation).fetchone(), before)
        self.assertEqual(self.operation(issue), original)
        self.assertEqual(self.finish(issue)["op"], original["op"])
        self.assertEqual(fx.mutations["push"], 1)
        self.assertIn('"outcome": "checking"', self.log.getvalue())

    def test_second_service_cannot_open_same_journal_and_binding_cannot_be_replaced(self):
        self.boot(bootstrap=True)
        with self.assertRaises(BlockingIOError):
            Journal(self.root, self.fixture.config)
        self.close_journal()
        wrong = deepcopy(self.fixture.config)
        wrong["binding"]["workspace_id"] = uid()
        with self.assertRaises(Hold):
            Journal(self.root, wrong)
        self.boot()


if __name__ == "__main__":
    unittest.main()
