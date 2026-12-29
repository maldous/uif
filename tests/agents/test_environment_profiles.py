"""Check the tracked role contract, independently of runtime enforcement."""

import json
import unittest
from pathlib import Path

PROFILES = Path(__file__).parents[2] / "docs/agents/environment-profiles.json"


class EnvironmentProfilesIsolationTest(unittest.TestCase):
    def setUp(self):
        self.roles = json.loads(PROFILES.read_text(encoding="utf-8"))["logical_roles"]

    def test_every_repository_has_one_owner(self):
        repositories = [
            repository
            for role in self.roles.values()
            for repository in role["repository_binding"]
        ]
        self.assertTrue(repositories)
        self.assertEqual(len(repositories), len(set(repositories)))

    def test_existing_source_assignments_remain_distinct(self):
        self.assertCountEqual(self.roles["uif"]["repository_binding"], ["maldous/uif", "maldous/uif-mcp"])
        self.assertCountEqual(
            self.roles["cix"]["repository_binding"],
            ["cix-project/cix", "cix-project/cix-operations"],
        )


if __name__ == "__main__":
    unittest.main()
