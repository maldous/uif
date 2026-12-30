"""Read-only Operations enrollment projection from trusted coordinator routes."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

from uif import ops_runtime
from uif.ops_core import Core
from uif.ops_sources import Sources


PRIMARY, ADDITIONAL, READ_ONLY = (str(UUID(int=i, version=4)) for i in (1, 2, 3))
REVISION = "a" * 40
PROJECT = dict(id=PRIMARY, name="Primary", repository="example/core",
               enrolled=True, state="enrolled")
ENROLLMENTS = (
    dict(id=ADDITIONAL, name="Additional", repository="example/web", token="private"),
    dict(id=PRIMARY, name="Primary", repository="example/connector"),
    dict(id=ADDITIONAL, name="Additional", repository="example/worker"),
    dict(id=ADDITIONAL, name="Additional", repository="example/web"),
)


class EnrollmentDisplayTests(TestCase):
    def setUp(self):
        self.sources = Mock(spec=Sources)
        self.enterContext(patch("uif.ops_core.scan_status", return_value={"state": "unknown"}))

    def core(self, *, standby=False, enrollments=ENROLLMENTS):
        return Core(None, REVISION, PROJECT, None, None, self.sources, None,
                    standby=standby, enrollments=enrollments)

    def test_list_orders_bound_projects_and_combines_read_evidence(self):
        observed = dict(id=ADDITIONAL, name="Observed name", state="Active",
                        membership="visible", repository="example/observed",
                        repositories=["example/observed", "example/web"],
                        permissions={"linear_issues": "ungranted"},
                        monitoring={"linear": "observed"}, enrolled=False)
        visible = dict(id=READ_ONLY, name="Read only", enrolled=True, repositories=["example/read"],
                       delivery_eligibility="subject_to_issue_checks")
        self.sources.call.return_value = dict(items=[visible, observed], coverage="explicit_grants")
        core = self.core()
        with patch.object(core, "status") as status:
            result = core.projects()
            status.assert_not_called()
        self.assertEqual([p["id"] for p in result["items"]], [PRIMARY, ADDITIONAL, READ_ONLY])
        primary, additional, read_only = result["items"]
        self.assertEqual(primary["repositories"], ["example/connector", "example/core"])
        self.assertEqual(primary["state"], "unknown")
        self.assertEqual(additional["name"], "Observed name")
        self.assertEqual(additional["repository"], "example/web")
        self.assertEqual(additional["repositories"], ["example/observed", "example/web", "example/worker"])
        self.assertEqual(additional["permissions"], {"linear_issues": "ungranted"})
        self.assertEqual(additional["monitoring"], {"linear": "observed"})
        self.assertEqual(additional["delivery_eligibility"], "unverified")
        self.assertTrue(additional["enrolled"])
        self.assertNotIn("token", additional)
        self.assertFalse(read_only["enrolled"])
        self.assertEqual(read_only["delivery_eligibility"], "unenrolled")
        self.assertEqual(result["coverage"], "explicit_grants")
        self.assertFalse(result["truncated"])
        self.sources.call.assert_called_once_with("list_projects", {})

    def test_absent_inventory_keeps_enrollment_and_standby_without_grants(self):
        self.sources.call.side_effect = LookupError
        core = self.core(standby=True)
        result = core.projects()
        self.assertEqual(result["state"], "unavailable")
        self.assertEqual(len(result["items"]), 2)
        for project in result["items"]:
            self.assertTrue(project["enrolled"])
            self.assertEqual(project["membership"], "unknown")
            self.assertEqual(project["delivery_eligibility"], "standby")
            self.assertNotIn("permissions", project)
        detail = core.project_status(ADDITIONAL)
        self.assertEqual(detail, result["items"][1])
        with self.assertRaises(LookupError):
            core.project_status(READ_ONLY)

    def test_detail_enforces_identity_holds_and_source_permissions(self):
        core = self.core()
        for uid in (PRIMARY, ADDITIONAL):
            for spoof in ({"id": READ_ONLY, "enrolled": True}, {"enrolled": True}):
                self.sources.call.return_value = spoof
                with self.subTest(uid=uid, spoof=spoof), self.assertRaises(LookupError):
                    core.project_status(uid)
        self.sources.call.return_value = dict(id=ADDITIONAL, state="Active", membership="visible",
                                             holds=["owner"], repositories=["example/linked"])
        detail = core.project_status(ADDITIONAL)
        self.assertEqual(detail["holds"], ["owner"])
        self.assertEqual(detail["delivery_eligibility"], "held")
        self.assertEqual(detail["repositories"], ["example/linked", "example/web", "example/worker"])
        self.sources.call.assert_called_with("get_project_status", {"project": ADDITIONAL})
        self.sources.call.return_value = {"items": [self.sources.call.return_value]}
        self.assertEqual(core.projects()["items"][1]["delivery_eligibility"], "held")
        self.sources.call.side_effect = PermissionError
        with self.assertRaises(PermissionError):
            core.project_status(ADDITIONAL)
        actor = dict(actor="read-only", role="operator", human=False, scopes=["list_projects"])
        self.sources.call.reset_mock()
        with self.assertRaises(PermissionError):
            core.call(actor, "get_project_status", {"project": ADDITIONAL})
        self.sources.call.assert_not_called()

    def test_default_enrollment_preserves_legacy_missing_inventory(self):
        self.sources.call.return_value = {"items": []}
        self.assertEqual(self.core(enrollments=()).projects()["items"],
                         [dict(PROJECT, state="unknown")])


class ListenerEnrollmentTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.root / "operations.json"
        self.config.touch()

    def test_listener_and_degraded_launcher_pass_the_same_routes(self):
        listener = ops_runtime.Listener()
        binding = {"project_id": PRIMARY, "project_name": "Primary"}
        with patch.object(ops_runtime, "Thread") as thread:
            listener.start(self.config, self.root, REVISION, binding, "example/core",
                           standby=True, monitor_only=True, enrollments=ENROLLMENTS)
        kwargs = thread.call_args.kwargs
        self.assertEqual(kwargs["kwargs"], {"enrollments": ENROLLMENTS, "target": None})
        with (
            patch.object(ops_runtime, "options", return_value=dict(manifest="b" * 64, port=34999, origins=[])),
            patch.object(ops_runtime.sys, "dont_write_bytecode", True),
            patch("uif.ops_bundle.verify", side_effect=ValueError),
            patch.object(ops_runtime, "run") as run,
            patch.object(ops_runtime, "_failure"),
        ):
            kwargs["target"](*kwargs["args"], **kwargs["kwargs"])
        self.assertEqual(run.call_args.kwargs["enrollments"], ENROLLMENTS)
        self.assertTrue(run.call_args.kwargs["standby"])
        self.assertTrue(run.call_args.kwargs["monitor_only"])
        self.assertNotIn("grants", run.call_args.kwargs)
        self.assertNotIn("target", run.call_args.kwargs)

    def test_run_passes_routes_without_creating_source_grants(self):
        stop = Event()
        stop.set()
        with patch("uif.ops_core.Core") as core, patch.object(ops_runtime, "Thread"):
            ops_runtime.run(self.root / "state", None, PROJECT, REVISION, None, 34999, [], stop,
                            standby=True, enrollments=ENROLLMENTS)
        args, kwargs = core.call_args
        self.assertIsInstance(args[5], Sources)
        self.assertEqual(kwargs, {"standby": True, "enrollments": ENROLLMENTS})
