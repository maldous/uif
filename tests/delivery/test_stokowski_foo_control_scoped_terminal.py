from dataclasses import replace
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold
from uif.stokowski_foo_terminal_owner_site import bind_foo_control_scoped_terminal
from uif.stokowski_native_terminal_settlement import (
    NativeTerminalOriginal, ProtectedNativeTerminalPort, ProtectedNativeTerminalRequest,
)


class ControlScopedTerminal(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f = Fixture()
        f.setup(self)
        self.proof = f.proof
        self.original = NativeTerminalOriginal(**f.capture['terminal_original'])
        self.admission = object()
        self.core = SimpleNamespace(_normal_delivery_lock=Lock(), _normal_deliveries={
            self.original.issue_id: (self.proof, {}, self.admission)})
        self.read = AsyncMock()
        self.submit = AsyncMock()
        self.assert_core = AsyncMock()
        self.port = bind_foo_control_scoped_terminal(composition=self.core,
            port=ProtectedNativeTerminalPort('UIF', 'maldous/uif', self.submit, self.read))
        self.observe = self.enterContext(patch(
            'uif.stokowski_normal_delivery_native.verify', return_value=self.proof.claim))

    async def test_owner_can_recheck_after_a_race_without_loading_another_original(self):
        await self.port.submit(ProtectedNativeTerminalRequest(self.original, self.assert_core))
        self.observe.assert_called_once_with(self.core, self.proof, self.admission)
        forwarded = self.submit.call_args.args[0]
        self.assertEqual(forwarded.original, self.original)
        self.core._normal_deliveries.clear()
        with self.assertRaises(Hold):
            await forwarded.assert_current()
        self.assertEqual(self.assert_core.await_count, 2)

    async def test_wrong_candidate_and_wrong_stage_cannot_reach_effect_owner(self):
        with self.assertRaises(Hold):
            await self.port.submit(ProtectedNativeTerminalRequest(
                replace(self.original, candidate='a' * 40), self.assert_core))
        self.observe.return_value = replace(
            self.proof.claim, attempt_id=dict(self.proof.stage_attempts)['independent-review'])
        with self.assertRaises(Hold):
            await self.port.submit(ProtectedNativeTerminalRequest(self.original, self.assert_core))
        self.submit.assert_not_called()

    async def test_retained_outcome_read_does_not_require_a_live_claim(self):
        self.core._normal_deliveries.clear()
        await self.port.read_original(self.original)
        self.observe.assert_not_called()
        self.read.assert_awaited_once_with(self.original)
