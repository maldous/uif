"""Disposable generic automatic owner continuation. No real credential, model or service."""
import copy,json,runpy,unittest
from pathlib import Path
from unittest.mock import patch
from offmenu_enrollment import unit_proof,actor_for,private_json
from offmenu_validation import sha,COMMANDS
from test_offmenu_validation import Fixture
from test_offmenu_finish_binding import BindingTest

def save(path,value):
    raw=json.dumps(value,sort_keys=True).encode()
    path.write_bytes(raw);path.chmod(0o600)
    return dict(path=str(path),sha256=sha(raw))

class AutomaticTest(BindingTest):
    def test_ordinary_automatic_existing_receiver_only(self):
        self.item.update(ProjectID="ce60c1ab-a732-4a71-8471-14c9dc393886",
                         TeamID="53f584e7-70a1-4b1e-b982-b815210e47d4",RouteIdentityKnown=True)
        self.run["repositoryRoute"]=self.original
        receiver=object();calls=[]
        with patch.dict(self.g,latest=lambda:{self.key:self.run},read=lambda *a:dict(Issues={self.uid:self.item}),
                    pending=lambda *a:False,continue_offmenu_original=lambda i,r,*,receiver:calls.append((i,r,receiver)) or {},
                    public_selector=lambda *a:self.fail("generic merger must not select OffMenu")):
            self.m["automatic"](self.key,effect_receiver=receiver)
            self.assertEqual(calls,[(self.item,self.run,receiver)])
            self.item["ProjectID"]="foreign"
            with self.assertRaises(SystemExit):self.m["automatic"](self.key,effect_receiver=receiver)
            self.assertEqual(len(calls),1)
    def test_actual_owner_actor_and_native_marker(self):
        launch=dict(stage="review:offmenu-reviewer",role_profile="offmenu-reviewer",run_id="run-"+"a"*16,
                    profile="fixture-reviewer",backend="opencode",pool="shared",host="local",
                    command_sha256="a"*64,session="ses_fixture",reviewed_validation_sha="b"*64,
                    reviewed_validation_input_sha="c"*64,requested_model="uif-tools")
        self.assertEqual(self.m["native_launch_shape"](launch,launch["stage"]),launch)
        bad=dict(launch,reviewed_validation_sha="synthetic")
        with self.assertRaises(SystemExit):self.m["native_launch_shape"](bad,bad["stage"])
        author=dict(self.original,native_launch=dict(run_id=self.run["runID"],profile="fixture-author",session="ses_author"))
        run=dict(self.run,repositoryRoute=author,nativeProviderProfile="fixture-author",agentSessionID="ses_author")
        self.assertEqual(actor_for(self.stage,author,run),["native:"+self.run["runID"]+":ses_author"])
        with self.assertRaises(ValueError):actor_for(self.stage,author,dict(run,agentSessionID="forged"))
    def test_distinct_prehost_continuation_uses_actual_actor_and_unchanged_projection(self):
        from offmenu_owner_flow import project_ordinary_stage
        original=copy.deepcopy(self.original);old=original["native_launch"]["run_id"];new="run-"+"d"*16
        original["native_launch"].update(profile="fixture-author",session="ses_fresh")
        stage=dict(self.stage,run_id=new)
        author=dict(self.run,runID=new,repositoryRoute=original,nativeProviderProfile="fixture-author",
                    agentSessionID="ses_fresh",nativeVerifiedUnsent=True,nativeOriginalRunID=old)
        with self.assertRaises(ValueError):project_ordinary_stage(stage,original,self.auth)
        projected=project_ordinary_stage(stage,original,self.auth,continuation_run_id=new)
        self.assertEqual(projected["owner_source_projection"]["run_id"],new)
        self.assertNotIn("continuation_run_id",projected["owner_source_projection"])
        self.assertEqual(actor_for(stage,original,author,continuation_run_id=new),["native:"+new+":ses_fresh"])
        for changed in (dict(nativeVerifiedUnsent=False),dict(nativeOriginalRunID=new),dict(nativeResumed=True),dict(agentSessionID="forged")):
            with self.assertRaises(ValueError):actor_for(stage,original,dict(author,**changed),continuation_run_id=new)
        with self.assertRaises(ValueError):project_ordinary_stage(stage,original,self.auth,continuation_run_id=old)
    def test_dormant_original_continuation_uses_owner_bound_actor_only(self):
        original=copy.deepcopy(self.original);original["native_launch"].update(profile="fixture-author",session="ses_author")
        run=dict(self.run,repositoryRoute=original,nativeProviderProfile="fixture-author",agentSessionID="ses_author")
        enrolled=dict(self.enrollment);enrolled.pop("implementation_actors");enrolled.pop("unit_identity")
        from offmenu_toolchain_continuation import OLD_HASHES
        enrolled["script_hashes"]=dict(OLD_HASHES)
        calls=[]
        def begin(i,r,*,receiver,enrollment):
            self.assertEqual(enrollment["implementation_actors"],["native:"+self.run["runID"]+":ses_author"])
            self.assertTrue(callable(enrollment["unit_identity"]))
            calls.append(receiver);return {"status":"validation-pending"}
        receiver=object()
        with patch.dict(self.g,offmenu_owner_stage=lambda *a,**kw:(self.stage,original),
                        offmenu_fresh_authority=lambda *a,**kw:(self.auth,{}),
                        begin_offmenu_original=begin),patch("offmenu_enrollment.load_enrollment",return_value=enrolled):
            self.assertEqual(self.m["continue_offmenu_original"](self.item,run,receiver=receiver)["status"],"validation-pending")
            self.assertEqual(calls,[receiver])
            with self.assertRaises(SystemExit):self.m["continue_offmenu_original"](self.item,run,receiver=None)

    def test_terminal_receipt_reenters_exact_post_review_without_pr_or_validator(self):
        from offmenu_owner_flow import project_ordinary_stage
        from offmenu_review_receipt import review_input
        from offmenu_validation import request_for,VALIDATOR,fingerprint
        from test_offmenu_review_receipt import ReviewTest
        from test_offmenu_fixture_scope import SCOPE
        pinned=copy.deepcopy(self.original)
        pinned["route"]["root"]=str(self.root/"workspaces")
        pinned["native_launch"].update(profile="fixture-author",session="ses_author",backend="opencode",
              pool="shared",host="local",command_sha256="a"*64)
        stage=project_ordinary_stage(self.stage,pinned,self.auth);request=request_for(stage)
        _,v,_,_,verdict=ReviewTest().setup_original(next(iter(SCOPE)))
        v.update(operation_key=request["operation_key"],head=stage["head"],base=stage["base"],tree=stage["tree"],
                 branch=stage["public_branch"],source_paths=stage["paths"],outputs={name:"e"*64 for name in stage["paths"]})
        rv=review_input(stage,v)
        claim=dict(stage="review:offmenu-reviewer",role_profile="offmenu-reviewer",run_id="run-"+"b"*16,
                   session="ses_reviewer",profile="fixture-reviewer",backend="opencode",pool="shared",host="local",
                   command_sha256="a"*64,requested_model="pool/uif-tools",
                   reviewed_validation_sha=fingerprint(v),reviewed_validation_input_sha=fingerprint(rv))
        pinned["native_stages"]={claim["stage"]:claim}
        author=dict(self.run,Identifier=self.key,repositoryRoute=copy.deepcopy(pinned),
            nativeProviderProfile="fixture-author",agentSessionID="ses_author",publicationPending=self.stage)
        review=dict(Identifier=self.key,Kind="reviewer",Status="succeeded",reviewVerdict="approve",
            runID=claim["run_id"],nativeOriginalRunID=claim["run_id"],nativeProviderProfile=claim["profile"],
            profileName=claim["role_profile"],nativeClaimStage=claim["stage"],agentSessionID=claim["session"],
            branchName=stage["branch"],reviewedHead=stage["head"],reviewedTree=stage["tree"],
            reviewedValidationSHA=fingerprint(v),reviewedValidationInputSHA=fingerprint(rv),
            reviewedVerdictSHA=sha(json.dumps(verdict).encode()),repositoryRoute=copy.deepcopy(pinned))
        vpath=Path(pinned["route"]["root"])/"issues"/sha(self.uid.encode())/"worktrees"/self.key/".itervox/review"/self.key/"offmenu-reviewer/verdict.json"
        vpath.parent.mkdir(parents=True);vpath.write_bytes(json.dumps(verdict).encode());vpath.chmod(0o600)
        key=request["operation_key"]
        save(self.validation/("offmenu-validation-"+key+".json"),request)
        save(self.validation/("offmenu-validation-"+key+".receipt.json"),v)
        save(self.validation/("offmenu-prepared-"+key+".json"),dict(operation_key=key,original=request["identity"],authority=request["authority"],pr={"pr":17}))
        enrolled=dict(validation_root=str(self.validation),runtime={"claimRoot":str(self.root)},policy_sha256=v["policy_sha256"],capacity_policy_sha256=v["capacity_policy_sha256"])
        history=[author];calls=[]
        def settle(runtime,s,material,validation,h,p,raw,**kwargs):
            self.assertEqual(s,stage);self.assertEqual(validation,v)
            self.assertEqual(p,pinned);self.assertEqual(raw,vpath.read_bytes())
            self.assertTrue(kwargs["complete_issue_owns_custody"])
            calls.append("settle");return {"status":"merge-verified"}
        with patch.dict(self.g,offmenu_owner_stage=lambda *a,**kw:(self.stage,pinned),
                        offmenu_fresh_authority=lambda *a,**kw:(self.auth,{}),
                        begin_offmenu_original=lambda *a,**kw:self.fail("terminal receipt must not replay PR or run"),
                        read=lambda *a:history),patch.dict(self.g["pub"],run=lambda *a,**kw:b"{}"),\
             patch("offmenu_enrollment.load_enrollment",return_value=enrolled),\
             patch("offmenu_enrollment.static_owner_material",return_value={}),\
             patch("offmenu_owner_flow.settle_reviewed_original",side_effect=settle):
            invoke=lambda:self.m["continue_offmenu_original"](self.item,author,receiver=object())
            self.assertEqual(invoke()["status"],"awaiting-independent-review")
            self.assertEqual(calls,[])
            history.append(review)
            self.assertEqual(invoke()["status"],"merge-verified")
            self.assertEqual(calls,["settle"])
            review["reviewedValidationSHA"]="0"*64
            with self.assertRaises(ValueError):invoke()
            self.assertEqual(calls,["settle"])

    def test_static_policy_owner_material_does_not_copy_old_issue_acceptance(self):
        from offmenu_enrollment import static_owner_material
        from offmenu_owner_flow import project_ordinary_stage
        from offmenu_validation import fingerprint
        stage=project_ordinary_stage(self.stage,self.original,self.auth)
        policy={"version":2};capacity={"capacity":64}
        psha,csha=fingerprint(policy),fingerprint(capacity)
        ref=save(self.validation/"prior-owner.json",dict(publisher_owner="real-fixture-owner",
            policy_adoption={"owner":"real-fixture-owner"},policy_sha256=psha,capacity_policy_sha256=csha,
            integration_policy=policy,accepted_policy_at_base_sha256=psha,publication_triggers_actions=False,
            automatic_integration_enabled=True,full_issue_acceptance={"issue_id":"foreign-old-issue"},
            validation={"old":"not reused"},review={"old":"not reused"}))
        d=dict(validation_root=str(self.validation),policy_material=ref,policy_sha256=psha,
               capacity_policy_sha256=csha,publication_workflow_tree="a"*40)
        def material(base,head):return static_owner_material(d,stage,{"pr":{"pr":17}},["actual-fixture-author"],
                     policy,capacity,base,head)
        m=material("a"*40,"a"*40)
        self.assertNotIn("full_issue_acceptance",m)
        self.assertNotIn("review",m)
        self.assertNotIn("validation",m)
        self.assertIs(m["publication_triggers_actions"],False)
        with self.assertRaises(ValueError):material("a"*40,"b"*40)

