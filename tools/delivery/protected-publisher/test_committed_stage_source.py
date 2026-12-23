"""Exact host-only authority hold recovery cannot borrow a source or reviewer."""
from copy import deepcopy
import hashlib,json,runpy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

H=Path(__file__).parent
UID="72727272-7272-4727-8727-727272727272"
K="UIF-987654"
S="run-abcdef"
R="run-abcdef01"
def digest(raw):return hashlib.sha256(raw).hexdigest()
def encode(obj):return json.dumps(obj,separators=(",",":")).encode()

class CommittedStage(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.reg=self.tmp/"repository-routes";self.reg.mkdir(mode=0o700)
        self.stem="committed-stage-recovery-"+digest((UID+"\0"+S).encode())
        self.m=runpy.run_path(str(H/"finish-document"));self.verify=self.m["verify_native_committed_stage"]
        launch=dict(run_id=S,profile="p",backend="opencode",pool="pool",host="",command_sha256="a"*64,session="source-session")
        self.old=dict(issue_id=UID,identifier=K,branch_name="feature/uif-987654-test",
                      route=dict(key="cix-public",clone_url="https://github.com/cix-project/cix.git",staging_url=str(self.tmp/"stage"),reviewer_profile="cix-reviewer"),
                      native_launch=launch)
        self.source=dict(Identifier=K,Status="input_required",Kind="",runID=S,nativeOriginalRunID=S,agentSessionID="source-session",
                         nativeProviderProfile="p",profileName="p",Backend="opencode",pool="pool",WorkerHost="",branchName=self.old["branch_name"],repositoryRoute=self.old)
        self.q=dict(IssueID=UID,Identifier=K,SessionID="source-session",BranchName=self.old["branch_name"],Reviewer=False,
                    QuestionCommentKey="question",Context="Patches only (push: daemon): Itervox did not push this run's branch.\n- original source authority unavailable; preserve original custody\n\nFix the cause (or ask the agent to), then reply to resume; Itervox runs its checks again and pushes when the run ends.")
        model=dict(issue_id=UID,run_id=S,role_original_run=S,role="edit",stage="",phase="finished",exit=0,stream_sha256="b"*64)
        self.model=self.file("model-turn-"+digest(UID.encode())+"-test.json",model)
        proof=dict(head="b"*40,base="a"*40,tree="c"*40,patch_sha256="d"*64,handoff_sha256="e"*64)
        receipt=dict(version=1,phase="committed-author-stage-authority-corrected",issue_id=UID,identifier=K,source_run_id=S,host_run_id=R,source_stage="",source_session="source-session",
                     route_sha256=digest(self.file(self.stem+".route",self.old).read_bytes()),model_sha256=digest(self.model.read_bytes()),
                     history_sha256=digest(self.file(self.stem+".history",self.source).read_bytes()),input_sha256=digest(self.file(self.stem+".input",self.q).read_bytes()),
                     question_key="question",proof=proof)
        self.receipt=self.file(self.stem+".json",receipt)
        claim=dict(stage="committed-stage:"+S,run_id=R,profile="p",backend="opencode",pool="pool",host="",command_sha256="a"*64,
                   correction_author_run_id=S,correction_base=proof["base"],correction_head=proof["head"],correction_tree=proof["tree"],correction_failure_sha256=digest(self.receipt.read_bytes()))
        self.pinned=dict(self.old,native_stages={claim["stage"]:claim})
        stage=dict(issue_id=UID,identifier=K,route_key="cix-public",repository=self.old["route"]["clone_url"],stage=self.old["route"]["staging_url"],
                   branch=self.old["branch_name"],run_id=S,**{k:proof[k] for k in ("head","base","tree","handoff_sha256")})
        self.host=dict(Identifier=K,Status="succeeded",Kind="",runID=R,nativeOriginalRunID=S,nativeProviderProfile="p",profileName="p",Backend="opencode",pool="pool",WorkerHost="",
                       branchName=self.old["branch_name"],repositoryRoute=self.pinned,publicationPending=stage,nativeCommittedStageRecovery=True,nativeCommittedStageSourceRunID=S,
                       nativeCommittedStageEvidenceSHA256=digest(self.receipt.read_bytes()),TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0)
        self.history=[self.source,self.host]
        self.enterContext(patch.dict(self.verify.__globals__,state=self.tmp,read=lambda _:self.history))
    def file(self,name,obj):
        p=self.reg/name;p.write_bytes(encode(obj));p.chmod(0o600);return p
    def test_exact_host_original_and_evicted_source(self):
        self.assertEqual(self.m["native_route_history"](self.pinned,self.pinned,self.host)[0],self.source)
        self.history=[self.host]
        self.assertEqual(self.verify(self.pinned,self.pinned,self.host)[0],self.source)
        self.assertEqual(self.m["native_stage_source_run"](self.host),S)
    def test_dashboard_host_session_is_not_a_model_session(self):
        self.source["AppSessionID"]="a"*32
        # Existing immutable source fixture has no dashboard ID; only host
        # carries new dashboard metadata, not an agent execution identity.
        self.source.pop("AppSessionID")
        self.host["AppSessionID"]="b"*32
        self.assertEqual(self.verify(self.pinned,self.pinned,self.host)[0],self.source)
        self.host["agentSessionID"]="model-session"
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
        self.host.pop("agentSessionID")
        self.file("model-turn-"+digest(UID.encode())+"-host.json",dict(issue_id=UID,run_id=R))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_no_new_model_or_substitution(self):
        self.host["TotalTokens"]=1
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
        self.host["TotalTokens"]=0
        self.host["publicationPending"]["run_id"]=R
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_reject_user_question_or_different_source(self):
        self.file(self.stem+".input",dict(self.q,Context="which source?"))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_reviewer_must_use_committed_host_role(self):
        claim=dict(stage="review:cix-reviewer:committed:"+R,run_id="run-deadbeef",profile="p",role_profile="cix-reviewer",backend="opencode",pool="pool",host="",command_sha256="a"*64,session="review-session")
        self.pinned["native_stages"][claim["stage"]]=claim
        reviewer=dict(Kind="reviewer",Status="succeeded",runID=claim["run_id"],nativeOriginalRunID=claim["run_id"],nativeProviderProfile="p",profileName="cix-reviewer",Backend="opencode",pool="pool",WorkerHost="",agentSessionID="review-session",
                      branchName=self.old["branch_name"],repositoryRoute=self.pinned,nativeClaimStage=claim["stage"],reviewVerdict="approve",reviewedHead=self.host["publicationPending"]["head"],reviewedTree=self.host["publicationPending"]["tree"])
        verify=self.m["validate_cix_reviewer"]
        self.assertEqual(verify(self.pinned,self.source,reviewer,self.host["publicationPending"],verdict="approve",committed_host=R),reviewer)
        with self.assertRaises(SystemExit):verify(self.pinned,self.source,reviewer,self.host["publicationPending"],verdict="approve")
        reviewer["agentSessionID"]="source-session"
        with self.assertRaises(SystemExit):verify(self.pinned,self.source,reviewer,self.host["publicationPending"],verdict="approve",committed_host=R)
