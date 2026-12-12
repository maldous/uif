from dataclasses import replace
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold
from uif.stokowski_foo_delivery_site import FooGitPublisher, bind_foo_control_scoped_git_publisher
from uif.stokowski_native_git_publisher import ProtectedGitPublicationRequest


class ControlScopedGit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fixture = Fixture()
        fixture.setup(self)
        self.proof = fixture.proof
        self.binding = self.proof.candidate.binding
        self.core = SimpleNamespace(_normal_delivery_lock=Lock(),
            _normal_deliveries={self.binding.issue_id: (self.proof, {}, object())})
        self.verify = self.enterContext(patch(
            'uif.stokowski_normal_delivery_native.verify', return_value=self.proof.claim))
        self.original_check = AsyncMock()
        self.request = ProtectedGitPublicationRequest(self.proof.workspace, self.binding,
            'operation', 'd' * 64, 'observation', self.original_check)
        self.receipt = object()
        self.transfer = AsyncMock(return_value=self.receipt)
        self.enrolled = FooGitPublisher(Mock(), Mock(), Mock(), self.transfer)
        self.port = bind_foo_control_scoped_git_publisher(composition=self.core, port=self.enrolled)

    async def test_preserves_original_and_enrolled_custody(self):
        self.assertIs(self.port.execution, self.enrolled.execution)
        self.assertIs(await self.port.transfer_custody(self.request), self.receipt)
        forwarded = self.transfer.call_args.args[0]
        self.assertEqual(replace(forwarded, assert_current=self.original_check), self.request)
        self.assertEqual(self.verify.call_count, 2)

    async def test_wrong_candidate_or_non_publish_claim_stays_outside_custody(self):
        with self.assertRaises(Hold):
            await self.port.transfer_custody(replace(self.request,
                binding=replace(self.binding, candidate='a' * 40)))
        self.verify.return_value = replace(self.proof.claim,
            attempt_id=dict(self.proof.stage_attempts)['independent-review'])
        with self.assertRaises(Hold):
            await self.port.transfer_custody(self.request)
        self.transfer.assert_not_called()

    async def test_owner_cannot_continue_when_the_control_original_disappears(self):
        async def transfer(request):
            self.core._normal_deliveries.clear()
            await request.assert_current()
        self.transfer.side_effect = transfer
        with self.assertRaisesRegex(Hold, 'foo_git_publisher_control_original_absent'):
            await self.port.transfer_custody(self.request)
