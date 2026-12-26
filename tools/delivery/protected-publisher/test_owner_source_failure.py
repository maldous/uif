"""Original typed source failure never elects a new external effect."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import runpy
from test_pilot_fixtures import with_archived_bindings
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

    def test_terminal_node_assertion_only_exact_changed_test(self):
        m=runpy.run_path(str(HERE/"anqr_owner.py"))
        path="tests/conformance/analysis/qrdecoding.conformance.test.ts"
        raw=("\n> @anqr/product@0.1.0 test\n> node --test 'tests/**/*.test.ts' 'packages/*/tests/**/*.test.ts'\n\n"
             "✔ other test (0.5ms)\n✖ original (1.2ms)\n"
             "ℹ tests 2\nℹ suites 0\nℹ pass 1\nℹ fail 1\nℹ cancelled 0\nℹ skipped 0\nℹ todo 0\nℹ duration_ms 3.6\n\n✖ failing tests:\n\n"
             f"test at {path}:10:1\n✖ original (1.2ms)\n  AssertionError [ERR_ASSERTION]: exact assertion failed\n"
             f"      at TestContext.<anonymous> (file:///work/{path}:12:10)\n"
             "    code: 'ERR_ASSERTION',\n").encode()
        check=m["assertion_failure"]
        result=subprocess.CompletedProcess([],1,raw,b"")
        report=check(result,{path},"test")
        self.assertEqual(report,dict(check="test",exit_code=1,diagnostic_sha256=hashlib.sha256(raw+b"\n").hexdigest(),
                                     diagnostic_codes=["ERR_ASSERTION"],diagnostic_paths=[path]))
        for changed in ({SOURCE},set()):
            self.assertIsNone(check(result,changed,"test"))
        for bad in (subprocess.CompletedProcess([],2,raw,b""),subprocess.CompletedProcess([],124,raw,b""),
                    subprocess.CompletedProcess([],1,raw,b"npm error"),subprocess.CompletedProcess([],1,raw.replace(b"ERR_ASSERTION",b"ERR_MODULE_NOT_FOUND"),b""),
                    subprocess.CompletedProcess([],1,raw.replace("ℹ fail 1".encode(),"ℹ fail 2".encode()),b""),
                    subprocess.CompletedProcess([],1,raw.replace("ℹ cancelled 0".encode(),"ℹ cancelled 1".encode()),b""),
                    subprocess.CompletedProcess([],1,raw.replace(b"file:///work/",b"file:///elsewhere/"),b""),
                    subprocess.CompletedProcess([],1,raw+b"\n"+raw,b"")):
            self.assertIsNone(check(bad,{path},"test"))
        conf=raw.replace(b" test\n> node --test 'tests/**/*.test.ts' 'packages/*/tests/**/*.test.ts'",b" test:conformance\n> node --test 'tests/conformance/**/*.conformance.test.ts'")
        self.assertEqual(check(subprocess.CompletedProcess([],1,conf,b""),{path},"test:conformance")["check"],"test:conformance")
        self.assertIsNone(check(result,{path},"test:conformance"))

    def test_owner_assertion_receipt_requires_exact_stage_changed_test_and_no_fake_code(self):
        m=with_archived_bindings(runpy.run_path(str(HERE/"finish-document")))
        path="tests/conformance/analysis/qrdecoding.conformance.test.ts"
        receipt=dict(check="test",exit_code=1,diagnostic_sha256="a"*64,diagnostic_codes=["ERR_ASSERTION"],diagnostic_paths=[path])
        check=m["owner_source_diagnostic"]
        self.assertTrue(check(receipt,"anqr-1586",changed=[path,SOURCE]))
        for bad in (dict(check="setup"),dict(exit_code=2),dict(diagnostic_codes=["TS1109"]),dict(diagnostic_paths=[SOURCE])):
            with self.assertRaises(SystemExit):check(dict(receipt,**bad),"anqr-1586",changed=[path,SOURCE])
        with self.assertRaises(SystemExit):check(receipt,"anqr-1586",changed=[SOURCE])
        with self.assertRaises(SystemExit):check(receipt,"anqr-1586")
        with self.assertRaises(SystemExit):check(receipt,"anqr")

    def test_second_owner_correction_requires_exact_pre_stage_predecessor(self):
        m=with_archived_bindings(runpy.run_path(str(HERE/"finish-document")));verify=m["verify_native_owner_correction"];g=verify.__globals__
        first="owner-correction:run-aaaa";pre="pre-stage-correction:run-bbbb";final="owner-correction:run-cccc"
        failed=dict(runID="run-bbbb",nativeClaimStage=first)
        old=dict(runID="run-cccc",Identifier=ISSUE,Status="succeeded",Kind="",nativeClaimStage=pre,
                 agentSessionID="prior",publicationPending=dict(run_id="run-cccc",base=BASE,head=HEAD,tree=TREE))
        old_route=dict(native_stages={first:dict(run_id="run-bbbb"),pre:dict(run_id="run-cccc")})
        old["repositoryRoute"]=old_route
        latest=dict(runID="run-dddd",Identifier=ISSUE,Status="succeeded",Kind="",branchName=BRANCH,agentSessionID="fresh",
                    nativeClaimStage=final,publicationPending=dict(head="d"*40))
        claim=dict(correction_author_run_id="run-cccc",correction_base=BASE,correction_head=HEAD,correction_tree=TREE,role_profile="worker")
        pinned=dict(identifier=ISSUE,branch_name=BRANCH,route=dict(key="anqr-next",clone_url="https://github.com/"+REPO+".git"),
                    native_stages=dict(old_route["native_stages"],**{final:claim}))
        h=[old,latest];calls=[]
        def prior(p,b,r,**kw):
            calls.append(kw);self.assertEqual(r,old);return failed
        with patch.dict(g,read=lambda _:h,retained_failure_author=lambda *_a:(0,old,old),
                        match_native_role=lambda *_a,**_k:True,native_route_history=lambda *_a,**_k:None,
                        verify_native_prestage_correction=prior):
            self.assertTrue(verify(pinned,pinned,latest));self.assertEqual(calls,[dict(historical=True)])
            with self.assertRaises(SystemExit):
                verify(dict(pinned,native_stages=dict(pinned["native_stages"],foreign={})),pinned,latest)
            saved=failed["nativeClaimStage"];failed["nativeClaimStage"]="foreign"
            with self.assertRaises(SystemExit):verify(pinned,pinned,latest)
            failed["nativeClaimStage"]=saved
            latest["agentSessionID"]="prior"
            with self.assertRaises(SystemExit):verify(pinned,pinned,latest)
            latest["agentSessionID"]="fresh";h.insert(1,dict(runID="foreign",Identifier=ISSUE))
            with self.assertRaises(SystemExit):verify(pinned,pinned,latest)

    def test_terminal_assertion_receipt_exact_original_without_external_effect(self):
        fixture=FailureReceipt()
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        path="tests/conformance/analysis/qrdecoding.conformance.test.ts"
        fixture.run["publicationPending"]=dict(fixture.stage)
        fixture.stage["paths"]=[SOURCE,path]
        fixture.diagnostic=dict(check="test",exit_code=1,diagnostic_sha256="d"*64,diagnostic_codes=["ERR_ASSERTION"],diagnostic_paths=[path])
        original=fixture.stage["paths"];fixture.stage["paths"]=[SOURCE]
        with self.assertRaises(SystemExit):fixture.produce()
        self.assertFalse(list(fixture.receipts.iterdir()))
        fixture.stage["paths"]=original
        receipt=fixture.produce()
        self.assertEqual(receipt["check"],"test")
        self.assertEqual(receipt["diagnostic_codes"],["ERR_ASSERTION"])
        self.assertEqual(receipt["diagnostic_paths"],[path])
        self.assertEqual(receipt["run_id"],RUN)
        self.assertEqual(receipt["phase"],"owner-check-failed-before-publication")
        self.assertFalse(fixture.receiver.effects)

class Receiver:
    def __init__(self):
        self.effects=[];self.pending=();self.prior=None
    def pending_originals_snapshot(self):return self.pending
    def inspect(self,key):return self.prior
    def egress(self):return nullcontext()

class FailureReceipt(unittest.TestCase):
    def setUp(self):
        self.m=with_archived_bindings(runpy.run_path(str(HERE/"finish-document")));self.record=self.m["record_source_failure"]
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

class UnsentRebaseBlockReceipt(unittest.TestCase):
    setUp=FailureReceipt.setUp
    def test_unprepared_rebased_block_requires_exact_owner_source_proof(self):
        self.run.update(nativeReviewedRebase=True,nativeReviewedRebaseReceiptSHA256="e"*64)
        self.stage["route_key"]="cix-public"
        self.item.update(ProjectID="9015ca89",Identifier=ISSUE)
        source=self.registry/("stage-"+hashlib.sha256(UID.encode()).hexdigest()+".json")
        source.write_text(json.dumps(self.stage))
        proof={}
        review=dict(review_run_id="run-review")
        calls=[]
        def verified(pinned,run,item,raw,root):
            self.assertEqual((pinned,run,item,json.loads(raw),root),(proof,self.run,self.item,self.stage,self.receipts))
            calls.append(True)
        g=self.record.__globals__
        with patch.dict(g,private_original=lambda *a,**kw:proof,cix_reviewer=lambda *a,**kw:review,
                        verify_unsent_rebase_block_source=verified):
            r=self.record("cix-public",self.item,self.run,self.stage,self.scoped,self.receiver,
                          dict(check="independent-review",**review),review=review)
            self.assertEqual(r["phase"],"owner-review-blocked-before-publication")
            self.assertEqual(r["host_run_id"],RUN)
            self.assertEqual(r["host_evidence_sha256"],"e"*64)
            self.assertEqual(calls,[True]);self.assertFalse(self.receiver.effects)
        # A stale/unavailable owner source must not emit a fresh typed receipt.
        path=self.receipts/("review-blocked-"+HEAD+".json")
        original=path.read_bytes();path.unlink()
        with patch.dict(g,private_original=lambda *a,**kw:proof,cix_reviewer=lambda *a,**kw:review,
                        verify_unsent_rebase_block_source=lambda *_:g["require"](False,"owner proof unavailable")):
            with self.assertRaises(SystemExit):
                self.record("cix-public",self.item,self.run,self.stage,self.scoped,self.receiver,
                            dict(check="independent-review",**review),review=review)
        self.assertFalse(path.exists());self.assertTrue(original);self.assertFalse(self.receiver.effects)
