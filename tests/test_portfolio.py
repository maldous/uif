import json
from pathlib import Path
from threading import Event
import tempfile
import unittest
from types import SimpleNamespace
from uuid import uuid4

from uif.engine import Journal
from uif.ops_core import Core
from uif.ops_sources import LinearSource
from uif.parallel import DeliveryPool
from uif.portfolio import ScanObserver, reconcile, scan_status
from uif.tracker import LinearConflict, LinearRateLimited


STAMP = "2026-12-29T01:00:00+00:00"


def uid():
    return str(uuid4())


def connection(*items):
    return {"nodes": list(items), "pageInfo": {"hasNextPage": False, "endCursor": None}}


def project(name):
    return {
        "id": uid(), "name": name, "archivedAt": None, "updatedAt": STAMP,
        "status": {"name": "In progress", "type": "started"},
        "health": "atRisk", "healthUpdatedAt": STAMP,
    }


class LinearFixture:
    def __init__(self):
        self.workspace = uid()
        self.viewer = uid()
        self.projects = {}
        self.links = []
        self.wrong_viewer = False
        self.calls = []

    def _request(self, query, args):
        self.calls.append(args)
        data = {
            "organization": {"id": self.workspace, "urlKey": "workspace", "archivedAt": None},
            "viewer": {
                "id": uid() if self.wrong_viewer else self.viewer,
                "active": True, "organization": {"id": self.workspace},
            },
        }
        if "OperationsProjects" in query:
            ids = args.get("filter", {}).get("id", {}).get("in", self.projects)
            data["projects"] = connection(*(self.projects[key] for key in ids if key in self.projects))
        elif "OperationsProjectLinks" in query:
            data["project"] = self.projects[args["id"]] | {"externalLinks": connection(*self.links)}
        elif "OperationsProject" in query:
            data["project"] = self.projects.get(args["id"])
        else:
            raise AssertionError(query)
        return data, {}


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.client = LinearFixture()
        self.grants = {}
        self.source = LinearSource(
            self.client, workspace_id=self.client.workspace, viewer_id=self.client.viewer,
            bindings=lambda: self.grants, workspace_inventory=True,
        )
        self.enrolled = project("UIF")
        self.client.projects[self.enrolled["id"]] = self.enrolled
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.journal = Journal(Path(self.temporary.name), {}, bootstrap=True)
        self.addCleanup(self.journal.close)
        self.journal.activate({"server_time": STAMP, "cursor": STAMP, "existing_ids": []})
        self.core = Core(
            Path(self.temporary.name) / "state.db", "a" * 40,
            {"id": self.enrolled["id"], "name": "UIF", "repository": "example/product", "enrolled": True},
            None, None, SimpleNamespace(call=lambda name, args: getattr(self.source, name)(**args)), None,
        )

    def gather(self):
        reconcile(self.journal, lambda: self.source.list_projects(include_scope=True))
        return scan_status(self.core._read)

    def test_reconciles_visible_native_membership_without_changing_admission(self):
        projects = [project(name) for name in ("ANQR", "OffMenu", "CircularQuay", "CIX", "Cloud", "Enterprise Calculus")]
        self.client.projects.update((entry["id"], entry) for entry in projects)
        self.assertIsNone(self.gather()["changes"])
        listed = self.core.projects()["items"]
        self.assertEqual(len(listed), 7)
        self.assertTrue(listed[0]["enrolled"])
        for sibling in listed[1:]:
            self.assertFalse(sibling["enrolled"])
            self.assertEqual(sibling["delivery_eligibility"], "unenrolled")
            self.assertEqual(sibling["permissions"]["linear_issues"], "ungranted")
        self.assertNotIn("filter", self.client.calls[0])

        self.client.projects[projects[0]["id"]] = projects[0] | {"name": "Renamed"}
        self.client.projects[projects[1]["id"]] = projects[1] | {"archivedAt": STAMP}
        self.client.projects.pop(projects[2]["id"])
        added = project("Future")
        self.client.projects[added["id"]] = added
        self.grants[projects[0]["id"]] = {"enrolled": True, "holds": ["preserve owner"]}
        self.assertEqual(self.gather()["changes"], {
            "added": 1, "renamed": 1, "archived": 1, "restored": 0,
            "no_longer_visible": 1, "issue_read_grant_changed": 1,
        })
        status = self.core.project_status(projects[0]["id"])
        self.assertEqual(status["name"], "Renamed")
        self.assertFalse(status["enrolled"])
        self.assertEqual(status["holds"], ["preserve owner"])
        self.assertEqual(self.core.project_status(projects[1]["id"])["membership"], "archived")
        self.assertNotIn(projects[2]["id"], json.dumps(self.core.projects()))
        with self.assertRaises(LookupError):
            self.core.project_status(projects[2]["id"])
        with self.assertRaises(PermissionError):
            # Remove the only explicit issue grant. Discovery alone cannot send an issue query.
            self.grants.clear()
            self.source.get_issue_status(uid())
        self.assertEqual(self.journal.db.execute("select count(*) from operations").fetchone(), (0,))

    def test_failure_retains_prior_observation_without_disclosing_previous_membership(self):
        observed = self.gather()
        self.client.wrong_viewer = True
        failure = self.gather()
        self.assertEqual(failure["state"], "invalidated")
        self.assertEqual(failure["observed_at"], observed["observed_at"])
        listed = self.core.projects()
        self.assertEqual(listed["state"], "unavailable")
        self.assertEqual(len(listed["items"]), 1)
        self.assertNotIn("roster", listed["intake_inventory"])
        with self.assertRaises(LinearConflict):
            self.source.get_project_status(self.enrolled["id"])

        def throttled():
            raise LinearRateLimited()

        reconcile(self.journal, throttled)
        self.assertEqual(scan_status(self.core._read)["state"], "rate_limited")

    def test_component_configuration_failure_is_project_scoped(self):
        sibling = project("OffMenu")
        self.client.projects[sibling["id"]] = sibling
        self.grants[sibling["id"]] = {
            "enrolled": False, "holds": ["preserve owner"], "discover_links": "yes",
        }
        snapshot = self.gather()
        self.assertEqual(snapshot["state"], "observed")
        listed = {item["id"]: item for item in self.core.projects()["items"]}
        self.assertEqual(len(listed), 2)
        self.assertEqual(listed[sibling["id"]]["project_links"], "unavailable")
        self.assertEqual(listed[sibling["id"]]["holds"], ["preserve owner"])
        self.assertEqual(listed[self.enrolled["id"]]["project_links"], "ungranted")

    def test_blocked_observation_does_not_delay_delivery_or_outlive_custody(self):
        entered, unblock, progressed = Event(), Event(), Event()
        reads = []
        failures = []

        def blocked_read():
            reads.append("started")
            entered.set()
            if not unblock.wait(5):
                raise TimeoutError("fixture was not released")
            return self.source.list_projects(include_scope=True)

        observer = ScanObserver(self.journal, blocked_read, failures.append)
        op = {"op": uid()}
        engine = SimpleNamespace(
            stopping=Event(), running=None, j=SimpleNamespace(active=lambda: [op]),
            permits=lambda original: original is op, window=None,
            scan=lambda callback: callback(), progress=lambda active: progressed.set(),
            revoke=lambda: None,
        )
        pool = DeliveryPool(engine)
        try:
            pool.tick(observer.scanned)
            self.assertTrue(entered.wait(1))
            self.assertTrue(progressed.wait(1))
            pool.tick(observer.scanned)
            pool.tick(observer.scanned)
            self.assertEqual(reads, ["started"])
            observer.close()
            self.assertTrue(observer._thread.is_alive())
            unblock.set()
            observer._thread.join(1)
            self.assertFalse(observer._thread.is_alive())
            self.assertEqual(failures, [])
            self.assertEqual(scan_status(self.core._read)["state"], "unavailable")
        finally:
            unblock.set()
            observer.close()
            pool.close()

    def test_observation_recovers_after_malformed_source_response(self):
        responses = iter([{"state": "observed"}, self.source.list_projects(include_scope=True)])
        failures = []
        observer = ScanObserver(self.journal, lambda: next(responses), failures.append)
        self.addCleanup(observer.close)
        observer.scanned()
        observer._thread.join(1)
        self.assertIsNotNone(scan_status(self.core._read)["checked_at"])
        self.assertEqual(scan_status(self.core._read)["state"], "unavailable")
        observer.scanned()
        observer._thread.join(1)
        self.assertEqual(scan_status(self.core._read)["state"], "observed")
        self.assertEqual(failures, [])

    def test_project_status_discovers_permitted_links_and_keeps_health_separate(self):
        identity = self.enrolled["id"]
        self.grants[identity] = {
            "enrolled": True, "holds": [], "repositories": ["example/base"],
            "sentry_projects": ["123"], "discover_links": True,
            "deployment_hosts": ["app.example.com"], "role": "uif",
        }
        self.client.links = [
            {"id": uid(), "url": "https://github.com/example/extra"},
            {"id": uid(), "url": "https://github.com/.invalid/extra"},
            {"id": uid(), "url": "https://acme.sentry.io/projects/service/"},
            {"id": uid(), "url": "https://app.example.com/deployments/42"},
            {"id": uid(), "url": "https://app.example.com/private?token=secret"},
            {"id": uid(), "url": "https://unapproved.example.com/deployments/43"},
        ]
        status = self.core.project_status(identity)
        self.assertEqual(status["repositories"], ["example/base", "example/extra", "example/product"])
        self.assertEqual(status["health"]["linear"], "atRisk")
        self.assertEqual(status["monitoring"]["sentry"], "unverified")
        self.assertEqual(status["sentry_projects"][0]["id"], "123")
        self.assertEqual(status["sentry_projects"][1]["slug"], "service")
        self.assertEqual(len(status["deployment_destinations"]), 1)
        self.assertEqual(status["deployment_destinations"][0]["host"], "app.example.com")
        self.assertNotIn("secret", str(status))
        self.assertNotIn("unapproved", str(status))
        self.assertNotIn(".invalid", str(status))
        self.core.standby = True
        self.assertEqual(self.core.project_status(identity)["delivery_eligibility"], "standby")


if __name__ == "__main__":
    unittest.main()
