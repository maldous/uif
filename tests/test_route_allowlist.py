"""Exercise the proposed worker through its own mocked HTTPS boundary."""

from io import BytesIO
import json
from threading import Event
import unittest
from unittest.mock import patch

from uif import worker


FIRST = "mock/first:free"
SECOND = "mock/second:free"
UNAPPROVED = "mock/other:free"
QUOTA = dict(limit=0, include_byok_in_limit=True, expires_at=None,
             free_model_daily_requests={"remaining": 10})
ROW = dict(pricing={"prompt": "0", "completion": "0"},
           supported_parameters=["tools", "max_tokens"], context_length=65536)
REQUEST = dict(model=FIRST, plugins=worker._disabled_plugins(), provider={
    "only": ["approved"], "allow_fallbacks": False, "require_parameters": True,
    "max_price": {"prompt": 0, "completion": 0, "request": 0, "image": 0},
})


def endpoint(tag, **changes):
    return dict(ROW, status=0, tag=tag, provider_name="Fixture Provider") | changes


class Reply(BytesIO):
    def __init__(self, body, status=200):
        super().__init__(json.dumps(body).encode())
        self.status = status

    def getheader(self, name):
        return None


class RouteAllowlistTests(unittest.TestCase):
    def setUp(self):
        self.models = [dict(ROW, id=name) for name in (UNAPPROVED, FIRST, SECOND)]
        self.endpoints = {
            UNAPPROVED: [endpoint("approved")],
            FIRST: [endpoint("extra"), endpoint("approved")],
            SECOND: [endpoint("other-zone")],
        }
        self.quota = QUOTA.copy()
        self.sent = []
        self.requests = []
        self.events = []
        self.report = {"provider": "Fixture Provider"}
        self.throttled = set()
        self.billing = False
        self.enterContext(patch.object(worker, "_OPENROUTER_BILLING_HOLD", Event()))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.https = self.enterContext(patch.object(worker.http.client, "HTTPSConnection"))
        self.https.return_value.request.side_effect = self.capture
        self.https.return_value.getresponse.side_effect = lambda: self.reply

    def capture(self, method, raw_path, raw_payload, headers):
        path = raw_path.removeprefix("/api/v1/")
        self.requests.append((method, path))
        if method == "GET":
            if path == "key":
                body = self.quota
            elif path == "models/user":
                body = self.models
            else:
                model = path.removeprefix("models/").removesuffix("/endpoints")
                body = {"id": model, "endpoints": self.endpoints[model]}
            self.reply = Reply({"data": body})
            return
        self.assertEqual(path, "chat/completions")
        payload = json.loads(raw_payload)
        pair = (payload["model"], payload["provider"]["only"][0])
        self.sent.append(pair)
        if pair in self.throttled:
            self.reply = Reply({}, status=429)
            return
        tool = payload["tools"][0]["function"]["name"]
        params = {"color": "blue"} if tool == "record_color" else {"paths": ["fixture.md"]}
        reply = {"function": {"name": tool, "arguments": json.dumps(params)}}
        self.reply = Reply({"model": pair[0], **self.report, "usage": {"cost": 0, "is_byok": False}, "choices": [
            {"finish_reason": "tool_calls", "message": {"tool_calls": [reply]}}
        ]})

    def router(self, **options):
        return worker.OpenRouter("fixture", self.events.append,
                                 billing_hold_active=lambda: self.billing, **options)

    def ask(self, router):
        tool = {"function": {"name": "files", "parameters": {"required": ["paths"]}}}
        return router.ask("select", "fixture", {}, tool)

    def test_required_caller_uses_explicit_missing_value_and_invalid_values_fail_closed(self):
        for value in (None, [], (), "", "mock/first:free", {"model": FIRST},
                      [(FIRST,)], [(FIRST, "good"), [SECOND, None]], [(FIRST, "a")] * 2,
                      [("mock/first", "good")], [(FIRST, "one//two")],
                      [("../x:free", "good")], [(FIRST, "one/..")]):
            with self.subTest(value=value), self.assertRaises(worker.CapacityError):
                self.router(route_allowlist=value)
        self.https.assert_not_called()
        self.router().probe()
        self.assertEqual(self.sent, [(UNAPPROVED, "approved")])

    def test_throttle_reselects_only_approved_pairs_and_keeps_both_qualified(self):
        allowed = [(FIRST, "approved"), (SECOND, "other-zone")]
        router = self.router(route_allowlist=allowed)
        allowed.append((UNAPPROVED, "approved"))
        self.assertEqual(self.ask(router), {"paths": ["fixture.md"]})
        self.throttled.add((FIRST, "approved"))
        self.assertEqual(self.ask(router), {"paths": ["fixture.md"]})
        self.assertEqual(self.sent, [(FIRST, "approved")] * 3 + [(SECOND, "other-zone")] * 2)
        self.assertNotIn(("GET", f"models/{UNAPPROVED}/endpoints"), self.requests)
        # A cooldown can temporarily prevent selecting the recently qualified route.
        # Both can hold qualifications when it clears, without bypassing a probe.
        router.cooldown.clear()
        router.cooldown[(SECOND, "other-zone")] = float("inf")
        self.throttled.clear()
        self.ask(router)
        router.cooldown.clear()
        self.assertEqual(self.sent[-2:], [(FIRST, "approved")] * 2)
        self.assertEqual(set(router.qualified), set(allowed[:2]))

    def test_drift_after_probe_and_existing_capacity_checks_stop_before_task_send(self):
        router = self.router(route_allowlist=[(FIRST, "approved")])
        router.probe()
        self.sent.clear()
        edits = (
            [endpoint("approved", model_id=SECOND)],
            [endpoint("approved", provider_name=None)],
            [endpoint("approved", provider_name="Changed")],
            [endpoint("approved", pricing=ROW["pricing"] | {"request": "1"})],
            [endpoint("approved"), endpoint("approved/extra")],
            [endpoint("approved"), endpoint("approved", pricing=ROW["pricing"] | {"request": "1"})],
            [endpoint("other")],
        )
        for rows in edits:
            self.endpoints[FIRST] = rows
            with self.subTest(rows=rows), self.assertRaises(worker.CapacityError):
                self.ask(router)
        self.endpoints[FIRST] = [endpoint("approved")]
        for quota in (dict(QUOTA, limit=1), dict(QUOTA, include_byok_in_limit=False),
                      dict(QUOTA, free_model_daily_requests={"remaining": 0})):
            self.quota = quota
            with self.subTest(quota=quota), self.assertRaises(worker.CapacityError):
                self.ask(router)
        self.billing = True
        with self.assertRaises(worker.UnexpectedBilling):
            self.ask(router)
        self.assertEqual(self.sent, [])

    def test_inconsistent_acknowledgment_cannot_qualify_or_transmit_a_task(self):
        for report in ({}, {"provider": "Other"}, {"provider": "Fixture Provider", "model": SECOND}):
            self.report = report
            router = self.router(route_allowlist=[(FIRST, "approved")])
            self.sent.clear()
            self.events.clear()
            with self.subTest(report=report), self.assertRaises(worker.CapacityError):
                self.ask(router)
            self.assertEqual(self.sent, [(FIRST, "approved")])
            self.assertEqual([v["outcome"] for v in self.events], ["inference_intent", "tool mismatch"])
            self.assertEqual(self.events[-1]["cost"], 0)
            self.assertFalse(router.qualified)

    def test_identity_drift_invalidates_previously_qualified_route(self):
        router = self.router(route_allowlist=[(FIRST, "approved")])
        router.probe()
        self.report = {"provider": "Other"}
        with self.assertRaises(worker.CapacityError):
            self.ask(router)
        self.assertFalse(router.qualified)
        self.assertEqual(self.events[-1]["action"], "verify_provider_identity")

    def test_denied_model_and_endpoint_cross_product_and_alternates_never_reach_transport(self):
        router = self.router(route_allowlist=[(FIRST, "approved"), (SECOND, "other-zone")])
        changes = (
            {"model": SECOND},
            {"plugins": []},
            {"plugins": [{"id": "web", "enabled": True}]},
            {"plugins": [item | {"enabled": 0} for item in REQUEST["plugins"]]},
            {"plugins": [*REQUEST["plugins"], {"id": "other", "enabled": False}]},
            {"models": [UNAPPROVED]},
            {"service_tier": "flex"},
            {"provider": REQUEST["provider"] | {"only": ["approved", "other-zone"]}},
            {"provider": REQUEST["provider"] | {"order": ["approved"]}},
            {"provider": REQUEST["provider"] | {"allow_fallbacks": True}},
            {"provider": REQUEST["provider"] | {"require_parameters": False}},
            {"provider": REQUEST["provider"] | {"max_price": {"prompt": 1}}},
        )
        for invalid in changes:
            with self.subTest(invalid=invalid), self.assertRaises(worker.CapacityError):
                router._request("chat/completions", REQUEST | invalid)
        self.assertEqual(self.requests, [])

    def test_only_explicit_plugin_disables_and_matching_chat_order_reach_transport(self):
        router = self.router(route_allowlist=[(FIRST, "approved")])
        command = {k: v for k, v in REQUEST.items() if k != "plugins"}
        with self.assertRaises(worker.CapacityError):
            router._request("chat/completions", command)
        with self.assertRaises(worker.CapacityError):
            router.restrict_chat(command | {"provider": command["provider"] | {"order": ["other"]}})
        self.assertEqual(self.requests, [])
        chat = router.restrict_chat(command)
        router._require_approved_payload("chat/completions", chat)
        self.assertEqual(chat, REQUEST)
        self.assertNotIn("plugins", command)



    def test_confirmed_503_falls_back_but_unknown_accounting_stays_held(self):
        refusal = {"error": {"code": 503, "message": "private provider details"}}
        reply = Reply(refusal, status=503)
        def capture(*args):
            self.capture(*args)
            if args[0] == "POST" and len(self.sent) == 1:
                self.reply = reply
        self.https.return_value.request.side_effect = capture
        self.ask(self.router(route_allowlist="live", authorize=lambda: True))
        self.assertNotEqual(self.sent[0], self.sent[1])
        self.assertEqual(self.events[1]["outcome"], "inference_denied")
        self.assertEqual(self.events[1]["request_id"], self.events[0]["request_id"])
        self.assertEqual(self.events[1]["cost"], 0)
        self.assertNotIn("private provider details", str(self.events))
        for body in ({}, dict(refusal, usage={"cost": 1}), dict(refusal, choices=[]),
                     {"error": dict(refusal["error"], usage={"cost": 1})},
                     {"error": dict(refusal["error"], metadata={"usage": {"cost": 1}})},
                     {"error": {"code": 500, "message": "unknown"}}):
            self.sent.clear()
            reply = Reply(body, status=503)
            with self.assertRaises(worker.InferenceUncertain):
                self.ask(self.router(route_allowlist="live", authorize=lambda: True))
            self.assertEqual(len(self.sent), 1)
            self.assertEqual(self.events[-1]["outcome"], "inference_uncertain")
        self.sent.clear()
        reply = Reply(refusal, status=503)
        reply.getheader = lambda k: "999" if k == "Content-Length" else None
        with self.assertRaises(worker.InferenceUncertain):
            self.ask(self.router(route_allowlist="live", authorize=lambda: True))
        self.assertEqual(len(self.sent), 1)
        for remaining in ("0", "ambiguous"):
            self.sent.clear()
            reply = Reply(refusal, status=503)
            reply.getheader = lambda k: remaining if k == "X-RateLimit-Remaining" else None
            with self.assertRaises(worker.CapacityError):
                self.ask(self.router(route_allowlist="live", authorize=lambda: True))
            self.assertEqual(len(self.sent), 1)
        self.sent.clear()
        reply = Reply(refusal, status=503)
        reply.getheader = lambda k: "60" if k == "Retry-After" else None
        with self.assertRaises(worker.CapacityError):
            self.ask(self.router(route_allowlist="live", authorize=lambda: True))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("retry_not_before", self.events[-1])

    def test_live_stage_discovers_new_model_and_rechecks_permissions(self):
        router = self.router(route_allowlist="live", authorize=lambda: True)
        self.ask(router)
        for model in self.endpoints:
            self.assertIn(("GET", f"models/{model}/endpoints"), self.requests)
        late = "new/later:free"
        self.models.append(dict(ROW, id=late))
        self.endpoints[late] = [endpoint("new")]
        for name in (FIRST, SECOND, UNAPPROVED):
            for row in self.endpoints[name]:
                row["status"] = 1
        self.ask(router)
        self.assertEqual(self.sent[-2:], [(late, "new")] * 2)
        before = self.sent.copy()
        router.authorize = lambda: False
        with self.assertRaises(worker.CapacityError):
            self.ask(router)
        self.assertEqual(before, self.sent)

    def test_live_duplicate_account_model_blocks_initial_and_targeted_selection(self):
        self.models = [dict(ROW, id=FIRST)]
        conflict = dict(ROW, id=FIRST, pricing={"prompt": "1", "completion": "0"})
        def authorize():
            self.models.append(conflict)
            return True
        router = self.router(route_allowlist="live", authorize=authorize)
        with self.assertRaises(worker.CapacityError):
            self.ask(router)
        self.assertEqual(len(self.sent), 1)
        self.models.reverse()
        with self.assertRaises(worker.CapacityError):
            self.ask(router)
        self.assertEqual(len(self.sent), 1)

    def test_live_pool_qualifies_on_demand_and_clears_only_probe_failure(self):
        router = self.router(route_allowlist="live", authorize=lambda: True)
        pool = worker.ProviderPool([router], self.events.append)
        self.assertTrue(pool.qualifies_on_demand)
        self.models = [dict(ROW, id=SECOND)]
        route = (SECOND, "other-zone")
        for stage in ("select", "probe"):
            router.history.observe(route, stage, "invalid", 1)
        self.assertTrue(router.history.rank(route, "select", worker.time.monotonic())[0])
        pool.probe()
        now = worker.time.monotonic()
        self.assertFalse(router.history.rank(route, "select", now)[0])
        self.assertEqual(router.history.rank(route, "probe", now)[1], 0)
        self.assertEqual(router.history.rank(route, "select", now)[1], 2)
        self.ask(pool)
        self.assertEqual(self.sent, [route, route])

    def test_live_ranking_ignores_other_stage_latency_and_qualification(self):
        router = self.router(route_allowlist="live", authorize=lambda: True)
        router.qualified[(SECOND, "other-zone")] = worker.time.monotonic() + 100
        router.latency[(SECOND, "other-zone")] = 0.01
        params = ["tools", "max_tokens", "tool_choice"]
        self.models.append(dict(ROW, id="mock/new:free", supported_parameters=params))
        self.endpoints["mock/new:free"] = [endpoint("new", supported_parameters=params)]
        self.ask(router)
        self.assertEqual(self.sent[-1], ("mock/new:free", "new"))

    def test_live_limits_and_changed_price_after_probe(self):
        self.endpoints[FIRST] = [endpoint("a"), endpoint("a/variant", max_prompt_tokens=1)]
        self.endpoints[SECOND] = [endpoint("b", max_completion_tokens=10)]
        def authorize():
            self.endpoints[UNAPPROVED][0]["pricing"] = {"prompt": "1", "completion": "0"}
            return True
        with self.assertRaises(worker.CapacityError):
            self.ask(self.router(route_allowlist="live", authorize=authorize))
        self.assertEqual(self.sent, [(UNAPPROVED, "approved")])

    def test_live_considers_more_than_eight_and_separates_stage_history(self):
        self.models = [dict(ROW, id=FIRST)]
        self.endpoints[FIRST] = [endpoint(f"p{idx}") for idx in range(12)]
        router = self.router(route_allowlist="live", authorize=lambda: True)
        for idx in range(11):
            pair = (FIRST, f"p{idx}")
            self.throttled.add(pair)
            router.history.observe(pair, "select", "tool_response", 0.1)
            self.assertEqual(router.history.rank(pair, "review", worker.time.monotonic())[1], 1)
        self.ask(router)
        self.assertEqual(len(set(self.sent)), 12)
        self.assertEqual(self.sent[-1], (FIRST, "p11"))

    def test_fallback_refreshes_only_target_and_waits_for_validation(self):
        router = self.router(route_allowlist="live", authorize=lambda: True)
        for model, rows in self.endpoints.items():
            if model != SECOND:
                for row in rows:
                    pair = (model, row["tag"])
                    self.throttled.add(pair)
                    router.history.observe(pair, "select", "tool_response", 1)
        result = self.ask(router)
        gets = [path for _, path in self.requests if path.endswith("/endpoints")]
        self.assertEqual(len(gets), len(self.models) + len(self.sent))
        route = (SECOND, "other-zone")
        self.assertEqual(router.history.rank(route, "select", worker.time.monotonic())[1], 1)
        worker._validated(result, False)
        self.assertEqual(router.history.rank(route, "select", worker.time.monotonic())[1], 2)


if __name__ == "__main__":
    unittest.main()
