"""Offline qualification of the configured assistant and its live admission gates."""

import json
import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

import test_ops_openrouter_chat as openrouter_fixture
from test_ops_core import PRIVATE_MARKER, fixture

from uif.ops_chat import Chat
from uif.ops_core import Core
from uif.ops_inference import configure

REVISION = "c" * 40
PROJECT = "sample-operations"
ACTOR = {
    "actor": "operator",
    "human": True,
    "role": "operator",
    "conversation": "synthetic-browser-scope",
}
ANSWER = "Open Overview and compare the last scan with the observation time."
QUESTION = "Where is the overview? SyntheticCanary9572"
KEY = "/api/v1/key"


class InferenceConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.journal, self.operation = fixture(self.root)
        self.addCleanup(self.journal.close)
        self.set_status()
        self.stop = Event()
        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)
        self.grant = self.config / "operations-chat.json"
        self.delivery = self.config / "delivery.json"
        self.credentials = self.root / "credentials"
        self.credentials.mkdir(mode=0o700)
        self.write_private(self.credentials / "openrouter", "fixture-credential")
        self.write_private(
            self.delivery, json.dumps({"hosted_public_scope": True, "deferred": []})
        )
        self.expiry = datetime.now(UTC) + timedelta(hours=1)
        self.write_grant()
        self.enterContext(patch("uif.service.CONFIG", self.config))
        self.enterContext(
            patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(self.credentials)})
        )

        # Reuse the provider tests' lock-aware HTTPS double and socket guard.
        self.provider = openrouter_fixture.DiscoveryTests()
        self.addCleanup(self.provider.doCleanups)
        self.provider.setUp()
        self.provider.reply["choices"][0]["message"]["content"] = json.dumps(
            {"answer": ANSWER, "references": ["overview"]}
        )
        self.core = Core(
            self.root / "state.db",
            REVISION,
            {"id": PROJECT, "name": "Synthetic project"},
            Mock(),
            Mock(),
            Mock(),
            Chat(),
        )

    @staticmethod
    def write_private(path, text):
        path.touch(mode=0o600)
        path.write_text(text, encoding="utf-8")

    def write_grant(self, **changes):
        grant = {
            "release": REVISION,
            "expires": self.expiry.isoformat(),
            "openrouter_free": True,
            "codex_metadata": False,
            "reserve_requests": 1,
        } | changes
        self.write_private(self.grant, json.dumps(grant))

    def set_status(self, *, active=False, stale=False):
        now = datetime.now(UTC)
        scan = now - timedelta(minutes=5) if stale else now
        with self.journal.db:
            self.journal.db.execute(
                "update activation set last_sync=?", (scan.isoformat(),)
            )
            self.journal.db.execute(
                "update operations set state=? where id=?",
                ("review" if active else "done", self.operation["id"]),
            )

    def ask(self):
        return self.core.call(ACTOR, "ask", {"project": PROJECT, "question": QUESTION})

    def capacity(self):
        result = self.core.call(ACTOR, "get_provider_capacity", {})
        return next(row for row in result["items"] if row["name"] == "OpenRouter")

    def intercept_provider_response(self, after_request):
        def connect(host, *, timeout):
            connection = self.provider.connect(host, timeout=timeout)
            original = connection.request.side_effect

            def request(method, path, body, headers):
                original(method, path, body, headers)
                after_request(path)

            connection.request.side_effect = request
            return connection

        return patch("uif.ops_openrouter_chat.HTTPSConnection", connect)

    def test_configuration_and_dashboard_are_passive_then_idle_ask_uses_real_adapter(
        self,
    ):
        self.assertTrue(configure(self.core, self.config, self.stop))
        self.assertIsNone(self.capacity()["available"])
        self.assertEqual(self.provider.calls, [])

        result = self.ask()
        self.assertTrue(result["generated"])
        self.assertEqual(result["answer"], ANSWER)
        self.assertEqual(result["references"], ["overview"])
        self.assertEqual(result["observation"]["release"], REVISION)
        self.assertEqual(result["observation"]["active"], 0)
        self.assertEqual(result["observation"]["scans"], 7)
        (body,) = self.provider.posts
        self.assertEqual(body["provider"]["only"], ["fixture/free"])
        self.assertIs(body["provider"]["allow_fallbacks"], False)
        self.assertEqual(set(body["provider"]["max_price"].values()), {0})
        self.assertEqual(self.provider.calls[-2:], [KEY, "/api/v1/chat/completions"])
        prompt = json.dumps(body["messages"])
        for value in (
            "SyntheticCanary9572",
            PRIVATE_MARKER,
            REVISION,
            PROJECT,
            self.operation["id"],
        ):
            self.assertNotIn(value, prompt)
        observed = self.provider.calls.copy()
        self.assertEqual(self.capacity()["state"], "available")
        self.assertEqual(self.provider.calls, observed)

    def test_missing_or_inapplicable_grants_leave_local_guide_available(self):
        self.grant.unlink()
        self.assertFalse(configure(self.core, self.config, self.stop))
        for change in (
            {"release": "d" * 40},
            {"expires": "2000-01-01T00:00:00+00:00"},
            {"openrouter_free": False},
            {"reserve_requests": 0},
        ):
            with self.subTest(change=change):
                self.write_grant(**change)
                self.assertFalse(configure(self.core, self.config, self.stop))
        self.assertIsNone(self.core.availability)
        result = self.ask()
        self.assertFalse(result["generated"])
        self.assertIn("overview", result["references"])
        self.assertEqual(self.provider.calls, [])

    def test_standby_never_loads_the_grant_or_infers(self):
        self.core.standby = True
        self.write_grant(codex_metadata=True, codex_models=["gpt-example"])
        with patch("uif.ops_inference._grant") as read_grant:
            self.assertFalse(configure(self.core, self.config, self.stop))
            read_grant.assert_not_called()
        self.assertEqual(self.core.status()["state"], "standby")
        self.assertFalse(self.ask()["generated"])
        self.assertEqual(self.provider.calls, [])

    def test_busy_stale_or_stopped_coordinator_does_not_discover(self):
        self.assertTrue(configure(self.core, self.config, self.stop))
        for status in ({"active": True}, {"stale": True}):
            with self.subTest(status=status):
                self.set_status(**status)
                self.assertFalse(self.ask()["generated"])
                self.assertEqual(self.provider.calls, [])
        self.set_status()
        self.stop.set()
        self.assertFalse(self.ask()["generated"])
        self.assertEqual(self.provider.calls, [])

    def test_expired_grant_or_changed_delivery_policy_disallows_next_turn(self):
        self.assertTrue(configure(self.core, self.config, self.stop))
        with patch("uif.ops_inference.datetime", wraps=datetime) as clock:
            clock.now.return_value = self.expiry
            self.assertFalse(self.ask()["generated"])
        self.assertEqual(self.provider.calls, [])
        self.write_private(
            self.delivery, json.dumps({"hosted_public_scope": False, "deferred": []})
        )
        self.assertFalse(self.ask()["generated"])
        self.assertEqual(self.provider.calls, [])

    def test_later_route_policy_addition_disables_legacy_chat(self):
        self.assertTrue(configure(self.core, self.config, self.stop))
        self.write_private(
            self.delivery,
            json.dumps({"hosted_public_scope": True, "deferred": [],
                        "inference_routes": [["fixture/model:free", "fixture/free"]]}),
        )
        self.assertFalse(self.ask()["generated"])
        self.assertEqual(self.provider.calls, [])

    def test_removing_route_policy_after_final_quota_read_prevents_post(self):
        settings = {"hosted_public_scope": True, "deferred": []}
        self.write_private(
            self.delivery,
            json.dumps(settings | {"inference_routes": [["fixture/model:free", "fixture/free"]]}),
        )
        self.assertTrue(configure(self.core, self.config, self.stop))

        def remove_policy(path):
            if path == KEY and self.provider.calls.count(KEY) == 3:
                self.write_private(self.delivery, json.dumps(settings))

        with self.intercept_provider_response(remove_policy):
            self.assertFalse(self.ask()["generated"])
        self.assertEqual(self.provider.calls.count(KEY), 3)
        self.assertEqual(self.provider.calls[-1], KEY)
        self.assertEqual(self.provider.posts, [])

    def test_live_grant_revocation_interrupts_discovery_before_other_adapters(self):
        self.write_grant(codex_metadata=True)
        self.assertTrue(configure(self.core, self.config, self.stop))

        def revoke(path):
            if path == KEY and self.grant.exists():
                self.grant.unlink()

        with (
            self.intercept_provider_response(revoke),
            patch("uif.ops_codex_chat.CodexChat.discover") as codex,
        ):
            result = self.ask()
        self.assertFalse(result["generated"])
        self.assertEqual(self.provider.calls, [KEY])
        self.assertEqual(self.provider.posts, [])
        codex.assert_not_called()

    def test_stop_after_final_quota_read_prevents_submission(self):
        self.assertTrue(configure(self.core, self.config, self.stop))

        def stop_before_post(path):
            if path == KEY and self.provider.calls.count(KEY) == 3:
                self.stop.set()

        with self.intercept_provider_response(stop_before_post):
            result = self.ask()
        self.assertTrue(self.stop.is_set())
        self.assertFalse(result["generated"])
        self.assertEqual(self.provider.calls.count(KEY), 3)
        self.assertEqual(self.provider.calls[-1], KEY)
        self.assertEqual(self.provider.posts, [])

    def test_revoked_browser_stops_the_last_outbound_call(self):
        from uif.ops_inference import browser_active

        self.assertTrue(configure(self.core, self.config, self.stop))
        binding = browser_active.set(lambda: self.provider.calls.count(KEY) < 3)
        try:
            self.assertFalse(self.ask()["generated"])
        finally:
            browser_active.reset(binding)
        self.assertEqual(self.provider.calls.count(KEY), 3)
        self.assertEqual(self.provider.posts, [])

    def test_private_provider_observation_never_becomes_the_prompt(self):
        self.assertTrue(configure(self.core, self.config, self.stop))
        self.provider.reply["choices"][0]["message"]["content"] = json.dumps(
            {"answer": "Open Providers.", "references": ["providers"]}
        )
        response = self.core.call(
            ACTOR,
            "ask",
            dict(project=PROJECT, question="Which models are available? PrivateCanary"),
        )
        self.assertTrue(response["generated"])
        self.assertEqual(response["capacity"][0]["state"], "available")
        self.assertNotIn("PrivateCanary", str(self.provider.posts))
        self.assertNotIn("requests_remaining", str(self.provider.posts))
        self.assertNotIn("observed_at", str(self.provider.posts))

    def test_unknown_subject_does_not_spend(self):
        self.assertTrue(configure(self.core, self.config, self.stop))
        result = self.core.call(
            ACTOR, "ask", dict(project=PROJECT, question="unrelated sentence")
        )
        self.assertFalse(result["generated"])
        self.assertEqual(self.provider.calls, [])

    def test_exhausted_discovery_is_visible_without_submission(self):
        self.provider.account["free_model_daily_requests"]["remaining"] = 0
        self.assertTrue(configure(self.core, self.config, self.stop))
        self.assertEqual(self.ask()["state"], "exhausted")
        self.assertEqual(self.provider.posts, [])

    def test_rate_limit_discovery_is_visible_without_submission(self):
        self.provider.status = 429
        self.assertTrue(configure(self.core, self.config, self.stop))
        self.assertEqual(self.ask()["state"], "throttled")
        self.assertEqual(self.provider.posts, [])
