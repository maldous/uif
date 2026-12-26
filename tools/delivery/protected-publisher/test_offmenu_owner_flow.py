"""Offline owner continuation: original run/status IDs, actual receipt chain."""
import copy
import json
import unittest
from unittest.mock import patch
from offmenu_validation import WRAPPER,SCRIPT,INNER
from offmenu_owner_flow import validation_step,review_stage_input,_status_id
from test_offmenu_validation import Fixture


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.fixture=Fixture();self.fixture.generic=getattr(self,"generic",False);self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        f=self.fixture
        self.stage=f.stage;self.root=f.receipts;self.req=f.request
        self.calls=[];self.running=True
        self.unit=f.unit_identity(f.readback()[0])
        self.kw=dict(policy_sha256="a"*64,capacity_policy_sha256="b"*64,
            implementation_actors=["fixture-author"],unit_identity=self.unit,
            source_readback=lambda request,terminal,**kw:f.readback()[1])
        self.original_middle="cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        self.status_middle=f.outer_id;self.inner=f.child_id
        self.original_result=dict(version="project-checks/1",project="offmenu",transport=INNER,
            operation_id=self.req["operation_id"],host_job_id=self.req["host_job_id"],windmill_job_id=self.inner)
        self.jobs={}
        self.lose=False
        test=self
        class Transport:
            def run_script(_,path,args,*,job_id=None):
                test.calls.append((path,args["action"],job_id))
                if test.lose:raise TimeoutError("synthetic lost acknowledgement")
                child=test.original_middle if args["action"]=="run" else test.status_middle
                test.jobs[job_id]=dict(job_id=job_id,status="success",args=args,
                    result=dict(version="offmenu-native-validation/1",operation_id=test.req["operation_id"],
                        project_checks_job_id=child,action=args["action"]))
                return job_id
            def get_job(_,job_id,*,path,parent=None):
                if path==WRAPPER:
                    job=test.jobs[job_id];return dict(job,path=WRAPPER)
                if path==SCRIPT:
                    action="run" if job_id==test.original_middle else "status"
                    return dict(job_id=job_id,path=SCRIPT,status="success",args=test.req[action],result=test.original_result)
                assert path==INNER
                body=copy.deepcopy(f.child["run"]);body["args"]=json.loads(body["args"])
                body["result"]=json.loads(body["result"])
                if test.running:body["result"]["status"]="running"
                return body
        self.transport=Transport()

    def run_once(self):return validation_step(self.stage,self.root,self.transport,**self.kw)

    def test_running_status_then_verified_receipt(self):
        self.assertIsNone(self.run_once()) # reserve original run, one submit
        self.assertIsNone(self.run_once()) # reserve first status
        self.assertIsNone(self.run_once()) # first status explicitly running
        self.assertIsNone(self.run_once()) # reserve second status
        self.running=False
        v=self.run_once();self.assertEqual(v["status"],"succeeded")
        self.assertEqual(v,self.run_once()) # retained actual receipt, no further jobs
        key=self.req["operation_key"]
        self.assertEqual(self.calls,[(WRAPPER,"run",self.req["wrapper_job_id"]),
           (WRAPPER,"status",_status_id(key,0)),(WRAPPER,"status",_status_id(key,1))])
        visible=review_stage_input(self.stage,v)
        self.assertEqual(visible["validation_receipt_sha256"],visible["validation_input"]["validation_receipt_sha256"])

    def test_retained_legacy_operation_status_only(self):
        from offmenu_validation import request_for,_record,wrapper_args
        fresh=self.req
        op=self.stage["identifier"].lower()+"-"+self.stage["head"][:12]+"-"+fresh["operation_key"][:12]+"-test"
        self.req=request_for(self.stage,retained_operation_id=op)
        self.assertGreater(len(op),38)
        self.assertEqual(self.req["operation_key"],fresh["operation_key"])
        self.original_result.update(operation_id=op,host_job_id=self.req["host_job_id"])
        _record(self.root/f"offmenu-validation-{fresh['operation_key']}.json",self.req)
        self.jobs[self.req["wrapper_job_id"]]=dict(job_id=self.req["wrapper_job_id"],status="success",
            args=wrapper_args(self.req,"run"),result=dict(version="offmenu-native-validation/1",
                 operation_id=op,project_checks_job_id=self.original_middle,action="run"))
        self.assertIsNone(self.run_once())
        self.assertEqual(self.calls,[(WRAPPER,"status",_status_id(fresh["operation_key"],0))])
        from offmenu_validation import _retained
        self.assertEqual(_retained(self.root/f"offmenu-validation-{fresh['operation_key']}.json"),self.req)

    def test_lost_run_never_reissued(self):
        self.lose=True
        with self.assertRaises(TimeoutError):self.run_once()
        for _ in range(2):
            with self.assertRaises(KeyError):self.run_once()
        self.assertEqual(len(self.calls),1)

    def test_lost_status_never_reissued(self):
        self.run_once()
        self.lose=True
        with self.assertRaises(TimeoutError):self.run_once()
        for _ in range(2):
            with self.assertRaises(KeyError):self.run_once()
        self.assertEqual(len(self.calls),2)

