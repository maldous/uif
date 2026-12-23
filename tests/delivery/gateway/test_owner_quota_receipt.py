import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools/delivery/gateway"))
from owner_quota_receipt import OwnerQuotaReceipt, CAP

call = "1d5d808d-a7f6-4268-807d-1bb4df3e7f5b"
issue = "0d5d808d-a7f6-4268-807d-1bb4df3e7f5b"
run = "run-0123456789abcdef"
session = "ses_fixture"

def request():
    return {"litellm_call_id":call,"proxy_server_request":{"headers":{"x-litellm-call-id":call,"x-uif-run-id":run,"x-opencode-session-id":session,"x-uif-issue-id":issue},"body":{"model":"uif-tools","messages":[{"content":"fixture-only"}]}}}

def error(status=429, code=CAP):
    return SimpleNamespace(status_code=status,body={"error":{"code":code}})

class TestOwnerQuotaReceipt(unittest.TestCase):
    def test_exact_terminal_owner_record(self):
        with tempfile.TemporaryDirectory() as d:
            r=OwnerQuotaReceipt(d); data=request(); e=error()
            r.pre(data);r.deployment(data,e,exact_subscription=True);r.deployment(data,e,exact_subscription=True)
            self.assertTrue(r.finish(data,e))
            p=Path(d)/f"account-quota-{call}.json"; original=p.read_bytes(); got=json.loads(original)
            self.assertEqual(got["call_id"],call);self.assertEqual(got["native_session_id"],session);self.assertEqual(got["issue_id"],issue);self.assertEqual(got["run_id"],run);self.assertEqual(got["account"],"subscription");self.assertEqual(got["disposition"],"unknown");self.assertEqual(len(got["request_sha256"]),64);self.assertNotIn(b"fixture-only",original);self.assertEqual(p.stat().st_mode&0o777,0o600)
            r.pre(data);r.deployment(data,e,exact_subscription=True);self.assertTrue(r.finish(data,e));self.assertEqual(p.read_bytes(),original)
    def test_no_attribution_from_other_or_multiple_attempts(self):
        for mode in ("other", "multiple", "wrong_session", "wrong_call", "wrong_issue", "nonquota"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                r=OwnerQuotaReceipt(d);data=request();e=error();r.pre(data)
                r.deployment(data,e,exact_subscription=mode!="other")
                if mode=="multiple":r.deployment(data,e,exact_subscription=False)
                if mode=="wrong_session":data["proxy_server_request"]["headers"]["x-opencode-session-id"]="ses_other"
                if mode=="wrong_call":data["litellm_call_id"]="2d5d808d-a7f6-4268-807d-1bb4df3e7f5b"
                if mode=="wrong_issue":data["proxy_server_request"]["headers"]["x-uif-issue-id"]="2d5d808d-a7f6-4268-807d-1bb4df3e7f5b"
                if mode=="nonquota":e=error(code="unrelated")
                self.assertEqual(r.finish(data,e), mode in ("wrong_session", "wrong_call", "wrong_issue"));self.assertFalse(list(Path(d).iterdir()))
    def test_unsafe_owner_path_refused(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d).chmod(0o755);r=OwnerQuotaReceipt(d);data=request();e=error();r.pre(data);r.deployment(data,e,exact_subscription=True)
            self.assertTrue(r.finish(data,e));self.assertFalse(list(Path(d).iterdir()))
if __name__=="__main__":unittest.main()
