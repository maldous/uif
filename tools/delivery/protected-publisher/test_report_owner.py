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
        self.setup_report_fixture()
    def setup_report_fixture(self, *, route_key="cix-public-general", project=PROJECT,
                             repo="https://github.com/cix-project/cix.git", reviewer="cix-reviewer",
                             evidence_only=False):
        self.project=project
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.svc=root/"service";self.state=self.svc/"state/.itervox"
        self.reg=self.state/"repository-routes";self.reg.mkdir(parents=True,mode=0o700)
        self.logs=self.svc/"logs";self.logs.mkdir()
        self.m=runpy.run_path(str(H/"finish-document"));self.g=self.m["verify_report_original"].__globals__
        self.enterContext(patch.dict(self.g,svc=self.svc,state=self.state))
        routebase=self.svc/"home/.local/share/uif/local-inference/project-routes"/route_key
        key=sha(UID.encode());self.work=routebase/"workspaces/issues"/key/"worktrees"/KEY;self.work.mkdir(parents=True)
        self.stage=routebase/"outgoing.git";self.stage.mkdir(mode=0o700)
        self.env=dict(PATH="/usr/bin:/bin",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null",GIT_AUTHOR_NAME="Fixture",GIT_AUTHOR_EMAIL="fixture@example.invalid",GIT_COMMITTER_NAME="Fixture",GIT_COMMITTER_EMAIL="fixture@example.invalid")
        self.git("init","-b","develop");(self.work/"source.md").write_text("public source\n");self.git("add","source.md");self.git("commit","-m","fixture base")
        base=self.git("rev-parse","HEAD");tree=self.git("rev-parse","HEAD^{tree}");self.git("update-ref","refs/remotes/origin/develop",base);self.git("switch","-c",BRANCH)
        subprocess.run(["git","init","--bare",str(self.stage)],env=self.env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
        route=dict(key=route_key,team_id=TEAM,project_id=project,clone_url=repo,base_branch="develop",reviewer_profile=reviewer,source_owner_id=OWNER,source_explicit_repository=True,root=str(routebase/"workspaces"),staging_url=str(self.stage))
        if evidence_only:route["source_evidence_only"]=True
        auth=dict(owner_id=OWNER,issue_id=UID,team_id=TEAM,project_id=project,repository=route["clone_url"],public=True,ordinary_source=False,evidence_only=True,description_sha256=sha(DESCRIPTION.encode()))
        launch=dict(run_id="run-a1",profile="shared",backend="opencode",pool="free",host="",command_sha256="a"*64,session="author-session")
        self.record=dict(issue_id=UID,identifier=KEY,route_key=route["key"],repository=route["clone_url"],branch=BRANCH,run_id="run-a1",base=base,tree=tree,description_sha256=auth["description_sha256"],handoff_sha256=sha(BODY.encode()),contents=BODY)
        self.evidence=self.reg/("evidence-"+key+".json");self.evidence.write_text(json.dumps(self.record,separators=(",",":")));self.evidence.chmod(0o600);raw=self.evidence.read_bytes()
        claim=dict(launch,stage="review:"+reviewer,role_profile=reviewer,run_id="run-b2",session="review-session",reviewed_evidence_sha=self.record["handoff_sha256"],reviewed_evidence_input_sha=sha(raw))
        original=dict(issue_id=UID,identifier=KEY,branch_name=BRANCH,route=route,source_authority=auth,native_launch=launch)
        pinned=dict(original,native_stages={"review:"+reviewer:claim})
        self.routepath=self.reg/("route-"+key+".json");self.write(self.routepath,pinned)
        self.verdict=self.work/".itervox/review"/KEY/reviewer/"verdict.json";self.verdict.parent.mkdir(parents=True);self.write(self.verdict,dict(verdict="approve",reasons=["fixture independent comparison"]))
        common=dict(Identifier=KEY,Title=KEY,Status="succeeded",branchName=BRANCH,nativeProviderProfile="shared",Backend="opencode",pool="free",WorkerHost="",TurnCount=1,TotalTokens=20)
        self.run=dict(common,repositoryRoute=original,Kind="",runID="run-a1",nativeOriginalRunID="run-a1",profileName="shared",agentSessionID="author-session",FinishedAt="2026-12-23T01:00:00Z",evidencePending={k:v for k,v in self.record.items() if k!="contents"})
        self.reviewer=dict(common,repositoryRoute=pinned,Kind="reviewer",runID="run-b2",nativeOriginalRunID="run-b2",profileName=reviewer,agentSessionID="review-session",StartedAt="2026-12-23T01:00:01Z",nativeClaimStage="review:"+reviewer,reviewVerdict="approve",reviewNoSourceStage=True,reviewedHead=base,reviewedTree=tree,reviewedEvidenceSHA=self.record["handoff_sha256"],reviewedEvidenceInputSHA=sha(raw),reviewedVerdictSHA=sha(self.verdict.read_bytes()))
        self.history=self.logs/"history.json";self.write(self.history,[self.run,self.reviewer])
        for mid,role,stage,profile in (("run-a1","read","evidence","shared"),("run-b2","review","review:"+reviewer,reviewer)):
            self.write(self.reg/("model-turn-"+key+"-"+sha(mid.encode())+".json"),dict(run_id=mid,issue_id=UID,role_original_run=mid,role=role,stage=stage,role_profile=profile,phase="finished",exit=0,turn=1,session="",stream_sha256="b"*64))
        self.item=dict(ID=UID,Identifier=KEY,Title=KEY,Description=DESCRIPTION,TeamID=TEAM,TeamKey="UIF",ProjectID=project,RouteIdentityKnown=True,State="In Review")
        self.write(self.state/"tracker_store.json",dict(Issues={UID:self.item}));self.write(self.state/"outbox.json",[])
        self.remote_state="In Review";self.comments={};self.effects=[];self.fail_phase=None
        self.enterContext(patch.dict(self.g,linear=self.linear,operator=self.operator))
        from custody_receiver import Authority,Receiver
        rc=root/"receipts";rc.mkdir(mode=0o700);self.enterContext(patch.dict(self.g["pub"],RECEIPTS=rc));self.authority=Authority(rc,boot_id="fixture");self.receiver=Receiver(self.authority,self.authority.acquire("fixture",eligible=True,ttl_seconds=120))
    def git(self,*args):return subprocess.check_output(["git","-C",str(self.work),*args],env=self.env,stderr=subprocess.DEVNULL).decode().strip()
    def write(self,p,obj):p.write_text(json.dumps(obj));p.chmod(0o600)
    def linear(self,q,**v):
        if "commentCreate" in q:
            self.effects.append("comment")
            if self.fail_phase=="comment-before":self.fail_phase=None;raise TimeoutError("unknown before remote outcome")
            c=dict(id=v["id"],body=v["body"],user=dict(id=OWNER),issue=dict(id=v["issueId"]))
            self.comments[v["id"]]=c
            if self.fail_phase=="comment":self.fail_phase=None;raise TimeoutError("lost response")
            return dict(commentCreate=dict(success=True,comment=c))
        if "comments(filter:" in q:
            return dict(comments=dict(nodes=[self.comments[v["key"]]] if v["key"] in self.comments else []))
        issue=dict(id=UID,identifier=KEY,title=KEY,description=DESCRIPTION,branchName=BRANCH,creator=dict(id=OWNER),
                   history=dict(nodes=[],pageInfo=dict(hasNextPage=False)),state=dict(name=self.remote_state),
                   team=dict(id=TEAM,key="UIF"),project=dict(id=self.project),archivedAt=None,trashed=False,assignee=None,delegate=None)
        for k in ("attachments","children","inverseRelations"):issue[k]=dict(nodes=[],pageInfo=dict(hasNextPage=False))
        return dict(viewer=dict(id=OWNER),issue=issue)
    def operator(self,endpoint,**kwargs):
        if endpoint=="state":return dict(dispatchPaused=False,paused=[],running=[],retrying=[])
        self.assertEqual(endpoint,"issues/"+KEY+"/state");self.assertEqual(kwargs,dict(data=dict(state="Done"),method="PATCH"))
        self.effects.append("state");self.remote_state="Done"
        if self.fail_phase=="state":self.fail_phase=None;raise TimeoutError("lost response")
        return dict(success=True)
    def settle(self):return self.m["settle_report"](self.item,self.run,effect_receiver=self.receiver)
    def test_structured_review_completion_marker_is_host_only_and_cannot_infer_block(self):
        stage="evidence-review-completion:"+self.reviewer["runID"]
        pinned=json.loads(self.routepath.read_text());old=pinned["native_stages"][self.reviewer["nativeClaimStage"]]
        marker={k:old[k] for k in ("role_profile","profile","backend","pool","host","command_sha256","reviewed_evidence_sha","reviewed_evidence_input_sha")}
        marker.update(stage=stage,run_id="run-c3",correction_author_run_id=self.reviewer["runID"],
                      correction_base=self.record["base"],correction_head=self.record["base"],correction_tree=self.record["tree"],
                      correction_failure_sha256="c"*64)
        self.m["native_launch_shape"](marker,stage)
        for altered in (dict(session="unexpected-model"),dict(correction_author_run_id="run-dead"),dict(correction_head="f"*40)):
            with self.assertRaises(SystemExit):self.m["native_launch_shape"](dict(marker,**altered),stage)
        self.reviewer["Status"]="input_required"
        self.write(self.history,[self.run,self.reviewer])
        with self.assertRaisesRegex(SystemExit,"host history missing"):
            self.m["verify_report_original"](self.item,self.run)
    def test_malformed_approval_needs_fresh_independent_structured_review(self):
        self.unqualified_report_needs_fresh_review(False)
    def test_normalized_missing_report_block_needs_fresh_independent_structured_review(self):
        self.unqualified_report_needs_fresh_review(True)
    def unqualified_report_needs_fresh_review(self,missing):
        pinned=json.loads(self.routepath.read_text());old=self.reviewer
        stage=old["nativeClaimStage"];prior=old["runID"]
        if missing:old["reviewVerdict"]="block"
        old["nativeExitSessionID"]=old["agentSessionID"];old["FinishedAt"]="2026-12-23T01:00:02Z"
        for key in ("reviewNoSourceStage","reviewedHead","reviewedTree","reviewedEvidenceSHA","reviewedEvidenceInputSHA","reviewedVerdictSHA"):
            old.pop(key,None)
        self.write(self.history,[self.run,old])
        with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
        uid_hash=sha(UID.encode())
        model_path=self.reg/("model-turn-"+uid_hash+"-"+sha(prior.encode())+".json")
        model=json.loads(model_path.read_bytes())
        archive_path=self.reg/("evidence-malformed-"+uid_hash+"-"+prior+".json")
        old_path=self.reg/(archive_path.name+".history");self.write(old_path,old)
        verdict=b"{}\n" if missing else json.dumps(dict(verdict="approve",reasons=[]),separators=(",",":")).encode()
        archive=dict(issue_id=UID,identifier=KEY,author_run=self.run["runID"],review_run=prior,review_stage=stage,
                     review_session=old["agentSessionID"],base=self.record["base"],tree=self.record["tree"],
                     report_sha256=self.record["handoff_sha256"],input_sha256=sha(self.evidence.read_bytes()),
                     verdict_sha256=sha(verdict),verdict_json=verdict.decode(),qualified=False,
                     history_sha256=sha(old_path.read_bytes()),model_sha256=sha(model_path.read_bytes()))
        self.write(archive_path,archive)
        fresh="review:cix-reviewer:evidence-malformed:"+prior;rid="run-c3"
        claim=dict(pinned["native_stages"][stage],stage=fresh,run_id=rid,session="fresh-review",
                   evidence_malformed_run_id=prior,evidence_malformed_archive_sha256=sha(archive_path.read_bytes()))
        pinned["native_stages"][fresh]=claim;self.write(self.routepath,pinned)
        final=dict(old,runID=rid,nativeOriginalRunID=rid,nativeClaimStage=fresh,repositoryRoute=pinned,reviewVerdict="approve",
                   agentSessionID=claim["session"],nativeExitSessionID=claim["session"],StartedAt="2026-12-23T01:00:03Z",
                   reviewNoSourceStage=True,reviewedHead=self.record["base"],reviewedTree=self.record["tree"],
                   reviewedEvidenceSHA=self.record["handoff_sha256"],reviewedEvidenceInputSHA=sha(self.evidence.read_bytes()),
                   reviewedVerdictSHA=sha(self.verdict.read_bytes()))
        self.write(self.history,[self.run,old,final])
        self.write(self.reg/("model-turn-"+uid_hash+"-"+sha(rid.encode())+".json"),dict(model,run_id=rid,role_original_run=rid,stage=fresh))
        self.assertEqual(self.m["verify_report_original"](self.item,self.run)["review_run"],rid)
        for path in (archive_path,old_path,model_path):
            raw=path.read_bytes();path.write_bytes(raw+b" ")
            with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
            path.write_bytes(raw)
    def test_exact_report_reviewer_nonstart_is_not_model_replay(self):
        pinned=json.loads(self.routepath.read_text())
        semantic="review:cix-reviewer";old=pinned["native_stages"][semantic]
        old.pop("session")
        failed=dict(self.reviewer,repositoryRoute=json.loads(json.dumps(pinned)),Status="failed",TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0,FinishedAt="2026-12-23T01:00:02Z")
        for k in ("agentSessionID","reviewVerdict","reviewedHead","reviewedTree","reviewedEvidenceSHA","reviewedEvidenceInputSHA","reviewedVerdictSHA","reviewNoSourceStage"):
            failed.pop(k,None)
        digest=sha((UID+"\0"+failed["runID"]).encode());archive=self.reg/("evidence-nonstart-"+digest+".json");self.write(archive,failed)
        stage=semantic+":nonstart:"+failed["runID"];rid="run-c3"
        claim=dict(old,stage=stage,run_id=rid,session="fresh-independent",evidence_nonstart_run_id=failed["runID"],evidence_nonstart_history_sha256=sha(archive.read_bytes()))
        pinned["native_stages"][stage]=claim;self.write(self.routepath,pinned)
        reviewer=dict(self.reviewer,repositoryRoute=pinned,runID=rid,nativeOriginalRunID=rid,nativeClaimStage=stage,agentSessionID=claim["session"],StartedAt="2026-12-23T01:00:03Z")
        self.write(self.history,[self.run,failed,reviewer])
        old_model=self.reg/("model-turn-"+sha(UID.encode())+"-"+sha(failed["runID"].encode())+".json")
        model=json.loads(old_model.read_bytes());old_model.unlink()
        new_model=self.reg/("model-turn-"+sha(UID.encode())+"-"+sha(rid.encode())+".json")
        self.write(new_model,dict(model,run_id=rid,role_original_run=rid,stage=stage))
        proof=self.m["verify_report_original"](self.item,self.run)
        self.assertEqual(proof["review_run"],rid)
        self.write(old_model,model)
        with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
        old_model.unlink()
        original=archive.read_bytes();archive.write_bytes(original+b" ")
        with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
        archive.write_bytes(original)
        # A second confirmed pre-effect failure must retain the first alias
        # and prove each failed row/no-model reservation independently.
        claim.pop("session")
        failed2=dict(failed,repositoryRoute=json.loads(json.dumps(pinned)),runID=rid,nativeOriginalRunID=rid,
                     nativeClaimStage=stage,StartedAt="2026-12-23T01:00:03Z",FinishedAt="2026-12-23T01:00:04Z")
        archive2=self.reg/("evidence-nonstart-"+sha((UID+"\0"+rid).encode())+".json")
        self.write(archive2,failed2)
        last="run-d4";last_stage=stage+":nonstart:"+rid
        final=dict(claim,stage=last_stage,run_id=last,session="fresh-independent2",evidence_nonstart_run_id=rid,
                   evidence_nonstart_history_sha256=sha(archive2.read_bytes()))
        pinned["native_stages"][last_stage]=final;self.write(self.routepath,pinned)
        reviewer2=dict(reviewer,repositoryRoute=pinned,runID=last,nativeOriginalRunID=last,nativeClaimStage=last_stage,
                       agentSessionID=final["session"],StartedAt="2026-12-23T01:00:05Z")
        self.write(self.history,[self.run,failed,failed2,reviewer2])
        model2=json.loads(new_model.read_bytes());new_model.unlink()
        final_model=self.reg/("model-turn-"+sha(UID.encode())+"-"+sha(last.encode())+".json")
        self.write(final_model,dict(model2,run_id=last,role_original_run=last,stage=last_stage))
        self.assertEqual(self.m["verify_report_original"](self.item,self.run)["review_run"],last)
        for file in (archive,archive2):
            original2=file.read_bytes();file.write_bytes(original2+b" ")
            with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
            file.write_bytes(original2)
        self.write(new_model,model2)
        with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
    def test_pinned_report_source_snapshot_after_develop_advance(self):
        self.git("switch","develop")
        (self.work/"unrelated.md").write_text("unrelated newer develop\n")
        self.git("add","unrelated.md");self.git("commit","-m","advance develop")
        latest=self.git("rev-parse","HEAD")
        self.git("update-ref","refs/remotes/origin/develop",latest)
        self.git("switch",BRANCH)
        proof=self.m["verify_report_original"](self.item,self.run)
        self.assertEqual(proof["base"],self.record["base"])
        self.assertEqual(proof["tree"],self.record["tree"])
        self.git("switch","--orphan","divergent")
        (self.work/"different.md").write_text("divergent base\n")
        self.git("add","different.md");self.git("commit","-m","divergent base")
        self.git("update-ref","refs/remotes/origin/develop",self.git("rev-parse","HEAD"))
        self.git("switch",BRANCH)
        with self.assertRaises((SystemExit,subprocess.CalledProcessError)):
            self.m["verify_report_original"](self.item,self.run)
    def test_stage_only_transport_exact_companion_config_and_journal(self):
        # Use exact reviewed successor bytes in two synthetic generations.
        # Actual mixed old e46/new a56 journals are separately native-qualified.
        pinned=json.loads(self.routepath.read_text());route=pinned["route"]
        rootdir=Path(self.temp.name);old=rootdir/"old";new=rootdir/"new"
        wrapper=subprocess.check_output(["git","--no-replace-objects","-C",str(H.resolve().parents[2]),"show","4d3dc286fc87a1d92e19b889ce919fcbaf89b6d9:tools/delivery/local/opencode"],timeout=5)
        self.assertEqual(sha(wrapper),"fb0a4fe815aa1b57ab9991a6e87184bd411c906eeb29c3abfd834ed4f6aa9d53")
        policy={"asset_root":str(rootdir),"routes":{route["key"]:dict(team=route["team_id"],project=route["project_id"],repository=route["clone_url"],
                base=route["base_branch"],root=route["root"],staging=route["staging_url"],source_owner_id=route["source_owner_id"],
                source_registry_root=str(self.reg),source_paths=[],source_roots=[],editable_roots=[],issue_scopes={})}}
        for root in (old,new):
            (root/"create-only").mkdir(parents=True)
            for name,data in (("opencode",wrapper),("local-provider.json",b"{}"),("native-launcher-routes.json",json.dumps(policy).encode()),
                              ("entry",b"fixture entry"),("create-only/server.js",b"fixture plugin")):
                (root/name).write_bytes(data)
        route.update(trusted_launcher=str(old/"opencode"),trusted_inputs=[str(old/"entry"),str(old/"local-provider.json"),str(rootdir/"shared")])
        stage="review:cix-reviewer";claim=pinned["native_stages"][stage]
        new_inputs=[str(new/"entry"),str(new/"local-provider.json"),str(rootdir/"shared")]
        config,_=self.m["evidence_transport_config"](new/"opencode")
        claim.update(transport_launcher=str(new/"opencode"),transport_inputs_sha256=sha(json.dumps(new_inputs,separators=(",",":")).encode()),
                     transport_launcher_sha256=sha(wrapper),transport_config_sha256=config)
        model=dict(run_id=claim["run_id"],stage=stage,role="review",launcher_sha256=sha(wrapper),config_sha256=config)
        self.m["native_launch_shape"](claim,stage)
        verify=self.m["verify_report_transport"];verify(pinned,model)
        old_config,_=self.m["evidence_transport_config"](old/"opencode")
        verify(pinned,dict(stage="evidence",run_id="run-a1",role="read",launcher_sha256=sha(wrapper),config_sha256=old_config))
        for edited in (dict(config_sha256="f"*64),dict(launcher_sha256="f"*64),dict(run_id="run-dead"),dict(role="edit")):
            with self.subTest(edited=edited),self.assertRaises(SystemExit):verify(pinned,dict(model,**edited))
        before=claim["transport_inputs_sha256"];claim["transport_inputs_sha256"]="f"*64
        with self.assertRaises(SystemExit):verify(pinned,model)
        claim["transport_inputs_sha256"]=before
        (new/"entry").write_bytes(b"altered operator configuration")
        with self.assertRaises(SystemExit):verify(pinned,model)
        (new/"entry").write_bytes(b"fixture entry")
        # New source supports incumbent read-only report stages and the exact false-input alias; not ordinary source.
        newest=subprocess.check_output(["git","--no-replace-objects","-C",str(H.resolve().parents[2]),"show",
            "f4070b88b06852d83f0b6e27f423d62029600842:tools/delivery/local/opencode"],timeout=5)
        self.assertEqual(sha(newest),"364978f9c8247e6851abfc42d636080b0031e1fa953f7b78cff0eb03e607d803")
        (new/"opencode").write_bytes(newest)
        new_config,_=self.m["evidence_transport_config"](new/"opencode")
        claim.update(transport_launcher_sha256=sha(newest),transport_config_sha256=new_config)
        verify(pinned,dict(model,launcher_sha256=sha(newest),config_sha256=new_config))
        alias="review:cix-reviewer:evidence-false-input:"+claim["run_id"]
        fresh=dict(claim,stage=alias,run_id="run-ca",evidence_false_input_run_id=claim["run_id"],evidence_false_input_archive_sha256="d"*64)
        pinned["native_stages"][alias]=fresh
        self.m["native_launch_shape"](fresh,alias)
        new_model=dict(model,run_id=fresh["run_id"],stage=alias,launcher_sha256=sha(newest),config_sha256=new_config)
        verify(pinned,new_model)
        pinned["source_authority"].update(evidence_only=False,ordinary_source=True)
        with self.assertRaises(SystemExit):verify(pinned,new_model)

    def test_enrolled_report_launcher_is_report_only(self):
        digest="1c47dadefb035835a4bde81cd07ac8f4c1cbcf7cae47e65e0cdf57a1e9a45bd3"
        self.assertEqual(sha((H.parent/"local/cloud-report-author-terminal-opencode").read_bytes()),digest)
        verify=self.m["report_transport_launcher"]
        profile=dict(project_id="project",repository="https://example.invalid/cloud.git",reviewer="cloud-reviewer",
                     project_slug="slug",owner=OWNER,evidence_only=True,team_id=TEAM,team_key="UIF",base="develop",
                     launcher_sha256s=[digest])
        pinned={"route":{"key":"cloud-report","team_id":TEAM,"project_id":"project","clone_url":"https://example.invalid/cloud.git",
                          "base_branch":"develop","reviewer_profile":"cloud-reviewer","source_evidence_only":True,
                          "source_paths":[],"source_roots":[],"source_owner_id":OWNER,"source_explicit_repository":True,
                          "root":str(self.svc/"home/.local/share/uif/local-inference/project-routes/cloud-report/workspaces"),
                          "staging_url":str(self.svc/"home/.local/share/uif/local-inference/project-routes/cloud-report/outgoing.git"),
                          "issue_ids":[],"existing_labels":[]},
                "source_authority":{"owner_id":OWNER,"team_id":TEAM,"project_id":"project","repository":"https://example.invalid/cloud.git",
                                    "evidence_only":True,"ordinary_source":False}}
        self.enterContext(patch.dict(self.g,{"read_enrollment":lambda _: {"cloud-report":profile}}))
        self.assertTrue(verify(pinned,digest))
        for route in ("cix-public-general","anqr-report","cloud-general","uif"):
            bad=json.loads(json.dumps(pinned));bad["route"]["key"]=route
            self.assertFalse(verify(bad,digest))
        for key,value in (("evidence_only",False),("ordinary_source",True)):
            bad=json.loads(json.dumps(pinned));bad["source_authority"][key]=value
            self.assertFalse(verify(bad,digest))
        self.assertFalse(verify(pinned,"0"*64))
        transport=self.m["verify_report_transport"]
        for key in ("cix-public-general","anqr-report","cloud-general","uif"):
            bad=json.loads(json.dumps(pinned));bad["route"]["key"]=key
            with self.assertRaises(SystemExit):
                transport(bad,dict(launcher_sha256=digest,role="read",stage="evidence"))
        with self.assertRaises(SystemExit):
            transport(pinned,dict(launcher_sha256=digest,role="edit",stage="evidence"))

    def test_unfamiliar_report_profile_requires_exact_enrolled_identity(self):
        route_key="orion-report";project="d1d1d1d1-d1d1-4d1d-8d1d-d1d1d1d1d1d1";team="e2e2e2e2-e2e2-4e2e-8e2e-e2e2e2e2e2e2"
        repo="https://github.com/example/orion.git";reviewer="orion-independent";digest="a"*64
        profile=dict(project_id=project,repository=repo,reviewer=reviewer,project_slug="orion",owner=OWNER,evidence_only=True,
                     team_id=team,team_key="ORION",base="main",launcher_sha256s=[digest])
        root=self.svc/"home/.local/share/uif/local-inference/project-routes"/route_key
        pinned={"route":dict(key=route_key,team_id=team,project_id=project,clone_url=repo,base_branch="main",reviewer_profile=reviewer,
                              source_evidence_only=True,source_paths=[],source_roots=[],source_owner_id=OWNER,source_explicit_repository=True,
                              root=str(root/"workspaces"),staging_url=str(root/"outgoing.git"),issue_ids=[],existing_labels=[]),
                "source_authority":dict(owner_id=OWNER,team_id=team,project_id=project,repository=repo,evidence_only=True,ordinary_source=False)}
        item=dict(ID=UID,Identifier="ORION-42",TeamID=team,TeamKey="ORION",ProjectID=project,RouteIdentityKnown=True)
        self.enterContext(patch.dict(self.g,{"read_enrollment":lambda _: {route_key:profile}}))
        self.assertEqual(self.m["report_route_binding"](pinned,item)[0]["reviewer_profile"],reviewer)
        self.assertTrue(self.m["report_transport_launcher"](pinned,digest))
        generation=self.m["ORDINARY_HANDOFF_LAUNCHER_SHA256"]
        expected=self.m["expected_report_policy"](pinned["route"],generation)
        self.assertEqual(expected["reviewer_profile"],reviewer)
        self.assertTrue(expected["source_explicit_repository"])
        self.assertTrue(expected["source_evidence_only"])
        for delta in ({"source_paths":["README.md"]},{"source_roots":["src"]},
                      {"reviewer_profile":""},{"source_explicit_repository":False}):
            with self.subTest(delta=delta),self.assertRaises(SystemExit):
                self.m["expected_report_policy"](pinned["route"]|delta,generation)
        for section,field,value in (("route","clone_url","https://github.com/example/other.git"),
                                    ("source_authority","owner_id","00000000-0000-4000-8000-000000000042"),
                                    ("route","reviewer_profile","other-reviewer"),
                                    ("item","TeamKey","UIF"),
                                    ("item","Identifier","UIF-42")):
            bad=json.loads(json.dumps(pinned));bad_item=dict(item)
            (bad_item if section=="item" else bad[section])[field]=value
            with self.subTest(section=section,field=field),self.assertRaises(SystemExit):
                self.m["report_route_binding"](bad,bad_item)

    def test_report_original_rejects_nonfeature_or_other_issue_branch(self):
        for branch in ("main", "feature/uif-1-fixture", "feature/uif-987654-../escape"):
            pinned=json.loads(self.routepath.read_text());pinned["branch_name"]=branch
            self.write(self.routepath,pinned)
            with self.subTest(branch=branch),self.assertRaises(SystemExit):
                self.m["verify_report_original"](self.item,self.run)
        # Restore the fixture record for cleanup and for any later subtest.
        pinned=json.loads(self.routepath.read_text());pinned["branch_name"]=BRANCH;self.write(self.routepath,pinned)

    def test_anqr_report_route_is_distinct_and_not_ordinary_source(self):
        route,authority=self.m["report_route_binding"](json.loads(self.routepath.read_text()),self.item)
        candidate=json.loads(self.routepath.read_text())
        root=self.svc/"home/.local/share/uif/local-inference/project-routes/anqr-report"
        project="e780fce4-7412-4060-90bc-68b1fc000502"
        repo="https://github.com/maldous/anqr-v3.git"
        candidate["route"].update(key="anqr-report",project_id=project,clone_url=repo,reviewer_profile="anqr-reviewer",
                                  source_evidence_only=True,root=str(root/"workspaces"),staging_url=str(root/"outgoing.git"))
        candidate["source_authority"].update(project_id=project,repository=repo)
        item=dict(self.item,ProjectID=project)
        self.assertEqual(self.m["report_route_binding"](candidate,item)[0]["reviewer_profile"],"anqr-reviewer")
        for updates in (dict(key="anqr-general"),dict(reviewer_profile="cix-reviewer"),
                        dict(source_evidence_only=False),dict(source_roots=["src"])):
            bad=json.loads(json.dumps(candidate));bad["route"].update(updates)
            with self.subTest(updates=updates),self.assertRaises(SystemExit):
                self.m["report_route_binding"](bad,item)
    def test_cloud_report_keyed_settlement_and_zero_write_scope(self):
        self.setup_report_fixture(route_key="cloud-report",project="b434235f-cc3f-4077-b031-1ff52d7b63cf",
                                  repo="https://github.com/maldous/aldous-info-platform.git",
                                  reviewer="cloud-reviewer",evidence_only=True)
        proof=self.m["verify_report_original"](self.item,self.run)
        self.assertEqual(proof["review_run"],self.reviewer["runID"])
        pinned=json.loads(self.routepath.read_text())
        for updates in (dict(key="cloud-general"),dict(reviewer_profile="anqr-reviewer"),
                        dict(clone_url="https://github.com/maldous/anqr-v3.git"),
                        dict(source_evidence_only=False),dict(source_paths=["README.md"])):
            bad=json.loads(json.dumps(pinned));bad["route"].update(updates)
            with self.subTest(updates=updates),self.assertRaises(SystemExit):
                self.m["report_route_binding"](bad,self.item)
        semantic="review:cloud-reviewer:evidence-malformed:run-aa"
        alias=semantic+":nonstart:run-bb:nonstart:run-cc"
        self.assertEqual(self.m["evidence_semantic_stage"](alias),(semantic,"run-cc"))
        stage=dict(pinned["native_stages"]["review:cloud-reviewer"],stage=alias,run_id="run-dd",
                   evidence_malformed_run_id="run-aa",evidence_malformed_archive_sha256="a"*64,
                   evidence_nonstart_run_id="run-cc",evidence_nonstart_history_sha256="b"*64)
        self.m["native_launch_shape"](stage,alias)
        bad=dict(stage,evidence_nonstart_run_id="run-bb")
        with self.assertRaises(SystemExit):self.m["native_launch_shape"](bad,alias)
        self.fail_phase="comment"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.settle()["state"],"Done")
        self.assertEqual(self.effects,["comment","state"])
        self.assertEqual(self.remote_state,"Done")
        self.assertEqual(len(self.comments),1)
        self.settle()
        self.assertEqual(self.effects,["comment","state"])
        self.assertEqual(self.git("status","--porcelain","--untracked-files=no"),"")
        self.assertEqual(subprocess.check_output(["git","--git-dir="+str(self.stage),"for-each-ref"],env=self.env),b"")
    def test_blocked_report_revision_delivers_only_new_independently_approved_body(self):
        self.corrected_report_revision(False)
    def test_corrected_report_missing_verdict_requalifies_same_revision_only(self):
        self.corrected_report_revision(True)
    def test_unqualified_trailing_brace_block_is_never_semantic(self):
        check=self.m["unqualified_report_block_artifact"]
        prefix=b'{"verdict":"block","reasons":["fixture"],"comments":[]}'
        self.assertTrue(check(prefix+b"\n}\n"))
        self.assertTrue(check(b"{}\n"))
        for raw in (prefix,prefix+b"}}",prefix+b"} extra",prefix+b"}{}",prefix.replace(b'"block"',b'"approve"')+b"}",
                    prefix.replace(b'"fixture"',b'null')+b"}",prefix.replace(b'"fixture"',b'" "')+b"}",
                    prefix.replace(b'"comments":[]',b'"comments":null')+b"}",
                    prefix.replace(b'"comments":[]',b'"comments":[NaN]')+b"}",
                    b'{"verdict":"approve","verdict":"block","reasons":["fixture"],"comments":[]} }',
                    b'{"verdict":"block","reasons":["fixture"],"comments":[{"k":1,"k":2}]} }',
                    b'{"verdict":"block","reasons":["fixture"],"comments":[{"k":1,"\\u006b":2}]} }',
                    prefix.replace(b'"comments":[]',b'"comments":[],"extra":true')+b"}"):
            self.assertFalse(check(raw))
    def test_corrected_report_trailing_brace_block_requalifies_same_revision_only(self):
        self.corrected_report_revision(True, trailing=True)
    def corrected_report_revision(self,missing,trailing=False):
        key=sha(UID.encode());pinned=json.loads(self.routepath.read_text())
        self.write(self.verdict,dict(verdict="block",reasons=["missing fixture evidence"]))
        old_verdict=self.verdict.read_bytes();old=self.reviewer
        old.update(reviewVerdict="block",reviewedVerdictSHA=sha(old_verdict),FinishedAt="2026-12-23T01:00:02Z")
        archive=dict(issue_id=UID,identifier=KEY,author_run=self.run["runID"],review_run=old["runID"],
                     review_stage=old["nativeClaimStage"],review_session=old["agentSessionID"],base=self.record["base"],tree=self.record["tree"],
                     report_sha256=self.record["handoff_sha256"],input_sha256=sha(self.evidence.read_bytes()),
                     verdict_sha256=sha(old_verdict),verdict_json=old_verdict.decode(),qualified=True)
        archive_path=self.reg/("evidence-block-"+key+"-"+old["runID"]+".json");self.write(archive_path,archive)
        correction="evidence-correction:"+old["runID"];cid="run-c3";rid="run-d4";next_stage="review:cix-reviewer:evidence:"+cid
        body="Corrected source-free report with missing fixture evidence included."
        revision=dict(self.record,run_id=cid,handoff_sha256=sha(body.encode()),contents=body)
        raw=json.dumps(revision,separators=(",",":")).encode()
        p=self.reg/("evidence-revision-"+key+"-"+cid+".json");p.write_bytes(raw);p.chmod(0o600)
        cor=dict(pinned["native_launch"],stage=correction,role_profile="shared",run_id=cid,session="correction-session",
                 correction_author_run_id=self.run["runID"],correction_base=self.record["base"],correction_tree=self.record["tree"],
                 correction_failure_sha256=sha(old_verdict),correction_archive_ref=sha(archive_path.read_bytes()),
                 reviewed_evidence_sha=self.record["handoff_sha256"],reviewed_evidence_input_sha=sha(self.evidence.read_bytes()))
        new_stages=dict(pinned["native_stages"]);new_stages[correction]=cor
        corrected=dict(self.run,repositoryRoute=dict(pinned,native_stages=dict(new_stages)),runID=cid,nativeOriginalRunID=cid,
                       nativeClaimStage=correction,agentSessionID="correction-session",StartedAt="2026-12-23T01:00:03Z",FinishedAt="2026-12-23T01:00:04Z",
                       evidencePending={k:v for k,v in revision.items() if k!="contents"})
        new_stages[next_stage]=dict(pinned["native_stages"]["review:cix-reviewer"],stage=next_stage,run_id=rid,session="final-review-session",
                                    reviewed_evidence_sha=revision["handoff_sha256"],reviewed_evidence_input_sha=sha(raw))
        final_pinned=dict(pinned,native_stages=new_stages);self.write(self.routepath,final_pinned)
        self.write(self.verdict,dict(verdict="approve",reasons=["fixture corrected evidence independently verified"]))
        final=dict(old,repositoryRoute=final_pinned,reviewVerdict="approve",runID=rid,nativeOriginalRunID=rid,nativeClaimStage=next_stage,
                   agentSessionID="final-review-session",StartedAt="2026-12-23T01:00:05Z",reviewedVerdictSHA=sha(self.verdict.read_bytes()),
                   reviewedEvidenceSHA=revision["handoff_sha256"],reviewedEvidenceInputSHA=sha(raw))
        self.write(self.history,[self.run,old,corrected,final])
        for mid,role,stage,profile in ((cid,"read",correction,"shared"),(rid,"review",next_stage,"cix-reviewer")):
            self.write(self.reg/("model-turn-"+key+"-"+sha(mid.encode())+".json"),dict(run_id=mid,issue_id=UID,role_original_run=mid,
                    role=role,stage=stage,role_profile=profile,phase="finished",exit=0,turn=1,session="",stream_sha256="b"*64))
        if missing:
            parked=dict(final,repositoryRoute=json.loads(json.dumps(final_pinned)),reviewVerdict="block",
                        nativeExitSessionID=final["agentSessionID"],FinishedAt="2026-12-23T01:00:06Z")
            for field in ("reviewedVerdictSHA","reviewedEvidenceSHA","reviewedEvidenceInputSHA","reviewedHead","reviewedTree","reviewNoSourceStage"):parked.pop(field,None)
            self.write(self.history,[self.run,old,corrected,parked])
            with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,corrected)
            archive_path=self.reg/("evidence-malformed-"+key+"-"+rid+".json")
            history_path=self.reg/(archive_path.name+".history");self.write(history_path,parked)
            model_path=self.reg/("model-turn-"+key+"-"+sha(rid.encode())+".json")
            placeholder=(b'{"verdict":"block","reasons":["fixture evidence"],"comments":[]}\n}\n'
                         if trailing else b"{}\n")
            arc=dict(issue_id=UID,identifier=KEY,author_run=cid,review_run=rid,review_stage=next_stage,
                review_session=parked["agentSessionID"],base=revision["base"],tree=revision["tree"],
                report_sha256=revision["handoff_sha256"],input_sha256=sha(raw),verdict_sha256=sha(placeholder),
                verdict_json=placeholder.decode(),qualified=False,history_sha256=sha(history_path.read_bytes()),
                model_sha256=sha(model_path.read_bytes()))
            self.write(archive_path,arc)
            fresh_stage="review:cix-reviewer:evidence-malformed:"+rid;fresh_run="run-e5"
            fresh_claim=dict(new_stages[next_stage],stage=fresh_stage,run_id=fresh_run,session="new-final-review",
                             evidence_malformed_run_id=rid,evidence_malformed_archive_sha256=sha(archive_path.read_bytes()))
            final_pinned=dict(pinned,native_stages=dict(new_stages,**{fresh_stage:fresh_claim}))
            self.write(self.routepath,final_pinned)
            final=dict(final,repositoryRoute=final_pinned,runID=fresh_run,nativeOriginalRunID=fresh_run,nativeClaimStage=fresh_stage,
                       agentSessionID=fresh_claim["session"],nativeExitSessionID=fresh_claim["session"],StartedAt="2026-12-23T01:00:07Z")
            self.write(self.history,[self.run,old,corrected,parked,final])
            model=json.loads(model_path.read_bytes());self.write(self.reg/("model-turn-"+key+"-"+sha(fresh_run.encode())+".json"),
                    dict(model,run_id=fresh_run,role_original_run=fresh_run,stage=fresh_stage))
            for tampered in (archive_path,history_path,model_path):
                data=tampered.read_bytes();tampered.write_bytes(data+b" ")
                with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,corrected)
                tampered.write_bytes(data)
            self.assertEqual(self.m["verify_report_original"](self.item,corrected)["review_run"],fresh_run)
            # Even a self-consistent new digest cannot relabel a genuine
            # semantic block as a missing artifact.
            archive_bytes=archive_path.read_bytes();real_block=b'{"verdict":"block","reasons":["unresolved evidence"]}'
            self.write(archive_path,dict(arc,verdict_sha256=sha(real_block),verdict_json=real_block.decode()))
            digest=fresh_claim["evidence_malformed_archive_sha256"]
            fresh_claim["evidence_malformed_archive_sha256"]=sha(archive_path.read_bytes())
            self.write(self.routepath,final_pinned);self.write(self.history,[self.run,old,corrected,parked,final])
            with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,corrected)
            archive_path.write_bytes(archive_bytes);fresh_claim["evidence_malformed_archive_sha256"]=digest
            self.write(self.routepath,final_pinned);self.write(self.history,[self.run,old,corrected,parked,final])
        with self.assertRaises(SystemExit):self.m["verify_report_original"](self.item,self.run)
        self.run=corrected;self.fail_phase="comment"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.settle()["state"],"Done")
        self.assertEqual(self.effects,["comment","state"])
        self.assertEqual(next(iter(self.comments.values()))["body"],body)
        accepted=json.loads(self.m["report_acceptance_path"](UID).read_text())
        self.assertEqual(accepted["version"],2);self.assertEqual(len(accepted["history"]),5 if missing else 4)
        import shutil
        shutil.rmtree(self.work);self.write(self.history,[])
        self.assertEqual(self.settle()["action"],"no replay")
        self.assertEqual(self.effects,["comment","state"])

    def test_unqualified_block_cannot_become_accepted_report(self):
        self.reviewer.update(reviewVerdict="block")
        self.write(self.history,[self.run,self.reviewer])
        self.write(self.verdict,dict(verdict="block",reasons=["fixture insufficiency"]))
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,[])

    def test_reviewed_report_comment_then_done_same_original(self):
        proof=self.m["verify_report_original"](self.item,self.run);key=self.m["report_operation"](proof,"comment")[-1]
        self.assertEqual(self.settle()["comment_id"],key);self.assertEqual(self.settle()["action"],"no replay")
        self.assertEqual(self.effects,["comment","state"]);self.assertEqual(self.comments[key]["body"],BODY)
    def test_lost_comment_response_observed_never_replayed(self):
        self.fail_phase="comment"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.settle()["state"],"Done");self.assertEqual(self.effects,["comment","state"])
    def test_unknown_comment_without_destination_never_replayed(self):
        self.fail_phase="comment-before"
        with self.assertRaises(TimeoutError):self.settle()
        with self.assertRaises(SystemExit):self.settle()
        self.assertEqual(self.effects,["comment"]);self.assertEqual(self.remote_state,"In Review")
    def test_recovery_observer_matches_exact_key_and_report(self):
        proof=self.m["verify_report_original"](self.item,self.run);op=self.m["report_operation"](proof,"comment")
        self.fail_phase="comment"
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.m["recovery_route"](op),"linear_report")
        self.assertEqual(self.m["observe_original_report"](op),op)
        self.assertEqual(self.receiver.reconcile(op,lambda k:(k,"observed") if self.m["observe_original_report"](k)==k else None),op)
        self.assertEqual(self.settle()["state"],"Done");self.assertEqual(self.effects,["comment","state"])
    def test_lost_state_response_readback_never_replayed(self):
        self.fail_phase="state"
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
