import copy
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
import offmenu_validation_profiles as p
import offmenu_profile_owner as o
import test_offmenu_validation_profiles as f

def fixtures(profile="python-affected"):
    test="tests/test_reference_adapters.py" if profile=="python-affected" else "tests/edge/locale-html.test.mjs"
    identity,authority,selection,trusted=f.fixture(profile,[test],[test])
    stage=dict(identity,identifier="UIF-9999",route_key="offmenu",handoff_sha256="f"*64,source_authority=authority)
    projection=p.project_profile_original(stage,authority)
    request=p.request_for_profile(stage,projection,selection,**trusted)
    return stage,request,trusted

def observations(request,action,status_id=None,host_status="succeeded"):
    from offmenu_validation import sha
    outer_id=request["wrapper_job_id"] if action=="run" else status_id
    middle_id=str(uuid4());inner_id=str(uuid4())
    outer=dict(path=p.WRAPPER,status="success",job_id=outer_id,args=p.wrapper_profile_args(request,action),
        result=dict(version="offmenu-native-validation/2",operation_id=request["operation_id"],operation_key=request["operation_key"],action=action,project_checks_job_id=middle_id))
    middle=dict(path=p.SCRIPT,status="success",job_id=middle_id,args=request[action],
        result=dict(version="project-checks/2",project="offmenu",transport=p.INNER,operation_id=request["operation_id"],operation_key=request["operation_key"],host_job_id=request["host_job_id"],windmill_job_id=inner_id))
    selection=request["selection"];orig=request["identity"]
    env=dict(profile=selection["profile"],environment_sha256=selection["environment_sha256"],runtime_proof_sha256="1"*64,dependencies_sha256="2"*64,network=["lo"],uid=1000,private_home=True,offline_artifacts=True)
    if selection["profile"]=="python-affected":env.update(python="Python 3.12.3",system_site_packages=False)
    else:env.update(node="v24.22.3",npm="11.19.1",lifecycle_scripts=False)
    steps=[dict(argv=a,exit_code=0,timed_out=False,output_limit_exceeded=False,log_sha256="3"*64) for a in request["commands"]]
    body=dict(version="project-checks/2",status="passed",target=p.PROFILE_TARGET,operation_key=request["operation_key"],profile_selection=selection,identity=dict(repository=p.REPO,branch=orig["public_branch"],commit=orig["head"],tree=orig["tree"]),clean_checkout=True,base_checkout_verified_clean=True,production_deployed=False,environment=env,steps=steps,setup_steps=[dict(argv=["fixed-setup"],exit_code=0,timed_out=False,output_limit_exceeded=False,log_sha256="8"*64)],runtime_receipt_sha256="9"*64)
    host=dict(unit="uif-foo-"+sha(request["host_job_id"].encode())+".service",job_id=request["host_job_id"],status=host_status,exit_code=0,output_truncated=False,output=body)
    inner=dict(path=p.INNER,status="success",job_id=inner_id,args=dict(action="status",job_id=request["host_job_id"]),result=host)
    readback=dict(dependencies_sha256=env["dependencies_sha256"],installed_dependency_sha256="a"*64,cleanup_identity_sha256="4"*64,runtime_proof_sha256=env["runtime_proof_sha256"],environment_observation_sha256=p.fingerprint(env),test_blob_sha1=selection["test_blob_sha1"],source_clone_after=dict(head=orig["head"],tree=orig["tree"],clean=True),child_tree_gone=True,cleanup={host["unit"]:{"Id":host["unit"],"MainPID":"0","ControlPID":"0","ActiveState":"inactive","SubState":"dead","Result":"success"}},outputs={path:"5"*64 for path in orig["paths"]})
    return outer,middle,inner,readback

