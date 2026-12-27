"""Actual disposable original stages and owner publication beyond static pilots."""
from contextlib import redirect_stdout
from copy import deepcopy
import base64
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_anqr_owner as fixture

HERE=Path(__file__).resolve().parent
OWNER="ba297b04-d7be-4b25-b9ae-27cecdf3d411"
TEAM="53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT="e780fce4-7412-4060-90bc-68b1fc000502"
REPO="maldous/anqr-v3"
DESC="Delivery mode: implementation\nRequested tracked files:\n- "
SOURCE="src/capabilities/analysis/fresh-synthetic.ts"
ISSUE="UIF-1801"
UID="00000000-0000-4000-8000-000000001801"
BRANCH="feature/uif-1801-delivery"

def record(svc,state,uid,key,source,*,repo=REPO,project=PROJECT,route_key="anqr-general",roots=("src","tests"),authority_root=None):
    route_root=svc/"home/.local/share/uif/local-inference/project-routes"/route_key
    auth=dict(owner_id=OWNER,issue_id=uid,team_id=TEAM,project_id=project,
              repository="https://github.com/"+repo+".git",public=True,ordinary_source=True,
              description_sha256=hashlib.sha256((DESC+source).encode()).hexdigest(),paths=[source])
    if authority_root:
        auth.pop("paths");auth["roots"]=[authority_root]
    route=dict(key=route_key,team_id=TEAM,project_id=project,clone_url=auth["repository"],
               base_branch="develop",root=str(route_root/"workspaces"),staging_url=str(route_root/"outgoing.git"),
               source_owner_id=OWNER,source_roots=list(roots),source_paths=[])
    if route_key=="cix-public-general":route.update(reviewer_profile="cix-reviewer",source_explicit_repository=True)
    r=dict(issue_id=uid,identifier=key,branch_name="feature/"+key.lower()+"-delivery",
           source_authority=auth,route=route)
    path=state/"repository-routes"/("route-"+hashlib.sha256(uid.encode()).hexdigest()+".json")
    path.write_text(json.dumps(r));path.chmod(0o600)
    return path,r

