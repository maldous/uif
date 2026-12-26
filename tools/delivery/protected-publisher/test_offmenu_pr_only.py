"""Actual protected publication/receipt/owner readback on disposable Git only.

The GitHub and Linear APIs are isolated fixtures, never live credentials or a
real PR. No validation or review result is manufactured by PR staging.
"""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from test_offmenu_fixture_scope import SCOPE, projected
from unittest.mock import patch

from custody_receiver import Authority, Receiver
import offmenu_owner

ROOT = Path(__file__).resolve().parent
REPO = "maldous/offmenu"
URL = "https://github.com/maldous/offmenu.git"
IDENTIFIER = "UIF-9"
ISSUE = "11111111-1111-4111-8111-111111111111"
BRANCH = "feature/uif-9-owned-fixture"
PATHS = ["apps/web/src/owned-example.js", "tests/web/owned-example.test.mjs"]
TIT = IDENTIFIER + " Update related files"


class OffMenuPRPreparationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.env = {"PATH":"/usr/bin:/bin","HOME":str(self.root),
                    "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
                    "GIT_ALLOW_PROTOCOL":"file","GIT_TERMINAL_PROMPT":"0"}
        self.stage = self.root/"stage.git"
        self.remote = self.root/"remote.git"
        self.work = self.root/"work"
        self.git("init","--bare",str(self.remote))
        self.git("init","-b","develop",str(self.work))
        self.write_files("original")
        (self.work/"package.json").write_text(json.dumps(dict(name="owned-web-fixture",version="1.0.0",
            type="module",scripts={"test":"node --test tests/web/*.test.mjs"})))
        (self.work/"package-lock.json").write_text(json.dumps(dict(name="owned-web-fixture",version="1.0.0",
            lockfileVersion=3,requires=True,packages={"":{"name":"owned-web-fixture","version":"1.0.0"}})))
        self.git("-C",str(self.work),"add",*PATHS,"package.json","package-lock.json")
        self.git("-C",str(self.work),"commit","-m","base")
        self.base=self.work_git("rev-parse","HEAD")
        self.git("-C",str(self.work),"push",str(self.remote),"develop")
        self.work_git("switch","-c",BRANCH)
        self.write_files("accepted")
        self.work_git("commit","-am",TIT)
        self.head=self.work_git("rev-parse","HEAD")
        self.tree=self.work_git("rev-parse","HEAD^{tree}")
        self.git("clone","--bare",str(self.work),str(self.stage))
        self.public="feature/uif-9-"+self.head[:12]
        self.receipts=self.root/"receipts";self.receipts.mkdir(mode=0o700)
        self.auth=Authority(self.receipts,clock=lambda:0,boot_id="fixture-boot")
        self.receiver=Receiver(self.auth,self.auth.acquire("fixture-owner",eligible=True,ttl_seconds=10))
        self.effects=[];self.pr=None;self.scope_calls=0
        self.transport=runpy.run_path(str(ROOT/"publish-document"))["publish"].__globals__
        self.native=self.transport["run"]
        self.transport.update(REPO=REPO,URL=URL,PUBLIC_SELECTOR="offmenu",PUBLIC_OWNER="offmenu",
                              ALLOW_REBASE=False,RECEIPTS=self.receipts,api=self.api,run=self.run_fake)
        self.stage_doc=dict(stage=str(self.stage),branch=BRANCH,run_id="run-"+"c"*16,public_branch=self.public,
                            identifier=IDENTIFIER,issue_id=ISSUE,repository=REPO,route_key="offmenu",
                            base=self.base,head=self.head,tree=self.tree,paths=PATHS)

        projected(self.stage_doc)

    def write_files(self, value):
        implementation,test=(self.work/p for p in PATHS)
        implementation.parent.mkdir(parents=True,exist_ok=True)
        test.parent.mkdir(parents=True,exist_ok=True)
        implementation.write_text("export const label = "+json.dumps(value)+";\n")
        test.write_text("import assert from 'node:assert/strict';\n"
                        "import test from 'node:test';\n"
                        "import {label} from '../../apps/web/src/owned-example.js';\n"
                        "test('owned behavior',()=>assert.equal(label,"+json.dumps(value)+"));\n")

    def git(self,*args):
        return subprocess.check_output(["git","-c","user.name=fixture","-c","user.email=fixture@example.invalid",
                                        "-C",str(self.root),*args],env=self.env,stderr=subprocess.DEVNULL).decode().strip()

    def work_git(self,*args):
        return self.git("-C",str(self.work),*args)

    def run_fake(self,*args,**kw):
        self.assertEqual(args[0],"git","PR-only staging must not execute check or merge processes")
        env=dict(self.env)
        if "GIT_ALTERNATE_OBJECT_DIRECTORIES" in kw.get("env",{}):
            env["GIT_ALTERNATE_OBJECT_DIRECTORIES"]=kw["env"]["GIT_ALTERNATE_OBJECT_DIRECTORIES"]
        if "push" in args:
            self.effects.append("push")
            self.assertIn("--force-with-lease=refs/heads/"+self.public+":",args)
            self.assertIn(URL,args)
        return self.native(*(str(self.remote) if x==URL else x for x in args),env=env)

    def repo_info(self):
        return dict(full_name=REPO,id=1416253963,private=False,owner={"login":"maldous"},
                    permissions={"push":True},allow_merge_commit=True,delete_branch_on_merge=False)

    def api(self,endpoint,*args,**kw):
        prefix="repos/"+REPO
        if endpoint=="user":
            return dict(id=42,login="maldous")
        if endpoint==prefix:
            return self.repo_info()
        if endpoint==prefix+"/rules/branches/develop":
            return []
        if endpoint==prefix+"/branches/develop":
            return dict(protected=False)
        if endpoint==prefix+"/git/ref/heads/develop":
            return dict(object=dict(sha=self.git("--git-dir="+str(self.remote),"rev-parse","develop")))
        if endpoint==prefix+"/pulls":
            return self.pr_call(args)
        if endpoint==prefix+"/pulls/17":
            return deepcopy(self.pr)
        if endpoint==prefix+"/pulls/17/files?per_page=100":
            return [dict(filename=p,status="modified") for p in PATHS]
        if endpoint==prefix+"/git/commits/"+self.head:
            return dict(sha=self.head,tree=dict(sha=self.tree),parents=[dict(sha=self.base)])
        self.fail("foreign GitHub effect attempted: "+endpoint)

    def pr_call(self,args):
        if "GET" in args:
            self.assertIn("head=maldous:"+self.public,args)
            return [deepcopy(self.pr)] if self.pr else []
        self.assertIn("POST",args)
        self.assertIn("title="+TIT,args)
        self.assertIn("head="+self.public,args)
        self.effects.append("create")
        repo=dict(full_name=REPO)
        self.pr=dict(number=17,node_id="PR_17",user=dict(id=42),state="open",draft=False,
                     title=TIT,body="Refs "+IDENTIFIER,mergeable=True,merged_at=None,changed_files=len(PATHS),
                     head=dict(sha=self.head,repo=repo,ref=self.public),base=dict(sha=self.base,repo=repo,ref="develop"))
        return deepcopy(self.pr)

    def linear_read(self,issue):
        self.assertEqual(issue,ISSUE)
        return dict(id=ISSUE,project_id=offmenu_owner.PROJECT,state="In Review")

    def check_scope(self):
        self.scope_calls+=1
        offmenu_owner.check_scope(self.api)

    def prepare(self):
        return offmenu_owner.prepare_original_pr(self.stage_doc,self.transport,check_scope=self.check_scope,
                                                 linear_read=self.linear_read,receiver=self.receiver)

    def test_exact_stage_receipt_remains_open_and_reentry_has_no_merge(self):
        first=self.prepare()
        second=self.prepare()
        self.assertEqual(first,second)
        self.assertTrue(first["awaiting_offmenu_validation"])
        self.assertEqual((first["pr"],first["base"],first["head"],first["tree"],first["paths"]),
                         (17,self.base,self.head,self.tree,PATHS))
        self.assertEqual(self.effects,["push","create"])
        self.assertEqual(self.git("--git-dir="+str(self.remote),"rev-parse",self.public),self.head)
        self.assertEqual(self.git("--git-dir="+str(self.remote),"rev-parse","develop"),self.base)
        retained=json.loads((self.receipts/"17.json").read_text())
        self.assertEqual(retained,dict(binding=[self.stage_doc["run_id"],self.head,BRANCH],node="PR_17",owner=42,
                                       base=self.base,head=self.head,tree=self.tree))
        self.assertFalse((self.receipts/"merge-17.json").exists())
        self.assertGreater(self.scope_calls,0)

    def test_generic_nonpilot_owner_projection_prepares_exact_same_pr(self):
        from offmenu_source_authority import OWNER,TEAM,PROJECT,URL as PUBLIC_URL,project_original
        stage=dict(self.stage_doc,run_id="run-"+"c"*16,public_branch=self.public,handoff_sha256="d"*64)
        authority=dict(owner_id=OWNER, issue_id=ISSUE, team_id=TEAM,project_id=PROJECT,repository=PUBLIC_URL,
                       public=True,ordinary_source=True,description_sha256="a"*64,paths=PATHS)
        binding=dict(issue_id=ISSUE,identifier=IDENTIFIER,branch_name=BRANCH,
                     route=dict(key="offmenu",team_id=TEAM,project_id=PROJECT,source_owner_id=OWNER,clone_url=PUBLIC_URL,
                       base_branch="develop",reviewer_profile="offmenu-reviewer",source_roots=["apps/web/src","tests/web"],
                       owner_validation_root=str(self.root/"validation"),staging_url=str(self.stage)),
                     source_authority=authority,native_launch={"run_id":stage["run_id"]})
        stage["owner_source_projection"]=project_original(stage,binding,authority)
        self.stage_doc=stage
        altered=deepcopy(stage);altered["owner_source_projection"]["source_authority_sha256"]="0"*64
        with self.assertRaises(ValueError):offmenu_owner.prepare_original_pr(altered,self.transport,
                     check_scope=self.check_scope,linear_read=self.linear_read,receiver=self.receiver)
        self.assertEqual(self.effects,[])
        first=self.prepare();self.assertEqual(first,self.prepare())
        self.assertEqual((first["pr"],first["base"],first["head"],first["tree"],first["paths"]),(17,self.base,self.head,self.tree,PATHS))
        self.assertTrue(first["awaiting_offmenu_validation"])
        self.assertEqual(self.effects,["push","create"])
        self.assertFalse((self.receipts/"merge-17.json").exists())

    def test_offmenu_cannot_fall_into_normal_publisher_merge(self):
        with self.assertRaisesRegex(SystemExit,"PR-only owner transport"):
            self.transport["publish"](self.stage,BRANCH,self.base,self.head,None,self.tree,
                                      check_scope=self.check_scope,run_identity="a"*64,effect_receiver=self.receiver)
        self.assertEqual(self.effects,[])

    def test_new_prepared_rebase_or_append_custody_cannot_cross_owner(self):
        for kwargs in ({"review_rebase":{}}, {"retained_pr":{}}, {"append_parent":self.base}, {"linear_heads":[]}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(SystemExit,"PR-only owner transport"):
                self.transport["publish"](self.stage,BRANCH,self.base,self.head,None,self.tree,
                                          check_scope=self.check_scope,run_identity="a"*64,
                                          effect_receiver=self.receiver,prepare_only=True,**kwargs)
        self.assertEqual(self.effects,[])

    def test_missing_custody_refused_before_external_effect(self):
        with self.assertRaisesRegex(SystemExit,"PR-only owner transport"):
            self.transport["publish"](self.stage,BRANCH,self.base,self.head,None,self.tree,
                                      check_scope=self.check_scope,run_identity="a"*64,prepare_only=True)
        self.assertEqual(self.effects,[])

    def test_wrong_owner_or_repository_refused_before_effect(self):
        for changed in ({"REPO":"maldous/uif"},{"PUBLIC_OWNER":"cloud"},{"ALLOW_REBASE":True}):
            with self.subTest(changed=changed),patch.dict(self.transport,changed):
                with self.assertRaisesRegex(SystemExit,"PR-only owner transport"):
                    self.transport["publish"](self.stage,BRANCH,self.base,self.head,None,self.tree,
                                              check_scope=self.check_scope,run_identity="a"*64,
                                              effect_receiver=self.receiver,prepare_only=True)
        self.assertEqual(self.effects,[])

    def test_develop_advance_holds_original_without_rebase(self):
        self.work_git("switch","develop")
        (self.work/"unrelated.txt").write_text("new accepted base\n")
        self.work_git("add","unrelated.txt")
        self.work_git("commit","-m","advance")
        self.work_git("push",str(self.remote),"develop")
        with self.assertRaisesRegex(SystemExit,"source base advanced"):
            self.prepare()
        self.assertEqual(self.effects,[])

    def test_existing_merge_intent_never_replayed(self):
        self.prepare()
        (self.receipts/"merge-17.json").write_text("{}")
        with self.assertRaisesRegex(SystemExit,"existing merge intent"):
            self.prepare()
        self.assertEqual(self.effects,["push","create"])

    def test_wrong_canonical_head_or_changed_paths_held(self):
        self.prepare()
        self.pr["changed_files"]=1
        with self.assertRaisesRegex(ValueError,"changed paths mismatch"):
            self.prepare()
        self.assertEqual(self.effects,["push","create"])


if __name__=="__main__":
    unittest.main()
