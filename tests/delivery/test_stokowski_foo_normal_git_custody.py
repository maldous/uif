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
