"""Synthetic exact owner validation transport/receipt tests; no Windmill calls."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_offmenu_fixture_scope import SCOPE, projected
from offmenu_validation import (request_for,launch_or_observe,terminal_readback,terminal_readback_scoped,local_source_readback,
    validation_receipt,sha,COMMANDS,REPO,VALIDATOR,INNER,SCRIPT)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.receipts=self.tmp/"owner";self.receipts.mkdir(mode=0o700)
        self.root=self.tmp/"checks";self.root.mkdir()
        self.uid=next(iter(SCOPE));key,paths=SCOPE[self.uid]
        if getattr(self,"generic",False):
            self.uid="aaaabbbb-cccc-4ddd-8eee-ffffffffffff";key="UIF-9001"
            paths=("apps/web/src/fixture.js","tests/web/fixture.test.mjs")
        self.work=self.tmp/"source";self.work.mkdir()
        self.git("init","-qb","develop")
        (self.work/"package-lock.json").write_text("{}\n")
        (self.work/".gitignore").write_text("node_modules/\n")
        for path in paths:
            p=self.work/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text("old\n")
        self.git("add",".");self.git("commit","-qm","base")
        base=self.git("rev-parse","HEAD").decode().strip()
        for path in paths:(self.work/path).write_text("new\n")
        self.git("commit","-qam","candidate")
        head=self.git("rev-parse","HEAD").decode().strip();tree=self.git("rev-parse","HEAD^{tree}").decode().strip()
        self.stage=dict(issue_id=self.uid,identifier=key,repository=REPO,route_key="offmenu",run_id="run-"+"c"*16,
                        branch="feature/"+key.lower()+"-delivery",public_branch="feature/"+key.lower()+"-"+head[:12],
                        base=base,head=head,tree=tree,paths=list(paths))
        if getattr(self,"generic",False):
            from offmenu_source_authority import OWNER,TEAM,PROJECT,URL,project_original
            self.stage.update(run_id="run-"+"c"*16,handoff_sha256="d"*64,stage="/fixture/offmenu/outgoing.git")
            authority=dict(owner_id=OWNER,issue_id=self.uid,team_id=TEAM,project_id=PROJECT,repository=URL,
                           public=True,ordinary_source=True,description_sha256="a"*64,paths=list(paths))
            original=dict(issue_id=self.uid,identifier=key,branch_name=self.stage["branch"],
                route=dict(key="offmenu",team_id=TEAM,project_id=PROJECT,source_owner_id=OWNER,clone_url=URL,
                     base_branch="develop",reviewer_profile="offmenu-reviewer",source_roots=["apps/web/src","tests/web"],
                     owner_validation_root="/fixture/private/validation",staging_url=self.stage["stage"]),
                source_authority=authority,native_launch={"run_id":self.stage["run_id"]})
            self.stage["owner_source_projection"]=project_original(self.stage,original,authority)
        if "owner_source_projection" not in self.stage:projected(self.stage)
        self.request=request_for(self.stage);op=self.request["operation_id"]
        target=self.root/("offmenu-"+op)/"work/source";target.parent.mkdir(parents=True)
        self.work.rename(target);self.work=target
        (target/"node_modules").mkdir();(target/"node_modules/.package-lock.json").write_text("{}\n")
        self.outer_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";self.child_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        unit="uif-foo-"+sha(self.request["host_job_id"].encode())+".service"
        self.body=dict(version="project-checks/1",status="passed",identity=dict(repository=REPO,
                    branch=self.stage["public_branch"],commit=head,tree=tree),clean_checkout=True,
                    base_checkout_verified_clean=True,target="test",production_deployed=False,
                    source_changes_after="not inspected outside sandbox",environment=dict(node="v24.22.3",npm="11.19.1",python="Python 3.12.3"),
                    steps=[dict(argv=cmd,exit_code=0,timed_out=False,output_limit_exceeded=False,log_sha256="a"*64)
                           for cmd in COMMANDS])
        self.outer=dict(run=dict(job_id=self.outer_id,status="success",path=SCRIPT,args=json.dumps(self.request["status"]),
          result=json.dumps(dict(version="project-checks/1",project="offmenu",transport=INNER,
            operation_id=op,host_job_id=self.request["host_job_id"],windmill_job_id=self.child_id))))
        self.child=dict(run=dict(job_id=self.child_id,status="success",path=INNER,
          args=json.dumps(dict(action="status",job_id=self.request["host_job_id"])),
          result=json.dumps(dict(status="succeeded",exit_code=0,output_truncated=False,
            job_id=self.request["host_job_id"],unit=unit,output=json.dumps(self.body)))))
    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.work),*args],env={"PATH":"/usr/bin:/bin",
          "HOME":str(self.tmp),"GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
          "GIT_AUTHOR_NAME":"Fixture","GIT_AUTHOR_EMAIL":"fixture@example.invalid",
          "GIT_COMMITTER_NAME":"Fixture","GIT_COMMITTER_EMAIL":"fixture@example.invalid"})
    def command(self,args,**kw):
        if args[0].endswith("/systemctl"):
            unit=args[2]
            return f"Id={unit}\nLoadState=not-found\nActiveState=inactive\nSubState=dead\nMainPID=0\nControlPID=0\nResult=success\n".encode()
        return subprocess.check_output(args,**kw)
    def unit_identity(self,terminal):
        op=self.request["operation_id"]
        return dict(source="original-admission-readback",evidence_sha256="a"*64,
            units=[terminal["host"]["unit"]]+["morgan-check-"+sha(("offmenu-"+op+str(i)).encode())[:24]+".service" for i in range(2)])
    def readback(self):
        terminal=terminal_readback(self.request,self.outer,self.child)
        return terminal,local_source_readback(self.request,terminal,unit_identity=self.unit_identity(terminal),root=self.root,command=self.command)
    def test_receipt_exact(self):
        t,r=self.readback()
        v=validation_receipt(self.request,t,r,policy_sha256="b"*64,capacity_policy_sha256="c"*64,
            implementation_actors=["fixture-author"])
        self.assertEqual(v["head"],self.stage["head"])
        self.assertEqual(v["base"],self.stage["base"])
        self.assertEqual(v["branch"],self.stage["public_branch"])
        self.assertEqual(v["executor_actor"],VALIDATOR)
        self.assertEqual(set(v["outputs"]),set(self.stage["paths"]))
        self.assertTrue(v["child_tree_gone"])
        self.assertEqual(v["windmill_job_id"],self.child_id)
        self.assertEqual(len(v["cleanup_readback"]),3)
        self.assertEqual([c["argv"] for c in v["checks"]],COMMANDS)
        with self.assertRaisesRegex(ValueError,"independent validation"):
            validation_receipt(self.request,t,r,policy_sha256="b"*64,capacity_policy_sha256="c"*64,
                implementation_actors=[VALIDATOR])
    def test_unknown_submit_never_replayed(self):
        calls=[]
        class Transport:
            def get_job(_,job_id,*,path,parent=None):
                if path.endswith("/offmenu_native_validation"):
                    return dict(status="success",args=dict(action="run",original=self.request["identity"],authority=self.request["authority"],
                       operation_id=self.request["operation_id"]),result=dict(version="offmenu-native-validation/1",
                       operation_id=self.request["operation_id"],action="run",project_checks_job_id=self.outer_id))
                if path==SCRIPT:
                    self.assertEqual(parent,self.request["wrapper_job_id"])
                    return dict(status="success",args=self.request["run"])
                raise AssertionError(path)
            def run_script(_,path,args,**kw):
                calls.append((path,args,kw))
                if args["action"]=="run":raise TimeoutError("synthetic lost original submit")
                return "existing-status"
        transport=Transport()
        with self.assertRaises(TimeoutError):launch_or_observe(self.stage,self.receipts,transport)
        self.assertEqual(launch_or_observe(self.stage,self.receipts,transport),"existing-status")
        self.assertEqual([args["action"] for _,args,_ in calls],["run","status"])
        self.assertEqual(calls[0][1]["operation_id"],calls[1][1]["operation_id"])
        self.assertEqual(calls[0][2]["job_id"],self.request["wrapper_job_id"])
        self.assertEqual(calls[1][2],{})
        self.assertEqual({p for p,_,_ in calls},{"u/admin/offmenu_native_validation"})
    def test_unknown_original_read_refuses_another_run(self):
        calls=[]
        class Transport:
            def run_script(_,path,args,**kw):
                calls.append((path,args["action"]))
                raise TimeoutError("synthetic lost original submit")
            def get_job(_,job_id,*,path,parent=None):
                self.assertEqual(job_id,self.request["wrapper_job_id"])
                raise RuntimeError("synthetic 404 or inaccessible original")
        t=Transport()
        with self.assertRaises(TimeoutError):launch_or_observe(self.stage,self.receipts,t)
        for _ in range(2):
            with self.assertRaises(RuntimeError):launch_or_observe(self.stage,self.receipts,t)
        self.assertEqual(calls,[("u/admin/offmenu_native_validation","run")])
    def test_wrapper_success_is_not_host_pass(self):
        for change in ({"status":"running"},{"output_truncated":True},{"exit_code":1},{"job_id":"foreign"}):
            with self.subTest(change=change):
                child=copy.deepcopy(self.child);host=json.loads(child["run"]["result"]);host.update(change)
                child["run"]["result"]=json.dumps(host)
                with self.assertRaises(ValueError):terminal_readback(self.request,self.outer,child)
    def test_scoped_wrapper_exact_descendant(self):
        op=self.request["operation_id"]
        scoped=dict(run=dict(job_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc",status="success",
            path="u/admin/offmenu_native_validation",
            args=dict(action="status",original=self.request["identity"],authority=self.request["authority"],operation_id=op),
            result=dict(version="offmenu-native-validation/1",operation_id=op,
                project_checks_job_id=self.outer_id,action="status")))
        t=terminal_readback_scoped(self.request,scoped,self.outer,self.child)
        self.assertEqual(t["child_id"],self.child_id)
        scoped["run"]["result"]["project_checks_job_id"]="dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        with self.assertRaisesRegex(ValueError,"foreign fixed wrapper"):
            terminal_readback_scoped(self.request,scoped,self.outer,self.child)

    def test_wrong_source_or_step_fail(self):
        for change in ("identity","argv","exit","cleanup"):
            child=copy.deepcopy(self.child);host=json.loads(child["run"]["result"]);body=json.loads(host["output"])
            if change=="identity":body["identity"]["tree"]="0"*40
            if change=="argv":body["steps"][1]["argv"]=["npm","run","build"]
            if change=="exit":body["steps"][1]["exit_code"]=1
            if change=="cleanup":body["steps"][0]["timed_out"]=True
            host["output"]=json.dumps(body);child["run"]["result"]=json.dumps(host)
            with self.assertRaises(ValueError):terminal_readback(self.request,self.outer,child)
    def test_postrun_dirty_or_live_child_refused(self):
        target=self.work/self.stage["paths"][0]
        target.write_text("changed after check\n")
        with self.assertRaisesRegex(ValueError,"post-run original source changed"):self.readback()
        target.write_text("new\n")
        t=terminal_readback(self.request,self.outer,self.child)
        def live(args,**kw):
            raw=self.command(args,**kw)
            return raw.replace(b"MainPID=0",b"MainPID=1") if args[0].endswith("/systemctl") else raw
        with self.assertRaisesRegex(ValueError,"cleanup"):local_source_readback(self.request,t,unit_identity=self.unit_identity(t),root=self.root,command=live)
        with self.assertRaisesRegex(ValueError,"unit identity unverified"):
            local_source_readback(self.request,t,unit_identity={},root=self.root,command=self.command)

if __name__=="__main__":unittest.main()
