"""Exact synthetic bridge verification; no real external or tracker effects."""
import base64,hashlib,json,subprocess,tempfile,unittest,copy
from pathlib import Path
from ordinary_resume_transport import verify,OLD,NEW
sha=lambda b:hashlib.sha256(b).hexdigest()
wire=lambda obj:json.dumps(obj,separators=(",",":"),ensure_ascii=False).encode()
class OrdinaryResumeTransportFixture(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.reg=root/"registry";self.reg.mkdir()
        self.uid="00000000-0000-4000-8000-000000999999";self.ident="UIF-999999";self.branch="feature/uif-999999-fixture"
        self.prior="run-1111111111111111";self.failed="run-2222222222222222";self.run="run-3333333333333333";self.session="ses_fixture"
        self.cfg="b"*64
        gen=root/("a"*64);old=gen/"tools/delivery/local/opencode";new=gen.parent/(gen.name+"-handoff-"+NEW[:12])/"tools/delivery/local/opencode"
        for f in (old,new):f.parent.mkdir(parents=True)
        historical=subprocess.check_output(["git","--no-replace-objects","-C",str(Path(__file__).resolve().parents[3]),"show","a1ae70a67e3491255ba9aea41948546d2607a2bd:tools/delivery/local/opencode"],timeout=5)
        successor=(Path(__file__).resolve().parents[1]/"local/retained-handoff-opencode").read_bytes()
        self.assertEqual(sha(historical),OLD);self.assertEqual(sha(successor),NEW)
        old.write_bytes(historical);new.write_bytes(successor)
        self.new=new
        launch=dict(run_id=self.prior,profile="fixture",backend="opencode",pool="",host="",session=self.session)
        route=dict(trusted_launcher=str(old),trusted_inputs=[str(old.parent/"entry"),str(root/"shared")])
        self.pinned=dict(issue_id=self.uid,identifier=self.ident,branch_name=self.branch,route=route,source_authority=dict(ordinary_source=True),native_launch=launch)
        common=dict(Identifier=self.ident,branchName=self.branch,nativeOriginalRunID=self.prior,nativeProviderProfile="fixture",profileName="fixture",Backend="opencode",WorkerHost="",agentSessionID=self.session,nativeExitSessionID=self.session,repositoryRoute=copy.deepcopy(self.pinned))
        prior=dict(common,runID=self.prior,SessionID=self.prior,Status="input_required",StartedAt="2020-01-02T03:04:03Z",FinishedAt="2020-01-02T03:04:04Z",TurnCount=2,TotalTokens=20,InputTokens=19,OutputTokens=1)
        failed=dict(common,runID=self.failed,SessionID=self.failed,Status="failed",StartedAt="2020-01-02T03:04:06Z",FinishedAt="2020-01-02T03:04:07Z",nativeResumed=True,TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0)
        self.history=[prior,failed];oldraw=wire(self.history)
        body=b"fixture archived handoff"
        handoff=dict(issue_id=self.uid,run_id=self.prior,sha256=sha(body),contents=base64.b64encode(body).decode())
        (self.reg/("handoff-"+sha((self.uid+"\0"+self.prior).encode())+".json")).write_bytes(wire(handoff))
        meta=wire({".itervox/handoff/2020-01-02T03-04-03.678Z_fixture.md":sha(body)})
        archive=wire(dict(history=base64.b64encode(oldraw).decode(),metadata=meta.decode(),question_key="fixture-question",pending_queued_at="2020-01-02T03:04:05Z",context_sha256="b"*64,reply_sha256="a"*64))
        self.archive=self.reg/("ordinary-resume-transport-"+sha((self.uid+"\0"+self.run).encode())+".json");self.archive.write_bytes(archive)
        orig=dict(issue_id=self.uid,run_id=self.prior,role_original_run=self.prior,role="edit",stage="",role_profile="fixture",phase="finished",exit=0,turn=1,session="",launcher_sha256=OLD,config_sha256=self.cfg,prompt_sha256="d"*64,stream_sha256="e"*64)
        raw=wire(orig);self.model=self.reg/("model-turn-"+sha(self.uid.encode())+"-"+sha((self.prior+"\0"+"1").encode())+".json");self.model.write_bytes(raw)
        inputs=[str(new.parent/"entry"),str(root/"shared")]
        self.bridge=dict(run_id=self.run,original_run_id=self.prior,failed_run_id=self.failed,session_sha256=sha(self.session.encode()),reply_sha256="a"*64,question_sha256=sha(b"fixture-question"),context_sha256="b"*64,pending_queued_at="2020-01-02T03:04:05Z",archive_sha256=sha(archive),history_sha256=sha(oldraw),original_model_sha256=sha(raw),handoff_metadata_sha256=sha(meta),source_base="a"*40,source_tree="b"*40,launcher=str(new),launcher_sha256=NEW,inputs_sha256=sha(wire(inputs)),config_sha256=self.cfg)
    def check(self,bridge=None,completed=None):
        return verify(self.pinned,bridge or self.bridge,self.reg,self.history,lambda p,limit=65536:p.read_bytes(),lambda p:p.read_bytes(),lambda p:(self.cfg,{"fixture":True}),completed=completed)
    def test_exact_bridge_and_completed_model(self):
        self.assertEqual(self.check(),self.new)
        completed=dict(self.history[0],runID=self.run,SessionID=self.run,Status="input_required",StartedAt="2020-01-02T03:04:08Z",FinishedAt="2020-01-02T03:04:09Z",nativeResumed=True,nativeOriginalRunID=self.prior,agentSessionID=self.session,nativeExitSessionID=self.session,TotalTokens=5)
        completed["Identifier"]=self.ident;self.history.append(completed)
        journal=dict(issue_id=self.uid,run_id=self.run,role_original_run=self.run,role="edit",stage="",role_profile="fixture",phase="finished",exit=0,turn=1,session=self.session,launcher_sha256=NEW,config_sha256=self.cfg,prompt_sha256="d"*64,stream_sha256="e"*64)
        p=self.reg/("model-turn-"+sha(self.uid.encode())+"-fixture-resume.json");p.write_bytes(wire(journal))
        self.assertEqual(self.check(completed=completed),self.new)
        journal["session"]="ses_other";p.write_bytes(wire(journal))
        with self.assertRaises(SystemExit):self.check(completed=completed)
    def test_wrong_generation_session_history_or_old_model_refused(self):
        for change in (dict(launcher_sha256=OLD),dict(session_sha256="f"*64),dict(question_sha256="f"*64),dict(context_sha256="f"*64),dict(pending_queued_at="2020-01-02T03:04:06Z"),dict(history_sha256="f"*64),dict(original_model_sha256="f"*64),dict(config_sha256="f"*64)):
            with self.subTest(change=change),self.assertRaises(SystemExit):self.check(dict(self.bridge,**change))
        self.history[-1]["TotalTokens"]=1
        with self.assertRaises(SystemExit):self.check()
        self.history[-1]["TotalTokens"]=0
        p=self.reg/("model-turn-"+sha(self.uid.encode())+"-unknown.json");p.write_bytes(wire({"run_id":self.failed}))
        with self.assertRaises(SystemExit):self.check()

    def test_metadata_original_time_profile_and_single_receipt(self):
        raw=self.archive.read_bytes();archive=json.loads(raw);meta=json.loads(archive["metadata"]);path,value=next(iter(meta.items()))
        for replacement in ({path.replace("03-04-03.678","03-04-05.678"):value},{path.replace("_fixture","_foreign"):value},{path:value,path.replace("03-04-03.678","03-04-03.679"):value}):
            changed=dict(archive,metadata=wire(replacement).decode());raw2=wire(changed);self.archive.write_bytes(raw2)
            bridge=dict(self.bridge,archive_sha256=sha(raw2),handoff_metadata_sha256=sha(wire(replacement)))
            with self.assertRaises(SystemExit):self.check(bridge)
        self.archive.write_bytes(raw)
