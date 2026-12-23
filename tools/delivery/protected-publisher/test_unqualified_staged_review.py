"""A parked incomplete source review may elect a reviewer but never approve."""
import pathlib,tempfile,runpy,unittest,json,hashlib
from unittest.mock import patch
P=pathlib.Path
sha=lambda b:hashlib.sha256(b).hexdigest()

class UnqualifiedStage(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(P(__file__).parent/"finish-document"));self.g=self.m["verify_unqualified_staged_reviewer"].__globals__
        self.root=P(self.enterContext(tempfile.TemporaryDirectory()))
        self.reg=self.root/"repository-routes";self.reg.mkdir(mode=0o700)
        self.uid="72727272-7272-4727-8727-727272727272";key="UIF-987654";role="cix-reviewer"
        self.stage=dict(issue_id=self.uid,identifier=key,route_key="cix-public-general",repository="https://github.com/cix-project/cix.git",
                        stage="/fixture/outgoing.git",branch="feature/uif-987654-fixture",run_id="run-aa01",
                        base="a"*40,head="b"*40,tree="c"*40,handoff_sha256="d"*64)
        self.staged=dict(self.stage,paths=["rust/cix-native/tests/example.rs"])
        self.author=dict(Identifier=key,Title="fixture",runID="run-aa01",agentSessionID="original",Kind="",Status="succeeded")
        self.expected="review:cix-reviewer";prior="run-aa02"
        self.oldclaim=dict(stage=self.expected,run_id=prior,role_profile=role,profile="pool",backend="opencode",pool="shared",host="",
                           command_sha256="e"*64,session="parked-review")
        core=dict(issue_id=self.uid,identifier=key,branch_name=self.stage["branch"],route=dict(key="cix-public-general",
                  clone_url=self.stage["repository"],reviewer_profile=role))
        before=dict(core,native_stages={self.expected:self.oldclaim})
        self.old=dict(Identifier=key,Title="fixture",Kind="reviewer",Status="input_required",runID=prior,
                      nativeOriginalRunID=prior,nativeClaimStage=self.expected,agentSessionID="parked-review",
                      nativeExitSessionID="parked-review",profileName=role,Backend="opencode",TotalTokens=12,TurnCount=1,
                      branchName=self.stage["branch"],repositoryRoute=before,
                      StartedAt="2026-12-23T01:00:01Z",FinishedAt="2026-12-23T01:00:02Z")
        self.hostid="run-"+sha((self.uid+"\0"+prior+"\0source-review-unqualified:").encode())[:16]
        self.slot="source-review-unqualified:"+prior;self.newstage="review:cix-reviewer:source-unqualified:"+prior
        self.marker={k:self.oldclaim[k] for k in ("role_profile","profile","backend","pool","host","command_sha256")}
        self.marker.update(stage=self.slot,run_id=self.hostid,correction_author_run_id=prior,
                           correction_base=self.stage["base"],correction_head=self.stage["head"],correction_tree=self.stage["tree"])
        self.question=dict(IssueID=self.uid,Identifier=key,BranchName=self.stage["branch"],SessionID=self.old["agentSessionID"],Reviewer=True,
                           ProfileName=role,Backend="opencode",QuestionCommentKey="exact-question",QueuedAt="2026-12-23T01:00:02Z",
                           Context="- Reviewed change: `rust/cix-native/tests/example.rs` adding fixture.\n- Findings: No correctness issues found.\n- Verdict written and verified at: `/work/.itervox/review/"+key+"/"+role+"/verdict.json` (`approve`).")
        self.baseline=dict(head=self.stage["head"],tree=self.stage["tree"],status_captured=True,reflog_captured=True,dirty={},remote_refs={},reflog_count=1)
        self.stem=self.reg/("source-review-unqualified-"+sha((self.uid+"\0"+prior).encode()))
        values=dict(history=self.old,input=self.question,route=before,baseline=self.baseline,verdict=dict(verdict="approve",reasons=[],comments=[]),
                     comments=[],stage=self.stage)
        for name,value in values.items():self.write(self.stem.with_suffix("."+name),value)
        self.stem.with_suffix(".detector").write_text('time=2026-12-23T01:00:02Z level=INFO msg="worker: fallback detector queued issue for user input" issue_id='+self.uid+' issue_identifier='+key+' reason="mentions confirmation or approval; includes reply options"');self.stem.with_suffix(".detector").chmod(0o600)
        self.model=self.reg/("model-turn-"+sha(self.uid.encode())+"-"+sha(prior.encode())+".json")
        self.write(self.model,dict(run_id=prior,issue_id=self.uid,phase="finished",exit=0,role="review",role_original_run=prior,
                                  stage=self.expected,role_profile=role,turn=1,session="",stream_sha256="a"*64))
        self.receipt=dict(version=1,phase="completed-unqualified-staged-review",issue_id=self.uid,identifier=key,source_run_id=prior,
                      source_stage=self.expected,source_session=self.old["agentSessionID"],host_run_id=self.hostid,author_run_id=self.author["runID"],
                      stage_run_id=self.stage["run_id"],base=self.stage["base"],head=self.stage["head"],tree=self.stage["tree"],
                      stage_intent_sha256=sha(self.stem.with_suffix(".stage").read_bytes()),model_sha256=sha(self.model.read_bytes()),
                      question_key=self.question["QuestionCommentKey"],
                      **{n+"_sha256":sha(self.stem.with_suffix("."+n).read_bytes()) for n in ("history","input","route","baseline","verdict","detector","comments")})
        self.write(self.stem.with_suffix(".json"),self.receipt);digest=sha(self.stem.with_suffix(".json").read_bytes())
        self.marker["correction_failure_sha256"]=digest
        host_route=dict(core,native_stages={self.expected:self.oldclaim,self.slot:self.marker})
        self.host=dict(Identifier=key,Title="fixture",Kind="review-unqualified",Status="succeeded",runID=self.hostid,SessionID=self.hostid,
                       nativeOriginalRunID=prior,nativeSourceReviewRecovery=True,nativeSourceReviewSourceRunID=prior,nativeSourceReviewReceiptSHA256=digest,
                       branchName=self.stage["branch"],profileName=role,Backend="opencode",repositoryRoute=host_route,
                       StartedAt="2026-12-23T01:00:03Z",FinishedAt="2026-12-23T01:00:03Z",TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0)
        newclaim=dict(self.oldclaim,stage=self.newstage,run_id="run-aa03",session="new-review")
        self.pinned=dict(core,native_stages=dict(host_route["native_stages"],**{self.newstage:newclaim}))
        self.final=dict(Identifier=key,Title="fixture",Kind="reviewer",Status="succeeded",runID="run-aa03",nativeClaimStage=self.newstage,
                        agentSessionID="new-review",StartedAt="2026-12-23T01:00:04Z",repositoryRoute=self.pinned)
        self.history=[self.author,self.old,self.host,self.final]
        self.enterContext(patch.dict(self.g,state=self.root,read=lambda _ :self.history,
                                     native_route_history=lambda *_a,**_k:None,match_native_role=lambda *_a,**_k:True))
    def write(self,p,v):p.write_text(json.dumps(v));p.chmod(0o600)
    def verify(self):return self.m["verify_unqualified_staged_reviewer"](self.pinned,self.author,self.final,self.staged,self.expected)
    def test_retained_host_requires_every_exact_archive_and_no_model(self):
        self.assertEqual(self.verify(),self.newstage)
        for path in [self.stem.with_suffix("."+name) for name in ("json","history","input","route","baseline","verdict","detector","comments","stage")]+[self.model]:
            orig=path.read_bytes();path.write_bytes(orig+b" ")
            with self.assertRaises((SystemExit,ValueError)):self.verify()
            path.write_bytes(orig)
        self.host["reviewVerdict"]="approve"
        with self.assertRaises(SystemExit):self.verify()
        self.host.pop("reviewVerdict")
        self.final["agentSessionID"]=self.old["agentSessionID"]
        with self.assertRaises(SystemExit):self.verify()
        self.final["agentSessionID"]="new-review"
        self.assertEqual(self.verify(),self.newstage)

if __name__=="__main__":unittest.main()
