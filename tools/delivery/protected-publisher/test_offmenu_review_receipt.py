"""Offline synthetic owner review qualification; no provider or Windmill calls."""
import copy
import json
import unittest
from unittest.mock import patch
from test_offmenu_fixture_scope import SCOPE, projected
from offmenu_validation import request_for, COMMANDS, fingerprint, sha, VALIDATOR
from offmenu_review_receipt import review_input, review_receipt, PROJECT, TEAM, REPO


class ReviewTest(unittest.TestCase):
    def setup_original(self,uid):
        key,paths=SCOPE[uid]
        stage=dict(issue_id=uid,identifier=key,repository="maldous/offmenu",route_key="offmenu",
            run_id="run-"+"1"*16,branch="feature/"+key.lower()+"-delivery",
            public_branch="feature/"+key.lower()+"-"+"a"*12,base="b"*40,head="a"*40,tree="c"*40,
            paths=list(paths),handoff_sha256="d"*64)
        r=request_for(projected(stage))
        v=dict(operation_key=r["operation_key"],status="succeeded",head=stage["head"],base=stage["base"],
            tree=stage["tree"],repository=stage["repository"],branch=stage["public_branch"],source_paths=list(paths),
            outputs={p:"e"*64 for p in paths},route="windmill",executor_actor=VALIDATOR,independent=True,
            child_tree_gone=True,source_clone_after_clean=True,reconcile_required=False,
            environment_sha256="1"*64,dependencies_sha256="2"*64,original_receipt_sha256="3"*64,
            cleanup_identity_sha256="4"*64,policy_sha256="5"*64,capacity_policy_sha256="6"*64,
            checks=[dict(id="source-"+str(i),argv=cmd,required=True,status="succeeded",exit_code=0,
                    skipped=False,log_sha256="7"*64,private_log="never expose") for i,cmd in enumerate(COMMANDS)],
            cleanup_readback={"/private/path":"never expose"})
        rv=review_input(stage,v)
        launch=dict(run_id=stage["run_id"],session="author-session",profile="public-gateway",backend="opencode")
        claim=dict(stage="review:offmenu-reviewer",role_profile="offmenu-reviewer",run_id="run-"+"2"*16,
            session="reviewer-session",profile="public-gateway",backend="opencode",requested_model="pool/uif-tools",
            reviewed_validation_sha=rv["validation_receipt_sha256"],reviewed_validation_input_sha=fingerprint(rv))
        pinned=dict(source_authority=stage["owner_source_projection"]["source_authority"],issue_id=uid,identifier=key,branch_name=stage["branch"],route=dict(key="offmenu",
            team_id=TEAM,project_id=PROJECT,clone_url=REPO,base_branch="develop",reviewer_profile="offmenu-reviewer"),
            native_launch=launch,native_stages={claim["stage"]:claim})
        source=dict(stage,repository=REPO)
        author=dict(Identifier=key,runID=stage["run_id"],Status="succeeded",publicationPending=source,
            agentSessionID=launch["session"],nativeProviderProfile=launch["profile"],repositoryRoute=copy.deepcopy(pinned))
        verdict={"verdict":"approve","reasons":["Reviewed exact source and actual successful validation"],"comments":[]}
        review=dict(Identifier=key,Kind="reviewer",Status="succeeded",reviewVerdict="approve",
            runID=claim["run_id"],nativeOriginalRunID=claim["run_id"],nativeProviderProfile=claim["profile"],
            profileName=claim["role_profile"],nativeClaimStage=claim["stage"],agentSessionID=claim["session"],
            branchName=stage["branch"],reviewedHead=stage["head"],reviewedTree=stage["tree"],
            reviewedValidationSHA=rv["validation_receipt_sha256"],reviewedValidationInputSHA=fingerprint(rv),
            reviewedVerdictSHA=sha(json.dumps(verdict).encode()),repositoryRoute=copy.deepcopy(pinned))
        return stage,v,[author,review],pinned,verdict

    def test_two_pilots(self):
        for uid in SCOPE:
            stage,v,history,pinned,verdict=self.setup_original(uid)
            visible=review_input(stage,v)
            self.assertNotIn("never expose",str(visible))
            self.assertNotIn("/private/path",str(visible))
            r=review_receipt(stage,v,history,pinned,json.dumps(verdict).encode(),implementation_actors=["native:author"])
            self.assertEqual(r["validation_receipt_sha256"],fingerprint(v))
            self.assertEqual(r["validation_input_sha256"],fingerprint(visible))
            self.assertEqual(r["reviewer"],"native:run-"+"2"*16+":reviewer-session")
            self.assertEqual(r["requested_model"],"pool/uif-tools")
            self.assertIsNone(r["resolved_model"])
            self.assertEqual(r["findings"],[])

    def test_generic_original_review_binds_private_source_authority(self):
        from offmenu_source_authority import OWNER,URL,project_original
        stage,v,history,pinned,verdict=self.setup_original(next(iter(SCOPE)))
        uid="aaaabbbb-cccc-4ddd-8eee-ffffffffffff";key="UIF-9001"
        stage.update(issue_id=uid,identifier=key,branch="feature/uif-9001-owned",
                     public_branch="feature/uif-9001-"+stage["head"][:12],stage="/fixture/offmenu/outgoing.git")
        authority=dict(owner_id=OWNER,issue_id=uid,team_id=TEAM,project_id=PROJECT,repository=URL,
                       public=True,ordinary_source=True,description_sha256="a"*64,paths=stage["paths"])
        pinned.update(issue_id=uid,identifier=key,branch_name=stage["branch"],source_authority=authority)
        pinned["route"].update(source_owner_id=OWNER,owner_validation_root="/fixture/validation",staging_url=stage["stage"],
                               source_paths=stage["paths"])
        stage["owner_source_projection"]=project_original(stage,pinned,authority)
        request=request_for(stage);v.update(operation_key=request["operation_key"],branch=stage["public_branch"])
        visible=review_input(stage,v);claim=pinned["native_stages"]["review:offmenu-reviewer"]
        claim.update(reviewed_validation_sha=visible["validation_receipt_sha256"],reviewed_validation_input_sha=fingerprint(visible))
        history[0].update(Identifier=key,publicationPending=dict(stage,repository=REPO),repositoryRoute=copy.deepcopy(pinned))
        history[1].update(Identifier=key,branchName=stage["branch"],reviewedValidationSHA=claim["reviewed_validation_sha"],
                          reviewedValidationInputSHA=claim["reviewed_validation_input_sha"],repositoryRoute=copy.deepcopy(pinned))
        self.assertNotIn("source_authority",json.dumps(visible))
        receipt=review_receipt(stage,v,history,pinned,json.dumps(verdict).encode(),implementation_actors=[])
        self.assertEqual(receipt["verdict"],"accept")
        history[1]["repositoryRoute"]["source_authority"]["description_sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"exact native original route"):
            review_receipt(stage,v,history,pinned,json.dumps(verdict).encode(),implementation_actors=[])

    def test_distinct_verified_premodel_continuation_keeps_actual_implementation_actor(self):
        stage,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
        current=stage["run_id"];original="run-"+"f"*16
        p["native_launch"]["run_id"]=original
        for row in h:row["repositoryRoute"]["native_launch"]["run_id"]=original
        h[0].update(nativeVerifiedUnsent=True,nativeOriginalRunID=original)
        for row in h:row["repositoryRoute"]["native_stages"]["review:offmenu-reviewer"]["reviewed_validation_source_run_id"]=current
        p["native_stages"]["review:offmenu-reviewer"]["reviewed_validation_source_run_id"]=current
        actors=["native:"+current+":"+p["native_launch"]["session"]]
        raw=json.dumps(verdict).encode()
        with self.assertRaises(ValueError):review_receipt(stage,v,h,p,raw,implementation_actors=actors)
        self.assertEqual(review_receipt(stage,v,h,p,raw,implementation_actors=actors,continuation_run_id=current)["verdict"],"accept")
        for wrong in (original,"run-if-wrong"):
            with self.assertRaises(ValueError):review_receipt(stage,v,h,p,raw,implementation_actors=actors,continuation_run_id=wrong)
        with self.assertRaises(ValueError):review_receipt(stage,v,h,p,raw,implementation_actors=["native:"+original+":"+p["native_launch"]["session"]],continuation_run_id=current)
        h[0]["nativeVerifiedUnsent"]=False
        with self.assertRaises(ValueError):review_receipt(stage,v,h,p,raw,implementation_actors=actors,continuation_run_id=current)
    def test_exact_committed_host_retains_old_model_actor_and_actual_independent_review(self):
        stage,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
        original=stage["run_id"];host_id="run-"+"3"*16;digest="9"*64
        old=copy.deepcopy(h[0]);old.update(Status="input_required",nativeOriginalRunID=original)
        old.pop("publicationPending");old["repositoryRoute"].pop("native_stages")
        host=copy.deepcopy(h[0]);host.update(runID=host_id,nativeOriginalRunID=original,
            nativeCommittedStageRecovery=True,nativeCommittedStageSourceRunID=original,
            nativeCommittedStageEvidenceSHA256=digest,TurnCount=0,TotalTokens=0)
        host.pop("agentSessionID")
        p["native_stages"]["review:offmenu-reviewer"].update(reviewed_validation_host_run_id=host_id,
            reviewed_validation_host_evidence_sha256=digest)
        h[1]["repositoryRoute"]=copy.deepcopy(p);h=[old,host,h[1]]
        actors=["native:"+original+":author-session"];raw=json.dumps(verdict).encode()
        self.assertEqual(review_receipt(stage,v,h,p,raw,implementation_actors=actors,host_source=old)["verdict"],"accept")
        with self.assertRaises(ValueError):review_receipt(stage,v,h,p,raw,implementation_actors=actors)
        for k,val in (("reviewed_validation_host_run_id",original),("reviewed_validation_host_evidence_sha256","0"*64)):
            q=copy.deepcopy(p);q["native_stages"]["review:offmenu-reviewer"][k]=val
            hh=copy.deepcopy(h);hh[2]["repositoryRoute"]=q
            with self.assertRaises(ValueError):review_receipt(stage,v,hh,q,raw,implementation_actors=actors,host_source=old)
        for k,val in (("agentSessionID","invented-model-session"),("TotalTokens",1),("nativeCommittedStageSourceRunID",host_id)):
            hh=copy.deepcopy(h);hh[1][k]=val
            with self.assertRaises(ValueError):review_receipt(stage,v,hh,p,raw,implementation_actors=actors,host_source=old)
        with self.assertRaises(ValueError):review_receipt(stage,v,h,p,raw,implementation_actors=["native:"+host_id+":author-session"],host_source=old)

    def test_terminal_review_requires_and_forwards_original_evidence(self):
        stage,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
        original=stage["run_id"];host_id="run-"+"3"*16;digest="9"*64
        retained=copy.deepcopy(h[0]);retained.update(Status="input_required",nativeOriginalRunID=original)
        retained.pop("publicationPending");retained["repositoryRoute"].pop("native_stages")
        host=copy.deepcopy(h[0]);host.update(runID=host_id,nativeOriginalRunID=original,
            nativeCommittedStageRecovery=True,nativeCommittedStageSourceRunID=original,
            nativeCommittedStageEvidenceSHA256=digest,TurnCount=0,TotalTokens=0)
        host.pop("agentSessionID")
        stage_key="review:offmenu-reviewer";claim=p["native_stages"][stage_key]
        claim.update(reviewed_validation_host_run_id=host_id,reviewed_validation_host_evidence_sha256=digest)
        terminal_key=stage_key+":terminal:"+claim["run_id"]
        terminal=dict(claim,stage=terminal_key,run_id="run-"+"4"*16,session="terminal-reviewer-session")
        p["native_stages"][terminal_key]=terminal
        review=h[1];review.update(runID=terminal["run_id"],nativeOriginalRunID=terminal["run_id"],
            nativeProviderProfile=terminal["profile"],profileName=terminal["role_profile"],
            nativeClaimStage=terminal_key,agentSessionID=terminal["session"],repositoryRoute=copy.deepcopy(p))
        h=[retained,host,review];actors=["native:"+original+":author-session"];raw=json.dumps(verdict).encode()
        with self.assertRaisesRegex(ValueError,"terminal reviewer owner archive unavailable"):
            review_receipt(stage,v,h,p,raw,implementation_actors=actors,host_source=retained)
        registry=object()
        with patch("offmenu_review_terminal_archive.verify_terminal_review_archive",return_value=terminal_key) as verify:
            receipt=review_receipt(stage,v,h,p,raw,implementation_actors=actors,host_source=retained,
                                   terminal_registry=registry)
        self.assertEqual(receipt["verdict"],"accept")
        verify.assert_called_once_with(registry,p,stage,v,h)
    def test_reject_prevalidation_wrong_hash_actor_or_verdict(self):
        field_values=[("reviewedValidationSHA","0"*64),("reviewedValidationInputSHA","0"*64),
                      ("reviewedVerdictSHA","0"*64),("agentSessionID","author-session"),
                      ("nativeOriginalRunID","run-"+"1"*16),("reviewVerdict","block"),
                      ("reviewedHead","0"*40),("reviewedTree","0"*40),("nativeSessionMismatch",True)]
        for field,value in field_values:
            s,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
            h[1][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                review_receipt(s,v,h,p,json.dumps(verdict).encode(),implementation_actors=[])
        for field in ("reviewed_validation_sha","reviewed_validation_input_sha"):
            s,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
            p["native_stages"]["review:offmenu-reviewer"][field]="0"*64
            with self.assertRaises(ValueError):review_receipt(s,v,h,p,json.dumps(verdict).encode(),implementation_actors=[])
        s,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
        with self.assertRaises(ValueError):review_receipt(s,v,h,p,json.dumps(verdict).encode(),implementation_actors=["native:run-"+"2"*16+":reviewer-session"])
        verdict["comments"]=["unresolved finding"]
        with self.assertRaises(ValueError):review_receipt(s,v,h,p,json.dumps(verdict).encode(),implementation_actors=[])

    def test_reject_wrong_validation_and_later_review(self):
        s,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
        v["outputs"][s["paths"][0]]="0"*64
        with self.assertRaises(ValueError):review_receipt(s,v,h,p,json.dumps(verdict).encode(),implementation_actors=[])
        s,v,h,p,verdict=self.setup_original(next(iter(SCOPE)))
        h.append(dict(h[-1],Status="failed"))
        with self.assertRaises(ValueError):review_receipt(s,v,h,p,json.dumps(verdict).encode(),implementation_actors=[])


if __name__=="__main__":unittest.main()
