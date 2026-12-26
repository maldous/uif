"""Proof of one completed model and a fresh deterministic host-only stage."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
UID="122368a7-2fdb-4071-8ad5-71c1387dd19b"
ISSUE="SAMPLE-52"
ORIGINAL="run-aaa"
FAILED="run-bbb"
RECOVERED="run-ccc"
BRANCH="feature/sample-52-test"
def sha(value):return hashlib.sha256(value).hexdigest()

class PostModelProof(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(HERE/"finish-document"))
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()));self.svc=self.root/"svc";self.state=self.root/"state"
        self.registry=self.state/"repository-routes";self.registry.mkdir(parents=True,mode=0o700)
        (self.svc/"logs").mkdir(parents=True)
        self.key=sha(UID.encode())
        launch=dict(run_id=ORIGINAL,profile="owner",backend="opencode",pool="",host="",command_sha256="a"*64,session="model-session")
        self.pinned=dict(issue_id=UID,identifier=ISSUE,branch_name=BRANCH,route=dict(key="example",post_model_recovery=True),native_launch=launch)
        old=deepcopy(self.pinned);old["native_launch"].pop("session")
        base=dict(Identifier=ISSUE,Title="Exact",branchName=BRANCH,Kind="",nativeOriginalRunID=ORIGINAL,
                  nativeProviderProfile="owner",profileName="owner",Backend="opencode")
        self.initial=dict(base,runID=ORIGINAL,Status="failed",repositoryRoute=old,TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0)
        self.failed=dict(base,runID=FAILED,Status="failed",repositoryRoute=deepcopy(self.pinned),TurnCount=1,TotalTokens=10,
                         InputTokens=9,OutputTokens=1,nativeVerifiedUnsent=True,agentSessionID="model-session",nativeExitSessionID="model-session")
        self.done=dict(base,runID=RECOVERED,Status="succeeded",repositoryRoute=deepcopy(self.pinned),TurnCount=0,TotalTokens=0,
                       InputTokens=0,OutputTokens=0,nativePostModelRecovery=True,nativeRecoveryRunID=FAILED,publicationPending={"head":"b"*40})
        route=self.write("route-"+self.key+".json",self.pinned)
        evidence=b"exact synthetic pre-model receipt"
        f=self.registry/("pre-model-unsent-evidence-"+self.key+".txt");f.write_bytes(evidence);f.chmod(0o600)
        unsent=dict(issue_id=UID,run_id=ORIGINAL,command_sha256=launch["command_sha256"],launcher_sha256="b"*64,model_config_sha256="c"*64,
                    head="e"*40,reason="trusted-launcher-pre-model-asset-check-refused",evidence_sha256=sha(evidence))
        self.write("pre-model-unsent-"+self.key+".json",unsent)
        consumed=self.write("pre-model-unsent-consumed-"+self.key+".json",dict(unsent,continuation_run_id=FAILED))
        self.model_name="model-turn-"+self.key+"-model.json"
        model=self.write(self.model_name,dict(issue_id=UID,run_id=FAILED,role_original_run=FAILED,phase="finished",exit=0,turn=1,role="edit",stage="",session="",config_sha256="c"*64,launcher_sha256="b"*64))
        self.receipt=dict(issue_id=UID,original_run_id=ORIGINAL,failed_run_id=FAILED,recovery_run_id=RECOVERED,native_route_sha256=sha(route),
                     consumed_receipt_sha256=sha(consumed),model_receipt_sha256=sha(model),failed_session="model-session",original_head="d"*40,
                     candidate_tree="e"*40,staged_diff_sha256="f"*64,reason="trusted-host-commit-author-identity-missing")
        self.receipt_name="post-model-recovery-"+self.key+"-"+FAILED+".json"
        self.claimed_name="post-model-recovery-claimed-"+self.key+"-"+FAILED+".json"
        self.done["nativeRecoveryEvidenceSHA256"]=sha(self.write(self.receipt_name,self.receipt))
        self.write(self.claimed_name,self.receipt)
        self.history=[self.initial,self.failed,self.done]
        self.enterContext(patch.dict(self.m["native_route_history"].__globals__,state=self.state,svc=self.svc,
                                     read=lambda _:self.history))
    def write(self,name,data):
        f=self.registry/name;raw=json.dumps(data).encode();f.write_bytes(raw);f.chmod(0o600);return raw
    def verify(self):return self.m["native_route_history"](self.pinned,self.done["repositoryRoute"],self.done)
    def test_exact_completed_model_host_only_stage(self):
        self.assertEqual(self.verify(),self.receipt)
    def test_unrelated_route_or_review_requirement_refused(self):
        for key, value in (("key","elsewhere"),("reviewer_profile","independent")):
            with patch.dict(self.pinned["route"], {key:value}),self.assertRaises(SystemExit):
                self.verify()

    def test_replayed_model_or_wrong_history_refused(self):
        for row,key,v in ((self.done,"TotalTokens",1),(self.done,"agentSessionID","model-session"),
                          (self.failed,"nativeVerifiedUnsent",False),(self.failed,"Status","succeeded"),
                          (self.failed,"publicationPending",{"head":"x"}),(self.done,"nativeRecoveryRunID","run-ddd")):
            with self.subTest(key=key),patch.dict(row,{key:v}),self.assertRaises(SystemExit):self.verify()
    def test_changed_private_claim_and_model_journal_refused(self):
        self.write(self.claimed_name,dict(self.receipt,candidate_tree="a"*40))
        with self.assertRaises(SystemExit):self.verify()
        self.write(self.claimed_name,self.receipt);self.write(self.model_name,{"phase":"unknown"})
        with self.assertRaises(SystemExit):self.verify()
