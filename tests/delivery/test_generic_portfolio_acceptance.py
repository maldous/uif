"""Synthetic end-to-end admission for an unfamiliar owner-approved route."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "tools/delivery/local"
PUBLISHER = ROOT / "tools/delivery/protected-publisher"
TEAM = "11111111-2222-4333-8444-555555555555"
OWNER = "99999999-8888-4777-8666-555555555555"
UID = "00000000-0000-4000-8000-000000009001"
IDENTIFIER = "NOVA-9001"
REPOSITORY = "example/unfamiliar-product"


class GenericPortfolioAcceptance(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="generic-portfolio-")))
        self.local = self.root / "local"; shutil.copytree(LOCAL, self.local)
        self.publisher = self.root / "publisher"; shutil.copytree(PUBLISHER, self.publisher)
        self.service = self.root / "service"; self.state = self.service / "state/.itervox"
        self.registry = self.state / "repository-routes"; self.registry.mkdir(parents=True, mode=0o700)
        route_home = self.service / "home/.local/share/uif/local-inference/project-routes/nova-owner"
        self.workroot = route_home / "workspaces"; self.workroot.mkdir(parents=True)
        self.stage = route_home / "outgoing.git"
        self.route = {"key": "nova-owner", "team_id": TEAM,
                      "project_id": "11111111-2222-4333-8444-555555555555",
                      "clone_url": "https://github.com/" + REPOSITORY + ".git",
                      "base_branch": "develop", "root": str(self.workroot), "staging_url": str(self.stage),
                      "source_owner_id": OWNER, "source_paths": [], "source_roots": ["src"],
                      "reviewer_profile": "", "source_explicit_repository": False}
        self.authority = {"owner_id": OWNER, "issue_id": UID, "team_id": TEAM,
                          "project_id": self.route["project_id"], "repository": self.route["clone_url"],
                          "public": True, "ordinary_source": True,
                          "description_sha256": hashlib.sha256(b"scope").hexdigest(),
                          "paths": ["src/new.ts"]}
        self.record = {"issue_id": UID, "identifier": IDENTIFIER,
                       "branch_name": "feature/nova-9001-delivery", "route": self.route,
                       "source_authority": self.authority}
        self.record_path = self.registry / ("route-" + hashlib.sha256(UID.encode()).hexdigest() + ".json")
        self.write_record(self.record)
        self.write_launcher_policy()
        self.write_publisher_profile()

    def write_record(self, value):
        self.record_path.write_text(json.dumps(value)); self.record_path.chmod(0o600)

    def write_launcher_policy(self):
        policy = {"asset_root": str(self.root / "assets"), "routes": {"nova-owner": {
            "team": TEAM, "project": self.route["project_id"], "repository": self.route["clone_url"],
            "base": "develop", "root": str(self.workroot), "staging": str(self.stage),
            "source_owner_id": OWNER, "source_paths": [], "source_roots": ["src"],
            "source_registry_root": str(self.registry), "editable_roots": [], "issue_scopes": {},
            "reviewer_profile": "", "source_explicit_repository": False,
            "ordinary_public": True}}}
        (self.root / "assets").mkdir()
        path = self.local / "native-launcher-routes.json"
        path.write_text(json.dumps(policy)); path.chmod(0o600)

    def write_publisher_profile(self, *, enabled=True):
        module = self.publisher / "synthetic_owner.py"
        module.write_text("""REPO = 'example/unfamiliar-product'\nREPO_ID = 9001\n\ndef qualification(*_a, **_k): return None\ndef check_scope(*_a, **_k): return None\ndef destination_bound(*_a, **_k): return None\n""")
        digest = hashlib.sha256(module.read_bytes()).hexdigest()
        config = {"schema": "uif-protected-publisher-owner-routes-v1",
                  "profiles": {"synthetic": {"module": "synthetic_owner.py", "module_sha256": digest,
                                                "prepare_only_on_makefile": False, "prepare_only_publication": False,
                                                "incumbent_owner": "synthetic acceptance owner"}},
                  "routes": ({"nova-owner": {"profile": "synthetic", "team_id": TEAM, "team_key": "NOVA",
                      "project_id": self.route["project_id"], "project_slug": "nova", "repository": REPOSITORY,
                      "repository_id": 9001, "base_branch": "develop", "source_owner_id": OWNER,
                      "reviewer_profile": "", "source_explicit_repository": False, "ordinary_watch": True}}
                             if enabled else {})}
        path = self.publisher / "publisher-owner-routes.json"
        path.write_text(json.dumps(config)); path.chmod(0o600)

    def launcher_verifies(self):
        issue_root = self.workroot / "issues" / hashlib.sha256(UID.encode()).hexdigest()
        work = issue_root / "worktrees" / IDENTIFIER; work.mkdir(parents=True)
        home = issue_root / "agent-state/home"; home.mkdir(parents=True)
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin",
               "ITERVOX_ROUTE_SOURCE_AUTHORITY": json.dumps(self.authority),
               "ITERVOX_ROUTE_KEY": "nova-owner", "ITERVOX_ROUTE_ISSUE_ID": UID,
               "ITERVOX_ROUTE_TEAM_ID": TEAM, "ITERVOX_ROUTE_PROJECT_ID": self.route["project_id"],
               "ITERVOX_ROUTE_REPOSITORY": self.route["clone_url"], "ITERVOX_ROUTE_BASE": "develop",
               "ITERVOX_ROUTE_ROOT": str(self.workroot), "ITERVOX_ROUTE_STAGING": str(self.stage),
               "ITERVOX_ROUTE_ISSUE_ROOT": str(issue_root), "ITERVOX_ROUTE_RUN_ID": "run-nova",
               "ITERVOX_ROUTE_BRANCH": self.record["branch_name"]}
        code = "import runpy,sys; m=runpy.run_path(sys.argv[1]); m['verify_owner_original'](m['ROUTE'], m['ROUTE']['source_authority'])"
        return subprocess.run(["/usr/bin/python3", "-I", "-c", code, str(self.local / "opencode")],
                              cwd=work, env=env, text=True, capture_output=True, timeout=10)

    def publisher_module(self):
        module = runpy.run_path(str(self.publisher / "finish-document"))
        globals_ = module["register_public_original"].__globals__
        receipts = self.root / "receipts"; receipts.mkdir(mode=0o700)
        patcher = patch.dict(globals_, state=self.state, svc=self.service,
                             pub={"RECEIPTS": receipts})
        patcher.__enter__(); self.addCleanup(patcher.__exit__, None, None, None)
        return module

    def test_launcher_binding_publisher_watcher_profile_and_revoke(self):
        result = self.launcher_verifies()
        self.assertEqual(result.returncode, 0, result.stderr)
        module = self.publisher_module()
        selected = module["register_public_original"](self.record_path)
        self.assertEqual(selected, "original-" + UID)
        item = {"ID": UID, "Identifier": IDENTIFIER, "Description": "scope", "State": "In Review", "TeamID": TEAM,
                "TeamKey": "NOVA", "ProjectID": self.route["project_id"], "ProjectSlug": "nova"}
        self.assertEqual(module["enrolled_team"](selected), {"id": TEAM, "key": "NOVA"})
        run = {"Status": "succeeded", "publicationPending": {}, "evidencePending": None, "Kind": None}
        globals_ = module["ordinary_source_admission"].__globals__
        with patch.dict(globals_, pending=lambda _: False,
                        verify_public_stage=lambda selector, got_item, got_run: self.assertEqual((selector, got_item, got_run), (selected, item, run))):
            self.assertEqual(module["ordinary_source_admission"](item, run, "In Review"), ("public", selected))
        transport = module["public_transport"](selected, create_receipts=True)
        self.assertEqual((transport["REPO"], transport["PUBLIC_OWNER"]), (REPOSITORY, "synthetic"))
        self.assertEqual(runpy.run_path(str(self.publisher / "synthetic_owner.py"))["REPO_ID"], 9001)
        self.assertEqual(transport["BOUND_SOURCE"], (IDENTIFIER, self.record["branch_name"]))
        for branch in ("feature/other-1-delivery", self.record["branch_name"] + "-other"):
            with self.assertRaisesRegex(SystemExit, "publication branch differs"):
                transport["publish"](self.stage, branch, "a"*40, "b"*40, None, "c"*40,
                                     check_scope=lambda: self.fail("unexpected effect"))
        self.write_publisher_profile(enabled=False)
        with patch.dict(globals_, pending=lambda _: False):
            with self.assertRaises(SystemExit):
                module["ordinary_source_admission"](item, run, "In Review")
        with self.assertRaises(SystemExit):
            module["public_transport"](selected, create_receipts=True)

    def test_mismatched_repository_is_rejected_by_launcher_and_publisher(self):
        wrong = json.loads(json.dumps(self.record)); wrong["route"]["clone_url"] = "https://github.com/example/other.git"
        self.write_record(wrong)
        self.assertNotEqual(self.launcher_verifies().returncode, 0)
        module = self.publisher_module()
        with self.assertRaises(SystemExit):
            module["register_public_original"](self.record_path)


if __name__ == "__main__":
    unittest.main()
