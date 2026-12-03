import json
import unittest
from unittest.mock import MagicMock, patch

from uif.handoff_store import Hold
from uif.openrouter_catalogue import (
    OpenRouterCatalogueReader, normalize_openrouter_catalogue, read_openrouter_public_metadata,
)
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.provider_discovery import ProviderReadCooldown


class OpenRouterPublicTransportTests(unittest.IsolatedAsyncioTestCase):
    catalogue = "https://openrouter.ai/api/v1/models?output_modalities=all"

    def response(self, status, headers=(), content=b'{"data":[]}'):
        connection = self.enterContext(patch("uif.openrouter_catalogue.HTTPSConnection"))
        response = MagicMock(status=status)
        response.getheader.side_effect = dict(headers).get
        response.read.return_value = content
        connection.return_value.getresponse.return_value.__enter__.return_value = response
        return connection

    async def test_uses_only_credential_free_get_and_bounds_the_response(self):
        connection = self.response(200, {"Content-Type": "application/json; charset=utf-8"})
        result = await read_openrouter_public_metadata(self.catalogue, max_bytes=16)
        self.assertEqual(result, {"status": 200, "body": {"data": []}})
        connection.assert_called_once_with("openrouter.ai", timeout=5)
        connection.return_value.request.assert_called_once_with(
            "GET", "/api/v1/models?output_modalities=all", headers={"Accept": "application/json"},
        )
        with self.assertRaisesRegex(Hold, "input_size"):
            await read_openrouter_public_metadata(self.catalogue, max_bytes=4)

    async def test_redirects_are_returned_and_never_followed(self):
        connection = self.response(302, {"Location": "https://other.example/api/v1/models"})
        result = await read_openrouter_public_metadata(self.catalogue, max_bytes=64)
        self.assertEqual(result, {"status": 302, "body": {}})
        with self.assertRaises(ValueError):
            await read_openrouter_public_metadata("https://other.example/api/v1/models", max_bytes=64)
        self.assertEqual(connection.return_value.request.call_count, 1)

    async def test_retry_after_is_scoped_to_this_public_reader(self):
        self.response(429, {"Retry-After": "45"})
        with self.assertRaises(ProviderReadCooldown) as error:
            await read_openrouter_public_metadata(self.catalogue, max_bytes=64)
        self.assertEqual(error.exception.delay_seconds, 45)


def model(identifier, **fields):
    return {"id": identifier, **fields}


def observation(identifier, *endpoints, **fields):
    return {"data": {"id": identifier, "endpoints": list(endpoints)}, **fields}


