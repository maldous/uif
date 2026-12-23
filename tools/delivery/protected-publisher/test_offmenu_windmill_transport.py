"""Fixture for exact Windmill v1.850.0 REST shape, no network."""
import json
import unittest
from offmenu_windmill_transport import Transport, ORIGIN, SCOPES
from offmenu_validation import WRAPPER, SCRIPT, INNER

UID="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CHILD="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
HASHES={WRAPPER:"approved-wrapper",SCRIPT:"approved-project-check",INNER:"approved-root"}
ARGS=dict(action="run",original={"synthetic":True},operation_id="fixture")

class Response:
    def __init__(self,body,status):self.body=body;self.status=status
    def read(self,n):return self.body[:n]
    def __enter__(self):return self
    def __exit__(self,*args):pass

class Opener:
    def __init__(self,body,status=200):self.body=body;self.status=status;self.calls=[]
    def open(self,req,timeout):
        self.calls.append((req,timeout))
        return Response(self.body,self.status)

class TestTransport(unittest.TestCase):
    def test_exact_submit(self):
        o=Opener(UID.encode(),201);t=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
        self.assertEqual(t.run_script(WRAPPER,ARGS,job_id=UID),UID)
        req,timeout=o.calls[0]
        self.assertEqual(req.full_url,ORIGIN+"/jobs/run/p/"+WRAPPER+"?job_id="+UID)
        self.assertEqual(req.method,"POST");self.assertEqual(json.loads(req.data),ARGS)
        self.assertEqual(req.get_header("Authorization"),"Bearer fixture-not-real")
        self.assertEqual(SCOPES,("jobs:run:scripts:"+WRAPPER,"jobs:read:"+WRAPPER))
        for path,args,id in [(SCRIPT,ARGS,UID),(WRAPPER,ARGS,None),(WRAPPER,dict(ARGS,action="status"),"bad")]:
            with self.assertRaises(ValueError):t.run_script(path,args,job_id=id)
        self.assertEqual(len(o.calls),1)

    def test_duplicate_denial_not_retry(self):
        o=Opener(b"untrusted server error",400);t=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
        with self.assertRaisesRegex(RuntimeError,"reconcile only"):t.run_script(WRAPPER,ARGS,job_id=UID)
        self.assertEqual(len(o.calls),1)

    def test_exact_descendant_readback(self):
        body=dict(type="CompletedJob",id=CHILD,script_path=SCRIPT,script_hash=HASHES[SCRIPT],job_kind="script",
                  permissioned_as="u/admin",parent_job=UID,success=True,canceled=False,
                  is_skipped=False,args={"fixture":1},result={"fixture":2})
        o=Opener(json.dumps(body).encode());t=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
        self.assertEqual(t.get_job(CHILD,path=SCRIPT,parent=UID),
                         dict(job_id=CHILD,path=SCRIPT,status="success",args={"fixture":1},result={"fixture":2}))
        self.assertEqual(o.calls[0][0].full_url,ORIGIN+"/jobs_u/get/"+CHILD+"?no_logs=true&no_code=true")
        for k,v in [("id",UID),("script_path",WRAPPER),("parent_job",None),("script_hash","foreign-version"),("permissioned_as","u/other"),
                    ("success",False),("is_skipped",True),("result","WINDMILL_TOO_BIG")]:
            o.body=json.dumps(dict(body,**{k:v})).encode()
            with self.assertRaises(ValueError):t.get_job(CHILD,path=SCRIPT,parent=UID)
        o.body=json.dumps(dict(body,type="QueuedJob")).encode()
        self.assertEqual(t.get_job(CHILD,path=SCRIPT,parent=UID)["status"],"pending")
        o.status=404
        with self.assertRaisesRegex(RuntimeError,"reconcile only"):t.get_job(CHILD,path=SCRIPT,parent=UID)
        self.assertTrue(all(r.method=="GET" for r,_ in o.calls))

if __name__=="__main__":unittest.main()
