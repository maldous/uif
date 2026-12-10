"""The actual enrolled Author runtime resolves its bound original without static rows."""
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_writable_author_runtime as fixture
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_writable_author_runtime import WritableAuthorRuntime


class EnrolledWritableAssignmentTests(TestCase):
    def setUp(self):
        self.fx = fixture.WritableAuthorRuntimeTest()
        self.fx.setUp()
        for callback, args, kwargs in self.fx._cleanups:
            self.addCleanup(callback, *args, **kwargs)
        self.fx._cleanups.clear()
        self.remote = self.fx.remote
        self.remote.observe_native_assignment = Mock(return_value={
            'authority': asdict(self.remote.identity), 'installation_sha256': '1' * 64,
            'coordinator_epoch': 4, 'state': 'owned'})
        self.remote.original_lease = Mock(side_effect=AssertionError('unsupported claim/observe'))
        self.remote.renew = Mock(side_effect=AssertionError('unexpected renewal'))
        self.remote.read_claim.side_effect = lambda project, key, by_attempt: self.fx.claim if by_attempt else None
        self.native = NativeComposition(self.remote, '/unused')
        self.native.installation = Mock(return_value={'assignments': {}, 'coordinator_epoch': 4,
            'workspace_id': self.fx.assignment.scope.key.workspace_id})
        self.fx.composition = self.native
        self.runtime = self.fx.restart()
        self.native.install_writable_author_runtime(self.runtime)
        self.placement = self.enterContext(patch('uif.stokowski_writable_author_runtime._placement'))

    def lookup(self):
        return self.native.assignment('UIF', self.fx.issue.id, self.fx.assignment.scope_sha256)

    def test_real_runtime_bound_original_resolves_current_without_static_or_provisioned_map(self):
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.assertIs(self.lookup(), self.fx.assignment)
            self.assertIs(self.native.current(self.fx.issue.id), self.fx.claim)
            self.remote.acquire.assert_called_once()
            self.remote.observe_native_assignment.assert_called_with(self.fx.assignment, self.fx.claim.attempt_id)
        self.assertIsNone(self.lookup())
        self.remote.original_lease.assert_not_called()
        self.remote.renew.assert_not_called()

    def test_detached_context_and_unenrolled_runtime_do_not_supply_assignment(self):
        pair = self.native._running.set((self.fx.assignment, self.fx.claim))
        try:
            with self.assertRaisesRegex(Hold, 'original_unverified'):
                self.lookup()
            self.native._writable_author_runtime = None
            self.assertIsNone(self.lookup())
        finally:self.native._running.reset(pair)
        self.remote.acquire.assert_not_called()
        self.remote.original_lease.assert_not_called()

    def test_foreign_query_never_resolves_or_borrows_active_original(self):
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.remote.observe_native_assignment.reset_mock()
            self.assertIsNone(self.native.assignment('Other', self.fx.issue.id, self.fx.assignment.scope_sha256))
            self.assertIsNone(self.native.assignment('UIF', 'different-issue', self.fx.assignment.scope_sha256))
            self.assertIsNone(self.native.assignment('UIF', self.fx.issue.id, '0' * 64))
            self.remote.observe_native_assignment.assert_not_called()

    def test_changed_claim_fence_expiry_or_effective_grant_holds_original(self):
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            for claim in (replace(self.fx.claim, attempt_id='another-attempt'),
                          replace(self.fx.claim, lease=replace(self.fx.claim.lease, expires_at=999)),
                          replace(self.fx.claim, lease=replace(self.fx.claim.lease,
                              fence=replace(self.fx.claim.lease.fence, coordinator_epoch=5)))):
                self.remote.read_claim.side_effect = None
                self.remote.read_claim.return_value = claim
                with self.assertRaisesRegex(Hold, 'claim_changed'):self.lookup()
            self.remote.read_claim.return_value = self.fx.claim
            self.remote.observe_native_assignment.return_value = {'state': 'issue_grant_missing'}
            with self.assertRaisesRegex(Hold, 'original_changed'):self.lookup()
            self.remote.acquire.assert_called_once()

    def test_changed_protected_retained_admission_does_not_fall_back_to_local_context(self):
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.fx.retained_admission.return_value = replace(self.fx.admission,
                assignment=replace(self.fx.assignment, expected_grant_sha256='9' * 64))
            with self.assertRaisesRegex(Hold, 'original_unverified'):self.lookup()

    def test_only_exact_typed_synchronous_runtime_can_be_enrolled_once(self):
        self.native.install_writable_author_runtime(self.runtime)
        for value in (SimpleNamespace(resolve_author_admission=Mock()),
                      replace(self.runtime, resolve_author_admission=AsyncMock()),
                      replace(self.runtime)):
            with self.assertRaisesRegex(Hold, 'runtime_binding'):
                self.native.install_writable_author_runtime(value)

    def test_existing_qualified_static_assignment_does_not_require_author_retained_map(self):
        self.native._ordinary_assignment = Mock(return_value=self.fx.assignment)
        token = self.native._running.set((self.fx.assignment, self.fx.claim))
        try:
            self.assertIs(self.lookup(), self.fx.assignment)
            self.assertIs(self.native.current(self.fx.issue.id), self.fx.claim)
        finally:self.native._running.reset(token)
        self.remote.observe_native_assignment.assert_not_called()
        self.remote.original_lease.assert_not_called()

    def test_public_reader_refuses_unverified_claim_before_enrolled_callback(self):
        reader = Mock()
        runtime = WritableAuthorRuntime(Mock(), AsyncMock(), reader, Mock())
        self.native._writable_author_runtime = None
        self.native.install_writable_author_runtime(runtime)
        self.remote.verify_claim.return_value = False
        self.assertIsNone(self.native.resolve_writable_author_admission(self.fx.claim))
        reader.assert_not_called()

    def test_genuinely_enrolled_reclaim_uses_previous_fence_and_current_owned_read(self):
        from uif.stokowski_writable_author_runtime import ReclaimedAuthorAdmissionSource
        predecessor = self.fx.admission
        source = ReclaimedAuthorAdmissionSource(
            lambda *args: self.fx.admission if self.fx.assignment.previous is not None else None,
            self.fx.retained_admission, Mock(return_value=predecessor))
        self.runtime = self.fx.restart(read_reclaimed_admission=source)
        self.native._writable_author_runtime = None
        self.native.install_writable_author_runtime(self.runtime)
        # Retain the real predecessor marker through the actual first binding;
        # the separately enrolled source later proves this exact predecessor.
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, predecessor):
            pass
        self.remote.acquire.reset_mock()
        previous = self.fx.claim.lease
        self.fx.claim = replace(self.fx.claim, attempt_id='reclaimed-author', lease=replace(previous,
            fence=replace(previous.fence, generation=2, lease_id='reclaimed-lease')))
        self.fx.assignment = replace(self.fx.assignment, previous=previous,
            previous_completion_sha256='7' * 64, expected_grant_sha256=None,
            reconstruction_sha256='8' * 64, attempts=('reclaimed-author',))
        self.fx.admission = replace(self.fx.admission, assignment=self.fx.assignment)
        self.fx.read_admission.return_value = self.fx.admission
        self.fx.retained_admission.return_value = self.fx.admission
        self.remote.acquire.return_value = self.fx.claim
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.assertIs(self.lookup(), self.fx.assignment)
            self.assertIs(self.native.current(self.fx.issue.id), self.fx.claim)
            self.assertEqual(self.native.current(self.fx.issue.id).lease.fence.generation, 2)
            bad = replace(self.fx.assignment, previous=replace(previous,
                fence=replace(previous.fence, generation=2)))
            token = self.native._running.set((bad, self.fx.claim))
            try:
                with self.assertRaisesRegex(Hold, 'original_changed'):self.lookup()
            finally:self.native._running.reset(token)
        self.remote.acquire.assert_called_once()
        self.remote.original_lease.assert_not_called()

    def test_initial_admission_without_protected_grant_pin_is_not_a_reclaim(self):
        self.fx.assignment = replace(self.fx.assignment, expected_grant_sha256=None)
        self.fx.admission = replace(self.fx.admission, assignment=self.fx.assignment)
        self.fx.read_admission.return_value = self.fx.admission
        self.fx.retained_admission.return_value = self.fx.admission
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            with self.assertRaises(Hold):self.lookup()

    def test_matching_enrolled_original_can_resolve_a_different_static_assignment(self):
        self.native._ordinary_assignment = Mock(return_value=replace(self.fx.assignment, attempts=('other-static',)))
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.assertIs(self.lookup(), self.fx.assignment)

    def test_full_delivery_hold_cannot_fall_back_to_the_old_author_original(self):
        with self.runtime.bind_author_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.native._ordinary_assignment = Mock(return_value=None)
            self.native._normal_deliveries[self.fx.issue.id] = object()
            self.assertIsNone(self.lookup())
            self.remote.observe_native_assignment.assert_not_called()

    def test_normal_foo_builder_registers_the_real_runtime_before_original_dispatch(self):
        from uif.stokowski_foo_author_runtime import build_enrolled_foo_author_ports
        from uif.stokowski_cloudflare.remote_authority import RemoteAuthority, UnixAuthorityTransport
        remote = object.__new__(RemoteAuthority)
        for key, value in vars(self.remote).items():setattr(remote, key, value)
        remote.transport = UnixAuthorityTransport('/run/uif-local-authority-candidate/native.sock',
                                                  peer_uid=0, directory_uid=0)
        native = NativeComposition(remote, '/unused')
        native.installation = self.native.installation
        with patch('uif.stokowski_writable_native_admission.bind_native_author_admission',
                   return_value=self.fx.read_admission):
            ports = build_enrolled_foo_author_ports(composition=native,
                installation_sha256='1' * 64, release_sha256='2' * 64,
                read_control_decision=self.fx.retained_admission, observe_workspace=self.fx.observe_workspace,
                resolve_terminal_route=Mock(return_value=self.fx.route), prepare_release=Mock(),
                read_retained_control_decision=self.fx.retained_admission)
        self.assertIsInstance(native._writable_author_runtime, WritableAuthorRuntime)
        with ports.bind_dispatch(self.fx.owner, self.fx.issue, self.fx.admission):
            self.assertIs(native.current(self.fx.issue.id), self.fx.claim)
        remote.acquire.assert_called_once()
        remote.original_lease.assert_not_called()

    def test_metadata_accessor_preserves_typed_owner_pair_and_checks_claim_before_reading(self):
        receipt = {'workspace': {'path': str(self.fx.workspace)}, 'workspace_receipt_sha256': 'a' * 64}
        observe = Mock(return_value=(self.fx.admission, receipt))
        self.native._writable_author_runtime = None
        self.native.install_writable_author_runtime(replace(self.runtime, observe_author_workspace=observe))
        result = self.native.observe_writable_author_workspace(self.fx.claim, self.fx.assignment)
        self.assertEqual(result, (self.fx.admission, receipt))
        observe.assert_called_once_with(self.fx.claim, self.fx.assignment)
        self.remote.verify_claim.return_value = False
        self.assertIsNone(self.native.observe_writable_author_workspace(self.fx.claim, self.fx.assignment))
        self.assertEqual(observe.call_count, 1)
        self.remote.acquire.assert_not_called()
        self.remote.original_lease.assert_not_called()

    def test_cold_review_metadata_reopens_root_original_without_author_attempt_relabel(self):
        receipt = {'workspace': {'path': str(self.fx.workspace)}, 'workspace_receipt_sha256': 'a' * 64}
        self.fx.observe_workspace.return_value = receipt
        review_claim = replace(self.fx.claim, attempt_id='actual-review-attempt')
        self.assertIsNone(self.native.resolve_writable_author_admission(review_claim))
        result = self.native.observe_writable_author_workspace(review_claim, self.fx.assignment)
        self.assertEqual(result, (self.fx.admission, receipt))
        self.assertEqual(review_claim.attempt_id, 'actual-review-attempt')
        self.fx.retained_admission.assert_called_with('UIF', self.fx.issue.id, self.fx.assignment.scope_sha256)
        self.remote.acquire.assert_not_called()
        self.remote.original_lease.assert_not_called()
