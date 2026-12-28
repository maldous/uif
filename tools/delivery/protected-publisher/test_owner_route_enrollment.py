"""Fail-closed publisher enrollment over the native RouteBinding JSON shape."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
OWNER = "ba297b04-d7be-4b25-b9ae-27cecdf3d411"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"

class OwnerRouteEnrollment(unittest.TestCase):
    def setUp(self):
        self.module = runpy.run_path(str(HERE / "finish-document"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.root / "state"
        (self.state / "repository-routes").mkdir(parents=True, mode=0o700)
        config = json.loads((HERE / "publisher-owner-routes.json").read_text())
        config["routes"] = {"foo-exact": {"profile": "anqr", "team_id": TEAM, "team_key": "FOO",
            "project_id": "11111111-2222-4333-8444-555555555555", "project_slug": "foo-project",
            "repository": "example/fresh-product", "repository_id": 1, "base_branch": "develop",
            "source_owner_id": OWNER, "reviewer_profile": "", "source_explicit_repository": False,
            "ordinary_watch": True}}
        self.config = self.root / "owner-routes.json"
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        self.g = self.module["register_public_original"].__globals__
        self.enterContext(patch.dict(self.g, state=self.state, svc=self.root / "service",
                                     _OWNER_ROUTE_CONFIG=self.config))

    def record(self, *, identifier="FOO-1", route_key="foo-exact"):
        uid = "00000000-0000-4000-8000-000000000001"
        route_root = self.g["svc"] / "home/.local/share/uif/local-inference/project-routes" / route_key
        route = {"key": route_key, "team_id": TEAM, "project_id": "11111111-2222-4333-8444-555555555555",
                 "clone_url": "https://github.com/example/fresh-product.git", "base_branch": "develop",
                 "root": str(route_root / "workspaces"), "staging_url": str(route_root / "outgoing.git"),
                 "source_owner_id": OWNER, "source_paths": [], "source_roots": ["src"]}
        authority = {"owner_id": OWNER, "issue_id": uid, "team_id": TEAM, "project_id": route["project_id"],
                     "repository": route["clone_url"], "public": True, "ordinary_source": True,
                     "description_sha256": "a" * 64, "paths": ["src/fresh.py"]}
        original = {"issue_id": uid, "identifier": identifier, "branch_name": "feature/" + identifier.lower() + "-delivery",
                    "route": route, "source_authority": authority}
        path = self.state / "repository-routes" / ("route-" + hashlib.sha256(uid.encode()).hexdigest() + ".json")
        path.write_text(json.dumps(original)); path.chmod(0o600)
        return path, original

    def correction_route(self, path, original):
        config = json.loads(self.config.read_text())
        spec = config["routes"]["foo-exact"]
        spec.update({"ordinary_watch": False,
                     "bind_launcher_config": True,
                     "reviewed_watch": "independent-source-v1",
                     "reviewer_profile": "fixture-reviewer",
                     "source_explicit_repository": True,
                     "opened_pr_correction": "exact-expected-head-append-v1"})
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        launcher = self.root / "trusted-launcher"
        launcher.write_text("#!/bin/sh\nexit 0\n"); launcher.chmod(0o700)
        route = original["route"]
        route.update({"trusted_launcher": str(launcher),
                      "reviewer_profile": "fixture-reviewer",
                      "source_explicit_repository": True,
                      "public_source": True,
                      "private_stage": True,
                      "source_correction": True,
                      "source_paths": ["src/fresh.py", "src/allowed.py"],
                      "source_roots": [],
                      "opened_pr_correction": "exact-expected-head-append-v1"})
        path.write_text(json.dumps(original)); path.chmod(0o600)

    def forget_original(self, original):
        selected = "original-" + original["issue_id"]
        for name in ("_GENERIC_ORIGINALS", "_REGISTERED_SOURCES", "_BOUND_ROUTE_KEYS",
                     "_PUBLIC_TRANSPORTS", "_CACHED_PUBLIC_PROJECT_SLUGS", "_PUBLIC_SOURCE_PATHS",
                     "_PUBLIC_OWNER_ROUTES"):
            self.g[name].pop(selected, None)

    def test_dynamic_native_binding_requires_exact_owner_config_and_team_prefix(self):
        path, original = self.record()
        self.assertEqual(self.module["register_public_original"](path), "original-" + original["issue_id"])
        self.assertTrue(self.module["ordinary_watch_allowed"](original["route"]))
        wrong = deepcopy(original); wrong["identifier"] = "BAR-1"; wrong["branch_name"] = "feature/bar-1-delivery"
        path.write_text(json.dumps(wrong))
        with self.assertRaises(SystemExit): self.module["register_public_original"](path)
        unknown = deepcopy(original); unknown["route"]["key"] = "unknown"; path.write_text(json.dumps(unknown))
        self.assertIsNone(self.module["register_public_original"](path))


    def test_admission_does_not_grant_another_repository_publication(self):
        path, original = self.record()
        selected = self.module["register_public_original"](path)
        with self.assertRaisesRegex(SystemExit,"adapter and enrolled repository differ"):
            self.module["public_transport"](selected,create_receipts=True)
        self.assertFalse((self.root / "receipts").exists())

    def test_prepare_only_flags_are_required_and_typed(self):
        config = json.loads(self.config.read_text())
        del config["profiles"]["anqr"]["prepare_only_on_makefile"]
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.module["owner_route_config"]()
    def test_source_commit_identity_pin_is_required_and_typed(self):
        path, original = self.record()
        selected = self.module["register_public_original"](path)
        config = json.loads(self.config.read_text())
        del config["profiles"]["anqr"]["source_commit_identity_sha256"]
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        self.module["owner_route_config"]()
        with self.assertRaises(SystemExit):
            self.module["public_source_identity"](selected)
        self.assertEqual(self.module["public_source_identity"]("anqr"),
                         "f39dd8b3caa9c2f42b717d046c323e37ca928a78c1cd1ec5282272fb030924a9")
        config = json.loads((HERE / "publisher-owner-routes.json").read_text())
        config["profiles"]["anqr"]["source_commit_identity_sha256"] = "not-a-hash"
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.module["owner_route_config"]()
        config = json.loads((HERE / "publisher-owner-routes.json").read_text())
        config["profiles"]["anqr"]["prepare_only_on_makefile"] = "true"
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.module["owner_route_config"]()

    def test_opened_pr_correction_requires_exact_policy_native_capability_and_files(self):
        path, original = self.record()
        self.correction_route(path, original)
        self.assertEqual(self.module["register_public_original"](path), "original-" + original["issue_id"])

        for name, mutate in (
            ("unknown native enum", lambda o: o["route"].__setitem__("opened_pr_correction", "future-v2")),
            ("authority roots", lambda o: o["source_authority"].__setitem__("roots", ["src"])),
            ("route roots", lambda o: o["route"].__setitem__("source_roots", ["src"])),
            ("outside file scope", lambda o: o["route"].__setitem__("source_paths", ["src/other.py"])),
            ("evidence mode", lambda o: o["route"].__setitem__("source_evidence_only", True)),
            ("not public", lambda o: o["route"].__setitem__("public_source", False)),
            ("not private stage", lambda o: o["route"].__setitem__("private_stage", False)),
            ("no author correction grant", lambda o: o["route"].pop("source_correction")),
            ("missing trusted launcher", lambda o: o["route"].__setitem__("trusted_launcher", str(self.root / "missing"))),
        ):
            with self.subTest(name=name):
                bad = deepcopy(original)
                mutate(bad)
                path.write_text(json.dumps(bad)); path.chmod(0o600)
                self.forget_original(original)
                with self.assertRaises(SystemExit):
                    self.module["register_public_original"](path)

    def test_new_correction_policy_does_not_retrofit_old_native_original(self):
        path, original = self.record()
        self.correction_route(path, original)
        del original["route"]["opened_pr_correction"]
        path.write_text(json.dumps(original)); path.chmod(0o600)
        self.assertEqual(self.module["register_public_original"](path), "original-" + original["issue_id"])
        self.assertNotIn("opened_pr_correction", self.g["_GENERIC_ORIGINALS"]["original-" + original["issue_id"]]["route"])

    def test_native_correction_without_policy_is_refused(self):
        path, original = self.record()
        original["route"]["opened_pr_correction"] = "exact-expected-head-append-v1"
        path.write_text(json.dumps(original)); path.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.module["register_public_original"](path)

    def test_approved_correction_reader_requires_bound_completed_native_history(self):
        path, original = self.record()
        self.correction_route(path, original)
        description = "synthetic correction scope"
        original["source_authority"]["description_sha256"] = hashlib.sha256(description.encode()).hexdigest()
        path.write_text(json.dumps(original)); path.chmod(0o600)
        selected = self.module["register_public_original"](path)
        uid = original["issue_id"]; reviewer = "run-dddd"; correction = "run-cccc"
        base, oldhead, oldtree = "a" * 40, "b" * 40, "c" * 40
        head, tree = "d" * 40, "e" * 40
        approval = b'{"verdict":"approve","reasons":["fixture"]}'
        block = {"version": 1, "phase": "opened-pr-review-blocked", "issue_id": uid,
                 "identifier": original["identifier"], "route_key": original["route"]["key"],
                 "repository": original["route"]["clone_url"], "branch": original["branch_name"],
                 "source_authority_sha256": "1" * 64, "original_run_id": "run-aaaa",
                 "expected_head": oldhead, "expected_tree": oldtree}
        block_raw = json.dumps(block, separators=(",", ":")).encode()
        record = {"version": 1, "phase": "opened-pr-correction-approved", "issue_id": uid,
                  "identifier": original["identifier"], "route_key": original["route"]["key"],
                  "repository": original["route"]["clone_url"], "branch": original["branch_name"],
                  "base": base, "head": head, "tree": tree, "ref": "refs/itervox/fixture",
                  "original_run_id": "run-aaaa", "original_head": oldhead, "original_tree": oldtree,
                  "source_authority_sha256": block["source_authority_sha256"],
                  "correction_run_id": correction, "stage_intent_sha256": "2" * 64,
                  "review_block_sha256": hashlib.sha256(block_raw).hexdigest(), "reviewer_run_id": reviewer,
                  "reviewer_stage": "opened-pr-correction-review:" + correction,
                  "reviewer_profile": "fixture-reviewer", "reviewer_session": "session-reviewer",
                  "approval_sha256": hashlib.sha256(approval).hexdigest()}
        record_raw = json.dumps(record, separators=(",", ":")).encode()
        registry = self.state / "repository-routes"
        digest = hashlib.sha256((uid + "\0" + reviewer).encode()).hexdigest()
        for name, raw in (("opened-pr-correction-approved-" + digest + ".json", record_raw),
                          ("opened-pr-correction-approval-" + digest + ".json", approval),
                          ("opened-pr-review-" + hashlib.sha256(uid.encode()).hexdigest() + ".json", block_raw)):
            target = registry / name; target.write_bytes(raw); target.chmod(0o600)
        proof = {"stage": {"issue_id": uid, "identifier": original["identifier"],
                  "route_key": original["route"]["key"], "repository": original["route"]["clone_url"],
                  "branch": original["branch_name"], "base": base, "head": head, "tree": tree,
                  "run_id": correction}, "ref": record["ref"], "stageIntentSHA256": record["stage_intent_sha256"],
                 "reviewBlockSHA256": record["review_block_sha256"], "reviewerRunID": reviewer,
                 "reviewerStage": record["reviewer_stage"], "reviewerProfile": record["reviewer_profile"],
                 "reviewerSession": record["reviewer_session"], "approvalSHA256": record["approval_sha256"]}
        logs = self.g["svc"] / "logs"; logs.mkdir(parents=True, mode=0o700); logs.chmod(0o700)
        (logs / "history.json").write_text(json.dumps([{"runID": reviewer, "Status": "succeeded",
            "Identifier": original["identifier"], "repositoryRoute": original,
            "openedPRCorrectionReview": proof}]))
        (logs / "history.json").chmod(0o644)
        item = {"ID": uid, "Identifier": original["identifier"], "ProjectID": original["route"]["project_id"],
                "Description": description}
        reader = self.module["opened_pr_correction_approved_reader"]
        expected = dict(record)
        self.assertEqual(reader(selected, item, reviewer), (expected, record_raw, approval, block_raw))
        (logs / "history.json").write_text(json.dumps([]))
        with self.assertRaises(SystemExit):
            reader(selected, item, reviewer)

    def test_correction_policy_rejects_unknown_or_incomplete_enrollment(self):
        config = json.loads(self.config.read_text())
        spec = config["routes"]["foo-exact"]
        spec["opened_pr_correction"] = "future-v2"
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.module["owner_route_config"]()
        spec["opened_pr_correction"] = "exact-expected-head-append-v1"
        spec["bind_launcher_config"] = True
        spec["reviewed_watch"] = "independent-source-v1"
        spec["reviewer_profile"] = ""
        spec["source_explicit_repository"] = True
        self.config.write_text(json.dumps(config)); self.config.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.module["owner_route_config"]()

if __name__ == "__main__": unittest.main()