class AuthorityRefill(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(HERE/"finish-document"))
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.svc=self.root/"service";self.state=self.svc/"state"
        (self.state/"repository-routes").mkdir(parents=True,mode=0o700)
        self.g=self.m["register_public_original"].__globals__
        self.enterContext(patch.dict(self.g,svc=self.svc,state=self.state,pub={"RECEIPTS":self.root/"receipts"}))
        (self.root/"receipts").mkdir(mode=0o700)
    def test_refill_two_unlisted_authorities_same_owner_namespace(self):
        for num,source in ((1801,SOURCE),(1802,"tests/conformance/another.ts")):
            key="UIF-"+str(num);uid="00000000-0000-4000-8000-"+str(num).zfill(12)
            p,r=record(self.svc,self.state,uid,key,source)
            item=dict(ID=uid,Identifier=key,Description=DESC+source,ProjectID="",ProjectSlug="d89f5658aa84")
            selected=self.m["public_selector"](item)
            self.assertEqual(selected,"original-"+uid)
            self.assertEqual(self.m["_PUBLIC_SOURCE_PATHS"][selected],frozenset([source]))
            self.assertEqual(self.m["public_transport"](selected,create_receipts=True)["RECEIPTS"],self.root/"receipts/public/anqr")
            self.assertIsNone(self.m["public_selector"](dict(item,Description="changed")))
        self.assertEqual(len(self.m["_GENERIC_ORIGINALS"]),2)

    def test_bound_qualification_uses_common_adapter_signature(self):
        path,_=record(self.svc,self.state,UID,ISSUE,SOURCE)
        selected=self.m["register_public_original"](path)
        transport=self.m["public_transport"](selected,create_receipts=True)
        # Reach the real validator and require its scope check on an empty diff.
        git=Mock(return_value=b"")
        with self.assertRaisesRegex(SystemExit,"source scope changed"):
            transport["verify_tree"](git,"a"*40,"b"*40)
        self.assertEqual(git.call_count,2)

    def test_reject_untyped_profile_and_incompatible_rebase_grants(self):
        for invalid in ({"allow_rebase":1},{"owner_managed_checks":"true"},
                        {"prepared_linear_history":True,"allow_rebase":True}):
            cfg=self.m["owner_route_config"]()
            cfg["profiles"]["anqr"].update(invalid)
            with patch.dict(self.g,read_enrollment=lambda _:cfg):
                with self.assertRaises(SystemExit):
                    self.m["owner_route_config"]()

    def test_included_successors_keep_dedicated_immutable_roots(self):
        cases=(("anqr-included", REPO, PROJECT, "src/included/fresh.ts", ("src",)),
               ("cloud-included", "maldous/aldous-info-platform", "b434235f-cc3f-4077-b031-1ff52d7b63cf",
                "dist/included.html", ("dist",)))
        for number,(route,repo,project,source,roots) in enumerate(cases, start=1811):
            uid="00000000-0000-4000-8000-"+str(number).zfill(12);key="UIF-"+str(number)
            path,original=record(self.svc,self.state,uid,key,source,repo=repo,project=project,route_key=route,roots=roots)
            selected=self.m["register_public_original"](path)
            self.assertEqual(selected,"original-"+uid)
            bound=self.m["_GENERIC_ORIGINALS"][selected]["route"]
            self.assertEqual(bound["root"],str(self.svc/"home/.local/share/uif/local-inference/project-routes"/route/"workspaces"))
            self.assertEqual(bound["staging_url"],str(self.svc/"home/.local/share/uif/local-inference/project-routes"/route/"outgoing.git"))
            self.assertNotEqual(bound["root"],str(self.svc/"home/.local/share/uif/local-inference/project-routes"/("anqr-general" if route.startswith("anqr") else "cloud-general")/"workspaces"))
            altered=deepcopy(original);altered["route"]["root"]=str(self.svc/"home/.local/share/uif/local-inference/project-routes"/("anqr-general" if route.startswith("anqr") else "cloud-general")/"workspaces")
            path.write_text(json.dumps(altered))
            with self.assertRaises(SystemExit):self.m["register_public_original"](path)
    def test_other_approved_public_owners_retain_incumbent_transport(self):
        for key,uid,source,repo,project,route,roots,namespace,allow in (
            ("UIF-1803","00000000-0000-4000-8000-000000001803","rust/cix-native/src/lib.rs","cix-project/cix",
             "9015ca89-b012-4b29-98f9-dbc17c9b8eb6","cix-public-general",("rust",),"cix-public",False),
            ("UIF-1804","00000000-0000-4000-8000-000000001804","dist/index.html","maldous/aldous-info-platform",
             "b434235f-cc3f-4077-b031-1ff52d7b63cf","cloud-general",("dist",),"cloud",True)):
            p,r=record(self.svc,self.state,uid,key,source,repo=repo,project=project,route_key=route,roots=roots)
            selected=self.m["register_public_original"](p)
            transport=self.m["public_transport"](selected,create_receipts=True)
            self.assertEqual(transport["REPO"],repo);self.assertEqual(transport["ALLOW_REBASE"],allow)
            self.assertEqual(transport["RECEIPTS"],self.root/"receipts"/"public"/namespace)
            if namespace=="cix-public":
                r["route"].pop("source_explicit_repository");p.write_text(json.dumps(r))
                with self.assertRaises(SystemExit):self.m["register_public_original"](p)
    def test_wrong_owner_repo_path_or_cix_explicit_record_refuses(self):
        p,r=record(self.svc,self.state,UID,ISSUE,SOURCE)
        for change in ({"owner_id":"wrong"},{"repository":"https://github.com/cix-project/cix-operations.git"},{"paths":["tools/deploy.sh"]}):
            bad=deepcopy(r);bad["source_authority"].update(change);p.write_text(json.dumps(bad))
            with self.assertRaises(SystemExit):self.m["register_public_original"](p)
        p.write_text(json.dumps(r));self.m["register_public_original"](p)
        bad=deepcopy(r);bad["source_authority"]["paths"]=["src/other.ts"];p.write_text(json.dumps(bad))
        with self.assertRaisesRegex(SystemExit,"authority changed"):self.m["register_public_original"](p)

