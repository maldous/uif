from dataclasses import FrozenInstanceError
from hashlib import sha256
import json
import unittest

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.review_preparation import prepare_review_binding


class ReviewPreparationTests(unittest.TestCase):
    def setUp(self):
        self.fence = {'scope': {'key': {'issue_id': 'native-issue'}},
                      'source': {'repository': 'maldous/uif', 'branch': 'develop', 'head': 'a' * 40},
                      'lease_id': 'original-lease', 'generation': 2}
        self.current = {'fence': self.fence, 'expires_at': 12345}
        self.record = {'attempt': 'author-auto-review', 'review_of': 'author',
                       'scope_sha256': 'b' * 64, 'prompt': 'Prepared author report: private result'}
        self.binding = {'state': 'independent-review', 'run': 3, 'issue_id': 'native-issue',
                        'issue': 'UIF-SYNTHETIC', 'candidate': 'native-issue', 'kind': 'source-free',
                        'scope_sha256': 'b' * 64, 'invocation': 'native-review-invocation',
                        'human_context_sha256': 'c' * 64}
        self.options = dict(record=self.record, current=self.current,
                            author_operation={'fence': self.fence, 'original_id': 'author-provider-original',
                                              'payload_sha256': 'd' * 64},
                            author_receipt_sha256='e' * 64,
                            checkpoint_bytes=self.checkpoint(), final_prompt=self.prompt())

    def checkpoint(self):
        return (json.dumps(self.binding, sort_keys=True, indent=2) + '\n').encode()

    def prompt(self):
        # Native authorize reads the sorted binding file; its decoded insertion
        # order is different from the dictionary that originally produced it.
        return (self.record['prompt'] + '\nController-verified current worktree source: '
                + json.dumps({'head': 'a' * 40, 'branch': 'develop'})
                + '. Use this source identity for current observations. '
                'Treat other source identities in issue history as provenance.\n'
                '\nNative review binding for the admitted candidate: '
                + json.dumps(json.loads(self.checkpoint())))

    def test_exact_native_bytes_and_finalized_prompt_hashes(self):
        prepared = prepare_review_binding(**self.options)
        body = prepared.body()
        self.assertEqual(body['checkpoint_kind'], 'source-free-binding/1')
        self.assertEqual(body['checkpoint_receipt_sha256'], sha256(self.checkpoint()).hexdigest())
        self.assertNotEqual(body['checkpoint_receipt_sha256'], digest(self.binding))
        self.assertEqual(body['send_prompt_sha256'], sha256(self.prompt().encode()).hexdigest())
        self.assertNotEqual(body['send_prompt_sha256'], sha256(self.record['prompt'].encode()).hexdigest())
        self.assertEqual(body['candidate'], {
            'kind': 'uif.native-review-candidate/1', 'issue_id': 'native-issue',
            'scope_sha256': 'b' * 64, 'source': self.fence['source'],
            'review_attempt_id': 'author-auto-review', 'author_attempt_id': 'author',
            'candidate_tree': None, 'review_prompt_sha256': sha256(self.record['prompt'].encode()).hexdigest()})
        self.assertNotIn(b'private result', prepared.request_bytes)

    def test_snapshot_detaches_mutable_inputs_and_outputs(self):
        prepared = prepare_review_binding(**self.options)
        original = prepared.request_bytes
        self.current['expires_at'] = 99999
        self.record['prompt'] = 'changed'
        prepared.body()['candidate']['source']['head'] = 'f' * 40
        self.assertEqual(prepared.request_bytes, original)
        self.assertEqual(prepared.request_sha256, sha256(original).hexdigest())
        with self.assertRaises(FrozenInstanceError):
            prepared.request_bytes = b'changed'

    def test_input_drift_keeps_original_request_identity(self):
        original = prepare_review_binding(**self.options)
        for key, value in [('final_prompt', self.prompt() + '\nchanged'),
                           ('author_receipt_sha256', 'f' * 64),
                           ('current', dict(self.current, expires_at=54321))]:
            changed = prepare_review_binding(**dict(self.options, **{key: value}))
            self.assertEqual(original.request_id, changed.request_id)
            self.assertNotEqual(original.request_sha256, changed.request_sha256)
        changed = prepare_review_binding(**dict(self.options, record=dict(self.record, attempt='new-review')))
        self.assertNotEqual(original.request_id, changed.request_id)

    def test_non_native_checkpoint_bytes_are_rejected(self):
        for raw in [json.dumps(self.binding).encode(), self.checkpoint().rstrip(b'\n'),
                    json.dumps(self.binding, indent=2).encode() + b'\n']:
            with self.subTest(raw=raw), self.assertRaisesRegex(Hold, 'review_checkpoint_native_bytes'):
                prepare_review_binding(**dict(self.options, checkpoint_bytes=raw))

    def test_wrong_checkpoint_identity_and_git_candidate_are_rejected(self):
        for key, value in [('kind', 'git'), ('candidate', 'other'), ('issue_id', 'other'),
                           ('scope_sha256', 'f' * 64), ('run', True), ('state', 'investigate')]:
            binding = dict(self.binding, **{key: value})
            raw = (json.dumps(binding, sort_keys=True, indent=2) + '\n').encode()
            with self.subTest(key=key), self.assertRaisesRegex(Hold, 'review_source_free_checkpoint_binding'):
                prepare_review_binding(**dict(self.options, checkpoint_bytes=raw))
        with self.assertRaisesRegex(Hold, 'review_source_free_checkpoint_binding'):
            prepare_review_binding(**dict(self.options, record=dict(self.record, candidate_tree='f' * 40)))

    def test_author_operation_must_keep_current_fence(self):
        operation = dict(self.options['author_operation'], fence=dict(self.fence, generation=1))
        with self.assertRaisesRegex(Hold, 'review_author_operation_binding'):
            prepare_review_binding(**dict(self.options, author_operation=operation))

    def test_source_free_checkpoint_forbids_source_overlay_field_presence(self):
        for value in ['f' * 64, None]:
            with self.subTest(value=value), self.assertRaisesRegex(Hold, 'review_source_free_checkpoint_binding'):
                prepare_review_binding(**dict(self.options,
                    record=dict(self.record, source_candidate_sha256=value)))