class OpenRouterCatalogueTests(unittest.TestCase):
    def test_non_text_and_deprecated_offers_stay_visible_with_specific_exclusions(self):
        decision = "perplexity/pplx-decider-v1.3:free"
        old = "provider/older-version:free"
        records = normalize_openrouter_catalogue({"data": [
            model(decision, architecture={"input_modalities": ["text"], "output_modalities": ["decision"]}),
            model(old, deprecated=True),
        ]})
        self.assertEqual(records[decision]["output_modalities"], ["decision"])
        self.assertEqual(records[decision]["exclusion"], "outside-current-text-runner")
        self.assertEqual(records[old]["exclusion"], "model-deprecated")

    def test_all_free_models_aliases_and_not_advertised_exclusions(self):
        models = {"data": [
            model("nvidia/version:free", canonical_slug="nvidia/version-20261113",
                  endpoints=["/api/v1/chat/completions"], version="20261113"),
            model("~recursive/flint-latest:free", canonical_slug="recursive/flint-v1.1"),
            model("openrouter/free"), model("openrouter/auto"),
            model("paid/model"), model("held/model"),
        ]}
        records = normalize_openrouter_catalogue(
            models,
            endpoint_observations={
                "openrouter/free": observation("openrouter/free"),
                "openrouter/auto": {"status": 404, "body": {"error": {}}},
                "~recursive/flint-latest:free": observation("~recursive/flint-latest:free"),
            },
            exclusions={"held/model": "explicit owner hold", "old/model:free": "deprecated"},
        )
        self.assertEqual(set(records), {
            "nvidia/version:free", "~recursive/flint-latest:free", "openrouter/free",
            "openrouter/auto", "held/model", "old/model:free",
        })
        self.assertEqual(records["nvidia/version:free"]["api_endpoints"], ["/api/v1/chat/completions"])
        self.assertEqual(records["~recursive/flint-latest:free"]["kind"], "variant-alias")
        self.assertEqual(records["openrouter/free"]["kind"], "router-alias")
        self.assertEqual(records["openrouter/free"]["endpoints"]["state"], "empty")
        self.assertEqual(records["openrouter/auto"]["endpoints"]["state"], "not-found")
        self.assertEqual(records["held/model"]["exclusion"], "explicit owner hold")
        self.assertFalse(records["old/model:free"]["advertised"])

    def test_pricing_is_strict_and_request_omission_remains_unknown(self):
        prices = [
            ({"prompt": "0", "completion": "0", "discount": 0}, "incomplete", "missing"),
            ({"prompt": "0.0", "completion": "0e-200", "request": "0"}, "explicit-zero", "zero"),
            ({"prompt": "0", "completion": "0", "request": 0}, "invalid", "invalid"),
            ({"prompt": "0", "completion": "0", "request": "NaN"}, "invalid", "invalid"),
            ({"prompt": "0", "completion": "0", "request": "-1"}, "invalid", "invalid"),
            ({"prompt": "0", "completion": "0", "request": "1e-9999"}, "nonzero-reported", "nonzero"),
            ({"prompt": "0", "completion": "0", "request": "0", "image": "0.1"}, "nonzero-reported", "zero"),
        ]
        identifier = "example/model:free"
        for pricing, state, request in prices:
            with self.subTest(pricing=pricing):
                record = normalize_openrouter_catalogue({"data": [model(identifier, pricing=pricing)]})[identifier]
                self.assertEqual(record["pricing"]["state"], state)
                self.assertEqual(record["pricing"]["fields"]["request"]["state"], request)

    def test_endpoint_data_keeps_status_version_and_unknown_support(self):
        identifier = "scaledown/toolcall:free"
        record = normalize_openrouter_catalogue(
            {"data": [model(identifier, deprecated=True, expiration_date="2026-12-31")]},
            endpoint_observations={identifier: observation(
                identifier, {"provider_name": "ScaleDown", "tag": "scaledown", "status": -2,
                             "model_id": "versioned-model", "service_tier": "free",
                             "supported_parameters": ["tools"], "context_length": 8192}
            )},
        )[identifier]
        self.assertTrue(record["deprecated"])
        self.assertEqual(record["expiration_date"], "2026-12-31")
        self.assertIsNone(record["capabilities"]["tools"])
        self.assertEqual(record["stage_hints"], [])
        endpoint = record["endpoints"]["records"][0]
        self.assertEqual(endpoint["status"], -2)
        self.assertEqual(endpoint["model_id"], "versioned-model")
        self.assertEqual(endpoint["service_tier"], "free")
        self.assertTrue(endpoint["capabilities"]["tools"])

    def test_stage_hints_only_reflect_advertised_features(self):
        identifier = "example/multimodal:free"
        record = normalize_openrouter_catalogue({"data": [model(
            identifier, architecture={"input_modalities": ["image", "text"], "output_modalities": ["text"]},
            context_length=8192, supported_parameters=["tools", "response_format", "structured_outputs"],
        )]})[identifier]
        self.assertEqual(record["stage_hints"], ["assess", "investigate", "independent-review"])
        self.assertEqual(record["input_modalities"], ["image", "text"])
        self.assertEqual(record["context_length"], 8192)
        self.assertNotIn("eligibility", record)

    def test_fingerprint_is_stable_under_order_and_runtime_telemetry(self):
        identifier = "example/version:free"
        first = {"tag": "a", "status": 0, "supported_parameters": ["tools", "response_format"]}
        second = {"tag": "b", "status": -2}
        models = {"data": [model(identifier, canonical_slug="example/version-20261101")]}
        one = normalize_openrouter_catalogue(
            models, endpoint_observations={identifier: observation(identifier, first, second)},
        )[identifier]["fingerprint"]
        two = normalize_openrouter_catalogue(
            {**models, "refreshed_at": "later"}, endpoint_observations={
                identifier: observation(identifier, second, {
                    **first, "latency_30m": 9, "uptime_last_30m": 2,
                    "supported_parameters": list(reversed(first["supported_parameters"])),
                }),
            },
        )[identifier]["fingerprint"]
        changed = normalize_openrouter_catalogue(
            models, endpoint_observations={identifier: observation(identifier, first, {**second, "status": 0})},
        )[identifier]["fingerprint"]
        self.assertEqual(one, two)
        self.assertNotEqual(one, changed)

    def test_malformed_or_mismatched_observation_does_not_claim_absence(self):
        identifier = "example/model:free"
        models = {"data": [model(identifier)]}
        for observed, expected in [
            (None, "unobserved"), (observation("other/model"), "identity-mismatch"),
            ({"data": {"id": identifier}}, "malformed"),
            ({"status": 429}, "unavailable"), ({"status": 410}, "gone"),
        ]:
            with self.subTest(observed=observed):
                record = normalize_openrouter_catalogue(models, endpoint_observations={identifier: observed})[identifier]
                self.assertEqual(record["endpoints"]["state"], expected)


class OpenRouterRefreshTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 100
        self.identifier = "~recursive/flint-latest:free"
        self.aggregate = {"data": [
            model(self.identifier, canonical_slug="recursive/flint-v1.1"),
            model("openrouter/auto", pricing={"prompt": "-1", "completion": "-1"}),
        ]}
        self.endpoint = observation(self.identifier, {"tag": "runner", "status": 0})
        self.urls = []
        self.catalogue = OpenRouterCatalogueReader(
            self.get_json, clock=lambda: self.now,
            planner=ProviderCatalogueRefresh("openrouter", 600),
            aggregate_seconds=100, endpoint_seconds=300, endpoint_batch=1,
        )
        self.adapter = self.catalogue.metadata_adapter("candidate-openrouter")

    async def get_json(self, url, *, max_bytes):
        self.assertTrue(url.startswith("https://openrouter.ai/api/v1/models"))
        self.urls.append(url)
        if url.endswith("?output_modalities=all"):
            self.assertLessEqual(max_bytes, 8 * 1024 * 1024)
            return self.aggregate
        self.assertIn("/~recursive/flint-latest%3Afree/endpoints", url)
        self.assertLessEqual(max_bytes, 1024 * 1024)
        if isinstance(self.endpoint, Exception):
            raise self.endpoint
        return self.endpoint

    async def test_one_existing_poll_reuses_unchanged_endpoint_and_excludes_paid_auto(self):
        first = await self.adapter.read()
        self.assertEqual(len(self.urls), 2)
        json.dumps(self.adapter.describe(first, now=self.now))
        self.assertEqual(first["records"]["openrouter/auto"]["exclusion"], "dynamic-router-may-select-paid-models")
        self.assertNotIn("openrouter/auto", {entry.identity for entry in first["catalogue_delta"].requalify})
        self.now += 20
        polled = await self.adapter.read()
        self.assertEqual(polled["records"], first["records"])
        self.assertEqual(len(self.urls), 2)
        self.now += 80
        refreshed = await self.adapter.read()
        self.assertEqual(len(self.urls), 3)
        self.assertEqual(refreshed["records"][self.identifier]["fingerprint"], first["records"][self.identifier]["fingerprint"])
        self.assertEqual(refreshed["records"][self.identifier]["endpoint_evidence"]["observed_at"], 100)
        self.now += 200
        await self.adapter.read()
        self.assertEqual(len(self.urls), 5)

    async def test_changed_model_refetch_retains_last_good_on_errors(self):
        first = await self.adapter.read()
        self.now += 100
        self.aggregate["data"][0]["canonical_slug"] = "recursive/flint-v1.2"
        self.endpoint = {"status": 404, "body": {}}
        changed = await self.adapter.read()
        self.assertEqual(len(self.urls), 4)
        self.assertEqual(changed["records"][self.identifier]["endpoints"], first["records"][self.identifier]["endpoints"])
        self.assertEqual(changed["records"][self.identifier]["endpoint_evidence"], {
            "state": "latched", "observed_at": 100, "last_attempt_at": 200,
            "last_attempt_state": "not-found", "last_http_status": 404,
        })
        self.now += 100
        self.aggregate = {"has_more": True, "data": []}
        partial = await self.adapter.read()
        self.assertEqual(len(self.urls), 5)
        self.assertEqual(partial["aggregate_state"], "latched")
        self.assertEqual(set(partial["records"]), set(first["records"]))
        self.assertEqual(partial["catalogue_delta"].removed, ())

    async def test_retry_after_holds_entire_metadata_reader_without_losing_rows(self):
        self.endpoint = ProviderReadCooldown(500)
        held = await self.adapter.read()
        self.assertEqual(held["records"][self.identifier]["endpoint_evidence"]["last_attempt_state"], "throttled")
        self.now += 300
        latest = await self.adapter.read()
        self.assertEqual(latest["aggregate_state"], "latched")
        self.assertEqual(len(self.urls), 2)
        self.now += 200
        self.endpoint = observation(self.identifier)
        result = await self.adapter.read()
        self.assertEqual(len(self.urls), 4)
        self.assertEqual(result["records"][self.identifier]["endpoint_evidence"]["state"], "observed")

    async def test_actual_flint_alias_retarget_updates_metadata_without_routes(self):
        self.endpoint = observation(self.identifier)
        first = await self.adapter.read()
        self.assertEqual(first["records"][self.identifier]["endpoints"]["state"], "empty")
        self.assertEqual(first["catalogue_delta"].requalify, ())
        self.aggregate["data"][0]["canonical_slug"] = "recursive/flint-v1.2"
        self.now += 100
        retargeted = await self.adapter.read()
        self.assertEqual(len(self.urls), 4)
        self.assertNotEqual(first["records"][self.identifier]["model_fingerprint"],
                            retargeted["records"][self.identifier]["model_fingerprint"])
        self.assertEqual(retargeted["records"][self.identifier]["canonical_slug"], "recursive/flint-v1.2")
        self.assertEqual(retargeted["catalogue_delta"].requalify, ())

    async def test_endpoint_only_version_change_queues_requalification_at_ttl(self):
        identity = "baidu/ernie-5.5-flash-preview:free"
        self.aggregate = {"data": [model(identity, canonical_slug=identity)]}
        calls = []
        original_version = "baidu/ernie-5.5-flash-preview-20261110:free"
        version = original_version

        async def read(url, *, max_bytes):
            calls.append(url)
            if url.endswith("?output_modalities=all"):
                return self.aggregate
            return observation(identity, {
                "name": f"Baidu | {version}",
                "model_id": identity, "model_name": "ERNIE 5.5 Flash Preview", "tag": "baidu",
            })

        planner = ProviderCatalogueRefresh("openrouter", 600)
        adapter = OpenRouterCatalogueReader(read, clock=lambda: self.now, planner=planner,
                                             aggregate_seconds=100, endpoint_seconds=300).metadata_adapter("metadata")
        original = await adapter.read()
        record = original["records"][identity]
        endpoint = record["endpoints"]["records"][0]
        self.assertEqual(endpoint["model_id"], identity)
        self.assertEqual(endpoint["model_name"], "ERNIE 5.5 Flash Preview")
        self.assertEqual(endpoint["versioned_model_id"], original_version)
        version = "baidu/ernie-5.5-flash-preview-20261204:free"
        self.now += 100
        before_ttl = await adapter.read()
        self.assertEqual(len(calls), 3)
        self.assertEqual(before_ttl["records"][identity]["fingerprint"], record["fingerprint"])
        self.now += 200
        after_ttl = await adapter.read()
        self.assertEqual(len(calls), 5)
        self.assertEqual(after_ttl["records"][identity]["model_fingerprint"], record["model_fingerprint"])
        self.assertNotEqual(after_ttl["records"][identity]["fingerprint"], record["fingerprint"])
        self.assertEqual([item.identity for item in after_ttl["catalogue_delta"].changed], [identity])
        self.assertEqual(after_ttl["catalogue_delta"].requalify[0].reason, "changed")

    async def test_malformed_neighbors_retain_last_good_rows_and_process_valid_changes(self):
        held = "example/held:free"
        changed = "example/changed:free"
        main = {"data": [model(held), model(changed)]}
        endpoint_status = 0

        async def read(url, *, max_bytes):
            if url.endswith("?output_modalities=all"):
                return main
            if "/held%" in url:
                return observation(held, {"tag": "held", "status": 0})
            records = [{"tag": "changed", "status": endpoint_status}]
            if endpoint_status:
                records.append({"status": -2})
            return observation(changed, *records)

        reader = OpenRouterCatalogueReader(
            read, clock=lambda: self.now, planner=ProviderCatalogueRefresh("openrouter", 600),
            aggregate_seconds=100, endpoint_seconds=200,
        )
        first = await reader.read()
        main = {"data": [model(held, pricing=["malformed"]), model(changed, canonical_slug="example/valid-retarget")]}
        endpoint_status = 1
        self.now += 100
        partial = await reader.read()
        self.assertEqual(partial["aggregate_state"], "partial")
        self.assertEqual(partial["quarantined_model_rows"], 1)
        self.assertEqual(partial["catalogue_delta"].removed, ())
        self.assertEqual(partial["records"][held]["endpoints"], first["records"][held]["endpoints"])
        record = partial["records"][changed]
        self.assertEqual(record["canonical_slug"], "example/valid-retarget")
        self.assertEqual(record["endpoint_evidence"]["state"], "latched")
        self.assertEqual(record["endpoints"], first["records"][changed]["endpoints"])
        diagnostic = record["partial_endpoint_observation"]
        self.assertEqual(diagnostic["quarantined_rows"], 1)
        self.assertEqual(diagnostic["records"][0]["status"], 1)

    def test_bare_zero_token_model_has_unknown_request_and_no_admission(self):
        identifier = "provider/new-image-model"
        records = normalize_openrouter_catalogue({"data": [
            model(identifier, pricing={"prompt": "0", "completion": "0"},
                  architecture={"input_modalities": ["text"], "output_modalities": ["image"]}),
            model("provider/paid-image-model", pricing={"prompt": "0", "completion": "0", "image": "0.1"}),
        ]})
        self.assertEqual(list(records), [identifier])
        self.assertEqual(records[identifier]["kind"], "zero-token-pricing")
        self.assertEqual(records[identifier]["pricing"]["state"], "incomplete")
        self.assertEqual(records[identifier]["stage_hints"], [])
