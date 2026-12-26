"""Exact same-number owner receipt, no second branch or merge permission."""
from contextlib import nullcontext
from pathlib import Path
import hashlib,json,runpy,tempfile,unittest
from unittest.mock import patch
from types import SimpleNamespace
import test_rebase as fixture

H=Path(__file__).parent
UID="00000000-0000-4000-8000-000000000009"
KEY="UIF-9"
REPO="cix-project/cix"
def sha(raw):return hashlib.sha256(raw).hexdigest()

class PreparedWire(fixture.TestNativeRebase):
    # Reuse only the actual disposable Git rebase helper, not its test cases.
    locals().update({name:None for name in vars(fixture.TestNativeRebase) if name.startswith("test_")})
    def setUp(self):
        super().setUp()
        self.m=runpy.run_path(str(H/"finish-document"))
        self.g=self.m["prepared_rebase_callbacks"].__globals__
        self.reg=self.stage.parent/"registry-state/repository-routes";self.reg.mkdir(parents=True,mode=0o700)
        self.rc=self.stage.parent/"prepared-receipts";self.rc.mkdir(mode=0o700)
        self.item=dict(ID=UID,Identifier=KEY,Description="synthetic source",State="In Review")
        self.stage_record=dict(issue_id=UID,identifier=KEY,branch=fixture.fixture.BRANCH,route_key="cix-public",repository="https://github.com/"+REPO+".git",
                               stage=str(self.stage),run_id="run-abc",base=self.base,head=self.head,tree=self.work("rev-parse","HEAD^{tree}"),handoff_sha256="a"*64)
        self.run_record=dict(Identifier=KEY,runID="run-abc",Title="Synthetic",publicationPending=self.stage_record)
        self.original_identity=sha(json.dumps([(KEY,"run-abc",UID,self.item["Description"]),self.run_record["Title"]]).encode())
        self.binding=[self.original_identity,self.head,fixture.fixture.BRANCH]
        self.saved=dict(binding=self.binding,node="PR_17",owner=42,head=self.head,base=self.base,tree=self.stage_record["tree"])
        self.public="feature/uif-9-"+self.head[:12]
        self.write(self.reg/("stage-"+sha(UID.encode())+".json"),self.stage_record)
        root=self.stage.parent/"route-root";self.verdict=root/"issues"/sha(UID.encode())/"worktrees"/KEY/".itervox/review"/KEY/"cix-reviewer/verdict.json"
        self.verdict.parent.mkdir(parents=True)
        self.write(self.verdict,dict(verdict="approve"))
        self.write(self.reg/("route-"+sha(UID.encode())+".json"),dict(route=dict(root=str(root))))
        self.review=dict(runID="run-bbb",nativeClaimStage="review:cix-reviewer",agentSessionID="session")
        self.write(self.rc/"17.json",self.saved)
        self.write(self.rc/("create-"+self.head+".json"),dict(binding=self.binding,owner=42,base=self.base,tree=self.saved["tree"],repository=REPO,title=KEY+" Update related files",body="Refs "+KEY))
        self.enterContext(patch.dict(self.g,state=self.reg.parent,cix_reviewer=lambda *_a,**_k:self.review,
            _PUBLIC_TRANSPORTS={"cix-public":"cix-public"},_REGISTERED_SOURCES={"cix-public":(KEY,UID,"project",REPO,7)}))
        self.receiver=SimpleNamespace(pending_originals_snapshot=lambda:())
        self.callbacks=self.m["prepared_rebase_callbacks"]("cix-public",self.item,self.run_record,self.stage_record,{"RECEIPTS":self.rc},self.receiver)
        self.callbacks["snapshot"]()
    def write(self,p,obj):
        p.write_text(json.dumps(obj));p.chmod(0o600)
    def bytes_git(self,*args):return fixture.fixture.native("git","-C",str(self.wt),*args,env=self.env)
    def test_exact_old_review_without_fabricating_historical_digest(self):
        self.advance()
        self.callbacks["before"]("17",self.public,self.saved,self.tip,self.bytes_git)
        old_pending=dict(self.saved,pending=self.tip)
        self.write(self.rc/"17.json",old_pending)
        self.callbacks["pending"]("17",self.public,old_pending)
        self.work("switch","-c",self.public,self.tip);self.work("cherry-pick",self.head)
        new=self.work("rev-parse","HEAD");tree=self.work("rev-parse","HEAD^{tree}")
        ack=dict(old_pending,ack_head=self.head,observed_head=new)
        self.write(self.rc/"17.json",ack)
        self.callbacks["ack"]("17",self.public,ack)
        after=dict(self.saved,base=self.tip,head=new,tree=tree);self.write(self.rc/"17.json",after)
        self.callbacks["observed"]("17",self.public,after,self.bytes_git)
        stem=self.rc/("prepared-rebase-"+self.head+".json")
        receipt=json.loads(stem.read_text())
        self.assertFalse(receipt["reviewed_verdict_digest_recorded"])
        self.assertEqual(receipt["reviewed_verdict_sha256"],sha(self.verdict.read_bytes()))
        self.assertEqual(receipt["pr_number"],17);self.assertEqual(receipt["new_head"],new)
        self.assertEqual(receipt["publication_identity"],self.original_identity)
        for suffix,field in ((".creation","creation_receipt_sha256"),(".pending","rebase_pending_sha256"),(".ack","rebase_ack_sha256"),(".numbered-before","numbered_before_sha256"),(".numbered-after","numbered_after_sha256")):
            self.assertEqual(receipt[field],sha(Path(str(stem)+suffix).read_bytes()))
        self.assertFalse((self.rc/"merge-17.json").exists())
        # Exact observed readback is idempotent; no mutation or merge replay.
        prior=stem.read_bytes();self.callbacks["observed"]("17",self.public,after,self.bytes_git)
        self.assertEqual(stem.read_bytes(),prior)
    def test_moving_develop_after_ack_disjoint_but_touch_revert_refused(self):
        self.advance()
        def local_run(*args,**kw):
            env=dict(self.env)
            env.update(kw.get("env",{}));env["GIT_ALLOW_PROTOCOL"]="file"
            return fixture.fixture.native(*args,env=env)
        scoped={"run":local_run,"ENV":self.env,"URL":str(self.remote)}
        prove=self.m["prepared_develop_proof"]
        prove(scoped,self.stage_record,self.base,self.tip,[fixture.fixture.DOC])
        original=(self.wt/fixture.fixture.DOC).read_bytes()
        (self.wt/fixture.fixture.DOC).write_text("touch and revert fixture\n")
        self.work("commit","-am","touch candidate")
        (self.wt/fixture.fixture.DOC).write_bytes(original)
        self.work("commit","-am","revert candidate")
        self.work("push",str(self.remote),"develop")
        with self.assertRaisesRegex(SystemExit,"touched source scope"):
            prove(scoped,self.stage_record,self.base,self.work("rev-parse","HEAD"),[fixture.fixture.DOC])

    def test_linear_steps_exact_patch_and_authorship(self):
        self.work("switch",fixture.fixture.BRANCH)
        (self.wt/fixture.fixture.DOC).write_text("corrected second source step\n")
        self.work("commit","-am","UIF-9 Update related files")
        old_head=self.work("rev-parse","HEAD")
        self.advance()
        self.work("switch","-c","linear-rebased",self.tip)
        self.work("cherry-pick",self.head,old_head)
        new_head=self.work("rev-parse","HEAD")
        pub=runpy.run_path(str(H/"publish-document"))
        old,new,hashes=pub["linear_source_steps"](self.bytes_git,self.base,old_head,self.tip,new_head)
        self.assertEqual(old,[self.head,old_head]);self.assertEqual(len(new),2);self.assertEqual(len(hashes),2)
        with self.assertRaises(SystemExit):
            pub["linear_source_steps"](self.bytes_git,self.base,old_head,self.tip,new[0])
        (self.wt/fixture.fixture.DOC).write_text("wrong third source step\n")
        self.work("commit","-am","UIF-9 Update related files")
        with self.assertRaises(SystemExit):
            pub["linear_source_steps"](self.bytes_git,self.base,old_head,self.tip,self.work("rev-parse","HEAD"))

    def test_merge_intent_or_recorded_digest_mismatch_prevents_prepared_request(self):
        self.advance();self.write(self.rc/"merge-17.json",dict(binding=self.binding,phase="sending"))
        with self.assertRaises(SystemExit):self.callbacks["before"]("17",self.public,self.saved,self.tip,self.bytes_git)
        (self.rc/"merge-17.json").unlink()
        self.review["reviewedVerdictSHA"]="b"*64
        with self.assertRaises(SystemExit):self.callbacks["before"]("17",self.public,self.saved,self.tip,self.bytes_git)
        self.assertFalse(list(self.rc.glob("prepared-rebase-*")))

class PreparedReservationRetry(unittest.TestCase):
    def test_exact_append_only_marker_shape(self):
        m=runpy.run_path(str(H/"finish-document"))
        key="source-prepared-rebase:run-abcd:retry:run-efab"
        marker=dict(stage=key,run_id="run-cdef",profile="provider",backend="opencode",pool="pool",host="",
                    command_sha256="a"*64,correction_author_run_id="run-abcd",correction_head="a"*40,
                    correction_base="b"*40,correction_tree="c"*40,correction_failure_sha256="d"*64,
                    prepared_rebase_predecessor_run_id="run-efab",prepared_rebase_predecessor_sha256="e"*64)
        self.assertEqual(m["native_launch_shape"](marker,key),marker)
        for changed in (dict(prepared_rebase_predecessor_run_id="run-cdef"),dict(prepared_rebase_predecessor_sha256="x"*64),dict(session="forged-model")):
            with self.subTest(changed=changed),self.assertRaises(SystemExit):
                m["native_launch_shape"](dict(marker,**changed),key)

if __name__=="__main__":unittest.main()
