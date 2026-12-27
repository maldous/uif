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

if __name__ == "__main__": unittest.main()
