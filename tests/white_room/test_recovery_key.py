from pathlib import Path
import sys
import unittest
from uuid import UUID, uuid4

if __package__:
    from .fixture_identities import MAIN_KEY
else:
    from fixture_identities import MAIN_KEY


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from uif.handoff_store import Hold
from uif.quota_handoff import LinearKey, RecoveryContext

WORKSPACE = str(uuid4())
PROJECT = str(uuid4())
ISSUE = str(uuid4())
OTHER = str(uuid4())


def record():
    return dict(workspace_id=WORKSPACE, project_id=PROJECT, issue_id=ISSUE)


class RecoveryKey(unittest.TestCase):
    def test_canonical_record_preserves_fields_and_identity_order(self):
        # Input insertion order must not change the identity field order.
        value = dict(issue_id=ISSUE, project_id=PROJECT, workspace_id=WORKSPACE)
        key = LinearKey.from_record(value)
        self.assertEqual(key, LinearKey(WORKSPACE, PROJECT, ISSUE))
        self.assertEqual(key.workspace_id, WORKSPACE)
        self.assertEqual(key.project_id, PROJECT)
        self.assertEqual(key.issue_id, ISSUE)
        self.assertEqual(key.identity, f'{WORKSPACE}:{PROJECT}:{ISSUE}')
        self.assertEqual(key.claim_identity, f'{WORKSPACE}:{ISSUE}')

    def test_non_dict_records_are_refused(self):
        for value in (None, [], list(record().items()), WORKSPACE, 1, True):
            with self.subTest(value=value), self.assertRaisesRegex(Hold, '^linear_key_shape$'):
                LinearKey.from_record(value)

    def test_missing_and_extra_fields_are_refused(self):
        values = [{}, record() | {'owner': 'synthetic-worker'}]
        for field in record():
            value = record()
            del value[field]
            values.append(value)
        for value in values:
            with self.subTest(value=value), self.assertRaisesRegex(Hold, '^linear_key_shape$'):
                LinearKey.from_record(value)

    def test_malformed_or_non_string_uuid_in_each_field_is_refused(self):
        for field in record():
            for value in ('', 'not-a-uuid', MAIN_KEY, 'g' * 32,
                          WORKSPACE[:-1], None, True, 1, [], {}, UUID(WORKSPACE)):
                with self.subTest(field=field, value=value), self.assertRaisesRegex(
                        Hold, '^linear_uuid_required$'):
                    LinearKey.from_record(record() | {field: value})

    def test_parseable_but_noncanonical_uuid_in_each_field_is_refused(self):
        for field, canonical in record().items():
            for value in (canonical.upper(), canonical.replace('-', ''),
                          '{' + canonical + '}', 'urn:uuid:' + canonical,
                          ' ' + canonical, canonical + ' '):
                with self.subTest(field=field, value=value), self.assertRaisesRegex(
                        Hold, '^linear_uuid_required$'):
                    LinearKey.from_record(record() | {field: value})

    def test_project_move_changes_identity_but_not_claim_identity(self):
        original = LinearKey.from_record(record())
        moved = LinearKey.from_record(record() | {'project_id': OTHER})
        self.assertNotEqual(original, moved)
        self.assertNotEqual(original.identity, moved.identity)
        self.assertEqual(moved.identity, f'{WORKSPACE}:{OTHER}:{ISSUE}')
        self.assertEqual(original.claim_identity, moved.claim_identity)

    def test_workspace_or_issue_change_changes_both_identities(self):
        original = LinearKey.from_record(record())
        for field in ('workspace_id', 'issue_id'):
            changed = LinearKey.from_record(record() | {field: OTHER})
            with self.subTest(field=field):
                self.assertNotEqual(original.identity, changed.identity)
                self.assertNotEqual(original.claim_identity, changed.claim_identity)


class RecoveryContextContract(unittest.TestCase):
    def context(self, **changes):
        values = dict(key=LinearKey.from_record(record()),
                      source={'repository': 'synthetic/recovery'}, generation=1,
                      lane='local', owner='synthetic-worker',
                      evidence_ref='synthetic:recovery-evidence')
        return RecoveryContext(**(values | changes))

    def test_supported_lanes_and_positive_integer_generations(self):
        for lane in ('local', 'cloud'):
            for generation in (1, 2):
                with self.subTest(lane=lane, generation=generation):
                    context = self.context(lane=lane, generation=generation)
                    self.assertEqual(context.key, LinearKey.from_record(record()))
                    self.assertEqual(context.lane, lane)
                    self.assertEqual(context.generation, generation)

    def test_boolean_generations_are_not_positive_integers(self):
        for generation in (True, False):
            with self.subTest(generation=generation), self.assertRaisesRegex(
                    Hold, '^generation must be a positive integer$'):
                self.context(generation=generation)

    def test_nonpositive_and_non_integer_generations_are_refused(self):
        for generation in (0, -1, 1.0, '1', None):
            with self.subTest(generation=generation), self.assertRaisesRegex(
                    Hold, '^generation must be a positive integer$'):
                self.context(generation=generation)

    def test_unsupported_lanes_are_refused(self):
        for lane in ('unsupported', 'Local', 'cloud ', '', None):
            with self.subTest(lane=lane), self.assertRaisesRegex(Hold, '^invalid recovery lane$'):
                self.context(lane=lane)


if __name__ == '__main__':
    unittest.main()
