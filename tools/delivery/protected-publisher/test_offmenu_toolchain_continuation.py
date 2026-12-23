"""Source-only exact known refusal recovery. All transports disposable."""
import copy,json,tempfile,unittest
from pathlib import Path
from offmenu_source_authority import OWNER,TEAM,PROJECT,URL
from offmenu_owner_flow import _reserve,validation_step,project_ordinary_stage,verify_toolchain_successor_receipt
from offmenu_validation import request_for,wrapper_args,WRAPPER,SCRIPT,INNER,COMMANDS,sha
from offmenu_toolchain_continuation import prior_toolchain_refusal,make_toolchain_successor,status0_id,successor_status_id,OLD_HASHES,HELPER_SHA,REPAIRED_PROJECT_CHECKS_HASH,REPAIRED_WRAPPER_HASH

class RefusedToolchain(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()));self.root.chmod(0o700)
        uid="aaaabbbb-cccc-4ddd-8eee-ffffffffffff";key="UIF-9001";branch="feature/uif-9001-fixture";run="run-"+"c"*16
        paths=["apps/web/src/fixture.js","tests/web/fixture.test.mjs"]
        auth=dict(owner_id=OWNER,issue_id=uid,team_id=TEAM,project_id=PROJECT,repository=URL,
                  public=True,ordinary_source=True,description_sha256="a"*64,paths=paths)
        stage=dict(issue_id=uid,identifier=key,repository=URL,route_key="offmenu",run_id=run,
                   branch=branch,base="a"*40,head="b"*40,tree="c"*40,paths=paths,stage="/fixture/offmenu/outgoing.git",handoff_sha256="d"*64)
        pinned=dict(issue_id=uid,identifier=key,branch_name=branch,route=dict(key="offmenu",team_id=TEAM,project_id=PROJECT,
            source_owner_id=OWNER,clone_url=URL,base_branch="develop",reviewer_profile="offmenu-reviewer",source_roots=["apps/web/src","tests/web"],
            owner_validation_root=str(self.root),staging_url=stage["stage"]),source_authority=auth,native_launch={"run_id":run})
        self.stage=project_ordinary_stage(stage,pinned,auth);self.request=request_for(self.stage);self.key=self.request["operation_key"]
        self.record=dict(operation_key=self.key,sequence=0,job_id=status0_id(self.key))
        self.gen=dict(helper_sha256=HELPER_SHA,script_hashes={WRAPPER:REPAIRED_WRAPPER_HASH,SCRIPT:REPAIRED_PROJECT_CHECKS_HASH,INNER:OLD_HASHES[INNER]},unit_source_review_sha256="f"*64)
        self.prior=self.observations(self.request,self.record["job_id"],refused=True)
        _reserve(self.root/f"offmenu-validation-{self.key}.json",self.request)
        _reserve(self.root/f"offmenu-validation-{self.key}-status-0.json",self.record)
    def observations(self,r,status_id,*,refused):
        rm="11111111-1111-4111-8111-111111111111";ri="22222222-2222-4222-8222-222222222222";sm="33333333-3333-4333-8333-333333333333";si="44444444-4444-4444-8444-444444444444"
        def wrapper(action,id,child):
            return dict(job_id=id,path=WRAPPER,status="success",args=wrapper_args(r,action),result=dict(version="offmenu-native-validation/1",operation_id=r["operation_id"],project_checks_job_id=child,action=action))
        def middle(action,id,child):
            return dict(job_id=id,path=SCRIPT,status="success",args=r[action],result=dict(version="project-checks/1",project="offmenu",transport=INNER,operation_id=r["operation_id"],host_job_id=r["host_job_id"],windmill_job_id=child))
        i=r["identity"];identity=dict(repository=i["repository"],branch=i["public_branch"],commit=i["head"],tree=i["tree"])
        if refused:body=dict(status="unavailable_toolchain",identity=identity,clean_checkout=True,required_node="v24.22.3",required_npm="11.19.1")
        else:body=dict(version="project-checks/1",status="passed",identity=identity,clean_checkout=True,
            base_checkout_verified_clean=True,target="test",production_deployed=False,environment=dict(node="v24.22.3",npm="11.19.1"),
            steps=[dict(argv=c,exit_code=0,timed_out=False,output_limit_exceeded=False,log_sha256="e"*64) for c in COMMANDS])
        inner=dict(job_id=si,path=INNER,status="success",args=dict(action="status",job_id=r["host_job_id"]),
            result=dict(unit="uif-foo-"+sha(r["host_job_id"].encode())+".service",job_id=r["host_job_id"],status="succeeded",exit_code=0,output_truncated=False,output=json.dumps(body)))
        return wrapper("run",r["wrapper_job_id"],rm),middle("run",rm,ri),wrapper("status",status_id,sm),middle("status",sm,si),inner
    def proof(self,prior=None):
        return prior_toolchain_refusal(self.stage,self.request,self.record,*(prior or self.prior))
    def test_exact_refusal_and_distinct_attempt(self):
        proof=self.proof();new=make_toolchain_successor(self.stage,proof,self.gen)
        self.assertEqual(new["identity"],self.request["identity"]);self.assertEqual(new["operation_key"],self.key)
        for k in ("operation_id","wrapper_job_id","host_job_id"):self.assertNotEqual(new[k],self.request[k])
        self.assertNotEqual(successor_status_id(new,0),self.record["job_id"])
        self.assertIn("continuation",wrapper_args(new,"run"))
        for field,value in (("required_node","v24.24.0"),("status","setup_failed"),("steps",[])):
            items=copy.deepcopy(self.prior);body=json.loads(items[-1]["result"]["output"]);body[field]=value;items[-1]["result"]["output"]=json.dumps(body)
            with self.assertRaises(ValueError):self.proof(items)
        items=copy.deepcopy(self.prior);items[-1]["result"]["output_truncated"]=True
        with self.assertRaises(ValueError):self.proof(items)
        with self.assertRaises(ValueError):make_toolchain_successor(self.stage,proof,dict(self.gen,script_hashes=OLD_HASHES))
    def test_missing_old_status_never_replays_and_lost_successor_never_replays(self):
        calls=[];self_outer=self
        class Transport:
            def get_prior_toolchain_job(_,id,*,path,parent=None):
                if id==self.record["job_id"]:raise RuntimeError("missing original status")
                return next(x for x in self.prior if x["job_id"]==id)
            def run_script(_,path,args,*,job_id):calls.append((args,job_id));raise TimeoutError("unknown effect")
            def get_job(_,id,*,path,parent=None):raise RuntimeError("unknown successor")
        def invoke(t):
            return validation_step(self.stage,self.root,t,policy_sha256="b"*64,capacity_policy_sha256="c"*64,implementation_actors=["author"],unit_identity={},toolchain_generation=self.gen)
        with self.assertRaises(RuntimeError):invoke(Transport())
        self.assertEqual(calls,[])
        t=Transport();t.get_prior_toolchain_job=lambda id,**k:next(x for x in self.prior if x["job_id"]==id)
        with self.assertRaises(TimeoutError):invoke(t)
        self.assertEqual(len(calls),1);self.assertNotEqual(calls[0][1],self.request["wrapper_job_id"])
        t.get_prior_toolchain_job=lambda *a,**k:self.fail("durable old proof must not reread")
        with self.assertRaises(RuntimeError):invoke(t)
        self.assertEqual(len(calls),1)
        self.assertEqual(json.loads((self.root/f"offmenu-validation-{self.key}.json").read_bytes()),self.request)
    def test_positive_successor_receipt_stays_same_logical_source_and_checks(self):
        calls=[];new=make_toolchain_successor(self.stage,self.proof(),self.gen)
        newobs=self.observations(new,successor_status_id(new,0),refused=False)
        class Transport:
            def get_prior_toolchain_job(_,id,**k):return next(x for x in self.prior if x["job_id"]==id)
            def get_job(_,id,**k):return next(x for x in newobs if x["job_id"]==id)
            def run_script(_,path,args,*,job_id):calls.append((args["action"],job_id));return job_id
        t=Transport()
        readback=dict(child_tree_gone=True,source_clone_after=dict(head=new["identity"]["head"],tree=new["identity"]["tree"],clean=True),
                      dependencies_sha256="a"*64,outputs={x:"b"*64 for x in new["identity"]["paths"]},cleanup=[],cleanup_identity_sha256="c"*64)
        def invoke():return validation_step(self.stage,self.root,t,policy_sha256="b"*64,capacity_policy_sha256="c"*64,
            implementation_actors=["author"],unit_identity={},toolchain_generation=self.gen,source_readback=lambda *a,**k:readback)
        self.assertIsNone(invoke());self.assertIsNone(invoke());v=invoke()
        self.assertEqual(v["operation_key"],self.key);self.assertEqual(v["status"],"succeeded")
        self.assertEqual(calls,[("run",new["wrapper_job_id"]),("status",successor_status_id(new,0))])
        self.assertEqual(invoke(),v)
        verify_toolchain_successor_receipt(self.stage,self.root,v,policy_sha256="b"*64,capacity_policy_sha256="c"*64,implementation_actors=["author"])
        with self.assertRaises(ValueError):verify_toolchain_successor_receipt(self.stage,self.root,dict(v,original_receipt_sha256="0"*64),policy_sha256="b"*64,capacity_policy_sha256="c"*64,implementation_actors=["author"])
