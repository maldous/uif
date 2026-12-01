from dataclasses import asdict, replace
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import unittest

import test_ordinary_admission_evidence as fixture
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_control_inputs import ApprovedPolicyHead, bind_snapshot_policy_reader
from uif.stokowski_cloudflare.standing_policy_store import (
    decode_snapshot, empty_baseline, next_snapshot,
)


class StandingPolicyTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.OrdinaryAdmissionEvidenceTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.approval = self.fixture.approved
        self.hint = self.fixture.hint
        self.installation = self.approval.installation_sha256
        self.projects = (self.hint.project,)
        self.empty = empty_baseline(installation_sha256=self.installation)
        self.approved = self.snapshot(self.empty, [
            decode(wire({**asdict(self.approval), 'workspace_root':str(self.approval.workspace_root)}))
        ])
        self.removed = self.snapshot(self.approved, [])

    @staticmethod
    def snapshot(prior, entries):
        successor = deepcopy(prior)
        successor['envelope']['entries'] = entries
        successor['head']['generation'] += 1
        successor['head']['policy_sha256'] = digest(successor['envelope'])
        return successor

    def advance(self, current, submitted, **kw):
        args = dict(expected_current_sha256=digest(current) if current else None,
            reviewed_sha256=digest(submitted), installation_sha256=self.installation,
            projects=self.projects)
        return next_snapshot(current, submitted, **(args | kw))

    def test_empty_baseline_and_exact_signed_pin_but_no_bootstrap_rows(self):
        self.assertEqual(self.advance(None, self.empty), self.empty)
        not_empty = deepcopy(self.approved)
        not_empty['head']['generation'] = 1
        with self.assertRaisesRegex(Hold, 'bootstrap_empty'):
            self.advance(None, not_empty)
        with self.assertRaisesRegex(Hold, 'review_pin'):
            self.advance(None, self.empty, reviewed_sha256='9'*64)

    def test_generation_compare_and_set_replay_and_rollback_rejected(self):
        self.assertEqual(self.advance(self.empty, self.approved), self.approved)
        self.assertEqual(self.advance(self.approved, self.approved), self.approved)
        self.assertEqual(self.advance(self.approved, self.removed), self.removed)
        for new in (self.empty, self.approved):
            with self.assertRaisesRegex(Hold, 'generation_conflict'):
                self.advance(self.removed, new)
        with self.assertRaisesRegex(Hold, 'generation_conflict'):
            self.advance(self.empty, self.removed)
        with self.assertRaisesRegex(Hold, 'generation_conflict'):
            self.advance(self.approved, self.removed, expected_current_sha256='9'*64)

    def test_installation_hash_scope_and_duplicate_rows(self):
        with self.assertRaisesRegex(Hold, 'standing_policy_pin'):
            decode_snapshot(self.approved, '9'*64, self.projects)
        with self.assertRaisesRegex(Hold, 'standing_policy_scope'):
            decode_snapshot(self.approved, self.installation, ('other',))
        duplicate = self.snapshot(self.approved, self.approved['envelope']['entries']*2)
        with self.assertRaisesRegex(Hold, 'standing_policy_scope'):
            self.advance(self.approved, duplicate)

    def test_reader_picks_up_reviewed_new_plan_and_removal_without_restarting(self):
        with patch('uif.stokowski_cloudflare.standing_policy_store.protected_record') as load:
            reader = bind_snapshot_policy_reader(snapshot_path=Path('/protected/snapshot.json'),
                baseline=ApprovedPolicyHead(**self.empty['head']), projects=self.projects)
            load.return_value = self.empty
            self.assertIsNone(reader(self.hint))
            load.return_value = self.approved
            self.assertEqual(reader(self.hint), self.approval)
            load.return_value = self.removed
            self.assertIsNone(reader(self.hint))
            load.return_value = self.approved
            with self.assertRaisesRegex(Hold,'head_unverified'):
                reader(self.hint)

    def test_drift_holds_and_out_of_scope_does_not_observe(self):
        with patch('uif.stokowski_cloudflare.standing_policy_store.protected_record',
                   side_effect=[self.approved, self.removed]) as load:
            reader = bind_snapshot_policy_reader(snapshot_path=Path('/protected/snapshot.json'),
                baseline=ApprovedPolicyHead(**self.empty['head']), projects=self.projects)
            self.assertIsNone(reader(replace(self.hint,project='other')))
            self.assertEqual(load.call_count,0)
            with self.assertRaisesRegex(Hold,'head_changed'):
                reader(self.hint)
