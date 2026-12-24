"""Disconnected composition test. No actual root receipt synthesis or read."""
import copy,hashlib,importlib.util,json,os,sys,unittest
from pathlib import Path
from unittest.mock import patch
from offmenu_profile_intake_binding import verify_profile_intake_projection,ROOT_INTAKE_PROJECTION,ROOT_INTAKE_READBACK_JOB_ID
from test_offmenu_toolchain_wrapper import Fake,job,ident,w
from test_offmenu_profile_owner import fixtures

path=Path(__file__).resolve().parents[1]/"windmill/offmenu_nonweb_root_intake_verify.py"
spec=importlib.util.spec_from_file_location("root_intake_fixture",path)
root=importlib.util.module_from_spec(spec);spec.loader.exec_module(root)

class Composition(unittest.TestCase):
    def test_synthetic_receipt_shape_not_actual_receipt(self):
        expected=dict(version="synthetic",artifact_count=1,bytes=1,retained_verified_files=0,new_files=1)
        row=dict(relative_path="offmenu-nonweb-artifact-lock.json",size=1,sha256="1"*64,uid=0,gid=0,mode="0600")
        raw=json.dumps(dict(expected,actual_roster=[row])).encode();pin=hashlib.sha256(raw).hexdigest()
        self.assertEqual(root.decode_receipt(raw,pin,expected)["actual_roster"],[row])
        with self.assertRaises(ValueError):root.decode_receipt(raw,root.RECEIPT_SHA256,root.EXPECTED)
        for k,bad in (("mode","0644"),("uid",1000),("relative_path","../escape"),("size",2)):
            altered=json.dumps(dict(expected,actual_roster=[dict(row,**{k:bad})])).encode()
            with self.assertRaises(ValueError):root.decode_receipt(altered,hashlib.sha256(altered).hexdigest(),expected)

    def test_projection_bound_to_independent_owner_review(self):
        # This is a synthetic projection only, explicitly not actual receipt
        # bytes or actual authenticated root verification.
        raw=json.dumps(ROOT_INTAKE_PROJECTION,sort_keys=True,separators=(",",":")).encode()+b"\n"
        keys=("artifact_intake_receipt_sha256","qualification_manifest_sha256","artifact_lock_sha256",
              "host_profile_source_sha256","runtime_source_sha256")
        cfg={k:ROOT_INTAKE_PROJECTION[k] for k in keys}
        reviewed=dict(cfg,root_intake_verification_sha256=hashlib.sha256(raw).hexdigest(),root_intake_readback_job_id=ROOT_INTAKE_READBACK_JOB_ID)
        self.assertEqual(verify_profile_intake_projection(cfg,raw,independently_reviewed_unit=reviewed),root.RECEIPT_SHA256)
        for unit in ({},dict(reviewed,root_intake_verification_sha256="0"*64),dict(reviewed,artifact_intake_receipt_sha256="0"*64)):
            with self.assertRaises(ValueError):verify_profile_intake_projection(cfg,raw,independently_reviewed_unit=unit)
        with self.assertRaises(ValueError):verify_profile_intake_projection(cfg,raw+b" ",independently_reviewed_unit=reviewed)
        changed=raw+b" "
        with self.assertRaises(ValueError):verify_profile_intake_projection(cfg,changed,independently_reviewed_unit=dict(reviewed,root_intake_verification_sha256=hashlib.sha256(changed).hexdigest()))
        with self.assertRaises(ValueError):verify_profile_intake_projection(cfg,raw,independently_reviewed_unit=dict(reviewed,root_intake_readback_job_id="unknown"))

    def test_actual_helper_assignment_and_dormant_negative_paired_mock(self):
        for profile in ("python-affected","edge-affected","edge-built-affected"):
            for action in ("run","status"):
                with self.subTest(profile=profile,action=action):
                    _,req,_=fixtures(profile);original=req["identity"];selection=req["selection"];authority=req["authority"]
                    parent=req["wrapper_job_id"] if action=="run" else ident(profile+"-status")
                    middle=ident(profile+action+"-mid");inner=ident(profile+action+"-inner");op=req["operation_id"]
                    hashes={w.PROFILE_SCRIPT:"0072760779a36d6b",w.INNER:w.CHILD_HASHES[w.INNER]}
                    mapped=dict(version="project-checks/2",project="offmenu",transport=w.INNER,operation_id=op,
                                operation_key=req["operation_key"],host_job_id=req["host_job_id"],windmill_job_id=inner)
                    records={middle:job(middle,w.PROFILE_SCRIPT,parent,req[action],mapped,hashes),
                        inner:job(inner,w.INNER,middle,dict(action="status",job_id=req["host_job_id"]),dict(job_id=req["host_job_id"]),hashes)}
                    fake=Fake(records,middle)
                    def call():return w.main(action,original,op,authority,profile_selection=selection)
                    with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":parent}),patch.dict(sys.modules,{"wmill":fake}):
                        self.assertEqual(w.PROFILE_CHILD_HASHES,hashes)
                        # Actual assigned ID is fixed; simulate the prior dormant
                        # template only for the isolated negative (never deploy).
                        with patch.object(w,"PROFILE_CHILD_HASHES",{w.PROFILE_SCRIPT:None,w.INNER:hashes[w.INNER]}):
                            with self.assertRaises(ValueError):call()
                        self.assertEqual(fake.launches,[])
                        result=call();self.assertEqual(result["version"],"offmenu-native-validation/2")
                        self.assertEqual(fake.launches,[(w.PROFILE_SCRIPT,req[action])])
                        self.assertEqual(fake.reads,[middle] if action=="run" else [middle,inner])
                        with self.assertRaises(ValueError):w.main(action,original,op,authority,continuation={},profile_selection=selection)

if __name__=="__main__":unittest.main()
