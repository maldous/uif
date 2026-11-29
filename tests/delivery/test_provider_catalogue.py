import dataclasses
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.openrouter_catalogue import _read_catalogue
from uif.provider_discovery import ProviderReadCooldown
from uif.stokowski_cloudflare.launcher import no_route_provider_discovery

from uif.provider_catalogue import normalize_model_catalogue as observe
from uif.provider_pool import ProviderRoute


class CatalogueTests(unittest.TestCase):
    def test_known_wire_shapes(self):
        model = "vendor/test:free"
        for shape, payload in (
            ("openai-models", {"data": [{"id": model, "api_key": "ignored"}]}),
            ("openai-model", {"id": model}),
            ("gemini-model", {"name": "models/" + model}),
            ("gemini-models", {"models": [{"name": "models/" + model}]}),
            ("cloudflare-workers-ai", {"success": True, "result": [{"name": model}]}),
            ("codex-app-server", {"data": [{"model": model, "id": "client alias"}]}),
            ("ollama-tags", {"models": [{"name": model}]}),
            ("windmill-model-audit", {"provider": "nous", "status": "catalog_verified_not_inference",
                                     "inference_calls": 0, "model_ids": [model]}),
        ):
            with self.subTest(shape=shape):
                observation = observe(shape, payload)
                self.assertEqual(dataclasses.asdict(observation), {
                    "models": (model,), "complete": shape == "ollama-tags"})
                route = ProviderRoute("id", "provider", "client", model,
                                      "", "", "", "", "", "", "", frozenset())
                self.assertTrue(observation.lists(route))
                self.assertFalse(observation.lists(dataclasses.replace(route, model="other")))

    def test_partial_or_empty_is_not_complete(self):
        result = observe("gemini-models", {"models": [], "nextPageToken": "ignored"})
        self.assertEqual(result.models, ())
        self.assertFalse(result.complete)

    def test_xai_language_models_records_only_explicit_ids(self):
        model = "grok-test-snapshot"
        result = observe("xai-language-models", {"models": [{
            "id": model, "aliases": ["grok-latest"], "input_modalities": ["text"],
            "prompt_text_token_price": 0, "completion_text_token_price": 0,
        }]})
        self.assertEqual(dataclasses.asdict(result), {"models": (model,), "complete": False})

    def test_invalid_input_never_becomes_a_positive_observation(self):
        for shape, payload in (
            ("some-url", {"data": [{"id": "some-model"}]}),
            ("openai-models", {"data": [{"id": "test/../paid"}]}),
            ("openai-models", {"data": [{"id": "https://provider.example/model"}]}),
            ("openai-models", {"data": [{"id": "\n"}]}),
            ("openai-models", {"data": [{"id": "a" * 193}]}),
            ("openai-models", {"data": [{"id": "a"}] * 4097}),
            ("xai-language-models", {"data": [{"id": "grok-test"}]}),
            ("xai-language-models", {"models": [{"aliases": ["grok-test"]}]}),
            ("gemini-models", {"models": [{"name": "model"}]}),
            ("cloudflare-workers-ai", {"success": False, "result": []}),
            ("windmill-model-audit", {"provider": "deepseek", "status": "balance_metadata_verified",
                                     "inference_calls": 0, "model_ids": ["anything"]}),
        ):
            with self.subTest(shape=shape):
                with self.assertRaises(ValueError):
                    observe(shape, payload)


class OpenRouterCatalogueTests(unittest.IsolatedAsyncioTestCase):
    @patch("uif.openrouter_catalogue.HTTPSConnection")
    async def test_opt_in_idle_reader_uses_public_catalogue_without_sender(self, https):
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.getheader.return_value = "application/json; charset=utf-8"
        response.read.return_value = b'{"data":[{"id":"vendor/test:free"},{"id":"vendor/paid@preview"}]}'
        discovery = no_route_provider_discovery(openrouter_catalogue=True)
        adapter = next(item for item in discovery.diagnostics if item.route_id == "candidate-openrouter")
        observation = await adapter.read()
        self.assertEqual(observation.models, ("vendor/test:free",))
        self.assertEqual(adapter.describe(observation, now=0)["dispatch_hold"], "catalogue-only")
        self.assertEqual(discovery.adapters, ())
        https.assert_called_once_with("openrouter.ai", timeout=5)
        connection.request.assert_called_once_with("GET", "/api/v1/models", headers={"Accept": "application/json"})
        connection.close.assert_called_once()

    @patch("uif.openrouter_catalogue.HTTPSConnection")
    def test_rate_limit_is_local_to_reader_and_does_not_read_body(self, https):
        response = https.return_value.getresponse.return_value.__enter__.return_value
        response.status = 429
        response.getheader.return_value = "35"
        with self.assertRaises(ProviderReadCooldown) as limited:
            _read_catalogue()
        self.assertEqual(limited.exception.delay_seconds, 35)
        response.read.assert_not_called()

    @patch("uif.openrouter_catalogue.HTTPSConnection")
    def test_redirect_is_refused_without_reading_body(self, https):
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 302
        with self.assertRaisesRegex(Hold, "openrouter_catalogue_unavailable"):
            _read_catalogue()
        self.assertEqual(connection.request.call_count, 1)
        response.read.assert_not_called()
