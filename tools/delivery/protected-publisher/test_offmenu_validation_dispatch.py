"""Offline qualification of the proposed fixed, stock Windmill wrapper."""
import copy
import os
from pathlib import Path
import runpy
import sys
import unittest
from test_offmenu_fixture_scope import SCOPE, projected
from unittest.mock import patch,Mock
from offmenu_validation import request_for

ROOT=Path(__file__).resolve().parents[1]
wrapper=runpy.run_path(str(ROOT/"windmill/offmenu_native_validation.py"))

MIDDLE="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
INNER_ID="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
def children_for(mock,argv,parent):
    host="pc1-offmenu-"+argv["operation_id"]
    def row(job,path,owner,args,result):
        return dict(id=job,script_path=path,script_hash=wrapper["CHILD_HASHES"][path],job_kind="script",
                    parent_job=owner,workspace_id="foo",permissioned_as="u/admin",
                    type="CompletedJob",success=True,canceled=False,is_skipped=False,
                    args=args,result=result)
    middle=row(MIDDLE,"u/admin/project_checks",parent,argv,
               dict(version="project-checks/1",project="offmenu",transport="u/admin/foo_root_jobs",
                    operation_id=argv["operation_id"],host_job_id=host,windmill_job_id=INNER_ID))
    inner=row(INNER_ID,"u/admin/foo_root_jobs",MIDDLE,dict(action="status",job_id=host),dict(job_id=host))
    mock.get_job.side_effect=lambda j:{MIDDLE:middle,INNER_ID:inner}[j]



class TestWrapper(unittest.TestCase):
    def test_generic_exact_same_wire_and_restricted_child(self):
        from test_offmenu_validation import Fixture
        from offmenu_validation import wrapper_args
        from offmenu_source_authority import fingerprint
        f=Fixture();f.generic=True;f.setUp();self.addCleanup(f.doCleanups)
        original=f.request
        self.assertEqual(original["operation_key"],fingerprint(dict(original["identity"],target="test")))
        # The standalone Windmill-compatible verifier is exact portable source,
        # not a second authored parser with differing rules.
        common=(ROOT/"protected-publisher/offmenu_source_authority.py").read_text()
        remote=(ROOT/"windmill/offmenu_native_validation.py").read_text()
        expected=common[common.index('OWNER ='):common.index('\ndef project_original(')]+common[common.index('IDENTITY ='):common.index('\ndef stage_projection(')]
        self.assertIn(expected,remote)
        mock=Mock();mock.run_script_by_path_async.return_value="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        for action in ("run","status"):
            args=wrapper_args(original,action)
            self.assertEqual(wrapper["prepare"](**args),original[action])
            children_for(mock,original[action],original["wrapper_job_id"])
            with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":original["wrapper_job_id"]},clear=True),patch.dict(sys.modules,{"wmill":mock}):
                got=wrapper["main"](**args)
                self.assertEqual(got["project_checks_job_id"],MIDDLE)
                self.assertEqual(len(got["observed"]),1 if action=="run" else 2)
                mock.run_script_by_path_async.assert_called_with("u/admin/project_checks",args=original[action])
        args=wrapper_args(original,"run")
        for change in ({"issue_id":"00000000-0000-0000-0000-000000000000"},{"source_authority_sha256":"0"*64},
                       {"paths":["scripts/deploy-live.mjs"]},{"public_branch":"develop"}):
            altered=dict(args,authority=dict(args["authority"],**change))
            with self.subTest(change=change),self.assertRaises(ValueError):wrapper["prepare"](**altered)
        with self.assertRaises(ValueError):wrapper["prepare"](**dict(args,authority=None))
        with self.assertRaises(ValueError):wrapper["prepare"](**dict(args,action="deploy"))
        self.assertEqual(mock.run_script_by_path_async.call_count,2)

    def test_owner_internal_child_provenance_refuses_foreign_or_changed(self):
        from test_offmenu_validation import Fixture
        from offmenu_validation import wrapper_args
        f=Fixture();f.generic=True;f.setUp();self.addCleanup(f.doCleanups)
        original=f.request
        args=wrapper_args(original,"status")
        mock=Mock();mock.run_script_by_path_async.return_value=MIDDLE
        children_for(mock,original["status"],original["wrapper_job_id"])
        original_get=mock.get_job.side_effect
        for key,value in (("script_hash","foreign"),("parent_job",INNER_ID),("permissioned_as","u/other"),
                          ("script_path","u/admin/unrelated"),("args",{"action":"run"})):
            mock.get_job.reset_mock()
            mock.get_job.side_effect=lambda job:dict(original_get(job),**{key:value}) if job==MIDDLE else original_get(job)
            with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":original["wrapper_job_id"]},clear=True),patch.dict(sys.modules,{"wmill":mock}):
                with self.assertRaises(ValueError):wrapper["main"](**args)
            self.assertEqual([x.args[0] for x in mock.get_job.call_args_list],[MIDDLE])

    def test_exact_request_and_implicit_child(self):
        for uid,(key,paths) in SCOPE.items():
            stage=dict(issue_id=uid,identifier=key,repository="maldous/offmenu",route_key="offmenu",
                run_id="run-"+"7"*16,branch="feature/"+key.lower()+"-delivery",
                public_branch="feature/"+key.lower()+"-"+"a"*12,base="b"*40,head="a"*40,tree="c"*40,paths=list(paths))
            original=request_for(projected(stage))
            self.assertEqual(len(original["operation_id"]),35)
            self.assertLessEqual(len(original["operation_id"]),38)
            legacy=key.lower()+"-"+stage["head"][:12]+"-"+original["operation_key"][:12]+"-test"
            retained=request_for(stage,retained_operation_id=legacy)
            self.assertEqual(retained["operation_key"],original["operation_key"])
            self.assertEqual(retained["wrapper_job_id"],original["wrapper_job_id"])
            self.assertEqual(wrapper["prepare"]("status",retained["identity"],legacy),retained["status"])
            with self.assertRaises(ValueError):wrapper["prepare"]("run",retained["identity"],legacy)
            with self.assertRaises(ValueError):request_for(stage,retained_operation_id="forged")
            mock=Mock()
            mock.run_script_by_path_async.return_value="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
            for action in ("run","status"):
                args=wrapper["prepare"](action,original["identity"],original["operation_id"])
                self.assertEqual(args,original[action])
                children_for(mock,args,original["wrapper_job_id"])
                with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":original["wrapper_job_id"]},clear=True),patch.dict(sys.modules,{"wmill":mock}):
                    result=wrapper["main"](action,original["identity"],original["operation_id"])
                self.assertEqual(result["project_checks_job_id"],"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
                mock.run_script_by_path_async.assert_called_with("u/admin/project_checks",args=args)
            for field,value in (("repository","foreign/repo"),("paths",["AGENTS.md"]),("public_branch","develop"),
                                ("run_id","arbitrary-command"),("issue_id","00000000-0000-0000-0000-000000000000")):
                changed=dict(original["identity"]);changed[field]=value
                with self.assertRaises(ValueError):wrapper["prepare"]("run",changed,original["operation_id"])
            with self.assertRaises(ValueError):wrapper["prepare"]("run",original["identity"],"foreign-operation")
            with self.assertRaises(ValueError):wrapper["prepare"]("deploy",original["identity"],original["operation_id"])
            with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"},clear=True),self.assertRaises(ValueError):
                wrapper["main"]("run",original["identity"],original["operation_id"])
            with patch.dict(os.environ,{},clear=True),self.assertRaises(ValueError):
                wrapper["main"]("run",original["identity"],original["operation_id"])


if __name__=="__main__":unittest.main()
