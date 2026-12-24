"""Synthetic owner archive/receiver; actual finite narration fixtures tested separately."""
import subprocess
import copy,json,os,unittest,runpy,shutil
from pathlib import Path
from unittest.mock import patch
from test_report_author_terminal import TerminalReport
from test_report_owner import UID,KEY
from report_false_input import retrospective_narration,sha,PHASE

class FalseInput(unittest.TestCase):
    def setUp(self):
        t=TerminalReport();t.setUp();self.addCleanup(t.doCleanups);self.t=t;x=t.x;self.x=x
        author=t.successor;old=copy.deepcopy(t.reviewer);stage=old["nativeClaimStage"];role=old["profileName"];prior=old["runID"]
        oldroute=copy.deepcopy(t.pinned);oldclaim=oldroute["native_stages"][stage];oldclaim["command_sha256"]=sha(b"fixture-command")
        old.update(Status="input_required",repositoryRoute=oldroute,nativeExitSessionID=old["agentSessionID"],StartedAt="2026-12-23T01:00:03Z",FinishedAt="2026-12-23T01:00:05Z")
        for k in ("reviewVerdict","reviewNoSourceStage","reviewedHead","reviewedTree","reviewedEvidenceSHA","reviewedEvidenceInputSHA","reviewedVerdictSHA"):old.pop(k,None)
        record=t.record;rid="run-d4";alias="review:"+role+":evidence-false-input:"+prior
        final=copy.deepcopy(t.reviewer);final.update(runID=rid,nativeOriginalRunID=rid,nativeClaimStage=alias,
             agentSessionID="fresh-review-session",nativeExitSessionID="fresh-review-session",StartedAt="2026-12-23T01:00:07Z",FinishedAt="2026-12-23T01:00:09Z")
        verdict=dict(verdict="block",reasons=["The recorded evidence contradicts the prior narrative."],comments=[dict(path="src/example",body="The reference lacks a matching artifact.")])
        ctx="- `2026-12-23T01:00:03Z` — Verified report claims against fixture. Why: Exact source. Alternative considered: omitted.\n- `2026-12-23T01:00:04Z` — Recorded verdict `block`. Why: Raw evidence differs. Alternative considered: `approve`; rejected because evidence missing.\n- `2026-12-23T01:00:05Z` — Skipped writing handoff/decisions files. Why: Read-only role. Alternative considered: write; rejected per the sandbox rule"
        self.assertTrue(retrospective_narration(ctx,KEY,role,verdict))
        question=dict(IssueID=UID,Identifier=KEY,BranchName=record["branch"],SessionID=old["agentSessionID"],Reviewer=True,
            ProfileName=role,Backend=old["Backend"],WorkerHost=old.get("WorkerHost",""),Command="fixture-command",
            QuestionCommentKey="synthetic-question",QueuedAt="2026-12-23T01:00:05Z",Context=ctx)
        baseline=dict(head=record["base"],tree=record["tree"],status_captured=True,reflog_captured=True,dirty={},remote_refs={},reflog_count=1)
        prefix="evidence-false-input-"+sha((UID+"\0"+prior).encode());self.prefix=x.reg/prefix
        b=lambda v:json.dumps(v,separators=(",",":")).encode()
        side=dict(history=b(old),input=b(question),route=b(oldroute),baseline=b(baseline),verdict=b(verdict),comments=b([]),
             detector=("time=2026-12-23T01:00:05Z level=INFO msg=\"worker: fallback detector queued issue for user input\" issue_id="+UID+" issue_identifier="+KEY+" reason=\"mentions confirmation or approval; includes reply options\"").encode())
        oldmodel=x.reg/("model-turn-"+sha(UID.encode())+"-"+sha(prior.encode())+".json")
        data=oldmodel.read_bytes();oldmodel.unlink();newold=x.reg/("model-turn-"+sha(UID.encode())+"-"+sha((prior+"\0"+"1").encode())+".json")
        newold.write_bytes(data);newold.chmod(0o600);self.oldmodel=newold
        reportpath=x.reg/("evidence-revision-"+sha(UID.encode())+"-"+author["runID"]+".json")
        r=dict(version=1,phase=PHASE,issue_id=UID,identifier=KEY,source_run_id=prior,source_stage=stage,source_session=old["agentSessionID"],
             host_run_id="",author_run_id=author["runID"],base=record["base"],tree=record["tree"],report_sha256=record["handoff_sha256"],report_input_sha256=sha(reportpath.read_bytes()),model_sha256=sha(data),question_key=question["QuestionCommentKey"],**{k+"_sha256":sha(v) for k,v in side.items()})
        raw=b(r)
        for suffix,value in dict(side,json=raw).items():
            f=Path(str(self.prefix)+"."+suffix);f.write_bytes(value);f.chmod(0o600)
        pinned=copy.deepcopy(oldroute);claim=dict(oldclaim,stage=alias,run_id=rid,session=final["agentSessionID"],evidence_false_input_run_id=prior,evidence_false_input_archive_sha256=sha(raw))
        old_launcher=Path(pinned["route"]["trusted_launcher"]);new_launcher=old_launcher.parent.parent/"false-input-launcher"/"opencode"
        shutil.copytree(old_launcher.parent,new_launcher.parent)
        launch_bytes=subprocess.check_output(["git","--no-replace-objects","-C",str(Path(__file__).resolve().parents[3]),"show",
              "f4070b88b06852d83f0b6e27f423d62029600842:tools/delivery/local/opencode"],timeout=5)
        self.assertEqual(sha(launch_bytes),"364978f9c8247e6851abfc42d636080b0031e1fa953f7b78cff0eb03e607d803");new_launcher.write_bytes(launch_bytes)
        config,_=x.m["evidence_transport_config"](new_launcher)
        claim.update(transport_launcher=str(new_launcher),transport_launcher_sha256=sha(launch_bytes),
                     transport_config_sha256=config,transport_inputs_sha256=sha(b"[]"))
        pinned["native_stages"][alias]=claim;final["repositoryRoute"]=pinned;self.pinned=pinned;self.alias=alias;self.claim=claim;self.old=old;self.final=final
        model=json.loads(data);x.write(x.reg/("model-turn-"+sha(UID.encode())+"-"+sha((rid+"\0"+"1").encode())+".json"),dict(model,run_id=rid,role_original_run=rid,stage=alias,launcher_sha256=sha(launch_bytes),config_sha256=config))
        x.write(x.routepath,pinned);x.write(x.history,[t.old,author,old,final])
    def test_distinct_same_report_approve_and_keyed_settlement(self):
        x=self.x;proof=x.m["verify_report_original"](x.item,x.run)
        self.assertEqual(proof["review_run"],self.final["runID"]);self.assertEqual(proof["run_id"],self.t.successor["runID"])
        self.assertEqual(self.old["Status"],"input_required");self.assertFalse(self.old.get("reviewVerdict"))
        x.settle();self.assertEqual(x.effects,["comment","state"]);x.item["State"]="Done";x.settle();self.assertEqual(x.effects,["comment","state"])
    def test_raw_archive_tamper_refuses_and_wrapper_stage_readonly(self):
        x=self.x
        for suffix in ("json","history","input","route","baseline","verdict","detector","comments"):
            f=Path(str(self.prefix)+"."+suffix);raw=f.read_bytes();f.write_bytes(raw+b" ")
            with self.subTest(suffix=suffix),self.assertRaises((ValueError,SystemExit)):x.m["verify_report_original"](x.item,x.run)
            f.write_bytes(raw)
        w=runpy.run_path(str(Path(__file__).parent.parent/"local/opencode"))
        route=dict(source_authority=self.pinned["source_authority"],source_registry_root=str(x.reg),editable_files=[],editable_roots=[])
        with patch.dict(os.environ,ITERVOX_ROUTE_KEY="cix-public-general",ITERVOX_ROUTE_RUN_ID=self.final["runID"]):
            w["verify_model_role"](route,"review",self.alias,self.final["runID"],self.pinned)
            with self.assertRaises(SystemExit):w["verify_model_role"](route,"edit",self.alias,self.final["runID"],self.pinned)
            with patch.dict(os.environ,ITERVOX_MODEL_TURN_TOKEN=""):
                with self.assertRaises(SystemExit):w["verify_model_role"](route,"review",self.alias,self.final["runID"])
            with patch.dict(os.environ,ITERVOX_MODEL_TURN_TOKEN="outer-fixture-token"):
                w["verify_model_role"](route,"review",self.alias,self.final["runID"])
                with self.assertRaises(SystemExit):w["verify_model_role"](route,"review",self.alias,"run-beef")
                with self.assertRaises(SystemExit):w["verify_model_role"](route,"review",self.alias+":nonstart:run-beef",self.final["runID"])
                with self.assertRaises(SystemExit):w["verify_model_role"](dict(route,editable_files=["src/a"]),"review",self.alias,self.final["runID"])
                missing=copy.deepcopy(self.pinned);del missing["native_stages"][self.alias]
                with self.assertRaises(SystemExit):w["verify_model_role"](route,"review",self.alias,self.final["runID"],missing)
                corrupt=copy.deepcopy(self.pinned)
                corrupt["native_stages"][self.alias]["evidence_false_input_archive_sha256"]="0"*64
                with self.assertRaises(SystemExit):w["verify_model_role"](route,"review",self.alias,self.final["runID"],corrupt)

    def test_rehashed_real_question_still_refuses(self):
        x=self.x;ip=Path(str(self.prefix)+".input");rp=Path(str(self.prefix)+".json")
        q=json.loads(ip.read_bytes());q["Context"]+="\nPlease confirm?"
        data=json.dumps(q,separators=(",",":")).encode();ip.write_bytes(data)
        r=json.loads(rp.read_bytes());r["input_sha256"]=sha(data);raw=json.dumps(r,separators=(",",":")).encode();rp.write_bytes(raw)
        pin=copy.deepcopy(self.pinned);pin["native_stages"][self.alias]["evidence_false_input_archive_sha256"]=sha(raw)
        final=dict(self.final,repositoryRoute=pin)
        x.write(x.routepath,pin);x.write(x.history,[self.t.old,self.t.successor,self.old,final])
        with self.assertRaisesRegex(ValueError,"queued narration"):x.m["verify_report_original"](x.item,x.run)

    def test_genuine_request_is_not_retrospective(self):
        q=json.loads(Path(str(self.prefix)+".input").read_bytes());v=json.loads(Path(str(self.prefix)+".verdict").read_bytes())
        for text in (q["Context"]+"\nPlease confirm?",q["Context"]+"\n<!-- itervox:needs-input -->",q["Context"].replace("Alternative considered:","Please confirm:")):
            self.assertFalse(retrospective_narration(text,KEY,self.old["profileName"],v))
if __name__=="__main__":unittest.main()
