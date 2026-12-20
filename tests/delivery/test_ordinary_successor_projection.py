import unittest

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_successor_admission import prepare_reclaimed_ordinary_admission
from uif.stokowski_cloudflare.ordinary_successor_projection import (
    ProtectedSuccessorStage,
    read_successor_projection,
    successor_projection_bytes,
)
from tests.delivery.test_ordinary_successor_admission import OrdinarySuccessorAdmissionTest


class OrdinarySuccessorProjectionTest(OrdinarySuccessorAdmissionTest):
    def setUp(self):
        super().setUp()
        self.admission = self.prepare()
        self.stage = ProtectedSuccessorStage('investigate', 'offmenu-packaging-inventory-v1',
            '9' * 64, 'a' * 64)

    def test_generation_file_and_round_trip_preserve_predecessor(self):
        raw = successor_projection_bytes(self.admission, self.stage, self.native)
        projection = read_successor_projection(raw, issue_id=self.scope.key.issue_id)
        self.assertEqual(projection.filename(), self.scope.key.issue_id + '.g2.json')
        self.assertEqual(projection.admission.predecessor, self.predecessor)
        self.assertEqual(projection.admission.assignment, self.admission.assignment)
        self.assertEqual(projection.admission.grant.body(), self.admission.grant.body())

    def test_distinct_stage_evidence_and_exact_bytes_are_required(self):
        with self.assertRaisesRegex(Hold, 'stage_not_distinct'):
            ProtectedSuccessorStage('investigate', 'new-stage', '9' * 64, '9' * 64)
        raw = successor_projection_bytes(self.admission, self.stage, self.native)
        with self.assertRaisesRegex(Hold, 'projection_record|projection_changed'):
            read_successor_projection(raw, issue_id='00000000-0000-0000-0000-000000000099')
        with self.assertRaisesRegex(Hold, 'invalid_json|projection_record|projection_changed'):
            read_successor_projection(raw[:-1] + b' ', issue_id=self.scope.key.issue_id)
