"""One native scan, immutable issue ownership and repository-specific execution."""

import contextlib
from copy import deepcopy
from datetime import timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from test_engine import Crash, DeliveryFixtures, git_id, uid
from uif import service
from uif.engine import Engine, Hold, Journal, MonitoredWindow, Route, continues_window, digest
from uif.parallel import DeliveryPool
from uif.publisher import PublicationBlocked


def publisher(number):
    return dict(repository=f"synthetic-owner/project-{number}", repository_id=number,
                base_branch="develop", actor="owner-bot[bot]", checks=[
                    dict(context="GitGuardian Security Checks", app_id=55),
                    dict(context="engineering-qualification", app_id=44, workflow_id=116,
                         workflow_path=".github/workflows/check.yml", workflow_blob_sha=git_id()),
                ])


class Native(DeliveryFixtures):
    offline = False

    def validate_team(self, binding):
        if binding != self.binding or self.wrong_identity:
            raise Hold("shared identity unavailable")

    def _repository(self, *, write):
        if self.offline or not write:
            raise PublicationBlocked("primary publisher unavailable")

    def _rules(self):
        return [30]

    def validate(self, binding):
        if binding not in self.bindings:
            raise Hold("unverified native project")


class Remote(DeliveryFixtures):
    offline = False
    rendezvous = None

    def __init__(self, config):
        super().__init__()
        self.config = config

    def _repository(self, *, write):
        if self.offline or not write:
            raise PublicationBlocked("publisher unavailable")

    def _rules(self):
        return [30]

    def build(self, op, text):
        if self.rendezvous:
            self.rendezvous.wait(timeout=5)
        result = super().build(op, text)
        result.update(contract="source", paths=["docs/guide.md"])
        result["qualification"] = dict(tree=result["target"]["candidate_tree"],
                                       profile=digest([self.config["qualification"],
                                                       self.config["paths"], self.config["check_inputs"]]))
        return result


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(StringIO()))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.tracker = t = Native()
        self.start = t.now
        self.config = t.config
        self.config["publisher"] = publisher(1)
        self.config["routes"] = [
            dict(project_id=uid(), project_name=f"Product {n}", creator_ids=t.binding["creator_ids"],
                 admit_after=(self.start + timedelta(seconds=1)).isoformat(), publisher=publisher(n),
                 qualification=[["python3", "tests/check_source.py"]], paths=["docs/"], check_inputs="c"*64)
            for n in range(2, 8)
        ]
        self.journal = None
        self.addCleanup(self.close)

    def close(self):
        if self.journal:
            self.journal.close()

    def boot(self):
        initial = self.journal is None
        self.close()
        self.journal = Journal(self.root, self.config, bootstrap=initial)
        t = self.tracker
        configs = service.additional_routes(self.config)
        t.bindings = [t.binding, *(row["binding"] for row in configs)]
        if initial:
            self.journal.activate(t.snapshot())
            self.publishers = [t, *map(Remote, configs)]
            t.now += timedelta(seconds=2)
        routes = [Route(config, p, p.build) for config, p in zip(configs, self.publishers[1:], strict=True)]
        self.engine = Engine(self.journal, self.config, t, t, t.build, t.destination, routes=routes)

    def add(self, index, **fields):
        t = self.tracker
        issue = t.add_issue(number=len(t.issues) + 1)
        t.issues[issue].update(project_id=t.bindings[index]["project_id"], **fields)
        return issue

    def op(self, issue):
        row = self.journal.db.execute("select body from operations where id=?", (issue,)).fetchone()
        return json.loads(row[0]) if row else None

    def tick(self, n=1):
        for _ in range(n):
            self.tracker.now += timedelta(seconds=1)
            self.engine.tick()

    def test_all_seven_share_a_journal_without_sharing_a_publication_target(self):
        self.boot()
        issues = [self.add(i) for i in range(7)]
        self.tick()
        self.boot()
        self.tick(3)
        self.assertEqual(self.tracker.mutations["done"], 7)
        for i, issue in enumerate(issues):
            with self.subTest(index=i):
                op = self.op(issue)
                self.assertEqual(op["stage"], "done")
                self.assertEqual(op["repository_id"], i + 1)
                self.assertEqual(op["target"]["repository"], publisher(i + 1)["repository"])
                self.assertEqual(op["owner"], self.journal.generation)
                self.assertEqual(self.publishers[i].mutations["merge"], 1)
                self.assertEqual(len(self.tracker.comments[issue]), 1)

    def test_two_projects_build_concurrently_beside_a_blocked_publisher(self):
        self.boot()
        self.publishers[1].offline = True
        self.publishers[2].rendezvous = self.publishers[3].rendezvous = Barrier(2)
        issues = [self.add(i) for i in (1, 2, 3)]
        pool = DeliveryPool(self.engine)
        self.addCleanup(pool.close)
        for _ in range(4):
            pool.tick()
            for job in tuple(pool.pending.values()):
                job.result(timeout=8)
        self.assertEqual([self.op(i)["stage"] for i in issues], ["new", "done", "done"])
        self.assertEqual(self.op(issues[0])["effects"], {})
        self.assertEqual(len(pool.lanes), 0)

    def test_primary_scope_outage_is_local_and_shared_identity_loss_stops_scans(self):
        self.boot()
        self.tracker.offline = True
        first, second = self.add(0), self.add(1)
        self.tick(3)
        self.assertEqual(self.op(first)["effects"], {})
        self.assertEqual(self.op(second)["stage"], "done")
        self.tracker.wrong_identity = True
        subsequent = self.add(2)
        with self.assertRaises(Hold):
            self.tick()
        self.assertIsNone(self.op(subsequent))

    def test_routed_out_of_scope_source_is_held_before_a_status_or_provider_action(self):
        self.boot()
        originals = [self.add(1, title="Correct the behavior in " + path)
                     for path in ("src/main.go", "tests/check_source.py", "docs/AGENTS.md.lean")]
        self.tick(3)
        self.assertTrue(all(self.op(i)["effects"] == {} for i in originals))
        self.assertFalse(self.tracker.mutations)
        self.assertFalse(self.publishers[1].builds)

    def test_additional_project_obeys_native_server_boundary_and_excludes_unknown_project(self):
        self.boot()
        fields = self.config["routes"][0]
        early = self.add(1, created_at=fields["admit_after"])
        unknown = self.add(2)
        self.tracker.issues[unknown]["project_id"] = uid()
        self.tick()
        for issue in (early, unknown):
            self.assertEqual(self.op(issue)["stage"], "excluded")
        self.assertFalse(self.tracker.mutations)

    def test_duplicate_project_requires_unique_positive_repository_selection(self):
        second = self.config["routes"][0]
        second.update(project_id=self.tracker.binding["project_id"],
                      project_name=self.tracker.binding["project_name"])
        self.boot()
        ambiguous = self.add(0)
        project_only = self.add(0, description="Project: foundation")
        specific = self.add(0, description="Repository: synthetic-owner/project-2")
        primary = self.add(0, description="Repository: synthetic-owner/project-1")
        self.tick(3)
        self.assertEqual([self.op(i)["stage"] for i in (ambiguous, project_only, specific, primary)],
                         ["new", "new", "done", "done"])
        self.assertEqual(self.op(specific)["repository_id"], 2)
        self.assertEqual(self.op(primary)["repository_id"], 1)

    def test_projectless_requires_one_declaration_and_project_conflicts_have_no_effect(self):
        self.boot()
        projectless = self.add(0, description="Project: Product 2")
        self.tracker.issues[projectless]["project_id"] = None
        conflicting = self.add(1, description="Repository: synthetic-owner/project-3")
        absent = self.add(1)
        self.tracker.issues[absent]["project_id"] = None
        self.tick(3)
        self.assertEqual(self.op(projectless)["stage"], "done")
        self.assertEqual(self.tracker.issues[projectless]["project_id"], self.tracker.bindings[1]["project_id"])
        self.assertEqual(self.tracker.mutations["associate"], 1)
        for i in (conflicting, absent):
            self.assertEqual(self.op(i)["effects"], {})
            self.assertEqual(self.op(i)["stage"], "new")

    def test_project_movement_and_conflicting_routing_read_hold_before_state_update(self):
        self.boot()
        moved = self.add(1)
        unbound = self.add(0, description="Project: Product 3")
        self.tracker.issues[unbound]["project_id"] = None
        self.engine.scan(None)
        self.tracker.issues[moved]["project_id"] = self.tracker.bindings[2]["project_id"]
        read = self.tracker.get_issue

        def changed(binding, issue):
            observed = read(binding, issue)
            if issue == unbound:
                self.tracker.issues[issue]["title"] += " revised"
            return observed

        with patch.object(self.tracker, "get_issue", side_effect=changed):
            self.engine.progress(self.journal.active())
        self.assertFalse(self.tracker.mutations)
        self.assertEqual([self.op(i)["error"] for i in (moved, unbound)], ["Hold", "Hold"])

    def test_a_submitted_original_is_reconciled_only_at_its_pinned_publisher(self):
        self.boot()
        issue = self.add(1)
        publisher = self.publishers[1]
        publisher.crash = ("pr", "after")
        with self.assertRaises(Crash):
            self.tick(3)
        original = self.op(issue)
        self.assertEqual(original["stage"], "pr")
        self.assertIn("submission_boundary", original["effects"]["pr"])
        self.boot()
        self.tick(3)
        self.assertEqual(self.op(issue)["op"], original["op"])
        self.assertEqual(self.op(issue)["stage"], "done")
        self.assertEqual(publisher.mutations["pr"], 1)
        self.assertEqual(self.tracker.mutations["pr"], 0)

    def test_resumed_candidate_must_bind_exact_profile_tree_and_repository_before_publication(self):
        self.boot()
        issues = [self.add(1) for _ in range(4)]
        self.tick()
        for i, issue in enumerate(issues):
            op = self.op(issue)
            self.assertEqual(op["stage"], "review")
            if i == 0:
                op["qualification"]["tree"] = git_id()
            elif i == 1:
                op["qualification"]["profile"] = "different"
            elif i == 2:
                op["target"]["repository"] = publisher(1)["repository"]
            else:
                op["contract"] = "service"
            self.journal.save(op)
        self.boot()
        self.tick()
        self.assertEqual(self.publishers[1].mutations["push"], 0)
        self.assertTrue(all(self.op(i)["error"] == "Hold" for i in issues))

    def test_monitored_window_is_bound_to_issue_and_exact_repository(self):
        self.boot()
        right, wrong, unlisted = (self.add(i) for i in (1, 2, 3))
        window = MonitoredWindow(self.start, self.start + timedelta(hours=1), frozenset([right, wrong]),
                                 repositories=frozenset([(right, 2), (wrong, 2)]))
        self.engine.window = window
        self.tick(3)
        self.assertEqual(self.op(right)["stage"], "done")
        self.assertEqual(self.op(wrong)["effects"], {})
        self.assertIsNone(self.op(unlisted))
        changed = window._replace(repositories=frozenset([(right, 2), (wrong, 3)]))
        self.assertFalse(continues_window(window, changed))
        self.engine.window = changed
        self.assertFalse(self.engine.permits(self.op(wrong)))

    def test_pre_window_enrolled_project_cannot_be_ignored_as_a_sibling(self):
        self.boot()
        self.add(1)
        self.tracker.now += timedelta(seconds=5)
        start = self.tracker.now
        issue = self.add(0)
        self.engine.window = MonitoredWindow(start, start + timedelta(hours=1), frozenset([issue]),
                                             repositories=frozenset([(issue, 1)]))
        with self.assertRaises(Hold):
            self.tick()
        self.assertEqual(self.journal.active(), [])

    def test_route_configuration_conflicts_malformed_scope_and_ambiguity_fail_closed(self):
        for field, value in (("project_id", uid()), ("project_name", "Product 3"),
                             ("creator_ids", [uid()]), ("creator_ids", []),
                             ("admit_after", "2026-01-01"), ("paths", []),
                             ("qualification", []), ("check_inputs", ""), ("service_release", True)):
            config = deepcopy(self.config)
            if field == "project_id":
                value = self.tracker.binding["project_id"]
            config["routes"][0][field] = value
            with self.subTest(field=field), self.assertRaises((ValueError, Hold)):
                service.additional_routes(config)
        for field, value in (("repository_id", 1), ("repository", "synthetic-owner/Project-1"),
                             ("actor", "other"), ("repository", "another/project"),
                             ("base_branch", "main"), ("checks", [])):
            config = deepcopy(self.config)
            config["routes"][0]["publisher"][field] = value
            with self.subTest(field=field), self.assertRaises((Hold, PublicationBlocked)):
                service.additional_routes(config)
