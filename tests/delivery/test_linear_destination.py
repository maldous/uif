"""Exercise the complete transport with simulated Linear responses only."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

MODULE = Path(__file__).resolve().parents[2] / "tools/delivery/local/linear_destination.py"
api = runpy.run_path(str(MODULE))
SCOPE = ("UIF-1", "issue-id", "team-id", "project-id", "witness")
PREVIOUS = {"state": "In Review", "updatedAt": "2026-12-20T01:00:00Z", "assigneeId": None}


def page(*nodes, more=False):
    return {"nodes": list(nodes), "pageInfo": {"hasNextPage": more}}


DONE = {"name": "Done", "type": "completed", "id": "done-id"}


def issue(**changes):
    return {"id": "issue-id", "identifier": "UIF-1", "updatedAt": PREVIOUS["updatedAt"],
            "assignee": None, "archivedAt": None, "trashed": False,
            "state": {"name": "In Review", "id": "review-id"},
            "team": {"id": "team-id", "states": page(DONE)}, "project": {"id": "project-id"},
            "labels": page({"name": "witness"}), "inverseRelations": page({"type": "related"}),
            **changes}


def reply(**data):
    response = Mock(status=200)
    response.read.return_value = json.dumps({"data": data}).encode()
    return response


def accepted():
    return reply(issueUpdate={"success": True, "issue": {"id": "issue-id", "state": DONE}})


class DestinationTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"LINEAR_UIF_KEY": "mock-key"}, clear=True))
        self.tls = self.enterContext(patch.dict(api["read"].__globals__, HTTPSConnection=Mock()))
        self.connection = self.tls["HTTPSConnection"].return_value

    def test_read_returns_only_summary(self):
        self.connection.getresponse.return_value = reply(issue=issue(assignee={"id": "owner"}))
        self.assertEqual(api["read"](*SCOPE), dict(PREVIOUS, assigneeId="owner"))
        self.tls["HTTPSConnection"].assert_called_once_with("api.linear.app", timeout=15)
        self.assertEqual(self.connection.request.call_args.args[3]["Authorization"], "mock-key")

    def test_trashed_must_be_explicit_null_or_false(self):
        self.connection.getresponse.return_value = reply(issue=issue(trashed=None))
        self.assertEqual(api["read"](*SCOPE), PREVIOUS)
        missing = issue()
        del missing["trashed"]
        for value in (missing, issue(trashed=True), issue(trashed=0)):
            self.connection.getresponse.return_value = reply(issue=value)
            with self.assertRaises(RuntimeError):
                api["read"](*SCOPE)

    def test_exact_read_update_read(self):
        after = issue(state=DONE, updatedAt="2026-12-20T01:01:00Z")
        self.connection.getresponse.side_effect = [reply(issue=issue()), accepted(), reply(issue=after)]
        self.assertEqual(api["settle"](*SCOPE, PREVIOUS),
                         dict(PREVIOUS, state="Done", updatedAt=after["updatedAt"]))
        bodies = [json.loads(call.args[2]) for call in self.connection.request.call_args_list]
        self.assertEqual([body["variables"] for body in bodies],
                         [{"id": "issue-id"}, {"id": "issue-id", "state": "done-id"}, {"id": "issue-id"}])
        self.assertEqual(["mutation" in body["query"] for body in bodies], [False, True, False])

    def test_scope_or_ownership_failure_never_writes(self):
        for change in (
            {"identifier": "UIF-2"}, {"id": "other"}, {"team": {"id": "other"}},
            {"project": {"id": "other"}}, {"project": None}, {"archivedAt": "then"},
            {"trashed": True}, {"labels": page()}, {"labels": page({"name": "witness"}, more=True)},
            {"inverseRelations": page({"type": "blocks"})}, {"inverseRelations": page(more=True)},
            {"assignee": {"id": "owner"}}, {"updatedAt": "changed"}, {"state": DONE},
            {"team": {"id": "team-id", "states": page(DONE, DONE)}},
            {"team": {"id": "team-id", "states": page(dict(DONE, type="started"))}},
        ):
            with self.subTest(change=change):
                self.connection.reset_mock()
                self.connection.getresponse.return_value = reply(issue=issue(**change))
                with self.assertRaises(RuntimeError):
                    api["settle"](*SCOPE, PREVIOUS)
                self.connection.request.assert_called_once()

    def test_matching_assigned_or_done_snapshot_still_refused(self):
        for change in ({"assignee": {"id": "owner"}}, {"state": DONE}):
            self.connection.reset_mock()
            self.connection.getresponse.return_value = reply(issue=issue(**change))
            previous = api["read"](*SCOPE)
            with self.assertRaises(RuntimeError):
                api["settle"](*SCOPE, previous)
            self.assertEqual(self.connection.request.call_count, 2)

    def test_no_binding_no_request(self):
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(RuntimeError):
            api["read"](*SCOPE)
        self.tls["HTTPSConnection"].assert_not_called()

    def test_refuse_redirect_partial_errors_and_malformed_payloads(self):
        partial = Mock(status=200)
        partial.read.return_value = json.dumps({"errors": ["private"], "data": {"issue": issue()}})
        for response in (Mock(status=307), partial, reply(issue=None), TimeoutError("mock-key")):
            self.connection.reset_mock()
            self.connection.getresponse.side_effect = [response]
            with self.assertRaises(RuntimeError) as caught:
                api["read"](*SCOPE)
            self.assertNotIn("mock-key", str(caught.exception))
            self.assertNotIn("private", str(caught.exception))
            self.connection.request.assert_called_once()

    def test_uncertain_write_or_changed_readback_never_retries(self):
        for responses in ([TimeoutError("mock-key")], [reply(issueUpdate={"success": False})],
                          [accepted(), TimeoutError()], [accepted(), reply(issue=issue())],
                          [accepted(), reply(issue=issue(state=DONE, updatedAt="new", labels=page()))],
                          [accepted(), reply(issue=issue(state=dict(DONE, id="other"), updatedAt="new"))]):
            self.connection.reset_mock()
            self.connection.getresponse.side_effect = [reply(issue=issue()), *responses]
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                api["settle"](*SCOPE, PREVIOUS)
            self.assertEqual(self.connection.request.call_count, 1 + len(responses))
