from dataclasses import replace
from datetime import UTC, datetime, timedelta
import unittest

from uif.opencode_admission import FreeEvidence, Route, admissible, request_matches


class OpenCodeAdmission(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 23, tzinfo=UTC)
        self.router = Route("openrouter", "fixture/ordinary:free", "a" * 64, "fixture")
        self.groq = Route("groq", "fixture/ordinary", "a" * 64, "fixture-org")

    def test_exact_credential_and_binary_and_current_free_only_evidence(self):
        for route in (self.router, self.groq):
            evidence = FreeEvidence(route, self.now, self.now + timedelta(minutes=2), True, True)
            def ready(e=evidence, r=route, digest=route.binary_sha256):
                return admissible(r, e, now=self.now, observed_binary_sha256=digest)
            self.assertTrue(ready())
            for mutation in (
                    replace(evidence, expires_at=self.now),
                    replace(evidence, observed_at=self.now + timedelta(seconds=1)),
                    replace(evidence, observed_at=self.now.replace(tzinfo=None)),
                    replace(evidence, route=replace(route, account="other")),
                    replace(evidence, free_only=False),
                    replace(evidence, no_paid_fallback=False)):
                self.assertFalse(ready(mutation))
            self.assertFalse(ready(digest="b" * 64))
        for model in ("openrouter/free", "fixture/ordinary"):
            route = replace(self.router, model=model)
            evidence = FreeEvidence(route, self.now, self.now + timedelta(minutes=1), True, True)
            self.assertFalse(admissible(route, evidence, now=self.now, observed_binary_sha256="a" * 64))

    def test_openrouter_wire_blocks_paid_and_implicit_fallback(self):
        url = "https://openrouter.ai/api/v1/chat/completions"
        flags = {"allow_fallbacks": False, "max_price": {"prompt": 0, "completion": 0}}
        body = {"model": self.router.model, "provider": flags}
        self.assertTrue(request_matches(self.router, method="POST", url=url, body=body))
        for changes in (
            {"model": "fixture/ordinary"}, {"model": "openrouter/free"},
            {"models": ["fixture/paid"]}, {"route": "fallback"}, {"preset": "fixture"},
            {"plugins": [{"id": "web"}]},
            {"provider": {**flags, "allow_fallbacks": True}},
            {"provider": {**flags, "max_price": {"prompt": 0, "completion": 1}}},
        ):
            self.assertFalse(request_matches(self.router, method="POST", url=url, body=body | changes))

    def test_groq_wire_bound_does_not_allow_openrouter_or_alternate_model(self):
        url = "https://api.groq.com/openai/v1/chat/completions"
        body = {"model": self.groq.model}
        self.assertTrue(request_matches(self.groq, method="POST", url=url, body=body))
        self.assertFalse(request_matches(self.groq, method="POST", url=url + "?redirect", body=body))
        self.assertFalse(request_matches(self.groq, method="POST", url=url, body=body | {"model": "other"}))
        self.assertFalse(request_matches(self.groq, method="POST", url=url, body=body | {"models": ["other"]}))
