"""Offline actual Git readback + cross-language protected profile boundary."""
import copy,json,subprocess,unittest
from pathlib import Path
from offmenu_owner import profile_transport_scope,prepare_profile_original_pr
from unittest.mock import patch
from offmenu_profile_flow import begin_profile_original
from offmenu_profile_selection import profile_git_readback,reserve_profile_selection
from offmenu_profile_owner import terminal_profile_readback,profile_validation_receipt,status_uuid
from offmenu_validation import _record
from offmenu_validation_profiles import fingerprint
from test_offmenu_profile_selection import ProfileSelection
import test_offmenu_profile_owner as wire

class TransportProfile(unittest.TestCase):
    def test_exact_local_git_python_js_boundary(self):
        for profile in ("python-affected","edge-affected","edge-built-affected"):
            with self.subTest(profile=profile):
                f=ProfileSelection();self.addCleanup(f.doCleanups)
                root,s,p,en,a,_,_,cfg=f.make(profile);work=root/"work";bare=root/"outgoing.git";work.mkdir(mode=0o700)
                env=dict(PATH="/usr/bin:/bin",HOME=str(root),GIT_CONFIG_GLOBAL="/dev/null",GIT_CONFIG_NOSYSTEM="1",GIT_ALLOW_PROTOCOL="file",GIT_AUTHOR_NAME="Fixture",GIT_AUTHOR_EMAIL="fixture@example.invalid",GIT_COMMITTER_NAME="Fixture",GIT_COMMITTER_EMAIL="fixture@example.invalid")
                def git(*args,cwd=work):
                    return subprocess.check_output(["/usr/bin/git",*args],cwd=cwd,env=env,stderr=subprocess.DEVNULL).decode().strip()
                git("init","-b","develop");rel=s["paths"][0];file=work/rel;file.parent.mkdir(parents=True);file.write_bytes(b"# before\n");git("add",".");git("commit","-m","base");base=git("rev-parse","HEAD");git("switch","-c",s["branch"]);file.write_bytes(b"# after\n");git("add",rel);git("commit","-m","change");head=git("rev-parse","HEAD");tree=git("rev-parse","HEAD^{tree}");git("init","--bare",str(bare),cwd=root);bare.chmod(0o700);git("push",str(bare),"HEAD:refs/heads/"+s["branch"])
                s.update(stage=str(bare),base=base,head=head,tree=tree);p["route"]["staging_url"]=str(bare)
                with self.assertRaises((ValueError,FileNotFoundError)):profile_transport_scope(s,p,a,en)
                rb=profile_git_readback(s,p,a,en,owner_selected_profile=profile);kw={k:rb[k] for k in ("trusted_head","trusted_tree","tracked_test_blobs")}
                _,idx,req=reserve_profile_selection(s,p,a,en,owner_selected_profile=profile,**kw)
                prep=profile_transport_scope(s,p,a,en);self.assertNotIn("validation",prep["proof"])
                # Exact existing publisher invocation and destination shape,
                # but the synthetic transport makes zero external requests.
                calls=[];receiver=object()
                transport=dict(REPO="maldous/offmenu",PUBLIC_SELECTOR="offmenu",ALLOW_REBASE=False,api=None)
                def publish(*args,**kwargs):
                    self.assertIs(kwargs["effect_receiver"],receiver);self.assertTrue(kwargs["prepare_only"])
                    self.assertEqual(kwargs["run_identity"],s["run_id"])
                    calls.append(True)
                    return transport["destination_readback"]("before",1,prep["stage"]["public_branch"],base,head,None,tree)
                transport["publish"]=publish
                observed=dict(github=dict(head=head,base=base,state="open",merged=False),linear=dict(state="In Review"))
                with patch("offmenu_owner._original_observation",return_value=observed):
                    pr=prepare_profile_original_pr(s,p,en,transport,read_fresh_authority=lambda:a,check_scope=None,linear_read=None,receiver=receiver)
                    self.assertEqual(pr["head"],head);self.assertEqual(calls,[True])
                    unauthorized=dict(en);unauthorized.pop("owner_profile_config_sha256")
                    with self.assertRaises(ValueError):prepare_profile_original_pr(s,p,unauthorized,transport,read_fresh_authority=lambda:a,check_scope=None,linear_read=None,receiver=receiver)
                    self.assertEqual(calls,[True])
                    validator=object()
                    with patch("offmenu_profile_owner.validation_profile_step",return_value=None) as validate:
                        result=begin_profile_original(s,p,en,transport,validator,read_fresh_authority=lambda:a,
                            check_scope=None,linear_read=None,receiver=receiver,implementation_actors=["native:author"],
                            source_readback=lambda *args:None)
                        self.assertEqual(result["status"],"validation-pending")
                        self.assertEqual(validate.call_args.args,(req,root,validator))
                        self.assertTrue((root/("offmenu-prepared-"+req["operation_key"]+".json")).is_file())
                        self.assertEqual(calls,[True,True]);validate.assert_called_once()
                key=req["operation_key"];outer,middle,inner,obs=wire.observations(req,"status",status_uuid(key,0));obs["outputs"]=rb["outputs"];t=terminal_profile_readback(req,outer,middle,inner)
                v=profile_validation_receipt(req,t,obs,policy_sha256=cfg["policy_sha256"],capacity_policy_sha256=cfg["capacity_policy_sha256"],implementation_actors=["native:author"])
                _record(root/("offmenu-validation-"+key+".json"),req);_record(root/("offmenu-validation-"+key+".receipt.json"),v)
                out=profile_transport_scope(s,p,a,en,settlement=True);stage=out["stage"]
                binding=dict(version=4,repository="maldous/offmenu",owner="offmenu-policy-integration-worker",issue_id=s["issue_id"],head=head,base=base,tree=tree,head_branch=stage["public_branch"],pr_number=1,validation_operation_key=key,policy_sha256=cfg["policy_sha256"],capacity_policy_sha256=cfg["capacity_policy_sha256"],outputs=v["outputs"],validation_contract=dict(version=1,route="windmill",implementation_actors=["native:author"],source_paths=s["paths"],policy_adoption_sha256="a"*64,receipt_sha256=fingerprint(v),scope_review_sha256=None))
                code="""import {verifyOffmenuProfileBinding as verify,verifyOffmenuOwnerBinding as web,advanceVerifiedOffmenuProfile as advance} from './offmenu-owner-integration.mjs';
import {readFileSync} from 'node:fs';import assert from 'node:assert/strict';
const {stage,binding,proof,owner_config_sha256:pin,fullAcceptance,acceptedBinding}=JSON.parse(readFileSync(0,'utf8'));
assert.deepEqual(verify(stage,binding,proof,pin),binding);
assert.throws(()=>web(stage,binding));assert.throws(()=>verify(stage,binding,proof,'0'.repeat(64)));
for(const [part,key,bad] of [['configuration','helper_source_sha256','0'.repeat(64)],['index','head','0'.repeat(40)],['request','commands',[['bash']]],['validation','status','failed'],['validation','environment_sha256','0'.repeat(64)],['validation','operation_key','0'.repeat(64)],['validation','outputs',{}]]){
 const changed=structuredClone(proof);changed[part][key]=bad;assert.throws(()=>verify(stage,binding,changed,pin));
}
const missing=structuredClone(proof);delete missing.validation;assert.throws(()=>verify(stage,binding,missing,pin));
assert.throws(()=>verify({...stage,owner_source_projection:{}},binding,proof,pin));
assert.throws(()=>verify(stage,{...binding,validation_operation_key:'0'.repeat(64)},proof,pin));
assert.throws(()=>verify(stage,{...binding,project_id:'ce60c1ab-a732-4a71-8471-14c9dc393886',full_issue_acceptance_sha256:'f'.repeat(64)},proof,pin));
let simulated=0;
const call={stage,binding,proof,ownerConfigSHA:pin,controller:{step:async()=>({action:{kind:'merge-pr',repository:binding.repository,pr_number:1,expected_head_sha:stage.head,expected_base_sha:stage.base,expected_head_branch:stage.public_branch,merge_method:'merge',bypass_protection:false}})},github:{mergePullRequest:async()=>{simulated++;return {synthetic:true}}},linear:{completeIssue:async()=>{throw Error('must never complete')}},observe:async()=>({})};
const snapshot={publisher_owner:binding.owner,github:{repository:binding.repository,number:1}};
assert.deepEqual(await advance({...call,advanceIntegration:async({controller,github,linear})=>{
 await controller.step(snapshot);
 await assert.rejects(()=>github.mergePullRequest({repository_full_name:binding.repository,pr_number:1,expected_head_sha:'0'.repeat(40),merge_method:'merge'}));
 await assert.rejects(()=>linear.completeIssue(stage.issue_id,{}));
 return github.mergePullRequest({repository_full_name:binding.repository,pr_number:1,expected_head_sha:stage.head,merge_method:'merge'});
}}),{synthetic:true});
assert.equal(simulated,1);
await assert.rejects(()=>advance({...call,controller:{step:async()=>({action:{kind:'update-linear',issue_id:stage.issue_id,state:'Done'}})},advanceIntegration:async({controller})=>controller.step(snapshot)}));
assert.equal(simulated,1);
// Positive use is limited to the independently bound full-issue record.
assert.deepEqual(verify(stage,acceptedBinding,proof,pin,fullAcceptance),acceptedBinding);
for(const changed of [{...fullAcceptance,operation_key:'0'.repeat(64)},
  {...fullAcceptance,receipt:{...fullAcceptance.receipt,scope:'source-only'}},
  {...fullAcceptance,receipt:{...fullAcceptance.receipt,issue_id:'foreign'}},
  {...fullAcceptance,receipt:{...fullAcceptance.receipt,owner:'foreign'}}])
  assert.throws(()=>verify(stage,acceptedBinding,proof,pin,changed));
assert.throws(()=>verify(stage,binding,proof,pin,fullAcceptance));
let done=0;const meta={validation_operation_key:binding.validation_operation_key,merge_commit_sha:'e'.repeat(40)};
await advance({...call,binding:acceptedBinding,fullIssueAcceptance:fullAcceptance,
 controller:{step:async()=>({action:{kind:'update-linear',issue_id:stage.issue_id,state:'Done',...meta}})},
 linear:{completeIssue:async(id,m)=>{assert.equal(id,stage.issue_id);assert.deepEqual(m,meta);done++}},
 advanceIntegration:async({controller,linear})=>{
   await controller.step(snapshot);
   await assert.rejects(()=>linear.completeIssue('foreign',meta));
   await assert.rejects(()=>linear.completeIssue(stage.issue_id,{...meta,validation_operation_key:'0'.repeat(64)}));
   await linear.completeIssue(stage.issue_id,meta);
 }});
assert.equal(done,1);

"""
                acceptance=dict(version=1,issue_id=s["issue_id"],project_id="ce60c1ab-a732-4a71-8471-14c9dc393886",
                                owner="offmenu-policy-integration-worker",decision="accepted",scope="full-issue",evidence_id="synthetic-independent")
                accepted=dict(binding,project_id=acceptance["project_id"],full_issue_acceptance_sha256=fingerprint(acceptance))
                subprocess.run(["node","--input-type=module","-e",code],input=json.dumps(dict(out,binding=binding,
                    fullAcceptance=dict(operation_key=key,receipt=acceptance),acceptedBinding=accepted)),text=True,cwd=Path(__file__).parent,check=True)
                bad=copy.deepcopy(en);bad.pop("owner_profile_config_sha256")
                with self.assertRaises(ValueError):profile_transport_scope(s,p,a,bad,settlement=True)
                with self.assertRaises(ValueError):profile_transport_scope(dict(s,owner_profile_projection={}),p,a,en)

if __name__=="__main__":unittest.main()
