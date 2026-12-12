"""Synthetic owner boundaries, real seal bytes, locks and restart checks."""
import asyncio
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import os
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_normal_install_handoff as fixtures
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_provisioning import _read_record_at, _publish_at
from uif.stokowski_foo_normal_install_handoff import Intent, Locator, OutcomeUnknown, _canonical
from uif.stokowski_foo_publish_fence import PublishFence
from uif.stokowski_foo_restarted_publish_owner import bind_paused_publish_restore
from uif.stokowski_foo_restarted_publish_readback import ExpectedRestart
from uif.stokowski_foo_restarted_publish_transport import _request, _parse, _RESTORE
from uif.stokowski_normal_terminal_completion import continuation_fingerprint


class Restart(IsolatedAsyncioTestCase):
    def setUp(self):
        f = self.f = fixtures.Regression()
        f.addCleanup = self.addCleanup
        f.setUp()
        self.proof = proof = f.proof
        self.binding = b = proof.candidate.binding
        path = f.path / 'seal'
        path.mkdir()
        self.fence = PublishFence(path, proof.installation_sha256, path.stat().st_dev, path.stat().st_ino)
        # Substitute the enrolled owner UID/directory only, never a seal or verdict.
        @contextmanager
        def directory(root, uid):
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                yield fd
            finally:
                os.close(fd)
        module = 'uif.stokowski_foo_publish_fence.'
        uid = os.getuid()
        self.enterContext(patch(module+'_protected_directory', directory))
        self.enterContext(patch(module+'_publish_at', lambda fd,n,r,_: _publish_at(fd,n,r,uid)))
        self.enterContext(patch(module+'_read_record_at', lambda fd,n,_: _read_record_at(fd,n,uid)))
        self.enterContext(patch(module+'os', wraps=os, **{'geteuid.return_value': 0}))
        self.record = dict(kind='worker', state='publish', phase='transition', issue_id=b.issue_id,
            identifier=b.issue, run=b.run, scope_sha256=b.scope_sha256,
            normal_delivery_control_request_id=proof.control_request_id,
            normal_delivery_receipt_sha256=proof.receipt_sha256,
            normal_delivery_authority_attempt_id=proof.claim.attempt_id)
        pin = sha256(wire(self.record)).hexdigest()
        f.prepared = replace(f.prepared, checkpoint_sha256=pin)
        f.checkpoint = pin
        locator = Locator(f.op, continuation_fingerprint(proof), digest(_canonical(proof, f.canonical)))
        self.intent = Intent(locator, f.prepared)
        self.expected = ExpectedRestart(b.issue_id, b.scope_sha256, b.run, f.prior.process,
            f.target.process, pin, locator.continuation_sha256, proof.claim.attempt_id)
        f.ports = replace(f.ports, prepare=lambda *_: f.prepared, seal_publish=self.fence.seal,
            verify_effect_fence=lambda intent: self.fence.frozen(intent, proof),
            observe_activation_original=lambda intent: f.target if intent == self.intent and f.installs else None)

    def test_live_send_excludes_activation_and_sealed_run_stays_closed(self):
        f = self.f
        with self.fence.sending(self.binding):
            with self.assertRaisesRegex(Hold, 'in_flight'):
                f.run_candidate()
        self.assertEqual(f.installs, 0)
        f.lose_activation_response = True
        with self.assertRaises(OutcomeUnknown):
            f.run_candidate()
        # A second process opens the original directory after the lost reply.
        restarted = replace(self.fence)
        with self.assertRaisesRegex(Hold, 'already_sealed'):
            with restarted.sending(self.binding):
                self.fail('duplicate Git send')
        self.assertTrue(restarted.frozen(self.intent, self.proof))
        self.assertEqual(f.run_candidate()['operation'], f.op)
        self.assertEqual((f.installs, f.rollbacks), (1, 0))

    def test_missing_actual_activation_original_refuses_even_on_successful_return(self):
        self.f.ports = replace(self.f.ports, observe_activation_original=lambda _: None)
        for _ in range(2):
            with self.assertRaises(OutcomeUnknown):
                self.f.run_candidate()
        self.assertEqual(self.f.installs, 1)
        self.assertFalse(list(self.f.path.glob("install-*.json")))

    def test_read_only_wire_never_authorizes_restore(self):
        installation = self.proof.installation_sha256
        raw = wire(_request(installation, self.expected))
        with self.assertRaises(Hold):
            _parse(raw, installation, _RESTORE)

    async def test_only_paused_same_claim_can_reopen_and_reconcile_without_dispatch(self):
        proof, e = self.proof, self.expected
        loop = asyncio.get_running_loop()
        issue = NS(id=e.issue_id, identifier=self.binding.issue)
        client = NS(fetch_issue=AsyncMock(return_value=issue))
        owner = NS(project_name='UIF', pool=NS(is_paused=Mock(return_value=True)), running={},
            claimed=set(), _tasks={}, _issue_current_state={}, _issue_state_runs={}, _pending_gates={},
            _ensure_linear_client=lambda:client, cfg=NS(tracker=NS(project_slug='fixture')),
            _publication_comments=AsyncMock(return_value=[]), _settlement_path=lambda _:proof.workspace)
        async def resolve(original, comments):
            self.assertIs(original, issue)
            owner.claimed.add(e.issue_id)
            owner.running[e.issue_id] = NS(status='settling', settlement_record=self.record)
            owner._issue_current_state[e.issue_id] = 'publish'
            owner._issue_state_runs[e.issue_id] = e.run
        owner._resolve_current_state = AsyncMock(side_effect=resolve)
        read = Mock(return_value=None)
        def control(o, i, scope, before_restore):
            self.assertTrue(before_restore(proof))
            read.return_value = (proof, proof.claim)
        composition = NS(ordinary_native_broker=lambda:NS(_owner=lambda project:(owner, loop)),
            remote=NS(identity=object(), read_claim=Mock(return_value=proof.claim),
                      verify_claim=Mock(return_value=True),
                      clock=lambda:datetime.fromtimestamp(self.f.now, timezone.utc)),
            _normal_delivery_reader=Mock(side_effect=control))
        restore = bind_paused_publish_restore(composition=composition, publication=NS(scope=lambda _:e.scope_sha256),
            fence=self.fence, native_uid=os.getuid(), observe_native=lambda:e.selected)
        prefix = 'uif.stokowski_foo_restarted_publish_owner.'
        with patch(prefix+'current_verified_delivery', read), patch(
                prefix+'read_restarted_publish_settlement', return_value=wire(self.record)) as checkpoint:
            with self.assertRaisesRegex(Hold, 'unsealed'):
                await restore(e, owner, loop)
            self.fence.seal(self.intent, proof)
            checkpoint.return_value = b'{}'
            with self.assertRaisesRegex(Hold, 'checkpoint_changed'):
                await restore(e, owner, loop)
            checkpoint.return_value = wire(self.record)
            owner._resolve_current_state.assert_not_awaited()
            await restore(e, owner, loop)
            await restore(e, owner, loop)
            owner._resolve_current_state.assert_awaited_once()
            owner.pool.is_paused.return_value = False
            with self.assertRaisesRegex(Hold, 'intake_open'):
                await restore(e, owner, loop)

    def test_enrolled_activation_lost_reply_restores_then_reads_same_attempt(self):
        from dataclasses import asdict
        from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals, bind_enrolled_publish_installer
        from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity

        f = self.f
        (f.path / "installer.lock").touch(mode=0o600)
        store = ProtectedInstallOriginals(f.path)
        identity = ControlProcessIdentity(os.getpid(), 'e'*32)
        native = lambda: f.active.process
        config = NS(installation_sha256=f.proof.installation_sha256, native_workspace_endpoint=object())
        calls, releases = [], {}
        def activate(intent):
            self.assertEqual(store.read_intent(intent.locator), intent)
            self.assertTrue(self.fence.frozen(intent, f.proof))
            calls.append("activate")
            f.active = f.target
            releases[intent] = dict(schema='uif.foo-release-activation-original/1',
                intent=asdict(intent), selection_original_sha256=intent.prepared.selection_sha256,
                selected=asdict(f.target))
            raise TimeoutError("synthetic lost reply")
        def client(*, restore=False, **kwargs):
            def request(expected):
                self.assertEqual(expected, self.expected)
                self.assertTrue(self.fence.permits_restore(expected, f.proof))
                calls.append("restore" if restore else "read")
                return True
            return request
        self.enterContext(patch('uif.stokowski_foo_install_owner_ports.os', wraps=os,
                                **{'getresuid.return_value':(0,0,0)}))
        self.enterContext(patch('uif.stokowski_foo_activation_owner.bind_control_systemd_identity',
                                return_value=native))
        self.enterContext(patch('uif.stokowski_foo_admission_publication_transport.bind_control_systemd_identity',
                                side_effect=lambda unit:native if unit == 'native.service' else lambda:identity))
        self.enterContext(patch('uif.stokowski_foo_restarted_publish_transport.bind_restarted_publish_client',
                                side_effect=client))
        def bind():
            return bind_enrolled_publish_installer(config=config, fence=self.fence,
                installer_unit='install.service', native_unit='native.service', enrollment_sha256='f'*64,
                originals=store, read_current=f.ports.read_current, read_canonical=f.ports.read_canonical,
                prepare=f.ports.prepare, verify_protected_prepared=f.ports.verify_protected_prepared,
                observe_active=f.ports.observe_active, release_transaction=activate,
                read_release_original=releases.get, authorize_rollback=f.authorize, rollback=f.rollback,
                clock=f.ports.clock)
        with self.assertRaises(OutcomeUnknown):
            bind()(f.proof, f.op)
        self.assertEqual(calls, ['activate'])
        receipt = bind()(f.proof, f.op)
        self.assertEqual(receipt, bind()(f.proof, f.op))
        self.assertEqual(receipt['selected'], asdict(f.target.process))
        self.assertEqual(calls, ['activate', 'restore', 'read'])
        with self.assertRaisesRegex(Hold, 'already_sealed'):
            with self.fence.sending(self.binding):
                self.fail('duplicate Git send')
