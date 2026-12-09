"""Cold recovery cannot release Assess-only before Native terminal checkpoint."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_native_remote_authority as fixture
import test_assess_only_completion as assess_fixture
from uif.effect_authority import Completion
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.assess_only_completion import render
from uif.stokowski_cloudflare.native_composition import NativeComposition, _retain_handoff_original


class AssessRecoveryReleaseOrder(TestCase):
    def test_crash_before_terminal_save_holds_both_dispositions_through_cold_recovery(self):
        for failed in (False, True):
            with self.subTest(failed=failed), TemporaryDirectory() as directory:
                path = Path(directory) / 'checkout'
                path.mkdir(mode=0o700)
                journal = path / '.git/uif-original-effects'
                journal.mkdir(mode=0o700, parents=True)
                checkpoint = path / '.stokowski/settlement.json'
                checkpoint.parent.mkdir()
                worker, remote = fixture.make()
                scope = replace(fixture.SCOPE, repository_id='1447590493',
                                key=replace(fixture.SCOPE.key, project_id='ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'))
                source = replace(fixture.SOURCE, repository='maldous/uif')
                grant = replace(fixture.GRANT, scope=scope, source=source, attempts=('assess',))
                fence = replace(fixture.FENCE, scope=scope, source=source)
                claim = replace(fixture.RECORD, project='UIF', lease=replace(fixture.RECORD.lease, fence=fence))
                worker.claim = claim
                original = grant.claim(fixture.OWNER)
                worker.original = dict(request_id=original.request_id, request_kind=original.kind,
                    request_sha256=fixture.transition_request_sha256(original), lease=asdict(claim.lease))
                key = original.request_id
                record_fixture = assess_fixture.ControlAssessCompletionTest()
                record_fixture.setUp()
                result = record_fixture.failure_original() if failed else record_fixture.original
                request = result['control_request']
                request.update(fence=asdict(fence), attempt_id='assess', claim_request_id=key,
                               grant_sha256=grant.expected_grant_sha256)
                schema = 'uif.assess-only-failure-attestation/1' if failed else 'uif.assess-only-attestation/1'
                request['request_id'] = digest({'schema': schema, **{k: v for k, v in request.items() if k != 'request_id'}})
                raw = wire(result)
                packet = render(raw, sha256(raw).hexdigest(), asdict(claim.lease))
                expected = packet['completion']['receipt_sha256']
                worker.completion = Completion(fence, True, expected)
                _retain_handoff_original(journal, key + '.assess-only-result', raw, 512 * 1024)
                compose = NativeComposition(remote, '/fixture')
                info = path.stat()
                compose.installation = lambda: {'assignments': {fixture.ISSUE: {
                    'workspace_binding': {'path': str(path), 'original_claim_id': key,
                                          'device': info.st_dev, 'inode': info.st_ino}}}}
                compose.retain_settled(grant, claim, path)
                compose.try_release(grant, path)  # Restart before settlement file write.
                self.assertFalse(any(action == '/v1/release' for action, _, _ in worker.calls))
                row = dict(issue_id=fixture.ISSUE, scope_sha256=grant.scope_sha256, session_id='assess',
                           run=request['run'], assess_only=True, state='assess', kind='worker',
                           phase='report-unknown', report_posted=False,
                           original_status='failed' if failed else 'succeeded',
                           provider_intent=result['intent'], provider_receipt=result.get('provider_receipt'),
                           result_text=result.get('result_text'),
                           assessment_terminal_failure=result.get('failure'))
                checkpoint.write_bytes(wire(row))
                compose.try_release(grant, path)
                self.assertFalse(any(action == '/v1/release' for action, _, _ in worker.calls))
                row.update(phase='complete', assess_only_completion_sha256=expected)
                checkpoint.write_bytes(wire(dict(row, session_id='wrong-attempt')))
                compose.try_release(grant, path)
                self.assertFalse(any(action == '/v1/release' for action, _, _ in worker.calls))
                checkpoint.write_bytes(wire(row))
                worker.completion = Completion(fence, True, 'a' * 64)
                with self.assertRaisesRegex(Hold, 'assess_only_completion_changed'):
                    compose.try_release(grant, path)
                worker.completion = Completion(fence, True, expected)
                compose.try_release(grant, path)
                compose.try_release(grant, path)
                self.assertEqual(sum(action == '/v1/release' for action, _, _ in worker.calls), 1)
