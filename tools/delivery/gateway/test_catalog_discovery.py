import json
import unittest
from copy import deepcopy

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from catalog_discovery import normalize, verify_document


class CatalogDiscoveryTests(unittest.TestCase):
    def fixture(self):
        row = {"platform":"openrouter", "modelId":"fixture", "enabled":True,
               "supportsTools":True, "contextWindow":100,
               "limits":{"rpm":1,"rpd":None,"tpm":None,"tpd":None}}
        return {"version":"2026.12.22.fixture", "generatedAt":"2026-12-22T09:11:00Z",
                "tier":"monthly", "platforms":[{"id":"openrouter"},{"id":"unknown"}],
                "counts":{"platforms":2,"models":4}, "models":[row,
                    dict(row, modelId="not-tool", supportsTools=None),
                    dict(row, modelId="media", modality="image"),
                    dict(row, platform="unknown", modelId="discovery")]}

    def test_signature_before_parse(self):
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        raw = json.dumps(self.fixture()).encode()
        sig = key.sign(raw)
        self.assertEqual(verify_document(raw,sig,public),self.fixture())
        with self.assertRaisesRegex(ValueError,"signature"):
            verify_document(raw+b" ",sig,public)
        with self.assertRaisesRegex(ValueError,"signature"):
            verify_document(raw,sig)
        duplicate = b'{"tier":"monthly","tier":"live"}'
        with self.assertRaisesRegex(ValueError,"duplicate"):
            verify_document(duplicate,key.sign(duplicate),public)

    def test_candidates_not_authority(self):
        out = normalize(self.fixture(),{("openrouter","fixture"),("cloudflare","other")})
        self.assertEqual(out["tool_text_count"],2)
        self.assertTrue(out["discovery_only"])
        self.assertEqual(out["tool_text_platform_count"],2)
        rows = out["tool_text_candidates"]
        self.assertTrue(rows[0]["existing_catalogue_mechanism"])
        self.assertTrue(rows[0]["separately_observed"])
        self.assertFalse(rows[1]["existing_catalogue_mechanism"])
        self.assertFalse(rows[1]["separately_observed"])
        self.assertEqual(out["observed_absent_from_catalogue_tool_claims"],[("cloudflare","other")])
        self.assertNotIn("eligible", json.dumps(out).split('"'))

    def test_malformed_data_refuses_report_not_route(self):
        fixture = self.fixture()
        for change in ("premium","duplicate","invalid_count","invalid_number"):
            with self.subTest(change=change):
                cat=deepcopy(fixture)
                if change=="premium": cat["tier"]="live"
                elif change=="duplicate": cat["models"][1]=cat["models"][0]
                elif change=="invalid_count": cat["counts"]["models"]=200
                else: cat["models"][0]["limits"]["rpm"]=True
                with self.assertRaises(ValueError):
                    normalize(cat)
