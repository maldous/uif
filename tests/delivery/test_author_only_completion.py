from dataclasses import asdict, replace
from unittest import TestCase

from uif.effect_authority import ClaimFence, Lease, Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.author_only_completion import ObservedAuthorTerminal, author_terminal_packet
from uif.stokowski_cloudflare.shared_admission import NativeClaim


class AuthorOnlyCompletionTest(TestCase):
    def setUp(self):
        key = LinearKey("670a0a00-5534-469a-86d8-ed1077cd0000", "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", "00000000-0000-4000-8000-000000000042")
        scope = Scope("1447590493", key)
        source = SourcePin("maldous/uif", "develop", "a"*40, "b"*40, "c"*40)
        fence = ClaimFence(scope, source, "native", 4, 1, "lease", "authority", "a"*64, "b"*64)
        self.claim = NativeClaim("UIF", "attempt", Lease(fence, 2000))
        self.evidence = ObservedAuthorTerminal(self.claim, "claim", "c"*64, "d"*64, "e"*64)

    def test_exact_engine_wire(self):
        p = author_terminal_packet(self.evidence, "attempt", "d"*64, now=1000)
        r = dict(p["attestation"])
        key = r.pop("request_id")
        self.assertEqual(key, digest(r))
        self.assertEqual(r["fence"], asdict(self.claim.lease.fence))
        self.assertEqual(p["completion"]["receipt_sha256"], digest({
            **{k:v for k,v in r.items() if k not in {"schema", "receipt_sha256"}},
            "schema":"uif.author-only-completion/1", "successor":None}))
        self.assertEqual(p["completion"]["receipt_sha256"],r["receipt_sha256"])

    def test_wrong_scope_and_expiry(self):
        for e,attempt,original,now in (
            (replace(self.evidence,claim=replace(self.claim,project="OffMenu")),"attempt","d"*64,1000),
            (self.evidence,"wrong","d"*64,1000),(self.evidence,"attempt","c"*64,1000),
            (self.evidence,"attempt","d"*64,2000)):
            with self.assertRaises(Hold):
                author_terminal_packet(e,attempt,original,now=now)
