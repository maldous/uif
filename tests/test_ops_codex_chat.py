"""Offline contract fixtures. Never use a real Codex account or client."""

import json
import os
import subprocess
import sys
import time
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from uif import ops_codex_chat as codex
from uif.ops_capacity import provider_capacity

LOGIN = {
    "account": {
        "type": "chatgpt",
        "email": "redacted@example.org",
        "workspaceName": "redacted",
    },
    "requiresOpenaiAuth": True,
}
LIMITS = {
    "accountId": "redacted",
    "ordinaryUsageAllowed": True,
    "rateLimits": {
        "limitId": "codex",
        "primary": {"usedPercent": 30, "resetsAt": 1800000000},
        "secondary": {"usedPercent": 100},
        "credits": {"balance": "redacted", "hasCredits": True},
    },
}
CATALOG = {
    "data": [
        {
            "model": "gpt-5.4",
            "hidden": False,
            "description": "redacted",
            "supportedReasoningEfforts": [
                {"reasoningEffort": "high", "description": "redacted"},
                {"reasoningEffort": "redacted"},
            ],
        },
        {"model": "codex-hidden", "hidden": True},
        {"model": "gpt-5.4", "hidden": False},
        {"model": "redacted@example.org", "hidden": False},
    ],
    "nextCursor": "redacted",
}


def replies(*results):
    messages = [{"id": i, "result": result} for i, result in enumerate(results, 1)]
    return b"".join(json.dumps(message).encode() + b"\n" for message in messages)


