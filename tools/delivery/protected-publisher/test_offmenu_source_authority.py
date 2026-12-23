from copy import deepcopy
import unittest
from offmenu_source_authority import OWNER, TEAM, PROJECT, REPO, URL, fingerprint, project_original

class OffMenuGenericAuthorityTest(unittest.TestCase):
    def setUp(self):
        # This is deliberately not either historical pilot. Exact fixtures
        # test the existing native owner authority rather than create consent.
        self.uid = 'aaaabbbb-cccc-4ddd-8eee-ffffffffffff'
        self.key = 'UIF-9001'
        self.allowed = ['apps/web/src/fixture.js','tests/web/fixture.test.mjs']
        self.authority = dict(owner_id=OWNER, issue_id=self.uid, team_id=TEAM, project_id=PROJECT,
                              repository=URL, public=True, ordinary_source=True,
                              description_sha256='a'*64, paths=self.allowed[:])
        self.original = dict(issue_id=self.uid,identifier=self.key,branch_name='feature/uif-9001-owned',
                             route=dict(key='offmenu',team_id=TEAM,project_id=PROJECT,source_owner_id=OWNER,
                             clone_url=URL,base_branch='develop',reviewer_profile='offmenu-reviewer',
                             source_roots=['apps/web/src','tests/web'],owner_validation_root='/fixture/private/validation',
                             staging_url='/fixture/offmenu/outgoing.git'),source_authority=deepcopy(self.authority),
                             native_launch={'run_id':'run-'+'c'*16})
        self.stage = dict(issue_id=self.uid,identifier=self.key,branch='feature/uif-9001-owned',
                          route_key='offmenu',repository=REPO,stage='/fixture/offmenu/outgoing.git',run_id='run-'+'c'*16,base='1'*40,
                          head='2'*40,tree='3'*40,handoff_sha256='4'*64,paths=[self.allowed[1]],
                          public_branch='feature/uif-9001-'+'2'*12)
    def test_original_scope_subset_retained_even_when_fresh_covers_more(self):
        fresh=deepcopy(self.authority);fresh['paths']+=['tests/web/second.test.mjs']
        got=project_original(self.stage,self.original,fresh)
        self.assertEqual(got['paths'],[self.allowed[1]])
        self.assertEqual(got['source_authority'],self.authority)
        self.assertEqual(got['source_authority_sha256'],fingerprint(self.authority))
        self.assertEqual(project_original(self.stage,self.original,self.authority),got)
    def test_missing_or_changed_fresh_authority_never_admitted(self):
        for updates in ({'owner_id':'foreign'},{'description_sha256':'b'*64},{'paths':[self.allowed[1]]},
                        {'public':False},{'ordinary_source':False},{'roots':['apps/web/src']},
                        {'repository':'https://github.com/cix-project/cix-operations.git'}, {'evidence_only':True}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                project_original(self.stage,self.original,dict(self.authority,**updates))
        with self.assertRaises(ValueError):project_original(self.stage,self.original,None)
    def test_scope_cannot_be_expanded_by_stage_or_fresh_read(self):
        fresh=deepcopy(self.authority);fresh['paths']+=['tests/web/second.test.mjs']
        with self.assertRaises(ValueError):project_original(dict(self.stage,paths=[fresh['paths'][-1]]),self.original,fresh)
        for path in ('apps/web/src/config/fixture.js','tests/web/../edge/fixture.test.mjs','scripts/deploy-prod.mjs',
                     'apps/web/src/AGENTS.md','apps/web/src/package.json','tests/web/fixture.config.js','docs/hidden.md','apps/web/src/credentials.json'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                a=dict(self.authority,paths=[path]);b=dict(self.original,source_authority=a)
                project_original(dict(self.stage,paths=[path]),b,a)
    def test_foreign_route_or_original_stage_refused(self):
        for kwargs in ({'route_key':'cix-public'},{'repository':'maldous/uif'},{'branch':'feature/uif-2-foreign'},
                       {'issue_id':'aaaabbbb-cccc-4ddd-8eee-aaaaaaaaaaaa'}, {'run_id':'foreign'},
                       {'public_branch':'feature/uif-9001-'+'3'*12},{'tree':'unknown'},{'stage':'/fixture/foreign/outgoing.git'},{'run_id':'run-'+'d'*16}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                project_original(dict(self.stage,**kwargs),self.original,self.authority)
        for kwargs in ({'reviewer_profile':'cix-reviewer'},{'source_owner_id':'foreign'}, {'issue_ids':[self.uid]},
                       {'source_roots':['apps/web/src']},{'source_evidence_only':True},{'owner_validation_root':''}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                project_original(self.stage,dict(self.original,route=dict(self.original['route'],**kwargs)),self.authority)

if __name__=='__main__':unittest.main()
