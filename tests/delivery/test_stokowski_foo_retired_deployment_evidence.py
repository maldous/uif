from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.handoff_store import Hold, digest
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal
from uif.stokowski_foo_retired_deployment_evidence import bind_foo_retired_deployment_evidence


class RetiredDeploymentEvidenceTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.o = NativeTerminalOriginal('UIF', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'UIF-722', 1,
            'a'*64, 'maldous/uif', 'b'*40, 'publish-original', 'c'*64, 'd'*64, 'report', 'Done')
        o = self.o
        self.merge = 'e'*40
        self.canonical = {'binding': {'issue_id': o.issue_id, 'scope_sha256':o.scope_sha256, 'repo':o.repository,
            'base':'develop', 'candidate':o.candidate, 'run':o.run, 'branch':'stokowski/selected'},
            'pr':{'number':42,'url':'https://github.com/maldous/uif/pull/42','state':'MERGED',
                  'mergedAt':'date','headRefOid':o.candidate,'headRefName':'stokowski/selected',
                  'baseRefName':'develop','headRepository':{'nameWithOwner':o.repository},
                  'mergeCommit':{'oid':self.merge}}}
        self.deployment = {'installation_sha256':'a'*64,'release_sha256':'b'*64,'source_commit':self.merge,
                           'verification_sha256':'d'*64}
        self.probe = {'schema':'uif.native-issue-readback/1','issue_id':o.issue_id,'candidate':o.candidate,
                      'source_commit':self.merge,'outcome':'passed','model_calls':0,'live_effects':False,
                      'receipt_sha256':'f'*64,'deployment_sha256':digest(self.deployment)}
        self.canonical_read = AsyncMock(return_value=self.canonical)
        self.deployment_read = AsyncMock(return_value=self.deployment)
        self.probe_read = AsyncMock(return_value=self.probe)
        self.read = bind_foo_retired_deployment_evidence(observe_canonical=self.canonical_read,
            observe_deployment=self.deployment_read, read_qualified_probe=self.probe_read)

    async def test_brackets_original_qualified_probe_with_exact_merged_identity(self):
        got = await self.read(self.o)
        self.assertTrue(got['acceptance']['accepted'])
        self.assertEqual(got['acceptance']['candidate'],self.o.candidate)
        self.assertEqual(self.canonical_read.await_count,2)
        self.assertEqual(self.deployment_read.await_count,2)
        self.probe_read.assert_awaited_once_with(self.o,self.deployment)

    async def test_cannot_use_probe_from_other_release_or_confuse_it_with_new_run(self):
        self.probe_read.return_value = self.probe | {'deployment_sha256':'9'*64}
        with self.assertRaisesRegex(Hold, 'deployment_probe'):
            await self.read(self.o)
        self.probe_read.return_value = self.probe
        self.deployment_read.side_effect = [self.deployment,self.deployment | {'release_sha256':'9'*64}]
        with self.assertRaisesRegex(Hold, 'deployment_changed'):
            await self.read(self.o)