class GenericForge(fixture.ScopedForge):
    locals().update({name:None for name in vars(fixture.ScopedForge) if name.startswith("test_")})
    issue,uid,source=ISSUE,UID,SOURCE
    authority_root=None
    creation_generation=None
    exact_addition=False
    extra_file=None
    extra_kind="regular"
    def setUp(self):
        self.enterContext(patch.dict(fixture.__dict__,ISSUE=self.issue,UID=self.uid,SOURCE=self.source,BRANCH="feature/"+self.issue.lower()+"-delivery"))
        super().setUp()
        if self.extra_file:
            target=self.repo/self.extra_file;target.parent.mkdir(parents=True,exist_ok=True)
            if self.extra_kind=="symlink":target.symlink_to("/etc/passwd")
            elif self.extra_kind=="binary":target.write_bytes(b"\0private binary")
            elif self.extra_kind=="rename":self.work("mv",self.source,self.extra_file)
            elif self.extra_kind=="sentinel":target.write_text("UIF exact new source placeholder (replace with requested content)\n")
            else:target.write_text("export const added=1;\n")
            if self.extra_kind!="rename":self.work("add",self.extra_file)
            self.work("commit","--amend","--no-edit")
            self.head=self.work("rev-parse","HEAD");self.tree=self.work("rev-parse","HEAD^{tree}")
            self.git("--git-dir="+str(self.stage),"fetch",str(self.repo),"+"+fixture.BRANCH+":refs/heads/"+fixture.BRANCH)
            self.public="feature/"+self.issue.lower()+"-"+self.head[:12]
    def api(self,endpoint,*args,**kw):
        if self.extra_file and endpoint.endswith("/files?per_page=100"):
            return [{"filename":self.source,"status":"modified"},{"filename":self.extra_file,"status":"added"}]
        result=super().api(endpoint,*args,**kw)
        if self.extra_file and endpoint=="repos/"+REPO+"/pulls" and "POST" in args:
            self.pr["changed_files"]=2;result["changed_files"]=2
        return result
    def make_transport(self,pub):
        self.svc=self.temp/"service";self.state=self.svc/"state"
        (self.state/"repository-routes").mkdir(parents=True,mode=0o700)
        self.enterContext(patch.dict(pub.__globals__,svc=self.svc,state=self.state,pub={**pub.__globals__["pub"],"run":runpy.run_path(str(HERE/"publish-document"))["run"]}))
        self.path,self.original=record(self.svc,self.state,self.uid,self.issue,self.source,authority_root=self.authority_root)
        if self.creation_generation:
            if self.exact_addition:
                self.original["source_authority"]["paths"]=sorted([self.source,self.extra_file])
            self.original["native_launch"]=dict(run_id="run-abc",profile="fixture",backend="opencode",pool="fixture",host="",command_sha256="e"*64,session="ses-abc")
            self.path.write_text(json.dumps(self.original))
            j=self.state/"repository-routes"/("model-turn-"+hashlib.sha256(self.uid.encode()).hexdigest()+"-source.json")
            j.write_text(json.dumps(dict(issue_id=self.uid,run_id="run-abc",role_original_run="run-abc",role="edit",role_profile="fixture",stage="",phase="finished",exit=0,stream_sha256="f"*64,launcher_sha256=self.creation_generation)))
            j.chmod(0o600)
        self.selected=self.module["register_public_original"](self.path)
        return self.module["public_transport"](self.selected,create_receipts=True)
    def test_real_disposable_stage_and_normal_owner_forge_settlement(self):
        import shutil
        route=self.original["route"];newstage=Path(route["staging_url"])
        newstage.parent.mkdir(parents=True)
        shutil.copytree(self.stage,newstage);newstage.chmod(0o700)
        intent=dict(issue_id=self.uid,identifier=self.issue,route_key=route["key"],repository=route["clone_url"],
                    stage=str(newstage),branch=fixture.BRANCH,run_id="run-abc",head=self.head,base=self.base,tree=self.tree,
                    handoff_sha256=hashlib.sha256(b"synthetic exact handoff").hexdigest())
        uid_hash=hashlib.sha256(self.uid.encode()).hexdigest()
        def write(name,val):
            p=self.state/"repository-routes"/name;p.write_text(json.dumps(val));p.chmod(0o600)
        write("stage-"+uid_hash+".json",intent)
        write("handoff-"+hashlib.sha256((self.uid+"\0run-abc").encode()).hexdigest()+".json",
              dict(issue_id=self.uid,run_id="run-abc",sha256=intent["handoff_sha256"],contents=base64.b64encode(b"synthetic exact handoff").decode()))
        item=dict(ID=self.uid,Identifier=self.issue,Description=DESC+self.source,ProjectID=PROJECT,ProjectSlug="d89f5658aa84",
                  TeamID=TEAM,TeamKey="UIF",RouteIdentityKnown=True,State="In Review",Title="Exact")
        run=dict(Identifier=self.issue,Title=item["Title"],runID="run-abc",Status="succeeded",Kind="",
                 branchName=fixture.BRANCH,repositoryRoute=self.original,publicationPending=intent)
        if self.creation_generation:
            run.update(nativeOriginalRunID="run-abc",nativeProviderProfile="fixture",profileName="fixture",Backend="opencode",pool="fixture",WorkerHost="",agentSessionID="ses-abc")
        sha=hashlib.sha256
        configured_identity = "2f20479aa6d20b65ed469227272ec520580a7f7e637f664fe48b369b67a4496c"
        config = self.module["owner_route_config"]()
        config["profiles"]["anqr"]["source_commit_identity_sha256"] = configured_identity
        def signer(data=b""):
            if data==b"Test <test@example.invalid>\nTest <test@example.invalid>\n":
                return Mock(hexdigest=lambda: configured_identity)
            return sha(data)
        # Only the installed signer fingerprint and local forge/Linear APIs
        # are fixtures. Actual immutable route, Git stage and handoff checked.
        verify=self.module["verify_public_stage"]
        with patch.dict(verify.__globals__, read_enrollment=lambda _: config), patch.object(hashlib,"sha256",signer):
            stage=verify(self.selected,item,run)
            self.assertEqual(stage["paths"],sorted([self.source]+([self.extra_file] if self.extra_file else [])))
            self.assertEqual(stage["source_authority"],self.original["source_authority"])
            self.assertEqual(stage["head"],self.head)
            with self.assertRaises(SystemExit):verify(self.selected,dict(item,Description="wrong"),run)
            state="In Review";links=set();effects=[]
            def linear(query,**variables):
                nonlocal state
                if "mutation" in query:
                    links.add(variables["url"]);effects.append("attach");return {"attachmentLinkGitHubPR":{"success":True}}
                return dict(viewer=dict(id=OWNER),issue=dict(id=self.uid,identifier=self.issue,creator=dict(id=OWNER),
                    title=item["Title"],description=item["Description"],branchName=fixture.BRANCH,state=dict(name=state),
                    team=dict(id=TEAM,key="UIF"),project=dict(id=PROJECT,slugId="d89f5658aa84"),archivedAt=None,trashed=False,
                    history=dict(nodes=[],pageInfo=dict(hasNextPage=False)),assignee=dict(id=OWNER),delegate=None,
                    attachments=dict(nodes=[dict(url=u) for u in links],pageInfo=dict(hasNextPage=False)),
                    children=dict(nodes=[],pageInfo=dict(hasNextPage=False)),inverseRelations=dict(nodes=[],pageInfo=dict(hasNextPage=False))))
            def operator(endpoint,**kw):
                nonlocal state
                if endpoint=="state":return dict(paused=[],running=[],retrying=[])
                effects.append("done");state="Done"
            finish=self.module["finish"]
            with patch.dict(finish.__globals__,read=lambda _ :{"Issues":{self.uid:item}},latest=lambda:{self.issue:run},
                            pending=lambda _:False,linear=linear,operator=operator),redirect_stdout(io.StringIO()):
                result=finish(fixture.BRANCH,self.base,self.head,None,self.tree,event=(self.issue,run["runID"],self.uid,item["Description"]),
                              effect_receiver=self.receiver,scoped_owner=self.transport,scoped_stage=stage)
        self.assertEqual(result["state"],"Done");self.assertEqual(self.effects,["push","create","merge"]);self.assertEqual(effects,["attach","done"])
        self.assertTrue((self.temp/"receipts/public/anqr/17.json").exists())

