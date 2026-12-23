"""Offline qualification of the proposed fixed, stock Windmill wrapper."""
import copy
import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch,Mock
from offmenu_validation import request_for,SCOPE

ROOT=Path(__file__).resolve().parents[1]
wrapper=runpy.run_path(str(ROOT/"windmill/offmenu_native_validation.py"))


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
            with patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":original["wrapper_job_id"]},clear=True),patch.dict(sys.modules,{"wmill":mock}):
                self.assertEqual(wrapper["main"](**args)["project_checks_job_id"],"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
                mock.run_script_by_path_async.assert_called_with("u/admin/project_checks",args=original[action])
        args=wrapper_args(original,"run")
        for change in ({"issue_id":"00000000-0000-0000-0000-000000000000"},{"source_authority_sha256":"0"*64},
                       {"paths":["scripts/deploy-live.mjs"]},{"public_branch":"develop"}):
            altered=dict(args,authority=dict(args["authority"],**change))
            with self.subTest(change=change),self.assertRaises(ValueError):wrapper["prepare"](**altered)
        with self.assertRaises(ValueError):wrapper["prepare"](**dict(args,authority=None))
        with self.assertRaises(ValueError):wrapper["prepare"](**dict(args,action="deploy"))
        self.assertEqual(mock.run_script_by_path_async.call_count,2)

    def test_exact_request_and_implicit_child(self):
        for uid,(key,paths) in SCOPE.items():
            stage=dict(issue_id=uid,identifier=key,repository="maldous/offmenu",route_key="offmenu",
                run_id="run-"+"7"*16,branch="feature/"+key.lower()+"-delivery",
                public_branch="feature/"+key.lower()+"-"+"a"*12,base="b"*40,head="a"*40,tree="c"*40,paths=list(paths))
            original=request_for(stage)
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
