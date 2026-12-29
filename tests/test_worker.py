"""Offline provider and checkout fixtures. No environment credentials or shell."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from uif.worker import (
    CapacityError,
    InferenceUncertain,
    OpenRouter,
    ProviderPool,
    WorkerError,
    run_worker,
    safe_path,
)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        # Deny network even if code bypasses the fixture.
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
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
        self.usage["is_byok"] = True
        self.names.append("fake/b:free")
        with self.assertRaisesRegex(CapacityError, "billing"):
            self.ask()
        self.assertEqual(len(self.posts), 1)

    def test_lost_inference_response_records_unknown_and_stops_fallback(self):
        self.endpoints.append({**self.endpoints[0], "tag": "second"})
        connection = Mock()
        connection.getresponse.side_effect = TimeoutError()
        def lost(path, body=None):
            if body:
                return OpenRouter._request(self.router, path, body)
            return self.request(path, body)
        self.router._request = lost
        with patch("http.client.HTTPSConnection", return_value=connection), self.assertRaises(InferenceUncertain):
            self.ask()
        self.assertEqual(connection.request.call_count, 1)
        self.assertEqual(self.events[-1]["outcome"], "inference_uncertain")
        self.assertEqual(self.events[-1]["free_remaining_before"], 8)
        self.assertNotIn("private fixture", str(self.events))

    def test_one_throttled_endpoint_does_not_disclose_task(self):
        self.endpoints.append({**self.endpoints[0], "tag": "second"})
        connection = Mock()
        connection.getresponse.return_value.status = 429

        def throttle(path, body=None):
            if body and body["provider"]["only"] == ["fake"]:
                return OpenRouter._request(self.router, path, body)
            return self.request(path, body)

        with patch("http.client.HTTPSConnection", return_value=connection):
            self.router._request = throttle
            self.ask()
        self.assertNotIn("private fixture", str(connection.request.call_args))
        self.assertEqual(self.events[0]["outcome"], "throttled")
        self.assertEqual(self.events[-1]["endpoint"], "second")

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
