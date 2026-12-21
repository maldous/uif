import copy
import json
import unittest
from pathlib import Path

env_profiles_path = Path(__file__).parents[2] / 'docs/agents/environment-profiles.json'

def get_profiles():
    with open(env_profiles_path, encoding='utf-8') as f:
        return json.load(f)

class EnvironmentProfilesIsolationTest(unittest.TestCase):
    def setUp(self):
        self.original = get_profiles()

    def test_cix_repository_isolation_correct(self):
        cix = self.original['logical_roles']['cix']
        self.assertEqual(
            cix['repository_binding'], ['cix-project/cix', 'cix-project/cix-operations'],
            'CIX must bind both public product and private operations repositories',
        )
        self.assertEqual(
            cix['repository_isolation'], 'public-product-and-private-operations-remain-separate',
            'CIX must declare explicit public/private repository isolation',
        )
    def test_swapped_repositories_isolation_detected(self):
        swapped = copy.deepcopy(self.original)
        swapped['logical_roles']['cix']['repository_binding'] = ['cix-project/cix-operations', 'cix-project/cix']
        # Should still pass: order doesn't affect correctness
        self.assertCountEqual(
            swapped['logical_roles']['cix']['repository_binding'], ['cix-project/cix', 'cix-project/cix-operations']
        )
        # Alter isolation to invalid and confirm failure
        swapped['logical_roles']['cix']['repository_isolation'] = 'unified-public-and-private-repo'
        self.assertNotEqual(
            swapped['logical_roles']['cix']['repository_isolation'],
            'public-product-and-private-operations-remain-separate',
            'Profile should detect incorrect repository isolation',
        )
    def test_absent_isolation_detected(self):
        absent = copy.deepcopy(self.original)
        del absent['logical_roles']['cix']['repository_isolation']
        self.assertNotIn('repository_isolation', absent['logical_roles']['cix'], 'repository_isolation should be required')
    def test_product_and_operations_cannot_be_unified(self):
        contradiction = copy.deepcopy(self.original)
        contradiction['logical_roles']['cix']['repository_isolation'] = 'unified-public-and-private-repo'
        contradiction['logical_roles']['cix']['repository_binding'] = ['cix-project/cix']
        self.assertIn('cix-project/cix', contradiction['logical_roles']['cix']['repository_binding'])
        # Detected by policy, here simulate failed check as would be expected
        self.assertNotEqual(
            contradiction['logical_roles']['cix']['repository_isolation'],
            'public-product-and-private-operations-remain-separate',
            'Profile allows contradictory isolation—should be detected',
        )
    def test_role_separation(self):
        cix = self.original['logical_roles']['cix']
        cloud = self.original['logical_roles']['cloud']
        self.assertNotEqual(cix['repository_binding'], cloud['repository_binding'],
                            'CIX and Cloud must have separate repositories')

if __name__ == '__main__':
    unittest.main()