class GenericFlowTest(FlowTest):
    generic=True

    def test_existing_pre_review_entrypoint_exact_pr_then_validator(self):
        from offmenu_owner_flow import begin_ordinary_validation
        from offmenu_source_authority import OWNER,TEAM,PROJECT,URL
        stage=copy.deepcopy(self.stage);stage.pop("owner_source_projection")
        stage["repository"]=URL;stage.pop("public_branch")
        authority=self.stage["owner_source_projection"]["source_authority"]
        original=dict(issue_id=stage["issue_id"],identifier=stage["identifier"],branch_name=stage["branch"],
              route=dict(key="offmenu",team_id=TEAM,project_id=PROJECT,source_owner_id=OWNER,clone_url=URL,
                   base_branch="develop",reviewer_profile="offmenu-reviewer",source_roots=["apps/web/src","tests/web"],
                   owner_validation_root=str(self.root),staging_url=stage["stage"]),source_authority=authority,
              native_launch={"run_id":stage["run_id"]})
        pr={"pr":17,"base":stage["base"],"head":stage["head"],"tree":stage["tree"],"paths":stage["paths"],
            "public_branch":self.stage["public_branch"],"awaiting_offmenu_validation":True,"branch":self.stage["public_branch"],"issue":stage["identifier"]}
        with patch("offmenu_owner_flow.prepare_original_pr",return_value=pr) as prepare:
            def step():return begin_ordinary_validation(stage,original,authority,self.root,self.transport,{},
                        check_scope=None,linear_read=None,receiver=None,**self.kw)
            self.assertEqual(step()["status"],"validation-pending")
            self.assertEqual(step()["status"],"validation-pending")
            self.running=False
            result=step();self.assertEqual(result["status"],"awaiting-independent-review")
            self.assertEqual(result["stage"],self.stage)
            self.assertEqual(result["validation"]["status"],"succeeded")
            self.assertEqual(prepare.call_count,3)
            self.assertEqual(len(self.calls),2)
            saved=json.loads((self.root/("offmenu-prepared-"+self.req["operation_key"]+".json")).read_bytes())
            self.assertEqual(saved["pr"],pr);self.assertEqual(saved["authority"],self.req["authority"])
            with self.assertRaises(ValueError):begin_ordinary_validation(stage,original,authority,self.root/"foreign",self.transport,{},
                           check_scope=None,linear_read=None,receiver=None,**self.kw)
            self.assertEqual(prepare.call_count,3)

    def test_generic_original_projection_retained_but_not_exposed_to_model(self):
        from offmenu_source_authority import IDENTITY,fingerprint
        self.assertEqual(set(self.req["identity"]),set(IDENTITY))
        self.assertEqual(self.req["operation_key"],fingerprint(dict(self.req["identity"],target="test")))
        self.run_once();self.run_once();self.running=False
        receipt=self.run_once();self.assertEqual(receipt["status"],"succeeded")
        visible=review_stage_input(self.stage,receipt)["validation_input"]
        self.assertEqual(visible["original"],self.req["identity"])
        self.assertNotIn("source_authority",json.dumps(visible))
        self.assertEqual(self.jobs[self.req["wrapper_job_id"]]["args"]["authority"],self.stage["owner_source_projection"])
        reservation=json.loads((self.root/("offmenu-validation-"+self.req["operation_key"]+".json")).read_bytes())
        self.assertEqual(reservation["authority"],self.stage["owner_source_projection"])
        altered=copy.deepcopy(self.stage);altered["owner_source_projection"]["source_authority_sha256"]="0"*64
        with self.assertRaises(ValueError):validation_step(altered,self.root,self.transport,**self.kw)

if __name__=="__main__":unittest.main()

class SettlementTest(unittest.TestCase):
    def test_material_never_synthesizes_full_issue_acceptance(self):
        import tempfile
        from pathlib import Path
        from test_offmenu_review_receipt import ReviewTest
        from test_offmenu_fixture_scope import SCOPE
        from offmenu_owner_flow import settle_reviewed_original
        s,v,h,p,verdict=ReviewTest().setup_original(next(iter(SCOPE)))
        material=dict(implementation_actors=["native:author"],policy_adoption={"actual":"fixture"},
                      github={"number":1})
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch("offmenu_owner_flow.original_observation",return_value={"github":{"head":s["head"],"base":s["base"]}}),patch("offmenu_owner_flow.run_owner") as owner:
                owner.return_value="fixture-incumbent-controller"
                args=dict(api=None,linear_read=None,complete_issue=None,receiver=None)
                self.assertEqual(settle_reviewed_original({"claimRoot":str(root)},s,material,v,h,p,json.dumps(verdict).encode(),**args),
                                 "fixture-incumbent-controller")
                record=json.loads(next(root.glob("offmenu-reviewed-*.json")).read_bytes())
                self.assertNotIn("full_issue_acceptance",record)
                self.assertEqual(record["validation"],v)
                self.assertEqual(record["review"]["verdict"],"accept")
                self.assertEqual(owner.call_count,1)
                with self.assertRaises(ValueError):
                    settle_reviewed_original({"claimRoot":str(root)},s,dict(material,validation=v),v,h,p,json.dumps(verdict).encode(),**args)
                self.assertEqual(owner.call_count,1)
