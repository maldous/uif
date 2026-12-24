"""Exact dormant owner flow plus standalone wrapper qualification; no real service."""
import copy
import json
from pathlib import Path
from unittest.mock import patch
from test_offmenu_status_reconciliation import StatusReconciliation
from test_offmenu_windmill_transport import Opener
from offmenu_status_owner import (OWNER_OBSERVATION_VERSION,SUCCESSOR_WRAPPER_SOURCE_SHA256,
                                 owner_observation_path,toolchain_status_successor)
from offmenu_status_reconciliation import OBSERVATION_GENERATION, CURRENT_HASHES,candidate_attempt
from offmenu_owner_flow import _reserve,validation_step,verify_toolchain_successor_receipt
from offmenu_validation import WRAPPER,wrapper_args,fingerprint,sha
from offmenu_toolchain_continuation import successor_status_id
from offmenu_windmill_transport import Transport,ORIGIN
from offmenu_enrollment import toolchain_generation,unit_proof

class OwnerStatus(StatusReconciliation):
    def setUp(self):
        super().setUp()
        self.owner_file=owner_observation_path(self.root,self.key)
        self.owner_record=dict(version=OWNER_OBSERVATION_VERSION,request_sha256=fingerprint(self.request),
              old_status0=self.record,missing=self.missing,old_inner=self.old[-1],direct=self.direct)
        # Source-only fixture for an independently reviewed future actual hash;
        # never an assertion about actual deployed production.
        self.future=dict(self.observation_generation,script_hashes=dict(CURRENT_HASHES,**{WRAPPER:"a"*16}),
                         unit_source_review_sha256="b"*64,wrapper_source_sha256=SUCCESSOR_WRAPPER_SOURCE_SHA256)
    def test_owner_status_then_future_exact_new_attempt(self):
        _reserve(self.owner_file,self.owner_record)
        calls=[];reads=[]
        candidate=candidate_attempt(*self.args())
        fixture_request=dict(self.request,operation_id=candidate["operation_id"],wrapper_job_id=candidate["wrapper_job_id"],
                     host_job_id=candidate["host_job_id"],run=dict(self.request["run"],operation_id=candidate["operation_id"]),
                     status=dict(self.request["status"],operation_id=candidate["operation_id"]),continuation=candidate["continuation"])
        successor=self.observations(fixture_request,successor_status_id(fixture_request,0),refused=False)
        class TransportFixture:
            def get_reconciliation_parent(_,request,reservation,*,action):
                reads.append(action)
                self.assertEqual(request,self.request);self.assertEqual(reservation,self.reservation)
                return self.old[:2] if action=="run" else self.new
            def run_script(_,path,args,*,job_id):
                self.assertEqual(path,WRAPPER);calls.append((args["action"],job_id))
                return job_id
            def get_job(_,id,**kw):return next(x for x in successor if x["job_id"]==id)
        t=TransportFixture()
        readback=dict(child_tree_gone=True,source_clone_after=dict(head=fixture_request["identity"]["head"],
                      tree=fixture_request["identity"]["tree"],clean=True),dependencies_sha256="a"*64,
                      outputs={x:"b"*64 for x in fixture_request["identity"]["paths"]},
                      cleanup=[],cleanup_identity_sha256="c"*64)
        def invoke(generation):return validation_step(self.stage,self.root,t,policy_sha256="b"*64,
                    capacity_policy_sha256="c"*64,implementation_actors=["author"],unit_identity={},
                    toolchain_generation=generation,source_readback=lambda *a,**k:readback)
        self.assertIsNone(invoke(self.observation_generation))
        self.assertEqual(calls,[("status",self.reservation["job_id"])])
        self.assertIsNone(invoke(self.observation_generation))
        self.assertIsNone(invoke(self.observation_generation))
        self.assertEqual(len(calls),1)
        self.assertEqual(json.loads((self.root/f"offmenu-validation-{self.key}-status-0.json").read_text()),self.record)
        self.assertIsNone(invoke(self.future));self.assertIsNone(invoke(self.future));v=invoke(self.future)
        self.assertEqual(v["status"],"succeeded");self.assertEqual(v["operation_key"],self.key)
        self.assertEqual(calls,[("status",self.reservation["job_id"]),("run",candidate["wrapper_job_id"]),
                                 ("status",successor_status_id(fixture_request,0))])
        self.assertEqual(v,invoke(self.future));self.assertEqual(len(calls),3)
        verify_toolchain_successor_receipt(self.stage,self.root,v,policy_sha256="b"*64,capacity_policy_sha256="c"*64,
                                           implementation_actors=["author"])
    def test_no_status_replay_if_ack_unknown(self):
        _reserve(self.owner_file,self.owner_record)
        calls=[]
        class Unknown:
            def get_reconciliation_parent(_,request,reservation,*,action):
                if action=="status":raise RuntimeError("unknown outcome")
                return self.old[:2]
            def run_script(_,path,args,*,job_id):calls.append(job_id);raise RuntimeError("lost response")
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                toolchain_status_successor(self.stage,self.root,Unknown(),self.request,self.record,self.observation_generation)
        self.assertEqual(calls,[self.reservation["job_id"]])
    def test_exact_transport_parent_no_scope_expansion(self):
        for action,chain in (("run",self.old),("status",self.new)):
            outer=chain[0];o=Opener(json.dumps(outer).encode())
            t=Transport("fixture-not-real",script_hashes=CURRENT_HASHES,opener=o)
            self.assertEqual(t.get_reconciliation_parent(self.request,self.reservation,action=action),chain[:2] if action=="run" else chain)
            self.assertEqual(len(o.calls),1);req=o.calls[0][0]
            self.assertEqual(req.full_url,ORIGIN+"/jobs_u/get/"+outer["id"]+"?no_logs=true&no_code=true")
            self.assertEqual(req.method,"GET")
            with self.assertRaises(ValueError):
                t.get_reconciliation_parent(self.request,dict(self.reservation,job_id=self.direct["job_id"]),action=action)
            self.assertEqual(len(o.calls),1)
    def test_actual_v1_profile_generation_not_status_reconciliation_v2(self):
        from offmenu_status_owner import (ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256,
                _reviewed_wrapper_generation,_successor_generation)
        g=dict(self.future,wrapper_source_sha256=ACTUAL_V1_PROFILE_WRAPPER_SOURCE_SHA256)
        self.assertTrue(_reviewed_wrapper_generation(g))
        self.assertFalse(_successor_generation(g))
        self.assertFalse(_reviewed_wrapper_generation(self.observation_generation))
        self.assertFalse(_successor_generation(self.observation_generation))
        self.assertTrue(_successor_generation(self.future))
        for bad in (dict(g,wrapper_source_sha256="f"*64),
                    dict(g,script_hashes=CURRENT_HASHES),
                    dict(g,unit_source_review_sha256="bad")):
            with self.assertRaises(ValueError):_reviewed_wrapper_generation(bad)
            with self.assertRaises(ValueError):_successor_generation(bad)

    def test_future_enrollment_exact_actual_source_fixture(self):
        from offmenu_status_owner import PROFILE_WRAPPER_SOURCE_SHA256,_successor_generation
        self.assertTrue(_successor_generation(self.future))
        with self.assertRaises(ValueError):_successor_generation(dict(self.future,wrapper_source_sha256="f"*64))
        h=self.root/"helper.py";h.write_text("fixture helper");h.chmod(0o600)
        w=self.root/"wrapper.py";w.write_bytes((Path(__file__).resolve().parent.parent/"windmill/offmenu_native_validation.py").read_bytes());w.chmod(0o600)
        self.assertEqual(sha(w.read_bytes()),PROFILE_WRAPPER_SOURCE_SHA256)
        # Real helper source is not needed for this test; mock one exact
        # pinned helper byte read while actual candidate wrapper is real.
        review=dict(version=2,source="current-deployed-source-review",script_hashes=self.future["script_hashes"],
                    helper_source=str(h),helper_sha256=self.future["helper_sha256"],review_evidence_id="fixture",
                    child_unit_rule="morgan-check-sha256-offmenu-operation-index-24",
                    required_commands=self.prior[-1]["result"].get("commands",[]),
                    wrapper_source=str(w),wrapper_sha256=PROFILE_WRAPPER_SOURCE_SHA256)
        from offmenu_validation import COMMANDS
        review["required_commands"]=COMMANDS
        path=self.root/"review.json";_reserve(path,review)
        d=dict(validation_root=str(self.root),script_hashes=review["script_hashes"],
               unit_source_review=dict(path=str(path),sha256=sha(path.read_bytes())))
        from offmenu_enrollment import sha as real_sha
        with patch("offmenu_enrollment.sha",side_effect=lambda b:self.future["helper_sha256"] if b==b"fixture helper" else real_sha(b)):
            value=toolchain_generation(d)
            self.assertEqual(value["wrapper_source_sha256"],PROFILE_WRAPPER_SOURCE_SHA256)
            self.assertEqual(value["script_hashes"][WRAPPER],"a"*16)
            self.assertTrue(_successor_generation(value))
            w.write_text("unexpected");w.chmod(0o600)
            with self.assertRaises(ValueError):toolchain_generation(d)

if __name__=="__main__":
    import unittest
    unittest.main()
