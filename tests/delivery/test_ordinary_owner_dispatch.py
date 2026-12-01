from dataclasses import replace
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_owner_dispatch as dispatch
from uif.stokowski_cloudflare import ordinary_provisioning_caller as caller
import test_ordinary_provisioning_caller as workspace_fixture


class WorkspaceDispatchTest(unittest.TestCase):
    def setUp(self):
        self.case = case = workspace_fixture.WorkspaceOwnerTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.first = case.inputs
        plan = self.first.plan
        scope = replace(plan.attempt.scope, key=replace(plan.attempt.scope.key,
                        issue_id='00000000-0000-4000-8000-000000000078'))
        second = replace(self.first, plan=replace(plan, project='Third',
                         issue_identifier='TEST-78', attempt=replace(plan.attempt, scope=scope)))
        self.second = replace(second, approved_workspace_sha256=digest(second.preimage()))
        third = case.target.parent.parent / 'third-root'
        third.mkdir(mode=0o700)
        self.selected = self.first
        self.action = dispatch.mount_workspace_owner(root=case.journal,
            workspace_roots={plan.project: case.target.parent, 'Third': third},
            resolve_reviewed=lambda: self.selected)

    def test_two_originals_one_mount_lost_reply_does_not_duplicate_or_block_peer(self):
        real = caller.place_prepared_workspace
        def lose(*args):
            real(*args)
            raise OSError('lost placement receipt')
        with patch.object(caller, 'place_prepared_workspace', side_effect=lose) as place:
            with self.assertRaises(OSError):
                self.action()
            self.assertEqual(place.call_count, 1)
        original_inode = self.case.target.stat().st_ino
        self.selected = self.second
        other = self.action()
        self.assertNotEqual(original_inode, other['workspace']['inode'])
        self.assertEqual(len(list(self.case.journal.iterdir())), 2)

        self.selected = self.first
        with patch.object(caller, 'prepare_detached_workspace') as prepare:
            replay = self.action()
        prepare.assert_not_called()
        self.assertEqual(replay['workspace']['inode'], original_inode)

    def test_changed_original_does_not_rekey_and_disabled_project_does_not_touch_store(self):
        self.action()
        changed = replace(self.first, bundle_sha256='f'*64)
        self.selected = replace(changed, approved_workspace_sha256=digest(changed.preimage()))
        with self.assertRaisesRegex(Hold, 'ordinary_owner_original_changed'):
            self.action()
        disabled = replace(self.second, plan=replace(self.second.plan, project='Disabled'))
        self.selected = replace(disabled, approved_workspace_sha256=digest(disabled.preimage()))
        with self.assertRaisesRegex(Hold, 'ordinary_dispatch_workspace'):
            self.action()
        self.assertEqual(len(list(self.case.journal.iterdir())), 1)


    def test_standing_workspace_intake_matches_hint_to_the_independent_resolution(self):
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate

        seen = []
        first, second = self.first.plan, self.second.plan
        def resolve(hint):
            seen.append(hint)
            return self.first if len(seen) == 1 else self.second
        receive = dispatch.mount_workspace_intake(root=self.case.journal,
            workspace_roots={first.project: self.case.target.parent,
                             second.project: self.case.target.parent.parent / 'third-root'},
            resolve_reviewed=resolve)
        hint = OrdinaryAdmissionCandidate(first.project, first.attempt.scope.key.issue_id,
                                          first.attempt.scope_sha256)
        original = receive(hint)
        with self.assertRaisesRegex(Hold, 'intake_scope_changed'):
            receive(hint)
        self.assertEqual(len(list(self.case.journal.iterdir())), 1)
        other = OrdinaryAdmissionCandidate(second.project, second.attempt.scope.key.issue_id,
                                           second.attempt.scope_sha256)
        self.assertNotEqual(original['workspace']['inode'], receive(other)['workspace']['inode'])
        with self.assertRaisesRegex(Hold, 'intake_hint'):
            receive(replace(hint, project='Paused'))
        self.assertEqual(seen, [hint, hint, other])


    def test_standing_workspace_observer_distinguishes_absence_from_partial_original(self):
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent

        first = self.first.plan
        hint = OrdinaryAdmissionCandidate(first.project, first.attempt.scope.key.issue_id,
                                          first.attempt.scope_sha256)
        options = dict(root=self.case.journal, workspace_roots={first.project: self.case.target.parent},
                       resolve_reviewed=lambda _: self.first)
        self.assertIsNone(dispatch.mount_workspace_observer(**options)(hint))
        observe = dispatch.mount_workspace_observer(**options, classify_absence=True)
        self.assertEqual(observe(hint), WorkspaceAbsent(hint, self.first.approved_workspace_sha256))
        with self.assertRaisesRegex(Hold, 'observation_plan_changed'):
            observe(hint, expected_workspace_sha256='1'*64)
        self.assertEqual(list(self.case.journal.iterdir()), [])
        self.case.target.symlink_to(self.case.target.with_name('missing'))
        with self.assertRaisesRegex(Hold, 'target_occupied'):
            observe(hint)
        self.case.target.unlink()
        original = self.case.journal / digest(dispatch._plan_key('workspace', first))
        original.mkdir(mode=0o700)
        self.assertIsNone(observe(hint))
        original.rmdir()
        self.assertEqual(self.action(), observe(hint))


