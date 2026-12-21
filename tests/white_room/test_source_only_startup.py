import unittest
from datetime import datetime, timezone
import json
from pathlib import Path

from tools.white_room.check import digest, evaluate

NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
STAMP = NOW.isoformat()

class TestSourceOnlyStartup(unittest.TestCase):
    def setUp(self):
        self.contract = {
            'version': 1,
            'projects': {'uif': {'repository': 'maldous/uif', 'discovery_complete': {'foo': True, 'cloud': True}}},
            'requirements': [
                {'id': 'github', 'profiles': ['cloud'], 'projects': ['uif'], 'expected': {'repository': 'maldous/uif'}, 'max_age_seconds': 300},
            ]
        }
        self.evidence = {
            'version': 1,
            'contract_sha256': digest(self.contract),
            'project': 'uif',
            'profile': 'cloud',
            'observations': [
                {'id': 'github', 'state': 'compliant', 'actual': {'repository': 'maldous/uif'}, 'source': 'synthetic:github', 'observed_at': STAMP}
            ],
            'recovery': {
                'repository': 'maldous/uif',
                'accepted_commit': 'a' * 40,
                'selected_commit': 'a' * 40,
                'issue': 'UIF-1511',
                'owner': 'test-user',
                'ownership_epoch': 1,
                'authoritative_owner': 'test-user',
                'authoritative_epoch': 1,
                'remote_read_at': STAMP,
                'ownership_expires_at': '2026-11-09T12:05:00+00:00',
                'workspace_isolated': True,
                'recoverable_work_preserved': True,
                'pending_operations': [],
                'checkpoint': {'disposition': 'none', 'absence_verified': True},
                'previous_owner_fenced': True,
                'superseded': False,
                'published_checkpoint': {
                    'remote_verified': True,
                    'commit': 'a' * 40,
                    'source': 'synthetic:remote',
                    'repository': 'maldous/uif',
                    'issue': 'UIF-1511',
                    'owner': 'test-user',
                    'ownership_epoch': 1,
                    'observed_at': STAMP
                }
            }
        }

    def run_check(self):
        return evaluate(self.contract, self.evidence, self.evidence['profile'], 'uif', NOW)

    def test_source_only_startup(self):
        result = self.run_check()
        self.assertTrue(result['preflight_passed'])
        self.assertFalse(result['execution_authorized'])
        self.assertFalse(result['runtime_readiness_verified'])

if __name__ == '__main__':
    unittest.main()