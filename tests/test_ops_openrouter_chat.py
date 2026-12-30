"""Offline transport and public-evidence checks for interactive Free discovery."""

import json
import unittest
from contextlib import nullcontext
from threading import Event
from unittest.mock import Mock, patch

from uif.ops_capacity import provider_capacity
from uif.ops_chat import Chat, Prompt, Rejected, Source
from uif.ops_openrouter_chat import OpenRouterChat
from uif.worker import (
    _ACCOUNT,
    OpenRouter,
    UnexpectedBilling,
    WorkerError,
    openrouter_billing_held,
)

PUBLIC = Source("doc", "Published documentation.", "public")
PROMPT = Prompt("What is published?", (PUBLIC,), ())
PRIVATE = Source("private", "Private fixture value", "private")


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.billing_hold = Event()
        self.enterContext(patch("uif.worker._OPENROUTER_BILLING_HOLD", self.billing_hold))
        self.enterContext(
            patch("uif.ops_openrouter_chat.HTTPSConnection", self.connect)
        )
        self.client = OpenRouter("fixture-only", Mock())
        self.adapter = OpenRouterChat(self.client)
        self.calls = []
        self.posts = []
        self.account = {
            "expires_at": None,
            "limit": 0,
            "include_byok_in_limit": True,
            "free_model_daily_requests": {"remaining": 3},
        }
        self.model = {
            "id": "fixture/model:free",
            "canonical_slug": "fixture/model-v1",
            "architecture": {
                "input_modalities": ["text"],
                "output_modalities": ["text"],
            },
            "pricing": {"prompt": "0", "completion": "0", "request": "0"},
            "supported_parameters": ["tools", "max_tokens"],
            "context_length": 65536,
        }
        self.endpoint = {
            **self.model,
            "tag": "fixture/free",
            "provider_name": "Fixture",
            "status": 0,
            "max_completion_tokens": 4096,
        }
        self.inventory = [self.model]
        self.endpoints = [self.endpoint]
        self.reply = {
            "provider": "Fixture",
            "model": self.model["id"],
            "usage": {"cost": 0, "is_byok": False},
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {"answer": "Published.", "references": ["doc"]}
                        )
                    },
                }
            ],
        }
        self.status = 200
        self.lost = False

    def connect(self, host, *, timeout):
        self.assertTrue(_ACCOUNT.locked())
        self.assertEqual(host, "openrouter.ai")
        self.assertGreater(timeout, 0)
        conn = Mock()

        def request(method, path, body, headers):
            self.assertTrue(_ACCOUNT.locked())
            self.assertLessEqual(timeout, 1.5 if method == "GET" else 4.5)
            self.calls.append(path)
            if method == "POST":
                self.assertEqual(path, "/api/v1/chat/completions")
                self.posts.append(json.loads(body))
                if self.lost:
                    conn.getresponse.side_effect = TimeoutError()
                    return
                content = self.reply
            else:
                self.assertEqual(method, "GET")
                self.assertIsNone(body)
                if path == "/api/v1/key":
                    content = {"data": self.account}
                elif path == "/api/v1/models/user":
                    content = {"data": self.inventory}
                else:
                    self.assertTrue(path.endswith(":free/endpoints"))
                    name = path.removeprefix("/api/v1/models/").removesuffix(
                        "/endpoints"
                    )
                    content = {"data": {"id": name, "endpoints": self.endpoints}}
            response = conn.getresponse.return_value
            response.status = self.status
            response.length = 0
            response.read1.side_effect = [json.dumps(content).encode(), b""]

        conn.request.side_effect = request
        return conn

    def ask(self, chat):
        return chat.ask(
            "operator",
            "test",
            PROMPT.question,
            {"sources": [vars(PUBLIC), vars(PRIVATE)]},
        )

    def test_discovery_and_dashboard_do_not_submit(self):
        self.assertEqual(self.adapter.observations(), [])
        self.assertEqual(self.calls, [])
        routes = self.adapter.discover("test")
        self.assertEqual(len(routes), 1)
        self.assertTrue(routes[0].approve("operator", "test", PROMPT))
        self.assertFalse(routes[0].approve("operator", "other", PROMPT))
        obs = self.adapter.observations()
        obs[0]["state"] = "available"
        (row,) = [
            r
            for r in provider_capacity(self.adapter.observations())["items"]
            if r["name"] == "OpenRouter"
        ]
        self.assertEqual(row["state"], "eligible")
        self.assertIsNone(row["available"])
        self.assertEqual(row["requests_remaining"], 3)
        self.assertEqual(row["model"], self.model["id"])
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.posts, [])

    def test_success_uses_verified_tag_and_only_public_sources(self):
        routes = self.adapter.discover("test")
        self.assertEqual(self.ask(Chat(routes))["state"], "ineligible")
        self.assertEqual(self.posts, [])
        result = self.ask(Chat(routes, reserve=lambda _: nullcontext(True)))
        self.assertEqual(result["state"], "answered")
        (body,) = self.posts
        self.assertEqual(body["provider"]["only"], ["fixture/free"])
        self.assertIs(body["provider"]["allow_fallbacks"], False)
        self.assertEqual(body["provider"]["order"], ["fixture/free"])
        self.assertNotIn("plugins", body)
        self.assertEqual(set(body["provider"]["max_price"].values()), {0})
        self.assertNotIn("tools", body)
        self.assertNotIn(PRIVATE.text, repr(body))
        self.assertIn(PUBLIC.text, repr(body))
        self.assertEqual(self.calls[-2:], ["/api/v1/key", "/api/v1/chat/completions"])
        (observation,) = self.adapter.observations()
        self.assertEqual(observation["state"], "available")
        self.assertNotIn("requests_remaining", observation)
        self.assertNotIn(PROMPT.question, repr(observation))
        self.assertNotIn("fixture-only", repr(observation))

    def test_approved_policy_selects_only_approved_pair_and_disables_paid_defaults(self):
        model, tag = self.model["id"], self.endpoint["tag"]
        client = OpenRouter("fixture-only", Mock(), route_allowlist=[[model, tag]])
        adapter = OpenRouterChat(client)
        self.inventory = [
            {**self.model, "id": f"fixture/{i}:free"} for i in range(5)
        ] + [self.model]
        self.endpoints.append({**self.endpoint, "tag": "fixture/unapproved"})
        (route,) = adapter.discover("test")
        self.assertEqual(route.complete(PROMPT).answer, "Published.")
        self.assertEqual(
            {path for path in self.calls if path.endswith("/endpoints")},
            {f"/api/v1/models/{model}/endpoints"},
        )
        (body,) = self.posts
        self.assertEqual(body["model"], model)
        self.assertEqual(body["provider"], {
            "only": [tag], "allow_fallbacks": False, "require_parameters": True,
            "max_price": dict(prompt=0, completion=0, request=0, image=0),
        })
        self.assertEqual(body["plugins"], [
            {"id": "web", "enabled": False},
            {"id": "file-parser", "enabled": False},
            {"id": "response-healing", "enabled": False},
        ])
        self.assertNotIn("tools", body)

        restrict = client.restrict_chat

        def change_endpoint(payload):
            restricted = restrict(payload)
            restricted["provider"]["only"] = ["fixture/unapproved"]
            return restricted

        with (
            patch.object(client, "restrict_chat", side_effect=change_endpoint),
            self.assertRaisesRegex(Rejected, "ineligible"),
        ):
            route.complete(PROMPT)
        self.assertEqual(len(self.posts), 1)

    def test_approved_policy_rejects_catalog_duplicates_and_prefix_at_completion(self):
        model, tag = self.model["id"], self.endpoint["tag"]
        client = OpenRouter("fixture-only", Mock(), route_allowlist=[[model, tag]])
        adapter = OpenRouterChat(client)
        (route,) = adapter.discover("test")
        for tag_in_catalog in (tag, tag + "/variant"):
            with self.subTest(tag=tag_in_catalog):
                self.endpoints = [self.endpoint, {**self.endpoint, "tag": tag_in_catalog}]
                with self.assertRaisesRegex(Rejected, "ineligible"):
                    route.complete(PROMPT)
        self.assertEqual(self.posts, [])

    def test_delivery_occupancy_never_waits_or_contacts_provider(self):
        (route,) = self.adapter.discover("test")
        self.calls.clear()
        with _ACCOUNT:
            self.assertEqual(self.adapter.discover("test"), ())
            with self.assertRaisesRegex(Rejected, "busy"):
                route.verify(4096)
            with self.assertRaisesRegex(Rejected, "busy"):
                route.complete(PROMPT)
        self.assertEqual(self.calls, [])

    def test_no_direct_submission_with_private_material(self):
        (route,) = self.adapter.discover("test")
        self.calls.clear()
        prompt = Prompt("Test?", (PUBLIC, PRIVATE), ())
        self.assertFalse(route.approve("operator", "test", prompt))
        with self.assertRaisesRegex(Rejected, "ineligible"):
            route.complete(prompt)
        self.assertEqual(self.calls, [])

    def test_budget_and_account_evidence(self):
        for floor in (0, True, -1):
            with self.assertRaises(ValueError):
                OpenRouterChat(self.client, floor=floor)
        for change, state in [
            ({"free_model_daily_requests": {"remaining": 1}}, "ineligible"),
            ({"free_model_daily_requests": {"remaining": 0}}, "exhausted"),
            ({"free_model_daily_requests": {}}, "unknown"),
            ({"limit": 1}, "ineligible"),
            ({"include_byok_in_limit": False}, "ineligible"),
            ({"expires_at": "2000-01-01T00:00:00Z"}, "unauthenticated"),
        ]:
            with self.subTest(change=change), patch.dict(self.account, change):
                self.calls.clear()
                self.assertEqual(self.adapter.discover("test"), ())
                self.assertEqual(self.adapter.observations()[0]["state"], state)
                self.assertEqual(self.calls, ["/api/v1/key"])

    def test_no_route_on_unknown_incomplete_or_paid_evidence(self):
        for row in (self.model, self.endpoint):
            for change in [
                {"pricing": {"prompt": "0"}},
                {"pricing": {"prompt": "0", "completion": "0", "request": "0.01"}},
                {"supported_parameters": ["max_tokens"]},
                {"context_length": 100},
            ]:
                with self.subTest(change=change), patch.dict(row, change):
                    self.assertEqual(self.adapter.discover("test"), ())
        for change in [
            {"provider_name": None},
            {"status": False},
            {"status": 1},
            {"uptime_last_5m": 0},
            {"tag": "../bad"},
            {"model_id": "different"},
            {"max_prompt_tokens": 12},
            {"max_completion_tokens": 1},
        ]:
            with self.subTest(change=change), patch.dict(self.endpoint, change):
                self.assertEqual(self.adapter.discover("test"), ())
        self.inventory *= 2
        self.assertEqual(self.adapter.discover("test"), ())
        self.inventory.pop()
        self.endpoints *= 2
        self.assertEqual(self.adapter.discover("test"), ())
        self.assertEqual(self.posts, [])

    def test_deferred_model_and_cooling_endpoint(self):
        for name in ("fixture/model", "fixture/model:free", "fixture/model-v1"):
            with patch.object(self.client, "deferred", (name,)):
                self.assertEqual(self.adapter.discover("test"), ())
        self.client.cooldown[(self.model["id"], self.endpoint["tag"])] = float("inf")
        self.assertEqual(self.adapter.discover("test"), ())

    def test_discovery_and_inventory_limits(self):
        self.endpoints = [{**self.endpoint, "tag": f"name/{i}"} for i in range(3)]
        routes = self.adapter.discover("test")
        self.assertEqual(len({r.key for r in routes}), 2)
        self.inventory = [{**self.model, "id": f"fixture/{i}:free"} for i in range(10)]
        self.endpoints = []
        self.calls.clear()
        self.assertEqual(self.adapter.discover("test"), ())
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(self.adapter.observations()[0]["state"], "unknown")
        self.assertEqual(self.posts, [])

    def test_owner_preflight_must_succeed_for_every_get_and_post(self):
        for reject_at in range(1, 11):
            with self.subTest(reject_at=reject_at):
                self.calls.clear()
                checks = []

                def approved(checks=checks, reject_at=reject_at):
                    self.assertTrue(_ACCOUNT.locked())
                    checks.append(len(self.calls))
                    return len(checks) < reject_at

                adapter = OpenRouterChat(self.client, approved=approved)
                routes = adapter.discover("test")
                if reject_at <= 3:
                    self.assertEqual(routes, ())
                else:
                    chat = Chat(routes, reserve=lambda _: nullcontext(True))
                    self.assertEqual(self.ask(chat)["state"], "disabled")
                self.assertEqual(checks, list(range(reject_at)))
                self.assertEqual(len(self.calls), reject_at - 1)
                self.assertEqual(self.posts, [])
                self.assertEqual(adapter.observations()[0]["state"], "disabled")
                self.assertFalse(_ACCOUNT.locked())

    def test_owner_preflight_error_or_non_boolean_is_not_a_grant(self):
        for approved in (Mock(side_effect=RuntimeError("private")), lambda: 1):
            adapter = OpenRouterChat(self.client, approved=approved)
            self.assertEqual(adapter.discover("test"), ())
            self.assertEqual(adapter.observations()[0]["state"], "disabled")
            self.assertNotIn("private", repr(adapter.observations()))
            self.assertEqual(self.calls, [])

    def test_revocation_stops_even_an_already_discovered_route(self):
        (route,) = self.adapter.discover("test")
        self.calls.clear()
        with (
            patch("uif.ops_openrouter_chat.require_authority", side_effect=WorkerError),
            self.assertRaisesRegex(Rejected, "disabled"),
        ):
            route.complete(PROMPT)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.posts, [])

    def test_recheck_selected_route_before_post(self):
        (route,) = self.adapter.discover("test")
        self.assertEqual(route.verify(4096).state, "available")
        self.assertEqual(route.verify(70000).state, "ineligible")
        for row, change in [
            (self.endpoint, {"provider_name": "Other"}),
            (self.endpoint, {"status": 1}),
            (self.model, {"pricing": {"prompt": "1", "completion": "0"}}),
            (self.account, {"free_model_daily_requests": {"remaining": 1}}),
        ]:
            with (
                self.subTest(change=change),
                patch.dict(row, change),
                self.assertRaisesRegex(Rejected, "ineligible"),
            ):
                route.complete(PROMPT)
        self.assertEqual(self.posts, [])

    def test_status_and_deadline_unknown_do_not_allow_dispatch(self):
        for self.status, state in (
            (401, "unauthenticated"),
            (429, "throttled"),
            (500, "unknown"),
        ):
            self.assertEqual(self.adapter.discover("test"), ())
            self.assertEqual(self.adapter.observations()[0]["state"], state)
        self.status = 200
        self.calls.clear()
        with patch("uif.ops_openrouter_chat.time.monotonic", side_effect=[0, 0, 0, 3]):
            self.assertEqual(self.adapter.discover("test"), ())
        self.assertEqual(self.calls, ["/api/v1/key"])
        self.assertFalse(_ACCOUNT.locked())

    def test_project_scoped_keys_and_latest_endpoint_context(self):
        (route,) = self.adapter.discover("test")
        (other,) = self.adapter.discover("other")
        self.assertNotEqual(route.key, other.key)
        self.endpoint["context_length"] = 8192
        self.assertEqual(route.complete(PROMPT).answer, "Published.")
        self.assertEqual(self.adapter.observations()[0]["context_window"], 8192)

    def test_no_replay_or_fallback_on_lost_or_mismatched_ack(self):
        self.endpoints.append({**self.endpoint, "tag": "fixture/other"})
        for self.lost in (True, False):
            self.posts.clear()
            self.reply["provider"] = "Different"
            chat = Chat(
                self.adapter.discover("test"), reserve=lambda _: nullcontext(True)
            )
            self.assertEqual(self.ask(chat)["state"], "uncertain")
            self.assertEqual(self.ask(chat)["state"], "uncertain")
            self.assertEqual(len(self.posts), 1)
            self.assertEqual(self.adapter.observations()[0]["state"], "unknown")
            self.assertFalse(_ACCOUNT.locked())
            self.assertFalse(openrouter_billing_held())

    def test_nonzero_or_byok_disables_account(self):
        for usage in (
            {"cost": 0.1, "is_byok": False}, {"cost": 0, "is_byok": True},
            {"is_byok": False},
        ):
            self.billing_hold.clear()
            self.adapter = OpenRouterChat(self.client)
            self.reply["usage"] = usage
            self.posts.clear()
            chat = Chat(
                self.adapter.discover("test"), reserve=lambda _: nullcontext(True)
            )
            self.assertEqual(self.ask(chat)["state"], "unexpected_billing")
            self.assertEqual(self.adapter.observations()[0]["state"], "disabled")
            self.assertEqual(self.ask(chat)["state"], "disabled")
            self.assertEqual(len(self.posts), 1)

    def test_unexpected_billing_blocks_rediscovery_and_old_routes(self):
        self.reply["usage"] = {"cost": 1, "is_byok": False}
        on_hold = Mock(side_effect=lambda: self.assertTrue(openrouter_billing_held()))
        self.adapter = OpenRouterChat(
            OpenRouter("fixture-only", Mock(), on_billing_hold=on_hold)
        )
        (old,) = self.adapter.discover("test")
        chat = Chat(discover=self.adapter.discover, reserve=lambda _: nullcontext(True))
        self.assertEqual(self.ask(chat)["state"], "unexpected_billing")
        on_hold.assert_called_once_with()
        calls = self.calls.copy()
        self.assertNotEqual(self.ask(chat)["state"], "answered")
        self.assertEqual(self.adapter.discover("test"), ())
        with self.assertRaises(Rejected):
            old.complete(PROMPT)
        fresh_client = OpenRouter("new-key", Mock())
        fresh_client._request = Mock(side_effect=AssertionError("provider called while held"))
        with self.assertRaisesRegex(UnexpectedBilling, "billing hold"):
            fresh_client.probe()
        fresh_client._request.assert_not_called()
        fresh_adapter = OpenRouterChat(fresh_client)
        self.assertEqual(fresh_adapter.discover("test"), ())
        for adapter in (self.adapter, fresh_adapter):
            self.assertEqual(adapter.observations()[0]["state"], "disabled")
        self.assertEqual(self.calls, calls)

    def test_delivery_billing_hold_blocks_previously_discovered_chat_route(self):
        (route,) = self.adapter.discover("test")
        self.client.report_billing_hold()
        calls = self.calls.copy()
        with self.assertRaises(Rejected) as failure:
            route.complete(PROMPT)
        self.assertEqual(failure.exception.state, "disabled")
        self.assertEqual(self.calls, calls)
        self.assertFalse(self.posts)

    def test_persisted_hold_rechecked_immediately_before_chat_transport(self):
        active = Event()
        adapter = OpenRouterChat(
            OpenRouter("fixture-only", Mock(), billing_hold_active=active.is_set)
        )
        (route,) = adapter.discover("test")
        completion_conn = Mock()

        def connect(host, *, timeout):
            if timeout > 1.5:
                active.set()
                return completion_conn
            return self.connect(host, timeout=timeout)

        with patch("uif.ops_openrouter_chat.HTTPSConnection", side_effect=connect):
            with self.assertRaises(Rejected) as failure:
                route.complete(PROMPT)
        self.assertEqual(failure.exception.state, "disabled")
        completion_conn.request.assert_not_called()
        completion_conn.close.assert_called_once_with()
        self.assertFalse(self.posts)
