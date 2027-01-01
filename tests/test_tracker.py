"""Offline GraphQL contract tests. All workspace and issue identities are synthetic."""

import io
import json
import re
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import format_datetime
from threading import Event
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlunsplit
from uuid import uuid4

from uif.tracker import LinearClient, LinearConflict, LinearError, LinearRateLimited, LinearUncertain


def uid():
    return str(uuid4())


def instant(value):
    return value.isoformat().replace("+00:00", "Z")


class Response(io.BytesIO):
    def __init__(self, result, now):
        super().__init__(json.dumps(result).encode())
        self.headers = Message()
        self.headers["Date"] = format_datetime(now, usegmt=True)


class LinearFixture:
    def __init__(self):
        self.workspace = uid()
        self.key = f"workspace-{uuid4().hex}"
        self.team = uid()
        self.team_key = "T" + uuid4().hex[:8].upper()
        self.project = uid()
        self.project_name = f"Project {uid()}"
        self.viewer = uid()
        self.creator = uid()
        self.now = datetime.now(UTC).replace(microsecond=0)
        self.states = {
            role: {"id": uid(), "name": f"Status {uid()}", "archivedAt": None,
                   "type": kind, "team": {"id": self.team}}
            for role, kind in {
                "triage": "triage", "backlog": "backlog", "todo": "unstarted",
                "started": "started", "review": "started", "done": "completed",
                "canceled": "canceled", "duplicate": "duplicate",
            }.items()
        }
        self.issues = {}
        self.calls = []
        self.teams = [{"id": self.team, "key": self.team_key, "archivedAt": None,
                       "organization": {"id": self.workspace}}]
        self.team_has_next_page = False
        self.fail_next = None
        self.lose_response = False

    def issue(self, *, created=None, project=None, team=None, role="todo", number=1):
        issue_id = uid()
        identifier = f"{self.team_key}-{number}"
        record = {
            "id": issue_id, "identifier": identifier, "title": "Fixture issue",
            "description": "Fixture scope",
            "url": urlunsplit(("https", "linear.app", f"/{self.key}/issue/{identifier}", "", "")),
            "createdAt": instant(created or self.now),
            "updatedAt": instant(self.now),
            "completedAt": instant(self.now) if role == "done" else None,
            "archivedAt": None, "assignee": None, "delegate": None,
            "creator": self.user(self.creator), "parent": None,
            "state": self.states[role],
            "project": {"id": project} if project else None,
            "team": {"id": team or self.team},
            "labels": [], "inverseRelations": [], "comments": [], "history": [],
            "botActor": None, "externalUserCreator": None, "integrationSourceType": None,
            "sourceComment": None, "recurringIssueTemplate": None,
        }
        self.issues[issue_id] = record
        return record

    def user(self, user_id):
        return {"id": user_id, "active": True, "app": False, "organization": {"id": self.workspace}}

    @staticmethod
    def connection(nodes, variables):
        after = variables.get("after")
        index = int(after) if after is not None else 0
        return {"nodes": nodes[index:index + 1],
                "pageInfo": {"hasNextPage": index + 1 < len(nodes), "endCursor": str(index + 1)}}

    def open(self, request, timeout):
        assert request.full_url == "https://api.linear.app/graphql"
        assert request.method == "POST"
        payload = json.loads(request.data)
        query, variables = payload["query"], payload["variables"]
        operation = re.match(r"(?:query|mutation) (\w+)", query)[1]
        self.calls.append((operation, variables))
        if self.fail_next is not None:
            failure, self.fail_next = self.fail_next, None
            if isinstance(failure, Exception):
                raise failure
            return Response(failure, self.now)
        result = self.handle(operation, query, variables)
        return Response(deepcopy({"data": result}), self.now)

    def handle(self, operation, query, variables):
        identity = {
            "organization": {"id": self.workspace, "urlKey": self.key, "archivedAt": None},
            "viewer": self.user(self.viewer),
        }
        if operation in {"EnrollTeams", "CreatedIssues", "IssueByUuid"}:
            assert re.search(r"\bteams\(first: 2\)", query)
            identity["teams"] = {
                "nodes": self.teams[:2],
                "pageInfo": {"hasNextPage": self.team_has_next_page or len(self.teams) > 2},
            }
        if operation in {"Identity", "ServerTime", "EnrollTeams"}:
            return identity
        if operation == "EnrollTeamResources":
            assert variables["id"] == self.team
            if "projects(first:" in query:
                projects = [{"id": self.project, "name": self.project_name, "archivedAt": None}]
                return {**identity, "team": {"id": self.team,
                                             "projects": self.connection(projects, variables)}}
            assert "states(first:" in query
            return {**identity, "team": {"id": self.team,
                                         "states": self.connection(list(self.states.values()), variables)}}
        if operation == "EnrollCreator":
            user_id = variables["id"]
            assert user_id in {self.creator, self.viewer}
            return {**identity, "user": self.user(user_id)}
        if operation == "CreatedIssues":
            assert "includeArchived: true" in query
            assert "orderBy: createdAt" in query
            where = variables["where"]
            assert where["team"] == {"id": {"eq": self.team}}
            limits = where["createdAt"]
            if "gt" in limits:
                assert re.search(r"\bpriority\b", query)
            rows = [
                record for record in self.issues.values()
                if record["createdAt"] <= limits["lte"]
                and ("gt" not in limits or record["createdAt"] > limits["gt"])
                and ("team" not in where or record["team"]["id"] == where["team"]["id"]["eq"])
            ]
            return {**identity, "issues": self.connection(rows, variables)}
        if operation == "IssueByUuid":
            issue = deepcopy(self.issues[variables["id"]])
            for field in ("labels", "inverseRelations", "comments", "history"):
                if f"{field}(first:" in query:
                    issue[field] = self.connection(issue[field], variables)
            return {**identity, "issue": issue}
        if operation == "UpdateIssue":
            issue = self.issues[variables["id"]]
            values = variables["input"]
            if "stateId" in values:
                old = issue["state"]["id"]
                issue["state"] = next(state for state in self.states.values()
                                      if state["id"] == values["stateId"])
                if issue["state"]["type"] == "completed":
                    issue["completedAt"] = instant(self.now)
                    issue["history"].append(dict(
                        id=uid(), issue={"id": issue["id"]}, actor={"id": self.viewer}, botActor=None,
                        autoClosed=None, fromStateId=old, toStateId=values["stateId"],
                    ))
            if "projectId" in values:
                issue["project"] = {"id": values["projectId"]}
            if self.lose_response:
                raise URLError("private transport detail")
            return {"issueUpdate": {"success": True, "issue": issue}}
        if operation == "AddEvidence":
            assert "botActor { __typename }" in query and "onBehalfOf { id }" in query
            values = variables["input"]
            issue = self.issues[values["issueId"]]
            comment = {"id": values.get("id") or uid(), "issueId": issue["id"],
                       "body": values["body"], "user": self.user(self.viewer), "archivedAt": None,
                       "botActor": None, "onBehalfOf": None}
            issue["comments"].append(comment)
            if self.lose_response:
                raise URLError("private transport detail")
            return {"commentCreate": {"success": True, "comment": comment}}
        raise AssertionError(operation)

    def client(self):
        return LinearClient("fixture-does-not-use-network", opener=self)

    def enroll(self, client):
        return client.enroll(
            self.key, self.team_key, self.project_name, viewer_id=self.viewer,
            state_names={role: state["name"] for role, state in self.states.items()},
            creator_ids=[self.creator],
        )


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.api = LinearFixture()
        self.client = self.api.client()
        self.binding = self.api.enroll(self.client)

    def test_independent_bindings_and_wrong_viewer_or_project(self):
        other = LinearFixture()
        alternate = other.client()
        self.assertEqual(other.enroll(alternate)["project_id"], other.project)
        self.assertEqual(self.client.validate(self.binding), self.binding)
        with self.assertRaises(LinearConflict):
            alternate.validate(self.binding)
        self.api.viewer = uid()
        with self.assertRaises(LinearConflict):
            self.client.server_time(self.binding)
        self.api.viewer = self.binding["viewer_id"]
        self.api.project = uid()
        with self.assertRaises(LinearConflict):
            self.client.validate(self.binding)

    def test_rejects_workflow_drift_even_when_names_and_ids_match(self):
        self.api.states["done"]["type"] = "started"
        with self.assertRaises(LinearConflict):
            self.client.validate(self.binding)

    def test_cutover_and_created_at_paging_ignore_late_edits_and_display_key_collision(self):
        api = self.api
        old = api.issue(created=api.now - timedelta(days=1))
        archived = api.issue(created=api.now - timedelta(hours=1))
        archived["archivedAt"] = instant(api.now)
        api.issue(created=api.now - timedelta(hours=2), team=uid())
        issue_during_cutover = api.issue()
        with patch("uif.tracker.sleep", side_effect=lambda seconds: self.advance(seconds)):
            snap = self.client.snapshot(self.binding)
        self.assertEqual(snap, {"server_time": instant(api.now), "cursor": instant(api.now),
                                "existing_ids": sorted([old["id"], archived["id"],
                                                        issue_during_cutover["id"]])})
        old["updatedAt"] = instant(api.now + timedelta(seconds=1))
        self.advance(1)
        first = api.issue()
        second = api.issue(number=2)
        api.issue(team=uid())
        self.assertEqual(first["identifier"], old["identifier"])
        through = self.client.server_time(self.binding)
        observed = self.client.list_created(self.binding, snap["cursor"], through)
        self.assertCountEqual(observed, [
            {"id": row["id"], "team_id": api.team, "created_at": row["createdAt"],
             "project_id": None}
            for row in (first, second)
        ])
        self.assertFalse(any(name == "IssueByUuid" for name, _ in api.calls))
        self.assertEqual(self.client.list_created(self.binding, snap["cursor"], through), observed)
        self.assertEqual(self.client.list_created(self.binding, through, through), [])

    def test_native_priority_orders_one_creation_batch_across_pages(self):
        api = self.api
        after = instant(api.now)
        rows = []
        for i, priority in enumerate((0, 4, 3, 2, 1, 2, None, True, -1, 5, "1")):
            self.advance(1)
            row = api.issue(number=i + 1)
            row["priority"] = priority
            rows.append(row)

        observed = self.client.list_created(self.binding, after, instant(api.now))
        self.assertEqual([x["id"] for x in observed],
                         [rows[i]["id"] for i in (4, 3, 5, 2, 1, 0, 6, 7, 8, 9, 10)])
        self.assertTrue(all(set(x) == {"id", "team_id", "created_at", "project_id"} for x in observed))

    def test_priority_is_not_persisted_and_rescan_cannot_reorder_originals(self):
        import tempfile
        from uif.engine import Journal

        api = self.api
        with tempfile.TemporaryDirectory() as directory:
            journal = Journal(directory, {"binding": self.binding}, bootstrap=True)
            try:
                cutoff = instant(api.now)
                journal.activate(dict(server_time=cutoff, cursor=cutoff, existing_ids=[]))
                self.advance(1)
                low = api.issue()
                low["priority"] = 4
                self.advance(1)
                high = api.issue(number=2)
                high["priority"] = 2
                journal.scan(self.client, self.binding)
                originals = journal.active()
                self.assertEqual([x["id"] for x in originals], [high["id"], low["id"]])
                self.assertTrue(all("priority" not in op for op in originals))
                low["priority"] = 1
                high["priority"] = 4
                self.advance(1)
                urgent = api.issue(number=3)
                urgent["priority"] = 1
                journal.scan(self.client, self.binding)
                self.assertEqual(journal.active()[:2], originals)
                self.assertEqual(journal.active()[2]["id"], urgent["id"])
            finally:
                journal.close()

    def advance(self, seconds):
        self.api.now += timedelta(seconds=seconds)

    def test_enrollment_rejects_another_visible_team_or_unfinished_roster_in_one_round_trip(self):
        api = self.api
        original = api.teams[0]
        extra = {**original, "id": uid(), "key": f"T{uid()[:8].upper()}"}
        for teams, next_page in (
            ([original, extra], False), ([original], True), ([original], "false"),
            ([], False), ([extra], False), ([original, original], False),
        ):
            with self.subTest(count=len(teams), next_page=next_page):
                api.teams = teams
                api.team_has_next_page = next_page
                api.calls.clear()
                with self.assertRaises(LinearConflict):
                    api.enroll(self.client)
                self.assertEqual(api.calls, [("EnrollTeams", {})])

    def test_validate_rejects_replacement_under_same_team_key_before_reading_resources(self):
        api = self.api
        api.teams[0]["id"] = uid()
        api.calls.clear()
        with self.assertRaises(LinearConflict):
            self.client.validate(self.binding)
        self.assertEqual(api.calls, [("EnrollTeams", {})])

    def test_team_check_is_independent_of_a_single_unavailable_project(self):
        self.api.project = uid()
        self.client.validate_team(self.binding)
        with self.assertRaises(LinearConflict):
            self.client.validate(self.binding)
        self.api.team_has_next_page = True
        with self.assertRaises(LinearConflict):
            self.client.validate_team(self.binding)

    def test_roster_drift_blocks_intake_and_existing_issue_reads(self):
        api = self.api
        row = api.issue()
        api.teams.append({**api.teams[0], "id": uid(), "key": f"T{uid()[:8].upper()}"})
        with self.assertRaises(LinearConflict):
            self.client.list_created(self.binding, instant(api.now - timedelta(seconds=1)), instant(api.now))
        with self.assertRaises(LinearConflict):
            self.client.get_issue(self.binding, row["id"])

    def test_roster_drift_during_last_issue_read_blocks_mutation(self):
        api = self.api
        row = api.issue()
        expected = self.client.get_issue(self.binding, row["id"])
        original_handle = api.handle

        def expand_roster(operation, query, variables):
            if operation == "IssueByUuid" and "inverseRelations(first:" in query:
                api.teams.append({**api.teams[0], "id": uid(), "key": f"T{uid()[:8].upper()}"})
            return original_handle(operation, query, variables)

        with patch.object(api, "handle", side_effect=expand_roster):
            self.assert_write_blocked(row, expected)
        self.assertFalse(any(name == "UpdateIssue" for name, _ in api.calls))

    def test_fresh_snapshot_has_no_issues(self):
        with patch("uif.tracker.sleep", side_effect=self.advance):
            snap = self.client.snapshot(self.binding)
        self.assertEqual(snap["existing_ids"], [])

    def test_paginated_history_rejects_import_reopening_move_and_unverified_identity(self):
        api = self.api
        row = api.issue(project=api.project)
        entry = dict(id=uid(), issue={"id": row["id"]}, issueImport=None, archived=None,
                     fromTeamId=None, toTeamId=None, fromProjectId=None, toProjectId=None,
                     fromStateId=None, toStateId=None)
        assigned = entry | dict(id=uid(), toProjectId=api.project,
                                fromStateId=api.states["triage"]["id"],
                                toStateId=api.states["todo"]["id"])
        row["history"] = [assigned]
        expected = self.client.get_issue(self.binding, row["id"])
        self.assertTrue(expected["native_creation"])
        for change in (
            dict(issueImport={"id": uid()}), dict(archived=False), dict(archived=True),
            dict(fromStateId=api.states["done"]["id"]), dict(toStateId=api.states["started"]["id"]),
            dict(fromProjectId=uid()), dict(toProjectId=uid()), dict(fromTeamId=uid()),
        ):
            with self.subTest(change=change):
                row["history"] = [assigned, entry | change]
                view = self.client.get_issue(self.binding, row["id"])
                self.assertFalse(view["native_creation"])
                with self.assertRaises(LinearConflict):
                    self.client.set_state(self.binding, row["id"], "started", expected=expected)
        with self.assertRaises(LinearConflict):
            row["history"] = [assigned, entry | {"issue": {"id": uid()}}]
            self.client.get_issue(self.binding, row["id"])
        row["history"] = [assigned, {k: v for k, v in entry.items() if k != "issueImport"}]
        with self.assertRaises(LinearError):
            self.client.get_issue(self.binding, row["id"])
        self.assertFalse(any(name == "UpdateIssue" for name, _ in api.calls))

    def test_honors_immediate_ownership_and_scope_drift(self):
        row = self.api.issue()
        view = self.client.get_issue(self.binding, row["id"])
        row["assignee"] = {"id": uid()}
        self.assert_write_blocked(row, view)
        view = self.client.get_issue(self.binding, row["id"])
        self.assert_write_blocked(row, view)
        row["assignee"] = None
        row["delegate"] = {"id": uid()}
        self.assert_write_blocked(row, self.client.get_issue(self.binding, row["id"]))
        row["delegate"] = None
        row["integrationSourceType"] = "github"
        view = self.client.get_issue(self.binding, row["id"])
        self.assertFalse(view["native_creation"])
        self.assert_write_blocked(row, view)
        self.assertFalse(any(name == "UpdateIssue" for name, _ in self.api.calls))

    def assert_write_blocked(self, row, expected):
        with self.assertRaises(LinearConflict):
            self.client.set_project(self.binding, row["id"], expected=expected)

    def test_precise_project_association_and_progression_with_paginated_blockers(self):
        api = self.api
        wrong = api.issue(project=uid())
        self.assert_write_blocked(wrong, self.client.get_issue(self.binding, wrong["id"]))
        row = api.issue()
        blocked_by = api.issue()
        done = api.issue(role="done")
        row["inverseRelations"] = [
            {"id": uid(), "type": kind, "issue": source, "relatedIssue": {"id": row["id"]}}
            for kind, source in (("related", api.issue()), ("blocks", done), ("blocks", blocked_by))
        ]
        row["labels"] = [{"id": uid(), "name": "fixture one"}, {"id": uid(), "name": "fixture two"}]
        view = self.client.get_issue(self.binding, row["id"])
        self.assertEqual(view["labels"], ["fixture one", "fixture two"])
        self.assertEqual(view["blocked_by"], [blocked_by["id"]])
        self.assertEqual(self.client.set_project(self.binding, row["id"], expected=view),
                         {"id": row["id"], "team_id": api.team, "project_id": api.project})
        view = self.client.get_issue(self.binding, row["id"])
        self.assertEqual(view["project_id"], api.project)
        with self.assertRaises(LinearConflict):
            self.client.set_state(self.binding, row["id"], "started", expected=view)
        blocked_by["state"] = api.states["done"]
        for role in ("started", "review", "done"):
            view = self.client.get_issue(self.binding, row["id"])
            self.assertEqual(view["blocked_by"], [])
            reply = self.client.set_state(self.binding, row["id"], role, expected=view)
            expected = {"id": row["id"], "team_id": api.team, "state_id": api.states[role]["id"]}
            if role == "done":
                expected["completed_at"] = instant(api.now)
            self.assertEqual(reply, expected)
        updates = [params["input"] for name, params in api.calls if name == "UpdateIssue"]
        self.assertEqual(updates, [{"projectId": api.project}] + [
            {"stateId": api.states[role]["id"]} for role in ("started", "review", "done")
        ])
        self.assertIsNone(row["assignee"])
        self.assertEqual(self.client.get_issue(self.binding, row["id"])["completion_event"],
                         row["history"][-1]["id"])

    def test_completion_needs_one_native_review_transition_by_the_enrolled_actor(self):
        api = self.api
        row = api.issue(project=api.project, role="done")
        entry = dict(id=uid(), issue={"id": row["id"]}, actor={"id": api.viewer}, botActor=None,
                     autoClosed=False, fromStateId=api.states["review"]["id"],
                     toStateId=api.states["done"]["id"])

        def observed(*history):
            row["history"] = list(history)
            return self.client.get_issue(self.binding, row["id"])["completion_event"]

        self.assertEqual(observed(entry, entry), entry["id"])
        self.assertIsNone(observed())
        self.assertIsNone(observed(entry, dict(entry, id=uid())))
        for change in (dict(actor={"id": uid()}), dict(actor=None), dict(botActor={"__typename": "ActorBot"}),
                       dict(autoClosed=True), dict(fromStateId=api.states["started"]["id"])):
            with self.subTest(change=change):
                self.assertIsNone(observed(entry | change))
        self.assertIsNone(observed(entry, dict(entry, id=uid(), fromStateId=entry["toStateId"],
                                                toStateId=entry["fromStateId"])))
        with self.assertRaises(LinearConflict):
            observed(entry, dict(entry, issue={"id": uid()}))

    def test_rejects_display_keys_and_same_uuid_in_other_team(self):
        row = self.api.issue(team=uid())
        with self.assertRaises(LinearConflict):
            self.client.get_issue(self.binding, row["id"])
        with self.assertRaises(LinearError):
            self.client.get_issue(self.binding, row["identifier"])

    def test_uncertain_comment_readback_matches_exact_author_body_and_issue(self):
        api = self.api
        row = api.issue(project=api.project, role="review")
        issue_id = row["id"]
        expected = self.client.get_issue(self.binding, issue_id)
        evidence = f"Verified deployment. Operation {uid()}"
        row["comments"].append({"issueId": issue_id, "id": uid(), "body": evidence,
                                "user": api.user(api.creator), "archivedAt": None})
        row["comments"].append({"issueId": issue_id, "id": uid(), "body": evidence + " extra",
                                "user": api.user(api.viewer), "archivedAt": None})
        self.assertIsNone(self.client.find_comment(self.binding, issue_id, evidence))
        api.lose_response = True
        comment_id = uid()
        with self.assertRaisesRegex(LinearUncertain, "^Linear transport failed$"):
            self.client.add_comment(self.binding, issue_id, evidence,
                                    expected=expected, comment_id=comment_id)
        self.assertEqual(self.client.find_comment(self.binding, issue_id, evidence), comment_id)
        self.assertEqual(sum(name == "AddEvidence" for name, _ in api.calls), 1)

    def test_comment_requires_unambiguous_native_writer(self):
        api = self.api
        row = api.issue(project=api.project, role="review")
        issue_id, body = row["id"], "Acceptance receipt"
        identifier = self.client.add_comment(
            self.binding, issue_id, body, expected=self.client.get_issue(self.binding, issue_id),
            comment_id=uid(),
        )
        original = row["comments"][0]
        self.assertEqual(self.client.find_comment(self.binding, issue_id, body), identifier)
        for field in ("botActor", "onBehalfOf"):
            with self.subTest(field=field):
                row["comments"] = [dict(original, **{field: {"id": uid()}})]
                self.assertIsNone(self.client.find_comment(self.binding, issue_id, body))
                row["comments"] = [{k: v for k, v in original.items() if k != field}]
                with self.assertRaises(LinearError):
                    self.client.find_comment(self.binding, issue_id, body)
        self.assertEqual(sum(name == "AddEvidence" for name, _ in api.calls), 1)

    def test_lost_status_response_is_observable_and_never_retried(self):
        api = self.api
        row = api.issue(project=api.project)
        issue_id = row["id"]
        prior = self.client.get_issue(self.binding, issue_id)
        api.lose_response = True
        with self.assertRaises(LinearUncertain):
            self.client.set_state(self.binding, issue_id, "started", expected=prior)
        observed = self.client.get_issue(self.binding, issue_id)
        self.assertEqual(observed["state_id"], api.states["started"]["id"])
        with self.assertRaises(LinearConflict):
            self.client.set_state(self.binding, issue_id, "started", expected=prior)
        self.assertEqual(sum(name == "UpdateIssue" for name, _ in api.calls), 1)

    def test_mutation_transport_guard_runs_after_enrollment_and_issue_validation(self):
        api = self.api
        projectless = api.issue()
        assigned_project = api.issue(project=api.project)
        review = api.issue(project=api.project, role="review")
        for row, mutation, operation in (
            (projectless, lambda **kw: self.client.set_project(self.binding, projectless["id"], **kw),
             "UpdateIssue"),
            (assigned_project, lambda **kw: self.client.set_state(
                self.binding, assigned_project["id"], "started", **kw), "UpdateIssue"),
            (review, lambda **kw: self.client.add_comment(
                self.binding, review["id"], "Accepted delivery evidence", comment_id=uid(), **kw),
             "AddEvidence"),
        ):
            with self.subTest(operation=operation, issue=row["id"]):
                expected = self.client.get_issue(self.binding, row["id"])
                api.calls.clear()

                def assert_guard_order():
                    self.assertEqual(api.calls[0][0], "EnrollTeams")
                    self.assertEqual(api.calls[-1][0], "IssueByUuid")
                    self.assertFalse(any(name in ("UpdateIssue", "AddEvidence") for name, _ in api.calls))

                guard = Mock(side_effect=assert_guard_order)
                mutation(expected=expected, before_transport=guard)
                guard.assert_called_once_with()
                self.assertEqual(api.calls[-1][0], operation)

    def test_preflight_and_shutdown_refuse_to_cross_mutation_guard(self):
        api = self.api
        row = api.issue()
        expected = self.client.get_issue(self.binding, row["id"])
        self.client.stopping = Event()
        self.client.stopping.set()

        def unintended_guard():
            self.fail("Unsent request crossed the submission boundary")

        with self.assertRaises(LinearConflict):
            self.client.set_project(self.binding, row["id"], expected=expected,
                                    before_transport=unintended_guard)
        self.client.stopping.clear()
        with self.assertRaises(LinearConflict):
            self.client.set_project(self.binding, row["id"], expected=expected,
                                    before_transport=self.client.stopping.set)
        self.client.stopping.clear()
        row["assignee"] = {"id": uid()}
        with self.assertRaises(LinearConflict):
            self.client.set_project(self.binding, row["id"], expected=expected,
                                    before_transport=unintended_guard)
        self.assertFalse(any(name == "UpdateIssue" for name, _ in api.calls))

    def test_authentication_throttling_and_partial_fail_closed(self):
        api = self.api
        api.fail_next = HTTPError("https://api.linear.app/graphql", 401, "private", Message(), None)
        with self.assertRaisesRegex(LinearError, "401"):
            self.client.identity()
        api.fail_next = {"data": {"viewer": api.user(api.viewer)}, "errors": [
            {"message": "private", "extensions": {"code": "RATELIMITED"}}
        ]}
        with self.assertRaisesRegex(LinearRateLimited, "^Linear GraphQL rate limit$"):
            self.client.identity()
        api.fail_next = {"data": {}, "errors": [{"message": "private"}]}
        with self.assertRaisesRegex(LinearError, "^Linear GraphQL operation returned errors$"):
            self.client.identity()


if __name__ == "__main__":
    unittest.main()
