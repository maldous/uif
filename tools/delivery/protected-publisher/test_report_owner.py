"""Exact reviewed source-free report, using real disposable Git + custody."""
import hashlib,json,os,runpy,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
H=Path(__file__).parent
UID="72727272-7272-4727-8727-727272727272"
KEY="UIF-987654"
OWNER="ba297b04-d7be-4b25-b9ae-27cecdf3d411"
PROJECT="9015ca89-b012-4b29-98f9-dbc17c9b8eb6"
TEAM="53f584e7-70a1-4b1e-b982-b815210e47d4"
BRANCH="feature/uif-987654-fixture"
DESCRIPTION="Read-only: compare current public results and report; do not edit."
BODY="Read-only report: exact source comparison."
sha=lambda b:hashlib.sha256(b).hexdigest()
class ReportOwner(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.svc=root/"service";self.state=self.svc/"state/.itervox"
        self.reg=self.state/"repository-routes";self.reg.mkdir(parents=True,mode=0o700)
        self.logs=self.svc/"logs";self.logs.mkdir()
        self.m=runpy.run_path(str(H/"finish-document"));self.g=self.m["verify_report_original"].__globals__
        self.enterContext(patch.dict(self.g,svc=self.svc,state=self.state))
        routebase=self.svc/"home/.local/share/uif/local-inference/project-routes/cix-public-general"
        key=sha(UID.encode());self.work=routebase/"workspaces/issues"/key/"worktrees"/KEY;self.work.mkdir(parents=True)
        self.stage=routebase/"outgoing.git";self.stage.mkdir(mode=0o700)
        self.env=dict(PATH="/usr/bin:/bin",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null",GIT_AUTHOR_NAME="Fixture",GIT_AUTHOR_EMAIL="fixture@example.invalid",GIT_COMMITTER_NAME="Fixture",GIT_COMMITTER_EMAIL="fixture@example.invalid")
        self.git("init","-b","develop");(self.work/"source.md").write_text("public source\n");self.git("add","source.md");self.git("commit","-m","fixture base")
        base=self.git("rev-parse","HEAD");tree=self.git("rev-parse","HEAD^{tree}");self.git("update-ref","refs/remotes/origin/develop",base);self.git("switch","-c",BRANCH)
        subprocess.run(["git","init","--bare",str(self.stage)],env=self.env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
        route=dict(key="cix-public-general",team_id=TEAM,project_id=PROJECT,clone_url="https://github.com/cix-project/cix.git",base_branch="develop",reviewer_profile="cix-reviewer",source_owner_id=OWNER,source_explicit_repository=True,root=str(routebase/"workspaces"),staging_url=str(self.stage))
        auth=dict(owner_id=OWNER,issue_id=UID,team_id=TEAM,project_id=PROJECT,repository=route["clone_url"],public=True,ordinary_source=False,evidence_only=True,description_sha256=sha(DESCRIPTION.encode()))
        launch=dict(run_id="run-a1",profile="shared",backend="opencode",pool="free",host="",command_sha256="a"*64,session="author-session")
        self.record=dict(issue_id=UID,identifier=KEY,route_key=route["key"],repository=route["clone_url"],branch=BRANCH,run_id="run-a1",base=base,tree=tree,description_sha256=auth["description_sha256"],handoff_sha256=sha(BODY.encode()),contents=BODY)
        self.evidence=self.reg/("evidence-"+key+".json");self.evidence.write_text(json.dumps(self.record,separators=(",",":")));self.evidence.chmod(0o600);raw=self.evidence.read_bytes()
        claim=dict(launch,stage="review:cix-reviewer",role_profile="cix-reviewer",run_id="run-b2",session="review-session",reviewed_evidence_sha=self.record["handoff_sha256"],reviewed_evidence_input_sha=sha(raw))
        original=dict(issue_id=UID,identifier=KEY,branch_name=BRANCH,route=route,source_authority=auth,native_launch=launch)
        pinned=dict(original,native_stages={"review:cix-reviewer":claim})
        self.routepath=self.reg/("route-"+key+".json");self.write(self.routepath,pinned)
        self.verdict=self.work/".itervox/review"/KEY/"cix-reviewer/verdict.json";self.verdict.parent.mkdir(parents=True);self.write(self.verdict,dict(verdict="approve",reasons=["fixture independent comparison"]))
        common=dict(Identifier=KEY,Title=KEY,Status="succeeded",branchName=BRANCH,nativeProviderProfile="shared",Backend="opencode",pool="free",WorkerHost="",TurnCount=1,TotalTokens=20)
        self.run=dict(common,repositoryRoute=original,Kind="",runID="run-a1",nativeOriginalRunID="run-a1",profileName="shared",agentSessionID="author-session",FinishedAt="2026-12-23T01:00:00Z",evidencePending={k:v for k,v in self.record.items() if k!="contents"})
        self.reviewer=dict(common,repositoryRoute=pinned,Kind="reviewer",runID="run-b2",nativeOriginalRunID="run-b2",profileName="cix-reviewer",agentSessionID="review-session",StartedAt="2026-12-23T01:00:01Z",nativeClaimStage="review:cix-reviewer",reviewVerdict="approve",reviewNoSourceStage=True,reviewedHead=base,reviewedTree=tree,reviewedEvidenceSHA=self.record["handoff_sha256"],reviewedEvidenceInputSHA=sha(raw),reviewedVerdictSHA=sha(self.verdict.read_bytes()))
        self.history=self.logs/"history.json";self.write(self.history,[self.run,self.reviewer])
        for mid,role,stage,profile in (("run-a1","read","evidence","shared"),("run-b2","review","review:cix-reviewer","cix-reviewer")):
            self.write(self.reg/("model-turn-"+key+"-"+sha(mid.encode())+".json"),dict(run_id=mid,issue_id=UID,role_original_run=mid,role=role,stage=stage,role_profile=profile,phase="finished",exit=0,turn=1,session="",stream_sha256="b"*64))
        self.item=dict(ID=UID,Identifier=KEY,Title=KEY,Description=DESCRIPTION,TeamID=TEAM,TeamKey="UIF",ProjectID=PROJECT,RouteIdentityKnown=True,State="In Review")
        self.write(self.state/"tracker_store.json",dict(Issues={UID:self.item}));self.write(self.state/"outbox.json",[])
        self.remote_state="In Review";self.comments={};self.effects=[];self.fail=None
        self.enterContext(patch.dict(self.g,linear=self.linear,operator=self.operator))
        from custody_receiver import Authority,Receiver
        rc=root/"receipts";rc.mkdir(mode=0o700);self.enterContext(patch.dict(self.g["pub"],RECEIPTS=rc));self.authority=Authority(rc,boot_id="fixture");self.receiver=Receiver(self.authority,self.authority.acquire("fixture",eligible=True,ttl_seconds=120))
    def git(self,*args):return subprocess.check_output(["git","-C",str(self.work),*args],env=self.env,stderr=subprocess.DEVNULL).decode().strip()
    def write(self,p,obj):p.write_text(json.dumps(obj));p.chmod(0o600)
    def linear(self,q,**v):
        if "commentCreate" in q:
            self.effects.append("comment")
            if self.fail=="comment-before":self.fail=None;raise TimeoutError("unknown before remote outcome")
            c=dict(id=v["id"],body=v["body"],user=dict(id=OWNER),issue=dict(id=v["issueId"]))
            self.comments[v["id"]]=c
            if self.fail=="comment":self.fail=None;raise TimeoutError("lost response")
            return dict(commentCreate=dict(success=True,comment=c))
        if "comments(filter:" in q:
            return dict(comments=dict(nodes=[self.comments[v["key"]]] if v["key"] in self.comments else []))
        issue=dict(id=UID,identifier=KEY,title=KEY,description=DESCRIPTION,branchName=BRANCH,creator=dict(id=OWNER),
                   history=dict(nodes=[],pageInfo=dict(hasNextPage=False)),state=dict(name=self.remote_state),
                   team=dict(id=TEAM,key="UIF"),project=dict(id=PROJECT),archivedAt=None,trashed=False,assignee=None,delegate=None)
        for k in ("attachments","children","inverseRelations"):issue[k]=dict(nodes=[],pageInfo=dict(hasNextPage=False))
        return dict(viewer=dict(id=OWNER),issue=issue)
    def operator(self,endpoint,**kwargs):
        if endpoint=="state":return dict(dispatchPaused=False,paused=[],running=[],retrying=[])
        self.assertEqual(endpoint,"issues/"+KEY+"/state");self.assertEqual(kwargs,dict(data=dict(state="Done"),method="PATCH"))
        self.effects.append("state");self.remote_state="Done"
        if self.fail=="state":self.fail=None;raise TimeoutError("lost response")
        return dict(success=True)
    def settle(self):return self.m["settle_report"](self.item,self.run,effect_receiver=self.receiver)
    def test_reviewed_report_comment_then_done_same_original(self):
        proof=self.m["verify_report_original"](self.item,self.run);key=self.m["report_operation"](proof,"comment")[-1]
        self.assertEqual(self.settle()["comment_id"],key);self.assertEqual(self.settle()["action"],"no replay")
        self.assertEqual(self.effects,["comment","state"]);self.assertEqual(self.comments[key]["body"],BODY)
    def test_lost_comment_response_observed_never_replayed(self):
        self.fail="comment"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.settle()["state"],"Done");self.assertEqual(self.effects,["comment","state"])
    def test_unknown_comment_without_destination_never_replayed(self):
        self.fail="comment-before"
        with self.assertRaises(TimeoutError):self.settle()
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,["comment"]);self.assertEqual(self.remote_state,"In Review")
    def test_recovery_observer_matches_exact_key_and_report(self):
        proof=self.m["verify_report_original"](self.item,self.run);op=self.m["report_operation"](proof,"comment")
        self.fail="comment"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.m["recovery_route"](op),"linear_report")
        self.assertEqual(self.m["observe_original_report"](op),op)
        self.assertEqual(self.receiver.reconcile(op,lambda k:(k,"observed") if self.m["observe_original_report"](k)==k else None),op)
        self.assertEqual(self.settle()["state"],"Done");self.assertEqual(self.effects,["comment","state"])
    def test_lost_state_response_readback_never_replayed(self):
        self.fail="state"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.settle()["action"],"no replay");self.assertEqual(self.effects,["comment","state"])
    def test_done_after_native_checkout_cleanup_uses_retained_acceptance(self):
        import shutil
        self.assertEqual(self.settle()["state"],"Done")
        shutil.rmtree(self.work)
        self.assertEqual(self.settle()["action"],"no replay")
        self.assertEqual(self.effects,["comment","state"])
    def test_noncanonical_review_input_refused(self):
        self.write(self.evidence,self.record)
        with self.assertRaisesRegex(SystemExit,"canonical native review input differs"):self.settle()
        self.assertEqual(self.effects,[])
    def test_edited_report_or_reviewer_denied(self):
        self.write(self.evidence,dict(self.record,contents="different"))
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,[])
    def test_unreviewed_no_stage_never_settled(self):
        self.write(self.history,[self.run])
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,[])
    def test_source_change_or_outgoing_ref_refused(self):
        (self.work/"source.md").write_text("changed")
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,[])
    def test_conflicting_keyed_comment_cannot_settle(self):
        proof=self.m["verify_report_original"](self.item,self.run);key=self.m["report_operation"](proof,"comment")[-1]
        self.comments[key]=dict(id=key,body="different",user=dict(id=OWNER),issue=dict(id=UID))
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,[])
