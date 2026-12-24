"""Source-only dormant protected OffMenu adapter; no actual service/credential."""
import copy
import hashlib
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import contextmanager,ExitStack
from offmenu_source_authority import OWNER,TEAM,PROJECT,URL

class BindingTest(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(Path(__file__).parent/"finish-document"))
        self.g=self.m["begin_offmenu_original"].__globals__
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.validation=self.root/"validation";self.validation.mkdir(mode=0o700)
        self.receipts=self.root/"receipts";self.receipts.mkdir(mode=0o700)
        self.uid="11111111-1111-4111-8111-111111111111";self.key="UIF-987654"
        self.desc="Update existing ordinary web source only";self.branch="feature/uif-987654-owned"
        self.item=dict(ID=self.uid,Identifier=self.key,Title="fixture",Description=self.desc,State="In Review")
        self.run=dict(runID="run-"+16*"a",Title="fixture",Status="succeeded")
        self.paths=["apps/web/src/example.js"]
        self.auth=dict(owner_id=OWNER,issue_id=self.uid,team_id=TEAM,project_id=PROJECT,repository=URL,
                       public=True,ordinary_source=True,description_sha256=hashlib.sha256(self.desc.encode()).hexdigest(),paths=self.paths)
        self.original=dict(issue_id=self.uid,identifier=self.key,branch_name=self.branch,
              route=dict(key="offmenu",team_id=TEAM,project_id=PROJECT,source_owner_id=OWNER,clone_url=URL,
              base_branch="develop",reviewer_profile="offmenu-reviewer",source_roots=["apps/web/src"],
              owner_validation_root=str(self.validation),staging_url=str(self.root/"outgoing.git")),
              source_authority=self.auth,native_launch=dict(run_id=self.run["runID"]))
        self.stage=dict(issue_id=self.uid,identifier=self.key,route_key="offmenu",repository=URL,
                    branch=self.branch,stage=self.original["route"]["staging_url"],
                    run_id=self.run["runID"],base="a"*40,head="b"*40,tree="c"*40,handoff_sha256="d"*64,paths=self.paths)
        self.enrollment=dict(validation_root=str(self.validation),script_hashes={"a":"b"},policy_sha256="e"*64,
                    capacity_policy_sha256="f"*64,implementation_actors=["native:fixture"],unit_identity={})
        self.issue=dict(id=self.uid,identifier=self.key,title="fixture",description=self.desc,branchName=self.branch,
                  creator=dict(id=OWNER), history=dict(nodes=[],pageInfo=dict(hasNextPage=False)),state=dict(name="In Review"),
                  team=dict(id=TEAM,key="UIF"),project=dict(id=PROJECT),archivedAt=None,trashed=False,assignee=None,delegate=None)
        for k in ("attachments","children","inverseRelations"):self.issue[k]=dict(nodes=[],pageInfo=dict(hasNextPage=False))
        self.enterContext(patch.dict(self.g,linear=lambda *a,**kw:dict(viewer=dict(id=OWNER),issue=self.issue)))
    def test_fresh_authority_exact_no_scope_expansion(self):
        read=self.m["offmenu_fresh_authority"]
        self.assertEqual(read(self.item,self.run,self.original)[0],self.auth)
        for k,v in (("description","different"),("creator",dict(id="foreign")),("project",dict(id="wrong")),
                    ("state",dict(name="Ready")),("history",dict(nodes=[dict(updatedDescription=True,actorId="foreign")],pageInfo=dict(hasNextPage=False)))):
            with self.subTest(k=k):
                old=self.issue[k];self.issue[k]=v
                with self.assertRaises(SystemExit):read(self.item,self.run,self.original)
                self.issue[k]=old
    def test_same_cached_original_only_remote_timestamp_refresh(self):
        same=self.m["offmenu_same_cached_original"]
        before=dict(self.item,UpdatedAt="2026-12-24T06:07:00.000Z",ProjectID=PROJECT,
                    BranchName=self.branch,Comments=[],BlockedBy=[])
        after=dict(before,UpdatedAt="2026-12-24T06:07:20.027Z")
        self.assertTrue(same(before,before))
        self.assertTrue(same(before,after))
        for k,v in (("UpdatedAt","2026-12-24T06:06:59Z"),("UpdatedAt",None),
                    ("UpdatedAt","not-time"),("UpdatedAt","2026-12-24T06:07:20"),
                    ("Description","changed"),("State","Ready"),("ProjectID",""),
                    ("BranchName","other"),("Comments",[{"ID":"new"}]),("BlockedBy",["new"])):
            with self.subTest(k=k,v=v):self.assertFalse(same(before,dict(after,**{k:v})))
        no_time=dict(before);no_time.pop("UpdatedAt")
        self.assertFalse(same(no_time,after))

    def test_dedicated_owner_enrollment_before_any_preparation_and_fixed_transport(self):
        calls=[]
        class Receiver:
            @contextmanager
            def egress(_,authorize=None):
                if authorize:authorize()
                yield
        class Transport:
            def run_script(_,path,args,*,job_id):calls.append(("run",path,job_id))
        self.item["UpdatedAt"]="2026-12-24T06:07:00.000Z"
        options=dict(offmenu_owner_stage=lambda *a:(self.stage,self.original),
            read=lambda *a:dict(Issues={self.uid:dict(self.item,UpdatedAt="2026-12-24T06:07:20.027Z")}),latest=lambda:{self.key:self.run},
            operator=lambda *a:dict(dispatchPaused=False,paused=[],running=[],retrying=[]))
        def begin(stage,original,fresh,root,validator,publisher,**kw):
            self.assertEqual(stage,self.stage);self.assertEqual(original,self.original)
            self.assertEqual(fresh,self.auth);self.assertEqual(root,self.validation)
            self.assertEqual(publisher["REPO"],"maldous/offmenu")
            self.assertEqual(publisher["PUBLIC_SELECTOR"],"offmenu")
            self.assertFalse(publisher["ALLOW_REBASE"])
            validator.run_script("fixed",{},job_id="fixture")
            return {"status":"validation-pending"}
        with patch.dict(self.g,**options),patch.dict(self.g["pub"],RECEIPTS=self.receipts), \
             patch("offmenu_owner.check_scope"),patch("offmenu_owner_flow.begin_ordinary_validation",side_effect=begin) as effect, \
             patch("offmenu_windmill_transport.Transport.from_owner_file",side_effect=FileNotFoundError) as token:
            call=lambda enrollment:self.m["begin_offmenu_original"](self.item,self.run,receiver=Receiver(),enrollment=enrollment)
            with self.assertRaises(SystemExit):call({})
            token.assert_not_called();effect.assert_not_called()
            with self.assertRaises(FileNotFoundError):call(self.enrollment)
            effect.assert_not_called();self.assertFalse((self.receipts/"public").exists())
            token.side_effect=None;token.return_value=Transport()
            self.assertEqual(call(self.enrollment),{"status":"validation-pending"})
            self.assertEqual(calls,[("run","fixed","fixture")]);self.assertEqual(effect.call_count,1)

    @contextmanager
    def continue_fixture(self, *, receipt=True, reviewer=True, fresh=None, local_failure=False):
        """Synthetic immutable local receipts; never run an actual transport."""
        calls=[];key="synthetic-operation";request=dict(operation_key=key,identity={"id":self.uid},authority=self.auth)
        prepared=dict(operation_key=key,original=request["identity"],authority=request["authority"],pr={"pr":1})
        self.original["route"]["root"]=str(self.root/"workspaces")
        self.original["native_stages"]={"review":{"run_id":"review-original"}}
        reviewers=[dict(Identifier=self.key,Kind="reviewer",nativeOriginalRunID="review-original",repositoryRoute={})] if reviewer else []
        enrollment=dict(self.enrollment,runtime={"claimRoot":str(self.root/"claims")})
        if receipt:(self.validation/("offmenu-validation-"+key+".receipt.json")).write_text("{}")
        def retained(path):
            calls.append("local-retained")
            if local_failure:raise ValueError("local synthetic negative")
            if path.name.startswith("offmenu-prepared-"):return prepared
            if path.name.endswith(".receipt.json"):return {"positive":True}
            return request
        def fresh_read(*args,**kw):
            calls.append("fresh")
            return (self.auth if fresh is None else fresh),{"state":"In Review"}
        def review(*args,**kw):calls.append("local-review")
        def material(*args,**kw):calls.append("local-material");return {}
        def settle(*args,**kw):calls.append("controller");return {"status":"merge-verified"}
        def begin(*args,**kw):calls.append("begin");return {"status":"validation-pending"}
        def git(*args,**kw):return b"{}" if "show" in args else ("a"*40).encode()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(self.g,offmenu_owner_stage=lambda *a,**k:(self.stage,self.original),
                offmenu_prehost_continuation=lambda *a:None,offmenu_fresh_authority=fresh_read,
                read=lambda *a:reviewers,native_route_history=lambda *a,**k:None,begin_offmenu_original=begin))
            stack.enter_context(patch.dict(self.g["pub"],run=git))
            stack.enter_context(patch("offmenu_enrollment.load_enrollment",return_value=enrollment))
            stack.enter_context(patch("offmenu_enrollment.actor_for",return_value=["native:fixture"]))
            stack.enter_context(patch("offmenu_enrollment.toolchain_generation",return_value=None))
            stack.enter_context(patch("offmenu_enrollment.read_private",return_value=b"{}"))
            stack.enter_context(patch("offmenu_enrollment.static_owner_material",side_effect=material))
            stack.enter_context(patch("offmenu_owner_flow.project_ordinary_stage",side_effect=lambda *a,**k:dict(self.stage)))
            stack.enter_context(patch("offmenu_owner_flow.verify_toolchain_successor_receipt"))
            stack.enter_context(patch("offmenu_owner_flow.settle_reviewed_original",side_effect=settle))
            stack.enter_context(patch("offmenu_validation.request_for",return_value=request))
            stack.enter_context(patch("offmenu_validation._retained",side_effect=retained))
            stack.enter_context(patch("offmenu_validation.retained_request",return_value=request))
            stack.enter_context(patch("offmenu_review_receipt.review_input",return_value=True))
            stack.enter_context(patch("offmenu_review_receipt.review_receipt",side_effect=review))
            stack.enter_context(patch("offmenu_review_terminal_archive.selected_terminal_review",return_value="review"))
            yield calls,lambda:self.m["continue_offmenu_original"](self.item,self.run,receiver=object())

    def test_continue_local_negative_does_not_consume_linear_or_effect(self):
        with self.continue_fixture(local_failure=True) as (calls,call):
            with self.assertRaisesRegex(ValueError,"local synthetic negative"):call()
            self.assertEqual(calls,["local-retained"])

    def test_continue_prepared_checks_local_before_fresh_and_controller(self):
        with self.continue_fixture() as (calls,call):
            self.assertEqual(call(),{"status":"merge-verified"})
            self.assertLess(calls.index("local-review"),calls.index("local-material"))
            self.assertLess(calls.index("local-material"),calls.index("fresh"))
            self.assertEqual(calls[-2:],["fresh","controller"])
            self.assertEqual(calls.count("fresh"),1)

    def test_continue_changed_fresh_authority_still_refuses_before_effect(self):
        with self.continue_fixture(fresh=dict(self.auth,owner_id="foreign")) as (calls,call):
            with self.assertRaises(SystemExit):call()
            self.assertEqual(calls[-2:],["local-material","fresh"])
            self.assertNotIn("controller",calls)

    def test_continue_existing_pre_review_and_wait_status_keep_fresh_check(self):
        with self.continue_fixture(receipt=False) as (calls,call):
            self.assertEqual(call(),{"status":"validation-pending"})
            self.assertEqual(calls,["fresh","begin"])
        with self.continue_fixture(reviewer=False) as (calls,call):
            self.assertEqual(call(),{"issue":self.key,"status":"awaiting-independent-review"})
            self.assertEqual(calls[-1],"fresh")
            self.assertNotIn("controller",calls)

if __name__=="__main__":unittest.main()
