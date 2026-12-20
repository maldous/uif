import unittest
from unittest.mock import patch

from uif.stokowski_cloudflare.native_successor_provisioned_assignments import successor_owner_record
from uif.stokowski_cloudflare.ordinary_successor_projection import ProtectedSuccessorStage, successor_projection_bytes
from tests.delivery.test_ordinary_successor_admission import OrdinarySuccessorAdmissionTest


class SuccessorConsumerTest(unittest.TestCase):
    def setUp(self):
        self.case = OrdinarySuccessorAdmissionTest(); self.case.setUp()
        self.admission = self.case.prepare()
        self.identity = self.case.native
        self.stage = ProtectedSuccessorStage('investigate', 'replacement-stage', '9' * 64, '8' * 64)

    def test_reads_only_explicit_released_next_generation(self):
        raw = successor_projection_bytes(self.admission, self.stage, self.identity)
        with patch('uif.stokowski_cloudflare.native_successor_provisioned_assignments._read', return_value=raw):
            release_calls = []
            value = successor_owner_record('/protected-root', self.case.scope.key.issue_id, 2,
                identity=self.identity, epoch=2, workspace_id=self.case.scope.key.workspace_id,
                project_scope=lambda project, issue, source: self.case.scope,
                read_prior_release=lambda lease, completion: (release_calls.append((lease, completion)) or completion),
                observe_reclaim=lambda assignment: None)
            self.assertEqual(value.assignment, self.admission.assignment)
            self.assertEqual(value.admissions()['investigate']['attempt'], 'replacement-attempt')
            self.assertEqual(release_calls[0][0], self.admission.predecessor.lease)

    def test_rejects_missing_release_or_wrong_generation(self):
        raw = successor_projection_bytes(self.admission, self.stage, self.identity)
        with patch('uif.stokowski_cloudflare.native_successor_provisioned_assignments._read', return_value=raw):
            kwargs = dict(identity=self.identity, epoch=2, workspace_id=self.case.scope.key.workspace_id,
                project_scope=lambda project, issue, source: self.case.scope,
                observe_reclaim=lambda assignment: None)
            self.assertIsNone(successor_owner_record('/protected-root', self.case.scope.key.issue_id, 2,
                read_prior_release=lambda *_: None, **kwargs))
            self.assertIsNone(successor_owner_record('/protected-root', self.case.scope.key.issue_id, 3,
                read_prior_release=lambda *_: self.admission.predecessor.completion, **kwargs))

