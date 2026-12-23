"""New approved ANQR source pilots share owner custody, not old route roots."""
import unittest
from unittest.mock import patch
import test_anqr_owner as fixture

OWNER="ba297b04-d7be-4b25-b9ae-27cecdf3d411"


class NextAnalysis(fixture.ScopedForge):
    locals().update({name:None for name in vars(fixture.ScopedForge) if name.startswith("test_")})
    issue,uid,source=("UIF-1586","21129456-3a5c-4f0e-8b96-74d36997139f","src/capabilities/analysis/qrdecoding.ts")

    def setUp(self):
        self.enterContext(patch.dict(fixture.__dict__,ISSUE=self.issue,UID=self.uid,SOURCE=self.source,
                                     BRANCH="feature/"+self.issue.lower()+"-test"))
        super().setUp()

    def test_exact_assigned_owner_receives_same_native_settlement(self):
        result=self.finish(cache_missing=True,owner=OWNER,assignee=OWNER)
        self.assertEqual(result["state"],"Done")
        self.assertEqual(self.effects,["push","create","merge"])
        self.assertEqual(self.linear_effects,["attach","done"])
        operation=("linear-publication",self.uid,"run-anqr","feature/"+self.issue.lower()+"-test",
                   self.head,result["merge"],"state","Done")
        self.assertEqual(self.module["recovery_route"](operation),("anqr-1586" if self.issue=="UIF-1586" else "anqr-1527")+"_linear")
        foreign=(*operation[:3],"feature/uif-1646-test",*operation[4:])
        self.assertIsNone(self.module["recovery_route"](foreign))
        self.assertTrue((self.temp/"receipts"/"public/anqr"/"17.json").is_file())

    def test_other_assignee_never_permits_source_effect(self):
        with self.assertRaisesRegex(SystemExit,"current ownership or scope"):
            self.finish(cache_missing=True,owner=OWNER,assignee="other")
        self.assertEqual(self.effects,[])

    def test_cross_issue_file_scope_never_merges(self):
        api=self.api
        def wrong(endpoint,*args,**kw):
            if endpoint.endswith("/files?per_page=100"):
                path=("docs/reference/delivery-models.md" if self.issue=="UIF-1586"
                      else "src/capabilities/analysis/qrdecoding.ts")
                return [{"filename":path,"status":"modified"}]
            return api(endpoint,*args,**kw)
        with patch.dict(self.transport,api=wrong),self.assertRaisesRegex(SystemExit,"source scope mismatch"):
            self.dispatch()
        self.assertEqual(self.effects,["push","create"])


class NextMCP(NextAnalysis):
    issue,uid,source=("UIF-1527","93afa97c-3176-4d9e-af26-908e29f8f9eb","docs/reference/delivery-models.md")

    def test_named_runtime_source_is_read_only_for_this_evidence_pilot(self):
        api=self.api
        def wrong(endpoint,*args,**kw):
            if endpoint.endswith("/files?per_page=100"):
                return [{"filename":"src/capabilities/distribution/mcpdelivery.ts","status":"modified"}]
            return api(endpoint,*args,**kw)
        with patch.dict(self.transport,api=wrong),self.assertRaisesRegex(SystemExit,"source scope mismatch"):
            self.dispatch()
        self.assertEqual(self.effects,["push","create"])
