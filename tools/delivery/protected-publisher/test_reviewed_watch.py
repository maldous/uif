"""Standalone offline contract checks for the integrated reviewed-watch gate."""
import copy
import hashlib
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


INTEGRATED = Path(__file__).resolve().parent


class ReviewedWatch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="reviewed-watch-")
        self.addCleanup(self.temp.cleanup)
        self.publisher = Path(self.temp.name) / "publisher"
        shutil.copytree(INTEGRATED, self.publisher, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.module = runpy.run_path(str(self.publisher / "finish-document"))
        self.glob = self.module["verify_watch_binding"].__globals__

    def test_ordinary_watch_needs_only_its_explicit_route_grant(self):
        binding = {"route": {"key": "ordinary"}}
        config = {"routes": {"ordinary": {"ordinary_watch": True, "profile": "owner"}},
                  "profiles": {"owner": {}}}
        with patch.dict(self.glob, owner_route_config=lambda: config):
            self.module["verify_watch_binding"](binding, {}, {})

    def test_reviewed_binding_requires_exact_file_authority_then_reaches_review(self):
        digest = hashlib.sha256(b"launcher").hexdigest()
        binding = {"identifier": "NOVA-7", "route": {
            "key": "reviewed", "reviewer_profile": "reviewer", "source_evidence_only": False,
            "retained_only": False, "source_roots": [], "source_paths": ["docs/a.md"],
            "trusted_launcher": "ignored"},
            "source_authority": {"paths": ["docs/a.md"], "roots": []}}
        config = {"routes": {"reviewed": {"reviewed_watch": "independent-source-v1",
                   "reviewer_profile": "reviewer"}}, "profiles": {}}
        staged = {"head": "a" * 40, "tree": "b" * 40, "branch": "feature/nova-7"}
        seen = []
        replacements = dict(
            owner_route_config=lambda: config,
            reviewed_ordinary_handoff_launcher=lambda got, record: got == digest and record is binding,
            evidence_transport_file=lambda _: b"launcher",
            public_selector=lambda _: "original",
            verify_public_stage=lambda *_: staged,
            read=lambda _: [],
            verify_watch_review=lambda *args: seen.append(args),
            ORDINARY_HANDOFF_LAUNCHER_SHA256=digest,
        )
        with patch.dict(self.glob, **replacements):
            self.module["verify_watch_binding"](binding, {"ID": "issue"}, {"runID": "run-author"})
        self.assertEqual(seen, [(binding, {"runID": "run-author"}, staged, [])])
        bad = copy.deepcopy(binding)
        bad["route"]["source_roots"] = ["docs"]
        with patch.dict(self.glob, **replacements), self.assertRaises(SystemExit):
            self.module["verify_watch_binding"](bad, {"ID": "issue"}, {"runID": "run-author"})

    def test_review_requires_distinct_approved_exact_stage(self):
        key = "NOVA-7"
        run = {"runID": "run-author", "agentSessionID": "author-session"}
        staged = {"head": "a" * 40, "tree": "b" * 40, "branch": "feature/nova-7"}
        binding = {"identifier": key, "route": {"reviewer_profile": "reviewer"},
                   "native_stages": {"review:reviewer": {
                       "role_profile": "reviewer", "session": "review-session",
                       "run_id": "run-review", "profile": "review-profile"}}}
        review = {"Identifier": key, "runID": "run-review", "Kind": "reviewer", "Status": "succeeded",
                  "nativeClaimStage": "review:reviewer", "profileName": "reviewer", "reviewVerdict": "approve",
                  "agentSessionID": "review-session", "nativeOriginalRunID": "run-review",
                  "nativeProviderProfile": "review-profile", "reviewedHead": staged["head"],
                  "reviewedTree": staged["tree"], "branchName": staged["branch"], "repositoryRoute": {"native": "exact"}}
        history = [{"Identifier": key, "runID": "run-author", "Status": "succeeded"}, review]
        seen = []
        with patch.dict(self.glob, native_route_history=lambda *args, **kwargs: seen.append((args, kwargs))):
            self.assertIs(self.module["verify_watch_review"](binding, run, staged, history), review)
        self.assertEqual(seen[0][0][0], binding)
        self.assertEqual(seen[0][0][1], review["repositoryRoute"])
        self.assertEqual(seen[0][1], {"active_feedback": True})
        for invalid in ({"agentSessionID": run["agentSessionID"]}, {"reviewedTree": "c" * 40}):
            with self.subTest(invalid=invalid):
                bad = [history[0], {**review, **invalid}]
                with patch.dict(self.glob, native_route_history=lambda *_a, **_k: self.fail("unexpected acceptance")), \
                        self.assertRaisesRegex(SystemExit, "independent review binding differs"):
                    self.module["verify_watch_review"](binding, run, staged, bad)


if __name__ == "__main__":
    unittest.main()