class SecondGenericForge(GenericForge):
    issue,uid,source="UIF-1802","00000000-0000-4000-8000-000000001802","tests/conformance/second-synthetic.ts"

class RootGenericForge(GenericForge):
    issue,uid,source="UIF-1981","00000000-0000-4000-8000-000000001981","src/capabilities/analysis/owner-root.ts"
    authority_root="src"

class RootGenericForgeSecond(GenericForge):
    issue,uid,source="UIF-1982","00000000-0000-4000-8000-000000001982","tests/conformance/owner-root.ts"
    authority_root="tests"

class RootNewSourceForge(GenericForge):
    issue,uid,source="UIF-1983","00000000-0000-4000-8000-000000001983","src/capabilities/analysis/root-existing.ts"
    authority_root="src"
    creation_generation="fbc38366b87dc86f42ae111b586c9748c1d04dc51afe4371f6b3ee354892ea87"
    extra_file="src/capabilities/analysis/new-root-test.ts"

class UnsafeRootNewSourceForge(RootNewSourceForge):
    issue,uid,source="UIF-1984","00000000-0000-4000-8000-000000001984","src/capabilities/analysis/root-existing.ts"
    extra_file="src/.hidden/new-test.ts"
    expected_error="public source file scope mismatch"
    def test_real_disposable_stage_and_normal_owner_forge_settlement(self):
        with self.assertRaisesRegex(SystemExit,self.expected_error):
            super().test_real_disposable_stage_and_normal_owner_forge_settlement()
        self.assertEqual(self.effects,[])

