"""Exact original dynamic public source host scope, only synthetic local effects."""
import concurrent.futures
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import unittest

SOURCE = Path(__file__).resolve().parents[2] / "tools/delivery/local"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
OWNER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
PROJECT = "e780fce4-7412-4060-90bc-68b1fc000502"
REPO = "https://github.com/maldous/anqr-v3.git"


class DynamicNativeOwnerLauncher(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="owner-launch-", dir="/tmp")))
        self.launcher = self.root / "launcher"
        shutil.copytree(SOURCE,self.launcher)
        self.script = self.launcher / "opencode"
        self.asset = self.root / "assets"
        self.asset.mkdir()
        self.registry = self.root / "private-registry"
        self.registry.mkdir(mode=0o700)
        self.workroot = self.root / "work"
        self.workroot.mkdir()
        self.stage = self.root / "stage.git"
        self.route = dict(team=TEAM,project=PROJECT,repository=REPO,base="develop",
                          root=str(self.workroot),staging=str(self.stage),
                          editable_roots=[],issue_scopes={},source_owner_id=OWNER,
                          source_paths=["README.md"],source_roots=["src", "tests"],
                          source_registry_root=str(self.registry), reviewer_profile="",
                          source_explicit_repository=False, ordinary_public=True)
        self.routes = {"ordinary":self.route}
        self.policy = self.launcher / "native-launcher-routes.json"
        self.write_policy()

    def write_policy(self):
        self.policy.write_text(json.dumps({"asset_root":str(self.asset),"routes":self.routes}))
        self.policy.chmod(0o600)

    def fixture(self,uid,identifier,files):
        issue_root=self.workroot / "issues" / hashlib.sha256(uid.encode()).hexdigest()
        work=issue_root / "worktrees" / identifier
        work.mkdir(parents=True)
        home=issue_root / "agent-state/home"
        home.mkdir(parents=True)
        branch="feature/"+identifier.lower()+"-delivery"
        authority=dict(owner_id=OWNER,issue_id=uid,team_id=TEAM,project_id=PROJECT,
                       repository=REPO,public=True,ordinary_source=True,
                       description_sha256=hashlib.sha256(identifier.encode()).hexdigest(),
                       paths=sorted(files))
        binding=dict(key="ordinary",team_id=TEAM,project_id=PROJECT,clone_url=REPO,
                     base_branch="develop",root=str(self.workroot),staging_url=str(self.stage),
                     source_owner_id=OWNER,source_paths=self.route["source_paths"],source_roots=self.route["source_roots"],
                     reviewer_profile=self.route["reviewer_profile"],source_explicit_repository=self.route["source_explicit_repository"])
        record=dict(issue_id=uid,identifier=identifier,branch_name=branch,
                    source_authority=authority,route=binding)
        filename=self.registry / ("route-"+hashlib.sha256(uid.encode()).hexdigest()+".json")
        filename.write_text(json.dumps(record))
        filename.chmod(0o600)
        env=dict(HOME=str(home),PATH="/usr/bin:/bin",ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(authority))
        env.update({"ITERVOX_ROUTE_"+k:v for k,v in dict(KEY="ordinary",ISSUE_ID=uid,TEAM_ID=TEAM,
                    PROJECT_ID=PROJECT,REPOSITORY=REPO,BASE="develop",ROOT=str(self.workroot),
                    STAGING=str(self.stage),ISSUE_ROOT=str(issue_root),RUN_ID="run-abcd",BRANCH=branch).items()})
        return env,work,home,record,filename

    def read_scope(self, env, work, verify=False):
        code = '''import json,runpy,sys
m=runpy.run_path(sys.argv[1])
if sys.argv[2]=="verify": m["verify_owner_original"](m["ROUTE"],m["ROUTE"]["source_authority"])
print(json.dumps({"files":m["editable_files"](),"roots":m["editable_roots"]()}))'''
        return subprocess.run(["/usr/bin/python3","-I","-c",code,str(self.script),
                               "verify" if verify else "outer"],cwd=work,env=env,text=True,
                              capture_output=True,timeout=10)

    def test_exact_original_two_unlisted_issues_and_static_legacy(self):
        a=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",["src/a.ts"])
        b=self.fixture("cccccccc-cccc-4ccc-8ccc-cccccccccccc","UIF-2002",["tests/b.test.ts"])
        for job,files in ((a,["src/a.ts"]),(b,["tests/b.test.ts"])):
            result=self.read_scope(job[0],job[1],verify=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout),{"files":files,"roots":[]})
        static=dict(self.route)
        for key in ("source_owner_id","source_paths","source_roots","source_registry_root","reviewer_profile","source_explicit_repository","ordinary_public"): static.pop(key)
        static["issue_scopes"]={a[3]["issue_id"]:["src/a.ts"]}
        self.routes={"ordinary":static};self.write_policy()
        legacy=dict(a[0]);legacy.pop("ITERVOX_ROUTE_SOURCE_AUTHORITY")
        result=self.read_scope(legacy,a[1])
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),{"files":["src/a.ts"],"roots":[]})
        self.assertNotEqual(self.read_scope(a[0],a[1]).returncode,0,"old original accepts invented authority")

    def test_evidence_owner_exact_read_role_has_no_writable_scope(self):
        env,work,_,record,filename=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",[])
        auth=record["source_authority"];auth.pop("paths");auth.update(ordinary_source=False,evidence_only=True)
        record["native_launch"]={"run_id":"run-abcd","session":"ses_author"}
        filename.write_text(json.dumps(record));env["ITERVOX_ROUTE_SOURCE_AUTHORITY"]=json.dumps(auth)
        result=self.read_scope(env,work,verify=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),{"files":[],"roots":[]})
        script="""import runpy,sys
m=runpy.run_path(sys.argv[1]);original=m['verify_owner_original'](m['ROUTE'],m['ROUTE']['source_authority']);m['verify_model_role'](m['ROUTE'],*sys.argv[2:],original)"""
        for values,good in ((("read","evidence","run-abcd"),True),(("edit","","run-abcd"),False),(("review","evidence","run-abcd"),False),(("read","evidence","run-aaaa"),False)):
            got=subprocess.run(["/usr/bin/python3","-I","-c",script,str(self.script),*values],cwd=work,env=env,text=True,capture_output=True,timeout=10)
            self.assertEqual(got.returncode==0,good,got.stderr)
        reviewer_env=dict(env,ITERVOX_ROUTE_RUN_ID="run-bcde")
        stage="review:existing-reviewer"
        record["route"]["reviewer_profile"]="existing-reviewer"
        record["native_stages"]={stage:{"run_id":"run-bcde","stage":stage,"role_profile":"existing-reviewer","reviewed_evidence_sha":"a"*64,"reviewed_evidence_input_sha":"b"*64}}
        filename.write_text(json.dumps(record))
        def review():return subprocess.run(["/usr/bin/python3","-I","-c",script,str(self.script),"review",stage,"run-bcde"],cwd=work,env=reviewer_env,text=True,capture_output=True,timeout=10)
        got=review();self.assertEqual(got.returncode,0,got.stderr)
        record["native_stages"][stage]["reviewed_evidence_input_sha"]="unbound";filename.write_text(json.dumps(record));self.assertNotEqual(review().returncode,0)
        # A blocked report may elect a new read-only correction; the original reviewer
        # and author identities stay immutable and the subsequent reviewer remains distinct.
        old=record["native_stages"][stage];old["reviewed_evidence_input_sha"]="b"*64;old["session"]="ses_review"
        correction="evidence-correction:run-bcde";claim={"run_id":"run-cdef","stage":correction,"session":"ses_corrected","correction_failure_sha256":"c"*64,"correction_archive_ref":"d"*64,"reviewed_evidence_sha":"a"*64,"reviewed_evidence_input_sha":"b"*64}
        record["native_stages"][correction]=claim
        rereview=stage+":evidence:run-cdef";record["native_stages"][rereview]={"run_id":"run-defa","stage":rereview,"role_profile":"existing-reviewer","reviewed_evidence_sha":"e"*64,"reviewed_evidence_input_sha":"f"*64}
        filename.write_text(json.dumps(record))
        def check(role,stage,run):return subprocess.run(["/usr/bin/python3","-I","-c",script,str(self.script),role,stage,run],cwd=work,env=dict(env,ITERVOX_ROUTE_RUN_ID=run),text=True,capture_output=True,timeout=10)
        self.assertEqual(check("read",correction,"run-cdef").returncode,0)
        self.assertNotEqual(check("edit",correction,"run-cdef").returncode,0)
        self.assertEqual(check("review",rereview,"run-defa").returncode,0)
        claim["reviewed_evidence_sha"]="f"*64;filename.write_text(json.dumps(record));self.assertNotEqual(check("read",correction,"run-cdef").returncode,0)
        claim["reviewed_evidence_sha"]="a"*64;claim["session"]="";filename.write_text(json.dumps(record));self.assertNotEqual(check("review",rereview,"run-defa").returncode,0)
        for changed in ({"ordinary_source":True},{"paths":["src/a.ts"]},{"roots":["src"]},{"evidence_only":False}):
            bad=dict(env,ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(auth|changed))
            self.assertNotEqual(self.read_scope(bad,work,verify=True).returncode,0)

    def test_report_nonstart_wrapper_requires_distinct_private_history_and_no_model(self):
        env,work,_,record,filename=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",[])
        auth=record["source_authority"];auth.pop("paths");auth.update(ordinary_source=False,evidence_only=True)
        record["native_launch"]={"run_id":"run-abcd","session":"ses_author"}
        stage="review:existing-reviewer";failed="run-bcde";fresh="run-cdef"
        record["route"]["reviewer_profile"]="existing-reviewer"
        prior=dict(run_id=failed,stage=stage,role_profile="existing-reviewer",reviewed_evidence_sha="a"*64,reviewed_evidence_input_sha="b"*64)
        record["native_stages"]={stage:prior}
        old=dict(Identifier=record["identifier"],branchName=record["branch_name"],runID=failed,nativeOriginalRunID=failed,
                 nativeClaimStage=stage,Status="failed",Kind="reviewer",TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0,
                 repositoryRoute=json.loads(json.dumps(record)))
        key=hashlib.sha256((auth["issue_id"]+"\0"+failed).encode()).hexdigest()
        f=filename.parent/("evidence-nonstart-"+key+".json");f.write_text(json.dumps(old));f.chmod(0o600)
        alias=stage+":nonstart:"+failed
        selected=dict(prior,stage=alias,run_id=fresh,evidence_nonstart_run_id=failed,
                      evidence_nonstart_history_sha256=hashlib.sha256(f.read_bytes()).hexdigest())
        record["native_stages"][alias]=selected;filename.write_text(json.dumps(record))
        env.update(ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(auth),ITERVOX_ROUTE_RUN_ID=fresh)
        script="""import runpy,sys
m=runpy.run_path(sys.argv[1]);original=m['verify_owner_original'](m['ROUTE'],m['ROUTE']['source_authority']);m['verify_model_role'](m['ROUTE'],*sys.argv[2:],original)"""
        def check(role="review"):
            return subprocess.run(["/usr/bin/python3","-I","-c",script,str(self.script),role,alias,fresh],cwd=work,env=env,text=True,capture_output=True,timeout=10)
        result=check();self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotEqual(check("edit").returncode,0)
        journal=filename.parent/("model-turn-"+hashlib.sha256(auth["issue_id"].encode()).hexdigest()+"-fixture.json")
        journal.write_text(json.dumps(dict(run_id=failed)));journal.chmod(0o600)
        self.assertNotEqual(check().returncode,0);journal.unlink()
        original=f.read_bytes();f.write_bytes(original+b" ");self.assertNotEqual(check().returncode,0);f.write_bytes(original)
        old2=dict(old,runID=fresh,nativeOriginalRunID=fresh,nativeClaimStage=alias,repositoryRoute=json.loads(json.dumps(record)))
        key2=hashlib.sha256((auth["issue_id"]+"\0"+fresh).encode()).hexdigest()
        f2=filename.parent/("evidence-nonstart-"+key2+".json");f2.write_text(json.dumps(old2));f2.chmod(0o600)
        intermediate=fresh;alias2=alias+":nonstart:"+intermediate;fresh="run-defa"
        selected2=dict(selected,stage=alias2,run_id=fresh,evidence_nonstart_run_id=intermediate,
                       evidence_nonstart_history_sha256=hashlib.sha256(f2.read_bytes()).hexdigest())
        record["native_stages"][alias2]=selected2;filename.write_text(json.dumps(record));alias=alias2
        env["ITERVOX_ROUTE_RUN_ID"]=fresh
        result=check();self.assertEqual(result.returncode,0,result.stderr)
        for file in (f,f2):
            original2=file.read_bytes();file.write_bytes(original2+b" ");self.assertNotEqual(check().returncode,0);file.write_bytes(original2)
        journal.write_text(json.dumps(dict(run_id=intermediate)));journal.chmod(0o600)
        self.assertNotEqual(check().returncode,0)

    def test_malformed_evidence_approval_wrapper_requires_original_archive_and_finished_model(self):
        env,work,_,record,filename=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",[])
        auth=record["source_authority"];auth.pop("paths");auth.update(ordinary_source=False,evidence_only=True)
        record["route"]["reviewer_profile"]="existing-reviewer";author="run-abcd";prior="run-bcde";fresh="run-cdef"
        record["native_launch"]={"run_id":author,"session":"ses_author"}
        key=hashlib.sha256(auth["issue_id"].encode()).hexdigest();root=filename.parent
        sha=lambda b:hashlib.sha256(b).hexdigest()
        def store(name,data):
            f=root/name;f.write_bytes(json.dumps(data).encode());f.chmod(0o600);return f
        report=store("evidence-"+key+".json",dict(issue_id=auth["issue_id"],run_id=author,base="a"*40,tree="b"*40,contents="report",handoff_sha256=sha(b"report")))
        stage="review:existing-reviewer"
        marker=dict(stage=stage,run_id=prior,role_profile="existing-reviewer",session="ses_prior",
                    reviewed_evidence_sha=sha(b"report"),reviewed_evidence_input_sha=sha(report.read_bytes()))
        record["native_stages"]={stage:marker}
        old=dict(Identifier=record["identifier"],branchName=record["branch_name"],runID=prior,nativeOriginalRunID=prior,
                 nativeClaimStage=stage,Status="succeeded",Kind="reviewer",TurnCount=1,agentSessionID="ses_prior",
                 nativeExitSessionID="ses_prior",reviewVerdict="approve",repositoryRoute=json.loads(json.dumps(record)))
        name="evidence-malformed-"+key+"-"+prior+".json"
        oldfile=store(name+".history",old)
        model=store("model-turn-"+key+"-fixture.json",dict(run_id=prior,issue_id=auth["issue_id"],phase="finished",exit=0,
                 role="review",role_original_run=prior,role_profile="existing-reviewer",stage=stage,turn=1,session="",stream_sha256="f"*64))
        verdict=json.dumps(dict(verdict="approve",reasons=[]))
        archive=store(name,dict(issue_id=auth["issue_id"],identifier=record["identifier"],author_run=author,review_run=prior,
                 review_stage=stage,review_session="ses_prior",base="a"*40,tree="b"*40,report_sha256=sha(b"report"),
                 input_sha256=sha(report.read_bytes()),verdict_sha256=sha(verdict.encode()),verdict_json=verdict,qualified=False,
                 history_sha256=sha(oldfile.read_bytes()),model_sha256=sha(model.read_bytes())))
        alias=stage+":evidence-malformed:"+prior
        selected=dict(marker,stage=alias,run_id=fresh,evidence_malformed_run_id=prior,evidence_malformed_archive_sha256=sha(archive.read_bytes()))
        selected.pop("session");record["native_stages"][alias]=selected;filename.write_text(json.dumps(record))
        env.update(ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(auth),ITERVOX_ROUTE_RUN_ID=fresh)
        script="""import runpy,sys
m=runpy.run_path(sys.argv[1]);original=m['verify_owner_original'](m['ROUTE'],m['ROUTE']['source_authority']);m['verify_model_role'](m['ROUTE'],*sys.argv[2:],original)"""
        def check(role="review"):
            return subprocess.run(["/usr/bin/python3","-I","-c",script,str(self.script),role,alias,fresh],cwd=work,env=env,text=True,capture_output=True,timeout=10)
        result=check();self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotEqual(check("edit").returncode,0)
        for file in (archive,oldfile,model,report):
            b=file.read_bytes();file.write_bytes(b+b" ");self.assertNotEqual(check().returncode,0);file.write_bytes(b)

    def test_anqr_report_route_zero_scope_and_distinct_review_role(self):
        env,work,_,record,filename=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",[])
        self.route.update(source_paths=[],source_roots=[],source_evidence_only=True)
        self.route.pop("ordinary_public")
        self.route.update(reviewer_profile="anqr-reviewer",source_explicit_repository=True)
        self.routes={"anqr-report":self.route};self.write_policy()
        auth=record["source_authority"];auth.pop("paths");auth.update(ordinary_source=False,evidence_only=True)
        record["route"].update(key="anqr-report",source_paths=[],source_roots=[],source_evidence_only=True,source_explicit_repository=True,reviewer_profile="anqr-reviewer")
        record["native_launch"]={"run_id":"run-abcd","session":"ses_author"}
        filename.write_text(json.dumps(record))
        env.update(ITERVOX_ROUTE_KEY="anqr-report",ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(auth))
        out=self.read_scope(env,work,verify=True)
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertEqual(json.loads(out.stdout),{"files":[],"roots":[]})
        for changed in ({"reviewer_profile":"cix-reviewer"},{"source_evidence_only":False},{"source_paths":["src/a.ts"]}):
            old=record["route"];record["route"]=old|changed;filename.write_text(json.dumps(record))
            self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0)
            record["route"]=old
        filename.write_text(json.dumps(record))
        self.route["source_roots"]=["src"];self.write_policy()
        self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0)

    def test_deferred_owner_scope_enrolls_only_the_explicit_issue(self):
        patch = SOURCE / "deferred-owner-launcher.patch"
        # The retained patch qualifies one historical launcher generation.
        original = subprocess.check_output(
            ["/usr/bin/git", "--no-replace-objects", "show",
             "0e2f842a21e95774117c3f1cafeb2590d14b3af8:tools/delivery/local/opencode"],
            cwd=SOURCE,
        )
        self.assertEqual(hashlib.sha256(original).hexdigest(),
                         "2db3db2282e8305b236be911f2e229dc511d69eec1bfda10e18d4273d7e22fc5")
        self.script.write_bytes(original)
        subprocess.run(["/usr/bin/git", "apply", "--no-index", "--unidiff-zero", "-p4", str(patch)],
                       cwd=self.launcher, check=True)
        selected = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        other = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        adapter = dict(schema="receipt/deferred-v2", actor="fixture.owner",
                       contract_sha256="a" * 64, verifier_sha256="b" * 64)
        self.route.update(source_paths=["docs/example.md"], source_roots=[], reviewer_profile="reviewer",
                          source_explicit_repository=True, deferred_receipt_adapter=adapter, issue_ids=[selected])
        self.write_policy()
        env, work, _, record, filename = self.fixture(selected, "NOVA-101", ["docs/example.md"])
        validation_root = self.root / "validation"
        validation_root.mkdir(mode=0o700)
        record["route"].update(exact_source_paths=True, public_source=True, issue_ids=[selected],
                               deferred_receipt_adapter=adapter, owner_validation_root=str(validation_root))
        filename.write_text(json.dumps(record))
        result = self.read_scope(env, work, verify=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"files":["docs/example.md"],"roots":[]})

        alien_env, alien_work, *_ = self.fixture(other, "NOVA-102", ["docs/example.md"])
        self.assertNotEqual(self.read_scope(alien_env, alien_work).returncode, 0)
        for bad_scope in ([other], [], [selected, other]):
            invalid = dict(record, route=dict(record["route"], issue_ids=bad_scope))
            filename.write_text(json.dumps(invalid))
            self.assertNotEqual(self.read_scope(env, work, verify=True).returncode, 0)
        filename.write_text(json.dumps(record))
        self.route.pop("issue_ids")
        self.write_policy()
        self.assertNotEqual(self.read_scope(env, work, verify=True).returncode, 0)

    def test_root_owner_authority_only_existing_tracked_files(self):
        env,work,home,record,filename=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",[])
        record["source_authority"].pop("paths")
        record["source_authority"]["roots"]=["src"]
        filename.write_text(json.dumps(record))
        env["ITERVOX_ROUTE_SOURCE_AUTHORITY"]=json.dumps(record["source_authority"])
        for f in ("src/a.ts","src/AGENTS.md","src/.hidden","other.txt"):
            target=work/f; target.parent.mkdir(exist_ok=True); target.write_text("source")
        for args in (["init","-q"],["add","."]):
            subprocess.run(["/usr/bin/git",*args],cwd=work,env={"HOME":str(home),"PATH":"/usr/bin:/bin","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"},check=True)
        (work/"src/untracked.ts").write_text("not tracked")
        code = """import json,runpy,sys
from pathlib import Path
m=runpy.run_path(sys.argv[1]); m["verify_owner_original"](m["ROUTE"],m["ROUTE"]["source_authority"])
print(json.dumps(m["expanded_owner_files"](Path.cwd())))"""
        result=subprocess.run(["/usr/bin/python3","-I","-c",code,str(self.script)],cwd=work,env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),["src/a.ts"])

    def test_wrong_missing_stale_ambiguous_and_unsafe_authority(self):
        env,work,_,record,filename=self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",["src/a.ts"])
        original=json.loads(env["ITERVOX_ROUTE_SOURCE_AUTHORITY"])
        variants=(
            {"owner_id":"other"},{"issue_id":"cccccccc-cccc-4ccc-8ccc-cccccccccccc"},
            {"team_id":"wrong"},{"project_id":"wrong"},{"repository":"https://github.com/cix-project/cix-operations.git"},
            {"ordinary_source":False},{"public":1},{"paths":["outside.txt"]},{"paths":["src/../outside.txt"]},
            {"paths":["src/.hidden"]},{"paths":["src/credentials.json"]},{"roots":["outside"]},
            {"paths":["src/a.ts","src/a.ts"]},{"paths":[]},{"description_sha256":"invalid"},
        )
        no=dict(env);no.pop("ITERVOX_ROUTE_SOURCE_AUTHORITY")
        self.assertNotEqual(self.read_scope(no,work).returncode,0)
        for variant in variants:
            with self.subTest(variant=variant):
                bad=dict(env,ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(original|variant))
                self.assertNotEqual(self.read_scope(bad,work).returncode,0)
        stale=dict(env,ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(original|{"description_sha256":"0"*64}))
        self.assertEqual(self.read_scope(stale,work).returncode,0,"outer parse isn't authority")
        self.assertNotEqual(self.read_scope(stale,work,verify=True).returncode,0)
        filename.chmod(0o644)
        self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0)
        filename.chmod(0o600)
        record["branch_name"]="feature/old"
        filename.write_text(json.dumps(record))
        self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0)
        # A matching private CIX tuple is still not a generic public grant.
        self.route.update(project="9015ca89-b012-4b29-98f9-dbc17c9b8eb6",
                          repository="https://github.com/cix-project/cix-operations.git",
                          source_explicit_repository=True, ordinary_public=False)
        self.write_policy()
        env.update(ITERVOX_ROUTE_PROJECT_ID=self.route["project"],ITERVOX_ROUTE_REPOSITORY=self.route["repository"],
                   ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(original|{"project_id":self.route["project"],"repository":self.route["repository"]}))
        self.assertNotEqual(self.read_scope(env,work).returncode,0)
        # CIX's shared project requires persisted explicit repository
        # resolution from the native owner source adapter, not merely a
        # matching public repository string in a caller envelope.
        self.route["repository"]="https://github.com/cix-project/cix.git"
        self.route["source_explicit_repository"]=True
        self.route["ordinary_public"]=True
        self.write_policy()
        public=original|{"project_id":self.route["project"],"repository":self.route["repository"]}
        env.update(ITERVOX_ROUTE_REPOSITORY=self.route["repository"],
                   ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(public))
        record["source_authority"]=public
        record["branch_name"]=env["ITERVOX_ROUTE_BRANCH"]
        record["route"].update(project_id=self.route["project"],clone_url=self.route["repository"],public_source=True)
        filename.write_text(json.dumps(record))
        self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0)
        record["route"]["source_explicit_repository"]=True
        filename.write_text(json.dumps(record))
        verified=self.read_scope(env,work,verify=True)
        self.assertEqual(verified.returncode,0,verified.stderr)

    def test_circularquay_dormant_ordinary_source_admission(self):
        # Synthetic CircularQuay route/owner/issue/source paths on the exact
        # public repository/project mapping; no real owner, source or network.
        global PROJECT, REPO, OWNER
        defaults=(PROJECT, REPO, OWNER)
        try:
            PROJECT="98c8070a-2fb0-438c-9358-634064bf3cca"
            REPO="https://github.com/maldous/CircularQuay.git"
            OWNER="99999999-9999-4999-8999-999999999999"
            CQ_UID="88888888-8888-4888-8888-888888888888"
            self.route.update(project=PROJECT, repository=REPO, source_owner_id=OWNER,
                              source_paths=["src/circular-quay-a.ts"], source_roots=["src"])
            self.routes={"ordinary":self.route}
            self.write_policy()
            env,work,home,record,filename=self.fixture(CQ_UID,"UIF-1600",["src/circular-quay-a.ts"])
            result=self.read_scope(env,work,verify=True)
            self.assertEqual(result.returncode,0,result.stderr)
            out=json.loads(result.stdout)
            self.assertEqual(out,{"files":["src/circular-quay-a.ts"],"roots":[]})
            for name in ("src/other.ts","src/AGENTS.md","src/.hidden","src/credentials.json"):
                self.assertNotIn(name,out["files"])
            original=json.loads(env["ITERVOX_ROUTE_SOURCE_AUTHORITY"])
            for variant in ({"project_id":"wrong"},{"repository":"https://github.com/maldous/uif.git"},
                            {"owner_id":"wrong"},{"issue_id":"cccccccc-cccc-4ccc-8ccc-cccccccccccc"}):
                bad=dict(env,ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(original|variant))
                self.assertNotEqual(self.read_scope(bad,work,verify=True).returncode,0,variant)
            cross=dict(env,ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(
                original|{"project_id":defaults[0],"repository":defaults[1]}))
            self.assertNotEqual(self.read_scope(cross,work,verify=True).returncode,0)
            for field,value in (("PROJECT_ID","wrong"),("REPOSITORY","https://github.com/maldous/uif.git")):
                bad=dict(env,**{"ITERVOX_ROUTE_"+field:value})
                self.assertNotEqual(self.read_scope(bad,work,verify=True).returncode,0,field)
            stale=dict(env,ITERVOX_ROUTE_BRANCH="feature/other-delivery")
            self.assertNotEqual(self.read_scope(stale,work,verify=True).returncode,0)
            self.route["source_registry_root"]=str(self.root/"missing-registry")
            self.write_policy()
            self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0)
            self.route["source_registry_root"]=str(self.registry)
            self.write_policy()
        finally:
            PROJECT, REPO, OWNER = defaults

    def git(self,cwd,*args,home=None):
        return subprocess.check_output(["/usr/bin/git",*args],cwd=cwd,
                 env={"PATH":"/usr/bin:/bin","HOME":str(home or self.root)},text=True).strip()

    def make_native(self,job,allowed,extra=()):
        env,work,home,record,_=job
        src=self.root / ("source-"+record["identifier"])
        self.git(self.root,"init","-qb","develop",str(src))
        for name in (allowed,"other.txt",*extra):
            path=src/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text("before\n")
        self.git(src,"config","user.name","Fixture")
        self.git(src,"config","user.email","fixture@example.invalid")
        self.git(src,"add",".");self.git(src,"commit","-qm","owned synthetic source")
        base=self.git(src,"rev-parse","HEAD")
        bare=work.parent.parent/".bare"
        self.git(self.root,"clone","-q","--bare",str(src),str(bare))
        self.git(bare,"remote","set-url","origin",REPO)
        self.git(bare,"update-ref","refs/remotes/origin/develop",base)
        work.rmdir()
        self.git(bare,"worktree","add","-qb",record["branch_name"],str(work),"develop")
        return base

    def test_actual_trusted_host_mounts_only_two_independent_originals(self):
        if not shutil.which("bwrap") or not shutil.which("socat"): self.skipTest("requires local namespace tools")
        probe=subprocess.run(["bwrap","--unshare-all","--ro-bind","/usr","/usr","--symlink","usr/bin","/bin",
                              "--symlink","usr/lib","/lib","--symlink","usr/lib64","/lib64","/bin/true"],capture_output=True)
        if probe.returncode: self.skipTest("executor lacks user namespace")
        self.route["source_paths"] += ["docs/new.md", "docs/unused.md"]
        self.write_policy()
        sock=self.asset/"shared/pool.sock";sock.parent.mkdir(mode=0o700)
        (self.asset/"empty").mkdir()
        try:
            with socket.socket(socket.AF_UNIX) as test: test.bind(str(self.asset/"probe.sock"))
        except PermissionError: self.skipTest("executor lacks synthetic Unix socket")
        model=self.asset/"opencode"
        model.write_text('''#!/bin/sh
set -eu
[ -z "${ITERVOX_ROUTE_SOURCE_AUTHORITY:-}" ]
[ -z "${ITERVOX_ROUTE_KEY:-}" ]
[ ! -e /work/.git ] || [ ! -s /work/.git ]
[ ! -e /work/private-registry ]
target=$(cat)
if [ "$target" = "fail-partial" ]; then
    printf 'partial\\n' > /work/docs/new.md
    exit 42
fi
if [ "$target" = "read-only" ] || [ "$target" = "review-only" ]; then
    if (printf 'bad\\n' >/work/src/a.ts) 2>/dev/null; then exit 8; fi
    if [ "$target" = "review-only" ]; then
        printf '{"verdict":"approved"}\\n' > /work/.itervox/review/UIF-2001/fixture/verdict.json
        if (printf 'bad\\n' >/work/.itervox/other) 2>/dev/null; then exit 10; fi
    fi
else
    printf 'after\\n' > "/work/$target"
fi
if [ "$target" = "docs/new.md" ]; then
    [ -n "${UIF_CREATE_SCOPE_EXACT_PENDING:-}" ]
    if (printf 'bad\\n' >/work/docs/existing.md) 2>/dev/null; then exit 13; fi
    if (printf 'bad\\n' >/work/docs/other.md) 2>/dev/null; then exit 14; fi
fi
if (printf 'bad\\n' >/work/other.txt) 2>/dev/null; then exit 9; fi
if [ -e /work/src/AGENTS.md ]; then
    if (printf 'bad\\n' >/work/src/AGENTS.md) 2>/dev/null; then exit 11; fi
    if (printf 'bad\\n' >/work/src/.hidden) 2>/dev/null; then exit 12; fi
fi
/usr/bin/curl -fsS http://127.0.0.1:11434/health/liveliness >/dev/null
printf '%s\\n' '{"type":"step_start","sessionID":"ses_fixture"}' '{"type":"step_finish","sessionID":"ses_fixture","part":{"reason":"stop"}}'
''')
        model.chmod(0o700)
        (self.asset/"SHA256SUMS.opencode").write_text(hashlib.sha256(model.read_bytes()).hexdigest()+"  opencode\n")
        jobs=[(self.fixture("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","UIF-2001",["src/a.ts"]),"src/a.ts"),
              (self.fixture("cccccccc-cccc-4ccc-8ccc-cccccccccccc","UIF-2002",["tests/b.test.ts"]),"tests/b.test.ts")]
        for job,allowed in jobs:
            self.make_native(job,allowed)
            inputs=[model,self.asset/"SHA256SUMS.opencode",self.asset/"shared",self.asset/"empty",
                    self.launcher/"entry",self.launcher/"create-only",self.launcher/"local-provider.json",self.policy]
            job[0].update(ITERVOX_NATIVE_MODEL_HOST="1",ITERVOX_NATIVE_TRUSTED_INPUTS=json.dumps([str(p) for p in inputs]))
        seen=[]
        class HTTP(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path);self.send_response(200);self.end_headers()
            def log_message(self,*args):pass
        class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):pass
        with Server(str(sock),HTTP) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                def run(item):
                    job,allowed=item
                    env,work,*_=job
                    result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],
                                      cwd=work,env=env,input=allowed, text=True,capture_output=True,timeout=30)
                    self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                    self.assertEqual((work/allowed).read_text(),"after\n")
                    self.assertEqual((work/"other.txt").read_text(),"before\n")
                    return result
                with concurrent.futures.ThreadPoolExecutor(2) as pool: list(pool.map(run,jobs))
                env,work,*_=jobs[0][0]
                # The read role uses all read-only source mounts, including
                # the exact owned file from the previous edit.
                read=dict(env,ITERVOX_MODEL_ROLE="read",ITERVOX_MODEL_STAGE="read:fixture",
                          ITERVOX_MODEL_ORIGINAL_RUN_ID="run-abcd")
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],
                                     cwd=work,env=read,input="read-only",text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                self.assertEqual((work/"src/a.ts").read_text(),"after\n")
                verdict=work/".itervox/review/UIF-2001/fixture/verdict.json"
                verdict.parent.mkdir(parents=True);verdict.write_text("{}");verdict.chmod(0o600)
                review=dict(env,ITERVOX_MODEL_ROLE="review",ITERVOX_MODEL_STAGE="review:fixture",
                            ITERVOX_MODEL_ORIGINAL_RUN_ID="run-abcd",
                            ITERVOX_NATIVE_REVIEW_VERDICT=".itervox/review/UIF-2001/fixture/verdict.json")
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],
                                     cwd=work,env=review,input="review-only",text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                self.assertEqual(json.loads(verdict.read_text()),{"verdict":"approved"})
                self.assertEqual((work/"src/a.ts").read_text(),"after\n")
                # A fresh typed root owner original (no path-list gate)
                # can create a new text file in an existing source directory.
                rootjob=self.fixture("dddddddd-dddd-4ddd-8ddd-dddddddddddd","UIF-2003",[])
                renv,rwork,_,rrecord,rfile=rootjob
                rrecord["source_authority"].pop("paths")
                rrecord["source_authority"]["roots"]=["src"]
                rfile.write_text(json.dumps(rrecord))
                renv["ITERVOX_ROUTE_SOURCE_AUTHORITY"]=json.dumps(rrecord["source_authority"])
                base=self.make_native(rootjob,"src/a.ts",extra=("src/AGENTS.md","src/.hidden"))
                renv.update(ITERVOX_NATIVE_MODEL_HOST="1",ITERVOX_NATIVE_TRUSTED_INPUTS=json.dumps([str(p) for p in inputs]))
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],cwd=rwork,env=renv,input="src/new.ts",text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                self.assertEqual((rwork/"src/new.ts").read_text(),"after\n")
                self.assertEqual((rwork/"src/AGENTS.md").read_text(),"before\n")
                self.assertEqual((rwork/"src/.hidden").read_text(),"before\n")
                # Independent commit-bound check accepts only the new regular
                # text file, rejects attempted hidden, deletion and binary.
                code = """import runpy,sys
m=runpy.run_path(sys.argv[1]); m["check_candidate"](sys.argv[2],sys.argv[3])"""
                def candidate():
                    self.git(rwork,"add","-A")
                    tree=self.git(rwork,"write-tree")
                    return subprocess.run(["/usr/bin/python3","-I","-c",code,str(self.script),base,tree],cwd=rwork,env=renv,text=True,capture_output=True,timeout=10)
                self.assertEqual(candidate().returncode,0)
                for bad in ("src/.unsafe","src/new.pem","src/AGENTS.md"):
                    target=rwork/bad; existed=target.exists(); old=target.read_bytes() if existed else None
                    target.write_text("refused")
                    self.assertNotEqual(candidate().returncode,0,bad)
                    if existed:target.write_bytes(old)
                    else:target.unlink()
                (rwork/"src/a.ts").unlink()
                self.assertNotEqual(candidate().returncode,0,"existing file deleted")
                (rwork/"src/a.ts").write_text("before\n")
                (rwork/"src/new.ts").write_bytes(b"binary\0bytes")
                self.assertNotEqual(candidate().returncode,0,"binary added")
                # A path-bound owner original creates only the exactly named
                # file. Its directory, tracked neighbor and unspecified file
                # remain readonly; unedited host reservation is not retained.
                exactjob=self.fixture("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee","UIF-2004",["docs/new.md","docs/unused.md"])
                eenv,ework,_,_,_=exactjob
                ebase=self.make_native(exactjob,"docs/existing.md")
                eenv.update(ITERVOX_NATIVE_MODEL_HOST="1",ITERVOX_NATIVE_TRUSTED_INPUTS=json.dumps([str(p) for p in inputs]))
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],cwd=ework,env=eenv,input="docs/new.md",text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                self.assertEqual((ework/"docs/new.md").read_text(),"after\n")
                self.assertEqual((ework/"docs/existing.md").read_text(),"before\n")
                self.assertFalse((ework/"docs/unused.md").exists())
                self.assertFalse((ework/"docs/other.md").exists())
                def exact_candidate():
                    self.git(ework,"add","-A")
                    tree=self.git(ework,"write-tree")
                    return subprocess.run(["/usr/bin/python3","-I","-c",code,str(self.script),ebase,tree],cwd=ework,env=eenv,text=True,capture_output=True,timeout=10)
                self.assertEqual(exact_candidate().returncode,0)
                (ework/"docs/unused.md").write_text("UIF exact new source placeholder (replace with requested content)\n")
                self.assertNotEqual(exact_candidate().returncode,0)
                (ework/"docs/unused.md").unlink()
                (ework/"docs/other.md").write_text("unowned")
                self.assertNotEqual(exact_candidate().returncode,0)
                # A failed model leaves actual partial work for the existing
                # native unknown-original reconciliation, not empty slots.
                partialjob=self.fixture("12121212-1212-4212-8212-121212121212","UIF-2006",["docs/new.md","docs/unused.md"])
                penv,pwork,*_=partialjob
                self.make_native(partialjob,"docs/existing.md")
                penv.update(ITERVOX_NATIVE_MODEL_HOST="1",ITERVOX_NATIVE_TRUSTED_INPUTS=json.dumps([str(p) for p in inputs]))
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],cwd=pwork,env=penv,input="fail-partial",text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,42,result.stderr+result.stdout)
                self.assertEqual((pwork/"docs/new.md").read_text(),"partial\n")
                self.assertFalse((pwork/"docs/unused.md").exists())
                # A missing tracked named file is not eligible for creation.
                badjob=self.fixture("ffffffff-ffff-4fff-8fff-ffffffffffff","UIF-2005",["docs/new.md"])
                benv,bwork,*_=badjob
                self.make_native(badjob,"docs/new.md",extra=("docs/existing.md",))
                (bwork/"docs/new.md").unlink()
                benv.update(ITERVOX_NATIVE_MODEL_HOST="1",ITERVOX_NATIVE_TRUSTED_INPUTS=json.dumps([str(p) for p in inputs]))
                before=len(seen)
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],cwd=bwork,env=benv,input="docs/new.md",text=True,capture_output=True,timeout=30)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(len(seen),before)
                self.assertFalse((bwork/"docs/new.md").exists())
                before=len(seen)
                stale=dict(env,ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(
                           json.loads(env["ITERVOX_ROUTE_SOURCE_AUTHORITY"])|{"description_sha256":"0"*64}))
                result=subprocess.run([str(self.script),"--daemon-model-turn","run","--format","json"],
                                     cwd=work,env=stale,input="src/a.ts",text=True,capture_output=True,timeout=30)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(len(seen),before,"stale original reached model socket")
            finally: server.shutdown()
        self.assertGreaterEqual(len(seen),3)

    def test_unfamiliar_report_project(self):
        global PROJECT, REPO, OWNER, TEAM
        defaults=(PROJECT,REPO,OWNER,TEAM)
        try:
            PROJECT="22222222-2222-4222-8222-222222222222"
            REPO="https://github.com/example/observatory.git"
            OWNER="33333333-3333-4333-8333-333333333333"
            TEAM="11111111-1111-4111-8111-111111111111"
            NOVA_UID="44444444-4444-4444-8444-444444444444"
            self.route.update(project=PROJECT,repository=REPO,source_owner_id=OWNER,team=TEAM,
                              source_paths=[],source_roots=[],source_evidence_only=True)
            self.route.pop("ordinary_public")
            self.route.update(reviewer_profile="nova-reviewer",source_explicit_repository=True)
            self.routes={"nova-report":self.route};self.write_policy()
            env,work,home,record,filename=self.fixture(NOVA_UID,"NOVA-42",[])
            auth=record["source_authority"];auth.pop("paths");auth.update(ordinary_source=False,evidence_only=True)
            record["route"].update(key="nova-report",team_id=TEAM,project_id=PROJECT,clone_url=REPO,
                                   source_owner_id=OWNER,source_paths=[],source_roots=[],source_evidence_only=True,
                                   source_explicit_repository=True,reviewer_profile="nova-reviewer")
            record["native_launch"]={"run_id":"run-abcd","session":"ses_author"}
            filename.write_text(json.dumps(record));filename.chmod(0o600)
            env.update(ITERVOX_ROUTE_KEY="nova-report",ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(auth),
                       ITERVOX_ROUTE_REPOSITORY=REPO,ITERVOX_ROUTE_PROJECT_ID=PROJECT,
                       ITERVOX_ROUTE_TEAM_ID=TEAM,ITERVOX_ROUTE_OWNER_ID=OWNER)
            out=self.read_scope(env,work,verify=True)
            self.assertEqual(out.returncode,0,out.stderr)
            self.assertEqual(json.loads(out.stdout),{"files":[],"roots":[]})
            for changed in ({"reviewer_profile":"other-reviewer"},{"source_paths":["src/a.ts"]}):
                old=record["route"];record["route"]=old|changed;filename.write_text(json.dumps(record))
                self.assertNotEqual(self.read_scope(env,work,verify=True).returncode,0,changed)
                record["route"]=old
            filename.write_text(json.dumps(record))
        finally:
            PROJECT,REPO,OWNER,TEAM=defaults