class ProvisioningObservationTest(unittest.TestCase):
    def test_restart_reads_existing_grant_without_resolving_new_inputs_or_publishing(self):
        from dataclasses import asdict
        from uif.handoff_store import wire
        from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable
        import test_ordinary_provisioning as fixtures

        case = fixtures.OrdinaryProvisioningTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        grant = case.original
        transport = AccessTransport('https://example.com', '/unused')
        transport.request = case.request
        reviewed = caller.ReviewedOrdinaryProvisioning(case.plan, grant, wire(case.observed),
            digest({'plan':asdict(case.plan), 'grant':grant.body(), 'workspace':case.observed}))
        common = dict(root=case.journal, transport=transport, control_identity=case.control,
                      installation_sha256=case.realm)
        action = dispatch.mount_provisioning_owner(**common,
            workspace_roots={'UIF':str(case.workspace)}, workspace_uid=case.path.stat().st_uid,
            identity=case.native, resolve_reviewed=lambda: reviewed)
        observe = dispatch.mount_provisioning_observer(**common,
            resolve_retained=lambda: dispatch.RetainedOrdinaryProvisioning(grant.scope, grant.attempt_id))
        with self.assertRaisesRegex(Hold, 'provisioning_missing'):
            observe()

        def lose():
            raise AuthorityUnavailable('lost grant reply')
        case.submit = lose
        with patch.object(dispatch.OrdinaryProvisioner, '__call__',
                side_effect=lambda plan, original, _: dispatch.FixedOrdinaryGrantCaller(
                    transport, control_identity=case.control, installation_sha256=case.realm,
                    original_directory=case.journal / digest(dispatch.RetainedOrdinaryProvisioning(
                        grant.scope, grant.attempt_id).key()))(original)):
            with self.assertRaises(AuthorityUnavailable):
                action()
        with self.assertRaises(AuthorityUnavailable):
            observe()
        case.known = {'grant_sha256':digest(grant.body()['grant'])}
        self.assertEqual(observe(), case.known)
        self.assertEqual(case.calls.count('/v1/grant'), 1)
        self.assertFalse(case.filename.exists())

        from uif.effect_authority import ClaimFence
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        hint = OrdinaryAdmissionCandidate(case.plan.project, grant.scope.key.issue_id,
                                          case.plan.attempt.scope_sha256)
        fence = ClaimFence(grant.scope, grant.source, case.native.session_id, 2, 1, 'lease',
                           case.native.authority_id, case.native.deployment_sha256,
                           case.native.policy_sha256)
        current = dispatch.ClaimedOrdinaryGrant(hint.project, hint.scope_sha256, case.realm,
                                                fence, grant.attempt_id, grant)
        claim_observe = dispatch.mount_claimed_provisioning_observer(
            **common, resolve_claimed=lambda _: current)
        # Exact already-owned work after a lost grant reply: observer only.
        before = len(case.calls)
        self.assertEqual(claim_observe(hint), case.known)
        self.assertEqual(case.calls[before:], ['/v1/transition/original'])
        for invalid in (
            None, replace(current, fence=replace(fence, owner_session='foreign')),
            replace(current, grant=replace(grant, request_id='different')),
            replace(current, installation_sha256='1'*64),
        ):
            current_before = current
            current = invalid
            with self.assertRaises(Hold):
                claim_observe(hint)
            current = current_before
        self.assertEqual(case.calls[before:], ['/v1/transition/original'])
        self.assertFalse(case.filename.exists())



