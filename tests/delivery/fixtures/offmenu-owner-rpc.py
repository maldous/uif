"""Disposable actual owner RPC, real Controller/Gateway and local Git; fake APIs."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"tools/delivery/protected-publisher"))
from offmenu_owner import run_owner,prepare_original_pr,SCOPE,REPO,PROJECT

def fp(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def filehash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

source,python,node=map(Path,sys.argv[1:4])
assert all(p.is_absolute() for p in (source,python,node)) and source.is_relative_to("/tmp")
policy=json.loads((source/"tools/delivery/integration-policy.json").read_text())
capacity=json.loads((source/"tools/delivery/capacity-policy.json").read_text())
source_rev=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD"],text=True).strip()
sources=("tools/delivery/integration-gateway.mjs","src/offmenu/delivery/integration.py",
         "src/offmenu/delivery/engine.py","tools/delivery/integration-policy.json","tools/delivery/capacity-policy.json")
class Receiver:
    def egress(self): return nullcontext()

class FakeForge:
    def __init__(self,root,uid):
        self.root=root;self.uid=uid;self.key,paths=SCOPE[uid];self.paths=list(paths)
        self.work=root/"repo";self.work.mkdir()
        self.git("init","-qb","develop")
        for path in self.paths:
            f=self.work/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_text("fixture before\n")
        self.git("add",".");self.git("commit","-qm","fixture base")
        self.base=self.git("rev-parse","HEAD");self.branch="feature/"+self.key.lower()+"-fixture"
        self.git("switch","-qc",self.branch)
        for path in self.paths:(self.work/path).write_text("fixture after\n")
        self.git("commit","-qam","fixture candidate")
        self.head=self.git("rev-parse","HEAD");self.tree=self.git("rev-parse","HEAD^{tree}")
        self.outputs={p: filehash(self.work/p) for p in self.paths}
        self.native_branch=self.branch
        self.branch="feature/"+self.key.lower()+"-"+self.head[:12]
        self.git("branch",self.branch,self.head)
        self.git("switch","-q","develop")
        self.merge=None;self.merges=0;self.settled=0;self.issue_state="In Review";self.unknown=False
    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.work),*args],text=True,env={
            "PATH":"/usr/bin:/bin","HOME":str(self.root),"GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
            "GIT_AUTHOR_NAME":"Fixture","GIT_AUTHOR_EMAIL":"fixture@example.invalid",
            "GIT_COMMITTER_NAME":"Fixture","GIT_COMMITTER_EMAIL":"fixture@example.invalid"}).strip()
    def api(self,endpoint,*args,timeout=15):
        prefix="repos/"+REPO
        if endpoint=="user":return {"login":"maldous","id":7}
        if endpoint==prefix:return {"id":1416253963,"full_name":REPO,"private":False,"owner":{"login":"maldous"},
            "permissions":{"push":True},"allow_merge_commit":True,"delete_branch_on_merge":False}
        if endpoint==prefix+"/rules/branches/develop":return []
        if endpoint==prefix+"/branches/develop":return {"protected":False}
        if endpoint==prefix+"/git/ref/heads/develop":return {"object":{"sha":self.git("rev-parse","develop")}}
        if endpoint==prefix+"/pulls/217":
            return {"number":217,"user":{"id":7},"head":{"repo":{"full_name":REPO},"ref":self.branch,"sha":self.head},
                    "base":{"repo":{"full_name":REPO},"ref":"develop","sha":self.base},"draft":False,
                    "state":"closed" if self.merge else "open","merged_at":"fixture" if self.merge else None,
                    "merge_commit_sha":self.merge,"mergeable":not self.merge,"changed_files":len(self.paths)}
        if endpoint==prefix+"/pulls/217/files?per_page=100":
            return [{"filename":p,"status":"modified"} for p in self.paths]
        if endpoint.startswith(prefix+"/git/commits/"):
            commit=endpoint.rsplit("/",1)[-1]
            return {"sha":commit,"tree":{"sha":self.git("rev-parse",commit+"^{tree}")},
                    "parents":[{"sha":p} for p in self.git("show","-s","--format=%P",commit).split()]}
        if endpoint.startswith(prefix+"/compare/"):
            first,second=endpoint.split("/compare/")[1].split("?")[0].split("...")
            return {"merge_base_commit":{"sha":self.git("merge-base",first,second)}}
        if endpoint==prefix+"/pulls/217/merge":
            assert args==("-X","PUT","-f","sha="+self.head,"-f","merge_method=merge")
            self.merges+=1
            if self.unknown:raise RuntimeError("synthetic lost result")
            self.git("merge","--no-ff","-qm","fixture merge",self.branch)
            self.merge=self.git("rev-parse","HEAD")
            return {"merged":True}
        raise AssertionError("unexpected owner API")
    def linear_read(self,uid):
        assert uid==self.uid
        return dict(id=uid,project_id=PROJECT,state=self.issue_state)
    def complete(self,uid,meta):
        assert uid==self.uid and meta["merge_commit_sha"]==self.merge
        self.settled+=1;self.issue_state="Done"
    def original(self):
        owner="offmenu-policy-integration-worker"
        actors=["fixture-author","fixture-provenance"]
        adoption=dict(kind="integration-policy-adoption-v1",decision="adopted",owner=owner,
            policy_sha256=fp(policy),policy_source_head="9"*40,independent_review_evidence_id="fixture-adoption",
            previous_policy_sha256="1"*64,verification=dict(kind="prior-policy",policy_sha256="1"*64,validation_receipt_sha256="2"*64))
        v=dict(operation_key=fp(self.uid),status="succeeded",head=self.head,base=self.base,tree=self.tree,
            branch=self.branch,repository=REPO,source_paths=self.paths,outputs=self.outputs,
            policy_sha256=fp(policy),capacity_policy_sha256=fp(capacity),route="windmill",child_tree_gone=True,
            reconcile_required=False,validator_revision=self.base,independent=True,executor_actor="fixture-validator",
            evidence_id="synthetic-validation",environment_sha256="3"*64,dependencies_sha256="4"*64,
            windmill_job_id="synthetic-windmill",checks=[dict(id="fixture",argv=["fixture-test"],required=True,
                status="succeeded",exit_code=0,skipped=False,log_sha256="5"*64)])
        review=dict(head=self.head,base=self.base,independent=True,reviewer="fixture-reviewer",
            provider="fixture",requested_model="fixture",resolution_status="unknown",resolved_model=None,
            verdict="accept",findings=[],evidence_id="fixture-review",validation_receipt_sha256=fp(v))
        acceptance=dict(version=1,issue_id=self.uid,project_id=PROJECT,owner=owner,
            decision="accepted",scope="full-issue",evidence_id="fixture-acceptance")
        snapshot=dict(publisher_owner=owner,github=dict(repository=REPO,number=217,head=self.head,base=self.base,
            head_branch=self.branch,base_branch="develop"),policy_sha256=fp(policy),capacity_policy_sha256=fp(capacity),
            integration_policy=policy,policy_adoption=adoption,accepted_policy_at_base_sha256=fp(policy),
            changed_paths=self.paths,implementation_actors=actors,validation=v,review=review,
            source_tree=self.tree,source_clean=True,publication_triggers_actions=False,unresolved_findings=[],
            automatic_integration_enabled=True,full_issue_acceptance=acceptance)
        claims=self.root/"claims";claims.mkdir(mode=0o700)
        path=claims/"owner-original.json";path.write_text(json.dumps(snapshot));path.chmod(0o600)
        runtime=dict(source=str(source),python=str(python),claimRoot=str(claims),sourceRevision=source_rev,
            sourceHashes={n:filehash(source/n) for n in sources},pythonHash=filehash(python),node=str(node),nodeHash=filehash(node))
        stage=dict(identifier=self.key,issue_id=self.uid,route_key="offmenu",repository=REPO,branch=self.native_branch,public_branch=self.branch,
            run_id="fixture-original",head=self.head,base=self.base,tree=self.tree,paths=self.paths,
            handoff_sha256=fp("fixture-handoff"))
        return runtime,stage,dict(path=str(path),sha256=filehash(path))
    def run(self,*original):
        return run_owner(*original,api=self.api,linear_read=self.linear_read,complete_issue=self.complete,receiver=Receiver())

with tempfile.TemporaryDirectory(prefix="offmenu-owner-rpc-fixture-") as t:
    root=Path(t)
    for i,uid in enumerate(SCOPE):
        d=root/str(i);d.mkdir();f=FakeForge(d,uid);o=f.original()
        stage=o[1]
        stage["stage"]=str(f.work)
        def prepare_only(*args,**kw):
            assert kw["prepare_only"] is True and kw["run_identity"]==stage["run_id"]
            assert args[1:4]==(stage["branch"],stage["base"],stage["head"])
            return transport["destination_readback"]("before","217",stage["public_branch"],
                stage["base"],stage["head"],None,stage["tree"])
        transport={"REPO":REPO,"PUBLIC_SELECTOR":"offmenu","ALLOW_REBASE":False,
                   "publish":prepare_only,"api":f.api}
        prepared=prepare_original_pr(stage,transport,check_scope=lambda:None,linear_read=f.linear_read,receiver=Receiver())
        assert prepared["public_branch"]==stage["public_branch"] and not f.merges
        assert f.run(*o)["status"]=="accepted"
        assert f.run(*o)["status"]=="accepted"
        assert (f.merges,f.settled)==(1,1)
        print(f.key,"actual owner Python RPC + pinned Controller/Gateway + disposable forge/Linear passed")
    d=root/"unknown";d.mkdir();f=FakeForge(d,next(iter(SCOPE)));o=f.original();f.unknown=True
    assert f.run(*o)["status"]=="reconciliation-required"
    assert f.run(*o)["status"]=="reconciliation-required"
    assert (f.merges,f.settled)==(1,0)
    print("unknown original no replay")
