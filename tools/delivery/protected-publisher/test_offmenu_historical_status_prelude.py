"""Historical diagnostic status observation, never a stale-source RUN."""
import copy
import unittest
from unittest.mock import patch
from test_offmenu_status_owner import OwnerStatus
from offmenu_owner_flow import begin_ordinary_validation,observe_historical_status_before_prepare,_reserve
from offmenu_status_owner import owner_observation_path

class HistoricalStatusPrelude(OwnerStatus):
    def setUp(self):
        super().setUp()
        self.receipts=self.root/"pr-receipts";self.receipts.mkdir(mode=0o700)
        i=self.request["identity"];pr=dict(pr=358,base=i["base"],head=i["head"],tree=i["tree"],
             paths=i["paths"],public_branch=i["public_branch"],branch=i["public_branch"],issue=self.stage["identifier"],
             awaiting_offmenu_validation=True)
        self.prepared=self.root/f"offmenu-prepared-{self.key}.json"
        self.prepared_doc=dict(operation_key=self.key,original=i,authority=self.request["authority"],pr=pr)
        _reserve(self.prepared,self.prepared_doc)
        binding=[i["run_id"],i["head"],i["branch"]]
        self.numbered=self.receipts/"358.json";self.create=self.receipts/f'create-{i["head"]}.json'
        _reserve(self.numbered,dict(binding=binding,node="fixture",owner=1,base=i["base"],head=i["head"],tree=i["tree"]))
        _reserve(self.create,dict(binding=binding,owner=1,base=i["base"],tree=i["tree"],repository="maldous/offmenu",title="fixture",body="fixture"))
        self.publisher=dict(REPO="maldous/offmenu",PUBLIC_SELECTOR="offmenu",ALLOW_REBASE=False,RECEIPTS=self.receipts)
        self.calls=[];self.checks=[]
        test=self
        class Transport:
            def get_reconciliation_parent(_,request,reservation,*,action):
                test.calls.append(("read",action))
                return test.old[:2] if action=="run" else test.new
            def run_script(_,path,args,*,job_id):test.calls.append((args["action"],job_id));return job_id
        self.validator=Transport()

    def begin(self,generation):
        with patch("offmenu_owner_flow.project_ordinary_stage",return_value=self.stage),              patch("offmenu_owner_flow.prepare_original_pr",side_effect=ValueError("OffMenu original source PR not retained")) as prepare:
            try:
                result=begin_ordinary_validation(self.stage,{"route":{"owner_validation_root":str(self.root)}},{},
                    self.root,self.validator,self.publisher,check_scope=lambda:self.checks.append(True),
                    linear_read=lambda *a:None,receiver=object(),policy_sha256="a"*64,capacity_policy_sha256="b"*64,
                    implementation_actors=["author"],unit_identity={},toolchain_generation=generation)
                return result,prepare.call_count
            except ValueError as exc:
                return str(exc),prepare.call_count

    def test_moving_base_never_blocks_historical_status_observation(self):
        _reserve(self.owner_file,self.owner_record)
        first,prepares=self.begin(self.observation_generation)
        self.assertEqual(first["status"],"historical-validation-status-pending");self.assertEqual(prepares,0)
        second,prepares=self.begin(self.observation_generation)
        self.assertEqual(second["status"],"historical-no-test-refusal-reconciled");self.assertEqual(prepares,0)
        self.assertEqual([c for c in self.calls if c[0]!="read"],[("status",self.reservation["job_id"])])
        self.assertEqual(len(self.checks),2)
        # Once future wrapper source is actually enrolled, current canonical
        # source preparation is still required before even one new RUN.
        error,prepares=self.begin(self.future)
        self.assertEqual(error,"OffMenu original source PR not retained");self.assertEqual(prepares,1)
        self.assertEqual([c for c in self.calls if c[0]!="read"],[("status",self.reservation["job_id"])])
        self.assertEqual(len(self.checks),3)

    def test_scan_local_retained_refusal_never_calls_scope_or_transport(self):
        _reserve(self.owner_file,self.owner_record)
        self.begin(self.observation_generation);self.begin(self.observation_generation)
        before=(list(self.calls),list(self.checks))
        def scan(generation):
            return observe_historical_status_before_prepare(self.stage,self.root,None,self.publisher,
                check_scope=None,toolchain_generation=generation,local_observation_only=True)
        result=scan(self.observation_generation)
        self.assertEqual(result["status"],"historical-no-test-refusal-reconciled")
        self.assertIsNone(scan(self.future))
        self.assertEqual((self.calls,self.checks),before)
        positive=self.root/f"offmenu-validation-{self.key}.receipt.json"
        _reserve(positive,{})
        self.assertIsNone(scan(self.observation_generation));positive.unlink()
        _reserve(self.receipts/"merge-358.json",dict(phase="reserved"))
        with self.assertRaises(ValueError):scan(self.observation_generation)
        self.assertEqual((self.calls,self.checks),before)

    def test_scan_no_proof_cannot_send_or_reserve(self):
        _reserve(self.owner_file,self.owner_record)
        result=observe_historical_status_before_prepare(self.stage,self.root,None,self.publisher,
            check_scope=None,toolchain_generation=self.observation_generation,local_observation_only=True)
        self.assertIsNone(result);self.assertEqual(self.calls,[]);self.assertEqual(self.checks,[])

    def test_ordinary_without_historical_evidence_unchanged(self):
        error,prepares=self.begin(self.observation_generation)
        self.assertEqual((error,prepares),("OffMenu original source PR not retained",1))
        self.assertEqual(self.calls,[])

    def test_tampered_numbered_or_prepared_or_merge_never_status(self):
        _reserve(self.owner_file,self.owner_record)
        for path,key,value in ((self.numbered,"head","f"*40),(self.create,"base","f"*40),
                               (self.prepared,"operation_key","0"*64)):
            saved=path.read_bytes();doc=__import__("json").loads(saved);doc[key]=value
            path.write_text(__import__("json").dumps(doc))
            result,prepares=self.begin(self.observation_generation)
            self.assertIsInstance(result,str);self.assertEqual(prepares,0);self.assertEqual(self.calls,[])
            path.write_bytes(saved)
        _reserve(self.receipts/"merge-358.json",dict(phase="reserved"))
        result,prepares=self.begin(self.observation_generation)
        self.assertIn("merge effect requires reconciliation",result);self.assertEqual(prepares,0);self.assertEqual(self.calls,[])

if __name__=="__main__":unittest.main()
