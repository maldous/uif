"""Source-only integration tests, disposable receipts and fake opener only."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
from offmenu_profile_selection import build_profile_reservation,selection_name,raw_json
from offmenu_validation import _record
from offmenu_validation_profiles import WRAPPER,SCRIPT,INNER,wrapper_profile_args
from offmenu_profile_owner import status_uuid
from offmenu_profile_transport import ProfileTransport
from offmenu_profile_dispatch import continue_profile_original,is_nonweb_original,ensure_profile_selection
from test_offmenu_profile_owner import fixtures,observations
from test_offmenu_profile_selection import ProfileSelection
from test_offmenu_windmill_transport import Opener
from offmenu_windmill_transport import Transport,ORIGIN

class ProfileDispatchJoin(unittest.TestCase):
    def test_transport_exact_original_and_child_readback(self):
        _,req,_=fixtures();key=req["operation_key"];rid=req["wrapper_job_id"]
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);root.chmod(0o700)
            hashes={WRAPPER:"a"*16,SCRIPT:"b"*16,INNER:"c"*16}
            op=Opener(rid.encode(),201)
            t=ProfileTransport("synthetic-token",request=req,root=root,script_hashes=hashes,opener=op)
            with self.assertRaises(FileNotFoundError):t.run_script(WRAPPER,wrapper_profile_args(req,"run"),job_id=rid)
            self.assertEqual(op.calls,[])
            _record(root/("offmenu-validation-"+key+".json"),req)
            with self.assertRaises(ValueError):t.run_script(WRAPPER,dict(wrapper_profile_args(req,"run"),operation_id="wrong"),job_id=rid)
            self.assertEqual(t.run_script(WRAPPER,wrapper_profile_args(req,"run"),job_id=rid),rid)
            outer,mid,_,_=observations(req,"run")
            def row(o,parent=None):
                return dict(type="CompletedJob",id=o["job_id"],script_path=o["path"],script_hash=hashes[o["path"]],
                            job_kind="script",permissioned_as="u/admin",parent_job=parent,success=True,canceled=False,
                            is_skipped=False,args=o["args"],result=o["result"])
            raw=row(outer);raw["result"]["observed"]=[row(mid,rid)]
            op.body=json.dumps(raw).encode();op.status=200
            self.assertEqual(t.get_job(rid,path=WRAPPER)["status"],"success")
            self.assertEqual(t.get_job(mid["job_id"],path=SCRIPT,parent=rid)["args"],req["run"])
            self.assertEqual(len(op.calls),2)
            self.assertEqual(op.calls[1][0].full_url,ORIGIN+"/jobs_u/get/"+rid+"?no_logs=true&no_code=true")
            with self.assertRaises(ValueError):t.get_job(status_uuid(key,0),path=WRAPPER)
            with self.assertRaises(ValueError):t.get_job(mid["job_id"],path=SCRIPT,parent=status_uuid(key,0))
            old=copy.deepcopy(hashes);old[SCRIPT]="d"*16
            foreign=ProfileTransport("synthetic-token",request=req,root=root,script_hashes=old,opener=op)
            with self.assertRaises(ValueError):foreign.get_job(rid,path=WRAPPER)
            with self.assertRaises(ValueError):Transport("synthetic-token",script_hashes=hashes,opener=op)

    def test_no_authority_or_index_means_no_profile_effect(self):
        f=ProfileSelection();self.addCleanup(f.doCleanups)
        root,s,p,en,a,req,_,_=f.make()
        run={"runID":s["run_id"]}
        kwargs=dict(receiver=object(),publisher={},read_fresh_authority=lambda:a,check_scope=lambda:None,
                    linear_read=None,read_history=lambda:[],read_verdict=None,git=None)
        self.assertTrue(is_nonweb_original(p))
        bad=copy.deepcopy(p);bad["route"].pop("owner_profile_config_sha256")
        with patch("offmenu_profile_dispatch.load_profile_enrollment") as load:
            with self.assertRaises(ValueError):
                continue_profile_original(root,{"Identifier":s["identifier"],"State":"In Review"},run,s,bad,**kwargs)
            load.assert_not_called()
        with patch("offmenu_profile_dispatch.load_profile_enrollment",return_value=(en,{})),patch("offmenu_profile_dispatch.ProfileTransport.from_owner_file") as transport,patch("offmenu_profile_dispatch.begin_profile_original") as begin:
            result=continue_profile_original(root,{"Identifier":s["identifier"],"State":"In Review"},run,s,p,**kwargs)
            self.assertEqual(result["status"],"awaiting-existing-owner-profile-selection")
            transport.assert_not_called();begin.assert_not_called()

    def test_adopted_owner_producer_reserves_once_under_existing_receiver(self):
        f=ProfileSelection();self.addCleanup(f.doCleanups)
        root,s,p,en,a,req,kw,_=f.make()
        planned=build_profile_reservation(s,p,a,en,owner_selected_profile="python-affected",**kw)
        calls=[]
        class Receiver:
            @contextmanager
            def egress(self,*,authorize):
                calls.append("guard");authorize();yield
        item={"Identifier":s["identifier"],"Description":"reviewed synthetic owner scope"}
        kwargs=dict(receiver=Receiver(),read_fresh_authority=lambda:a,check_scope=lambda:calls.append("current"))
        index=root/selection_name(s["issue_id"],s["run_id"],s["head"])
        with patch("offmenu_profile_dispatch.prepare_reviewed_profile_reservation",return_value=planned) as producer,patch("offmenu_profile_dispatch.load_profile_enrollment",return_value=(en,{})):
            self.assertTrue(ensure_profile_selection(root,item,s,p,en,{},a,**kwargs))
            self.assertEqual(index.read_bytes(),raw_json(planned[1]))
            self.assertEqual(calls,["guard","current"])
            self.assertEqual(producer.call_count,2)
            self.assertTrue(ensure_profile_selection(root,item,s,p,en,{},a,**kwargs))
            self.assertEqual(producer.call_count,2)
            self.assertEqual(calls,["guard","current"])
            self.assertFalse((root/("offmenu-validation-"+req["operation_key"]+".json")).exists())
        index.unlink()
        calls.clear()
        with patch("offmenu_profile_dispatch.prepare_reviewed_profile_reservation",side_effect=[planned,None]),patch("offmenu_profile_dispatch.load_profile_enrollment",return_value=(en,{})):
            with self.assertRaises(ValueError):ensure_profile_selection(root,item,s,p,en,{},a,**kwargs)
            self.assertFalse(index.exists())
        # An unadopted/ambiguous policy still leaves the preexisting explicit
        # owner selection path available, without touching the effect lock.
        calls.clear()
        with patch("offmenu_profile_dispatch.prepare_reviewed_profile_reservation",return_value=None):
            self.assertFalse(ensure_profile_selection(root,item,s,p,en,{},a,**kwargs))
            self.assertEqual(calls,[])

if __name__=="__main__":unittest.main()
