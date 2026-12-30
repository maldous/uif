import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from uif.ops_composer import CreationTarget, LinearComposer
from uif.ops_controls import Controls, CoordinatorControls, CoordinatorExecutor
from uif.tracker import LinearUncertain


class Client:
    def __init__(self):
        self.operations = []
        self.issues = {}
        self.uncertain = False
        self.labels = {}

    def validate(self, binding):
        self.operations.append("validate")

    def _query(
        self, operation, declarations, fields, variables, binding, *, check_team
    ):
        self.operations.append(operation)
        if operation == "ComposerLabel":
            return {"issueLabel": self.labels[variables["id"]]}, None
        identity = variables["where"]["id"]["eq"]
        return {
            "issues": {
                "nodes": [self.issues[identity]] if identity in self.issues else [],
                "pageInfo": {"hasNextPage": False},
            },
        }, None

    def server_time(self, binding):
        return "2026-01-01T00:00:01Z"

    def _request(self, document, variables, *, write, before_transport):
        before_transport()
        self.operations.append("write")
        data = variables["input"]
        identity = data["id"]
        self.issues[identity] = {
            "id": identity,
            "identifier": "Example issue",
            "title": data["title"],
            "description": data["description"],
            "url": "https://example.invalid/issue",
            "creator": {
                "id": self.creator,
                "active": True,
                "app": False,
            },
            "priority": data["priority"],
            "team": {"id": data["teamId"]},
            "project": {"id": data["projectId"]},
            "state": {"id": data["stateId"], "type": "unstarted"},
            "labels": {
                "nodes": [{"id": label} for label in data["labelIds"]],
                "pageInfo": {"hasNextPage": False},
            },
            "createdAt": "2026-01-01T00:00:02Z",
            "updatedAt": "2026-01-01T00:00:02Z",
            **dict.fromkeys(
                (
                    "parent",
                    "archivedAt",
                    "completedAt",
                    "botActor",
                    "externalUserCreator",
                    "integrationSourceType",
                    "sourceComment",
                    "recurringIssueTemplate",
                    "assignee",
                    "delegate",
                )
            ),
        }
        self.data = data
        if self.uncertain:
            raise LinearUncertain("possibly submitted")
        return {"issueCreate": {"success": True, "issue": {"id": identity}}}, None


class ComposerTests(unittest.TestCase):
    def setUp(self):
        self.client = Client()
        binding = {
            key: str(uuid4())
            for key in ("workspace_id", "team_id", "project_id", "viewer_id")
        }
        binding.update(project_name="Test project", states={"todo": str(uuid4())})
        binding["creator_ids"] = [binding["viewer_id"]]
        self.client.creator = binding["viewer_id"]
        self.target = CreationTarget(
            binding, self.client.creator, "original-generation", "2026-01-01T00:00:00Z"
        )
        self.composer = LinearComposer(self.client, lambda *_: self.target)
        self.arguments = {
            "project": self.target.binding["project_id"],
            "title": "Add a regression test",
            "description": "Cover the scoped behavior.",
            "acceptance": "The check passes.",
            "qualification": "Run the repository tests.",
            "priority": 3,
        }
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.store = Controls(Path(workspace.name), preview_issue=self.composer.preview)
        self.coordinator = CoordinatorControls(
            self.store,
            CoordinatorExecutor(
                lambda *_: True, self.composer.execute, self.composer.readback
            ),
        )

    def confirm(self):
        preview = self.store.prepare(
            "alice", "prepare_issue", self.arguments, "release"
        )
        pending = self.store.confirm(
            "alice", "submit_confirmed_issue", preview["confirmation"], "release"
        )
        self.assertNotIn("write", self.client.operations)
        return preview, pending

    def test_exact_native_issue_and_confirmed_original_id(self):
        label = str(uuid4())
        self.client.labels[label] = {
            "id": label,
            "name": "Bug",
            "archivedAt": None,
            "isGroup": False,
            "team": None,
            "parent": None,
        }
        self.arguments["labels"] = [label]
        preview, pending = self.confirm()
        result = self.coordinator.drain()
        self.assertEqual(
            result,
            {"id": pending["id"], "state": "verified", "reference": pending["id"]},
        )
        self.assertEqual(
            self.client.data,
            {"id": pending["id"], **preview["preview"]["target"]["native"]},
        )
        self.assertEqual(
            self.client.operations[-3:],
            ["ComposerOriginal", "write", "ComposerOriginal"],
        )

    def test_transport_failure_can_only_read_back_the_original(self):
        self.client.uncertain = True
        _, pending = self.confirm()
        self.assertEqual(self.coordinator.drain()["state"], "uncertain")
        self.assertEqual(self.coordinator.drain()["state"], "idle")
        self.assertEqual(self.coordinator.reconcile(pending["id"])["state"], "verified")
        self.assertEqual(self.client.operations.count("write"), 1)

    def test_uncertain_name_and_uuid_aliases_share_the_original_target_and_survive_rename(
        self,
    ):
        labels = [str(uuid4()), str(uuid4())]
        for identity in labels:
            self.client.labels[identity] = {
                "id": identity,
                "name": "Bug",
                "archivedAt": None,
                "isGroup": False,
                "team": None,
                "parent": None,
            }
        self.arguments.update(
            project=self.target.binding["project_name"], labels=labels
        )
        self.client.uncertain = True
        _, pending = self.confirm()
        self.assertEqual(self.coordinator.drain()["state"], "uncertain")
        binding = deepcopy(self.target.binding)
        binding["project_name"] = "Renamed project"
        self.target = CreationTarget(
            binding, self.target.actor_id, self.target.generation, self.target.cutoff
        )
        self.arguments.update(
            project=binding["project_id"], labels=list(reversed(labels))
        )
        duplicate = self.store.prepare(
            "alice", "prepare_issue", self.arguments, "release"
        )
        with self.assertRaisesRegex(RuntimeError, "original intent"):
            self.store.confirm(
                "alice", "submit_confirmed_issue", duplicate["confirmation"], "release"
            )
        self.assertEqual(self.coordinator.reconcile(pending["id"])["state"], "verified")
        self.assertEqual(self.client.operations.count("write"), 1)

    def test_changed_enrollment_denies_submission(self):
        _, pending = self.confirm()
        binding = deepcopy(self.target.binding)
        binding["states"]["todo"] = str(uuid4())
        self.target = CreationTarget(
            binding, self.target.actor_id, self.target.generation, self.target.cutoff
        )
        self.assertEqual(
            self.coordinator.drain(),
            {"id": pending["id"], "state": "held", "reference": None},
        )
        self.assertNotIn("write", self.client.operations)

    def test_dependencies_fail_closed_before_native_effect(self):
        self.arguments["dependencies"] = [str(uuid4())]
        with self.assertRaisesRegex(ValueError, "atomically attach blocker"):
            self.composer.preview("alice", self.arguments)
        self.assertNotIn("write", self.client.operations)

    def test_changed_native_creator_is_rejected(self):
        self.target = CreationTarget(
            self.target.binding,
            str(uuid4()),
            self.target.generation,
            self.target.cutoff,
        )
        with self.assertRaises(PermissionError):
            self.composer.preview("alice", self.arguments)
