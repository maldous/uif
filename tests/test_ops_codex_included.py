"""Run the real included-capacity adapter against deterministic stdio frames."""

import json
import os
import time
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from uif import ops_codex_included as adapter
from uif.ops_chat import Prompt, Rejected, Source, _UnexpectedBilling

MODEL = "gpt-example"
PROMPT = Prompt("Which page?", (Source("providers", "See Providers", "public"),), ())


def limits():
    return dict(
        accountId="account",
        ordinaryUsageAllowed=True,
        rateLimitsByLimitId=dict(
            codex=dict(
                limitId="codex",
                planType="pro",
                credits=dict(hasCredits=False, unlimited=False, balance="0"),
                spendControlReached=False,
                rateLimitReachedType=None,
                primary=dict(usedPercent=34, resetsAt=int(time.time()) + 600),
            )
        ),
    )


def frames():
    def reply(i, **data):
        return dict(id=i, result=data)

    def event(method, **data):
        return dict(method=method, params=dict(threadId="thread", **data))

    return [
        reply(1),
        reply(2, requiresOpenaiAuth=True, account={"type": "chatgpt"}),
        reply(3, **limits()),
        reply(
            4,
            data=[
                dict(
                    model=MODEL,
                    hidden=False,
                    inputModalities=["text"],
                    supportedReasoningEfforts=[dict(reasoningEffort="low")],
                )
            ],
        ),
        reply(
            5,
            isolatedDynamicTools=True,
            instructionSources=[],
            thread=dict(
                ephemeral=True,
                environments=[],
                turns=[],
                model=MODEL,
                modelProvider="openai",
                id="thread",
            ),
            model=MODEL,
            modelProvider="openai",
            serviceTier="default",
            reasoningEffort="low",
            approvalPolicy="never",
            sandbox=dict(type="readOnly", networkAccess=False),
        ),
        reply(6, **limits()),
        reply(7, turn={"id": "turn"}),
        event(
            "item/completed",
            turnId="turn",
            item=dict(
                type="agentMessage",
                phase="final_answer",
                text=json.dumps(
                    dict(answer="Open Providers", references=["providers"])
                ),
            ),
        ),
        event(
            "thread/tokenUsage/updated",
            turnId="turn",
            tokenUsage=dict(last=dict(inputTokens=20, outputTokens=10, totalTokens=30)),
        ),
        event("turn/completed", turn=dict(id="turn", status="completed")),
        reply(8, threadUsage=None),
    ]