class UnsafeRootSymlink(UnsafeRootNewSourceForge):
    issue,uid="UIF-1985","00000000-0000-4000-8000-000000001985"
    extra_file="src/capabilities/analysis/new-test.ts"
    extra_kind="symlink"
    expected_error="unexpected public source file mode"

class UnsafeRootBinary(UnsafeRootNewSourceForge):
    issue,uid="UIF-1986","00000000-0000-4000-8000-000000001986"
    extra_file="src/capabilities/analysis/new-test.ts"
    extra_kind="binary"
    expected_error="non-text public source candidate"

class UnsafeRootRename(UnsafeRootNewSourceForge):
    issue,uid="UIF-1987","00000000-0000-4000-8000-000000001987"
    extra_file="src/capabilities/analysis/renamed.ts"
    extra_kind="rename"
    expected_error="unexpected public source file mode"

class UnsafeRootCredential(UnsafeRootNewSourceForge):
    issue,uid="UIF-1988","00000000-0000-4000-8000-000000001988"
    extra_file="src/credentials.json"

class ExactNewSourceForge(RootNewSourceForge):
    issue,uid="UIF-1989","00000000-0000-4000-8000-000000001989"
    authority_root=None
    exact_addition=True
    creation_generation="68906d34474432bdb30e7cacfe04b69d46792a1035499088c0b9b1b5373ed479"

class OldLauncherNewFileRefused(UnsafeRootNewSourceForge):
    issue,uid="UIF-1990","00000000-0000-4000-8000-000000001990"
    extra_file="src/capabilities/analysis/new-root-test.ts"
    creation_generation="fab60a7b149076447b316890ba39ee133a2e48ba46f5d0f85b0f4a051288e225"
    expected_error="unexpected public source file mode"

class ExactOldRootLauncherRefused(OldLauncherNewFileRefused):
    issue,uid="UIF-1991","00000000-0000-4000-8000-000000001991"
    authority_root=None
    exact_addition=True
    creation_generation="fbc38366b87dc86f42ae111b586c9748c1d04dc51afe4371f6b3ee354892ea87"

class ExactSourcePlaceholderRefused(UnsafeRootNewSourceForge):
    issue,uid="UIF-1992","00000000-0000-4000-8000-000000001992"
    authority_root=None
    exact_addition=True
    extra_file="src/capabilities/analysis/new-root-test.ts"
    extra_kind="sentinel"
    creation_generation="68906d34474432bdb30e7cacfe04b69d46792a1035499088c0b9b1b5373ed479"
    expected_error="unreplaced exact source placeholder"

class EvidenceLauncherExactNewSourceForge(ExactNewSourceForge):
    issue,uid="UIF-1993","00000000-0000-4000-8000-000000001993"
    creation_generation="e46d2a485c20e851825810cd62ce833d5d6dbbe73835f2d482c20db5bdcb48f5"

class EvidenceLauncherPlaceholderRefused(ExactSourcePlaceholderRefused):
    issue,uid="UIF-1994","00000000-0000-4000-8000-000000001994"
    creation_generation="e46d2a485c20e851825810cd62ce833d5d6dbbe73835f2d482c20db5bdcb48f5"