class UnitTest(unittest.TestCase):
    def test_exact_original_terminal_and_current_helper_proof(self):
        f=Fixture();f.generic=True;f.setUp();self.addCleanup(f.doCleanups)
        terminal,_=f.readback();r=f.receipts
        source=r/"actual-reviewed-helper.py";source.write_bytes(b"# isolated reviewed current helper source fixture\n");source.chmod(0o600)
        scripts={"a":"fixture-hash"}
        review=save(r/"review.json",dict(version=1,source="current-deployed-source-review",script_hashes=scripts,
                helper_source=str(source),helper_sha256=sha(source.read_bytes()),review_evidence_id="actual-fixture-review",
                child_unit_rule="morgan-check-sha256-offmenu-operation-index-24",required_commands=COMMANDS))
        d=dict(validation_root=str(r),script_hashes=scripts,unit_source_review=review)
        a=unit_proof(d,f.request,terminal)
        self.assertEqual(a["units"],f.unit_identity(terminal)["units"])
        self.assertEqual(unit_proof(d,f.request,terminal),a)
        bad=copy.deepcopy(terminal);bad["host"]["unit"]="foreign.service"
        with self.assertRaises(ValueError):unit_proof(d,f.request,bad)
        source.write_bytes(b"changed")
        with self.assertRaises(ValueError):unit_proof(d,f.request,terminal)

if __name__=="__main__":unittest.main()