class IncludedTests(unittest.TestCase):
    def setUp(self):
        self.frames = frames()
        self.requests = []
        self.provider = adapter.CodexIncluded(models=[MODEL], approved=lambda: True)
        self.enterContext(patch.object(adapter, "_host", self.host))

    @contextmanager
    def host(self, approved, seconds):
        reader, writer = os.pipe()
        try:
            with os.fdopen(writer, "wb", buffering=0) as stdin:
                proc = SimpleNamespace(stdout=None, stdin=stdin)
                client = adapter._Client(
                    proc, "/fixture", approved, time.monotonic() + seconds
                )
                client.messages = iter(self.frames)
                yield client
        finally:
            with os.fdopen(reader, "rb") as data:
                self.requests.extend(json.loads(line) for line in data)

    def turns(self):
        return [r for r in self.requests if r["method"] == "turn/start"]

    def route(self):
        (route,) = self.provider.discover("project")
        return route

    def test_ordinary_only(self):
        for value in ("1", "0.001", "-1", None, False, "0e2", "", 0, " 0", "NaN"):
            with self.subTest(value=value):
                self.frames[2]["result"]["rateLimitsByLimitId"]["codex"]["credits"][
                    "balance"
                ] = value
                self.assertFalse(self.provider.discover("project"))
        self.assertFalse(self.turns())

    def test_refuse_unsupported_discovery(self):
        for field, value in (
            ("hidden", True),
            ("inputModalities", []),
            ("supportedReasoningEfforts", []),
        ):
            self.frames = frames()
            self.frames[3]["result"]["data"][0][field] = value
            self.assertFalse(self.provider.discover("project"))
        self.frames = frames()
        self.frames[1]["result"]["account"]["type"] = "apiKey"
        self.assertFalse(self.provider.discover("project"))

    def test_isolated_turn_and_telemetry(self):
        route = self.route()
        self.assertFalse(self.turns())
        self.assertTrue(route.verify(500).included_usage)
        self.assertEqual(route.complete(PROMPT).references, ("providers",))
        (turn,) = self.turns()
        self.assertEqual(turn["params"]["environments"], [])
        (row,) = self.provider.observations()
        self.assertEqual(row["total_tokens"], 30)
        self.assertNotIn("cost", row)
        self.assertNotIn("accountId", str(row))

    def test_recheck_before_sending(self):
        for i, key, value in (
            (2, "accountId", "different"),
            (4, "isolatedDynamicTools", False),
            (4, "instructionSources", ["other"]),
            (4, "model", "other"),
            (5, "ordinaryUsageAllowed", False),
            (5, "accountId", "changed"),
        ):
            self.frames = frames()
            route = self.route()
            self.frames[i]["result"][key] = value
            with self.assertRaises(Rejected):
                route.complete(PROMPT)
        self.assertFalse(self.turns())

    def test_no_replay_after_send(self):
        for change in (
            {"turnId": "wrong"},
            {"threadId": "wrong"},
            {"item": {"type": "commandExecution"}},
            {"item": {"type": "agentMessage", "phase": "final_answer", "text": "{}"}},
        ):
            self.frames = frames()
            self.frames[7]["params"].update(change)
            self.requests.clear()
            with self.assertRaisesRegex(RuntimeError, "Unconfirmed"):
                self.route().complete(PROMPT)
            self.assertEqual(len(self.turns()), 1)
        self.frames = frames()[:7]
        with self.assertRaisesRegex(RuntimeError, "Unconfirmed"):
            self.route().complete(PROMPT)

    def test_thread_cost_scope(self):
        self.frames[-1]["result"]["threadUsage"] = dict(
            threadId="unrelated", nativeUsageUsdMicros=0
        )
        self.route().complete(PROMPT)
        self.assertNotIn("cost", self.provider.observations()[0])
        self.frames[-1]["result"]["threadUsage"] = dict(
            threadId="thread", nativeUsageUsdMicros=1
        )
        with self.assertRaises(_UnexpectedBilling):
            self.route().complete(PROMPT)
        self.assertFalse(self.provider.discover("project"))

    def test_disagreeing_bucket_is_not_an_entitlement(self):
        legacy = limits()["rateLimitsByLimitId"]["codex"]
        legacy["credits"]["balance"] = "1"
        self.frames[2]["result"]["rateLimits"] = legacy
        self.assertFalse(self.provider.discover("project"))
        self.assertFalse(self.turns())

    def test_late_notifications_invalidate_quota_without_replay(self):
        for method in (
            "account/updated",
            "account/rateLimits/updated",
        ):
            with self.subTest(method=method):
                self.frames = frames()
                self.requests.clear()
                self.frames.insert(-1, {"method": method})
                self.assertEqual(self.route().complete(PROMPT).answer, "Open Providers")
                (row,) = self.provider.observations()
                self.assertEqual(row["state"], "unknown")
                self.assertNotIn("quotas", row)
                self.assertEqual(len(self.turns()), 1)

    def test_cumulative_usage_on_fresh_thread(self):
        self.frames[8]["params"]["tokenUsage"]["total"] = {"totalTokens": 150}
        self.route().complete(PROMPT)
        self.assertEqual(self.provider.observations()[0]["total_tokens"], 150)

    def test_late_model_change_invalidates_attribution(self):
        self.frames.insert(-1, {"method": "model/rerouted"})
        with self.assertRaisesRegex(RuntimeError, "Unconfirmed"):
            self.route().complete(PROMPT)
        self.assertEqual(self.provider.observations()[0]["state"], "unknown")
        self.assertEqual(len(self.turns()), 1)