class NativeHandoffLauncherExactNewSourceForge(ExactNewSourceForge):
    issue,uid="UIF-1995","00000000-0000-4000-8000-000000001995"
    creation_generation="a03f5cb4a0a1f481cbddfb575a9d87ab9c03a850b6cd3dd85737847e26734e27"

class NativeHandoffLauncherPlaceholderRefused(ExactSourcePlaceholderRefused):
    issue,uid="UIF-1996","00000000-0000-4000-8000-000000001996"
    creation_generation="a03f5cb4a0a1f481cbddfb575a9d87ab9c03a850b6cd3dd85737847e26734e27"

class RootAuthorityRefill(AuthorityRefill):
    test_refill_two_unlisted_authorities_same_owner_namespace=None
    test_other_approved_public_owners_retain_incumbent_transport=None
    test_wrong_owner_repo_path_or_cix_explicit_record_refuses=None
    def test_only_bound_root_existing_source_paths(self):
        p,r=record(self.svc,self.state,UID,ISSUE,SOURCE,authority_root="src")
        selected=self.m["register_public_original"](p)
        scope=self.m["source_path_authorized"]
        self.assertTrue(scope(selected,SOURCE))
        self.assertTrue(scope(selected,"src/capabilities/another.ts"))
        for foreign in ("tests/example.ts","src2/example.ts","src/../tests/example.ts","src/AGENTS.md","src/id_ed25519","src/secret.pem"):
            self.assertFalse(scope(selected,foreign))
        self.assertTrue(self.m["native_default_human_path"]("src/jest.config.js"))
        self.assertFalse(self.m["native_default_human_path"]("src/capabilities/analysis/ordinary.ts"))
        for altered in ({"roots":["tools"]},{"roots":["src/../tests"]},{"roots":["src"],"paths":[SOURCE]}):
            bad=deepcopy(r);bad["source_authority"].update(altered);p.write_text(json.dumps(bad))
            with self.assertRaises(SystemExit):self.m["register_public_original"](p)


