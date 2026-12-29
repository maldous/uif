"""Check browser authority for configured included Codex routes without launching a CLI."""

import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_ops_assistant_access as assistant
import test_ops_inference as inference
from test_ops_core import fixture
from test_ops_transport import (
    APPROVED_ORIGIN,
    HAS_TRANSPORT,
    OPERATOR_SECRET,
    authorization,
)

from uif.ops_auth import COOKIE, Auth
from uif.ops_chat import Admission, Answer, Chat, Rejected, Route
from uif.ops_core import Core
from uif.ops_inference import browser_active, configure

MODEL = "gpt-6-luna"
ANSWER = "Open Overview to review the last scan."


@unittest.skipUnless(HAS_TRANSPORT, "Optional Operations transports unavailable")
class CodexAccessTests(unittest.IsolatedAsyncioTestCase):
    browser_clients = assistant.AssistantAccessTests.browser_clients
    login = assistant.AssistantAccessTests.login
    ask = assistant.AssistantAccessTests.ask

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.journal, self.operation = fixture(root)
        self.addCleanup(self.journal.close)
        inference.InferenceConfigurationTests.set_status(self)
        self.assets = root / "dist"
        self.assets.mkdir()
        self.config = root / "config"
        self.config.mkdir(mode=0o700)
        self.auth = Auth(root / "auth")
        self.auth.set_secret("operator", OPERATOR_SECRET)
        self.core = Core(
            root / "state.db",
            assistant.REVISION,
            {"id": assistant.PROJECT, "name": "Synthetic project"},
            Mock(),
            Mock(),
            Mock(),
            Chat(),
        )
        self.stop = Event()
        self.before_submission = Mock()
        self.submitted = Mock(return_value=Answer(ANSWER, ("overview",), cost=0))
        self.discover = Mock(side_effect=self._discover_route)
        self.constructor = Mock(side_effect=self._included_adapter)
        self.contexts = []
        self.enterContext(
            patch("uif.ops_codex_included.CodexIncluded", self.constructor)
        )
        self.metadata = self.enterContext(
            patch("uif.ops_codex_chat.CodexChat.discover", return_value=())
        )
        self.enterContext(patch("uif.service.CONFIG", self.config))
        for name in (
            "socket.create_connection",
            "subprocess.Popen",
            "uif.service.credential",
        ):
            forbidden = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(forbidden.assert_not_called)

    def configure(self, **extra):
        grant = {
            "release": assistant.REVISION,
            "expires": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "openrouter_free": False,
            "codex_metadata": True,
            "reserve_requests": 1,
        } | extra
        inference.InferenceConfigurationTests.write_private(
            self.config / "operations-chat.json", json.dumps(grant)
        )
        self.assertTrue(configure(self.core, self.config, self.stop))

    def _included_adapter(self, *, models, approved):
        self.allowed = approved
        return SimpleNamespace(discover=self.discover, observations=list)

    def _observe_context(self, phase):
        active = browser_active.get()
        self.contexts.append(
            (phase, active() if callable(active) else None, self.allowed())
        )

    def _discover_route(self, project):
        self._observe_context("discover")
        return (
            Route(
                "included-fixture",
                "Codex/ChatGPT",
                MODEL,
                "codex_included",
                frozenset({project}),
                lambda *_: True,
                lambda _: Admission(
                    "available",
                    False,
                    8192,
                    frozenset({"text", "bounded_json"}),
                    included_usage=True,
                ),
                self._complete,
            ),
        )

    def _complete(self, prompt):
        self._observe_context("complete")
        self.before_submission()
        if not self.allowed():
            self._observe_context("revoked")
            raise Rejected("disabled")
        return self.submitted(prompt)

    async def test_opted_in_codex_route_requires_a_live_browser_turn(self):
        self.configure(codex_models=[MODEL])
        self.constructor.assert_called_once()
        self.assertEqual(tuple(self.constructor.call_args.kwargs["models"]), (MODEL,))
        self.assertTrue(callable(self.constructor.call_args.kwargs["approved"]))

        async with self.browser_clients() as (browser,):
            anonymous = await self.ask(browser, {"Origin": APPROVED_ORIGIN})
            self.assertEqual(anonymous.status_code, 401)

            headers = await self.login(browser)
            token = self.auth.issue_token("scoped-reader", assistant.MACHINE_SCOPES)
            machine = await self.ask(browser, headers | authorization(token))
            self.assertEqual(machine.status_code, 200)
            self.assertFalse(machine.json()["generated"])
            self.assertIsNone(machine.json().get("model"))
            self.assertIn("overview", machine.json()["references"])
            self.discover.assert_not_called()
            self.submitted.assert_not_called()
            self.assertEqual(self.contexts, [])

            response = await self.ask(browser, headers)

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["generated"])
        self.assertEqual(result["model"], MODEL)
        self.assertEqual(result["answer"], ANSWER)
        self.assertEqual(result["observation"]["release"], assistant.REVISION)
        self.discover.assert_called_once_with(assistant.PROJECT)
        self.submitted.assert_called_once()
        self.assertEqual(
            self.contexts, [("discover", True, True), ("complete", True, True)]
        )
        self.assertIsNone(browser_active.get())

    async def test_browser_revocation_changes_live_callback_before_submission(self):
        self.configure(codex_models=[MODEL])
        async with self.browser_clients() as (browser,):
            headers = await self.login(browser)
            cookie = browser.cookies[COOKIE]
            self.before_submission.side_effect = lambda: self.auth.logout(cookie)
            response = await self.ask(browser, headers)

        self.assertEqual(response.status_code, 401)
        self.assertNotIn(ANSWER, response.text)
        self.assertEqual(
            self.contexts,
            [
                ("discover", True, True),
                ("complete", True, True),
                ("revoked", False, False),
            ],
        )
        self.submitted.assert_not_called()
        self.assertIsNone(browser_active.get())

    async def test_legacy_metadata_grant_leaves_completion_opted_out(self):
        self.configure()
        async with self.browser_clients() as (browser,):
            response = await self.ask(browser, await self.login(browser))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["generated"])
        self.assertIn("overview", response.json()["references"])
        self.metadata.assert_called_once()
        self.constructor.assert_not_called()
        self.submitted.assert_not_called()
