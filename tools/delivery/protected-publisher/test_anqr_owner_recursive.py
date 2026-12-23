"""Exact ANQR lineage beyond the initial correction; no inferred history or repeated effect."""
import hashlib,json,pathlib,runpy,tempfile,unittest
from unittest.mock import patch

class ANQROwnerHistory(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(pathlib.Path(__file__).parent/"finish-document"))
        self.g=self.m["anqr_owner_history"].__globals__
        self.root=pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.reg=self.root/"repository-routes";self.reg.mkdir(mode=0o700)
        self.uid="72727272-7272-4727-8727-727272727272"
        self.ids=["run-aa01","run-aa02","run-aa03"]
        self.rows=[{"Identifier":"UIF-987654","runID":id,"branchName":"feature/fixture","FinishedAt":f"2026-12-23T12:00:0{i}Z","nativeClaimStage":"" if i==0 else "owner-correction:"+self.ids[i-1]} for i,id in enumerate(self.ids)]
        self.pinned=dict(issue_id=self.uid,identifier="UIF-987654",branch_name="feature/fixture",route={"key":"anqr-general"},
                         native_launch={"run_id":self.ids[0]},native_stages={r["nativeClaimStage"]:{"run_id":r["runID"],"correction_author_run_id":self.ids[i]} for i,r in enumerate(self.rows[1:])})
        self.g.update(state=self.root,svc=self.root)
        self.files=[]
        for row in self.rows:
            p=self.reg/("anqr-owner-history-"+hashlib.sha256((self.uid+"\0"+row["runID"]).encode()).hexdigest()+".json")
            p.write_text(json.dumps(dict(version=1,issue_id=self.uid,run_id=row["runID"],run=row)));p.chmod(0o600);self.files.append(p)

    def test_evicted_rows_only_from_exact_owner_pins(self):
        with patch.dict(self.g,read=lambda _:self.rows[-1:]):
            self.assertEqual(self.m["anqr_owner_history"](self.pinned),self.rows)
            self.files[0].unlink()
            with self.assertRaises(SystemExit):self.m["anqr_owner_history"](self.pinned)

    def test_pin_ring_conflict_and_unrelated_row_refused(self):
        for ring in ([dict(self.rows[0],agentSessionID="different"),*self.rows[1:]],
                     [*self.rows,dict(self.rows[0],runID="run-bbbb")],
                     [*self.rows,self.rows[-1]]):
            with self.subTest(ring=ring),patch.dict(self.g,read=lambda _:ring),self.assertRaises(SystemExit):
                self.m["anqr_owner_history"](self.pinned)

    def test_same_material_prior_failure_refuses_distinct_head_churn(self):
        verify=self.m["verify_owner_failure_archive"];r=self.rows[-1];r["repositoryRoute"]=self.pinned
        values=iter([(("typecheck",2,("TS1128",),("100644 blob "+"a"*40+"\tx.ts",)),"tree1","receipt1"),
                     (("typecheck",2,("TS1128",),("100644 blob "+"a"*40+"\tx.ts",)),"tree2","receipt2")])
        with patch.dict(self.g,verify_anqr_recursive_lineage=lambda *a,**k:self.rows,verify_owner_failure_archive=lambda *a,**k:next(values)):
            with self.assertRaisesRegex(SystemExit,"same ANQR terminal failure"):
                verify("anqr",{},r,self.pinned,None)

if __name__=="__main__":unittest.main()
