"""CIX public scope, protected checks, and exact native reviewer identity."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from test_pilot_fixtures import with_archived_bindings

import test_anqr_owner as fixture

ROOT=Path(__file__).parent
REPO="cix-project/cix"
ISSUE="UIF-1647"
UID="0e5dd4f5-5779-402e-a5e3-f93adb963cd7"
PROJECT="9015ca89-b012-4b29-98f9-dbc17c9b8eb6"
BRANCH="feature/uif-1647-test"
SOURCE="rust/cix-native/Makefile"


class PublicForge(fixture.ScopedForge):
    locals().update({name:None for name in vars(fixture.ScopedForge) if name.startswith("test_")})
    def setUp(self):
        self.enterContext(patch.dict(fixture.__dict__,REPO=REPO,ISSUE=ISSUE,UID=UID,
                    PROJECT=PROJECT,BRANCH=BRANCH,SOURCE=SOURCE))
        super().setUp()
        self.owner=runpy.run_path(str(ROOT/"cix_owner.py"))
        self.check_results=[dict(name=name,id=i,head_sha=self.head,app={"id":15368},status="completed",conclusion="success")
                            for i,name in enumerate(sorted(self.owner["CHECKS"]),1)]
        self.threads=[dict(isResolved=True)]
        self.approval_blobs=deepcopy(self.owner["ACTIVATION_BLOBS"])
        self.rules=[
            {"type":"non_fast_forward"},{"type":"deletion"},
            {"type":"required_status_checks","parameters":{"strict_required_status_checks_policy":True,
             "required_status_checks":[dict(context=n,integration_id=15368) for n in self.owner["CHECKS"]]}},
            {"type":"pull_request","parameters":{"required_review_thread_resolution":True,
              "required_approving_review_count":0,"allowed_merge_methods":["merge"]}}]
        self.rules.append(deepcopy(self.rules[-1]))
    def make_transport(self,pub):
        return pub.__globals__["public_transport"]("cix-public",create_receipts=True)
    def run_fake(self,*args,**kw):
        if args[0]=="gh":
            self.assertEqual(args[1:3],("pr","checks"))
            self.assertIn(REPO,args)
            self.assertIn("--watch",args)
            return b""
        return super().run_fake(*args,**kw)
    def api(self,endpoint,*args,**kw):
        root="repos/"+REPO
        if endpoint==root:
            return {"full_name":REPO,"id":1404986815,"private":False,"owner":{"login":"cix-project"},
                    "permissions":{"push":True},"delete_branch_on_merge":False,"allow_merge_commit":True}
        if endpoint==root+"/branches/develop":
            return {"name":"develop","protected":True,"commit":{"sha":self.git("--git-dir="+str(self.remote),"rev-parse","develop")}}
        if endpoint.startswith(root+"/compare/"+self.owner["ACTIVATION"]):
            return {"merge_base_commit":{"sha":self.owner["ACTIVATION"]}}
        if endpoint.startswith(root+"/contents/"):
            name=endpoint[len(root+"/contents/"):].split("?")[0]
            return {"sha":self.approval_blobs[name]}
        if endpoint==root+"/actions/variables/CIX_DEVELOPMENT_APPROVED":return {"value":"true"}
        if endpoint==root+"/commits/"+self.head+"/check-runs?per_page=100":
            return {"total_count":len(self.check_results),"check_runs":deepcopy(self.check_results)}
        if endpoint=="graphql":
            return {"data":{"node":{"headRefOid":self.head,"mergeStateStatus":"CLEAN",
                                    "reviewThreads":{"totalCount":len(self.threads),"nodes":self.threads}}}}
        if endpoint==root+"/pulls" and "GET" in args:
            self.assertIn("head=cix-project:"+self.public,args)
        return super().api(endpoint,*args,**kw)

    def human_merge(self):
        merge=self.git("--git-dir="+str(self.remote),"commit-tree",self.tree,"-p",self.base,"-p",self.head,"-m","human merge")
        self.git("--git-dir="+str(self.remote),"update-ref","refs/heads/develop",merge,self.base)
        self.pr.update(state="closed",merged_at="now",merge_commit_sha=merge)
        return merge
    def test_exact_protected_public_forge_and_scoped_linear_settlement(self):
        outcome=self.finish()
        self.assertEqual(outcome["action"],"awaiting human merge")
        self.assertEqual(self.effects,["push","create"])
        self.assertEqual(self.linear_effects,[])
        self.assertEqual(self.finish()["action"],"awaiting human merge")
        merge=self.human_merge()
        outcome=self.finish()
        self.assertEqual(outcome["state"],"Done")
        self.assertEqual(outcome["merge"],merge)
        self.assertEqual(self.effects,["push","create"])
        self.assertEqual(self.linear_effects,["attach","done"])
        self.assertFalse((self.transport["RECEIPTS"]/"merge-17.json").exists())
    def test_CIX_blank_cache_exact_slug_live_UUID_and_original(self):
        result=self.finish(cache_missing=True,project_slug="36ab0f59f007")
        self.assertEqual(result["action"],"awaiting human merge")
        self.human_merge()
        result=self.finish(cache_missing=True,project_slug="36ab0f59f007")
        self.assertEqual(result["state"],"Done")
        self.assertEqual(self.effects,["push","create"])
        self.assertEqual(self.linear_effects,["attach","done"])

    def test_CIX_blank_cache_wrong_live_UUID_refuses_effects(self):
        with self.assertRaisesRegex(SystemExit,"current ownership or scope"):
            self.finish(cache_missing=True,project_slug="36ab0f59f007",wrong_project=True)
        self.assertEqual(self.effects,[])
        self.assertEqual(self.linear_effects,[])

    def test_required_check_failure_cannot_merge(self):
        self.check_results[0]["conclusion"]="failure"
        with self.assertRaisesRegex(SystemExit,"required checks not all passed"):self.dispatch()
        self.assertEqual(self.effects,["push","create"])
    def test_wrong_check_app_cannot_merge(self):
        self.check_results[0]["app"]["id"]=11
        with self.assertRaisesRegex(SystemExit,"required checks not all passed"):self.dispatch()
        self.assertEqual(self.effects,["push","create"])
    def test_unresolved_review_threads_cannot_merge(self):
        self.threads[0]["isResolved"]=False
        with self.assertRaisesRegex(SystemExit,"review threads"):self.dispatch()
        self.assertEqual(self.effects,["push","create"])
    def test_prior_human_path_touch_then_revert_cannot_downgrade(self):
        first=self.head
        (self.repo/SOURCE).write_text("prior\n")
        self.work("commit","-am",ISSUE+" Revert fixture Makefile")
        second=self.work("rev-parse","HEAD")
        (self.repo/"README.md").write_text("final ordinary scoped source\n")
        self.work("add","README.md");self.work("commit","-m",ISSUE+" Update related files")
        third=self.work("rev-parse","HEAD")
        self.git("--git-dir="+str(self.stage),"fetch",str(self.repo),third)
        m=self.module["cix_human_merge"];g=m.__globals__
        stage=dict(issue_id=UID,identifier=ISSUE,run_id="run-a",branch=BRANCH,paths=["README.md"],base=self.base,stage=str(self.stage))
        run=dict(runID="run-a",branchName=BRANCH,nativePreparedRebase=True,repositoryRoute={})
        with patch.dict(g,state=self.temp,prepared_linear_chain=lambda *_:[first,second,third],pub={"run":self.real_run}):
            self.assertTrue(m(dict(ID=UID,Identifier=ISSUE),run,stage))

    def test_exact_prepared_append_chain_requires_original_parent_and_checks(self):
        self.assertTrue(self.dispatch()["awaiting_human_merge"])
        old=self.head
        (self.repo/SOURCE).write_text("corrected fixture\n")
        self.work("commit","-am",ISSUE+" Update related files")
        self.head=self.work("rev-parse","HEAD");self.tree=self.work("rev-parse","HEAD^{tree}")
        self.work("push",str(self.remote),"HEAD:refs/heads/"+self.public)
        self.pr["head"]["sha"]=self.head
        for check in self.check_results:check["head_sha"]=self.head
        destination = self.owner["destination_bound"]
        arguments = dict(issue=ISSUE, paths_scope=(SOURCE,))
        self.assertEqual(destination(self.api,"before",17,self.public,self.base,self.head,"-",self.tree,
                                     append_parent=old,**arguments)["tree"],self.tree)
        with self.assertRaises(SystemExit):destination(self.api,"before",17,self.public,self.base,self.head,"-",self.tree,**arguments)
        with self.assertRaises(SystemExit):destination(self.api,"before",17,self.public,self.base,self.head,"-",self.tree,
                                                       append_parent=self.base,**arguments)
        self.assertNotIn("merge",self.effects)

    def test_unaccepted_activation_cannot_send(self):
        self.approval_blobs["docs/activation.md"]="f"*40
        with self.assertRaisesRegex(SystemExit,"owner record changed"):self.dispatch()
        self.assertEqual(self.effects,[])
    def test_changed_base_requires_new_independent_review_without_rebase(self):
        self.work("switch","develop")
        (self.repo/"other").write_text("concurrent\n")
        self.work("add",".");self.work("commit","-m","other")
        self.work("push",str(self.remote),"develop")
        with self.assertRaisesRegex(SystemExit,"independently reviewed source base advanced"):self.dispatch()
        self.assertEqual(self.effects,[])


class IndependentOriginal(unittest.TestCase):
    def test_transition_blank_cache_CIX_exact_known_slug_only(self):
        m=with_archived_bindings(runpy.run_path(str(ROOT/"finish-document")))
        selected=m["cix_selected"]
        item=dict(ID=UID,Identifier=ISSUE,ProjectID="",ProjectSlug="36ab0f59f007")
        self.assertTrue(selected(item))
        for fields in (dict(ProjectID="wrong"),dict(ProjectID=None),dict(ProjectSlug="d89f5658aa84"),
                       dict(ProjectSlug="wrong"),dict(ID="wrong"),dict(Identifier="wrong")):
            with self.subTest(fields=fields):self.assertFalse(selected(dict(item,**fields)))
        self.assertTrue(selected(dict(item,ProjectID=PROJECT)))
        self.assertFalse(m["cached_public_project"]("offmenu",item,PROJECT))

    def test_verdict_without_exact_review_head_is_not_authority(self):
        m=with_archived_bindings(runpy.run_path(str(ROOT/"finish-document")))
        verify=m["verify_cix_review"]
        item=dict(ID=UID,Identifier=ISSUE)
        run=dict(Identifier=ISSUE,runID="run-impl",agentSessionID="writer",FinishedAt="01",Kind="",Status="succeeded")
        staged=dict(head="a"*40,tree="b"*40,branch=BRANCH)
        stage="review:cix-reviewer"
        claim=dict(profile="provider",role_profile="cix-reviewer",run_id="run-review",session="reviewer")
        reviewer=dict(Identifier=ISSUE,Kind="reviewer",FinishedAt="02",Status="succeeded",reviewVerdict="approve",
                      reviewedHead=staged["head"],reviewedTree=staged["tree"],nativeOriginalRunID="run-review",
                      nativeProviderProfile="provider",profileName="cix-reviewer",agentSessionID="reviewer",
                      branchName=BRANCH,runID="run-review",nativeClaimStage=stage,repositoryRoute={})
        with patch.dict(verify.__globals__,verify_public_stage=lambda *_:staged,read=lambda _:[run,reviewer],
                        private_original=lambda _ :dict(route={"reviewer_profile":"cix-reviewer"},native_stages={stage:claim}),native_route_history=lambda *a,**kw:None):
            self.assertEqual(verify(item,run),"run-review")
            for field,value in (("reviewedHead","wrong"),("reviewedTree","wrong"),("reviewVerdict","block"),("agentSessionID","writer"),("nativeClaimStage","review:wrong"),("profileName","wrong")):
                with patch.dict(reviewer,{field:value}),self.assertRaisesRegex(SystemExit,"not bound"):
                    verify(item,run)
