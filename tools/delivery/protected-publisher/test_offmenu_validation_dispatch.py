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
    def test_exact_request_and_implicit_child(self):
        for uid,(key,paths) in SCOPE.items():
            stage=dict(issue_id=uid,identifier=key,repository="maldous/offmenu",route_key="offmenu",
                run_id="run-"+"7"*16,branch="feature/"+key.lower()+"-delivery",
                public_branch="feature/"+key.lower()+"-"+"a"*12,base="b"*40,head="a"*40,tree="c"*40,paths=list(paths))
            original=request_for(stage)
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
