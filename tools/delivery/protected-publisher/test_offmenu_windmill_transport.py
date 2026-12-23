"""Fixture for exact Windmill v1.850.0 REST shape, no network."""
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from offmenu_windmill_transport import Transport, ORIGIN, SCOPES, USER_AGENT, _NoRedirect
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
    def test_only_exact_dedicated_owner_file(self):
        from offmenu_windmill_transport import OWNER_KEY_NAME
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);root.chmod(0o700);target=root/OWNER_KEY_NAME
            target.write_text("fixture-dedicated-not-real\n");target.chmod(0o400)
            o=Opener(UID.encode(),201)
            with patch("offmenu_windmill_transport.OWNER_KEY_ROOT",root):
                t=Transport.from_owner_file(script_hashes=HASHES,opener=o)
                self.assertEqual(t.run_script(WRAPPER,ARGS,job_id=UID),UID)
                self.assertEqual(o.calls[0][0].get_header("Authorization"),"Bearer fixture-dedicated-not-real")
                target.chmod(0o600)
                with self.assertRaises(ValueError):Transport.from_owner_file(script_hashes=HASHES,opener=o)
                target.unlink();(root/"other").write_text("fixture-foreign-not-real");(root/"other").chmod(0o400);target.symlink_to(root/"other")
                with self.assertRaises(OSError):Transport.from_owner_file(script_hashes=HASHES,opener=o)
                target.unlink()
                with self.assertRaises(OSError):Transport.from_owner_file(script_hashes=HASHES,opener=o)
                self.assertEqual(len(o.calls),1)

    def test_exact_submit(self):
        o=Opener(UID.encode(),201);t=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
        self.assertEqual(t.run_script(WRAPPER,ARGS,job_id=UID),UID)
        req,timeout=o.calls[0]
        self.assertEqual(req.full_url,ORIGIN+"/jobs/run/p/"+WRAPPER+"?job_id="+UID)
        self.assertEqual(req.method,"POST");self.assertEqual(json.loads(req.data),ARGS)
        self.assertEqual(req.get_header("Authorization"),"Bearer fixture-not-real")
        self.assertEqual(req.get_header("User-agent"),"UIF-OffMenu-Owner-Validator/1.0")
        self.assertEqual(USER_AGENT,"UIF-OffMenu-Owner-Validator/1.0")
        self.assertEqual(SCOPES,("jobs:run:scripts:"+WRAPPER,"jobs:read:"+WRAPPER))
        for path,args,id in [(SCRIPT,ARGS,UID),(WRAPPER,ARGS,None),(WRAPPER,dict(ARGS,action="status"),"bad")]:
            with self.assertRaises(ValueError):t.run_script(path,args,job_id=id)
        self.assertEqual(len(o.calls),1)

    def test_duplicate_denial_not_retry(self):
        for status in (400,403,302):
            with self.subTest(status=status):
                o=Opener(b"untrusted server error",status);t=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
                with self.assertRaisesRegex(RuntimeError,"reconcile only"):t.run_script(WRAPPER,ARGS,job_id=UID)
                self.assertEqual(len(o.calls),1)
                req=o.calls[0][0]
                self.assertEqual(req.get_header("User-agent"),USER_AGENT)
                self.assertEqual(req.full_url,ORIGIN+"/jobs/run/p/"+WRAPPER+"?job_id="+UID)
                with self.assertRaisesRegex(RuntimeError,"reconcile only"):t.get_job(UID,path=WRAPPER)
                self.assertEqual(len(o.calls),2)
                get=o.calls[1][0]
                self.assertEqual(get.get_header("User-agent"),USER_AGENT)
                self.assertEqual(get.full_url,ORIGIN+"/jobs_u/get/"+UID+"?no_logs=true&no_code=true")
                self.assertEqual(get.method,"GET")

    def test_default_transport_retains_proxy_redirect_protection(self):
        o=Opener(UID.encode(),201)
        with patch("offmenu_windmill_transport.build_opener",return_value=o) as factory:
            t=Transport("fixture-not-real",script_hashes=HASHES)
        proxies,redirect=factory.call_args.args
        self.assertEqual(proxies.proxies,{})
        self.assertIsInstance(redirect,_NoRedirect)
        self.assertEqual(t.run_script(WRAPPER,ARGS,job_id=UID),UID)
        req=o.calls[0][0]
        self.assertIsNone(redirect.redirect_request(req,None,302,"redirect",{},"https://other.invalid/"))
        self.assertEqual(len(o.calls),1)
        self.assertEqual(req.get_header("User-agent"),USER_AGENT)

    def test_exact_descendant_readback(self):
        root_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        def row(j,path,parent,args,result):
            return dict(type="CompletedJob",id=j,script_path=path,script_hash=HASHES[path],job_kind="script",
                        permissioned_as="u/admin",parent_job=parent,success=True,canceled=False,
                        is_skipped=False,args=args,result=result)
        middle=row(CHILD,SCRIPT,UID,{"fixture":1},{"windmill_job_id":root_id})
        inner=row(root_id,INNER,CHILD,{"fixture":2},{"fixture":3})
        result=dict(action="status",project_checks_job_id=CHILD,observed=[middle,inner])
        body=row(UID,WRAPPER,None,ARGS,result)
        o=Opener(json.dumps(body).encode());t=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
        # Path-confined external token must never issue a child GET even when
        # the caller knows its id. Parent read returns only exact enrolled proof.
        with self.assertRaises(ValueError):t.get_job(CHILD,path=SCRIPT,parent=UID)
        self.assertEqual(len(o.calls),0)
        out=t.get_job(UID,path=WRAPPER)
        self.assertNotIn("observed",out["result"])
        self.assertEqual(t.get_job(CHILD,path=SCRIPT,parent=UID),
                         dict(job_id=CHILD,path=SCRIPT,status="success",args={"fixture":1},result={"windmill_job_id":root_id}))
        self.assertEqual(t.get_job(root_id,path=INNER,parent=CHILD)["result"],{"fixture":3})
        self.assertEqual(len(o.calls),1)
        self.assertEqual(o.calls[0][0].full_url,ORIGIN+"/jobs_u/get/"+UID+"?no_logs=true&no_code=true")
        self.assertEqual(o.calls[0][0].get_header("User-agent"),USER_AGENT)
        self.assertEqual(o.calls[0][0].get_header("Authorization"),"Bearer fixture-not-real")
        for k,v in [("id",UID),("script_path",WRAPPER),("parent_job",None),("script_hash","foreign-version"),
                    ("permissioned_as","u/other"),("success",False),("is_skipped",True),("result","WINDMILL_TOO_BIG")]:
            forged=dict(body,result=dict(result,observed=[dict(middle,**{k:v}),inner]))
            o.body=json.dumps(forged).encode()
            new=Transport("fixture-not-real",script_hashes=HASHES,opener=o)
            with self.assertRaises(ValueError):new.get_job(UID,path=WRAPPER)
            with self.assertRaises(ValueError):new.get_job(CHILD,path=SCRIPT,parent=UID)
        o.body=json.dumps(dict(body,type="QueuedJob")).encode()
        self.assertEqual(t.get_job(UID,path=WRAPPER)["status"],"pending")
        o.status=404
        with self.assertRaisesRegex(RuntimeError,"reconcile only"):t.get_job(UID,path=WRAPPER)
        self.assertTrue(all(r.method=="GET" and r.full_url==ORIGIN+"/jobs_u/get/"+UID+"?no_logs=true&no_code=true" for r,_ in o.calls))

if __name__=="__main__":unittest.main()
