"""A blocked exact independent review can create only a typed no-effect receipt."""
import hashlib,json,runpy,unittest
from pathlib import Path
from unittest.mock import patch
from test_owner_source_failure import FailureReceipt,HEAD,BASE,TREE
UID="0e5dd4f5-5779-402e-a5e3-f93adb963cd7"
KEY="UIF-1647"
REPO="cix-project/cix"
RUN="run-abcd"

class StagedReview(FailureReceipt):
    test_receipt_exclusive_exact_immutable_before_any_effect=None
    test_prior_or_uncertain_effect_refuses_receipt=None
    test_committed_host_typecheck_retains_original_stage_and_host=None
    def setUp(self):
        super().setUp()
        self.item.update(ID=UID,Identifier=KEY,Description="rust/cix-native/Makefile")
        self.stage.update(issue_id=UID,identifier=KEY,run_id=RUN,route_key="cix-public",branch="feature/uif-1647-test")
        self.run.update(Identifier=KEY,runID=RUN)
        path=self.registry/("stage-"+hashlib.sha256(UID.encode()).hexdigest()+".json")
        path.write_text(json.dumps(self.stage));path.chmod(0o600)
        self.review=dict(runID="run-bbbb",nativeClaimStage="review:cix-reviewer",agentSessionID="session",reviewedVerdictSHA="d"*64)
        self.diagnostic=dict(check="independent-review",review_run_id=self.review["runID"],review_stage=self.review["nativeClaimStage"],
                             review_session=self.review["agentSessionID"],review_verdict_sha256=self.review["reviewedVerdictSHA"])
        self.enterContext(patch.dict(self.record.__globals__,read=lambda _:{"Issues":{UID:self.item}},
           latest=lambda:{KEY:self.run},cix_reviewer=lambda *_args,**_kw:self.review))
    def produce(self):
        return self.record("cix-public",self.item,self.run,self.stage,self.scoped,self.receiver,self.diagnostic,review=self.review)
    def test_no_effect_receipt_is_exact_and_idempotent(self):
        original=self.produce();p=self.receipts/("review-blocked-"+HEAD+".json")
        self.assertEqual(original,self.produce())
        self.assertEqual(json.loads(p.read_text()),original)
        self.assertEqual(original["phase"],"owner-review-blocked-before-publication")
        self.assertEqual(original["review_run_id"],self.review["runID"])
        self.assertEqual(original["stage_intent_sha256"],hashlib.sha256((self.registry/("stage-"+hashlib.sha256(UID.encode()).hexdigest()+".json")).read_bytes()).hexdigest())
        self.assertEqual(p.stat().st_mode&0o777,0o600)
    def test_committed_host_block_keeps_original_stage_and_actual_host_identity(self):
        self.run.update(runID="run-fedcba",nativeCommittedStageRecovery=True,nativeCommittedStageEvidenceSHA256="e"*64)
        r=self.produce()
        self.assertEqual(r["run_id"],RUN)
        self.assertEqual(r["host_run_id"],"run-fedcba")
        self.assertEqual(r["host_evidence_sha256"],"e"*64)
        expected=hashlib.sha256(json.dumps([(KEY,"run-fedcba",UID,self.item["Description"]),self.run["Title"]]).encode()).hexdigest()
        self.assertEqual(r["run_identity"],expected)
        self.assertFalse(self.receiver.effects)
    def test_prior_effect_refuses_review_receipt(self):
        for obj,field,value in ((self.receiver,"prior","settled"),(self,"ref",b"existing"),(self,"prs",[{"number":17}]),
                                (self,"links",{"https://github.com/"+REPO+"/pull/17"})):
            old=getattr(obj,field);setattr(obj,field,value)
            try:
                with self.assertRaises(SystemExit):self.produce()
            finally:setattr(obj,field,old)
        self.assertFalse(list(self.receipts.iterdir()))

if __name__=="__main__":unittest.main()
