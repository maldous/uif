"""Finite source-only negative tests; no provider or production calls."""
import json, unittest
from report_author_terminal_observe import terminal_failure_fields
from report_author_terminal import packet_failure, PACKET_FIELDS

class OversizedAuthorFailure(unittest.TestCase):
    def error(self, *, provider="GroqException", limit=8000, requested=8076, status=429, type_="provider.invalid-request"):
        msg=f"litellm.RateLimitError: RateLimitError: {provider} - Request too large for model `synthetic` on tokens per minute (TPM): Limit {limit}, Requested {requested}, synthetic"
        return dict(type=type_,status=status,message=msg,response={"body":json.dumps({"error":{"code":"429","message":msg}})})
    def test_actual_subtype_shape(self):
        self.assertEqual(terminal_failure_fields(self.error()),dict(version=2,error_type="provider.invalid-request",failure_class="groq-tpm-request-too-large",limit_tpm=8000,requested_tpm=8076))
        self.assertEqual(terminal_failure_fields({"type":"provider.rate-limit","status":429}),dict(version=1,error_type="provider.rate-limit"))
    def test_generic_wrong_provider_bad_bounds_or_unlinked_body(self):
        vals=[self.error(provider="OtherException"),self.error(limit=0),self.error(requested=8000),self.error(status=400),self.error(type_="provider.internal"),self.error(requested=1000000000)]
        for field,value in (("message","generic 429"),("response",{"body":"{}"}),("response",{"body":json.dumps({"error":{"code":"429","message":"different"}})})):
            v=self.error();v[field]=value;vals.append(v)
        for v in vals:
            with self.subTest():
                with self.assertRaises((ValueError,AssertionError)): terminal_failure_fields(v)
    def test_packet_version_exact(self):
        p=dict.fromkeys(PACKET_FIELDS);p.update(version=2,route_key="cloud-report",http_status=429,error_type="provider.invalid-request",failure_class="groq-tpm-request-too-large",limit_tpm=8000,requested_tpm=8076)
        self.assertTrue(packet_failure(p))
        for change in (dict(version=1),dict(route_key="anqr-report"),dict(error_type="provider.rate-limit"),dict(failure_class="generic-429"),dict(requested_tpm=8000),dict(limit_tpm=True),dict(unknown="effect")):
            self.assertFalse(packet_failure(dict(p,**change)))
        legacy=dict.fromkeys(PACKET_FIELDS);legacy.update(version=1,http_status=429,error_type="provider.rate-limit"); self.assertTrue(packet_failure(legacy))
