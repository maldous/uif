import copy,json,unittest
from offmenu_profile_flow import prepared_profile_material,settlement_profile_material,settle_reviewed_profile_original
from unittest.mock import patch
from offmenu_profile_selection import retained_profile_material,raw_json,raw_sha,reserve_profile_selection
from offmenu_validation_profiles import fingerprint
from test_offmenu_profile_selection import ProfileSelection
from offmenu_validation import sha,_record
from offmenu_profile_owner import terminal_profile_readback,profile_validation_receipt,status_uuid
import test_offmenu_profile_owner as wire

class ProfileFlow(unittest.TestCase):
    def test_prepared_and_reviewed_separate_from_web(self):
        fixture=ProfileSelection();self.addCleanup(fixture.doCleanups)
        root,s,p,en,a,req,kw,cfg,v,outputs=fixture.complete()
        pr=dict(pr=1,**{k:req["identity"][k] for k in ("head","base","tree","paths","public_branch")})
        prepared=prepared_profile_material(s,p,a,en,pr,owner_selected_profile="python-affected",**kw)
        self.assertEqual(prepared["operation_key"],req["operation_key"])
        for field in ("head","base","tree","paths","public_branch","pr"):
            with self.assertRaises(ValueError):
                prepared_profile_material(s,p,a,en,dict(pr,**{field:False}),owner_selected_profile="python-affected",**kw)
        # Inject synthetic owner policy fixture that hashes exactly to enrollment
        # is not possible without rebuilding config and receipt. This is an
        # explicit missing policy evidence refusal, not a manufactured success.
        visible=retained_profile_material(s,p,a,en,**kw,outputs=outputs)["visible"]
        with self.assertRaises((ValueError, KeyError)):
            settlement_profile_material(s,p,a,en,prepared,[],b"",actors=[],base_policy={},base_capacity={},
                base_workflows="0"*40,head_workflows="0"*40,**kw,outputs=outputs)
        self.assertEqual(visible["version"],"offmenu-post-validation/v2")

    def synthetic_settlement_fixture(self):
        f=ProfileSelection();self.addCleanup(f.doCleanups)
        root,s,p,en,a,req,kw,cfg=f.make()
        policy={"version":2,"synthetic":True};capacity={"version":1,"synthetic":True}
        cfg.update(policy_sha256=fingerprint(policy),capacity_policy_sha256=fingerprint(capacity))
        en.update(policy_sha256=cfg["policy_sha256"],capacity_policy_sha256=cfg["capacity_policy_sha256"])
        pin=raw_sha(raw_json(cfg));en["owner_profile_config_sha256"]=pin;p["route"]["owner_profile_config_sha256"]=pin
        _record(root/("offmenu-profile-config-"+pin+".json"),cfg)
        adoption={"owner":"offmenu-policy-integration-worker"}
        static=dict(publisher_owner=adoption["owner"],integration_policy=policy,policy_adoption=adoption,
          policy_sha256=cfg["policy_sha256"],capacity_policy_sha256=cfg["capacity_policy_sha256"],
          accepted_policy_at_base_sha256=cfg["policy_sha256"],publication_triggers_actions=False,automatic_integration_enabled=True)
        policy_path=root/"policy.json";_record(policy_path,static)
        en.update(policy_material=dict(path=str(policy_path),sha256=raw_sha(policy_path.read_bytes())),publication_workflow_tree="1"*40)
        _,idx,req=reserve_profile_selection(s,p,a,en,owner_selected_profile="python-affected",**kw);key=req["operation_key"]
        outer,middle,inner,rb=wire.observations(req,"status",status_uuid(key,0));terminal=terminal_profile_readback(req,outer,middle,inner)
        actors=["native:"+s["run_id"]+":author-session"]
        v=profile_validation_receipt(req,terminal,rb,policy_sha256=cfg["policy_sha256"],capacity_policy_sha256=cfg["capacity_policy_sha256"],implementation_actors=actors)
        _record(root/("offmenu-validation-"+key+".json"),req);_record(root/("offmenu-validation-"+key+".receipt.json"),v)
        m=retained_profile_material(s,p,a,en,**kw,outputs=rb["outputs"])
        claim=dict(stage="review:offmenu-reviewer",role_profile="offmenu-reviewer",run_id="run-"+"2"*16,session="reviewer-session",profile="public-gateway",backend="opencode",requested_model="pool/uif-tools",reviewed_validation_sha=m["visible"]["validation_receipt_sha256"],reviewed_validation_input_sha=fingerprint(m["visible"]))
        p["native_stages"]={claim["stage"]:claim};author=dict(Identifier=s["identifier"],runID=s["run_id"],Status="succeeded",publicationPending=s,agentSessionID=p["native_launch"]["session"],nativeProviderProfile=p["native_launch"]["profile"],repositoryRoute=copy.deepcopy(p))
        verdict=json.dumps(dict(verdict="approve",reasons=["exact independent synthetic review"],comments=[])).encode()
        review=dict(Identifier=s["identifier"],Kind="reviewer",Status="succeeded",reviewVerdict="approve",runID=claim["run_id"],nativeOriginalRunID=claim["run_id"],nativeProviderProfile=claim["profile"],profileName=claim["role_profile"],nativeClaimStage=claim["stage"],agentSessionID=claim["session"],branchName=s["branch"],reviewedHead=s["head"],reviewedTree=s["tree"],reviewedValidationSHA=claim["reviewed_validation_sha"],reviewedValidationInputSHA=claim["reviewed_validation_input_sha"],reviewedVerdictSHA=sha(verdict),repositoryRoute=copy.deepcopy(p))
        pr=dict(pr=1,**{k:req["identity"][k] for k in ("head","base","tree","paths","public_branch")})
        prepared=prepared_profile_material(s,p,a,en,pr,owner_selected_profile="python-affected",**kw)
        options=dict(actors=actors,base_policy=policy,base_capacity=capacity,base_workflows="1"*40,head_workflows="1"*40,**kw,outputs=rb["outputs"])
        return locals()

    def test_exact_synthetic_material_no_full_acceptance(self):
        f=self.synthetic_settlement_fixture()
        root,s,p,en,a,req,idx,cfg,v,kw,rb,actors,author,review,verdict,prepared,options,key,pin=(f[k] for k in (
              "root","s","p","en","a","req","idx","cfg","v","kw","rb","actors","author","review","verdict","prepared","options","key","pin"))
        policy,capacity=f["policy"],f["capacity"]
        got=settlement_profile_material(s,p,a,en,prepared,[author,review],verdict,**options)
        self.assertEqual(got["material"]["validation"],v);self.assertEqual(got["operation_key"],key)
        self.assertNotIn("full_issue_acceptance",got["material"])
        self.assertNotIn("owner_source_projection",got["stage"])
        # The actual independent Git readback is tested in TransportProfile.
        # Here substitute that verified result, but run the real private
        # material recomputation and explicit entry, then inspect the sole
        # existing effect receiver call boundary without invoking it.
        proof=dict(version="offmenu-owner-transport-profile/v2",configuration=cfg,index=idx,
                   request=req,tracked_test_blobs=kw["tracked_test_blobs"],validation=v)
        transport=dict(stage=got["stage"],proof=proof,owner_config_sha256=pin)
        _record(root/("offmenu-prepared-"+key+".json"),prepared)
        claimroot=root/"claims";claimroot.mkdir(mode=0o700);runtime={"claimRoot":str(claimroot)}
        receiver=object();refreshed=[]
        def fresh():
            refreshed.append(True);return a
        calls=[]
        observation=dict(github=dict(head=s["head"],base=s["base"]))
        def inspect_run(*args,**kwargs):
            calls.append((args,kwargs));self.assertIs(kwargs["receiver"],receiver)
            self.assertEqual(kwargs["profile_transport"]["ownerConfigSHA"],pin)
            self.assertEqual(kwargs["observe"](),observation)
            with self.assertRaises(ValueError):kwargs["complete_issue"](s["issue_id"],{})
            return "synthetic-held-merge-only"
        invocation=dict(actors=actors,base_policy=policy,base_capacity=capacity,
            base_workflows="1"*40,head_workflows="1"*40,read_fresh_authority=fresh,
            api=None,linear_read=None,receiver=receiver)
        with patch("offmenu_owner.profile_transport_scope",return_value=transport), \
             patch("offmenu_owner._original_observation",return_value=observation), \
             patch("offmenu_owner._run_owner",side_effect=inspect_run):
            result=settle_reviewed_profile_original(runtime,s,p,en,prepared,[author,review],verdict,**invocation)
            self.assertEqual(result,"synthetic-held-merge-only")
            self.assertEqual(len(calls),1);self.assertEqual(len(refreshed),3)
            self.assertEqual(len(list(claimroot.glob("offmenu-reviewed-*.json"))),1)
            with self.assertRaises(ValueError):
                settle_reviewed_profile_original(runtime,s,p,en,dict(prepared,operation_key="0"*64),[author,review],verdict,**invocation)
            self.assertEqual(len(calls),1)
        # A later independent receipt cannot upgrade an already retained
        # merge-only original. The old reviewed material must stay exact.
        old_path=claimroot/("offmenu-reviewed-"+key+".json");before=old_path.read_bytes()
        acceptance=dict(version=1,issue_id=s["issue_id"],project_id=p["route"]["project_id"],
                        owner=got["material"]["publisher_owner"],decision="accepted",scope="full-issue",evidence_id="synthetic-owner-independent")
        _record(root/("offmenu-full-acceptance-"+key+".json"),acceptance)
        with patch("offmenu_owner.profile_transport_scope",return_value=transport), \
             patch("offmenu_owner._original_observation",return_value=observation), \
             patch("offmenu_owner._run_owner") as never:
            with self.assertRaises((ValueError,SystemExit)):
                settle_reviewed_profile_original(runtime,s,p,en,prepared,[author,review],verdict,**invocation)
            never.assert_not_called()
        self.assertEqual(old_path.read_bytes(),before)
        for bad in (dict(prepared,operation_key="0"*64),dict(prepared,owner_config_sha256="0"*64)):
            with self.assertRaises(ValueError):settlement_profile_material(s,p,a,en,bad,[author,review],verdict,**options)
        with self.assertRaises(ValueError):settlement_profile_material(s,p,a,en,prepared,[author,dict(review,agentSessionID="author-session")],verdict,**options)

    def test_independent_full_acceptance_before_binding_and_same_original_readback(self):
        f=self.synthetic_settlement_fixture()
        root,s,p,en,a,req,idx,cfg,v,kw,rb,actors,author,review,verdict,prepared,options,key,pin=(f[k] for k in (
              "root","s","p","en","a","req","idx","cfg","v","kw","rb","actors","author","review","verdict","prepared","options","key","pin"))
        policy,capacity=f["policy"],f["capacity"]
        acceptance=dict(version=1,issue_id=s["issue_id"],project_id=p["route"]["project_id"],
                        owner="offmenu-policy-integration-worker",decision="accepted",scope="full-issue",evidence_id="synthetic-independent-whole-issue")
        accept_path=root/("offmenu-full-acceptance-"+key+".json")
        for field,bad in (("issue_id","foreign"),("project_id","foreign"),("owner","foreign"),
                          ("decision","rejected"),("scope","source-only"),("evidence_id","")):
            _record(accept_path,dict(acceptance,**{field:bad}))
            with self.assertRaises((ValueError,SystemExit)):
                settlement_profile_material(s,p,a,en,prepared,[author,review],verdict,**options)
            accept_path.unlink()
        # A valid record at a different (v1/foreign) operation is not used.
        foreign=root/("offmenu-full-acceptance-"+"0"*64+".json");_record(foreign,acceptance)
        absent=settlement_profile_material(s,p,a,en,prepared,[author,review],verdict,**options)
        self.assertNotIn("full_issue_acceptance",absent["material"])
        _record(accept_path,acceptance)
        got=settlement_profile_material(s,p,a,en,prepared,[author,review],verdict,**options)
        self.assertEqual(got["material"]["full_issue_acceptance"],acceptance)
        proof=dict(version="offmenu-owner-transport-profile/v2",configuration=cfg,index=idx,
                   request=req,tracked_test_blobs=kw["tracked_test_blobs"],validation=v)
        transport=dict(stage=got["stage"],proof=proof,owner_config_sha256=pin)
        _record(root/("offmenu-prepared-"+key+".json"),prepared)
        claimroot=root/"claims";claimroot.mkdir(mode=0o700);runtime={"claimRoot":str(claimroot)}
        calls=[];state={"state":"In Review"}
        merge="e"*40
        def observation():
            return dict(github=dict(head=s["head"],base=s["base"],merged=state["state"]=="Done"),
                        linear=dict(state=state["state"]))
        def complete(stage,material,uid,meta,*,readback_only):
            self.assertEqual(stage,got["stage"]);self.assertEqual(material,got["material"])
            self.assertEqual(uid,s["issue_id"]);self.assertEqual(meta,dict(validation_operation_key=key,merge_commit_sha=merge))
            calls.append(readback_only)
            if not readback_only:state["state"]="Done"
            return {"success":True}
        def inspect_run(*args,**kwargs):
            self.assertEqual(kwargs["profile_transport"]["fullIssueAcceptance"],dict(operation_key=key,receipt=acceptance))
            self.assertTrue(kwargs["complete_issue_owns_custody"])
            self.assertEqual(kwargs["observe"](),observation())
            if state["state"]!="Done":
                kwargs["complete_issue"](s["issue_id"],dict(validation_operation_key=key,merge_commit_sha=merge))
            return dict(status="accepted",merge_commit_sha=merge)
        invocation=dict(actors=actors,base_policy=policy,base_capacity=capacity,base_workflows="1"*40,
            head_workflows="1"*40,read_fresh_authority=lambda:a,api=None,linear_read=lambda uid:dict(state=state["state"]),
            receiver=object(),complete_issue=complete)
        with patch("offmenu_owner.profile_transport_scope",return_value=transport), \
             patch("offmenu_owner._original_observation",side_effect=lambda *args:observation()), \
             patch("offmenu_owner._run_owner",side_effect=inspect_run) as run:
            # Readback-only cannot create a reviewed original or send.
            with self.assertRaises((ValueError,SystemExit)):
                settle_reviewed_profile_original(runtime,s,p,en,prepared,[author,review],verdict,readback_only=True,**invocation)
            run.assert_not_called()
            result=settle_reviewed_profile_original(runtime,s,p,en,prepared,[author,review],verdict,**invocation)
            self.assertEqual(result["status"],"accepted");self.assertEqual(calls,[False,True])
            path=claimroot/("offmenu-reviewed-"+key+".json");before=path.read_bytes()
            again=settle_reviewed_profile_original(runtime,s,p,en,prepared,[author,review],verdict,readback_only=True,**invocation)
            self.assertEqual(again,result);self.assertEqual(calls,[False,True,True]);self.assertEqual(path.read_bytes(),before)
            self.assertTrue((root/("offmenu-settled-"+key+".json")).is_file())
            # Removal or different full acceptance after binding cannot rebind.
            accept_path.unlink()
            with self.assertRaises((ValueError,SystemExit)):
                settle_reviewed_profile_original(runtime,s,p,en,prepared,[author,review],verdict,readback_only=True,**invocation)
            self.assertEqual(path.read_bytes(),before);self.assertEqual(calls,[False,True,True])

if __name__=="__main__": unittest.main()