class ProfileOwnerTests(unittest.TestCase):
    def test_exact_profile_contract_two_variants_and_distinct_v1(self):
        stage,request,trusted=fixtures()
        self.assertTrue(request["operation_id"].endswith("-v2"));self.assertLessEqual(len(request["operation_id"]),38)
        self.assertNotIn("commands",request["run"]["offmenu_profile"])
        self.assertEqual(p.verify_profile_child_wire(request["run"]["offmenu_profile"],**trusted)["operation_key"],request["operation_key"])
        self.assertEqual(request["run"]["target"],p.PROFILE_TARGET)
        self.assertNotEqual(request["operation_key"],p.fingerprint(dict(request["identity"],target="test")))
        for variant in p.PYTHON_ENVIRONMENTS:
            selection=dict(request["selection"],environment_sha256=variant)
            planned=p.request_for_profile(stage,request["authority"],selection,**dict(trusted,qualified_environment_sha256=variant))
            self.assertEqual(planned["selection"]["environment_sha256"],variant)
        self.assertEqual(len(p.PYTHON_ENVIRONMENTS),2)
        wrong=dict(request["selection"],environment_sha256="0"*64)
        with self.assertRaises(ValueError):p.request_for_profile(stage,request["authority"],wrong,**dict(trusted,qualified_environment_sha256="0"*64))
        for change in ("commands","target","script"):
            wire=copy.deepcopy(request["run"]["offmenu_profile"]);wire[change]=["anything"]
            with self.assertRaises(ValueError):p.verify_profile_child_wire(wire,**trusted)
        stage["source_authority"]=dict(stage["source_authority"],paths=["src/offmenu/refresh/reference_adapters.py"])
        with self.assertRaises(ValueError):p.project_profile_original(stage,request["authority"]["source_authority"])
    def test_profile_source_receipt_and_review_input_negatives(self):
        for profile in ("python-affected","edge-affected","edge-built-affected"):
            _,request,_=fixtures(profile);sid=o.status_uuid(request["operation_key"],0)
            outer,middle,inner,readback=observations(request,"status",sid)
            t=o.terminal_profile_readback(request,outer,middle,inner)
            receipt=o.profile_validation_receipt(request,t,readback,policy_sha256="6"*64,capacity_policy_sha256="7"*64,implementation_actors=["native:model"])
            review=o.profile_review_input(request,receipt)
            self.assertEqual(review["version"],"offmenu-post-validation/v2")
            self.assertEqual(review["validation_receipt_sha256"],p.fingerprint(receipt))
            self.assertEqual(review["profile_selection"],request["selection"])
            for field,value in (("profile_selection",{}),("target","test"),("production_deployed",True)):
                b=copy.deepcopy(inner);b["result"]["output"][field]=value
                with self.assertRaises(ValueError):o.terminal_profile_readback(request,outer,middle,b)
            for field,value in (("network",["lo","eth0"]),("private_home",False),("offline_artifacts",False),("environment_sha256","0"*64)):
                b=copy.deepcopy(inner);b["result"]["output"]["environment"][field]=value
                with self.assertRaises(ValueError):o.terminal_profile_readback(request,outer,middle,b)
            b=copy.deepcopy(inner);b["result"]["output"]["steps"][0]["argv"]=["bash","-c","anything"]
            with self.assertRaises(ValueError):o.terminal_profile_readback(request,outer,middle,b)
            for field,value in (("test_blob_sha1",{}),("child_tree_gone",False),("dependencies_sha256","0"*64),("outputs",{})):
                rb=dict(readback,**{field:value})
                with self.assertRaises(ValueError):o.profile_validation_receipt(request,t,rb,policy_sha256="6"*64,capacity_policy_sha256="7"*64,implementation_actors=["native:model"])
            with self.assertRaises(ValueError):o.profile_validation_receipt(request,t,readback,policy_sha256="6"*64,capacity_policy_sha256="7"*64,implementation_actors=[p.VALIDATOR])
    def test_exact_same_original_run_and_status_no_replay(self):
        _,request,_=fixtures()
        class Transport:
            def __init__(self):self.jobs={};self.calls=[];self.readbacks={}
            def run_script(self,path,args,job_id):
                self.calls.append((path,args,job_id));action=args["action"]
                if action=="run":outer,middle,inner,readback=observations(request,action)
                else:outer,middle,inner,readback=observations(request,action,job_id)
                self.jobs.update({x["job_id"]:x for x in (outer,middle,inner)})
                self.readbacks[inner["job_id"]]=readback
                return job_id
            def get_job(self,id,**kw):return self.jobs[id]
        transport=Transport()
        with tempfile.TemporaryDirectory() as d:
            args=dict(policy_sha256="6"*64,capacity_policy_sha256="7"*64,implementation_actors=["native:model"],
                      source_readback=lambda req,t:transport.readbacks[t["child_id"]])
            self.assertIsNone(o.validation_profile_step(request,d,transport,**args))
            self.assertIsNone(o.validation_profile_step(request,d,transport,**args))
            receipt=o.validation_profile_step(request,d,transport,**args);self.assertEqual(receipt["status"],"succeeded")
            self.assertEqual(o.validation_profile_step(request,d,transport,**args),receipt)
            self.assertEqual([x[1]["action"] for x in transport.calls],["run","status"])
            bad=copy.deepcopy(request);bad["commands"]=[["sh"]]
            with self.assertRaises(ValueError):o.validation_profile_step(bad,d,transport,**args)
        with tempfile.TemporaryDirectory() as d:
            class Lost(Transport):
                def run_script(self,*a,**k):self.calls.append("run");raise TimeoutError()
            lost=Lost()
            with self.assertRaises(TimeoutError):o.validation_profile_step(request,d,lost,**args)
            with self.assertRaises(KeyError):o.validation_profile_step(request,d,lost,**args)
            self.assertEqual(lost.calls,["run"])
if __name__=="__main__":unittest.main()