class CompletionDispatchTest(unittest.TestCase):
    def test_standing_completion_requires_matching_independent_review(self):
        from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
        import test_ordinary_completion_caller as completion_fixture

        case = completion_fixture.FixedOrdinaryCompletionTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        original = case.original
        scope = 'a'*64
        signal = OrdinaryCompletionSignal('UIF', original.fence, original.attempt_id,
            original.claim_request_id, original.grant_sha256, scope, original.run, original.request()[1])
        action = dispatch.mount_completion_intake(root=case.directory, transport=case.transport,
            control_identity=case.identity, installation_sha256=case.installation, projects=['UIF'],
            resolve_reviewed=lambda _: ('UIF', scope, original))
        with patch.object(dispatch, 'mount_completion_owner') as mount:
            with self.assertRaisesRegex(Hold, 'completion_original_changed'):
                action(replace(signal, completion_sha256='b'*64))
            with self.assertRaisesRegex(Hold, 'completion_original_changed'):
                action(replace(signal, scope_sha256='c'*64))
            with self.assertRaisesRegex(Hold, 'completion_signal'):
                action(replace(signal, project='Paused'))
            mount.assert_not_called()
            action(signal)
            self.assertIs(mount.call_args.kwargs['resolve_reviewed'](), original)
            mount.return_value.assert_called_once_with()

    def test_restart_without_review_observes_a_while_b_remains_independent(self):
        from uif.handoff_store import wire, decode
        from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable
        import test_ordinary_completion_caller as completion_fixture

        case = completion_fixture.FixedOrdinaryCompletionTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        first = case.original
        scope = replace(first.fence.scope, key=replace(first.fence.scope.key,
                        issue_id='00000000-0000-4000-8000-000000000079'))
        fence = replace(first.fence, scope=scope)
        from dataclasses import asdict
        intent = {**decode(first.intent_raw), 'fence': asdict(fence)}
        result = {**decode(first.result_raw), 'intent_sha256': digest(intent)}
        second = replace(first, fence=fence, request_id='settle-2', claim_request_id='claim-2',
            intent_raw=wire(intent), result_raw=wire(result),
            accepted_intent_sha256=digest(intent), accepted_result_sha256=digest(result))
        receipts, calls = {}, []
        by_request = {record.request_id: {'completion': {'fence': asdict(record.fence),
            'accepted': True, 'receipt_sha256': record.request()[1]}} for record in (first, second)}
        lost = [True, True]
        def request(path, body=None, **_):
            calls.append((path, body and body.get('request_id')))
            if path == '/v1/status':
                return case.status
            if path == completion_fixture.OBSERVE:
                if body['request_id'] == first.request_id and lost[0] is False and lost[1]:
                    lost[1] = False
                    return None
                return receipts.get(body['request_id'])
            self.assertEqual(path, completion_fixture.ROUTE)
            request_id = body['request_id']
            receipts[request_id] = by_request[request_id]
            if request_id == first.request_id:
                lost[0] = False
                raise AuthorityUnavailable('lost completion reply')
            return receipts[request_id]

        case.transport.request = request
        kwargs = dict(root=case.directory, transport=case.transport,
                      control_identity=case.identity, installation_sha256=case.installation)
        selected = [first]
        action = dispatch.mount_completion_owner(**kwargs, resolve_reviewed=lambda: selected[0])
        with self.assertRaisesRegex(AuthorityUnavailable, 'original_outcome_unknown'):
            action()

        # Restart the observer with only the protected original identity.
        selected[0] = second
        event = [dispatch.RetainedOrdinaryCompletion(first.fence.scope,
                      first.claim_request_id, first.attempt_id)]
        observe = dispatch.mount_completion_observer(**kwargs, resolve_retained=lambda: event[0])
        self.assertEqual(observe(), by_request[first.request_id])
        self.assertEqual(action(), by_request[second.request_id])
        self.assertCountEqual([name for route, name in calls if route == completion_fixture.ROUTE],
                              [first.request_id, second.request_id])

        original_calls = list(calls)
        original_dirs = set(case.directory.iterdir())
        event[0] = replace(event[0], claim_request_id='missing')
        with self.assertRaisesRegex(Hold, 'retained_completion_missing'):
            observe()
        self.assertEqual(calls, original_calls)
        self.assertEqual(set(case.directory.iterdir()), original_dirs)
