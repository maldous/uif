from dataclasses import replace
import unittest

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold
from uif.stokowski_foo_normal_git_custody import authorize_normal_git_custody
from uif.stokowski_native_git_publisher import ProtectedGitPublicationRequest


class NormalGitCustody(unittest.TestCase):
    def setUp(self):
        case = Fixture()
        case.setup(self)
        self.proof = case.proof
        self.request = ProtectedGitPublicationRequest(self.proof.workspace,
            self.proof.candidate.binding, 'b' * 32, 'a' * 64, 'observation', None)
        self.now = self.proof.claim.lease.expires_at - 1

    def authorize(self, request=None, *, claim=None, now=None):
        return authorize_normal_git_custody(request or self.request, continuation=self.proof,
            current=claim or self.proof.claim, author_original_sha256='3' * 64,
            observed_operation=self.request.operation, observed_record_sha256=self.request.record_sha256,
            now=self.now if now is None else now)

    def test_same_operation_uses_verified_workspace_and_author_original(self):
        row = self.authorize()
        self.assertEqual(row, self.authorize())
        self.assertEqual(row.workspace_directory, self.proof.workspace_directory)
        self.assertEqual(row.author_original_sha256, '3' * 64)
        self.assertEqual(row.operation, self.request.operation)

    def test_changed_workspace_or_candidate_is_refused(self):
        for request in (replace(self.request, workspace=self.request.workspace.parent),
                        replace(self.request, binding=replace(self.request.binding, candidate='c' * 40))):
            with self.assertRaises(Hold):
                self.authorize(request)

    def test_wrong_publish_attempt_or_expired_claim_is_refused(self):
        with self.assertRaises(Hold):
            self.authorize(claim=replace(self.proof.claim, attempt_id='other'))
        with self.assertRaises(Hold):
            self.authorize(now=self.proof.claim.lease.expires_at)


    def test_different_publication_operation_or_digest_is_refused(self):
        for request in (replace(self.request, operation='d' * 32),
                        replace(self.request, record_sha256='d' * 64)):
            with self.assertRaisesRegex(Hold, 'foo_normal_git_custody_publication_changed'):
                self.authorize(request)


class NormalGitCustodyOwner(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from unittest.mock import AsyncMock
        from uif.stokowski_foo_normal_git_custody import bind_normal_git_custody_owner
        from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt
        case = NormalGitCustody()
        case.addCleanup = self.addCleanup
        case.setUp()
        self.case = case
        self.request = replace(case.request, assert_current=AsyncMock())
        self.receipt = RepositoryMetadataReceipt(case.proof.workspace, 1000, 'a' * 64,
            1, 2, 3, 4, 'c' * 64, True, True, True)
        self.read = AsyncMock(return_value={'continuation': case.proof, 'current': case.proof.claim,
            'author_original_sha256': '3' * 64, 'observed_operation': case.request.operation,
            'observed_record_sha256': case.request.record_sha256})
        self.observe = AsyncMock(return_value=self.receipt)
        self.freeze = AsyncMock()
        self.transfer = bind_normal_git_custody_owner(read_current=self.read,
            observe_transfer=self.observe, freeze_original=self.freeze, clock=lambda: case.now)

    async def test_existing_exact_receipt_never_refreezes(self):
        self.assertEqual(await self.transfer(self.request), self.receipt)
        self.freeze.assert_not_called()

    async def test_lost_ack_uses_independent_readback_not_another_freeze(self):
        self.freeze.side_effect = TimeoutError()
        self.observe.side_effect = [None, self.receipt]
        self.assertEqual(await self.transfer(self.request), self.receipt)
        self.freeze.assert_awaited_once()
        self.assertEqual(self.observe.await_args_list[0], self.observe.await_args_list[1])

    async def test_unobserved_freeze_never_becomes_success(self):
        self.observe.return_value = None
        with self.assertRaisesRegex(Hold, 'foo_normal_git_custody_transfer_unverified'):
            await self.transfer(self.request)
        self.freeze.assert_awaited_once()
