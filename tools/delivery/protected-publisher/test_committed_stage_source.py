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
    def test_host_marker_may_retain_exact_original_role_not_substitute(self):
        self.old["native_launch"]["role_profile"]="p"
        self.source["repositoryRoute"]=self.old
        receipt=json.loads(self.receipt.read_text())
        receipt.update(route_sha256=digest(self.file(self.stem+".route",self.old).read_bytes()),
                       history_sha256=digest(self.file(self.stem+".history",self.source).read_bytes()))
        self.receipt.write_bytes(encode(receipt))
        claim=self.pinned["native_stages"]["committed-stage:"+S]
        claim.update(role_profile="p",correction_failure_sha256=digest(self.receipt.read_bytes()))
        self.host["nativeCommittedStageEvidenceSHA256"]=digest(self.receipt.read_bytes())
        self.assertEqual(self.m["native_route_history"](self.pinned,self.pinned,self.host)[0],self.source)
        claim["role_profile"]="wrong-reviewer-role"
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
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
    def test_same_daemon_dashboard_identity_retains_distinct_host_custody(self):
        self.source["AppSessionID"]="a"*32
        self.host["AppSessionID"]="a"*32
        receipt=json.loads(self.receipt.read_text())
        receipt["history_sha256"]=digest(self.file(self.stem+".history",self.source).read_bytes())
        self.receipt.write_bytes(encode(receipt))
        self.host["nativeCommittedStageEvidenceSHA256"]=digest(self.receipt.read_bytes())
        self.pinned["native_stages"]["committed-stage:"+S]["correction_failure_sha256"]=digest(self.receipt.read_bytes())
        self.assertEqual(self.verify(self.pinned,self.pinned,self.host)[0],self.source)
        self.host["AppSessionID"]="not-a-daemon-id"
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
        self.host["AppSessionID"]="a"*32;self.host["agentSessionID"]="source-session"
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
    def test_exact_same_session_resume_retains_both_model_journals(self):
        initial="run-1234";self.old["native_launch"]["run_id"]=initial
        self.source.update(nativeOriginalRunID=initial,nativeResumed=True,TurnCount=2,TotalTokens=2,
                           nativeExitSessionID="source-session",StartedAt="2026-12-23T02:00:00Z")
        prior=dict(self.source,runID=initial,nativeOriginalRunID=initial,nativeResumed=False,TurnCount=1,TotalTokens=1,
                   StartedAt="2026-12-23T01:00:00Z",FinishedAt="2026-12-23T01:59:00Z")
        initial_model=dict(issue_id=UID,run_id=initial,role_original_run=initial,role="edit",stage="",session="",turn=1,role_profile="p",phase="finished",exit=0,stream_sha256="a"*64)
        initial_file=self.file("model-turn-"+digest(UID.encode())+"-initial.json",initial_model)
        model=json.loads(self.model.read_text());model.update(session="source-session",turn=1,role_profile="p")
        self.model.write_bytes(encode(model))
        receipt=json.loads(self.receipt.read_text());receipt.update(
            route_sha256=digest(self.file(self.stem+".route",self.old).read_bytes()),
            history_sha256=digest(self.file(self.stem+".history",self.source).read_bytes()),
            model_sha256=digest(self.model.read_bytes()),
            continuation=dict(original_run_id=initial,original_history_sha256=digest(self.file(self.stem+".prior-history",prior).read_bytes()),
                              original_model_sha256=digest(initial_file.read_bytes()),session_sha256=digest(b"source-session")))
        self.receipt.write_bytes(encode(receipt))
        claim=self.pinned["native_stages"]["committed-stage:"+S]
        claim.update(resumed_original_run_id=initial,resumed_session_sha256=digest(b"source-session"),correction_failure_sha256=digest(self.receipt.read_bytes()))
        self.host["nativeCommittedStageEvidenceSHA256"]=digest(self.receipt.read_bytes())
        self.history=[prior,self.source,self.host]
        self.assertEqual(self.m["native_route_history"](self.pinned,self.pinned,self.host)[0],self.source)
        initial_file.write_bytes(encode(dict(initial_model,exit=1)))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_hosted_missing_review_retry_requires_exact_old_role_archive(self):
        oldid="run-abc12";newid="run-abc34"
        def role(run,stage,session,verdict):
            claim=dict(stage=stage,run_id=run,profile="p",role_profile="cix-reviewer",backend="opencode",pool="pool",host="",command_sha256="a"*64,session=session)
            self.pinned["native_stages"][stage]=claim
            return dict(Identifier=K,Kind="reviewer",Status="succeeded",runID=run,nativeOriginalRunID=run,nativeProviderProfile="p",profileName="cix-reviewer",Backend="opencode",pool="pool",WorkerHost="",agentSessionID=session,branchName=self.old["branch_name"],repositoryRoute=self.pinned,nativeClaimStage=stage,reviewVerdict=verdict,reviewedHead=self.host["publicationPending"]["head"],reviewedTree=self.host["publicationPending"]["tree"])
        missing=role(oldid,"review:cix-reviewer:committed:"+R,"review-missing","block")
        missing.update(reviewArtifactMissing=True,reviewedVerdictSHA=digest(b"{}\n"))
        retry=role(newid,"review:cix-reviewer:retry:"+oldid,"review-new","approve")
        self.history.extend((missing,retry))
        raw=self.reg/("review-missing-"+digest(UID.encode())+"-"+oldid+".json")
        raw.write_bytes(b"{}\n");raw.chmod(0o600)
        verify=self.m["validate_cix_reviewer"]
        self.assertEqual(verify(self.pinned,self.source,retry,self.host["publicationPending"],verdict="approve",committed_host=R),retry)
        raw.write_bytes(b'{"verdict":"block"}')
        with self.assertRaises(SystemExit):verify(self.pinned,self.source,retry,self.host["publicationPending"],verdict="approve",committed_host=R)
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

    def make_optional(self):
        import base64
        self.source.update(TurnCount=1,StartedAt="2026-12-23T01:00:00Z",FinishedAt="2026-12-23T01:01:00Z")
        self.q.update(QueuedAt="2026-12-23T01:00:59Z",Context="Regression source prepared.\n\nWould you like to proceed with any additional checks or actions?")
        line=('time=2026-12-23T01:00:59Z level=INFO msg="worker: fallback detector queued issue for user input" issue_id='+UID+' issue_identifier='+K+' reason="mentions continuing or proceeding; ends with a direct human-facing question"').encode()
        detector=self.reg/(self.stem+".detector");detector.write_bytes(line);detector.chmod(0o600)
        handoff=("Daemon-synthesized original handoff (completed model, optional completion question misclassified).\nOriginal author run: "+S+
            "\nThe following is the retained model summary/question; no verification results are inferred.\n\n"+self.q["Context"]+"\n").encode()
        self.file("handoff-"+digest((UID+"\0"+S).encode())+".json",dict(issue_id=UID,run_id=S,sha256=digest(handoff),contents=base64.b64encode(handoff).decode()))
        receipt=json.loads(self.receipt.read_text());receipt.update(phase="committed-author-optional-question-corrected",detector_sha256=digest(line),
            history_sha256=digest(self.file(self.stem+".history",self.source).read_bytes()),input_sha256=digest(self.file(self.stem+".input",self.q).read_bytes()))
        receipt["proof"]["handoff_sha256"]=digest(handoff);self.receipt.write_bytes(encode(receipt))
        self.pinned["native_stages"]["committed-stage:"+S]["correction_failure_sha256"]=digest(self.receipt.read_bytes())
        self.host["publicationPending"]["handoff_sha256"]=digest(handoff)
        self.host["nativeCommittedStageEvidenceSHA256"]=digest(self.receipt.read_bytes())
        return detector
    def make_retry(self):
        if not self.source.get("FinishedAt"):
            self.source["FinishedAt"]="2026-12-23T01:01:00Z"
            r=json.loads(self.receipt.read_text());r["history_sha256"]=digest(self.file(self.stem+".history",self.source).read_bytes());self.receipt.write_bytes(encode(r))
            self.pinned["native_stages"]["committed-stage:"+S]["correction_failure_sha256"]=digest(self.receipt.read_bytes())
            self.host["nativeCommittedStageEvidenceSHA256"]=digest(self.receipt.read_bytes())
        slot="committed-stage:"+S;retry_slot="committed-stage-retry:"+S
        prior_route=deepcopy(self.pinned);held=deepcopy(self.host);held.update(Status="stage_recovery_held",StartedAt="2026-12-23T01:02:00Z",FinishedAt="2026-12-23T01:02:01Z",repositoryRoute=prior_route)
        held.pop("publicationPending")
        retryid="run-aa55";stem=self.stem.replace("committed-stage-recovery-","committed-stage-retry-")
        retry=dict(json.loads(self.receipt.read_text()),phase="committed-author-stage-reservation-retry",host_run_id=retryid,prior_host_run_id=R,
                   prior_receipt_sha256=digest(self.receipt.read_bytes()),prior_held_history_sha256=digest(self.file(stem+".held-history",held).read_bytes()),retry_route_sha256=digest(self.file(stem+".route",prior_route).read_bytes()))
        raw=self.file(stem+".json",retry).read_bytes()
        self.pinned["native_stages"][retry_slot]=dict(self.pinned["native_stages"][slot],stage=retry_slot,run_id=retryid,correction_failure_sha256=digest(raw))
        self.host.update(runID=retryid,StartedAt="2026-12-23T01:02:03Z",nativeCommittedStageEvidenceSHA256=digest(raw),repositoryRoute=self.pinned)
        self.history=[self.source,held,self.host]
        return held,stem
    def test_historical_optional_detector_exact_handoff(self):
        detector=self.make_optional()
        self.assertEqual(self.verify(self.pinned,self.pinned,self.host)[0],self.source)
        detector.write_bytes(detector.read_bytes()+b" altered")
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_optional_question_cannot_demote_explicit_approval(self):
        self.make_optional()
        proof=json.loads(self.receipt.read_text())
        self.q["Context"]="Please approve.\n\nWould you like to proceed with any additional checks or actions?"
        with self.assertRaises(SystemExit):self.m["optional_committed_question"](self.source,self.q,(self.reg/(self.stem+".detector")).read_bytes(),proof)
    def test_reservation_retry_exact_held_history_no_model(self):
        held,stem=self.make_retry()
        self.assertEqual(self.m["native_route_history"](self.pinned,self.pinned,self.host)[0],self.source)
        self.file("model-turn-"+digest(UID.encode())+"-held.json",dict(issue_id=UID,run_id=held["runID"]))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_optional_then_reservation_retry_retains_both_originals(self):
        self.make_optional();held,stem=self.make_retry()
        self.assertEqual(self.m["native_route_history"](self.pinned,self.pinned,self.host)[0],self.source)
        self.file(stem+".held-history",dict(held,Status="succeeded"))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
