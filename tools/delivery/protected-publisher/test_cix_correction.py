"""Immutable correction lineage, with stale/fabricated review refusals."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
from test_pilot_fixtures import with_archived_bindings
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
UID="0e5dd4f5-5779-402e-a5e3-f93adb963cd7"
ISSUE="UIF-1647"
BRANCH="feature/uif-1647-test"
BASE="a"*40
TREE="b"*40
HEAD="c"*40
BASE_TREE="d"*40
AUTHOR="run-aaa"
BLOCK="run-bbb"
CORRECTION="run-ccc"
REVIEW="run-ddd"
BLOCK_STAGE="review:cix-reviewer"
CORRECTION_STAGE="correction:"+BLOCK
REVIEW_STAGE="review:cix-reviewer:"+CORRECTION

def claim(run, role, session, stage=""):
    v=dict(profile="provider",backend="opencode",pool="",host="",command_sha256="e"*64,
           run_id=run,session=session)
    if stage:v.update(stage=stage,role_profile=role)
    return v

def observed(v, route, *, kind="", verdict=None):
    r=dict(Identifier=ISSUE,Title="Source",Kind=kind,Status="succeeded",
           profileName=v.get("role_profile",v["profile"]),Backend=v["backend"],
           nativeProviderProfile=v["profile"],runID=v["run_id"],nativeOriginalRunID=v["run_id"],
           agentSessionID=v["session"],nativeExitSessionID=v["session"],
           branchName=BRANCH,repositoryRoute=copy.deepcopy(route))
    if v.get("stage"):r["nativeClaimStage"]=v["stage"]
    if verdict:r["reviewVerdict"]=verdict
    return r

class CorrectionProof(unittest.TestCase):
    def setUp(self):
        self.m=with_archived_bindings(runpy.run_path(str(HERE/"finish-document")))
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state=self.root/"state"; self.svc=self.root/"svc"
        self.registry=self.state/"repository-routes"; self.registry.mkdir(parents=True,mode=0o700)
        (self.svc/"logs").mkdir(parents=True)
        self.item=dict(ID=UID,Identifier=ISSUE)
        self.staged=dict(head=HEAD,tree=TREE,base=BASE,branch=BRANCH)
        a=claim(AUTHOR,"provider","author-session")
        self.pinned=dict(issue_id=UID,identifier=ISSUE,branch_name=BRANCH,route=dict(key="cix-public-general",reviewer_profile="cix-reviewer"),native_launch=a)
        project="9015ca89-b012-4b29-98f9-dbc17c9b8eb6"
        repo="https://github.com/cix-project/cix.git"
        spec=self.m["owner_route_config"]()["routes"]["cix-public-general"]
        self.pinned["route"].update(team_id=spec["team_id"],source_owner_id=spec["source_owner_id"],
            source_correction=True,public_source=True,source_explicit_repository=True,project_id=project,clone_url=repo)
        self.pinned["source_authority"]=dict(owner_id=spec["source_owner_id"],team_id=spec["team_id"],issue_id=UID,
            project_id=project,repository=repo,public=True,ordinary_source=True)
        self.author=observed(a,self.pinned)
        b=claim(BLOCK,"cix-reviewer","block-session",BLOCK_STAGE)
        self.pinned["native_stages"]={BLOCK_STAGE:b}
        self.block=observed(b,self.pinned,kind="reviewer",verdict="block")
        c=claim(CORRECTION,"provider","correction-session",CORRECTION_STAGE)
        c.update(correction_author_run_id=AUTHOR,correction_base=BASE,correction_tree=BASE_TREE)
        self.pinned["native_stages"][CORRECTION_STAGE]=c
        self.correction=observed(c,self.pinned)
        self.correction["publicationPending"]=self.staged.copy()
        v=claim(REVIEW,"cix-reviewer","review-session",REVIEW_STAGE)
        self.pinned["native_stages"][REVIEW_STAGE]=v
        self.review=observed(v,self.pinned,kind="reviewer",verdict="approve")
        self.review.update(reviewedHead=HEAD,reviewedTree=TREE)
        self.hist=[self.author,self.block,self.correction,self.review]
        self.enterContext(patch.dict(self.m["native_route_history"].__globals__,state=self.state,svc=self.svc,
                                     verify_public_stage=lambda *_:self.staged))
    def record(self):
        f=self.registry/("route-"+hashlib.sha256(UID.encode()).hexdigest()+".json")
        f.write_text(json.dumps(self.pinned));f.chmod(0o600)
        (self.svc/"logs/history.json").write_text(json.dumps(self.hist))
    def correct(self):
        self.record()
        return self.m["native_route_history"](self.pinned,self.correction["repositoryRoute"],self.correction)
    def reviewed(self):
        self.record()
        return self.m["verify_cix_review"](self.item,self.correction)
    def test_exact_original_correction_and_fresh_review(self):
        self.assertTrue(self.correct()); self.assertEqual(self.reviewed(),REVIEW)
    def test_old_original_not_substituted(self):
        self.record()
        self.assertIsNone(self.m["native_route_history"](self.pinned,self.author["repositoryRoute"],self.author))
        with self.assertRaisesRegex(SystemExit,"not bound"):
            self.m["verify_cix_review"](self.item,self.author)
    def test_wrong_correction_base_or_prior_effect_or_old_block_rejected(self):
        for row,key,v in ((self.correction["publicationPending"],"base","f"*40),
                          (self.author,"publicationPending",{"head":"f"*40}),
                          (self.block,"reviewVerdict","approve"),
                          (self.block,"agentSessionID","author-session")):
            with self.subTest(key=key),patch.dict(row,{key:v}),self.assertRaises(SystemExit):
                self.correct()
    def test_new_independent_verdict_head_and_role_required(self):
        for key,v in (("reviewVerdict","block"),("reviewedHead","f"*40),("reviewedTree","f"*40),
                      ("nativeClaimStage",BLOCK_STAGE),("agentSessionID","correction-session")):
            with self.subTest(key=key),patch.dict(self.review,{key:v}),self.assertRaises(SystemExit):
                self.reviewed()
    def test_missing_private_claim_or_correction_snapshot_rejected(self):
        with patch.dict(self.correction["repositoryRoute"],native_stages={BLOCK_STAGE:self.pinned["native_stages"][BLOCK_STAGE]}),self.assertRaises(SystemExit):
            self.correct()
