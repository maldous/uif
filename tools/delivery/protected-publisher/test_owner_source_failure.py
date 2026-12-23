"""Original typed source failure never elects a new external effect."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
UID="21129456-3a5c-4f0e-8b96-74d36997139f"
ISSUE="UIF-1586"
HEAD="a"*40
BASE="b"*40
TREE="c"*40
RUN="run-abc"
BRANCH="feature/uif-1586-test"
SOURCE="src/capabilities/analysis/qrdecoding.ts"
REPO="maldous/anqr-v3"

class CheckFailure(unittest.TestCase):
    def test_only_deterministic_changed_source_typescript_failure(self):
        m=runpy.run_path(str(HERE/"anqr_owner.py"))
        good=f"{SOURCE}(1,2): error TS1109: Expression expected.".encode()
        result=subprocess.CompletedProcess([],2,good,b"")
        report=m["typecheck_failure"](result,{SOURCE})
        self.assertEqual(report["diagnostic_codes"],["TS1109"])
        self.assertEqual(report["diagnostic_paths"],[SOURCE])
        for bad in (subprocess.CompletedProcess([],2,b"sandbox unavailable",b""),
                    subprocess.CompletedProcess([],1,b"npm error",b""),
                    subprocess.CompletedProcess([],124,good,b""),
                    subprocess.CompletedProcess([],2,b"foreign.ts(1,2): error TS1109: invalid",b"")):
            self.assertIsNone(m["typecheck_failure"](bad,{SOURCE}))

class Receiver:
    def __init__(self):
        self.effects=[];self.pending=();self.prior=None
    def pending_originals_snapshot(self):return self.pending
    def inspect(self,key):return self.prior
    def egress(self):return nullcontext()

class FailureReceipt(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(HERE/"finish-document"));self.record=self.m["record_source_failure"]
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state=self.root/"state";self.registry=self.state/"repository-routes";self.registry.mkdir(parents=True,mode=0o700)
        self.receipts=self.root/"receipts";self.receipts.mkdir(mode=0o700)
        self.item=dict(ID=UID,Identifier=ISSUE,State="In Review",Description="exact",ProjectID="e780fce4-7412-4060-90bc-68b1fc000502")
        self.stage=dict(issue_id=UID,identifier=ISSUE,run_id=RUN,branch=BRANCH,route_key="anqr-next",base=BASE,head=HEAD,tree=TREE)
        self.run=dict(Identifier=ISSUE,Title="Exact",runID=RUN,Status="succeeded",publicationPending=self.stage)
        path=self.registry/("stage-"+hashlib.sha256(UID.encode()).hexdigest()+".json")
        path.write_text(json.dumps(self.stage));path.chmod(0o600)
        self.receiver=Receiver();self.ref=b"";self.prs=[];self.links=set()
        self.diagnostic=dict(check="typecheck",exit_code=2,diagnostic_sha256="d"*64,diagnostic_codes=["TS1109"],diagnostic_paths=[SOURCE])
        self.scoped=dict(RECEIPTS=self.receipts,URL="https://github.com/"+REPO+".git",check_publisher=lambda:None,
                         run=lambda *a:self.ref,api=lambda *a:self.prs,record=self.m["pub"]["record"])
        self.enterContext(patch.dict(self.record.__globals__,state=self.state,read=lambda _:{"Issues":{UID:self.item}},
                    operator=lambda _ :dict(paused=[],running=[],retrying=[]),latest=lambda:{ISSUE:self.run},
                    pending=lambda _:False,verify_public_stage=lambda *_:self.stage,
                    publication_scope=lambda *a,**kw:("In Review",self.links)))
    def produce(self):return self.record("anqr-1586",self.item,self.run,self.stage,self.scoped,self.receiver,self.diagnostic)
    def test_receipt_exclusive_exact_immutable_before_any_effect(self):
        r=self.produce();p=self.receipts/("check-failed-"+HEAD+".json")
        self.assertEqual(json.loads(p.read_bytes()),r)
        self.assertEqual(r["issue_id"],UID);self.assertEqual(r["phase"],"owner-check-failed-before-publication")
        self.assertEqual(r["head"],HEAD);self.assertEqual(r["diagnostic_paths"],[SOURCE])
        self.assertEqual(p.stat().st_mode&0o777,0o600)
        with self.assertRaises((FileExistsError,SystemExit)):self.produce()
        self.assertEqual(json.loads(p.read_bytes()),r)
    def test_committed_host_typecheck_retains_original_stage_and_host(self):
        self.run.update(runID="run-fedcba",nativeCommittedStageRecovery=True,nativeCommittedStageEvidenceSHA256="e"*64)
        r=self.produce()
        self.assertEqual(r["run_id"],RUN);self.assertEqual(r["host_run_id"],"run-fedcba")
        self.assertEqual(r["host_evidence_sha256"],"e"*64)
        self.assertFalse(self.receiver.effects)
    def test_prior_or_uncertain_effect_refuses_receipt(self):
        for obj,field,changed in ((self.receiver,"prior","settled"),(self,"ref",b"existing-ref"),
                                 (self,"prs",[{"number":17}]),(self,"links",{"https://github.com/"+REPO+"/pull/17"})):
            prior=getattr(obj,field);setattr(obj,field,changed)
            try:
                with self.assertRaises(SystemExit):self.produce()
            finally:setattr(obj,field,prior)
        self.assertEqual(list(self.receipts.iterdir()),[])
