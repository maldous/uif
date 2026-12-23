"""Source-only dormant protected OffMenu adapter; no actual service/credential."""
import copy
import hashlib
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
from offmenu_source_authority import OWNER,TEAM,PROJECT,URL

class BindingTest(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(Path(__file__).parent/"finish-document"))
        self.g=self.m["begin_offmenu_original"].__globals__
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.validation=self.root/"validation";self.validation.mkdir(mode=0o700)
        self.receipts=self.root/"receipts";self.receipts.mkdir(mode=0o700)
        self.uid="11111111-1111-4111-8111-111111111111";self.key="UIF-987654"
        self.desc="Update existing ordinary web source only";self.branch="feature/uif-987654-owned"
        self.item=dict(ID=self.uid,Identifier=self.key,Title="fixture",Description=self.desc,State="In Review")
        self.run=dict(runID="run-"+16*"a",Title="fixture",Status="succeeded")
        self.paths=["apps/web/src/example.js"]
        self.auth=dict(owner_id=OWNER,issue_id=self.uid,team_id=TEAM,project_id=PROJECT,repository=URL,
                       public=True,ordinary_source=True,description_sha256=hashlib.sha256(self.desc.encode()).hexdigest(),paths=self.paths)
        self.original=dict(issue_id=self.uid,identifier=self.key,branch_name=self.branch,
              route=dict(key="offmenu",team_id=TEAM,project_id=PROJECT,source_owner_id=OWNER,clone_url=URL,
              base_branch="develop",reviewer_profile="offmenu-reviewer",source_roots=["apps/web/src"],
              owner_validation_root=str(self.validation),staging_url=str(self.root/"outgoing.git")),
              source_authority=self.auth,native_launch=dict(run_id=self.run["runID"]))
        self.stage=dict(issue_id=self.uid,identifier=self.key,route_key="offmenu",repository=URL,
                    branch=self.branch,stage=self.original["route"]["staging_url"],
                    run_id=self.run["runID"],base="a"*40,head="b"*40,tree="c"*40,handoff_sha256="d"*64,paths=self.paths)
        self.enrollment=dict(validation_root=str(self.validation),script_hashes={"a":"b"},policy_sha256="e"*64,
                    capacity_policy_sha256="f"*64,implementation_actors=["native:fixture"],unit_identity={})
        self.issue=dict(id=self.uid,identifier=self.key,title="fixture",description=self.desc,branchName=self.branch,
                  creator=dict(id=OWNER), history=dict(nodes=[],pageInfo=dict(hasNextPage=False)),state=dict(name="In Review"),
                  team=dict(id=TEAM,key="UIF"),project=dict(id=PROJECT),archivedAt=None,trashed=False,assignee=None,delegate=None)
        for k in ("attachments","children","inverseRelations"):self.issue[k]=dict(nodes=[],pageInfo=dict(hasNextPage=False))
        self.enterContext(patch.dict(self.g,linear=lambda *a,**kw:dict(viewer=dict(id=OWNER),issue=self.issue)))
    def test_fresh_authority_exact_no_scope_expansion(self):
        read=self.m["offmenu_fresh_authority"]
        self.assertEqual(read(self.item,self.run,self.original)[0],self.auth)
        for k,v in (("description","different"),("creator",dict(id="foreign")),("project",dict(id="wrong")),
                    ("state",dict(name="Ready")),("history",dict(nodes=[dict(updatedDescription=True,actorId="foreign")],pageInfo=dict(hasNextPage=False)))):
            with self.subTest(k=k):
                old=self.issue[k];self.issue[k]=v
                with self.assertRaises(SystemExit):read(self.item,self.run,self.original)
                self.issue[k]=old
    def test_dedicated_owner_enrollment_before_any_preparation_and_fixed_transport(self):
        calls=[]
        class Receiver:
            @contextmanager
            def egress(_,authorize=None):
                if authorize:authorize()
                yield
        class Transport:
            def run_script(_,path,args,*,job_id):calls.append(("run",path,job_id))
        options=dict(offmenu_owner_stage=lambda *a:(self.stage,self.original),
            read=lambda *a:dict(Issues={self.uid:self.item}),latest=lambda:{self.key:self.run},
            operator=lambda *a:dict(dispatchPaused=False,paused=[],running=[],retrying=[]))
        def begin(stage,original,fresh,root,validator,publisher,**kw):
            self.assertEqual(stage,self.stage);self.assertEqual(original,self.original)
            self.assertEqual(fresh,self.auth);self.assertEqual(root,self.validation)
            self.assertEqual(publisher["REPO"],"maldous/offmenu")
            self.assertEqual(publisher["PUBLIC_SELECTOR"],"offmenu")
            self.assertFalse(publisher["ALLOW_REBASE"])
            validator.run_script("fixed",{},job_id="fixture")
            return {"status":"validation-pending"}
        with patch.dict(self.g,**options),patch.dict(self.g["pub"],RECEIPTS=self.receipts), \
             patch("offmenu_owner.check_scope"),patch("offmenu_owner_flow.begin_ordinary_validation",side_effect=begin) as effect, \
             patch("offmenu_windmill_transport.Transport.from_owner_file",side_effect=FileNotFoundError) as token:
            call=lambda enrollment:self.m["begin_offmenu_original"](self.item,self.run,receiver=Receiver(),enrollment=enrollment)
            with self.assertRaises(SystemExit):call({})
            token.assert_not_called();effect.assert_not_called()
            with self.assertRaises(FileNotFoundError):call(self.enrollment)
            effect.assert_not_called();self.assertFalse((self.receipts/"public").exists())
            token.side_effect=None;token.return_value=Transport()
            self.assertEqual(call(self.enrollment),{"status":"validation-pending"})
            self.assertEqual(calls,[("run","fixed","fixture")]);self.assertEqual(effect.call_count,1)

if __name__=="__main__":unittest.main()
