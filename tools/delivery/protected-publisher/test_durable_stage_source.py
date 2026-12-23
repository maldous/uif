"""A private stage approval transfers no public merge authority."""
from copy import deepcopy
import hashlib,json
from pathlib import Path
import runpy,tempfile,unittest
from unittest.mock import patch

H=Path(__file__).parent
UID="0e5dd4f5-5779-402e-a5e3-f93adb963cd7"
KEY="UIF-1647"
SOURCE="run-abcdef"
HOST="run-987654"
def digest(raw):return hashlib.sha256(raw).hexdigest()
def encode(obj):return json.dumps(obj,separators=(",",":")).encode()

class DurableStage(unittest.TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.reg=self.temp/"repository-routes";self.reg.mkdir(mode=0o700)
        self.suffix=digest((UID+"\0"+SOURCE).encode())
        self.module=runpy.run_path(str(H/"finish-document"))
        self.verify=self.module["verify_native_stage_recovery"]
        launch=dict(run_id=SOURCE,profile="pool",backend="opencode",pool="shared",host="",command_sha256="a"*64,session="source-session")
        self.pinned=dict(issue_id=UID,identifier=KEY,branch_name="feature/uif-1647-test",
                         route=dict(key="cix-public",clone_url="https://github.com/cix-project/cix.git",staging_url=str(self.temp/"stage")),
                         native_launch=launch)
        self.stage=dict(issue_id=UID,identifier=KEY,route_key="cix-public",repository=self.pinned["route"]["clone_url"],
                        stage=self.pinned["route"]["staging_url"],branch=self.pinned["branch_name"],run_id=SOURCE,
                        base="a"*40,head="b"*40,tree="c"*40,handoff_sha256="d"*64)
        model=dict(issue_id=UID,run_id=SOURCE,role_original_run=SOURCE,phase="finished",exit=0,role="edit",stream_sha256="e"*64)
        self.model=self.file("model-turn-"+digest(UID.encode())+"-original.json",model)
        req=dict(ID="f"*24,RunID=SOURCE,Identifier=KEY,Lane="human",Status="pending",
                 Paths=["rust/cix-native/Makefile"],PathsTotal=1,
                 Command=f"Stage exact commit {self.stage['head']} from {self.stage['branch']} to private local {self.stage['stage']} (no public forge push or merge)")
        self.wait=dict(version=1,stage=self.stage,route_sha256=digest(encode(self.pinned)),route_snapshot=self.pinned,
                       model_sha256=[digest(self.model.read_bytes())],request=req,
                       handoff=dict(issue_id=UID,run_id=SOURCE,sha256=self.stage["handoff_sha256"]),question_key="exact")
        self.wfile=self.file("human-stage-wait-"+self.suffix+".json",self.wait)
        wait_sha=digest(self.wfile.read_bytes())
        self.decision=dict(version=1,wait_sha256=wait_sha,request_id=req["ID"],approved=True,via="dashboard",
                           reply_sha256=digest(b"approve"),decided_at="2026-12-23T01:00:00Z")
        self.dfile=self.file("human-stage-decision-"+self.suffix+".json",self.decision)
        self.source=dict(Identifier=KEY,Title="exact",runID=SOURCE,Status="stage_approval_pending",Kind="",
                         repositoryRoute=self.pinned,branchName=self.pinned["branch_name"],
                         nativeOriginalRunID=SOURCE,nativeStageSourceRunID=SOURCE,nativeStageWaitSHA256=wait_sha,
                         nativeProviderProfile="pool",profileName="pool",Backend="opencode",pool="shared",WorkerHost="",agentSessionID="source-session")
        self.host=dict(Identifier=KEY,Title="exact",runID=HOST,Status="succeeded",Kind="",
                       repositoryRoute=self.pinned,branchName=self.pinned["branch_name"],nativeOriginalRunID=SOURCE,
                       nativeStageRecovery=True,nativeStageSourceRunID=SOURCE,nativeStageWaitSHA256=wait_sha,
                       nativeStageDecisionSHA256=digest(self.dfile.read_bytes()),publicationPending=self.stage,
                       TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0)
        self.history=[self.source,self.host]
        self.enterContext(patch.dict(self.verify.__globals__,state=self.temp,read=lambda _:self.history))
    def file(self,name,obj):
        p=self.reg/name;p.write_bytes(encode(obj));p.chmod(0o600);return p
    def pins(self):
        fields=dict(version=1,issue_id=UID,source_run_id=SOURCE,wait_sha256=self.host["nativeStageWaitSHA256"])
        self.file("human-stage-author-"+self.suffix+".json",dict(fields,runs=[self.source]))
        self.file("human-stage-settled-"+self.suffix+".json",dict(fields,runs=[self.host]))
    def test_host_and_source_identity_and_evicted_source_history(self):
        self.assertEqual(self.verify(self.pinned,self.pinned,self.host),self.source)
        self.pins();self.history=[self.host]
        self.assertEqual(self.verify(self.pinned,self.pinned,self.host),self.source)
    def test_refuse_modified_approval_or_overlapping_history(self):
        self.pins()
        wrong=deepcopy(self.source);wrong["Title"]="changed"
        self.history=[wrong,self.host]
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
        self.history=[self.source,self.host]
        self.dfile.write_bytes(encode(dict(self.decision,approved=False)))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
    def test_refuse_model_replay_or_unknown_host_tokens(self):
        self.host["TotalTokens"]=1
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)
        self.host["TotalTokens"]=0;self.model.write_bytes(encode({"issue_id":UID,"run_id":SOURCE,"phase":"started"}))
        with self.assertRaises(SystemExit):self.verify(self.pinned,self.pinned,self.host)

if __name__=="__main__":unittest.main()
