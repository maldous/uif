"""Check the tracked role contract, independently of runtime enforcement."""

import copy
import json
import unittest
from pathlib import Path

PROFILES = Path(__file__).parents[2] / "docs/agents/environment-profiles.json"


class EnvironmentProfilesIsolationTest(unittest.TestCase):
    def setUp(self):
        self.roles = json.loads(PROFILES.read_text(encoding="utf-8"))["logical_roles"]

    def assert_isolated(self, roles):
        cix = roles["cix"]
        self.assertEqual(
            cix.get("repository_binding"),
            ["cix-project/cix", "cix-project/cix-operations"],
        )
        self.assertEqual(
            cix.get("repository_isolation"),
            "public-product-and-private-operations-remain-separate",
        )
        for name, role in roles.items():
            if name != "cix":
                for repository in cix["repository_binding"]:
                    self.assertNotIn(repository, role["repository_binding"], name)

    def test_tracked_profiles(self):
        self.assert_isolated(self.roles)

    def test_rejects_invalid_profiles(self):
        for fault in ("absent", "swapped", "unified", "shared"):
            with self.subTest(fault=fault):
                roles = copy.deepcopy(self.roles)
                cix = roles["cix"]
                if fault == "absent":
                    del cix["repository_isolation"]
                elif fault == "swapped":
                    cix["repository_binding"].reverse()
                elif fault == "unified":
                    cix["repository_isolation"] = "unified"
                else:
                    roles["cloud"]["repository_binding"] = cix["repository_binding"]
                with self.assertRaises(AssertionError):
                    self.assert_isolated(roles)


if __name__ == "__main__":
    unittest.main()
