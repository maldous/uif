from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_control_launch as launch
from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
from uif.stokowski_cloudflare.ordinary_completion_reconcile import CompletionReconcileOutcome
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
from uif.stokowski_cloudflare.ordinary_control_inputs import ApprovedPolicyHead
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly


class ControlLaunchTest(unittest.TestCase):
    def setUp(self):
        self.installation = '1' * 64
        self.snapshot = Path('/protected/control/snapshot.json')
        self.binding = launch.ControlLaunchBinding(
            release_binding_sha256='2' * 64, installation_sha256=self.installation,
            expected_coordinator_epoch=2,
            native_uid=1000, control_uid=983,
            identity=AuthorityIdentity('authority', '3' * 64, '4' * 64, 'native'),
            control_identity=AuthorityIdentity('authority', '3' * 64, '4' * 64, 'control'),
            transport=object.__new__(launch.AccessTransport), workspace_roots={'UIF': Path('/private/uif')},
            native_endpoint=OwnerEndpoint(Path('/run/uif/native.sock'), 1000),
            writer_endpoint=OwnerEndpoint(Path('/run/uif/writer.sock'), 0),
            writer_journal_root=Path('/private/control/journal'),
            decision_root=Path('/private/control/decisions'), standing_policy_snapshot=self.snapshot,
            baseline=ApprovedPolicyHead(self.installation, 1, '5' * 64), projects=('UIF',),
            observe_native_scope=Mock(), observe_authority_issue=Mock(), observe_source=Mock(),
            prepare_workspace=Mock(), completion_ingress=Mock(), recovery_tick=Mock())
        self.binding.transport.request = Mock(return_value={
            'authority_id': 'authority', 'deployment_sha256': '3' * 64,
            'policy_sha256': '4' * 64, 'session_id': 'control', 'role': 'control',
            'installation_sha256': self.installation, 'commissioned_sha256': self.installation,
            'coordinator_epoch': 2, 'stopped': False})

    def test_empty_snapshot_is_authenticated_but_cannot_issue_a_grant(self):
        head = ApprovedPolicyHead(self.installation, 1, '5' * 64)
        with patch.object(launch, 'bind_standing_policy_snapshot', return_value=lambda: (head, {'entries': []})), \
             patch.object(launch.os, 'getuid', return_value=983), \
             patch.object(launch.os, 'geteuid', return_value=983), \
             patch.object(launch, 'bind_split_control_admission') as compose:
            self.assertEqual(launch.observe_standing_policy(self.binding),
                             {'generation': 1, 'policy_sha256': '5' * 64, 'entries': 0})
            self.assertIs(launch.build_control_admission(self.binding), compose.return_value)
            self.assertIsNone(compose.call_args.kwargs['policy_path'])
            self.assertIsNone(compose.call_args.kwargs['observe_approved_head'])
            self.assertEqual(compose.call_args.kwargs['standing_policy_snapshot'], self.snapshot)
            self.assertFalse(compose.call_args.kwargs['coalesce_native_scope'])
            self.binding.transport.request.assert_called_once_with('/v1/status')

    def test_role_ports_keep_independent_completion_and_recovery(self):
        assembly = EnrolledAssembly('control', 983, 975, '2' * 64, self.installation,
            (('admission', OwnerEndpoint(Path('/run/uif/admission.sock'), 983)),
             ('completion', OwnerEndpoint(Path('/run/uif/completion.sock'), 983))),
            'uif.ordinary-role-assembly/3', (('admission', 1000), ('completion', 1000)))
        with patch.object(launch, 'build_control_admission', return_value=Mock()) as admission:
            ports, recovery = launch.build_control_role_ports(assembly=assembly, binding=self.binding)
        self.assertIs(ports['admission'], admission.return_value)
        self.assertIs(ports['completion'], self.binding.completion_ingress)
        self.assertIs(recovery, self.binding.recovery_tick)

    def test_existing_candidate_batch_capability_enables_paired_scope_coalescing(self):
        paired = replace(self.binding, resolve_approved=Mock(), prepare_candidate=Mock(),
                         prepare_candidates=Mock())
        head = ApprovedPolicyHead(self.installation, 1, '5' * 64)
        with patch.object(launch, 'bind_standing_policy_snapshot',
                          return_value=lambda: (head, {'entries': []})), \
             patch.object(launch.os, 'getuid', return_value=983), \
             patch.object(launch.os, 'geteuid', return_value=983), \
             patch.object(launch, 'bind_split_control_admission') as compose:
            launch.build_control_admission(paired)
        self.assertTrue(compose.call_args.kwargs['coalesce_native_scope'])
        self.assertIs(compose.call_args.kwargs['prepare_candidates'], paired.prepare_candidates)

    def test_empty_snapshot_composes_the_real_split_admission(self):
        head = ApprovedPolicyHead(self.installation, 1, '5' * 64)
        with patch.object(launch, 'bind_standing_policy_snapshot',
                          return_value=lambda: (head, {'entries': []})), \
             patch.object(launch.os, 'getuid', return_value=983), \
             patch.object(launch.os, 'geteuid', return_value=983):
            receive = launch.build_control_admission(self.binding)
        self.assertTrue(callable(receive))
        self.binding.transport.request.assert_called_once_with('/v1/status')

    def test_wrong_effective_identity_cannot_read_or_compose(self):
        with patch.object(launch.os, 'getuid', return_value=1000), \
             patch.object(launch.os, 'geteuid', return_value=1000):
            with self.assertRaisesRegex(Hold, 'launch_role'):
                launch.observe_standing_policy(self.binding)
            with self.assertRaisesRegex(Hold, 'launch_role'):
                launch.build_control_admission(self.binding)

    def test_same_generation_policy_mismatch_and_authority_epoch_hold(self):
        wrong_head = ApprovedPolicyHead(self.installation, 1, '9' * 64)
        with patch.object(launch, 'bind_standing_policy_snapshot', return_value=lambda: (wrong_head, {'entries': []})), \
             patch.object(launch.os, 'getuid', return_value=983), \
             patch.object(launch.os, 'geteuid', return_value=983):
            with self.assertRaisesRegex(Hold, 'policy_rollback'):
                launch.observe_standing_policy(self.binding)
        with patch.object(launch.os, 'getuid', return_value=983), \
             patch.object(launch.os, 'geteuid', return_value=983):
            self.binding.transport.request.return_value['coordinator_epoch'] = 3
            with self.assertRaisesRegex(Hold, 'launch_authority'):
                launch.verify_control_authority(self.binding)
            self.binding.transport.request.return_value.update(coordinator_epoch=2, stopped=True)
            with self.assertRaisesRegex(Hold, 'launch_authority'):
                launch.verify_control_authority(self.binding)

    def test_v6_review_ready_requires_the_enrolled_reviewer_and_keeps_old_ports_separate(self):
        wake = Mock()
        binding = replace(self.binding, reviewer_uid=1002, review_ready_ingress=wake)
        assembly = EnrolledAssembly('control', 983, 975, '2' * 64, self.installation,
            (('admission', OwnerEndpoint(Path('/run/uif/admission.sock'), 983)),
             ('completion', OwnerEndpoint(Path('/run/uif/completion.sock'), 983)),
             ('review-ready', OwnerEndpoint(Path('/run/uif/review-ready.sock'), 983))),
            'uif.ordinary-role-assembly/6',
            (('admission', 1000), ('completion', 1000), ('review-ready', 1002)))
        with patch.object(launch, 'build_control_admission', return_value=Mock()):
            ports, _ = launch.build_control_role_ports(assembly=assembly, binding=binding)
        self.assertIs(ports['review-ready'], wake)
        self.assertEqual(set(ports), {'admission', 'completion', 'review-ready'})

        wrong = replace(assembly, peer_uids=(('admission', 1000), ('completion', 1000),
                                              ('review-ready', 1003)))
        with self.assertRaisesRegex(Hold, 'review_ready_assembly'):
            launch.build_control_role_ports(assembly=wrong, binding=binding)

    def test_event_wake_drains_bounded_signal_without_running_full_recovery(self):
        from test_ordinary_completion_caller import FixedOrdinaryCompletionTest

        fixture = FixedOrdinaryCompletionTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        original = fixture.original
        signal = OrdinaryCompletionSignal('OffMenu', original.fence, original.attempt_id,
            original.claim_request_id, original.grant_sha256, 'e' * 64, original.run,
            original.request()[1])
        inbox = launch.BoundedControlWakeInbox(projects=('OffMenu',), limit=2)
        reconcile = Mock(return_value=(CompletionReconcileOutcome(signal, 'awaiting-review'),))
        recovery = Mock(return_value=CompletionRecoveryPage((), None, 0))
        tick = launch.bind_control_settlement_recovery(
            recovery=recovery, reconcile=reconcile, inbox=inbox)
        inbox.enqueue(signal)
        self.assertTrue(tick.wake_event.is_set())
        page = tick(limit=2, cursor='cursor', wake_only=True)
        self.assertEqual(page.items, (CompletionReconcileOutcome(signal, 'awaiting-review'),))
        self.assertEqual(page.next_cursor, 'cursor')
        recovery.assert_not_called()
        reconcile.assert_called_once_with((signal,))
        self.assertFalse(tick.wake_event.is_set())
