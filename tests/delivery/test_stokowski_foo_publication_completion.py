from dataclasses import asdict
import unittest
from unittest.mock import AsyncMock

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_foo_publication_completion import observe_publication_completion


class PublicationCompletion(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f = Fixture()
        f.setup(self)
        self.proof = f.proof
        b = self.proof.candidate.binding
        self.operation = '2' * 32
        self.canonical = {'binding': asdict(b), 'pr': {'state': 'MERGED', 'number': 12,
            'url': f'https://github.com/{b.repo}/pull/12', 'mergedAt': '2026-12-12T00:00:00Z',
            'headRefOid': b.candidate, 'baseRefName': b.base, 'headRefName': b.branch,
            'headRepository': {'nameWithOwner': b.repo}, 'mergeCommit': {'oid': 'a' * 40}}}
        self.deployment = {'installation_sha256': self.proof.installation_sha256,
            'release_sha256': '4' * 64, 'source_commit': 'a' * 40, 'verification_sha256': '5' * 64}
        self.probe = {'schema': 'uif.native-issue-readback/1', 'issue_id': b.issue_id,
            'candidate': b.candidate, 'source_commit': 'a' * 40, 'outcome': 'passed',
            'model_calls': 0, 'live_effects': False, 'receipt_sha256': '6' * 64,
            'deployment_sha256': digest(self.deployment)}
        self.read = AsyncMock(return_value=(self.operation, self.canonical))
        self.deploy = AsyncMock(return_value=self.deployment)
        self.probe_read = AsyncMock(return_value=self.probe)

    async def observe(self):
        return await observe_publication_completion(self.proof, read_publication=self.read,
            read_deployment=self.deploy, read_probe=self.probe_read)

    async def test_exact_release_evidence_does_not_assert_linear_done(self):
        proof = await self.observe()
        self.assertEqual(proof['publication_operation'], self.operation)
        self.assertNotIn('terminal_receipt', proof)
        self.assertEqual(proof['publish_attempt'], self.proof.claim.attempt_id)
        self.assertEqual(self.deploy.await_count, 2)

    async def test_another_release_or_changed_probe_refuses(self):
        self.deploy.return_value = {**self.deployment, 'source_commit': 'b' * 40}
        with self.assertRaisesRegex(Hold, 'deployment'):
            await self.observe()
        self.deploy.return_value = self.deployment
        self.probe_read.side_effect = [self.probe, {**self.probe, 'receipt_sha256': '7' * 64}]
        with self.assertRaisesRegex(Hold, 'changed'):
            await self.observe()

    async def test_different_or_unmerged_candidate_cannot_complete(self):
        self.read.return_value = (self.operation, {**self.canonical,
            'pr': {**self.canonical['pr'], 'state': 'OPEN'}})
        with self.assertRaisesRegex(Hold, 'canonical'):
            await self.observe()
