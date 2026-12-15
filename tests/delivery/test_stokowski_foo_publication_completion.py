from dataclasses import asdict
import unittest
from unittest.mock import AsyncMock

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_foo_publication_completion import observe_publication_completion


class PublicationCompletion(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f = Fixture()
        f.setup(self)
        self.proof = f.proof
        b = self.proof.candidate.binding
        self.operation = '2' * 32
        self.canonical = {'binding': asdict(b), 'pr': {'state': 'MERGED', 'number': 12,
            'url': f'https://github.com/{b.repo}/pull/12', 'mergedAt': '2026-12-12T00:00:00Z',
            'headRefOid': b.candidate, 'baseRefName': b.base, 'headRefName': b.branch,
            'headRepository': {'nameWithOwner': b.repo}, 'mergeCommit': {'oid': 'a' * 40}}}
        self.deployment = {'installation_sha256': self.proof.installation_sha256,
            'release_sha256': '4' * 64, 'source_commit': 'a' * 40, 'verification_sha256': '5' * 64}
        self.probe = {'schema': 'uif.native-issue-readback/1', 'issue_id': b.issue_id,
            'candidate': b.candidate, 'source_commit': 'a' * 40, 'outcome': 'passed',
            'model_calls': 0, 'live_effects': False, 'receipt_sha256': '6' * 64,
            'deployment_sha256': digest(self.deployment)}
        self.read = AsyncMock(return_value=(self.operation, self.canonical))
        self.deploy = AsyncMock(return_value=self.deployment)
        self.probe_read = AsyncMock(return_value=self.probe)

    async def observe(self):
        return await observe_publication_completion(self.proof, read_publication=self.read,
            read_deployment=self.deploy, read_probe=self.probe_read)

    async def test_exact_release_evidence_does_not_assert_linear_done(self):
        proof = await self.observe()
        self.assertEqual(proof['publication_operation'], self.operation)
        self.assertNotIn('terminal_receipt', proof)
        self.assertEqual(proof['publish_attempt'], self.proof.claim.attempt_id)
        self.assertEqual(self.deploy.await_count, 2)

    async def test_another_release_or_changed_probe_refuses(self):
        self.deploy.return_value = {**self.deployment, 'source_commit': 'b' * 40}
        with self.assertRaisesRegex(Hold, 'deployment'):
            await self.observe()
        self.deploy.return_value = self.deployment
        self.probe_read.side_effect = [self.probe, {**self.probe, 'receipt_sha256': '7' * 64}]
        with self.assertRaisesRegex(Hold, 'changed'):
            await self.observe()

    async def test_different_or_unmerged_candidate_cannot_complete(self):
        self.read.return_value = (self.operation, {**self.canonical,
            'pr': {**self.canonical['pr'], 'state': 'OPEN'}})
        with self.assertRaisesRegex(Hold, 'canonical'):
            await self.observe()


    async def test_control_attests_exact_publication_receipt_without_a_tracker_write(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import Mock
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_control_normal_terminal import bind_normal_publication_completion

        capture = await self.observe()
        root = Path(self.enterContext(TemporaryDirectory()))
        root.chmod(0o700)
        posts = {}

        def request(path, body, **kwargs):
            if path == '/v1/attest':
                self.assertNotIn(body['request_id'], posts)
                posts[body['request_id']] = {'fact_sha256': digest(body['fact'])}
                return posts[body['request_id']]
            self.assertEqual(path, '/v1/transition/original')
            return posts[body['request_id']]

        read = Mock(return_value=capture)
        proof = self.proof
        attest = bind_normal_publication_completion(read_continuation=lambda _: proof, read_publication=read,
            transport=SimpleNamespace(request=request), journal_root=root, control_identity=proof.control_identity,
            installation_sha256=proof.installation_sha256, control_uid=os.geteuid())
        hint = OrdinaryAdmissionCandidate('UIF', capture['issue_id'], capture['scope_sha256'])
        expected = digest(capture)
        self.assertEqual(attest(hint, expected)['completion']['receipt_sha256'], expected)
        self.assertEqual(attest(hint, expected)['completion']['accepted'], True)
        read.assert_called_once()
        self.assertEqual(len(posts), 1)
        self.assertFalse((root / 'normal-terminals').exists())

    async def test_refill_reads_exact_publication_release_not_a_linear_receipt(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from uif.effect_authority import ReleaseReceipt, ReleaseRequest, transition_request_sha256
        from uif.stokowski_foo_refill import bind_publication_release_observer

        capture = await self.observe()
        retained = AsyncMock(return_value=(capture, self.proof))
        witness = Mock(return_value=None)
        remote = SimpleNamespace(historical_release_request=lambda c: ReleaseRequest(
            self.proof.control_identity, c, '8' * 64), observe_release_in_realm=witness)
        resolve = bind_publication_release_observer(remote=remote, repository='maldous/uif',
                                                    read_retained=retained)
        sha = digest(capture)
        self.assertIsNone(await resolve(sha))
        request, install = witness.call_args.args
        self.assertEqual(install, self.proof.installation_sha256)
        witness.return_value = ReleaseReceipt(request.kind, request.request_id,
                                               transition_request_sha256(request), request.completion)
        outcome = await resolve(sha)
        self.assertEqual(outcome.completion_sha256, sha)
        self.assertEqual(outcome.verified_merge, self.deployment['source_commit'])
        self.assertFalse(hasattr(outcome, 'terminal'))
        with self.assertRaisesRegex(Hold, 'original'):
            await resolve('9' * 64)


    async def test_attested_scope_stays_complete_across_restart_while_linear_is_open(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from uif.stokowski_foo_publication_completion import FooPublicationCompletionJournal

        root = Path(self.enterContext(TemporaryDirectory()))
        root.chmod(0o700)
        journal = FooPublicationCompletionJournal(root)
        capture = await self.observe()
        key = (capture['project'], capture['issue_id'], capture['scope_sha256'])
        self.assertFalse(journal.completed(*key))
        attestation = {'completion': {'fence': asdict(self.proof.claim.lease.fence),
                                       'accepted': True, 'receipt_sha256': digest(capture)}}
        pin = journal.record(capture, self.proof, attestation)
        recovered = FooPublicationCompletionJournal(root)
        self.assertEqual(recovered.read_original(pin)[0], capture)
        self.assertTrue(recovered.completed(*key))
        self.assertFalse(recovered.completed(key[0], key[1], 'b' * 64))
        self.assertEqual(journal.record(capture, self.proof, attestation), pin)

    async def test_native_retirement_recovers_exact_release_and_never_uses_linear(self):
        import asyncio
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from uif.effect_authority import ReleaseRequest, ReleaseReceipt, transition_request_sha256
        from uif.stokowski_foo_publication_completion import FooPublicationCompletionJournal
        from uif.stokowski_foo_publication_settlement import install_foo_publication_settlement

        capture = await self.observe()
        root = Path(self.enterContext(TemporaryDirectory()))
        root.chmod(0o700)
        journal = FooPublicationCompletionJournal(root)
        proof = self.proof
        issue = SimpleNamespace(id=capture['issue_id'], identifier=proof.candidate.binding.issue, state='In Progress')
        row = {'kind':'worker', 'phase':'transition', 'event':'complete', 'state':'publish',
               'target':'terminal', 'issue_id':issue.id, 'identifier':issue.identifier, 'run':capture['run'],
               'scope_sha256':capture['scope_sha256']}
        attempt = SimpleNamespace(settlement_record=row)
        owner = SimpleNamespace(project_name='UIF', pool=None, running={issue.id: attempt},
            _tasks={issue.id: asyncio.current_task()}, claimed={issue.id}, _pending_gates={},
            _issue_state_runs={issue.id:capture['run']}, _issue_current_state={issue.id:'publish'},
            _states_for=lambda _: {'publish':SimpleNamespace(publication={'role':'publish'},
                transitions={'complete':'terminal'}), 'terminal':SimpleNamespace(type='terminal')},
            _save_settlement=Mock(), _consume_retry=Mock(), _finish_worker_bookkeeping=Mock())
        previous = AsyncMock()
        orchestrator = SimpleNamespace(_resume_settlement=previous)
        retained = {}
        make_request = lambda completion: ReleaseRequest(proof.control_identity, completion, '9'*64)

        def release(completion):
            request = make_request(completion)
            retained['value'] = ReleaseReceipt(request.kind, request.request_id,
                transition_request_sha256(request), completion)
            raise OSError("reply lost")

        remote = SimpleNamespace(historical_release_request=make_request,
            observe_release_in_realm=lambda *_: retained.get('value'), release=Mock(side_effect=release))
        attest = AsyncMock(return_value={'completion':{'fence':asdict(proof.claim.lease.fence),
            'accepted':True, 'receipt_sha256':digest(capture)}})
        from contextlib import contextmanager
        from uif.handoff_store import Hold

        notify = AsyncMock(side_effect=(OSError("notice interrupted"), None))
        reserve = AsyncMock()
        failed_to_lock = [True]

        @contextmanager
        def fence():
            if failed_to_lock[0]:
                raise Hold("foo_release_transition_busy")
            yield lambda: None

        install_foo_publication_settlement(orchestrator,
            SimpleNamespace(scope=lambda _: capture['scope_sha256']),
            composition=SimpleNamespace(remote=remote), journal=journal,
            observe_completion=AsyncMock(return_value=capture), attest_completion=attest,
            notify_release=notify, release_transition=fence, reserve_release=reserve)
        with patch('uif.stokowski_foo_publication_settlement.current_verified_delivery',
                   side_effect=[(proof, proof.claim)]) as live:
            self.assertFalse(await orchestrator._resume_settlement(owner, issue, attempt))
            self.assertIn(issue.id, owner.claimed)
            remote.release.assert_not_called()
            reserve.assert_not_awaited()
            failed_to_lock[0] = False
            self.assertFalse(await orchestrator._resume_settlement(owner, issue, attempt))
            self.assertFalse(await orchestrator._resume_settlement(owner, issue, attempt))
            self.assertTrue(await orchestrator._resume_settlement(owner, issue, attempt))
        self.assertEqual(live.call_count, 1)
        self.assertEqual(reserve.await_count, 3)
        self.assertTrue(all(args == reserve.await_args_list[0] for args in reserve.await_args_list))
        remote.release.assert_called_once()
        attest.assert_awaited_once()
        self.assertEqual(notify.await_count, 2)
        self.assertEqual(notify.await_args_list[0], notify.await_args_list[1])
        previous.assert_not_called()
        self.assertEqual(row['phase'], 'complete')
        self.assertNotIn('terminal_retired', row)
        self.assertEqual(issue.state, 'In Progress')
        self.assertNotIn(issue.id, owner.claimed)

    async def test_cancelled_release_retains_fence_until_same_original_finishes(self):
        import asyncio
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import Event
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock, patch
        from uif.effect_authority import ReleaseRequest, ReleaseReceipt, transition_request_sha256
        from uif.handoff_store import Hold, digest
        from uif.stokowski_foo_publication_completion import FooPublicationCompletionJournal
        from uif.stokowski_foo_publication_settlement import install_foo_publication_settlement
        from uif.stokowski_foo_release_events import release_transition_lock

        capture = await self.observe()
        root = Path(self.enterContext(TemporaryDirectory()))
        root.chmod(0o700)
        journal = FooPublicationCompletionJournal(root / "journal")
        (root / "journal").mkdir(mode=0o700)
        proof = self.proof
        issue = SimpleNamespace(id=capture['issue_id'], identifier=proof.candidate.binding.issue,
                                state='In Progress')
        row = {'kind':'worker', 'phase':'transition', 'event':'complete', 'state':'publish',
               'target':'terminal', 'issue_id':issue.id, 'identifier':issue.identifier,
               'run':capture['run'], 'scope_sha256':capture['scope_sha256']}
        attempt = SimpleNamespace(settlement_record=row)
        owner = SimpleNamespace(project_name='UIF', pool=None, running={issue.id: attempt},
            _tasks={issue.id: None}, claimed={issue.id}, _pending_gates={},
            _issue_state_runs={issue.id:capture['run']}, _issue_current_state={issue.id:'publish'},
            _states_for=lambda _: {'publish':SimpleNamespace(publication={'role':'publish'},
                transitions={'complete':'terminal'}), 'terminal':SimpleNamespace(type='terminal')},
            _save_settlement=Mock(), _consume_retry=Mock(), _finish_worker_bookkeeping=Mock())
        retained, entered, finish = {}, Event(), Event()
        make_request = lambda completion: ReleaseRequest(proof.control_identity, completion, '8'*64)

        def release(completion):
            entered.set()
            if not finish.wait(3):
                raise TimeoutError("fixture release did not finish")
            request = make_request(completion)
            retained['value'] = ReleaseReceipt(request.kind, request.request_id,
                transition_request_sha256(request), completion)

        remote = SimpleNamespace(historical_release_request=make_request,
            observe_release_in_realm=lambda *_: retained.get('value'), release=Mock(side_effect=release))
        notify, reserve = AsyncMock(), AsyncMock()
        orchestrator = SimpleNamespace(_resume_settlement=AsyncMock())
        install_foo_publication_settlement(orchestrator,
            SimpleNamespace(scope=lambda _: capture['scope_sha256']), composition=SimpleNamespace(remote=remote),
            journal=journal, observe_completion=AsyncMock(return_value=capture),
            attest_completion=AsyncMock(return_value={'completion':{'fence':asdict(proof.claim.lease.fence),
                'accepted':True, 'receipt_sha256':digest(capture)}}), notify_release=notify,
            release_transition=lambda: release_transition_lock(root, os.geteuid(), exclusive=False),
            reserve_release=reserve)

        with patch('uif.stokowski_foo_publication_settlement.current_verified_delivery',
                   side_effect=[(proof, proof.claim)]):
            task = asyncio.create_task(orchestrator._resume_settlement(owner, issue, attempt))
            owner._tasks[issue.id] = task
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
                with self.assertRaisesRegex(Hold, 'foo_release_transition_busy'):
                    with release_transition_lock(root, os.geteuid(), exclusive=True):
                        self.fail('maintenance entered during unfinished Authority release')
            finally:
                finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            owner._tasks[issue.id] = asyncio.current_task()
            self.assertTrue(await orchestrator._resume_settlement(owner, issue, attempt))
        remote.release.assert_called_once()
        self.assertEqual(reserve.await_count, 2)
        self.assertEqual(reserve.await_args_list[0], reserve.await_args_list[1])
        notify.assert_awaited_once()
        self.assertNotIn(issue.id, owner.claimed)

    async def test_native_evidence_route_has_a_distinct_publication_wire_schema(self):
        import os
        import socket
        from unittest.mock import Mock, patch
        from uif.handoff_store import decode
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_foo_normal_terminal_transport import (
            PUBLICATION_READ_SCHEMA, _read_request, bind_foo_native_retired_terminal_ingress,
        )
        capture = await self.observe()
        hint = OrdinaryAdmissionCandidate('UIF', capture['issue_id'], capture['scope_sha256'])
        release = 'b' * 64
        uid = os.geteuid() or 1000
        observe = Mock(return_value=capture)
        previous = Mock(return_value=False)
        handler = bind_foo_native_retired_terminal_ingress(native_uid=uid, control_uid=uid + 1,
            release_sha256=release, observe=observe, prior=previous, publication_only=True)
        legacy = _read_request(release, hint, capture['continuation_sha256'])
        self.assertFalse(handler(None, legacy, decode(legacy, limit=65536)))
        observe.assert_not_called()
        raw = _read_request(release, hint, capture['continuation_sha256'], publication_only=True)
        parent, child = socket.socketpair()
        with parent, child, patch('uif.stokowski_foo_normal_terminal_transport.os.geteuid', return_value=uid), \
                patch('uif.stokowski_foo_normal_terminal_transport._peer_equals') as peer:
            self.assertTrue(handler(parent, raw, decode(raw, limit=65536)))
            reply = decode(child.recv(65536), limit=65536)
            peer.assert_called_once_with(parent, uid + 1)
        self.assertEqual(reply['schema'], PUBLICATION_READ_SCHEMA)
        self.assertEqual(reply['publication'], capture)
        self.assertNotIn('terminal', reply)
        previous.assert_called_once()

    async def test_enrolled_native_reader_verifies_existing_git_intent_and_never_writes_tracker(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        from uif.stokowski_foo_publication_owner_site import bind_foo_publication_owner_site

        proof = self.proof
        b = proof.candidate.binding
        hint = OrdinaryAdmissionCandidate('UIF', b.issue_id, b.scope_sha256)
        issue = SimpleNamespace(id=b.issue_id, identifier=b.issue, state='In Progress')
        client = SimpleNamespace(fetch_issue=AsyncMock(return_value=issue))
        owner = SimpleNamespace(project_name='UIF', cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug='uif')),
            _ensure_linear_client=lambda: client, _states_for=lambda _: {
                'publish': SimpleNamespace(publication={'role': 'publish'})},
            _delivery_authority=lambda x: x, _publication_comments=AsyncMock(return_value=[{'body': 'original'}]))
        record = {'binding': asdict(b), 'publication_intent': {'binding': asdict(b), 'operation': self.operation}}
        pub = SimpleNamespace(scope=lambda _: b.scope_sha256, accepted=Mock(return_value=record),
            tracked_acceptance=Mock(return_value=True), tracked_intent=Mock(return_value=record['publication_intent']),
            canonical=Mock(return_value=self.canonical))
        capture, observe = bind_foo_publication_owner_site(composition=object(), publication=pub,
            owner_for=lambda _: (owner, loop),
            read_deployment=self.deploy, read_probe=self.probe_read)
        loop = asyncio.get_running_loop()
        with patch('uif.stokowski_foo_publication_owner_site.current_verified_delivery',
                   return_value=(proof, proof.claim)):
            result = await asyncio.to_thread(observe, hint)
            self.assertEqual(result, await capture(hint, proof))
            pub.tracked_intent.return_value = {'operation': 'c' * 32}
            with self.assertRaisesRegex(Hold, 'review_or_intent'):
                await capture(hint, proof)
        self.assertEqual(issue.state, 'In Progress')
        self.assertEqual(result['publication_operation'], self.operation)

    async def test_deployment_reader_requires_current_owner_and_exact_protected_probe(self):
        from pathlib import Path
        from unittest.mock import patch
        from uif.stokowski_foo_publication_owner_site import bind_foo_publication_deployment_readers

        root = Path('/enrolled/evidence')
        b = self.proof.candidate.binding
        formation = {'issue_id': b.issue_id, 'scope_sha256': b.scope_sha256, 'repository': b.repo,
                     'run': b.run, 'candidate': b.candidate}
        pin = digest(self.probe)
        records = {root / ('deployment-' + digest(formation) + '.json'): {
            'schema': 'uif.foo-publication-deployment-record/1', 'formation': formation,
            'deployment': self.deployment, 'probe_sha256': pin},
            root / ('probe-' + pin + '.json'): self.probe}
        verify = AsyncMock(return_value=True)
        with patch('uif.stokowski_cloudflare.remote_authority.protected_record', side_effect=records.__getitem__):
            read, probe = bind_foo_publication_deployment_readers(evidence_root=root,
                                                               verify_live_deployment=verify)
            self.assertEqual(await read(self.proof), self.deployment)
            self.assertEqual(await probe(self.proof, self.deployment), self.probe)
            verify.return_value = False
            with self.assertRaisesRegex(Hold, 'live_deployment'):
                await read(self.proof)
            records[root / ('probe-' + pin + '.json')] = {**self.probe, 'model_calls': 1}
            with self.assertRaisesRegex(Hold, 'probe_record_changed'):
                await probe(self.proof, self.deployment)

    async def test_runtime_mount_uses_one_selected_native_and_control_binding(self):
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock
        from test_stokowski_foo_normal_owner_configuration import FooNormalOwnerConfigurationTest
        from uif.stokowski_foo_publication_owner_site import bind_foo_publication_runtime

        fixture = FooNormalOwnerConfigurationTest()
        fixture.setUp()
        config = fixture.config
        composition = SimpleNamespace(remote=object(), install_normal_release_events=Mock())
        ports = {name: AsyncMock() for name in ('verify_live_deployment', 'observe_refresh',
                'refresh_source', 'select_standing_source')}
        settlement, refill, select = bind_foo_publication_runtime(config=config, composition=composition,
            publication=SimpleNamespace(read=Mock()), journal_root=Path('/enrolled/journal'),
            event_root=Path('/enrolled/events'), evidence_root=Path('/protected/evidence'),
            can_refill=Mock(), request_refill=Mock(return_value=True), **ports)
        self.assertIs(settlement.composition, composition)
        self.assertTrue(refill.publication_completion)
        self.assertFalse(composition.install_normal_release_events.called)
        candidate = Mock(return_value={'inputs': 'verified'})
        site = select(candidate)
        assembly = SimpleNamespace(role='native', installation_sha256=config.installation_sha256,
            release_sha256=config.release_sha256, endpoints=(('workspace-read', config.native_workspace_endpoint),))
        self.assertEqual(site(assembly=assembly, stop=None, composition=composition), {'inputs': 'verified'})
        self.assertTrue(callable(candidate.call_args.kwargs['observe_publication_completion']))
        with self.assertRaisesRegex(Hold, 'native_assembly'):
            site(assembly=assembly, stop=None, composition=object())
