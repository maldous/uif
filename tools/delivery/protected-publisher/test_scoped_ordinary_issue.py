"""One-issue ordinary source enrollment remains isolated from legacy routes."""
import copy
import hashlib
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch


class ScopedOrdinaryIssue(unittest.TestCase):
    def setUp(self):
        self.m = runpy.run_path(str(Path(__file__).parent / "finish-document"))
        self.uid = "11111111-2222-4333-8444-555555555555"
        self.other = "66666666-7777-4888-8999-aaaaaaaaaaaa"
        self.digest = "a" * 64
        self.paths = ["src/unfamiliar.py", "tests/test_unfamiliar.py"]
        self.spec = {"reviewed_watch": "independent-source-v1", "bind_launcher_config": True,
                     "scoped_launcher_sha256": self.digest, "issue_ids": [self.uid],
                     "reviewer_profile": "reviewer"}
        self.route = {"issue_ids": [self.uid], "private_stage": True, "public_source": True,
                      "source_roots": [], "editable_roots": [], "source_paths": self.paths,
                      "reviewer_profile": "reviewer", "source_explicit_repository": True}

    def test_exact_single_issue_scope_and_launcher_pin(self):
        scoped = self.m["scoped_ordinary_issue_ids"]
        checked = self.m["reviewed_scoped_ordinary_launcher"]
        self.assertTrue(scoped(self.spec, self.route, self.uid))
        self.assertTrue(checked(self.digest, self.route, self.spec, self.uid))
        self.assertFalse(scoped(self.spec, self.route, self.other))
        self.assertFalse(checked("b" * 64, self.route, self.spec, self.uid))
        for key, value in (("issue_ids", [self.other]), ("source_roots", ["src"]),
                           ("source_paths", list(reversed(self.paths))),
                           ("deferred_receipt_adapter", {"bad": True})):
            bad = copy.deepcopy(self.route); bad[key] = value
            self.assertFalse(scoped(self.spec, bad, self.uid), key)

    def test_scoped_policy_never_falls_back_to_legacy_generation(self):
        verify = self.m["reviewed_ordinary_handoff_launcher"]
        original = {"issue_id": self.uid, "route": dict(self.route, key="unfamiliar", team_id="team",
                    project_id="project", clone_url="https://github.com/a/b.git", base_branch="develop",
                    source_owner_id="owner"),
                    "source_authority": {"owner_id": "owner", "issue_id": self.uid,
                     "team_id": "team", "project_id": "project", "repository": "https://github.com/a/b.git",
                     "public": True, "ordinary_source": True, "paths": self.paths}}
        config = {"routes": {"unfamiliar": dict(self.spec, profile="owner", team_id="team",
                  project_id="project", repository="a/b", base_branch="develop", source_owner_id="owner",
                  source_explicit_repository=True)}, "profiles": {"owner": {}}}
        with patch.dict(verify.__globals__, owner_route_config=lambda: config,
                        read_enrollment=lambda _: {}):
            self.assertTrue(verify(self.digest, original))
            self.assertFalse(verify(self.m["PREVIOUS_ORDINARY_LAUNCHER_SHA256"], original))

    def test_generation_requires_exact_manifest_allocation(self):
        check = self.m["included_source_generation"]
        pinned = {"issue_id": self.uid, "route": dict(self.route, key="unfamiliar", trusted_launcher="launcher"),
                  "source_authority": {"paths": self.paths, "roots": []}}
        actual = hashlib.sha256(b"launcher").hexdigest()
        spec = dict(self.spec, scoped_launcher_sha256=actual, profile="owner", team_id="team", project_id="project", repository="a/b",
                    base_branch="develop", source_owner_id="owner", source_explicit_repository=True)
        good = {"ordinary_public": True, "issue_scopes": {self.uid: self.paths},
                "source_roots": [], "editable_roots": []}
        glob = check.__globals__
        replacements = dict(owner_route_config=lambda: {"routes": {"unfamiliar": spec}, "profiles": {"owner": {}}},
                            evidence_transport_file=lambda _: b"launcher",
                            evidence_transport_config=lambda _: ("model", {"routes": {"unfamiliar": good}}),
                            reviewed_ordinary_handoff_launcher=lambda got, record: got == actual and record is pinned)
        with patch.dict(glob, **replacements):
            self.assertFalse(check(pinned, self.digest, ["model"]))
            self.assertTrue(check(pinned, actual, ["model"]))
            for key, value in (("issue_scopes", {self.other: self.paths}), ("issue_scopes", {self.uid: self.paths[:1]}),
                               ("source_roots", ["src"])):
                bad = copy.deepcopy(good); bad[key] = value
                with patch.dict(glob, evidence_transport_config=lambda _: ("model", {"routes": {"unfamiliar": bad}})):
                    self.assertFalse(check(pinned, actual, ["model"]), key)


if __name__ == "__main__":
    unittest.main()
