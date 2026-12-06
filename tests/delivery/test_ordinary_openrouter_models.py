"""Ordinary OpenRouter catalogue-to-worker and same-generation contract."""

from dataclasses import replace
from hashlib import sha256
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from uif.handoff_store import digest
from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.provider_pool import ProviderRoute
from uif.stokowski_ordinary_hosted_ports import ordinary_openrouter_adapter
from uif.stokowski_ordinary_openrouter import exact_openrouter_offers
from uif import stokowski_ordinary_openrouter_worker as worker


class OrdinaryOpenRouterModels(IsolatedAsyncioTestCase):
    async def test_non_fixture_pair_qualifies_exact_offer_and_reconciles_generation(self):
        clock = lambda: 100
        author_model = "fixture/cobalt-20261201:free"
        review_model = "fixture/topaz-20261202:free"
        alias = "fixture/topaz-latest:free"
        review_catalogue = "fixture/topaz:free"
        models = []
        endpoints = {}
        for model, canonical in ((author_model, author_model), (review_catalogue, review_model), (alias, review_model)):
            models.append({
                "id": model, "canonical_slug": canonical.removesuffix(":free"),
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "pricing": {"prompt": "0", "completion": "0", "request": "0"},
            })
            endpoints[model] = {"data": {"id": model, "endpoints": [{
                "name": "Fixture Upstream | " + canonical,
                "provider_name": "Fixture Upstream", "tag": "fixture-upstream", "model_id": canonical,
                "pricing": {"prompt": "0", "completion": "0", "request": "0"},
                "supported_parameters": ["tools", "response_format", "structured_outputs"],
            }]}}

        async def get(url, *, max_bytes):
            from urllib.parse import unquote

            if "output_modalities" in url:
                return {"data": models}
            return endpoints[unquote(url.split("/models/", 1)[1].removesuffix("/endpoints"))]

        reader = OpenRouterCatalogueReader(get, clock=clock, planner=ProviderCatalogueRefresh("openrouter", 300))
        snapshot = await reader.read()
        offers = exact_openrouter_offers(snapshot, role="review", now=100)
        self.assertEqual({offer.model for offer in offers}, {author_model, review_model})
        self.assertFalse(exact_openrouter_offers(snapshot, role="review", now=400))
        review = next(offer for offer in offers if offer.model == review_model)
        descriptor = {k: getattr(review, k) for k in ("model", "canonical", "upstream", "provider_slug", "endpoint_id", "role")}
        route = ProviderRoute("review", "openrouter", "opencode", review_model,
                              "a" * 64, "b" * 64, "c" * 64, digest(descriptor),
                              "workspace", "project", "maldous/uif", frozenset({"review"}))

        async def account(offer):
            self.assertEqual(offer, review)
            return {**descriptor, "same_key": True, "zero_cap": True, "remaining": 1,
                    "credential_epoch_sha256": route.credential_epoch_sha256,
                    "observed_at": 100, "expires_at": 180}

        adapter = ordinary_openrouter_adapter(route, catalogue=lambda: snapshot, account=account, clock=clock)
        row = adapter.project(await adapter.read(), None)
        self.assertTrue(row.can_reserve)
        self.assertEqual(row.openrouter_offer, review)
        response = {"id": "gen-fixture-topaz", "model": review_catalogue, "provider": review.upstream,
                    "usage": {"cost": 0}, "choices": [{"finish_reason": "stop"}]}
        receipt = {"id": response["id"], "model": review.canonical, "provider_name": review.upstream,
                   "total_cost": 0}
        captured = []
        epoch = sha256(b"fixture").hexdigest()
        with (
            patch.object(worker, "_key", return_value=b"fixture"),
            patch("uif.stokowski_trial_openrouter_readback.KEY_SHA256", sha256(b"fixture").hexdigest()),
            patch.object(worker.time, "time", return_value=100),
            patch.object(worker, "ordinary_account", return_value={"remaining": 1}) as eligibility,
            patch.object(worker, "HTTPSConnection") as transport,
            patch("uif.stokowski_trial_openrouter_readback._get", return_value=receipt),
        ):
            connection = transport.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = json.dumps(response).encode()
            actual, generation = worker.run_ordinary_readonly(
                review, "fixture prompt", retain=captured.append, credential_epoch_sha256=epoch,
            )
            self.assertEqual(actual, captured[0])
            self.assertEqual(generation, receipt)
            sent = json.loads(connection.request.call_args.kwargs["body"])
            self.assertEqual(sent["model"], review_model)
            self.assertEqual(sent["provider"]["only"], [review.provider_slug])
            self.assertEqual(sent["provider"]["max_price"], {"prompt": 0, "completion": 0, "request": 0})
            self.assertFalse(sent["provider"]["allow_fallbacks"])
            self.assertEqual(worker.run_ordinary_readonly(
                review, "fixture prompt", original_response=actual, credential_epoch_sha256=epoch,
            )[1], receipt)
            connection.request.assert_called_once()
            eligibility.return_value = {"remaining": 0}
            with self.assertRaises(Unavailable):
                worker.run_ordinary_readonly(
                    review, "fixture prompt", retain=captured.append, credential_epoch_sha256=epoch,
                )
            connection.request.assert_called_once()
            # Account/catalogue evidence was read, but custody changed before
            # the POST: this is a proved no-send disposition.
            eligibility.return_value = {"remaining": 1}
            with self.assertRaises(Unavailable):
                worker.run_ordinary_readonly(
                    review, "fixture prompt", retain=captured.append, credential_epoch_sha256=epoch,
                    assert_current=lambda: False,
                )
            connection.request.assert_called_once()
            # Once the POST returns, a changed Core fence is uncertain and
            # cannot be reclassified as a safe no-send.
            fences = iter((True, False))
            with self.assertRaises(UnconfirmedTurn):
                worker.run_ordinary_readonly(
                    review, "fixture prompt", retain=captured.append, credential_epoch_sha256=epoch,
                    assert_current=lambda: next(fences),
                )
            self.assertEqual(connection.request.call_count, 2)
            # An ACK may have been attempted while the exact offer elapsed;
            # the worker must still prove no POST happened after that point.
            with patch.object(worker.time, "time", side_effect=(review.observed_at, review.expires_at)):
                with self.assertRaises(Unavailable):
                    worker.run_ordinary_readonly(
                        review, "fixture prompt", retain=captured.append, credential_epoch_sha256=epoch,
                        assert_current=lambda: True, authorize_send=lambda: True,
                    )
            self.assertEqual(connection.request.call_count, 2)
            with patch("uif.stokowski_trial_openrouter_readback._get", return_value={**receipt, "total_cost": 0.1}):
                with self.assertRaises(UnconfirmedTurn):
                    worker.run_ordinary_readonly(
                        review, "fixture prompt", original_response=actual, credential_epoch_sha256=epoch,
                    )
            self.assertFalse(worker.verified_ordinary_generation(review, {**response, "model": alias}, receipt))
            self.assertFalse(worker.verified_ordinary_generation(review, response, {**receipt, "model": review_catalogue}))
            self.assertFalse(worker.verified_ordinary_generation(replace(review, upstream="Wrong"), response, receipt))
