"""Repeated existing prepared source host reservations, no public/model replay."""
import copy, hashlib, json, runpy, tempfile, unittest
from pathlib import Path

H=Path(__file__).parent
UID="00000000-0000-4000-8000-000000000099"; KEY="UIF-99"; PRIOR="run-abc"
STAGE="source-prepared-rebase:"+PRIOR
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(obj):return json.dumps(obj,separators=(",",":")).encode()
class PreparedRetryChain(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.reg=Path(self.tmp.name); self.verify=runpy.run_path(str(H/"finish-document"))["verify_prepared_rebase_retry_chain"]
        self.raw=b'{"synthetic":"same immutable owner receipt"}'
    def archive(self,run):
        return self.reg/("stage-rebase-history-"+sha((UID+"\0"+run).encode())+".json.retry-history")
    def write(self,p,raw):
        p.write_bytes(raw);p.chmod(0o600)
    def setup_chain(self,count):
        p=dict(issue_id=UID,identifier=KEY,branch_name="feature/uif-99-original",route={"reviewer_profile":"cix-reviewer"},native_stages={})
        run="run-"+sha(self.raw)[:16]
        claim=dict(stage=STAGE,run_id=run,profile="fixture",backend="opencode",pool="shared",host="",command_sha256="b"*64,correction_author_run_id=PRIOR,correction_base="c"*40,correction_head="d"*40,correction_tree="e"*40,correction_failure_sha256=sha(self.raw))
        rows=[]
        for i in range(count+1):
            p["native_stages"][claim["stage"]]=copy.deepcopy(claim)
            row={"Identifier":KEY,"runID":run,"Status":"stage_recovery_held" if i<count else "succeeded","nativeClaimStage":claim["stage"],"nativePreparedRebase":True,"nativeReviewedRebase":True,
                 "nativeReviewedRebaseSourceRunID":PRIOR,"nativeReviewedRebaseReceiptSHA256":sha(self.raw),"nativeOriginalRunID":PRIOR,"branchName":p["branch_name"],
                 "TurnCount":0,"TotalTokens":0,"InputTokens":0,"OutputTokens":0,"repositoryRoute":copy.deepcopy(p)}
            rows.append(row)
            if i<count:
                raw=enc(row);digest=sha(raw)
                prev=run;run="run-"+sha(self.raw+b"\0"+prev.encode()+b"\0"+digest.encode())[:16]
                claim=dict(claim,stage=STAGE+":retry:"+prev,run_id=run,prepared_rebase_predecessor_run_id=prev,prepared_rebase_predecessor_sha256=digest)
                self.write(self.archive(run),raw)
        return p,rows,claim
    def check(self,p,rows,claim,history=None):
        self.verify(p,rows[-1],claim,self.raw,rows if history is None else history,self.reg)
    def test_one_two_three_and_pruned_exact_hops(self):
        for n in (1,2,3):
            p,rows,c=self.setup_chain(n)
            self.check(p,rows,c)
            self.check(p,rows,c,[rows[-1]]) # immutable historical rows may age out
    def test_each_archive_missing_or_raw_tamper(self):
        p,rows,c=self.setup_chain(3)
        for row in rows[1:]:
            arch=self.archive(row["runID"]); raw=arch.read_bytes()
            self.write(arch,raw+b" ")
            with self.assertRaises(SystemExit):self.check(p,rows,c)
            arch.unlink()
            with self.assertRaises(SystemExit):self.check(p,rows,c)
            self.write(arch,raw)
        self.check(p,rows,c)
    def test_each_held_model_journal_rejected(self):
        p,rows,c=self.setup_chain(3)
        for row in rows:
            model=self.reg/("model-turn-"+sha(UID.encode())+"-"+row["runID"]+".json")
            self.write(model,enc({"run_id":row["runID"]}))
            with self.assertRaisesRegex(SystemExit,"executed model"):self.check(p,rows,c)
            model.unlink()
    def test_wrong_identity_tokens_session_and_order(self):
        p,rows,c=self.setup_chain(2)
        for k,v in (("Identifier","UIF-OTHER"),("TotalTokens",1),("agentSessionID","actual-session"),("nativeOriginalRunID","run-ba"),("publicationPending",{"head":"other"})):
            bad=copy.deepcopy(rows);bad[1][k]=v
            with self.assertRaises(SystemExit):self.check(p,rows,c,bad)
        with self.assertRaises(SystemExit):self.check(p,rows,c,[rows[1],rows[0],rows[2]])
        with self.assertRaises(SystemExit):self.check(p,rows,c,rows+[rows[1]])
    def test_cycle_and_wrong_marker(self):
        p,rows,c=self.setup_chain(3)
        bad=copy.deepcopy(c);bad["prepared_rebase_predecessor_run_id"]=rows[-1]["runID"]
        with self.assertRaises(SystemExit):self.check(p,rows,bad)
        bad=copy.deepcopy(p);bad["native_stages"][rows[1]["nativeClaimStage"]]["pool"]="wrong"
        with self.assertRaises(SystemExit):self.check(bad,rows,c)
        bad=copy.deepcopy(p);bad["native_stages"][STAGE]["stage"]=rows[1]["nativeClaimStage"]
        with self.assertRaises(SystemExit):self.check(bad,rows,c)
    def test_wrong_receipt_never_reuses_host_identity(self):
        p,rows,c=self.setup_chain(2)
        self.raw+=b" "
        with self.assertRaises(SystemExit):self.check(p,rows,c)
