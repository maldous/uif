from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import test_stokowski_foo_plan_adoption as adoption
from uif.handoff_store import Hold, wire
from uif import stokowski_foo_successor_plans as plans


class SuccessorPlanTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.case = a = adoption.Adoption()
        self.addCleanup(a.doCleanups)
        a.setUp()
        self.hint = a.fixture.hint
        self.name = 'approved-'+a.subject+'.json'
        self.enterContext(patch.object(plans,'protected_record',side_effect=a.read))
        self.pairs = self.enterContext(patch.object(plans,'_paired_names',return_value=(self.name,)))
        self.read = plans.bind_foo_successor_plans(installation_sha256=a.config.installation_sha256,
            release_sha256=a.config.release_sha256, workspace_root=a.config.workspace_root,
            roots=dict(plans=a.config.plan_records,heads=a.config.plan_heads,stage=a.config.stage_policies),
            approval_root=a.plan_root,stage_approval_root=a.stage_root,observe_source=a.fixture.source)

    async def test_actual_adoption_prefix_then_complete(self):
        a = self.case
        self.assertEqual(self.read(),())
        a.fail_leaf = 'head-'+self.hint.issue_id+'.json'
        with self.assertRaises(OSError):
            await a.adopt('3'*64,self.hint)
        row, = self.read()
        self.assertEqual([k for k,_,_ in row.files],['plans','heads','stage'])
        self.assertEqual(row.operation_id,a.fixture.approved.grant.attempt_id)
        self.assertEqual(row.grant_sha256,a.stage['entries'][0]['author_grant_sha256'])
        await a.adopt('3'*64,self.hint)
        prior = dict(a.files)
        result, = self.read()
        self.assertEqual(len(result.files),4)
        self.assertEqual(prior,a.files)

    async def test_mixed_or_missing_head_refuses(self):
        a = self.case
        await a.adopt('3'*64,self.hint)
        head = a.config.plan_heads/(self.hint.issue_id+'.json')
        a.files[head] = wire(dict(changed=True))
        with self.assertRaisesRegex(Hold,'output'):
            self.read()
        del a.files[head]
        with self.assertRaisesRegex(Hold,'output'):
            self.read()

    async def test_bad_stage_grant_or_owner_refuses(self):
        a = self.case
        a.put_approval(a.stage_root,a.stage,release_sha256='d'*64)
        with self.assertRaisesRegex(Hold,'approval'):
            self.read()
        a.stage['entries'][0]['author_grant_sha256'] = 'e'*64
        a.put_approval(a.stage_root,a.stage)
        with self.assertRaisesRegex(Hold,'stage'):
            self.read()

    async def test_pair_lost_after_first_observation(self):
        await self.case.adopt('3'*64,self.hint)
        self.pairs.side_effect = [(self.name,),()]
        with self.assertRaisesRegex(Hold,'changed'):
            self.read()

    async def test_no_approval_pair_grants_nothing(self):
        self.pairs.return_value = ()
        self.assertEqual(self.read(),())
