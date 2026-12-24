"""Existing protected exact keyed effects; synthetic destination, real receiver."""
import runpy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from custody_receiver import Authority,Receiver

class ProfileDoneEffects(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.uid="11111111-1111-4111-8111-111111111111"
        self.identifier="UIF-999998"
        self.stage=dict(run_id="run-"+"1"*16,branch="feature/uif-999998-fixture",head="a"*40)
        self.merge="b"*40;self.key="c"*64;self.url="https://github.com/maldous/offmenu/pull/1"
        self.dest={"state":"In Review","links":set()};self.sends=[];self.allow=True
        self.auth=Authority(self.root,clock=lambda:0,boot_id="synthetic-fixture")
        self.receiver=Receiver(self.auth,self.auth.acquire("fixture-owner",eligible=True,ttl_seconds=30))
        m=runpy.run_path(str(Path(__file__).with_name("finish-document")))
        self.complete=m["_complete_offmenu_issue_effects"];self.g=self.complete.__globals__
        self.lose_attachment=False;self.lose_state=False
        def linear(query,**kw):
            self.assertEqual(kw,dict(id=self.uid,url=self.url))
            self.sends.append("attachment");self.dest["links"].add(self.url)
            if self.lose_attachment:raise TimeoutError("lost exact attachment response")
            return {"attachmentLinkGitHubPR":{"success":True}}
        def operator(path,**kw):
            self.assertEqual(path,"issues/"+self.identifier+"/state")
            self.assertEqual(kw,dict(data={"state":"Done"},method="PATCH"))
            self.sends.append("Done");self.dest["state"]="Done"
            if self.lose_state:raise TimeoutError("lost exact state response")
        self.enterContext(patch.dict(self.g,linear=linear,operator=operator))
    def authority(self):
        if not self.allow:raise ValueError("changed original")
    def current(self):return dict(state=self.dest["state"],links=set(self.dest["links"]))
    def op(self,action,target):
        return ("offmenu-linear",self.uid,self.stage["run_id"],self.stage["branch"],self.stage["head"],self.merge,action,target)
    def settle(self,*,readback_only=False):
        return self.complete(uid=self.uid,identifier=self.identifier,stage=self.stage,key=self.key,
            merge=self.merge,url=self.url,current=self.current,authority=self.authority,receiver=self.receiver,readback_only=readback_only)
    def test_lost_attachment_and_done_reconcile_once_without_replay(self):
        self.lose_attachment=True
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.receiver.inspect(self.op("attachment",self.url)),"sending")
        self.assertEqual(self.sends,["attachment"])
        self.lose_state=True
        with self.assertRaises(TimeoutError):self.settle()
        self.assertEqual(self.receiver.inspect(self.op("attachment",self.url)),"settled")
        self.assertEqual(self.receiver.inspect(self.op("state","Done")),"sending")
        self.assertEqual(self.sends,["attachment","Done"])
        self.assertEqual(self.settle(readback_only=True),{"success":True})
        self.assertEqual(self.receiver.inspect(self.op("state","Done")),"settled")
        self.assertEqual(self.settle(readback_only=True),{"success":True})
        self.assertEqual(self.sends,["attachment","Done"])
    def test_readback_only_and_changed_authority_never_send(self):
        with self.assertRaises((ValueError,SystemExit)):self.settle(readback_only=True)
        self.assertEqual(self.sends,[])
        self.allow=False
        with self.assertRaises(ValueError):self.settle()
        self.assertEqual(self.sends,[])
        self.assertIsNone(self.receiver.inspect(self.op("attachment",self.url)))
        self.assertIsNone(self.receiver.inspect(self.op("state","Done")))

if __name__=="__main__":unittest.main()
