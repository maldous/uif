"""Offline provider and checkout fixtures. No environment credentials or shell."""

import json
import multiprocessing
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from uif.engine import Hold, InferenceAccountingPending, Journal
from uif.worker import (
    CapacityError,
    InferenceUncertain,
    OpenRouter,
    ProviderPool,
    UnexpectedBilling,
    WorkerError,
    hold_openrouter_billing,
    openrouter_billing_held,
    revoked,
    run_worker,
    safe_path,
)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        # Deny network even if code bypasses the fixture.
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("uif.worker._OPENROUTER_BILLING_HOLD", threading.Event()))
        self.events = []
        self.router = OpenRouter("test-only", self.events.append, deferred=("held/model",))
        self.account = {
            "limit": 0,
            "include_byok_in_limit": True,
            "expires_at": None,
            "free_model_daily_requests": {"remaining": 8},
        }
        self.row = {
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "max_tokens"],
            "context_length": 65536,
        }
        self.names = ["fake/a:free"]
        self.endpoints = [{"tag": "fake", "status": 0, **self.row}]
        self.posts = []
        self.router._request = self.request
        self.after_post = lambda: None
        self.usage = {"cost": 0, "is_byok": False, "total_tokens": 57}

    def request(self, path, body=None):
        if path == "key":
            return {"data": self.account}
        if path == "models/user":
            return {"data": [None, {}, *[{"id": name, **self.row} for name in self.names]]}
        if path.endswith("/endpoints"):
            return {"data": {"id": path[7:-10], "endpoints": self.endpoints}}
        self.assertEqual(path, "chat/completions")
        self.posts.append(body)
        self.after_post()
        tool = body["tools"][0]["function"]["name"]
        args = {"color": "blue"} if tool == "record_color" else {"paths": ["read.md"]}
        call = {"function": {"name": tool, "arguments": json.dumps(args)}}
        return {
            "model": body["model"],
            "usage": self.usage,
            "provider": "Fake",
            "choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [call]}}],
        }

    def ask(self):
        return self.router.ask(
            "select",
            "private fixture",
            {},
            {"function": {"name": "select_files", "parameters": {"required": ["paths"]}}},
        )

    def test_first_contract_failure_is_specific_and_payload_free(self):
        from uif.worker import _tool_result, _PROBE, _CONTRACT_CHECKS
        name = self.names[0]
        seen = set()
        def check(expected, *, choices=None, message=None, calls=None, function=None,
                  raw='{"color":"blue"}', finish="tool_calls", model=name):
            if function is None:
                function = {"name": "record_color", "arguments": raw}
            if calls is None:
                calls = [{"function": function}]
            if message is None:
                message = {"tool_calls": calls}
            if choices is None:
                choices = [{"message": message, "finish_reason": finish}]
            reply = dict(choices=choices, model=model)
            if expected == "finish_reason_missing":
                del choices[0]["finish_reason"]
            if expected == "model_missing":
                del reply["model"]
            args, outcome, code = _tool_result(reply, name, "probe", _PROBE)
            self.assertIsNone(args)
            self.assertEqual(code, expected)
            self.assertIn(code, _CONTRACT_CHECKS[outcome])
            seen.add(code)
        check("choices", choices=[])
        check("message", choices=[{}])
        check("no_tool_calls", message={}, finish="stop")
        check("empty_tool_calls", calls=[])
        check("tool_calls", calls="invalid")
        check("multiple_tool_calls", calls=[{}, {}])
        check("function", calls=[{}])
        check("arguments", raw={})
        check("arguments_json", raw="private-bad-data", finish="stop")
        check("arguments_json", raw='{"color":"blue","color":"red"}')
        check("finish_reason_missing")
        check("output_limit", finish="length")
        check("finish_reason", finish="stop")
        check("model_missing")
        check("model", model="other")
        check("name_missing", function={"arguments": "{}"})
        check("name", function={"name": "other", "arguments": "{}"})
        check("arguments_object", raw="[]")
        check("argument_keys", raw="{}")
        check("probe_value", raw='{"color":"red"}')
        self.assertEqual(seen, set().union(*_CONTRACT_CHECKS.values()))

    def test_parallel_edits_are_atomic_and_keep_the_normal_scope_checks(self):
        from uif.worker import _EDIT, _apply, _tool_result

        def call(path, identity, name="propose_edits"):
            return {"id": identity, "type": "function", "function": {
                "name": name, "arguments": json.dumps(edit("old", "new", path))}}

        def parse(calls, stage="implement", finish="tool_calls"):
            reply = {"model": self.names[0], "choices": [
                {"finish_reason": finish, "message": {"tool_calls": calls}}]}
            return _tool_result(reply, self.names[0], stage, _EDIT)

        a, b = call("a.md", "a"), call("b.md", "b")
        for stage in ("implement", "correct"):
            args, failure, code = parse([a, b], stage)
            self.assertEqual((failure, code), (None, None))
            self.assertEqual(_apply({"a.md": "old", "b.md": "old"}, args),
                             {"a.md": "new", "b.md": "new"})
            with self.assertRaises(WorkerError):
                _apply({"a.md": "old"}, args)
        for other in (call("a.md", "c"), call("b.md", "a"), call("b.md", "b", "review"),
                      dict(b, type="custom"), dict(b, function={"arguments": "{"}), None):
            self.assertIsNone(parse([a, other])[0])
        for finish in ("length", "stop", "error"):
            self.assertIsNone(parse([a, b], finish=finish)[0])
        self.assertIsNone(parse([a, b], "review")[0])
        self.assertIsNone(parse([call(f"{i}.md", str(i)) for i in range(25)])[0])

    def test_named_stage_tool_needs_both_current_metadata_records(self):
        self.row["supported_parameters"] = ["tools", "max_tokens", "tool_choice"]
        self.ask()
        self.assertTrue(all("tool_choice" not in post for post in self.posts))
        self.endpoints[0]["supported_parameters"] = self.row["supported_parameters"]
        self.router.qualified.clear()
        self.ask()
        self.assertEqual([p["tool_choice"]["function"]["name"] for p in self.posts[-2:]],
                         ["record_color", "select_files"])
        self.row["supported_parameters"] = ["tools", "max_tokens"]
        self.ask()
        self.assertNotIn("tool_choice", self.posts[-1])

    def test_implementation_contract_rotates_without_disclosing_bad_reply(self):
        from uif.worker import _EDIT
        self.row["supported_parameters"].append("tool_choice")
        self.names.append("fake/b:free")
        def transport(path, body=None):
            result = self.request(path, body)
            if body and body["tools"][0]["function"]["name"] == "propose_edits":
                self.assertEqual(body["tool_choice"]["function"]["name"], "propose_edits")
                fn = result["choices"][0]["message"]["tool_calls"][0]["function"]
                fn["arguments"] = ("private-bad-data" if body["model"] == self.names[0]
                                   else json.dumps({"edits": [{"path": "a", "old": "b", "new": "c"}]}))
            return result
        self.router._request = transport
        self.assertEqual(self.router.ask("implement", "fixture", {}, _EDIT)["edits"][0]["new"], "c")
        replies = self.events[1::2]
        self.assertEqual([(e["stage"], e["model"]) for e in replies],
                         [(stage, name) for name in self.names for stage in ("probe", "implement")])
        self.assertEqual(replies[1]["contract_check"], "arguments_json")
        self.assertTrue(all(e["cost"] == 0 for e in replies))
        self.assertNotIn("private-bad-data", str(self.events) + str(self.posts))

    def test_stage_ranking_cannot_open_recovery_or_promote_a_throttle(self):
        a, b, c = [(f"fake/{i}:free", "fake") for i in "abc"]
        self.router._ordered = ((a, "One"), (b, "Two"))
        self.router._recovery_only = ((c, "Three"),)
        self.router.stage_evidence = {(a, "implement"): ("malformed tool response", "arguments_json"),
                                      (a, "probe"): ("tool_response", None)}
        self.router._prefer_stage("review")
        self.assertEqual(self.router._ordered[0][0], a)
        self.router.stage_evidence[b, None] = ("throttled", None)
        self.router._prefer_stage("implement")
        self.assertEqual(self.router._ordered[0][0], a)
        del self.router.stage_evidence[b, None]
        self.router._prefer_stage("implement")
        self.assertEqual([r[0] for r in self.router._ordered], [b, a])
        self.assertEqual(self.router._recovery_only, ((c, "Three"),))
        self.assertFalse(self.posts)

    def test_numeric_zero_discount_is_eligible_but_not_unknown_or_nonzero_cost(self):
        self.endpoints[0]["pricing"] = {**self.row["pricing"], "discount": 0}
        self.router.probe()
        self.assertEqual(len(self.posts), 1)
        for unsafe in (1, False, None, "0.01"):
            self.endpoints[0]["pricing"]["request"] = unsafe
            with self.assertRaises(CapacityError):
                self.router.probe()
        self.assertEqual(len(self.posts), 1)

    def test_one_allowance_even_with_multiple_keys_and_clients(self):
        other = OpenRouter("another-test-key", self.events.append)
        other._request = Mock(side_effect=AssertionError)
        pool = ProviderPool([self.router, other], self.events.append)
        self.account["free_model_daily_requests"]["remaining"] = 0
        with self.assertRaises(CapacityError):
            pool.probe()
        other._request.assert_not_called()
        self.account["free_model_daily_requests"]["remaining"] = 1
        pool.probe()
        self.assertEqual(len(self.posts), 1)

    def test_pool_refreshes_health_and_replaces_an_unavailable_route(self):
        first, second = Mock(account="first"), Mock(account="second")
        first.health.side_effect = [(True, 2), (True, 1), CapacityError("expired")]
        second.health.side_effect = [(True, 1), (True, 2), CapacityError("exhausted")]
        second.ask.side_effect = [CapacityError("disappeared")]
        first.ask.return_value = {"findings": []}
        pool = ProviderPool([first, second], self.events.append)
        for _ in range(2):
            self.assertEqual(pool.ask("review", "review", {}, {}), {"findings": []})
        with self.assertRaises(CapacityError):
            pool.probe()
        self.assertEqual(first.health.call_count, 3)
        self.assertEqual(second.health.call_count, 3)
        self.assertEqual(first.ask.call_count, 2)
        self.assertEqual(second.ask.call_count, 1)

    def test_pool_skips_live_but_ineligible_account_and_rechecks_budget(self):
        other = Mock(account="other")
        other.health.side_effect = CapacityError("unavailable")
        pool = ProviderPool([other, self.router], self.events.append)
        pool.probe()
        self.account["limit"] = 1
        with self.assertRaises(CapacityError):
            pool.probe()
        self.assertEqual(len(self.posts), 1)
        other.ask.assert_not_called()

    def test_no_pool_replay_of_task_error(self):
        first, second = Mock(account="first"), Mock(account="second")
        first.health.return_value = (True, 1)
        second.health.return_value = (True, 2)
        first.ask.side_effect = WorkerError("invalid edit")
        with self.assertRaisesRegex(WorkerError, "invalid edit"):
            ProviderPool([second, first], self.events.append).ask("implement", "task", {}, {})
        second.ask.assert_not_called()
        with self.assertRaises(CapacityError):
            ProviderPool([], self.events.append).probe()

    def test_revalidates_after_public_probe(self):
        self.after_post = lambda: self.account.update(limit=1)
        with self.assertRaisesRegex(CapacityError, "zero budget"):
            self.ask()
        self.assertEqual(len(self.posts), 1)
        self.assertNotIn("private fixture", str(self.posts))
        self.assertNotIn("test-only", str(self.events))

    def test_disappearing_model_and_new_eligible_capacity(self):
        self.after_post = lambda: setattr(self, "names", ["fake/b:free"])
        self.assertEqual(self.ask(), {"paths": ["read.md"]})
        self.assertEqual([p["model"] for p in self.posts], ["fake/a:free", "fake/b:free", "fake/b:free"])
        for post in self.posts:
            provider = post["provider"]
            self.assertEqual(provider["only"], ["fake"])
            self.assertFalse(provider["allow_fallbacks"])
            self.assertTrue(provider["require_parameters"])
            self.assertEqual(provider["max_price"], {"prompt": 0, "completion": 0, "image": 0, "request": 0})
        self.assertEqual(self.events[-1]["tokens"], {"total_tokens": 57})

    def test_probe_and_delivery_disable_account_plugin_defaults(self):
        connection = Mock()
        response = connection.getresponse.return_value
        response.status = 200

        def transport(method, path, body, headers):
            self.assertEqual((method, path), ("POST", "/api/v1/chat/completions"))
            reply = self.request("chat/completions", json.loads(body))
            response.read.return_value = json.dumps(reply).encode()

        def request(path, body=None):
            if body is None:
                return self.request(path)
            return OpenRouter._request(self.router, path, body)

        connection.request.side_effect = transport
        self.router._request = request
        with patch("http.client.HTTPSConnection", return_value=connection):
            self.assertEqual(self.ask(), {"paths": ["read.md"]})

        self.assertEqual(connection.request.call_count, 2)
        self.assertEqual(
            [post["tools"][0]["function"]["name"] for post in self.posts],
            ["record_color", "select_files"],
        )
        for post in self.posts:
            self.assertEqual(post["plugins"], [
                {"id": "web", "enabled": False},
                {"id": "file-parser", "enabled": False},
                {"id": "response-healing", "enabled": False},
            ])

    def test_account_hold_precedes_every_post(self):
        for changes in [
            {"expires_at": "2000-01-01T00:00:00Z"},
            {"limit": False},
            {"limit": None},
            {"include_byok_in_limit": False},
            {"free_model_daily_requests": {"remaining": 0}},
            {"free_model_daily_requests": {"remaining": True}},
            {},
        ]:
            with self.subTest(changes=changes), patch.dict(self.account, changes):
                if not changes:
                    self.account.pop("limit")
                with self.assertRaises(CapacityError):
                    self.router.probe()
        self.assertEqual(self.posts, [])

    def test_exhaustion_shared_across_endpoints_then_recovers(self):
        self.endpoints.append({**self.endpoints[0], "tag": "second"})
        self.after_post = lambda: self.account.update(free_model_daily_requests={"remaining": 0})
        with self.assertRaisesRegex(CapacityError, "shared free quota"):
            self.ask()
        self.assertEqual(len(self.posts), 1)
        self.account["free_model_daily_requests"]["remaining"] = 1
        self.assertEqual(self.ask()["paths"], ["read.md"])

    def test_ineligible_endpoints(self):
        for changes in [
            {"pricing": {**self.row["pricing"], "request": "0.01"}},
            {"supported_parameters": ["max_tokens"]},
            {"status": False},
            {"status": 1},
            {"context_length": 200},
        ]:
            with (
                self.subTest(changes=changes),
                patch.dict(self.endpoints[0], changes),
                self.assertRaises(CapacityError),
            ):
                self.router.probe()
        self.names = ["held/model:free", "fake/paid", "fake/auto"]
        with self.assertRaises(CapacityError):
            self.router.probe()
        self.assertFalse(self.posts)

    def test_unexpected_usage_does_not_fall_back(self):
        self.usage["cost"] = 1
        self.names.append("fake/b:free")
        on_hold = Mock(side_effect=lambda: self.assertTrue(openrouter_billing_held()))
        router = OpenRouter("test-only", self.events.append, on_billing_hold=on_hold)
        router._request = self.request
        alternate = Mock(account="alternate")
        alternate.health.return_value = (False, 91)
        pool = ProviderPool([router, alternate], self.events.append)
        with self.assertRaisesRegex(UnexpectedBilling, "unexpected billing"):
            pool.probe()
        on_hold.assert_called_once_with()
        alternate.ask.assert_not_called()
        self.assertEqual(self.events[-1]["outcome"], "unexpected_billing")
        self.assertNotIn("cost", self.events[-1])
        self.assertEqual(self.events[-1]["request_id"], self.events[-2]["request_id"])
        self.usage["cost"] = 0
        fresh = OpenRouter("new-key", self.events.append)
        fresh._request = Mock(side_effect=AssertionError("provider called while held"))
        with self.assertRaisesRegex(UnexpectedBilling, "billing hold"):
            fresh.probe()
        fresh._request.assert_not_called()
        self.assertEqual(len(self.posts), 1)

    def test_billing_hold_rechecked_after_recording_intent(self):
        def record(event):
            self.events.append(event)
            if event["outcome"] == "inference_intent":
                hold_openrouter_billing()

        self.router.record = record
        with self.assertRaisesRegex(UnexpectedBilling, "billing hold"):
            self.router.probe()
        self.assertFalse(self.posts)
        self.assertEqual(self.events[-1]["outcome"], "inference_interrupted")
        self.assertEqual(self.events[-1]["request_id"], self.events[-2]["request_id"])

    def test_billing_hold_callback_failure_keeps_account_held(self):
        callback = Mock(side_effect=CapacityError("persistence unavailable"))
        router = OpenRouter("test-only", self.events.append, on_billing_hold=callback)
        router._request = self.request
        self.usage["is_byok"] = True
        alternate = Mock(account="alternate")
        alternate.health.return_value = (False, 91)
        with self.assertRaisesRegex(UnexpectedBilling, "cannot persist"):
            ProviderPool([router, alternate], self.events.append).probe()
        callback.assert_called_once_with()
        alternate.ask.assert_not_called()
        self.assertTrue(openrouter_billing_held())
        self.assertEqual(self.events[-1]["outcome"], "unexpected_billing")

    def test_fresh_client_refuses_active_or_unverified_persisted_hold(self):
        checks = (Mock(return_value=True), Mock(return_value=None), Mock(side_effect=OSError()))
        for check in checks:
            with self.subTest(check=check):
                router = OpenRouter("test-only", self.events.append, billing_hold_active=check)
                router._request = Mock()
                with self.assertRaisesRegex(UnexpectedBilling, "billing hold"):
                    router.probe()
                check.assert_called_once_with()
                router._request.assert_not_called()
        self.assertFalse(openrouter_billing_held())

    def test_persisted_hold_rechecked_immediately_before_delivery_transport(self):
        active = threading.Event()
        conn = Mock()
        router = OpenRouter("test-only", self.events.append, billing_hold_active=active.is_set)

        def connect(*args, **kwargs):
            active.set()
            return conn

        def request(path, body=None):
            if body is not None:
                return OpenRouter._request(router, path, body)
            return self.request(path, body)

        router._request = request
        with patch("http.client.HTTPSConnection", side_effect=connect):
            with self.assertRaisesRegex(UnexpectedBilling, "billing hold"):
                router.probe()
        conn.request.assert_not_called()
        conn.close.assert_called_once_with()
        self.assertEqual(self.events[-1]["outcome"], "inference_interrupted")
        self.assertEqual(self.events[-1]["request_id"], self.events[-2]["request_id"])

    def test_local_intent_before_every_transport_links_fresh_terminal_ids(self):
        def observe():
            self.assertEqual(self.events[-1]["outcome"], "inference_intent")
            self.assertEqual(self.events[-1]["request_id_source"], "local")
            self.assertEqual(self.events[-1]["free_remaining_before"], 8)

        self.after_post = observe
        self.ask()
        self.assertEqual([e["stage"] for e in self.events], ["probe", "probe", "select", "select"])
        for start, end in (self.events[:2], self.events[2:]):
            self.assertEqual(end["outcome"], "tool_response")
            self.assertEqual(start["request_id"], end["request_id"])
            self.assertNotIn(start["request_id"], str(self.posts))
        self.assertNotEqual(self.events[0]["request_id"], self.events[2]["request_id"])
        self.assertNotIn("private fixture", str(self.events))
        self.assertNotIn("test-only", str(self.events))

    def test_failed_intent_accounting_cannot_send_or_fall_back(self):
        self.router.record = Mock(side_effect=ValueError("journal unavailable"))
        other = Mock(account="independent")
        other.health.return_value = (False, 100)
        pool = ProviderPool([self.router, other], self.events.append)
        with self.assertRaisesRegex(WorkerError, "cannot record"):
            pool.probe()
        self.assertFalse(self.posts)
        other.ask.assert_not_called()

    def test_revocation_during_intent_accounting_prevents_transport(self):
        signal = threading.Event()
        token = revoked.set(signal)
        self.addCleanup(revoked.reset, token)

        def record(event):
            self.events.append(event)
            signal.set()

        self.router.record = record
        with self.assertRaisesRegex(WorkerError, "revoked"):
            self.router.probe()
        self.assertFalse(self.posts)
        self.assertEqual(self.events[-1]["outcome"], "inference_interrupted")
        self.assertEqual(self.events[0]["request_id"], self.events[-1]["request_id"])

    def test_denied_transport_has_correlated_terminal_evidence(self):
        connection = Mock()
        connection.getresponse.return_value.status = 401

        def denied(path, body=None):
            if body:
                return OpenRouter._request(self.router, path, body)
            return self.request(path, body)

        self.router._request = denied
        with patch("http.client.HTTPSConnection", return_value=connection), self.assertRaises(CapacityError):
            self.router.probe()
        self.assertEqual(connection.request.call_count, 1)
        self.assertEqual(self.events[-1]["outcome"], "inference_denied")
        self.assertEqual(self.events[0]["request_id"], self.events[-1]["request_id"])

    def test_unmatched_intent_survives_process_death_in_build_thread(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        issue = str(uuid4())

        def child():
            journal = Journal(root, {}, bootstrap=True)
            stamp = "2020-01-01T00:00:00Z"
            journal.activate({"server_time": stamp, "cursor": stamp, "existing_ids": []})
            op = {"op": "original", "id": issue, "attempt": 2,
                  "owner": journal.generation, "stage": "build"}
            with journal.db:
                journal.db.execute("insert into operations values(?,?,?)",
                                   (issue, "build", json.dumps(op)))
            self.router.record = lambda data: journal.event(op, **data)
            # Stop inside the fake transport, before any response or cleanup.
            self.after_post = lambda: os._exit(72)
            with redirect_stdout(StringIO()):
                worker = threading.Thread(target=self.router.probe)
                worker.start()
                worker.join()

        process = multiprocessing.get_context("fork").Process(target=child)
        process.start()
        process.join(timeout=10)
        if process.is_alive():
            process.kill()
            process.join()
        self.assertEqual(process.exitcode, 72)
        process.close()
        journal = Journal(root, {})
        self.addCleanup(journal.close)
        (row,) = journal.db.execute("select data from events").fetchall()
        event = json.loads(row[0])
        self.assertEqual(event["operation"], "original")
        self.assertEqual(event["attempt"], 2)
        self.assertEqual(event["outcome"], "inference_intent")
        self.assertEqual(event["request_id_source"], "local")
        self.assertTrue(event["request_id"])
        self.assertNotIn("tokens", event)
        self.assertNotIn("test-only", row[0])
        (operation,) = journal.active()
        self.assertEqual(operation["inference_pending"], event)
        with self.assertRaises(InferenceAccountingPending):
            journal.require_inference_clear(operation)

    def test_rolling_events_and_stale_saves_keep_accounting_scoped(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        journal = Journal(root, {}, bootstrap=True)
        self.addCleanup(lambda: journal.close())
        stamp = "2020-01-01T00:00:00Z"
        journal.activate({"server_time": stamp, "cursor": stamp, "existing_ids": []})

        def seed():
            op = {"id": str(uuid4()), "op": str(uuid4()), "attempt": 1,
                  "owner": journal.generation, "stage": "build"}
            with journal.db:
                journal.db.execute("insert into operations values(?,?,?)",
                                   (op["id"], op["stage"], json.dumps(op)))
            return op

        original, unrelated = seed(), seed()
        request = {"stage": "probe", "model": "fake/a:free", "endpoint": "fake",
                   "request_id": "0" * 32, "request_id_source": "local"}
        with redirect_stdout(StringIO()):
            journal.event(original, outcome="inference_intent", **request)
            journal.event(original, outcome="inference_uncertain", **request)
            stale, _ = journal.active()
            journal.save(original)
            with self.assertRaises(Hold):
                journal.event(original, outcome="tool_response", cost=0,
                              **{**request, "request_id": "1" * 32})
            with self.assertRaises(InferenceAccountingPending):
                journal.event(original, outcome="inference_intent",
                              **{**request, "request_id": "1" * 32})
            with journal.db:
                journal.db.executemany(
                    "insert into events(at,op,data) values(?,null,'{}')",
                    [(stamp,)] * 10000,
                )
            journal.event({}, stage="poll", outcome="success")
            self.assertEqual(journal.db.execute(
                "select count(*) from events where op=?", (original["op"],)
            ).fetchone(), (0,))
            journal.close()
            journal = Journal(root, {})
            (resumed, _) = journal.active()
            self.assertEqual(resumed["inference_pending"]["request_id"], request["request_id"])
            self.assertEqual(resumed["inference_pending"]["outcome"], "inference_uncertain")
            with self.assertRaises(InferenceAccountingPending):
                journal.require_inference_clear(resumed)
            journal.require_inference_clear(unrelated)
            # Same request token in a different operation neither attributes nor
            # clears the held original; known no-send frees only its own slot.
            journal.event(unrelated, outcome="inference_intent", **request)
            journal.event(unrelated, outcome="inference_interrupted", **request)
            journal.require_inference_clear(unrelated)
            with self.assertRaises(InferenceAccountingPending):
                journal.require_inference_clear(resumed)
            # Model an exact original terminal receipt to exercise settlement.
            with self.assertRaises(Hold):
                journal.event(original, outcome="tool_response", cost=1, **request)
            journal.event(original, outcome="tool_response", cost=0, **request)
            journal.save(stale)
            journal.require_inference_clear(original)

    def test_invalid_tool_retains_only_confirmed_zero_cost(self):
        for outcome in ("malformed tool response", "tool mismatch"):
            def invalid(path, body=None):
                reply = self.request(path, body)
                if body:
                    if outcome == "malformed tool response":
                        reply["choices"] = []
                    else:
                        reply["choices"][0]["finish_reason"] = "stop"
                return reply

            self.router._request = invalid
            self.router.cooldown.clear()
            with self.subTest(outcome=outcome), self.assertRaises(CapacityError):
                self.router.probe()
            intent, result = self.events[-2:]
            self.assertEqual(intent["request_id"], result["request_id"])
            self.assertEqual(result["outcome"], outcome)
            self.assertIs(type(result["cost"]), int)
            self.assertEqual(result["cost"], 0)

    def test_lost_inference_response_records_unknown_and_stops_fallback(self):
        self.endpoints.append({**self.endpoints[0], "tag": "second"})
        connection = Mock()
        connection.getresponse.side_effect = TimeoutError()

        def lost(path, body=None):
            if body:
                return OpenRouter._request(self.router, path, body)
            return self.request(path, body)

        self.router._request = lost
        with (
            patch("http.client.HTTPSConnection", return_value=connection),
            self.assertRaises(InferenceUncertain),
        ):
            self.ask()
        self.assertEqual(connection.request.call_count, 1)
        self.assertEqual(self.events[-1]["outcome"], "inference_uncertain")
        self.assertNotIn("cost", self.events[-1])
        self.assertEqual(self.events[0]["outcome"], "inference_intent")
        self.assertEqual(self.events[0]["request_id"], self.events[-1]["request_id"])
        self.assertNotIn(self.events[0]["request_id"], str(connection.request.call_args))
        self.assertEqual(self.events[-1]["free_remaining_before"], 8)
        self.assertNotIn("private fixture", str(self.events))
        self.assertFalse(openrouter_billing_held())

    def test_one_throttled_endpoint_does_not_disclose_task(self):
        self.endpoints.append({**self.endpoints[0], "tag": "second"})
        connection = Mock()
        connection.getresponse.return_value.status = 429
        connection.getresponse.return_value.getheader.return_value = None

        def throttle(path, body=None):
            if body and body["provider"]["only"] == ["fake"]:
                return OpenRouter._request(self.router, path, body)
            return self.request(path, body)

        with patch("http.client.HTTPSConnection", return_value=connection):
            self.router._request = throttle
            self.ask()
        self.assertNotIn("private fixture", str(connection.request.call_args))
        self.assertEqual(self.events[1]["outcome"], "throttled")
        self.assertEqual(self.events[0]["request_id"], self.events[1]["request_id"])
        self.assertNotEqual(self.events[0]["request_id"], self.events[2]["request_id"])
        self.assertEqual(self.events[-1]["endpoint"], "second")
        self.assertFalse(openrouter_billing_held())

    def test_ambiguous_limit_and_tiny_nonzero_budget_are_not_zero(self):
        connection = Mock()
        self.enterContext(patch("http.client.HTTPSConnection", return_value=connection))
        response = connection.getresponse.return_value
        response.status = 200
        router = OpenRouter("test-only", self.events.append)
        router._choose = lambda *args: ("fake/a:free", "fake")
        for limit in ("1e-1000", '1,"limit":0'):
            response.read.return_value = (
                json.dumps({"data": self.account}).replace('"limit": 0', '"limit": ' + limit).encode()
            )
            with self.assertRaises(CapacityError):
                router.probe()
        self.assertTrue(all(c.args[0] == "GET" for c in connection.request.call_args_list))

    def test_redirects_and_authentication_fail_closed(self):
        connection = Mock()
        self.enterContext(patch("http.client.HTTPSConnection", return_value=connection))
        router = OpenRouter("test-only", self.events.append)
        for status in (301, 307, 401, 403, 402):
            connection.getresponse.return_value.status = status
            with self.assertRaises(CapacityError):
                router.probe()
        self.assertEqual(connection.request.call_count, 5)


def edit(old, new, path="source.md"):
    return {"edits": [{"path": path, "old": old, "new": new}]}


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "source.md"
        self.source.write_text("original\n")
        self.router = Mock()
        self.check = Mock(return_value=None)

    def work(self, *answers, paths=("source.md",)):
        self.router.ask.side_effect = answers
        return run_worker(self.router, self.root, "requested task", list(paths), self.check)

    def test_literal_request_is_local_and_headings_do_not_mask_the_brief(self):
        from uif.worker import _copied_instructions

        def finding(task, added):
            return _copied_instructions(task, {"guide.md": ["---", "+++"] +
                                        ["+" + line for line in added.splitlines()]})

        sentence = "To add a second provider, select Settings and then choose Add provider."
        brief = "Explain how to check for cancellation.\n## Acceptance\nThe operator example clearly distinguishes both deadlines."
        self.assertFalse(finding("Add the following sentence: " + sentence, sentence))
        self.assertTrue(finding("Do not copy instructions verbatim. " + brief, brief))
        self.assertTrue(finding("Include this literal example: " + sentence + "\n" + brief, brief))

        example = "Write the selected configuration to a new file before restarting the local server."
        self.assertFalse(finding(f'Add the exact text "{example}"', example))
        update = "Update the guide to show how to check for cancellation without another request."
        self.assertTrue(finding("Add documentation for the following: " + update, update))
        self.assertTrue(finding("Add an example: " + update, update))
        self.assertFalse(finding("- Add the exact text: " + example, example))
        self.assertTrue(finding("Write a paragraph explaining the following: " + update, update))
        copies = {name: ["---", "+++", "+" + update] for name in ("a.md", "b.md", "c.md")}
        self.assertEqual(len(_copied_instructions(update, copies)), 3)
        bullets = "- " + example + "\n- " + sentence
        self.assertFalse(finding("Include these literal examples verbatim:\n" + bullets, bullets))
        self.assertTrue(finding("Include these literal examples verbatim:\n" + bullets + "\n" + update,
                                bullets + "\n" + update))
        loose = bullets.replace("\n", "\n\n")
        self.assertFalse(finding("Include these literal examples verbatim:\n" + loose, loose))
        self.assertTrue(finding("Include these literal examples verbatim:\n" + loose + "\n\n" + update,
                                loose + "\n\n" + update))
        wrapped = example.replace("file before", "file\nbefore")
        self.assertFalse(finding("Append this paragraph verbatim:\n" + wrapped, wrapped))
        self.assertFalse(finding("Add this exact sentence to README.md: " + example, example))
        for prompt in ("Append this sentence verbatim: ", "Replace the warning with this exact text: "):
            task = prompt + example + "\n" + brief
            self.assertFalse(finding(task, example))
            self.assertTrue(finding(task, example + "\n" + brief))

    def test_pasted_brief_returns_to_correction_but_requested_literal_passes(self):
        brief = (
            "In the provider retry guidance, explain that retry_at schedules the next eligibility check. "
            "On an HTTP 429 response, a valid Retry-After sets provider_not_before for the same "
            "operation and build attempt. An earlier check can process native cancellation without "
            "another inference request. Passing the deadline permits a later eligible attempt but "
            "does not guarantee an immediate retry.\n\nAcceptance: An operator can tell which "
            "timestamp to consult for each event and why an earlier check does not consume another "
            "build attempt."
        )
        task = "Clarify when a throttled operation is checked.\n\n" + brief
        pasted = "## Provider retry guidance\n\n" + brief
        explanation = (
            "At retry_at (14:05), check Linear for cancellation. That poll sends no inference "
            "request and consumes no build attempt. After a 429, provider_not_before (14:10) "
            "is the earliest time another eligible poll can request inference."
        )
        self.router.ask.side_effect = [edit("original", pasted), {"findings": []},
                                       edit(pasted, explanation), {"findings": []}]
        run_worker(self.router, self.root, task, ["source.md"], self.check)
        correction = self.router.ask.call_args_list[2]
        self.assertEqual(correction.args[0], "correct")
        self.assertIn("source.md", correction.args[2]["feedback"])
        self.assertIn("Replace", correction.args[2]["feedback"])
        self.assertEqual(self.source.read_text(), explanation + "\n")
        self.assertEqual([c.args[0]["outcome"] for c in self.router.record.call_args_list],
                         ["findings", "clear"])
        self.router.ask.side_effect = [edit(explanation, pasted), {"findings": []}]
        run_worker(self.router, self.root, 'Include this literal example verbatim: "' + brief + '"',
                   ["source.md"], self.check)
        self.assertEqual(self.source.read_text(), pasted + "\n")

    def test_bounded_selection_then_check_and_review_corrections(self):
        self.check.side_effect = ["wrong punctuation", None, None]
        changed = self.work(
            {"paths": ["source.md"]},
            edit("original", "draft"),
            edit("draft", "draft."),
            {"findings": ["replace draft"]},
            edit("draft.", "final."),
            {"findings": []},
            paths=["source.md"] + [f"file{i}.py" for i in range(100)],
        )
        self.assertEqual(changed, ["source.md"])
        self.assertEqual(self.source.read_text(), "final.\n")
        self.assertEqual(self.check.call_count, 3)
        self.assertEqual(
            [call.args[0] for call in self.router.ask.call_args_list],
            ["select", "implement", "correct", "review", "correct", "review"],
        )
        self.assertEqual(self.router.record.call_count, 2)
        self.assertIn("wrong punctuation", str(self.router.ask.call_args_list[2]))
        self.assertIn("replace draft", str(self.router.ask.call_args_list[4]))

    def test_required_files_take_priority_over_optional_selection(self):
        optional = [f"file{i}.py" for i in range(8)]
        self.router.ask.side_effect = [{"paths": optional}, edit("original", "fixed"), {"findings": []}]
        paths = ["source.md", *optional]
        result = run_worker(self.router, self.root, "requested task", paths, self.check,
                            required={"source.md"})
        self.assertEqual(result, ["source.md"])
        self.assertEqual(len(self.router.ask.call_args_list[1].args[2]["files"]), 8)
        with self.assertRaises(WorkerError):
            run_worker(self.router, self.root, "requested task", paths, self.check, required=paths)

    def test_no_unsupported_success_or_invalid_review(self):
        with self.assertRaises(WorkerError):
            self.work(*[{"success": True}] * 3)
        self.check.assert_not_called()
        with self.assertRaises(WorkerError):
            self.work(edit("original", "candidate"), {"success": True})
        self.check.assert_called_once()

    def test_create_only_when_allowed_and_missing(self):
        self.work(edit("", "new", "new.py"), {"findings": []}, paths=["new.py"])
        self.assertEqual((self.root / "new.py").read_text(), "new")
        with self.assertRaises(WorkerError):
            self.work(*[edit("", "clobber")] * 3)
        self.assertEqual(self.source.read_text(), "original\n")

    def test_rejects_path_escape_links_and_undeclared_edits(self):
        for name in [
            "../file.py",
            "x/../file.py",
            "/absolute.md",
            ".git/config.py",
            "secrets.json",
            "x/.github/workflows/action.py",
            "x\\foo.md",
        ]:
            self.assertFalse(safe_path(name))
        (self.root / "link.md").symlink_to(self.source)
        (self.root / "nested").symlink_to(self.root)
        os.link(self.source, self.root / "alias.md")
        for path in ("link.md", "nested/source.md", "alias.md"):
            with self.assertRaises(WorkerError):
                self.work(paths=[path])
        self.router.ask.assert_not_called()
        (self.root / "alias.md").unlink()
        with self.assertRaises(WorkerError):
            self.work(*[edit("", "new", "other.py")] * 3)
        self.assertFalse((self.root / "other.py").exists())

    def test_candidate_changed_after_check(self):
        def change():
            self.source.write_text("unexpected")

        self.check.side_effect = change
        with self.assertRaisesRegex(WorkerError, "changed"):
            self.work(edit("original", "candidate"), {"findings": []})

    def test_no_review_on_failed_checks(self):
        self.check.return_value = "failed"
        with self.assertRaisesRegex(WorkerError, "corrections"):
            self.work(edit("original", "one"), edit("one", "two"), edit("two", "three"))
        self.assertEqual(self.check.call_count, 3)
        self.router.record.assert_not_called()

    def interrupted(self, findings=None):
        self.saved = []
        self.paths = ["source.md", *[f"extra{i}.md" for i in range(8)]]
        answers = [{"paths": ["source.md"]}, edit("original", "candidate")]
        if findings:
            answers.append({"findings": findings})
        self.router.ask.side_effect = [*answers, CapacityError("outage")]
        with self.assertRaises(CapacityError):
            run_worker(
                self.router,
                self.root,
                "task",
                self.paths,
                self.check,
                operation="operation",
                checkpoint=self.saved.append,
            )
        self.router.reset_mock()
        self.check.reset_mock()
        self.source.write_text("original\n")
        return json.loads(json.dumps(self.saved[-1]))

    def resume(self, state, *, task="task", paths=None, operation="operation"):
        return run_worker(
            self.router,
            self.root,
            task,
            self.paths if paths is None else paths,
            self.check,
            operation=operation,
            restore=state,
            checkpoint=self.saved.append,
        )

    def test_resume_review_does_not_reselect_or_reimplement(self):
        state = self.interrupted()
        self.assertEqual(state["stage"], "review")
        self.assertEqual(state["attempt"], 1)
        self.router.ask.side_effect = [{"findings": []}]
        self.assertEqual(self.resume(state), ["source.md"])
        self.assertEqual(self.source.read_text(), "candidate\n")
        self.check.assert_called_once()
        self.router.ask.assert_called_once()
        self.assertEqual(self.router.ask.call_args.args[0], "review")

    def test_restored_correction_uses_private_findings_and_checks_twice(self):
        state = self.interrupted(["replace\tthis\nword"])
        self.assertEqual([s["stage"] for s in self.saved], ["review", "correct"])
        self.assertEqual(state["findings"], ["replace this word"])
        self.router.ask.side_effect = [edit("candidate", "final"), {"findings": []}]
        self.assertEqual(self.resume(state), ["source.md"])
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual([c.args[0] for c in self.router.ask.call_args_list], ["correct", "review"])
        self.assertIn("replace this word", self.router.ask.call_args_list[0].args[2]["feedback"])
        self.assertNotIn("replace this word", str(self.router.record.call_args_list))
        self.assertEqual(self.saved[-1]["attempt"], 2)

    def test_checkpoint_tampering_stale_scope_and_changed_source(self):
        state = self.interrupted()
        for kwargs in ({"task": "changed"}, {"operation": "other"}, {"paths": ["source.md"]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(WorkerError):
                self.resume(state, **kwargs)
        for changes in (
            {"sha256": "broken"},
            {"attempt": 0},
            {"stage": "clear"},
            {"current": {"source.md": "swapped"}},
            {"original": {"../outside.md": None}},
        ):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                self.resume({**state, **changes})
        self.assertEqual(self.source.read_text(), "original\n")
        self.source.write_text("new base")
        with self.assertRaisesRegex(WorkerError, "source changed"):
            self.resume(state)
        self.assertEqual(self.source.read_text(), "new base")
        self.check.assert_not_called()
        self.router.ask.assert_not_called()

    def test_restored_check_failure_or_revocation_holds_review(self):
        state = self.interrupted()
        self.check.return_value = "failed"
        with self.assertRaisesRegex(WorkerError, "restored checks failed"):
            self.resume(state)
        self.source.write_text("original\n")
        signal = threading.Event()
        token = revoked.set(signal)
        self.addCleanup(revoked.reset, token)
        self.check.side_effect = signal.set
        with self.assertRaisesRegex(WorkerError, "revoked"):
            self.resume(state)
        self.router.ask.assert_not_called()

    def test_checkpoint_failure_never_enters_review(self):
        self.router.ask.side_effect = [edit("original", "candidate")]
        save = Mock(side_effect=OSError("disk unavailable"))
        with self.assertRaises(OSError):
            run_worker(
                self.router,
                self.root,
                "task",
                ["source.md"],
                self.check,
                operation="operation",
                checkpoint=save,
            )
        self.check.assert_called_once()
        save.assert_called_once()
        self.router.ask.assert_called_once()

    def test_reviewer_sees_exact_byte_and_newline_facts_without_dismissing_findings(self):
        self.work(
            edit("original\n", "é\r\n\r\n"),
            {"findings": ["adjust ending"]},
            edit("é\r\n\r\n", "é\n"),
            {"findings": []},
        )
        reviews = [c.args for c in self.router.ask.call_args_list if c.args[0] == "review"]
        self.assertEqual(len(reviews), 2)
        for review, size, endings, crlf in ((reviews[0], 6, 2, 2), (reviews[1], 3, 1, 0)):
            facts = review[2]["candidate_facts"]["source.md"]
            self.assertIn("candidate_facts", review[1])
            self.assertTrue(facts["ends_with_lf"])
            self.assertEqual(facts["utf8_bytes"], size)
            self.assertEqual(facts["trailing_newlines"], endings)
            self.assertEqual(facts["crlf_count"], crlf)

    def test_resumed_correction_preserves_attempt_limit(self):
        state = self.interrupted(["correct wording"])
        self.router.ask.side_effect = [
            edit("candidate", "second"),
            {"findings": ["still wrong"]},
            edit("second", "third"),
            {"findings": ["not resolved"]},
        ]
        with self.assertRaisesRegex(WorkerError, "corrections exhausted"):
            self.resume(state)
        self.assertEqual(self.saved[-1]["attempt"], 3)
        self.assertEqual(self.saved[-1]["findings"], ["not resolved"])
        self.assertEqual(self.router.ask.call_count, 4)

    def test_restore_created_file_rejects_later_collision(self):
        self.saved = []
        self.router.ask.side_effect = [edit("", "body", "new.md"), CapacityError("outage")]
        with self.assertRaises(CapacityError):
            run_worker(
                self.router,
                self.root,
                "task",
                ["new.md"],
                self.check,
                operation="operation",
                checkpoint=self.saved.append,
            )
        state = self.saved[-1]
        self.assertEqual(state["original"], {"new.md": None})
        path = self.root / "new.md"
        path.write_text("other owner")
        with self.assertRaisesRegex(WorkerError, "source changed"):
            self.resume(state, paths=["new.md"])
        self.assertEqual(path.read_text(), "other owner")
        path.unlink()
        self.router.ask.side_effect = [{"findings": []}]
        self.assertEqual(self.resume(state, paths=["new.md"]), ["new.md"])
        self.assertEqual(path.read_text(), "body")
