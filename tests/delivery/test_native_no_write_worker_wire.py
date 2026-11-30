"""The ordinary Python no-write path speaks the actual SQLite Worker protocol."""
from dataclasses import asdict, replace
from io import BytesIO
import json
import shutil
import subprocess
import unittest
from unittest.mock import Mock, patch

import test_native_read_only_settlement as native_fixture
from test_detached_normal_launch_worker import ROOT, WORKER
from test_native_remote_authority import ISSUE, NOW, OWNER, ROUTE
from uif.effect_authority import Completion
from uif.handoff_store import Hold, decode, wire
from uif.shared_issue_coordinator import _lease
from uif.stokowski_cloudflare.native_composition import _retain_handoff_original
from uif.stokowski_cloudflare.remote_authority import AccessTransport


class OrdinaryNoWriteWorkerWireTest(unittest.IsolatedAsyncioTestCase):
    freeze_existing_report = native_fixture.OrdinaryReadOnlySettlementTest.freeze_existing_report

    def setUp(self):
        node = shutil.which('node')
        if not node or int(subprocess.check_output([node, '-v'], text=True).split('.')[0][1:]) < 24:
            self.skipTest('Worker wire fixture requires Node 24+ and SQLite')
        native_fixture.OrdinaryReadOnlySettlementTest.setUp(self)
        self.grant = replace(self.grant, expected_coordinator_epoch=2, attempts=('investigate',))
        # Seed this fixture's protected assignment for the exact Worker grant
        # before creating its original. The inherited mock uses a prior epoch.
        installation = self.c.installation()
        binding = installation['assignments'][ISSUE]['workspace_binding']
        binding['original_claim_id'] = self.grant.claim(OWNER).request_id
        self.c.installation = lambda: installation
        self.bridge = subprocess.Popen([node, '--input-type=module', '-e', WORKER],
            cwd=ROOT / 'services/shared-authority', stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.close_bridge)
        self.bridge.stdin.write(json.dumps(dict(scope=asdict(self.grant.scope), source=asdict(self.grant.source),
            attempt=self.claim.attempt_id, reconstruction=self.grant.reconstruction_sha256,
            now=int(NOW.timestamp()), route=asdict(ROUTE), claim_id=self.grant.claim(OWNER).request_id,
            no_write=True, grant_validity=180)) + '\n')
        self.bridge.stdin.flush()
        original = json.loads(self.bridge.stdout.readline())
        self.claim = replace(self.claim, lease=_lease(original['original']['lease']))
        self.c._running.set((self.grant, self.claim))
        self.replace_demo_journal()
        self.stop_after_acceptance = False
        self.lose_release_ack = False

        class Reply(BytesIO):
            def __init__(self, value):
                super().__init__(wire(value['body']))
                self.status = value['status']
                self.headers = value['headers']

            def getheader(self, name, default=None):
                return self.headers.get(name.lower(), default)

        def connect(host, **_):
            self.assertEqual(host, 'fixture.example')
            connection = Mock()

            def request(method, path, *, body, headers):
                self.worker.calls.append((path, body, None))
                value = self.exchange(path, decode(body) if body else None)
                if self.stop_after_acceptance and path == '/v1/completion/read' and value['status'] == 200:
                    self.stop_after_acceptance = False
                    self.exchange('@stop')
                if self.lose_release_ack and path == '/v1/release' and value['status'] == 200:
                    self.lose_release_ack = False
                    self.exchange('@restart')
                    raise OSError('synthetic reply loss after the exact Worker release committed')
                connection.getresponse.return_value = Reply(value)

            connection.request.side_effect = request
            return connection

        self.https = self.enterContext(patch(
            'uif.stokowski_cloudflare.remote_authority.HTTPSConnection', side_effect=connect))
        self.enterContext(patch('uif.stokowski_cloudflare.remote_authority.protected_record',
            return_value={'client_id': 'fixture', 'client_secret': 'fixture'}))
        self.remote.transport = AccessTransport('https://fixture.example', '/unused')

    def close_bridge(self):
        self.bridge.stdin.close()
        try:
            self.bridge.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.bridge.kill()
            self.bridge.wait(timeout=5)
        self.bridge.stdout.close()

    def replace_demo_journal(self):
        _, original_id = self.c._managed_codex_original(ISSUE, self.claim.attempt_id)
        for suffix in ('.codex-intent', '.codex-result'):
            (self.journal / (original_id + suffix)).unlink()
        intent = dict(decode(self.intent), fence=asdict(self.claim.lease.fence))
        saved = _retain_handoff_original(self.journal, original_id + '.codex-intent', wire(intent), 8192)
        result = dict(decode(self.result), intent_sha256=saved.producer_sha256)
        _retain_handoff_original(self.journal, original_id + '.codex-result', wire(result), 256 * 1024)

    def exchange(self, path, body=None):
        self.bridge.stdin.write(json.dumps(dict(path=path, body=body)) + '\n')
        self.bridge.stdin.flush()
        return json.loads(self.bridge.stdout.readline())

    def attest_current_read_only_result(self):
        _, expected = self.c.read_only_completion_inputs(self.native, self.issue, self.attempt,
                                                         self.grant, self.claim)
        completion = Completion(self.claim.lease.fence, True, expected)
        self.exchange('@attest-completion', {'request_id': 'review-verified-exact-stock-result',
            'fact': {'kind': 'completion', 'completion': asdict(completion)}})
        return expected

    async def test_exact_worker_control_attestation_releases_once_after_reopen(self):
        self.freeze_existing_report()
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        expected = self.attest_current_read_only_result()
        self.lose_release_ack = True
        self.exchange('@restart')
        self.c._running.set(None)
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.c.try_release(self.grant, self.path)
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertEqual(sum(path == '/v1/release' for path, _, _ in self.worker.calls), 1)
        self.assertEqual(self.record['no_write_completion_sha256'], expected)
        self.native_report.assert_not_awaited()
        self.native_resume.assert_not_awaited()

    async def test_worker_rejects_a_stopped_fence_without_any_effect(self):
        self.freeze_existing_report()
        self.exchange('@stop')
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertIn('/v1/claim/no-write', [path for path, _, _ in self.worker.calls])
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertFalse(any(path == '/v1/release' for path, _, _ in self.worker.calls))

    async def test_stop_after_attestation_read_cannot_retire_native_original(self):
        self.freeze_existing_report()
        self.attest_current_read_only_result()
        self.stop_after_acceptance = True
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertFalse(self.stop_after_acceptance)
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertEqual(self.native.finished, 0)
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertFalse(any(path == '/v1/release' for path, _, _ in self.worker.calls))

    async def test_expired_grant_keeps_authentic_historical_result_but_not_current_permission(self):
        self.freeze_existing_report()
        expected = self.attest_current_read_only_result()
        self.exchange('@advance-fixture-clock', {'seconds': 181})
        old = self.remote.original_lease(self.grant)
        self.assertEqual(old.fence, self.claim.lease.fence)
        historical = self.remote.transport.request('/v1/completion/read', {'current': asdict(old)})
        self.assertEqual(historical, asdict(Completion(old.fence, True, expected)))
        refused = self.exchange('/v1/claim/no-write',
                                {'fence': asdict(old.fence), 'attempt_id': self.claim.attempt_id})
        self.assertEqual(refused['status'], 403)
        self.assertEqual(refused['body'], {'error': 'issue_grant_not_current'})
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertEqual(self.native.finished, 0)
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertFalse(any(path == '/v1/release' for path, _, _ in self.worker.calls))

    async def test_new_literal_does_not_allow_other_malformed_paths(self):
        for path in ('/v1/claim/no%2dwrite', '/v1/claim/no-write/evil', '/v1/other-route',
                     '/v1/claim/no-write?renew=true', '/v1/claim/no-write#fragment',
                     '/v1/claim/no\nwrite', 'https://fixture.example/v1/claim/no-write'):
            with self.subTest(path=path), self.assertRaisesRegex(Hold, 'authority_route'):
                self.remote.transport.request(path, {})
        self.https.assert_not_called()
