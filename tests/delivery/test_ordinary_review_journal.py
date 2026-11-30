from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_review_journal as journal
from test_ordinary_review_evidence import OrdinaryReviewEvidenceTest


class OrdinaryReviewJournalTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.case = OrdinaryReviewEvidenceTest()
        self.case.setUp()
        self.custody = journal.ReviewCustody(self.root, self.case.reviewer,
                                             os.geteuid(), os.geteuid()+1)
        safe = patch.object(journal, '_directory', lambda c: os.open(c.directory, os.O_RDONLY | os.O_DIRECTORY))
        safe.start()
        self.addCleanup(safe.stop)

    def test_exact_verdict_survives_replacement_and_changed_verdict_is_refused(self):
        case = self.case
        self.assertIsNone(journal.observe_review_verdict(self.custody, case.signal))
        self.assertEqual(journal.retain_review_verdict(self.custody, case.current, verdict=True), case.approval)
        self.assertEqual(journal.observe_review_verdict(replace(self.custody), case.signal), case.approval)
        with self.assertRaises(Hold):
            journal.retain_review_verdict(self.custody, case.current, verdict=False)
        self.assertEqual(journal.observe_review_verdict(self.custody, case.signal), case.approval)

    def test_self_review_same_os_principal_wrong_uid_and_altered_original(self):
        case = self.case
        with self.assertRaisesRegex(Hold, 'custody_identity'):
            replace(self.custody, native_uid=self.custody.reviewer_uid)
        with self.assertRaisesRegex(Hold, 'custody_independence'):
            journal.retain_review_verdict(replace(self.custody,
                reviewer=replace(case.reviewer,session_id=case.fence.owner_session)), case.current, verdict=True)
        with self.assertRaisesRegex(Hold, 'custody_writer'):
            journal.retain_review_verdict(replace(self.custody,reviewer_uid=os.geteuid()+2),
                                          case.current, verdict=True)
        with self.assertRaises(Hold):
            journal.retain_review_verdict(self.custody, replace(case.current, result_text='changed'), verdict=True)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_record_with_unsafe_mode_is_not_independent_proof(self):
        case = self.case
        journal.retain_review_verdict(self.custody, case.current, verdict=False)
        self.assertFalse(journal.observe_review_verdict(self.custody, case.signal).accepted)
        (self.root / journal._name(case.signal)).chmod(0o644)
        with self.assertRaisesRegex(Hold, 'custody_verdict'):
            journal.observe_review_verdict(self.custody, case.signal)