class CodexChatTests(unittest.TestCase):
    def setUp(self):
        self.client = codex.CodexChat(enabled=True)
        # Every test intercepts the executable, including on failed assertions.
        self.spawn = self.enterContext(patch.object(codex.subprocess, "Popen"))

    def stream(self, raw):
        reader, writer = os.pipe()
        with os.fdopen(writer, "wb") as pipe:
            pipe.write(raw)
        requests = BytesIO()
        self.spawn.return_value = SimpleNamespace(
            stdout=os.fdopen(reader, "rb"),
            stdin=SimpleNamespace(write=requests.write, close=lambda: None),
            wait=lambda timeout: 0,
        )
        self.assertEqual(self.client.discover("private-project"), ())
        return [json.loads(line) for line in requests.getvalue().splitlines()]

    def test_explicit_opt_in_and_cache_only_monitoring(self):
        for client in (codex.CodexChat(), codex.CodexChat(enabled="yes")):
            self.assertEqual(client.discover("project"), ())
            self.assertEqual(client.observations(), [])
        self.assertEqual(self.client.observations(), [])
        self.assertEqual(self.client.discover(""), ())
        self.spawn.assert_not_called()

    def test_fixed_metadata_protocol_only_and_no_egress_of_project_or_service_data(
        self,
    ):
        with patch.dict(os.environ, {"SERVICE_SECRET": "redacted"}):
            requests = self.stream(
                b'{"method":"notice","params":{"ignored":"redacted"}}\n'
                + replies({}, LOGIN, LIMITS, CATALOG)
            )
        (command,) = self.spawn.call_args.args
        self.assertEqual(
            command,
            ("/bin/codex", "app-server", "--stdio", "--forced-login-method", "chatgpt"),
        )
        options = self.spawn.call_args.kwargs
        self.assertEqual(options["cwd"], "/")
        self.assertLessEqual(set(options["env"]), {"HOME", "CODEX_HOME", "PATH"})
        self.assertTrue(options["start_new_session"])
        self.assertEqual(options["stderr"], subprocess.DEVNULL)
        self.assertEqual(
            [r["method"] for r in requests],
            [
                "initialize",
                "initialized",
                "account/read",
                "account/rateLimits/read",
                "model/list",
            ],
        )
        self.assertEqual(requests[2]["params"], {"refreshToken": False})
        self.assertEqual(
            requests[4]["params"],
            {"includeHidden": False, "limit": 32, "modelProvider": "openai"},
        )
        self.assertNotIn("private-project", repr(requests))
        account, model = self.client.observations()
        self.assertNotIn("redacted", repr([account, model]))
        self.assertTrue(account["ordinary_usage_allowed"])
        self.assertTrue(account["authenticated"])
        self.assertEqual(account["quotas"][0]["used"], 30)
        self.assertEqual(account["quotas"][0]["unit"], "percent")
        self.assertIn("reset_at", account["quotas"][0])
        self.assertEqual(account["quotas"][1]["used"], 100)
        self.assertNotIn("quotas", model)
        self.assertEqual(model["model"], "gpt-5.4")
        self.assertEqual(model["reasoning_levels"], ["high"])
        rows = provider_capacity([account, model])["items"]
        for row in rows[:2]:
            self.assertEqual(row["state"], "ineligible")
            self.assertIs(row["eligible"], False)
            self.assertIsNone(row["available"])
            self.assertIsNone(row["tokens_remaining"])

    def test_other_or_missing_login_stops_before_catalog_and_limits(self):
        for identity in (
            {"account": None},
            {"account": {"type": "apiKey"}},
            {**LOGIN, "requiresOpenaiAuth": False},
        ):
            self.client = codex.CodexChat(enabled=True)
            requests = self.stream(replies({}, identity, LIMITS, CATALOG))
            self.assertEqual(len(requests), 3)
            (account,) = self.client.observations()
            self.assertIsNot(account.get("authenticated"), True)
            self.assertIs(account["eligible"], False)
            self.assertNotIn("quotas", account)

    def test_malformed_or_unrelated_limits_are_not_capacity(self):
        self.stream(
            replies(
                {},
                LOGIN,
                {
                    **LIMITS,
                    "ordinaryUsageAllowed": "true",
                    "rateLimitsByLimitId": {
                        "codex": {
                            "limitId": "codex",
                            "primary": {"usedPercent": True},
                            "secondary": {"usedPercent": 101},
                        }
                    },
                },
                CATALOG,
            )
        )
        account, model = self.client.observations()
        self.assertIsNone(account["quotas"])
        self.assertNotIn("ordinary_usage_allowed", account)
        self.assertIs(model["eligible"], False)
        self.assertIsNone(
            codex._quotas(
                {"rateLimits": {"limitId": "other", "primary": {"usedPercent": 0}}}
            )
        )

    def test_error_duplicate_fields_and_wrong_or_server_request_ids_stop_without_retry(
        self,
    ):
        for raw in (
            b'{"id":1,"error":{"message":"redacted"}}\n',
            b'{"id":1,"id":1,"result":{}}\n',
            b'{"id":2,"result":{}}\n',
            b'{"id":1,"method":"approval","result":{}}\n',
            b"not json\n",
            b"",
        ):
            self.client = codex.CodexChat(enabled=True)
            self.assertEqual(len(self.stream(raw)), 1)
            self.assertEqual(self.client.observations()[0]["state"], "unknown")
            self.assertNotIn("redacted", repr(self.client.observations()))

    def test_only_fresh_copies_no_parallel_refresh(self):
        now = time.monotonic()
        with patch.object(codex.time, "monotonic", return_value=now) as clock:
            self.stream(replies({}, LOGIN, LIMITS, CATALOG))
            self.client.observations()[0]["quotas"].clear()
            self.assertTrue(self.client.observations()[0]["quotas"])
            self.assertEqual(self.client.discover("other"), ())
            self.spawn.assert_called_once()
            clock.return_value += codex._TTL
            with self.client._lock:
                self.assertEqual(self.client.observations(), [])
                self.assertEqual(self.client.discover("other"), ())
            self.spawn.assert_called_once()
            self.spawn.side_effect = FileNotFoundError("redacted")
            self.assertEqual(self.client.discover("other"), ())
            self.assertEqual(self.spawn.call_count, 2)
            self.assertEqual(self.client.observations()[0]["state"], "unknown")

    def test_no_assumption_of_current_allowance_from_login(self):
        requests = self.stream(
            replies({}, LOGIN) + b'{"id":3,"error":{"message":"redacted"}}\n'
        )
        self.assertEqual(len(requests), 4)
        (account,) = self.client.observations()
        self.assertTrue(account["configured"])
        self.assertNotIn("authenticated", account)
        self.assertNotIn("ordinary_usage_allowed", account)
        self.assertNotIn("quotas", account)

    def test_change_during_limits_or_catalog_discards_entire_observation(self):
        lines = replies({}, LOGIN, LIMITS, CATALOG).splitlines(keepends=True)
        for index in (2, 3):
            self.client = codex.CodexChat(enabled=True)
            raw = b"".join(
                lines[:index] + [b'{"method":"account/updated"}\n'] + lines[index:]
            )
            requests = self.stream(raw)
            self.assertEqual(len(requests), index + 2)
            self.assertEqual(self.client.observations(), [])

    def test_denied_or_broken_grant_check_prevents_launch(self):
        for approved in (lambda: False, lambda: 1, lambda: 1 / 0):
            self.client = codex.CodexChat(enabled=True, approved=approved)
            self.assertEqual(self.client.discover("project"), ())
            self.assertEqual(self.client.observations(), [])
        self.spawn.assert_not_called()

    def test_recheck_before_every_write_and_discard_partial_results(self):
        for count in range(5):
            grants = iter([True] * (count + 1) + [False])
            self.client = codex.CodexChat(enabled=True, approved=grants.__next__)
            requests = self.stream(replies({}, LOGIN, LIMITS, CATALOG))
            self.assertEqual(len(requests), count)
            self.assertEqual(self.client.observations(), [])

    def test_total_output_bound(self):
        with patch.object(codex, "_MAX_BYTES", 8):
            self.assertEqual(len(self.stream(replies({}, LOGIN, LIMITS, CATALOG))), 1)

    def test_deadline_terminates_only_the_disposable_stalled_host(self):
        self.spawn.side_effect = _real_popen
        fake = (sys.executable, "-I", "-B", "-c", "import time; time.sleep(30)")
        with patch.object(codex, "_COMMAND", fake), patch.object(codex, "_BUDGET", 0.1):
            start = time.monotonic()
            self.assertEqual(self.client.discover("project"), ())
            self.assertLess(time.monotonic() - start, 2)
        self.spawn.assert_called_once()
        self.assertEqual(self.client.observations()[0]["state"], "unknown")


_real_popen = subprocess.Popen
