"""Exact sibling owner transport, disposable forge Git and existing custody."""
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from custody_receiver import Authority, Receiver
from test_pilot_fixtures import with_archived_bindings

ROOT=Path(__file__).parent
REPO="maldous/anqr-v3"
PROJECT="e780fce4-7412-4060-90bc-68b1fc000502"
ISSUE="UIF-1646"
UID="5f8ec101-755a-41ae-b9ec-162d1a099c19"
BRANCH="feature/uif-1646-test"
SOURCE="src/capabilities/distribution/mcpdelivery.ts"
REPO_ID=1355302295
PROJECT_SLUG="d89f5658aa84"
_DEFAULT_ASSIGNEE=object()


class ScopedForge(unittest.TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.module=with_archived_bindings(runpy.run_path(str(ROOT/"finish-document")))
        pub=self.module["anqr_transport"]
        self.enterContext(patch.dict(pub.__globals__,pub={"RECEIPTS":self.temp/"receipts"}))
        (self.temp/"receipts").mkdir(mode=0o700)
        self.transport=self.make_transport(pub)
        self.real_run=self.transport["run"]
        self.env={"PATH":"/usr/bin:/bin","HOME":str(self.temp),"GIT_CONFIG_NOSYSTEM":"1",
                  "GIT_CONFIG_GLOBAL":"/dev/null","GIT_ALLOW_PROTOCOL":"file"}
        self.repo=self.temp/"work"
        self.remote=self.temp/"remote.git"
        self.stage=self.temp/"stage.git"
        self.git("init","-b","develop",str(self.repo))
        self.git("init","--bare",str(self.remote))
        target=self.repo/SOURCE;target.parent.mkdir(parents=True);target.write_text("prior\n")
        self.work("add",".");self.work("commit","-m","base")
        self.base=self.work("rev-parse","HEAD")
        self.work("push",str(self.remote),"develop")
        self.work("switch","-c",BRANCH)
        target.write_text("candidate\n");self.work("commit","-am",ISSUE+" Update related files")
        self.head=self.work("rev-parse","HEAD")
        self.tree=self.work("rev-parse","HEAD^{tree}")
        self.git("clone","--bare",str(self.repo),str(self.stage))
        self.public="feature/"+ISSUE.lower()+"-"+self.head[:12]
        self.pr=None;self.effects=[];self.fault=None;self.rules=[];self.now=0
        self.authority=Authority(self.temp/"receipts",clock=lambda:self.now,boot_id="test")
        self.receiver=Receiver(self.authority,self.authority.acquire("publisher-A",eligible=True,ttl_seconds=1))
        self.enterContext(patch.dict(self.transport,api=self.api,run=self.run_fake,verify_tree=self.check_tree))

    def make_transport(self,pub):
        return self.module["public_transport"](next(k for k,v in self.module["_REGISTERED_SOURCES"].items() if v[0]==ISSUE),create_receipts=True)

    def git(self,*args):
        return self.real_run("git","-c","user.name=Test","-c","user.email=test@example.invalid",*args,env=self.env).decode().strip()
    def work(self,*args):
        return self.git("-C",str(self.repo),*args)
    def run_fake(self,*args,**kw):
        assert args[0]=="git", args
        if "push" in args:
            self.effects.append("push")
        env=dict(self.env)
        if "GIT_ALTERNATE_OBJECT_DIRECTORIES" in kw.get("env",{}):
            env["GIT_ALTERNATE_OBJECT_DIRECTORIES"]=kw["env"]["GIT_ALTERNATE_OBJECT_DIRECTORIES"]
        return self.real_run(*(str(self.remote) if x=="https://github.com/"+REPO+".git" else x for x in args),env=env)
    def check_tree(self,git,base,head):
        self.assertEqual(git("rev-parse",head+"^").decode().strip(),base)
        return git("rev-parse",head+"^{tree}").decode().strip()
    def api(self,endpoint,*args,**kw):
        if endpoint=="user":return {"id":42,"login":"maldous"}
        root="repos/"+REPO
        if endpoint==root:
            return {"full_name":REPO,"id":REPO_ID,"private":False,"owner":{"login":"maldous"},
                    "permissions":{"push":True},"delete_branch_on_merge":False,"allow_merge_commit":True}
        if endpoint==root+"/rules/branches/develop":return deepcopy(self.rules)
        if endpoint==root+"/branches/develop":return {"name":"develop","protected":bool(self.rules)}
        if endpoint==root+"/git/ref/heads/develop":
            return {"object":{"sha":self.git("--git-dir="+str(self.remote),"rev-parse","develop")}}
        if endpoint==root+"/pulls":
            if "GET" in args:return [deepcopy(self.pr)] if self.pr else []
            self.assertIn("base=develop",args);self.assertIn("head="+self.public,args)
            self.effects.append("create")
            repo={"full_name":REPO}
            self.pr={"number":17,"node_id":"N","user":{"id":42},"state":"open","draft":False,
                     "merged_at":None,"mergeable":True,"changed_files":1,
                     "title":ISSUE+" Update related files","body":"Refs "+ISSUE,
                     "head":{"repo":repo,"ref":self.public,"sha":self.head},
                     "base":{"repo":repo,"ref":"develop","sha":self.base}}
            return deepcopy(self.pr)
        if endpoint==root+"/pulls/17":return deepcopy(self.pr)
        if endpoint==root+"/pulls/17/files?per_page=100":return [{"filename":SOURCE,"status":"modified"}]
        if endpoint.startswith(root+"/git/commits/"):
            oid=endpoint.rsplit("/",1)[1]
            data=self.git("--git-dir="+str(self.remote),"show","-s","--format=%H%n%T%n%P",oid).splitlines()
            return {"sha":data[0],"tree":{"sha":data[1]},"parents":[{"sha":p} for p in data[2].split()]}
        if endpoint==root+"/pulls/17/merge":
            self.assertIn("sha="+self.head,args);self.assertIn("merge_method=merge",args)
            self.effects.append("merge")
            if self.fault=="unknown-open":raise subprocess.TimeoutExpired("merge",30)
            merge=self.git("--git-dir="+str(self.remote),"commit-tree",self.tree,"-p",self.base,"-p",self.head,"-m","merge")
            self.git("--git-dir="+str(self.remote),"update-ref","refs/heads/develop",merge,self.base)
            self.pr.update(state="closed",merged_at="now",merge_commit_sha=merge)
            if self.fault=="lost-merge":raise subprocess.TimeoutExpired("merge",30)
            return {"merged":True,"sha":merge}
        if endpoint.startswith(root+"/compare/"):
            prior,tip=endpoint.split("/")[-1].split("?")[0].split("...")
            return {"merge_base_commit":{"sha":self.git("--git-dir="+str(self.remote),"merge-base",prior,tip)}}
        raise AssertionError(endpoint)
    def dispatch(self):
        return self.transport["publish"](self.stage,BRANCH,self.base,self.head,None,self.tree,
                    check_scope=lambda:None,run_identity="a"*64,effect_receiver=self.receiver)
    def successor(self):
        self.now=2
        self.receiver=Receiver(self.authority,self.authority.acquire("publisher-B",eligible=True,ttl_seconds=1))

    def test_exact_public_scope_and_lost_merge_without_replay(self):
        self.fault="lost-merge"
        receipt=self.dispatch()
        self.assertEqual(receipt["tree"],self.tree)
        self.successor()
        self.assertEqual(self.dispatch()["merge"],receipt["merge"])
        self.assertEqual(self.effects,["push","create","merge"])
        self.assertEqual(json.loads((self.transport["RECEIPTS"]/"merge-17.json").read_text())["phase"],"verified")
        self.assertFalse((self.temp/"receipts"/"17.json").exists())

    def test_unknown_original_not_replayed(self):
        self.fault="unknown-open"
        with self.assertRaisesRegex(SystemExit,"merge not observed"):self.dispatch()
        self.successor();self.fault=None
        with self.assertRaisesRegex(SystemExit,"unconfirmed original merge"):self.dispatch()
        self.assertEqual(self.effects,["push","create","merge"])

    def test_changed_protection_blocks_before_any_effect(self):
        self.rules=[{"type":"required_status_checks"}]
        with self.assertRaisesRegex(SystemExit,"protection changed"):self.dispatch()
        self.assertEqual(self.effects,[])

    def test_wrong_remote_file_never_merges(self):
        api=self.api
        def wrong(endpoint,*args,**kw):
            if endpoint.endswith("/files?per_page=100"):return [{"filename":"private.txt","status":"modified"}]
            return api(endpoint,*args,**kw)
        with patch.dict(self.transport,api=wrong),self.assertRaisesRegex(SystemExit,"source scope mismatch"):
            self.dispatch()
        self.assertEqual(self.effects,["push","create"])

    def finish(self, *, wrong_project=False, lost_attachment=False, cache_missing=False, reconcile=False, project_slug=None,owner="owner",assignee=_DEFAULT_ASSIGNEE):
        stage=dict(stage=str(self.stage),base=self.base,head=self.head,tree=self.tree,branch=BRANCH,
                   issue_id=UID,identifier=ISSUE,run_id="run-anqr",paths=[SOURCE],repository="https://github.com/"+REPO+".git")
        item=dict(ID=UID,Identifier=ISSUE,ProjectID="" if cache_missing else PROJECT,
                  ProjectSlug=project_slug or PROJECT_SLUG,TeamKey="UIF",Title="Scoped source",Description="exact source",State="In Review")
        # A generic public original is owner-bound for the whole publication
        # operation.  The normal fixture is assigned to that owner; callers
        # can still explicitly pass None to exercise the unassigned refusal.
        if assignee is _DEFAULT_ASSIGNEE:
            assignee=owner
        selected=next(key for key,value in self.module["_REGISTERED_SOURCES"].items() if value[0]==ISSUE)
        binding={selected:{
            "identifier":ISSUE,
            "route":{"key":self.module["_PUBLIC_TRANSPORTS"][selected]+"-general",
                     "team_id":self.module["_SCOPE_TEAM"]},
            "source_authority":{"owner_id":owner,
                                "description_sha256":hashlib.sha256(item["Description"].encode()).hexdigest()},
        }}
        run=dict(Identifier=ISSUE,runID="run-anqr",Status="succeeded",Kind="",branchName=BRANCH,Title=item["Title"])
        if not hasattr(self,"linear_state"):
            self.linear_state="In Review";self.links=set();self.linear_effects=[]
        url="https://github.com/"+REPO+"/pull/17"
        def linear(query,**variables):
            self.assertEqual(variables["id"],UID)
            if "mutation" in query:
                self.assertEqual(variables["url"],url)
                self.linear_effects.append("attach")
                self.links.add(url)
                if lost_attachment:raise subprocess.TimeoutExpired("attachment",30)
                return {"attachmentLinkGitHubPR":{"success":True}}
            return dict(viewer=dict(id=owner),issue=dict(creator=dict(id=owner),
                history=dict(nodes=[],pageInfo=dict(hasNextPage=False)),id=UID,identifier=ISSUE,
                team=dict(key="UIF",id=self.module["_SCOPE_TEAM"]),
                project=dict(id="wrong" if wrong_project else PROJECT,slugId="ignored"),
                archivedAt=None,trashed=False,title=item["Title"],description=item["Description"],
                branchName=BRANCH,assignee=None if assignee is None else dict(id=assignee),delegate=None,state=dict(name=self.linear_state),
                attachments=dict(nodes=[dict(url=x) for x in self.links],pageInfo=dict(hasNextPage=False)),
                children=dict(nodes=[],pageInfo=dict(hasNextPage=False)),
                inverseRelations=dict(nodes=[],pageInfo=dict(hasNextPage=False))))
        def operator(endpoint,**kw):
            if endpoint=="state":return dict(paused=[],running=[],retrying=[])
            self.assertEqual(endpoint,"issues/"+ISSUE+"/state")
            self.linear_effects.append("done");self.linear_state="Done"
        event=(ISSUE,run["runID"],UID,item["Description"])
        finish=self.module["finish"]
        with patch.dict(finish.__globals__["_GENERIC_ORIGINALS"],binding):
            with patch.dict(finish.__globals__,latest=lambda:{ISSUE:run},read=lambda _ :{"Issues":{UID:item}},
                        verify_public_stage=lambda *_:stage,verify_cix_review=lambda *_:"run-review",pending=lambda _:False,linear=linear,operator=operator,
                        source_creation_scope=lambda *_:False,
                        anqr_transport=lambda **kw:self.transport,public_transport=lambda *a,**kw:self.transport),redirect_stdout(io.StringIO()):
                if reconcile:
                    return self.module["reconcile_anqr"](item,run,effect_receiver=self.receiver)
                return finish(BRANCH,self.base,self.head,None,self.tree,event=event,effect_receiver=self.receiver,
                              scoped_owner=self.transport,scoped_stage=stage)

    def test_merged_scoped_linear_exact_issue_and_lost_attachment_recovery(self):
        with self.assertRaises(subprocess.TimeoutExpired):self.finish(lost_attachment=True)
        self.successor()
        result=self.finish()
        self.assertEqual(result["state"],"Done")
        self.assertEqual(self.effects,["push","create","merge"])
        self.assertEqual(self.linear_effects,["attach","done"])
        target=("linear-publication",UID,"run-anqr",BRANCH,self.head,result["merge"],"state","Done")
        self.assertEqual(self.receiver.inspect(target),"settled")
        self.assertEqual(self.module["recovery_route"](target),"anqr_linear")
        self.assertEqual(self.module["recovery_route"]((*target[:-2],"attachment","https://github.com/maldous/uif/pull/17")),None)

    def test_transition_cache_missing_UUID_live_project_still_exact(self):
        result=self.finish(cache_missing=True)
        self.assertEqual(result["state"],"Done")
        self.assertEqual(self.effects,["push","create","merge"])
        self.assertEqual(self.linear_effects,["attach","done"])

    def test_linear_wrong_project_no_forge_effects(self):
        with self.assertRaisesRegex(SystemExit,"current ownership or scope"):self.finish(wrong_project=True,cache_missing=True)
        self.assertEqual(self.effects,[])
        self.assertEqual(self.linear_effects,[])

    def test_unassigned_generic_original_never_permits_source_effect(self):
        with self.assertRaisesRegex(SystemExit,"current ownership or scope"):
            self.finish(cache_missing=True,assignee=None)
        self.assertEqual(self.effects,[])
        self.assertEqual(self.linear_effects,[])

    def test_verified_merge_wakes_only_exact_in_review_original(self):
        # Simulate process disappearance after receiving the immutable merge
        # but before starting either tracker effect.
        item=dict(ID=UID,Identifier=ISSUE,ProjectID="",ProjectSlug=PROJECT_SLUG,TeamKey="UIF",Title="Scoped source",
                  Description="exact source",State="In Review")
        run=dict(Identifier=ISSUE,runID="run-anqr",Status="succeeded",Kind="",branchName=BRANCH,Title=item["Title"])
        event=(ISSUE,run["runID"],UID,item["Description"])
        identity=hashlib.sha256(json.dumps([event,run["Title"]]).encode()).hexdigest()
        self.transport["publish"](self.stage,BRANCH,self.base,self.head,None,self.tree,
                    check_scope=lambda:None,run_identity=identity,effect_receiver=self.receiver)
        wakes=[]
        from contextlib import nullcontext
        class Readback:
            def next_recovery_batch(self,keys,**kw):return tuple(keys)[:1]
            def pending_originals_snapshot(self):return ()
            def readback(self):return nullcontext()
        stage=dict(stage=str(self.stage),base=self.base,head=self.head,tree=self.tree,branch=BRANCH)
        recover=self.module["recover_anqr_sidecars"]
        with patch.dict(recover.__globals__,anqr_transport=lambda:self.transport,
                         read=lambda _ :{"Issues":{UID:item}},latest=lambda:{ISSUE:run},
                         verify_public_stage=lambda *_:stage,pending=lambda _:False):
            result=recover(Readback(),wake=wakes.append)
            self.assertEqual(result["reserved_wake"]["woken"],1)
            self.assertEqual(wakes,[ISSUE])
            self.assertEqual(json.loads((self.transport["RECEIPTS"]/("wake-"+ISSUE+".json")).read_text())["phase"],"queued")
            item["State"]="Done"
            result=recover(Readback(),wake=wakes.append)
            self.assertEqual(result["reserved_wake"]["woken"],0)
        self.assertEqual(self.effects,["push","create","merge"])


    def prepare_pr_without_merge(self):
        api=self.api
        def pending_mergeability(endpoint,*args,**kw):
            result=api(endpoint,*args,**kw)
            if endpoint=="repos/"+REPO+"/pulls/17":
                result["mergeable"]=None
            return result
        with patch.dict(self.transport,api=pending_mergeability):
            with self.assertRaisesRegex(SystemExit,"not mergeable"):self.finish(cache_missing=True)
        self.assertEqual(self.effects,["push","create"])
        self.assertTrue((self.transport["RECEIPTS"]/"17.json").is_file())
        self.assertFalse((self.transport["RECEIPTS"]/"merge-17.json").exists())

    def prepared_recovery(self,pending_keys=()):
        item=dict(ID=UID,Identifier=ISSUE,ProjectID="",ProjectSlug=PROJECT_SLUG,TeamKey="UIF",
                  Title="Scoped source",Description="exact source",State="In Review")
        run=dict(Identifier=ISSUE,runID="run-anqr",Status="succeeded",Kind="",branchName=BRANCH,Title=item["Title"])
        stage=dict(stage=str(self.stage),base=self.base,head=self.head,tree=self.tree,branch=BRANCH,
                   issue_id=UID,identifier=ISSUE,run_id="run-anqr",paths=[SOURCE],repository="https://github.com/"+REPO+".git")
        from contextlib import contextmanager
        class Readback:
            locked=False
            def next_recovery_batch(self,keys,**kw):return tuple(keys)[:1]
            def pending_originals_snapshot(self):
                assert not self.locked,"nested custody lock"
                return pending_keys
            @contextmanager
            def readback(self):
                self.locked=True
                try:yield
                finally:self.locked=False
        recover=self.module["recover_anqr_sidecars"]
        wakes=[]
        with patch.dict(recover.__globals__,anqr_transport=lambda:self.transport,
                         read=lambda _ :{"Issues":{UID:item}},latest=lambda:{ISSUE:run},
                         verify_public_stage=lambda *_:stage,pending=lambda _:False):
            result=recover(Readback(),wake=wakes.append)
        return result,wakes

    def test_prepared_PR_recovery_after_process_exit_no_replayed_effect(self):
        self.prepare_pr_without_merge()
        result,wakes=self.prepared_recovery()
        self.assertEqual(result["reserved_wake"]["woken"],1)
        self.assertEqual(wakes,[ISSUE])
        self.assertEqual(self.effects,["push","create"])
        self.successor()
        self.receiver.pending_originals_snapshot=lambda:()
        settled=self.finish(cache_missing=True,reconcile=True)
        self.assertEqual(settled["state"],"Done")
        self.assertEqual(self.effects,["push","create","merge"])
        self.assertEqual(self.linear_effects,["attach","done"])
        self.assertEqual(json.loads((self.transport["RECEIPTS"]/("wake-"+ISSUE+".json")).read_text())["phase"],"retired")

    def test_prepared_original_missing_create_receipt_is_held(self):
        self.prepare_pr_without_merge()
        (self.transport["RECEIPTS"]/("create-"+self.head+".json")).unlink()
        result,wakes=self.prepared_recovery()
        self.assertEqual(result["reserved_wake"]["held"],1)
        self.assertEqual(wakes,[])
        self.assertEqual(self.effects,["push","create"])

    def test_prepared_original_other_owner_or_unknown_effect_is_held(self):
        self.prepare_pr_without_merge()
        receipt=self.transport["RECEIPTS"]/"17.json"
        saved=json.loads(receipt.read_text())
        identity=saved["binding"][0]
        result,wakes=self.prepared_recovery((("github",REPO,identity,self.head,BRANCH,"create-ref","refs/heads/"+self.public,self.head),))
        self.assertEqual(result["reserved_wake"]["held"],1)
        self.assertEqual(wakes,[])
        self.transport["record"](receipt,dict(saved,owner=99))
        result,wakes=self.prepared_recovery()
        self.assertEqual(result["reserved_wake"]["held"],1)
        self.assertEqual(wakes,[])
        self.assertEqual(self.effects,["push","create"])

    def test_prepared_wake_with_later_sending_merge_never_authorizes_replay(self):
        self.prepare_pr_without_merge()
        result,wakes=self.prepared_recovery()
        self.assertEqual(wakes,[ISSUE])
        saved=json.loads((self.transport["RECEIPTS"]/"17.json").read_text())
        self.transport["record"](self.transport["RECEIPTS"]/"merge-17.json",
            dict(phase="sending",repo=REPO,pr="17",branch=self.public,issue=ISSUE,**saved))
        self.successor()
        self.receiver.pending_originals_snapshot=lambda:()
        with self.assertRaisesRegex(SystemExit,"queued original"):
            self.finish(cache_missing=True,reconcile=True)
        self.assertEqual(self.effects,["push","create"])
