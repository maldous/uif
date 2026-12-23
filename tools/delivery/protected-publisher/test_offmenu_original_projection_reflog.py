"""Exact old single-parent legacy journal witness, no model approval inference."""
import copy,hashlib,runpy,unittest
from pathlib import Path
sha=lambda b:hashlib.sha256(b).hexdigest()
class OffMenuOriginalReflog(unittest.TestCase):
    def setUp(self):
        self.verify=runpy.run_path(str(Path(__file__).parent/'finish-document'))['verify_offmenu_original_projection_reflog']
        self.source=dict(runID="run-0123456789abcdef",StartedAt="2026-12-23T19:00:01.232123456+11:00",FinishedAt="2026-12-23T19:05:03.456+11:00")
        self.pinned=dict(identifier="UIF-987654",native_launch={"run_id":self.source["runID"]})
        self.plan=dict(shape="old-single-parent",old_base="a"*40,old_base_tree="b"*40,retained_base="a"*40,
                       retained_head="c"*40,original_author_head="c"*40,new_base="d"*40)
        self.raw=(self.plan["retained_head"]+"\tHEAD@{2026-12-23T19:04:59+11:00}\tcommit: UIF-987654 Update related files\n"
                  +self.plan["old_base"]+"\tHEAD@{2026-12-23T19:00:01+11:00}\treset: moving to HEAD\n"
                  +self.plan["old_base"]+"\tHEAD@{2026-12-23T19:00:01+11:00}\t\n").encode()
        self.witness=dict(original_run_id=self.source["runID"],reflog_sha256=sha(self.raw),
                          old_base=self.plan["old_base"],old_base_tree=self.plan["old_base_tree"],original_head=self.plan["original_author_head"])
    def check(self,witness=None,plan=None,raw=None):
        return self.verify(self.witness if witness is None else witness,self.plan if plan is None else plan,
                           self.raw if raw is None else raw,self.source,self.pinned)
    def test_exact_three_dated_original_rows(self):
        self.check()
        for field,value in (("original_run_id","run-feed"),("old_base","f"*40),("old_base_tree","f"*40),("original_head","f"*40),("reflog_sha256","f"*64)):
            with self.subTest(field=field),self.assertRaises(SystemExit):self.check(witness=dict(self.witness,**{field:value}))
    def test_tampered_even_rehashed_action_or_time_refused(self):
        cases=[self.raw.replace(b"reset: moving to HEAD",b"commit: replay"),self.raw+b"\n",
               self.raw.replace(b"19:04:59",b"19:05:04"),self.raw.replace(b"19:00:01",b"18:59:59"),
               self.raw.replace(b"19:04:59",b"19:00:00"),self.raw.replace(b"UIF-987654",b"UIF-999999")]
        for raw in cases:
            with self.subTest(raw=sha(raw)),self.assertRaises(SystemExit):self.check(raw=raw,witness=dict(self.witness,reflog_sha256=sha(raw)))
    def test_shape_not_relabelled(self):
        for k,v in (("shape","native-clean-merge"),("retained_head","f"*40),("retained_base","f"*40),("new_base","a"*40)):
            with self.subTest(k=k),self.assertRaises(SystemExit):self.check(plan=dict(self.plan,**{k:v}))