class PublicRecoveryCursor(unittest.TestCase):
    def test_exact_existing_namespaces_and_durable_nonstarving_cursor(self):
        from custody_receiver import Authority, EnrolledInvocationReceiver
        m=runpy.run_path(str(HERE/"finish-document"))
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);receipt=base/"receipts";receipt.mkdir(mode=0o700)
            public=receipt/"public";public.mkdir(mode=0o700)
            for owner in ("anqr","cix-public","cloud"):(public/owner).mkdir(mode=0o700)
            authority=Authority(receipt,clock=lambda:0,boot_id="synthetic")
            receiver=EnrolledInvocationReceiver(authority,"recovery",ttl_seconds=5)
            # Recovery consumes only freshly admitted originals; retired pilot
            # names must not recreate a runtime catalog.
            fresh={"original-00000000-0000-4000-8000-000000001801":"anqr",
                   "original-00000000-0000-4000-8000-000000001802":"cloud"}
            calls=[]
            def recover(k,r):
                namespace=fresh[k]
                assert (public/namespace).is_dir()
                calls.append(k)
                return dict(held=0)
            with patch.dict(m["cli"].__globals__,pub={"RECEIPTS":receipt},
                           _PUBLIC_TRANSPORTS=fresh,
                           hydrate_public_originals=lambda:None,
                           recover_originals=lambda *a,**kw:{},recover_public_sidecars=recover):
                with redirect_stdout(io.StringIO()):
                    m["cli"](["--recover-originals"],enroll_recovery=lambda _:receiver,reenter_reserved=lambda _: {})
            self.assertEqual(set(calls),set(fresh))
            self.assertEqual(len(calls),2)
            keys=tuple(calls)
            pages=[receiver.next_recovery_batch(keys,lane="public-recovery-originals",size=2) for _ in range(4)]
            self.assertEqual(set(sum((list(x) for x in pages),[])),set(keys))
            for key in keys:
                self.assertEqual(receiver.next_recovery_batch(("merge-1.json","merge-2.json"),lane=key+"-reserved-wakes",size=1),("merge-1.json",))
                self.assertEqual(receiver.next_recovery_batch(("merge-1.json","merge-2.json"),lane=key+"-reserved-wakes",size=1),("merge-2.json",))
            for invalid in ("foreign-merge-sidecars","original-malformed-reserved-wakes"):
                with self.assertRaises(ValueError):receiver.next_recovery_batch(("merge-1.json",),lane=invalid,size=1)

    def test_generic_selector_never_consumes_foreign_or_malformed_profile_sidecars(self):
        """A shared owner profile is not shared recovery custody."""
        m=runpy.run_path(str(HERE/"finish-document"))
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);receipts=root/"receipts";receipts.mkdir(mode=0o700)
            selected="original-00000000-0000-4000-8000-000000001901"
            own="NOVA-1901";foreign="NOVA-1902"
            for number,issue in (("17",own),("18",foreign)):
                (receipts/("merge-"+number+".json")).write_text(json.dumps({"phase":"sending","issue":issue}))
            (receipts/"merge-19.json").write_text("{")
            (receipts/"merge-20.json").write_text("[]")
            (receipts/"merge-21.json").write_text('"not an original"')
            seen=[]
            class Receiver:
                def next_recovery_batch(self,snapshot,*,lane,size):
                    seen.append((tuple(snapshot),lane,size));return tuple(snapshot)
                def readback(self):raise AssertionError("foreign recovery must not read back")
            scoped={"RECEIPTS":receipts,
                    "pending_merge_snapshot":lambda:("merge-17.json","merge-18.json","merge-19.json","merge-20.json","merge-21.json"),
                    "recover_original_merges":lambda **kw:dict(snapshot=tuple(kw["snapshot"])),
                    "record":lambda *_:None}
            with patch.dict(m["recover_public_sidecars"].__globals__,
                            _REGISTERED_SOURCES={selected:(own,"00000000-0000-4000-8000-000000001901","project","example/unfamiliar-product",9001)},
                            _PUBLIC_TRANSPORTS={selected:"synthetic"},
                            _GENERIC_ORIGINALS={selected:{"issue_id":"00000000-0000-4000-8000-000000001901"}},
                            public_transport=lambda _:scoped,
                            anqr_transport=lambda **_:self.fail("generic selector used incumbent transport"),
                            read=lambda _:{"Issues":{}},
                            original_reentry_module=lambda:runpy.run_path(str(HERE/"original_reentry.py"))):
                result=m["recover_public_sidecars"](selected,Receiver(),wake=lambda _:self.fail("no sidecar may wake"))
            self.assertEqual(seen,[(('merge-17.json',),selected+"-merge-sidecars",1),
                                   ((),selected+"-reserved-wakes",1)])
            self.assertEqual(result["merge_sidecars"]["snapshot"],("merge-17.json",))
            self.assertEqual(result["merge_deferred"],0)

