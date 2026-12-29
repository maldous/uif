"""Provider capacity derives only from explicit observations."""

import unittest

from uif.ops_capacity import PROVIDERS, STATES, provider_capacity


class CapacityTests(unittest.TestCase):
    def test_default_rows_are_distinct_and_unknown(self):
        rows = provider_capacity()["items"]
        self.assertEqual(tuple(row["name"] for row in rows), PROVIDERS)
        for row in rows:
            self.assertEqual(row["state"], "unknown")
            for field in (
                "configured",
                "authenticated",
                "reachable",
                "eligible",
                "available",
                "observed_at",
            ):
                self.assertIsNone(row[field])

    def test_every_explicit_state_survives_and_does_not_imply_facts(self):
        observations = [
            {
                "name": "Approved provider",
                "state": state,
                "observed_at": "2026-12-29T00:30:00Z",
            }
            for state in sorted(STATES)
        ]
        items = [
            row
            for row in provider_capacity(observations)["items"]
            if row["name"] == "Approved provider"
        ]
        self.assertEqual([row["state"] for row in items], sorted(STATES))
        self.assertTrue(all(row["available"] is None for row in items))

    def test_same_provider_and_model_have_distinct_owner_labels(self):
        rows = provider_capacity(
            [
                {
                    "name": "OpenRouter",
                    "model": "fixture/model:free",
                    "account_label": "delivery",
                },
                {
                    "name": "OpenRouter",
                    "model": "fixture/model:free",
                    "account_label": "operations",
                },
                {
                    "name": "OpenRouter",
                    "model": "fixture/model:free",
                    "account_label": "private.fixture/password",
                    "account": "unapproved-provider-id",
                },
            ]
        )["items"]
        selected = [row for row in rows if row["name"] == "OpenRouter"]
        self.assertEqual(
            [row["account_label"] for row in selected], ["delivery", "operations", None]
        )
        self.assertNotIn("private.fixture/password", repr(selected))
        self.assertNotIn("unapproved-provider-id", repr(selected))

    def test_untimed_operational_claims_become_unknown(self):
        for state in (
            "available",
            "throttled",
            "exhausted",
            "authenticated",
            "eligible",
        ):
            with self.subTest(state=state):
                row = provider_capacity(
                    [
                        {
                            "name": "OpenRouter",
                            "state": state,
                            "available": True,
                            "reachable": True,
                            "authenticated": True,
                            "eligible": True,
                            "last_verified_at": "2026-12-29T00:30:00Z",
                            "observed_at": "2026-12-29",
                            "requests_remaining": 4,
                            "quotas": [{"unit": "requests", "remaining": 4}],
                        }
                    ]
                )["items"][2]
                self.assertEqual(row["state"], "unknown")
                for field in (
                    "available",
                    "reachable",
                    "authenticated",
                    "eligible",
                    "requests_remaining",
                ):
                    self.assertIsNone(row[field])
                self.assertIsNone(row["quotas"][0]["remaining"])
                self.assertEqual(row["last_verified_at"], "2026-12-29T00:30:00Z")

    def test_explicit_configured_status_survives_without_observation_time(self):
        row = provider_capacity(
            [
                {
                    "name": "OpenRouter",
                    "state": "configured",
                    "configured": True,
                    "supported": True,
                }
            ]
        )["items"][2]
        self.assertEqual(row["state"], "configured")
        self.assertTrue(row["configured"])
        self.assertTrue(row["supported"])
        self.assertIsNone(row["available"])

    def test_observed_quota_does_not_infer_pricing_or_availability(self):
        observed = "2026-12-29T00:30:00Z"
        reset = "2026-12-29T00:00:00Z"
        observation = {
            "name": "OpenRouter",
            "state": "exhausted",
            "authenticated": True,
            "available": False,
            "model": "fixture/model:free",
            "context_window": 65_536,
            "last_verified_at": observed,
            "remaining": 0,
            "observed_at": observed,
            "reset_at": reset,
            "latency_ms": 125,
            "capabilities": ["text", "max_tokens"],
            "reasoning_levels": ["low", "medium"],
            "error_rate": 0.25,
            "cost": 0,
            "currency": "USD",
            "quotas": [
                {
                    "unit": "requests",
                    "window": "daily",
                    "remaining": 0,
                    "reset_at": reset,
                }
            ],
            "credential": "fixture-only secret",
        }
        result = provider_capacity([observation])
        row = next(row for row in result["items"] if row["name"] == "OpenRouter")
        self.assertEqual(row["state"], "exhausted")
        self.assertFalse(row["available"])
        self.assertTrue(row["authenticated"])
        for field in (
            "model",
            "capabilities",
            "reasoning_levels",
            "context_window",
            "last_verified_at",
            "observed_at",
            "cost",
            "latency_ms",
            "error_rate",
        ):
            self.assertEqual(row[field], observation[field])
        self.assertEqual(row["quotas"][0]["remaining"], 0)
        self.assertEqual(row["quotas"][0]["observed_at"], observed)
        self.assertEqual(row["quotas"][0]["reset_at"], reset)
        self.assertIsNone(row["supported"])
        self.assertNotIn("fixture-only secret", repr(result))

    def test_malformed_and_unobserved_values_remain_unknown(self):
        row = provider_capacity(
            [
                {
                    "name": "Codex/ChatGPT",
                    "state": ["unknown"],
                    "error_rate": 2,
                    "context_window": True,
                    "observed_at": "2026-12-29",
                    "cost": float("nan"),
                }
            ]
        )["items"][0]
        self.assertEqual(row["state"], "unknown")
        for field in ("error_rate", "context_window", "observed_at", "cost"):
            self.assertIsNone(row[field])
