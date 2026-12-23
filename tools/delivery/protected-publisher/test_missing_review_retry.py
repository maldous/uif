"""Malformed reviewer artifact never grants publication custody."""
from copy import deepcopy
import hashlib
from pathlib import Path
import runpy,tempfile,unittest
from unittest.mock import patch
H=Path(__file__).parent
UID="00000000-0000-4000-8000-000000009001"
KEY="UIF-9001"
HEAD="a"*40
TREE="b"*40
BRANCH="feature/uif-9001-test"

class MissingReview(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(H/"finish-document"));self.verify=self.m["validate_cix_reviewer"]
        root=Path(self.enterContext(tempfile.TemporaryDirectory()));reg=root/"repository-routes";reg.mkdir(mode=0o700)
        self.source=dict(Identifier=KEY,runID="run-abcd",Status="succeeded",Kind="",agentSessionID="author")
        self.stage=dict(head=HEAD,tree=TREE,branch=BRANCH)
        self.old_stage="review:cix-reviewer";self.retry_stage="review:cix-reviewer:retry:run-abce"
        def row(id,stage,session,verdict):
            return dict(Identifier=KEY,runID=id,Status="succeeded",Kind="reviewer",reviewVerdict=verdict,
                        reviewedHead=HEAD,reviewedTree=TREE,nativeClaimStage=stage,nativeOriginalRunID=id,
                        nativeProviderProfile="provider",profileName="cix-reviewer",agentSessionID=session,branchName=BRANCH,
                        Backend="opencode",pool="shared",WorkerHost="",repositoryRoute={})
        self.old=row("run-abce",self.old_stage,"old","block")
        self.old.update(reviewArtifactMissing=True,reviewedVerdictSHA=hashlib.sha256(b"{}\n").hexdigest())
        self.retry=row("run-abcf",self.retry_stage,"new","approve")
        def claim(row):
            return dict(role_profile="cix-reviewer",run_id=row["runID"],profile="provider",session=row["agentSessionID"],
                        backend="opencode",pool="shared",host="",stage=row["nativeClaimStage"])
        self.pinned=dict(identifier=KEY,issue_id=UID,route={"reviewer_profile":"cix-reviewer"},
                         native_stages={self.old_stage:claim(self.old),self.retry_stage:claim(self.retry)})
        self.history=[self.source,self.old,self.retry]
        self.file=reg/("review-missing-"+hashlib.sha256(UID.encode()).hexdigest()+"-"+self.old["runID"]+".json")
        self.file.write_bytes(b"{}\n");self.file.chmod(0o600)
        self.enterContext(patch.dict(self.verify.__globals__,state=root,read=lambda _:self.history,native_route_history=lambda *a,**kw:None))
    def test_missing_then_distinct_exact_retry(self):
        self.assertEqual(self.verify(self.pinned,self.source,self.retry,self.stage,verdict="approve"),self.retry)
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.source,self.old,self.stage,verdict="block")
    def test_wrong_placeholder_head_or_session_is_held(self):
        for row,key,value in ((self.old,"reviewedHead","c"*40),(self.old,"reviewArtifactMissing",False),(self.retry,"agentSessionID","old")):
            old=row[key];row[key]=value
            try:
                with self.assertRaises(SystemExit):self.verify(self.pinned,self.source,self.retry,self.stage,verdict="approve")
            finally:row[key]=old
        self.file.write_bytes(b'{"verdict":"block"}\n')
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.source,self.retry,self.stage,verdict="approve")

if __name__=="__main__":unittest.main()
