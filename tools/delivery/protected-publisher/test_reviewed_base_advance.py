"""A reviewed stale source is not replayed, and no prepared original is replaced."""
import hashlib,json,unittest
from pathlib import Path
from unittest.mock import patch
from test_staged_review_failure import StagedReview,UID,KEY,REPO,RUN,HEAD,BASE

class ReviewedBaseAdvance(StagedReview):
    test_no_effect_receipt_is_exact_and_idempotent=None
    test_prior_effect_refuses_review_receipt=None
    test_committed_host_block_keeps_original_stage_and_actual_host_identity=None
    def setUp(self):
        super().setUp()
        self.new="f"*40
        self.stage["repository"]="https://github.com/"+REPO+".git"
        self.stage["stage"]=str(self.root/"private-stage")
        self.route=dict(route=dict(root=str(self.root/"work"),reviewer_profile="cix-reviewer"))
        h=hashlib.sha256(UID.encode()).hexdigest()
        p=self.registry/("route-"+h+".json");p.write_text(json.dumps(self.route));p.chmod(0o600)
        p=self.registry/("stage-"+h+".json");p.write_text(json.dumps(self.stage))
        self.verdict=self.root/"work/issues"/h/"worktrees"/KEY/".itervox/review"/KEY/"cix-reviewer/verdict.json"
        self.verdict.parent.mkdir(parents=True)
        self.verdict.write_text('{"verdict":"approve","reasons":["exact"]}')
        self.verdict.chmod(0o600)
        self.review["reviewedVerdictSHA"]=hashlib.sha256(self.verdict.read_bytes()).hexdigest()
        self.scoped["api"]=lambda endpoint,*_:dict(object=dict(sha=self.new)) if endpoint.endswith("/develop") else dict(merge_base_commit=dict(sha=BASE)) if "/compare/" in endpoint else self.prs
        self.record=self.m["record_reviewed_base_advance"]
    def produce(self):
        return self.record("cix-public",self.item,self.run,self.stage,self.scoped,self.receiver,self.new)
    def test_exact_private_unsent_before_rebase_request(self):
        self.assertTrue(self.produce())
        p=self.receipts/("base-advanced-"+HEAD+".json");side=Path(str(p)+".unsent")
        r=json.loads(p.read_bytes());s=json.loads(side.read_bytes())
        self.assertEqual(r["unsent_evidence_sha256"],hashlib.sha256(side.read_bytes()).hexdigest())
        self.assertEqual(r["new_base"],self.new);self.assertEqual(r["stage_run_id"],RUN)
        self.assertEqual(r["reviewed_verdict_sha256"],self.review["reviewedVerdictSHA"])
        self.assertEqual(s,self.m["reviewed_rebase_unsent"](r,s["run_identity"]))
        self.assertEqual(p.stat().st_mode&0o777,0o600);self.assertEqual(side.stat().st_mode&0o777,0o600)
        original=p.read_bytes()
        self.assertTrue(self.produce());self.assertEqual(p.read_bytes(),original)
        self.assertFalse(self.receiver.effects)
    def moving_fixture(self):
        p=self.receipts/("base-advanced-"+HEAD+".json");side=Path(str(p)+".unsent")
        self.assertTrue(self.produce())
        original=(p.read_bytes(),side.read_bytes());retained=self.new;self.new="a"*40
        self.assertNotEqual(retained,self.new)
        original_run=self.scoped["run"]
        self.scoped["run"]=lambda *args,**kw:b"rust/cix-native/Makefile\0" if "diff-tree" in args else original_run(*args,**kw)
        return p,side,original,retained
    def test_existing_b1_receipt_preserved_when_b2_disjoint(self):
        p,side,original,retained=self.moving_fixture()
        calls=[]
        def proof(scoped,stage,old,live,paths):
            calls.append((old,live,paths))
        with patch.dict(self.record.__globals__,prepared_develop_proof=proof):
            self.assertTrue(self.produce());self.assertTrue(self.produce())
        self.assertEqual(calls,[(retained,self.new,["rust/cix-native/Makefile"])]*2)
        self.assertEqual((p.read_bytes(),side.read_bytes()),original)
        self.assertFalse(self.receiver.effects)
    def test_side_only_crash_completes_same_target_not_latest(self):
        p,side,original,retained=self.moving_fixture()
        p.unlink()
        with patch.dict(self.record.__globals__,prepared_develop_proof=lambda *a:None):
            self.assertTrue(self.produce())
        self.assertEqual((p.read_bytes(),side.read_bytes()),original)
        self.assertFalse(self.receiver.effects)
    def test_unknown_or_conflicting_original_stays_held(self):
        p,side,original,retained=self.moving_fixture()
        def conflict(*args):raise SystemExit("intervening source touch or divergent ancestry")
        with patch.dict(self.record.__globals__,prepared_develop_proof=conflict):
            with self.assertRaises(SystemExit):self.produce()
        self.assertEqual((p.read_bytes(),side.read_bytes()),original)
        side.unlink()
        with self.assertRaises(SystemExit):self.produce()
        self.assertEqual(p.read_bytes(),original[0]);self.assertFalse(side.exists())
    def test_retained_side_identity_and_fresh_effect_denied_on_motion(self):
        p,side,original,retained=self.moving_fixture()
        bad=json.loads(original[1]);bad["identifier"]="UIF-OTHER"
        side.write_text(json.dumps(bad))
        with patch.dict(self.record.__globals__,prepared_develop_proof=lambda *a:None):
            with self.assertRaises(SystemExit):self.produce()
        side.write_bytes(original[1]);self.ref=b"unexpected public ref"
        with patch.dict(self.record.__globals__,prepared_develop_proof=lambda *a:None):
            with self.assertRaises(SystemExit):self.produce()
        self.assertEqual((p.read_bytes(),side.read_bytes()),original)
    def test_uncertain_or_existing_external_effect_refused(self):
        for obj,field,value in ((self.receiver,"prior","settled"),(self,"ref",b"existing"),
                                (self,"prs",[{"number":17}]),(self,"links",{"https://github.com/"+REPO+"/pull/17"})):
            old=getattr(obj,field);setattr(obj,field,value)
            try:
                with self.assertRaises(SystemExit):self.produce()
            finally:setattr(obj,field,old)
        self.assertFalse(list(self.receipts.iterdir()))
    def test_existing_prepared_original_never_replaced(self):
        p=self.receipts/("create-"+HEAD+".json");p.write_text("{}")
        self.assertFalse(self.produce());self.assertEqual(list(self.receipts.iterdir()),[p])
    def test_changed_verdict_cannot_authorize_rebase(self):
        self.verdict.write_text('{"verdict":"block"}')
        with self.assertRaises(SystemExit):self.produce()
        self.assertFalse(list(self.receipts.iterdir()))

if __name__=="__main__":unittest.main()
