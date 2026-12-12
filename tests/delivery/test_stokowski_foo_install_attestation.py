"""Synthetic attestation peers and authority; no live socket or host operations."""
from dataclasses import asdict, replace
from datetime import datetime, timezone
import os
import socket
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_publication_completion as fixtures
from uif import stokowski_foo_install_attestation as m
from uif.handoff_store import Hold, decode, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class Attestation(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        self.proof, self.operation = fixture.proof, fixture.operation
        self.config = NS(installation_sha256=self.proof.installation_sha256,
                         native_workspace_endpoint=NS(uid=1234))
        self.identity = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.enterContext(patch.object(m, 'bind_control_systemd_identity',
                                      return_value=lambda: self.identity))
        self.enterContext(patch.object(m.os, 'getresuid', return_value=(1234,)*3))
        self.peer = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        self.peer.__enter__ = Mock(return_value=self.peer)
        self.peer.__exit__ = Mock(return_value=False)
        self.auth = self.enterContext(patch.object(m, '_peer', return_value=self.identity))
        self.remote = NS(read_claim=Mock(return_value=self.proof.claim),
                         verify_claim=Mock(return_value=True), identity=object(),
                         clock=lambda: datetime.fromtimestamp(self.proof.claim.lease.expires_at-1,
                                                              timezone.utc))
        self.composition = NS(remote=self.remote,
                              ordinary_native_broker=Mock(side_effect=AssertionError('no rehydration')))
        self.receive = m.bind_install_attestation_ingress(config=self.config,
            composition=self.composition, publication=object(), native_unit='native',
            installer_unit='installer', probe_unit='probe')

    def query(self, action='claim'):
        return m._query(self.config, self.proof, self.operation, 'installer', action)

    def send(self, row=None):
        row = self.query() if row is None else row
        return self.receive(self.peer, wire(row), row)

    def test_claim_before_rehydration_and_challenge_binding(self):
        row = self.query()
        self.assertTrue(self.send(row))
        reply = decode(self.peer.sendall.call_args.args[0])
        self.assertEqual(reply['value'], asdict(self.proof.claim))
        self.assertEqual(reply['request_sha256'], m.digest(row))
        self.assertEqual(self.remote.read_claim.call_count, 2)
        self.assertEqual(self.remote.verify_claim.call_count, 2)
        self.composition.ordinary_native_broker.assert_not_called()
        self.assertNotEqual(row['challenge'], self.query()['challenge'])
        self.assertNotIn('continuation', row)

    def test_unrelated_route_is_untouched(self):
        self.assertFalse(self.receive(self.peer, b'{}', {'schema': 'elsewhere'}))
        self.auth.assert_not_called()
        self.remote.read_claim.assert_not_called()

    def test_missing_stale_wrong_attempt_or_unverified_claim_refused(self):
        for claim in (None, replace(self.proof.claim, attempt_id='wrong'),
                      replace(self.proof.claim, lease=replace(self.proof.claim.lease,
                          fence=replace(self.proof.claim.lease.fence, generation=99)))):
            self.remote.read_claim.return_value = claim
            with self.assertRaisesRegex(Hold, 'claim'):
                self.send()
        self.remote.read_claim.return_value = self.proof.claim
        self.remote.verify_claim.return_value = False
        with self.assertRaisesRegex(Hold, 'claim'):
            self.send()
        self.peer.sendall.assert_not_called()

    def test_expired_and_changed_claim_do_not_reply(self):
        self.remote.clock = lambda: datetime.fromtimestamp(self.proof.claim.lease.expires_at,
                                                           timezone.utc)
        with self.assertRaisesRegex(Hold, 'claim'):
            self.send()
        self.remote.clock = lambda: datetime.fromtimestamp(0, timezone.utc)
        self.remote.read_claim.side_effect = [self.proof.claim, None]
        with self.assertRaisesRegex(Hold, 'claim'):
            self.send()
        self.peer.sendall.assert_not_called()

    def test_changed_peer_and_injected_proof_refused(self):
        self.auth.side_effect = [self.identity, ControlProcessIdentity(os.getpid()+1, 'b'*32)]
        with self.assertRaisesRegex(Hold, 'changed'):
            self.send()
        self.peer.sendall.assert_not_called()
        row = self.query()
        row['proof'] = {'approve': True}
        with self.assertRaisesRegex(Hold, 'request'):
            self.send(row)

    def test_readiness_precedes_seal_and_requires_returned_worker(self):
        b = self.proof.candidate.binding
        record = dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256, run=b.run,
                      kind='worker', event='complete', phase='transition')
        attempt = NS(status='settling', state_name='publish', settlement_record=record)
        task = Mock()
        task.done.return_value = True
        task.cancelled.return_value = False
        task.exception.return_value = None
        owner = NS(project_name='UIF', running={b.issue_id: attempt}, claimed={b.issue_id},
                   _pending_gates={}, _tasks={b.issue_id: task},
                   _issue_current_state={b.issue_id: 'publish'}, _issue_state_runs={b.issue_id: b.run},
                   _slot_held={b.issue_id}, pool=Mock())
        self.assertTrue(m._ready(owner, self.proof))
        task.done.return_value = False
        self.assertFalse(m._ready(owner, self.proof))
        task.done.return_value = True
        task.cancelled.return_value = True
        self.assertFalse(m._ready(owner, self.proof))
        owner._tasks.clear()
        owner._slot_held.clear()
        owner.pool.is_paused.return_value = True
        owner.pool.snapshot.return_value = {'global_running': 0}
        self.assertTrue(m._ready(owner, self.proof))
        owner.pool.is_paused.return_value = False
        self.assertFalse(m._ready(owner, self.proof))
        owner.pool.is_paused.return_value = True
        record['attempted'] = True
        self.assertFalse(m._ready(owner, self.proof))

    def test_non_native_process_and_role_confusion_refused(self):
        with patch.object(m.os, 'getresuid', return_value=(0,)*3):
            with self.assertRaisesRegex(Hold, 'native'):
                self.send()
        with self.assertRaisesRegex(Hold, 'roles'):
            m.bind_install_attestation_ingress(config=self.config, composition=self.composition,
                publication=None, native_unit='same', installer_unit='same', probe_unit='probe')
        row = self.query()
        row['role'] = 'control'
        with self.assertRaisesRegex(Hold, 'request'):
            self.send(row)

    def test_client_all_ports_and_replayed_challenge_refused(self):
        import asyncio
        from pathlib import Path
        fixture = fixtures.PublicationCompletion()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        config = NS(installation_sha256=self.proof.installation_sha256,
                    native_workspace_endpoint=m.OwnerEndpoint(Path('/synthetic/native.sock'), 1234))
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        replies = {'claim': asdict(self.proof.claim),
                   'current': m.continuation_document(self.proof),
                   'canonical': fixture.canonical, 'ready': True}
        def respond(*args, **kwargs):
            query = decode(connection.sendall.call_args.args[0])
            return wire({'schema': m.SCHEMA, 'request_sha256': m.digest(query),
                         'value': replies[query['action']]})
        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        with patch.object(m.os, 'getresuid', return_value=(0,)*3), \
             patch.object(m.socket, 'socket', return_value=connection), \
             patch.object(m, '_read_deadline', side_effect=respond) as read:
            client = m.bind_foo_install_attestation(config=config, proof=self.proof,
                operation=self.operation, native_unit='native', caller_unit='installer', role='installer')
            locator = m._locator(self.proof, self.operation)
            self.assertEqual(client.claim(self.proof), self.proof.claim)
            self.assertEqual(client.current(locator), self.proof)
            self.assertEqual(client.canonical(self.proof, self.operation), fixture.canonical)
            from uif.stokowski_foo_normal_install_handoff import Locator
            exact = Locator(self.operation, locator.continuation_sha256, client.canonical_sha256)
            del replies['current']
            self.assertEqual(client.current(exact), self.proof)
            with self.assertRaisesRegex(Hold, 'locator'):
                client.current(Locator(self.operation, locator.continuation_sha256, 'a'*64))
            self.assertTrue(loop.run_until_complete(client.ready(locator, self.proof)))
            with self.assertRaisesRegex(Hold, 'original'):
                client.canonical(self.proof, 'f'*32)
            with self.assertRaisesRegex(Hold, 'locator'):
                client.current(m.ProbeOriginalLocator('f'*32, locator.continuation_sha256))
            read.side_effect = None
            read.return_value = wire({'schema': m.SCHEMA, 'request_sha256': 'a'*64,
                                      'value': asdict(self.proof.claim)})
            with self.assertRaisesRegex(Hold, 'reply'):
                client.claim(self.proof)