class CIXCurrentExactSourceCreation(AuthorityRefill):
    test_refill_two_unlisted_authorities_same_owner_namespace=None
    test_other_approved_public_owners_retain_incumbent_transport=None
    test_wrong_owner_repo_path_or_cix_explicit_record_refuses=None
    GEN="364978f9c8247e6851abfc42d636080b0031e1fa953f7b78cff0eb03e607d803"
    CIX_PROJECT="9015ca89-b012-4b29-98f9-dbc17c9b8eb6"
    CIX_REPO="cix-project/cix"
    NEW="rust/cix-native/tests/creation_parity_synthetic.rs"

    def bound_creation(self,num,*,root_scope=False,foreign=False,role="edit",bad_config=False,tampered=False):
        uid="00000000-0000-4000-8000-"+str(num).zfill(12);key="UIF-"+str(num)
        route_key="anqr-general" if foreign else "cix-public-general"
        repo=REPO if foreign else self.CIX_REPO;project=PROJECT if foreign else self.CIX_PROJECT
        source=SOURCE if foreign else self.NEW;roots=("src","tests") if foreign else ("rust","tests")
        path,r=record(self.svc,self.state,uid,key,source,repo=repo,project=project,route_key=route_key,
                      roots=roots,authority_root="rust" if root_scope else None)
        r["native_launch"]=dict(run_id="run-abc",profile="fixture",backend="opencode",pool="fixture",host="",command_sha256="e"*64,session="ses-abc")
        art=self.root/("launcher-"+str(num));art.mkdir(mode=0o700);launcher=art/"opencode"
        original=subprocess.check_output(["/usr/bin/git","--no-replace-objects","-C",str(HERE.parents[2]),"show","f4070b88b06852d83f0b6e27f423d62029600842:tools/delivery/local/opencode"],timeout=5)
        self.assertEqual(hashlib.sha256(original).hexdigest(),self.GEN)
        launcher.write_bytes(original+(b"\n" if tampered else b""));launcher.chmod(0o600)
        r["route"]["trusted_launcher"]=str(launcher);path.write_text(json.dumps(r));route=r["route"]
        expected=dict(team=TEAM,project=project,repository=route["clone_url"],base="develop",root=route["root"],
                      staging=route["staging_url"],source_owner_id=OWNER,source_registry_root=str(self.state/"repository-routes"),
                      source_paths=[],source_roots=list(roots),editable_roots=[],issue_scopes={})
        files={"local-provider.json":b"{}","native-launcher-routes.json":json.dumps(dict(asset_root=str(art),routes={route_key:expected})).encode(),
               "entry":b"synthetic entry","create-only/server.js":b"synthetic create-only server"}
        digest=hashlib.sha256()
        for name in ("local-provider.json","native-launcher-routes.json","entry","create-only/server.js"):
            p=art/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(files[name]);p.chmod(0o600)
            digest.update(name.encode()+b"\0");digest.update(hashlib.sha256(files[name]).hexdigest().encode())
        journal=self.state/"repository-routes"/("model-turn-"+hashlib.sha256(uid.encode()).hexdigest()+"-source.json")
        journal.write_text(json.dumps(dict(issue_id=uid,run_id="run-abc",role_original_run="run-abc",role=role,
                  role_profile="fixture",stage="",phase="finished",exit=0,stream_sha256="f"*64,
                  launcher_sha256=self.GEN,config_sha256="0"*64 if bad_config else digest.hexdigest())))
        journal.chmod(0o600);selected=self.m["register_public_original"](path)
        return selected,dict(runID="run-abc",profileName="fixture",nativeClaimStage="")

    def test_current_exact_cix_typed_creation_and_incumbent_text_qualification(self):
        selected,run=self.bound_creation(3101)
        self.assertTrue(self.m["source_creation_scope"](selected,run))
        # Actual disposable CIX source Git qualification, no network, provider,
        # Makefile probe, protected effect or production repository touched.
        import os
        repo=self.root/"synthetic-cix";repo.mkdir();env=dict(PATH="/usr/bin:/bin",HOME=str(self.root),LANG="C.UTF-8",
            GIT_CONFIG_GLOBAL="/dev/null",GIT_CONFIG_NOSYSTEM="1",GIT_AUTHOR_NAME="fixture",GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_NAME="fixture",GIT_COMMITTER_EMAIL="fixture@example.invalid",GIT_ALLOW_PROTOCOL="file")
        def git(*args):return subprocess.check_output(["/usr/bin/git","-C",str(repo),*args],env=env,stderr=subprocess.DEVNULL)
        git("init","-b","develop");old=repo/"rust/cix-native/tests/context.rs";old.parent.mkdir(parents=True);old.write_text("// synthetic baseline\n")
        git("add",".");git("commit","-m","base");base=git("rev-parse","HEAD").decode().strip()
        (repo/self.NEW).write_text("// exact synthetic addition\n");git("add",self.NEW);git("commit","-m","scoped addition");head=git("rev-parse","HEAD").decode().strip()
        owner=runpy.run_path(str(HERE/"cix_owner.py"));allowed=self.m["source_creation_scope"](selected,run)
        self.assertEqual(owner["qualification"](git,base,head,paths_scope=[self.NEW],allow_added=allowed),git("rev-parse",head+"^{tree}").decode().strip())
        with self.assertRaises(SystemExit):owner["qualification"](git,base,head,paths_scope=[self.NEW],allow_added=False)
        with self.assertRaises(SystemExit):owner["qualification"](git,base,head,paths_scope=["rust/other.rs"],allow_added=allowed)

    def test_current_generation_does_not_expand_root_or_other_repo(self):
        for num,kw in ((3102,{"root_scope":True}),(3103,{"foreign":True})):
            selected,run=self.bound_creation(num,**kw)
            self.assertFalse(self.m["source_creation_scope"](selected,run))

    def test_current_generation_refuses_report_or_changed_artifact(self):
        for num,kw in ((3104,{"role":"read"}),(3105,{"bad_config":True}),(3106,{"tampered":True})):
            selected,run=self.bound_creation(num,**kw)
            with self.assertRaises(SystemExit):self.m["source_creation_scope"](selected,run)
