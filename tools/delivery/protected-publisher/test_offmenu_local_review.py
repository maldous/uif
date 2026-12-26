"""Synthetic-only contract checks for the inactive local review projection."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from offmenu_local_validation import ACTOR, ROUTE
from offmenu_source_authority import OWNER, PROJECT, REPO as SOURCE_REPO, TEAM, URL, project_original
from offmenu_validation import COMMANDS, _record, fingerprint, request_for, sha


class LocalReviewContract(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.temp) / "receipts"
        self.root.mkdir(mode=0o700)
        self.uid = "aaaabbbb-cccc-4ddd-8eee-ffffffffffff"
        self.path = "tests/web/fixture.test.mjs"
        self.stage = {
            "issue_id": self.uid, "identifier": "UIF-9001",
            "branch": "feature/uif-9001-owned", "route_key": "offmenu",
            "repository": SOURCE_REPO, "stage": "/fixture/offmenu/outgoing.git",
            "run_id": "run-" + "c" * 16, "base": "1" * 40,
            "head": "2" * 40, "tree": "3" * 40, "handoff_sha256": "4" * 64,
            "paths": [self.path], "public_branch": "feature/uif-9001-" + "2" * 12,
        }
        authority = {"owner_id": OWNER, "issue_id": self.uid, "team_id": TEAM,
                     "project_id": PROJECT, "repository": URL, "public": True,
                     "ordinary_source": True, "description_sha256": "a" * 64,
                     "paths": [self.path]}
        self.pinned = {
            "issue_id": self.uid, "identifier": "UIF-9001",
            "branch_name": self.stage["branch"],
            "route": {"key": "offmenu", "team_id": TEAM, "project_id": PROJECT,
                      "source_owner_id": OWNER, "clone_url": URL, "base_branch": "develop",
                      "reviewer_profile": "offmenu-reviewer", "source_roots": ["tests/web"],
                      "owner_validation_root": "/fixture/private/validation",
                      "staging_url": self.stage["stage"]},
            "source_authority": authority,
            "native_launch": {"run_id": self.stage["run_id"], "session": "author-session",
                              "profile": "public-gateway", "backend": "opencode"},
        }
        original = {"issue_id": self.uid, "identifier": "UIF-9001",
                    "branch_name": self.stage["branch"], "route": self.pinned["route"],
                    "source_authority": authority,
                    "native_launch": {"run_id": self.stage["run_id"]}}
        self.stage["owner_source_projection"] = project_original(self.stage, original, authority)
        self.policy = "b" * 64
        self.capacity = "d" * 64
        self.actors = ["native:" + self.stage["run_id"] + ":author-session"]
        self._write_local_receipt()

    def _write_local_receipt(self):
        request = request_for(self.stage)
        prefix = self.root / ("offmenu-validation-" + request["operation_key"])
        intent = {"version": "offmenu-local-request/v1", "route": ROUTE,
                  "executor_actor": ACTOR, "operation_key": request["operation_key"],
                  "identity": request["identity"],
                  "authority_sha256": fingerprint(request["authority"]),
                  "policy_sha256": self.policy, "capacity_policy_sha256": self.capacity,
                  "implementation_actors": sorted(self.actors)}
        checks = [{"id": "source-" + str(index), "argv": command, "required": True,
                   "status": "succeeded", "exit_code": 0, "skipped": False,
                   "log_sha256": (str(index + 1) * 64)[:64]}
                  for index, command in enumerate(COMMANDS)]
        record = {"version": "offmenu-local-validation/v1", "route": ROUTE,
                  "executor_actor": ACTOR, "operation_key": request["operation_key"],
                  "identity": request["identity"], "request_sha256": fingerprint(intent),
                  "outputs": {self.path: "f" * 64}, "policy_sha256": self.policy,
                  "capacity_policy_sha256": self.capacity, "source_clone_after_clean": True,
                  "child_tree_gone": True, "status": "succeeded", "independent": True,
                  "reconcile_required": False, "versions": {"node": "v24.22.3", "npm": "11.19.1"},
                  "checks": checks, "environment_sha256": "e" * 64,
                  "dependencies_sha256": "9" * 64}
        _record(prefix.with_suffix(".json"), intent)
        _record(prefix.with_suffix(".foo-local.receipt.json"), record)
        _record(prefix.with_suffix(".foo-local.complete.json"),
                {"request_sha256": fingerprint(intent), "receipt_sha256": fingerprint(record)})

    def visible(self):
        from offmenu_local_review import local_review_input
        return local_review_input(self.stage, root=self.root, policy_sha256=self.policy,
                                  capacity_policy_sha256=self.capacity,
                                  implementation_actors=self.actors)

    def review_material(self):
        visible = self.visible()
        claim = {"stage": "review:offmenu-reviewer", "role_profile": "offmenu-reviewer",
                 "run_id": "run-" + "2" * 16, "session": "reviewer-session",
                 "profile": "public-gateway", "backend": "opencode", "requested_model": "pool/uif-tools",
                 "reviewed_validation_sha": visible["validation_receipt_sha256"],
                 "reviewed_validation_input_sha": fingerprint(visible)}
        pinned = copy.deepcopy(self.pinned)
        pinned["native_stages"] = {claim["stage"]: claim}
        source = dict(self.stage, repository=URL)
        author = {"Identifier": self.stage["identifier"], "runID": self.stage["run_id"],
                  "Status": "succeeded", "publicationPending": source,
                  "agentSessionID": "author-session", "nativeProviderProfile": "public-gateway",
                  "repositoryRoute": copy.deepcopy(pinned)}
        verdict = {"verdict": "approve", "reasons": ["Synthetic exact review"], "comments": [], "findings": []}
        review = {"Identifier": self.stage["identifier"], "Kind": "reviewer", "Status": "succeeded",
                  "reviewVerdict": "approve", "runID": claim["run_id"],
                  "nativeOriginalRunID": claim["run_id"], "nativeProviderProfile": claim["profile"],
                  "profileName": claim["role_profile"], "nativeClaimStage": claim["stage"],
                  "agentSessionID": claim["session"], "branchName": self.stage["branch"],
                  "reviewedHead": self.stage["head"], "reviewedTree": self.stage["tree"],
                  "reviewedValidationSHA": claim["reviewed_validation_sha"],
                  "reviewedValidationInputSHA": claim["reviewed_validation_input_sha"],
                  "reviewedVerdictSHA": sha(json.dumps(verdict).encode()),
                  "repositoryRoute": copy.deepcopy(pinned)}
        return [author, review], pinned, json.dumps(verdict).encode()

    def test_exact_visible_shape_exposes_local_identity(self):
        visible = self.visible()
        self.assertEqual(visible["version"], "offmenu-local-post-validation/v1")
        self.assertEqual(visible["route"], ROUTE)
        self.assertEqual(visible["executor_actor"], ACTOR)
        self.assertEqual(visible["validation_schema"], "offmenu-local-validation/v1")
        self.assertNotIn("original_receipt_sha256", visible)
        self.assertNotIn("cleanup_identity_sha256", visible)

    def test_noncanonical_wire_cannot_be_reinterpreted(self):
        path = next(self.root.glob("*.foo-local.receipt.json"))
        original = path.read_bytes()
        for raw in (original[:-1], original + b"\n", b'{"route":"legacy",' + original[1:]):
            with self.subTest(length=len(raw)):
                path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "canonical local receipt"):
                    self.visible()

    def test_tampered_receipt_is_rejected_before_projection(self):
        request = request_for(self.stage)
        path = self.root / ("offmenu-validation-" + request["operation_key"] + ".foo-local.receipt.json")
        record = json.loads(path.read_text())
        record["outputs"][self.path] = "0" * 64
        path.write_text(json.dumps(record) + "\n")
        with self.assertRaises(ValueError):
            self.visible()

    def test_cannot_substitute_implementation_actor_or_recover_original(self):
        from offmenu_local_review import local_review_receipt
        history, pinned, verdict = self.review_material()
        for actors, resumed in ((["unbound"], False), (self.actors, True)):
            history[0]["nativeResumed"] = resumed
            with self.assertRaisesRegex(ValueError, "original local implementation actor"):
                local_review_receipt(self.stage, history, pinned, verdict, root=self.root,
                                     policy_sha256=self.policy, capacity_policy_sha256=self.capacity,
                                     implementation_actors=actors)

    def test_distinct_review_receipt_and_author_overlap_rejection(self):
        from offmenu_local_review import local_review_receipt
        history, pinned, verdict = self.review_material()
        result = local_review_receipt(self.stage, history, pinned, verdict, root=self.root,
                                      policy_sha256=self.policy, capacity_policy_sha256=self.capacity,
                                      implementation_actors=self.actors)
        self.assertEqual(result["verdict"], "accept")
        history[1]["agentSessionID"] = history[0]["agentSessionID"]
        with self.assertRaises(ValueError):
            local_review_receipt(self.stage, history, pinned, verdict, root=self.root,
                                 policy_sha256=self.policy, capacity_policy_sha256=self.capacity,
                                 implementation_actors=self.actors)


if __name__ == "__main__":
    unittest.main()
