"""Disconnected synthetic typed proof; no network, no existing receipt writes."""
import copy
import json
import runpy
import os
import sys
from unittest.mock import patch
from pathlib import Path
import unittest
from test_offmenu_toolchain_continuation import RefusedToolchain
from offmenu_status_reconciliation import (
    reconciliation_reservation,verify_reconciled_refusal,candidate_attempt,
    CURRENT_HASHES,OLD_HASHES,OBSERVATION_GENERATION,DIRECT_VERSION,MISSING_VERSION,RECEIPT_VERSION,direct_corroboration)
from offmenu_validation import WRAPPER,SCRIPT,INNER,wrapper_args,sha,fingerprint
from offmenu_toolchain_continuation import prior_toolchain_refusal

class StatusReconciliation(RefusedToolchain):
    def setUp(self):
        super().setUp()
        self.observation_generation=copy.deepcopy(OBSERVATION_GENERATION)
        self.reservation=reconciliation_reservation(self.stage,self.request,self.record,self.observation_generation)
        self.missing=dict(version=MISSING_VERSION,job_id=self.record["job_id"],path=WRAPPER,workspace="foo",outcome="not-found")
        self.old=self.chain("run",self.request["wrapper_job_id"],OLD_HASHES,
                            "11111111-1111-4111-8111-111111111111","22222222-2222-4222-8222-222222222222")
        self.new=self.chain("status",self.reservation["job_id"],CURRENT_HASHES,
                            "33333333-3333-4333-8333-333333333333","44444444-4444-4444-8444-444444444444")
        host=self.new[-1]["result"]
        self.direct=dict(job_id="55555555-5555-4555-8555-555555555555",path=INNER,
                         workspace="foo",created_by="admin",outcome="success",raw_result=json.dumps(host))
    def chain(self,action,jid,hashes,middle_id,inner_id):
        r=self.request;hostid=r["host_job_id"]
        def job(id,path,parent,args,result):
            return dict(id=id,script_path=path,script_hash=hashes[path],job_kind="script",parent_job=parent,
                        workspace_id="foo",permissioned_as="u/admin",type="CompletedJob",success=True,
                        canceled=False,is_skipped=False,args=args,result=result)
        if action=="run":
            host=dict(job_id=hostid,status="running")
            iargs=dict(action="run",job_id=hostid,command="fixture command only",cwd="/tmp",timeout_seconds=1800)
        else:
            host=copy.deepcopy(self.prior[-1]["result"]);iargs=dict(action="status",job_id=hostid)
        inner=job(inner_id,INNER,middle_id,iargs,host)
        middle=job(middle_id,SCRIPT,jid,r[action],dict(version="project-checks/1",project="offmenu",
                   transport=INNER,operation_id=r["operation_id"],host_job_id=hostid,windmill_job_id=inner_id))
        outer=job(jid,WRAPPER,None,wrapper_args(r,action),dict(version="offmenu-native-validation/1",
                   operation_id=r["operation_id"],project_checks_job_id=middle_id,action=action,
                   observed=[copy.deepcopy(middle)] if action=="run" else [copy.deepcopy(middle),copy.deepcopy(inner)]))
        return [outer,middle,inner]
    def args(self):
        return copy.deepcopy([self.stage,self.request,self.record,self.observation_generation,self.reservation,self.missing,self.old,self.new,self.direct])
    def test_new_exact_read_only_proof(self):
        proof=verify_reconciled_refusal(*self.args());self.assertEqual(proof["version"],RECEIPT_VERSION)
        self.assertEqual(proof["old_status0"],self.record)
        self.assertEqual(proof["old_status0_observation"]["outcome"],"not-found")
        self.assertEqual(proof["reconciliation"]["action"],"status")
        self.assertNotIn("command",proof);self.assertNotIn("fixture command only",json.dumps(proof))
        self.assertEqual(proof["host_sha256"],direct_corroboration(self.request,self.direct)["host_sha256"])
        c=candidate_attempt(*self.args());self.assertEqual(c["continuation"]["version"],2)
        self.assertNotEqual(c["operation_id"],self.request["operation_id"])
        self.assertNotIn(c["wrapper_job_id"],proof["old_run_chain_ids"]+proof["new_status_chain_ids"])
        self.assertEqual(c,candidate_attempt(*self.args()))
        wrapper=runpy.run_path(str(Path(__file__).resolve().parent.parent/"windmill/offmenu_native_validation.py"))
        self.assertEqual(wrapper["prepare"]("run",self.request["identity"],c["operation_id"],self.request["authority"],c["continuation"])["operation_id"],c["operation_id"])
        jobs={x["id"]:x for x in self.old+self.new};reads=[]
        class Wmill:
            def get_job(_,jid):reads.append(jid);return jobs[jid]
        wrapper["_verify_prior_status_reconciliation"](Wmill(),self.request["identity"],self.request["authority"],c["continuation"])
        self.assertEqual(reads,proof["old_run_chain_ids"]+proof["new_status_chain_ids"])
        self.assertNotIn(self.record["job_id"],reads)
        self.assertNotIn(self.direct["job_id"],reads)
        forged=copy.deepcopy(c["continuation"]);forged["prior_host_sha256"]="0"*64
        forged["attempt_key"]=fingerprint({k:v for k,v in forged.items() if k!="attempt_key"})
        with self.assertRaises(ValueError):
            wrapper["_verify_prior_status_reconciliation"](Wmill(),self.request["identity"],self.request["authority"],forged)
        a=self.args();a[8]["raw_result"]=json.dumps(json.loads(a[8]["raw_result"]),sort_keys=True,separators=(",",":"))
        other=candidate_attempt(*a)
        self.assertEqual(c["continuation"],other["continuation"])
        self.assertEqual(c["wrapper_job_id"],other["wrapper_job_id"])
        self.assertNotEqual(c["proof"],other["proof"])
        # Existing v1 must not mistake this new status job for old STATUS0.
        with self.assertRaises(ValueError):
            prior_toolchain_refusal(self.stage,self.request,self.record,*self.observations(self.request,self.reservation["job_id"],refused=True))
    def test_standalone_wrapper_main_exact_one_new_run(self):
        from test_offmenu_toolchain_wrapper import Fake,job,ident
        w=runpy.run_path(str(Path(__file__).resolve().parent.parent/"windmill/offmenu_native_validation.py"))
        c=candidate_attempt(*self.args());new_mid=ident("v2-new-middle");new_inner=ident("v2-new-inner")
        args=w["prepare"]("run",self.request["identity"],c["operation_id"],self.request["authority"],c["continuation"])
        records={x["id"]:copy.deepcopy(x) for x in self.old+self.new}
        records[new_mid]=job(new_mid,SCRIPT,c["wrapper_job_id"],args,dict(version="project-checks/1",
            project="offmenu",transport=INNER,operation_id=c["operation_id"],host_job_id=c["host_job_id"],
            windmill_job_id=new_inner),CURRENT_HASHES)
        fake=Fake(records,new_mid)
        def call(parent):
            with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":parent}),patch.dict(sys.modules,{"wmill":fake}):
                return w["main"]("run",self.request["identity"],c["operation_id"],self.request["authority"],c["continuation"])
        with self.assertRaises(ValueError):call(self.request["wrapper_job_id"])
        self.assertEqual(fake.launches,[])
        self.assertEqual(call(c["wrapper_job_id"])["operation_id"],c["operation_id"])
        self.assertEqual(fake.launches,[(SCRIPT,args)])
        self.assertNotIn(self.record["job_id"],fake.reads)
        self.assertNotIn(self.direct["job_id"],fake.reads)
        # Replayed wrong or unverified chain must refuse before child call.
        fake.launches.clear();del fake.records[self.reservation["job_id"]]
        with self.assertRaises(RuntimeError):call(c["wrapper_job_id"])
        self.assertEqual(fake.launches,[])

    def test_no_wrong_reservation_or_old_status_replacement(self):
        for idx,key,val in [(2,"job_id",self.reservation["job_id"]),(4,"job_id",self.record["job_id"]),
                            (4,"action","run"),(5,"outcome","unsent"),(3,"helper_sha256","a"*64)]:
            a=self.args();a[idx][key]=val
            with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
    def test_no_direct_substitution_or_auth_mismatch(self):
        for idx,pos,key,val in [(6,0,"script_hash",CURRENT_HASHES[WRAPPER]),(6,1,"parent_job",None),
                                (6,2,"permissioned_as","u/other"),(7,1,"script_hash",OLD_HASHES[SCRIPT]),
                                (7,2,"parent_job",None),(7,2,"success",False),(7,2,"is_retry",True)]:
            a=self.args();a[idx][pos][key]=val
            with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
        for key,val in [("created_by","other"),("path",WRAPPER),("raw_result","{}"),
                        ("outcome","pending"),("job_id",self.reservation["job_id"])]:
            a=self.args();a[8][key]=val
            with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
        a=self.args();host=json.loads(a[8]["raw_result"]);host["output"]+=" "
        a[8]["raw_result"]=json.dumps(host)
        with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
        a=self.args();a[8]["raw_result"]='{"job_id":"duplicate",'+a[8]["raw_result"][1:]
        with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
        a=self.args();a[7]=[]
        with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
    def test_terminal_refusal_not_unknown_or_test_pass(self):
        for key,value in [("status","running"),("exit_code",1),("output_truncated",True)]:
            a=self.args();a[7][-1]["result"][key]=value
            a[7][0]["result"]["observed"][-1]=copy.deepcopy(a[7][-1])
            with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
        for key,value in [("status","passed"),("steps",[]),("required_node","v0")]:
            a=self.args();x=json.loads(a[7][-1]["result"]["output"]);x[key]=value
            a[7][-1]["result"]["output"]=json.dumps(x)
            a[7][0]["result"]["observed"][-1]=copy.deepcopy(a[7][-1])
            with self.assertRaises(ValueError):verify_reconciled_refusal(*a)
        a=self.args();a[6][-1]["args"]["action"]="status"
        with self.assertRaises(ValueError):verify_reconciled_refusal(*a)

if __name__=="__main__":unittest.main()
