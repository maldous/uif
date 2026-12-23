import json
import unittest
from copy import deepcopy

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from catalog_discovery import normalize, verify_document, SPECIALIST_ARRAYS


class CatalogDiscoveryTests(unittest.TestCase):
    def fixture(self):
        row = {"platform":"openrouter", "modelId":"fixture", "enabled":True,
               "supportsTools":True, "contextWindow":100,
               "limits":{"rpm":1,"rpd":None,"tpm":None,"tpd":None}}
        cat = {"version":"2026.12.22.fixture", "generatedAt":"2026-12-22T09:11:00Z",
                "tier":"monthly", "platforms":[{"id":"openrouter"},{"id":"unknown"}],
                "counts":{"platforms":2,"models":4}, "models":[row,
                    dict(row, modelId="not-tool", supportsTools=None),
                    dict(row, modelId="media", modality="image"),
                    dict(row, platform="unknown", modelId="discovery")]}
        for key in SPECIALIST_ARRAYS:
            cat[key] = []
            cat["counts"][key] = 0
        return cat

    def specialist_fixture(self):
        cat = self.fixture()
        rows = dict(
            embeddings={"family":"fixture-space","dimensions":3,"maxInputTokens":100},
            transcriptionModels={"maxBytes":25,"requestStyle":"multipart","subtitleFormats":["vtt"]},
            videoModels={},
            searchEngines={"creditsPerQuery":2.5,"features":{"news":True,"answer":False}},
            decisionModels={"contextWindow":100},
            specialistTextModels={"task":"translation"},
        )
        for key, fields in rows.items():
            id_field = "engineId" if key=="searchEngines" else "modelId"
            # Model IDs can legitimately overlap between separately typed
            # arrays; capability provenance must not deduplicate them away.
            cat[key] = [{"platform":"openrouter",id_field:"fixture","enabled":True,
                         "displayName":"Fixture","quotaLabel":"claimed free quota",
                         "premiumSince":"2026.12.22",**fields}]
            cat["counts"][key] = 1
        return cat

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


    def test_complete_model_and_specialist_report_no_grants(self):
        cat=self.specialist_fixture()
        out=normalize(cat,{("openrouter","fixture")})
        self.assertEqual(out["model_count"],4)
        self.assertEqual(out["non_tool_text_count"],1)
        self.assertEqual(out["specialist_entry_count"],6)
        self.assertEqual({r["source_array"] for r in out["specialist_catalogue"]},set(SPECIALIST_ARRAYS))
        text={r["model"]:r for r in out["model_catalogue"]}
        self.assertIsNone(text["not-tool"]["tool_claim"])
        self.assertEqual(text["not-tool"]["capability"],"text")
        self.assertEqual(text["media"]["modality"],"image")
        specialized={r["capability"]:r for r in out["specialist_catalogue"]}
        self.assertEqual(specialized["embedding"]["specialist_fields"]["dimensions"],3)
        self.assertEqual(specialized["search"]["specialist_fields"]["creditsPerQuery"],2.5)
        self.assertTrue(specialized["decision"]["catalogue_mechanism_match"])
        self.assertEqual(specialized["audio_transcription"]["specialist_fields"]["subtitleFormats"],["vtt"])
        self.assertEqual(specialized["specialist_text"]["specialist_fields"]["task"],"translation")
        self.assertNotIn("separately_observed",specialized["embedding"])
        self.assertNotIn("eligible",json.dumps(out).split('"'))
        self.assertEqual(out["tool_text_candidates"][0]["separately_observed"],True)

    def test_specialist_duplicate_malformed_or_missing_refuses_report(self):
        for change in ("duplicate","wrong_count","missing_array","unknown_platform","dimensions",
                       "search_credit","search_features","enabled","task","subtitle_type"):
            with self.subTest(change=change):
                cat=self.specialist_fixture()
                if change=="duplicate":
                    cat["embeddings"]*=2
                    cat["counts"]["embeddings"]=2
                elif change=="wrong_count": cat["counts"]["searchEngines"]=2
                elif change=="missing_array": del cat["videoModels"]
                elif change=="unknown_platform": cat["decisionModels"][0]["platform"]="unsupported"
                elif change=="dimensions": cat["embeddings"][0]["dimensions"]=True
                elif change=="search_credit": cat["searchEngines"][0]["creditsPerQuery"]=-1
                elif change=="search_features": cat["searchEngines"][0]["features"]["news"]="yes"
                elif change=="enabled": cat["videoModels"][0]["enabled"]=1
                elif change=="task": cat["specialistTextModels"][0]["task"]=123
                elif change=="subtitle_type": cat["transcriptionModels"][0]["subtitleFormats"]="vtt"
                with self.assertRaises(ValueError):
                    normalize(cat)

    def test_malformed_non_tool_and_media_data_not_silently_discarded(self):
        for idx in (1,2):
            cat=self.fixture()
            cat["models"][idx]["limits"]["rpm"]=True
            with self.assertRaises(ValueError):
                normalize(cat)
