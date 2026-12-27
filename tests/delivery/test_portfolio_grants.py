"""Standing permission and qualified activation are separate decisions."""

import hashlib
import json
import runpy
import unittest
from pathlib import Path
from uuid import uuid4

module = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "tools/delivery/runtime/verify-delivery")
)
authorized = module["authorized"]


class PortfolioGrants(unittest.TestCase):
    def setUp(self):
        self.project = str(uuid4())
        self.key = "route-" + uuid4().hex
        self.profile = "capability-" + uuid4().hex
        self.route = {
            "key": self.key,
            "project_id": self.project,
            "source_paths": ["docs/guide.md"],
        }
        self.grant = {
            "authorization": "Documentation",
            "protect_retained": True,
            "qualified_routes": {},
        }
        self.cfg = {
            "tracker": {"filter": [{"teams": ["Example"]}]},
            "workspace": {"repository_routes": []},
            "agent": {
                "profiles": {self.profile: {}},
                "fresh_launch_profiles": [self.profile],
                "fresh_launch_scope": {},
            },
        }
        self.policy = {
            "schema": "delivery-grants-v1",
            "projects": {self.project: self.grant},
            "private_packages": ["example"],
            "asset_directory": "assets",
            "runtime_uid": 1,
            "runtime_directory": "runtime",
            "tracker_filter": [{"teams": ["Example"]}],
        }

    def enroll(self):
        self.cfg["workspace"]["repository_routes"].append(self.route)
        self.cfg["agent"]["fresh_launch_scope"][self.key] = [self.profile]
        self.grant["qualified_routes"][self.key] = {
            "digest": hashlib.sha256(
                json.dumps(self.route, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "fresh_profiles": [self.profile],
        }

    def test_unfamiliar_project_retention_before_and_after_enrollment(self):
        self.assertEqual(authorized(self.cfg, self.policy), {self.project})
        self.enroll()
        self.assertEqual(authorized(self.cfg, self.policy), {self.project})

    def test_standing_authority_cannot_launch(self):
        self.cfg["workspace"]["repository_routes"].append(self.route)
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_pin_cannot_follow_changed_scope(self):
        self.enroll()
        self.route["source_paths"].append("src/file")
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_refuse_profile_drift(self):
        self.enroll()
        self.cfg["agent"]["fresh_launch_scope"][self.key] = []
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_missing_route_cannot_silently_pass_an_upgrade(self):
        self.enroll()
        self.cfg["workspace"]["repository_routes"].clear()
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_duplicate_binding(self):
        self.enroll()
        self.cfg["workspace"]["repository_routes"].append(self.route)
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_refuse_duplicate_policy_fields(self):
        with self.assertRaises(SystemExit):
            json.loads('{"routes":[],"routes":[]}', object_pairs_hook=module["unique"])

    def test_fresh_admission_profile_removed_from_profiles(self):
        self.enroll()
        self.cfg["agent"]["profiles"].pop(self.profile)
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_fresh_admission_profile_removed_from_fresh_launch_profiles(self):
        self.enroll()
        self.cfg["agent"]["fresh_launch_profiles"].remove(self.profile)
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)

    def test_second_project_coexists_and_cannot_claim_first_route_key(self):
        self.enroll()
        second_project = str(uuid4())
        self.policy["projects"][second_project] = {
            "authorization": "Documentation",
            "protect_retained": False,
            "qualified_routes": {},
        }
        self.assertEqual(authorized(self.cfg, self.policy), {self.project})
        self.policy["projects"][second_project]["qualified_routes"] = dict(
            self.grant["qualified_routes"]
        )
        with self.assertRaises(SystemExit):
            authorized(self.cfg, self.policy)
