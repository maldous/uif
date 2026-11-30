"""Local Python AccessTransport to actual SQLite authority wire for project enrollment."""
from dataclasses import asdict, replace
from unittest.mock import patch

import test_native_no_write_worker_wire as same_worker


class DynamicProjectWorkerWireTest(same_worker.OrdinaryNoWriteWorkerWireTest):
    def setUp(self):
        position = "  if (input.path === '@inspect') {"
        owner_fixture_protocol = """  if (input.path === '@enroll-fixture' || input.path === '@grant-fixture') {
    const path = input.path === '@enroll-fixture' ? 'project/enroll' : 'grant';
    console.log(JSON.stringify(await call('control', path, input.body)));
    continue;
  }
"""
        self.assertIn(position, same_worker.WORKER)
        with patch.object(same_worker, 'WORKER', same_worker.WORKER.replace(
                position, owner_fixture_protocol + position, 1)):
            super().setUp()

    # Do not rerun or inherit the independent no-write tests in discovery.
    test_exact_worker_control_attestation_releases_once_after_reopen = None
    test_worker_rejects_a_stopped_fence_without_any_effect = None
    test_new_literal_does_not_allow_other_malformed_paths = None
    test_stop_after_attestation_read_cannot_retire_native_original = None
    test_expired_grant_keeps_authentic_historical_result_but_not_current_permission = None

    def test_dynamic_project_ordinary_claim_uses_worker_enrollment_and_preserves_offmenu_original(self):
        alias = 'Fixture-Project'
        key = replace(self.grant.scope.key, project_id='00000000-0000-4000-8000-000000000031',
                      issue_id='00000000-0000-4000-8000-000000000032')
        source = replace(self.grant.source, repository='example/native-fixture')
        scope = replace(self.grant.scope, repository_id='native-repository-fixture', key=key)
        grant = replace(self.grant, scope=scope, source=source, attempts=('enrolled-ordinary-fixture',))
        attempt = grant.attempts[0]
        evidence = 'e' * 64
        binding = {'project': alias, 'workspace_id': key.workspace_id, 'project_id': key.project_id,
                   'repository_id': scope.repository_id, 'repository': source.repository}
        previous = self.remote.read_claim('OffMenu', self.claim.attempt_id, True)
        self.assertEqual(previous, self.claim)
        self.assertEqual(self.exchange('@enroll-fixture', {
            'request_id': 'enroll-native-ordinary-fixture', 'expected_coordinator_epoch': 2,
            'binding': binding, 'evidence_sha256': evidence,
        }), {'binding': binding, 'evidence_sha256': evidence})
        self.assertEqual(self.remote.project_scope(alias, key.issue_id, source), scope)
        receipt = self.exchange('@grant-fixture', {'request_id': 'grant-native-ordinary-fixture',
            'previous_sha256': None, 'grant': {'scope': asdict(scope), 'source': asdict(source),
                'sessions': [self.remote.identity.session_id], 'attempt_ids': [attempt],
                'reconstruction_sha256': grant.reconstruction_sha256,
                'valid_until': int(same_worker.NOW.timestamp()) + 300, 'allow_comments': False,
                'allow_uploads': False, 'allow_provider': True, 'review_of': {},
                'result_retention': {'max_response_bytes': 65536, 'max_retained_results': 1,
                    'readers': [self.remote.identity.session_id, 'control-session'],
                    'evidence_sha256': evidence}}})
        grant = replace(grant, expected_grant_sha256=receipt['grant_sha256'])
        claim = self.remote.acquire(grant, attempt, project=alias)
        self.assertEqual(claim.project, alias)
        self.assertEqual(claim.lease.fence.scope, scope)
        self.assertEqual(claim.lease.fence.source, source)
        self.assertEqual(self.remote.read_claim('OffMenu', previous.attempt_id, True), previous)
        self.assertIsNone(self.remote.read_claim('OffMenu', attempt, True))

        self.exchange('@restart')
        self.assertEqual(self.remote.acquire(grant, attempt, project=alias), claim)
        self.assertEqual(self.remote.read_claim('OffMenu', previous.attempt_id, True), previous)
        self.assertEqual(sum(path == '/v1/claim' for path, _, _ in self.worker.calls), 1)
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
