"""Selected Native caller -> enrolled read-only restore source, without sends.

The independent Control/placement verifier is an external boundary here; its
receiver and filesystem contracts have their own tests. This fixture checks
that normal eligibility actually consumes the source on cold restart and
does not block the loop or substitute fresh admission.
"""
import asyncio
from contextlib import nullcontext
from dataclasses import asdict, replace
from datetime import datetime, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_stokowski_scoped_author_launcher as scoped_fixture
import test_stokowski_control_normal_delivery as control_fixture
from uif.handoff_store import Hold
from uif.handoff_store import digest, wire
from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_author_owner_site import build_foo_author_attempt_inputs
from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts
from uif.stokowski_normal_delivery_runtime import bind_normal_delivery_runtime


class NormalDeliveryRestoreCallerTest(unittest.IsolatedAsyncioTestCase):
    def prepare(self):
        native = scoped_fixture.ScopedAuthorLauncherTests()
        native.addCleanup = self.addCleanup
        native.setUp()
        owner, issue, composition = native.owner, native.issue, native.lifecycle
        owner._issue_current_state[issue.id] = 'independent-review'
        owner._states_for = lambda _: {'independent-review': SimpleNamespace(
            type='agent', permission_mode='plan', session='fresh', publication={'role': 'review'},
            admission_review=False, hooks=None)}
        owner._uif_request_refill = Mock()
        restored = {}
        proof = SimpleNamespace(claim=SimpleNamespace(project='UIF'),
            assignment=native.author.assignment,
            stage_attempts=(('investigate', 'a'), ('independent-review', 'r'), ('publish', 'p')))
        composition.normal_delivery_proof = Mock(side_effect=lambda key: restored.get(key))
        composition.restore_normal_delivery = Mock(side_effect=lambda bound, current, accepted:
            restored.__setitem__(current.id, accepted))
        native.mount(assess_only=False, enable_author=False)
        return native, proof

    async def test_selected_native_cold_review_reads_original_off_loop_and_wakes_existing_intake(self):
        native, proof = self.prepare()
        owner, issue, composition = native.owner, native.issue, native.lifecycle
        entered, release = Event(), Event()
        loop_thread = get_ident()

        def read_control(hint, *, action):
            self.assertNotEqual(get_ident(), loop_thread)
            self.assertEqual(action, 'read')
            self.assertEqual((hint.project, hint.issue_id, hint.scope_sha256),
                ('UIF', issue.id, native.author.assignment.scope_sha256))
            entered.set()
            release.wait(timeout=2)
            return proof

        read = Mock(side_effect=read_control)
        with patch('uif.stokowski_normal_delivery_runtime.verify_normal_delivery_continuation') as verify:
            callbacks = bind_normal_delivery_runtime(composition=composition,
                installation_sha256='a' * 64, control_identity=object(),
                read_approved_plan=Mock(), review_owner_ready=Mock(), publisher_owner_ready=Mock(),
                read_control=read, read_admission=Mock(return_value=native.author),
                scope_for=native.publication.scope)
            self.assertIs(composition._normal_delivery_reader, callbacks.restore)
            self.assertFalse(owner._is_eligible(issue))
            self.assertFalse(owner._is_eligible(issue))
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            # A paced owner read must leave Native's event loop available.
            await asyncio.wait_for(asyncio.sleep(0), 0.1)
            self.assertEqual(read.call_count, 1)
            release.set()
            tasks = tuple(composition._normal_delivery_restore_tasks.values())
            await asyncio.wait_for(asyncio.gather(*tasks), 1)
            self.assertTrue(owner._is_eligible(issue))
            owner._uif_request_refill.assert_called_once_with()
            verify.assert_called_once()
            self.assertTrue(verify.call_args.kwargs['allow_stage_progression'])
        native.admit.assert_not_called()
        native.bind.assert_not_called()
        native.terminal.assert_not_called()

    async def test_unconfirmed_original_holds_only_recovery_and_never_wakes_or_dispatches(self):
        native, _ = self.prepare()
        owner, issue, composition = native.owner, native.issue, native.lifecycle
        read = Mock(side_effect=Hold('normal_delivery_original_unconfirmed'))
        bind_normal_delivery_runtime(composition=composition, installation_sha256='a' * 64,
            control_identity=object(), read_approved_plan=Mock(), review_owner_ready=Mock(),
            publisher_owner_ready=Mock(), read_control=read, read_admission=Mock(return_value=native.author),
            scope_for=native.publication.scope)
        self.assertFalse(owner._is_eligible(issue))
        await asyncio.gather(*tuple(composition._normal_delivery_restore_tasks.values()))
        self.assertEqual(composition._normal_delivery_restore_tasks, {})
        self.assertIsNone(composition.normal_delivery_proof(issue.id))
        owner._uif_request_refill.assert_not_called()
        native.bind.assert_not_called()
        native.terminal.assert_not_called()

    async def test_cold_retained_review_rehydrates_before_native_settlement_lookup(self):
        native, proof = self.prepare()
        owner, issue, composition = native.owner, native.issue, native.lifecycle
        attempt = SimpleNamespace(state_name='independent-review', session_id='retained-provider-session',
            settlement_record={'normal_delivery_control_request_id': 'retained-control-original',
                'normal_delivery_receipt_sha256': 'a' * 64,
                'scope_sha256': native.author.assignment.scope_sha256})
        owner.running[issue.id] = attempt
        read = Mock(return_value=proof)
        native.defaults[3].return_value = True
        with patch('uif.stokowski_normal_delivery_runtime.verify_normal_delivery_continuation'):
            bind_normal_delivery_runtime(composition=composition, installation_sha256='a' * 64,
                control_identity=object(), read_approved_plan=Mock(), review_owner_ready=Mock(),
                publisher_owner_ready=Mock(), read_control=read, read_admission=Mock(return_value=native.author),
                scope_for=native.publication.scope)
            self.assertFalse(await owner._resume_settlement(issue, attempt))
            native.defaults[3].assert_not_awaited()
            await asyncio.gather(*tuple(composition._normal_delivery_restore_tasks.values()))
            self.assertTrue(await owner._resume_settlement(issue, attempt))
        self.assertEqual(read.call_count, 1)
        self.assertEqual(read.call_args.kwargs, {'action': 'read'})
        native.defaults[3].assert_awaited_once_with(owner, issue, attempt)
        self.assertEqual(attempt.session_id, 'retained-provider-session')
        native.admit.assert_not_called()
        native.bind.assert_not_called()
        native.terminal.assert_not_called()

    async def test_legacy_boot_without_reader_does_not_invent_recovery(self):
        native, _ = self.prepare()
        self.assertFalse(native.owner._is_eligible(native.issue))
        self.assertEqual(native.lifecycle._normal_delivery_restore_tasks, {})
        self.assertIsNone(native.lifecycle._normal_delivery_reader)

    async def test_pinned_owner_retained_reader_recovers_moved_develop_without_fresh_grant(self):
        native, _ = self.prepare()
        control = control_fixture.NormalDeliveryControlTest()
        control.addCleanup = self.addCleanup
        control.setUp()
        p = control.p
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        p.root = Path(directory.name)
        p.root.chmod(0o700)
        workspace = p.root / p.admission.issue_identifier
        workspace.mkdir(mode=0o700)
        info = workspace.stat()
        prepared = {'path': str(workspace), 'device': info.st_dev, 'inode': info.st_ino,
                    'git_config_sha256': '2' * 64, 'prepared_tree_sha256': '3' * 64}
        placement = {'workspace': prepared, 'workspace_receipt_sha256': digest(prepared)}
        p.admission = replace(p.admission, workspace=workspace,
            workspace_directory=(info.st_dev, info.st_ino), placement_sha256=digest(prepared))
        p.envelope['entries'][0]['ordinary']['workspace_root'] = str(p.root)
        control.plan = replace(control.plan, admission=p.admission)
        control.candidate = replace(control.candidate, workspace_directory=p.admission.workspace_directory)
        control.action(p.hint)  # Existing accepted original; recovery cannot send another.
        control.claim = replace(control.claim, attempt_id='review-original')
        observed = p.source.return_value
        p.source.return_value = replace(observed, current_develop='9' * 40)
        raw_leaf = wire({'schema': 'uif.foo-writable-native-admission/1',
            'installation_sha256': p.installation, 'decision_sha256': digest(p.approved.proof()),
            'admission': asdict(p.admission) | {'workspace': str(p.admission.workspace)}})
        key = p.assignment.scope.key
        unused_provider = Mock(side_effect=AssertionError('Recovery cannot invoke a provider'))
        sender = FooAuthorSenderPorts(ProviderEnrollment('fixture', 'fixture', 'b' * 64, 'c' * 64,
            'd' * 64, key.workspace_id, key.project_id, 'maldous/uif', frozenset({'author'})),
            unused_provider, unused_provider)

        def workspace_reader(*, resolve_reviewed, **_):
            def observe(hint, *, expected_workspace_sha256):
                reviewed = resolve_reviewed(hint)
                self.assertEqual(reviewed.approved_workspace_sha256, expected_workspace_sha256)
                return placement
            return observe

        with patch('uif.stokowski_foo_writable_policy.protected_record', return_value=p.envelope), \
                patch('uif.stokowski_foo_writable_policy._protected_directory', return_value=nullcontext(10)), \
                patch('uif.stokowski_foo_writable_policy._read_record_at', return_value=raw_leaf), \
                patch('uif.stokowski_foo_author_owner_site.mount_workspace_observer', side_effect=workspace_reader):
            inputs = build_foo_author_attempt_inputs(policy_path=Path('/etc/fixture-author.json'),
                policy_sha256=digest(p.envelope), installation_sha256=p.installation,
                admission_root=p.leaf_root, workspace_root=p.root, journal_root=Path('/fixture/journal'),
                native_uid=os.geteuid(), observe_source=p.source, observe_retained_source=p.source,
                senders=(sender,))
            self.assertIsNone(inputs['read_control_decision']('UIF', p.hint.issue_id, p.hint.scope_sha256))
            self.assertEqual(inputs['read_retained_control_decision'](
                'UIF', p.hint.issue_id, p.hint.scope_sha256), p.admission)
            # The cold selected composition uses the retained callback and the
            # real Control read_original protocol, with actual placement checks.
            native.issue.id, native.issue.identifier = p.hint.issue_id, p.admission.issue_identifier
            native.owner._issue_current_state = {native.issue.id: 'independent-review'}
            native.publication.scope = lambda _: p.hint.scope_sha256
            composition = native.lifecycle
            composition.remote = SimpleNamespace(routes={}, transport=control.transport, identity=control.native,
                read_claim=lambda *_: control.claim, verify_claim=lambda *_: True,
                clock=lambda: datetime.fromtimestamp(1000, timezone.utc))
            restored = {}
            composition.normal_delivery_proof.side_effect = lambda issue_id: restored.get(issue_id)
            composition.restore_normal_delivery.side_effect = lambda owner, issue, proof: restored.__setitem__(issue.id, proof)
            reads = []
            def read_original(hint, *, action):
                reads.append(action)
                self.assertEqual(action, 'read')
                return control.action.read_original(hint)
            bind_normal_delivery_runtime(composition=composition, installation_sha256=p.installation,
                control_identity=control.control, read_approved_plan=lambda _: control.plan,
                review_owner_ready=unused_provider, publisher_owner_ready=unused_provider,
                read_control=read_original, read_admission=inputs['read_retained_control_decision'],
                scope_for=native.publication.scope)
            self.assertFalse(native.owner._is_eligible(native.issue))
            await asyncio.gather(*tuple(composition._normal_delivery_restore_tasks.values()))
            self.assertTrue(native.owner._is_eligible(native.issue))
            self.assertEqual(reads, ['read'])
            self.assertEqual(control.action(p.hint).control_request_id, control.grant.request_id)
            fresh = control_fixture.NormalDeliveryControlTest()
            fresh.addCleanup = self.addCleanup
            fresh.setUp()
            fresh.p.source.return_value = replace(fresh.p.source.return_value, current_develop='9' * 40)
            with self.assertRaisesRegex(Hold, 'normal_delivery_source_changed'):
                fresh.action(fresh.p.hint)  # A new original still needs current develop.
            self.assertNotIn('/v1/ordinary/delivery/continue', fresh.calls)
        self.assertEqual(control.calls.count('/v1/ordinary/delivery/continue'), 1)
        unused_provider.assert_not_called()
        native.bind.assert_not_called()
        native.terminal.assert_not_called()
