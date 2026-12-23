"""Disposable forge settlement of Cloud existing source owner route."""
import unittest
from unittest.mock import patch
import test_anqr_owner as fixture

class CloudForge(fixture.ScopedForge):
    locals().update({name:None for name in vars(fixture.ScopedForge) if name.startswith("test_")})
    def setUp(self):
        self.enterContext(patch.dict(fixture.__dict__,ISSUE="UIF-1653",UID="38952c5c-6764-445b-b7a6-aa926b5f2074",SOURCE="scripts/check-export.py",BRANCH="feature/uif-1653-test",REPO="maldous/aldous-info-platform",REPO_ID=1455889950,PROJECT="b434235f-cc3f-4077-b031-1ff52d7b63cf",PROJECT_SLUG="8f2fed722b90"))
        super().setUp()
    def test_cloud_normal_exact_owner_settlement(self):
        result=self.finish(cache_missing=True)
        self.assertEqual(result["state"],"Done")
        self.assertEqual(self.effects,["push","create","merge"])
        self.assertEqual(self.linear_effects,["attach","done"])
        self.assertTrue((self.temp/"receipts"/"public/cloud"/"17.json").is_file())
        op=("linear-publication",fixture.UID,"run-anqr",fixture.BRANCH,self.head,result["merge"],"state","Done")
        self.assertEqual(self.module["recovery_route"](op),"cloud-source_linear")
        self.assertIsNone(self.module["recovery_route"]((*op[:3],"feature/uif-1562-test",*op[4:])))
    def test_cloud_wrong_assignee_refused(self):
        with self.assertRaisesRegex(SystemExit,"current ownership or scope"):
            self.finish(cache_missing=True,assignee="other")
        self.assertEqual(self.effects,[])
    def test_cloud_main_or_owner_only_file_refused(self):
        api=self.api
        def wrong(endpoint,*args,**kw):
            if endpoint.endswith("/files?per_page=100"):return [{"filename":"AGENTS.md","status":"modified"}]
            return api(endpoint,*args,**kw)
        with patch.dict(self.transport,api=wrong),self.assertRaisesRegex(SystemExit,"source scope mismatch"):
            self.dispatch()
        self.assertEqual(self.effects,["push","create"])
