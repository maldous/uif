from dataclasses import asdict
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_control_stopped_author as stopped
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_authority_readback import (
    bind_foo_held_authority_readback, bind_foo_successor_claims,
)


class HeldAuthorityTests(TestCase):
    def setUp(self):
        fixture = stopped.StoppedAuthorTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        file = self.path = Path(self.temp.name) / 'existing.sqlite'
        lease = self.lease = asdict(fixture.held.claim.lease)
        key = fixture.held.claim.lease.fence.scope.key
        self.issue = key.workspace_id + ':' + key.issue_id
        grant = fixture.first.body()['grant']
        original = self.original = dict(lease=lease, grant=grant, request_id=fixture.request.request_id)
        self.epoch = fixture.held.claim.lease.fence.coordinator_epoch
        self.manifest = dict(schema='uif.foo-held-authority-readback/1', authority_unit='authority.service',
                             database=str(file), installation_sha256=fixture.p.installation, epoch=self.epoch)
        with sqlite3.connect(file) as db:
            db.executescript("""
                CREATE TABLE installation(singleton, realm);
                CREATE TABLE control(singleton, epoch, stopped);
                CREATE TABLE claims(issue, attempt, lease, state);
                CREATE TABLE claim_generations(issue, generation, record);
                CREATE TABLE effects(id, issue, op, attempt, account, amount, state, receipt, settled_at);
                CREATE TABLE grants(issue, body);
                CREATE TABLE facts(id, body);
                CREATE TABLE authorizations(kind, id, realm);
                CREATE TABLE destination_results(id, result);
                CREATE TABLE morgan_dispatch(peer, id, body);
                CREATE TABLE source_attempts(attempt, fence, approval, revision, byte_count, history_bytes, sealed);
                CREATE TABLE source_recovery(attempt, session, anchor);
                CREATE TABLE source_changes(attempt, revision, path, post_sha, body);
                CREATE TABLE source_paths(attempt, path, writable, mode, base_sha, git_blob, body);
                CREATE TABLE attempts(id, issue);
                CREATE TABLE receipts(peer, id, fingerprint, result);
                CREATE TABLE normal_deliveries(issue, control_session, request_id, body);
                CREATE TABLE normal_delivery_receipts(peer, id, issue, fingerprint);
                CREATE TABLE completions(fence, completion);
                CREATE TABLE historical_completions(fence, record);
                CREATE TABLE recovery_entries(fence, attempt, original, permit_sha);
                CREATE TABLE next_attempts(fence, previous, successor);
                CREATE TABLE assessment_attestations(fence, previous, successor, issuer, body);
                CREATE TABLE assessment_dispatch(attempt, issue, intent_sha, fence, permit_sha, provider_op, report_binding_sha);
                CREATE TABLE review_bindings(attempt, body);
                CREATE TABLE provider_results(id, response, gateway, issue, policy, body_sha, ack);
            """)
            db.execute('INSERT INTO installation VALUES (?,?)', (1, fixture.p.installation))
            db.execute('INSERT INTO control VALUES (?,?,?)', (1, self.epoch, 0))
            db.execute('INSERT INTO claims VALUES (?,?,?,?)',
                       (self.issue, fixture.first.attempt_id, wire(lease).decode(), 'active'))
            db.execute('INSERT INTO claim_generations VALUES (?,?,?)',
                       (self.issue, lease['fence']['generation'], wire(original).decode()))
        self.attempt = fixture.first.attempt_id
        self.owner, self.locked = ControlProcessIdentity(34, 'a' * 32), True

    def observe(self):
        # The production custody checker needs a protected root-owned parent;
        # retain real SQLite/WAL read-only semantics, substituting just custody.
        with patch('uif.stokowski_foo_held_authority_readback.protected_record',
                   return_value=self.manifest), patch(
                   'uif.stokowski_foo_held_authority_readback._files',
                   side_effect=lambda path: (path.stat().st_ino, path.stat().st_mode)):
            def authority(unit):
                self.assertEqual(unit, self.manifest['authority_unit'])
                return self.owner
            return bind_foo_held_authority_readback(enrollment_path=self.path.with_suffix('.json'),
                enrollment_sha256=digest(self.manifest), observe_authority=authority,
                verify_installer_exclusion=lambda: self.locked)()

    def test_exact_readback_includes_lease_and_generation_without_database_change(self):
        before = self.path.read_bytes()
        history = digest(dict(generations=[(self.lease['fence']['generation'], self.original)],
                              attempts=[], normal_deliveries=[], receipts=[], normal_delivery_receipts=[], completions=[],
                              historical_completions=[], recovery_entries=[], next_attempts=[],
                              assessment_attestations=[], assessment_dispatch=[], review_bindings=[],
                              provider_results=[], current_grant=[], effects=[], source_attempts=[],
                              source_recovery=[], source_changes=[], source_paths=[],
                              destinations=[], dispatches=[], facts=[]))
        expected = digest(dict(issue=self.issue, attempt=self.attempt, state='active',
                               lease=self.lease, generation=self.original, replay_history=history))
        self.assertEqual(self.observe(), ((digest(self.lease['fence']), expected),))
        self.assertEqual(self.path.read_bytes(), before)

    def test_durable_replay_history_change_refuses_stable_claim_pin(self):
        before = self.observe()
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO receipts VALUES (?,?,?,?)',
                       ('native', self.original['request_id'], 'a' * 64, '{}'))
        changed = self.observe()
        self.assertNotEqual(changed, before)
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE receipts SET result=?', ('{"changed":true}',))
        self.assertNotEqual(self.observe(), changed)

    def test_grant_source_renewal_and_binary_result_changes_are_visible(self):
        previous = self.observe()
        for insert, args in (
                ('INSERT INTO grants VALUES (?,?)', (self.issue, '{}')),
                ('INSERT INTO source_changes VALUES (?,1,?,?,?)', (self.attempt, 'file', 'a'*64, 'body')),
                ('INSERT INTO receipts VALUES (?,?,?,?)',
                 ('native', 'another-id', 'c'*64, wire({'lease': self.lease}).decode())),
                ('INSERT INTO provider_results VALUES (?,?,NULL,?,?,?,NULL)',
                 ('operation', b'\xff', self.issue, 'policy', 'b'*64))):
            with sqlite3.connect(self.path) as db:
                db.execute(insert, args)
            current = self.observe()
            self.assertNotEqual(previous, current)
            previous = current

    def test_only_scoped_dispatch_destination_and_settlement_history_is_pinned(self):
        before = self.observe()
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO morgan_dispatch VALUES ('morgan','other','{}')")
            db.execute("INSERT INTO facts VALUES ('other','{}')")
            db.execute("INSERT INTO destination_results VALUES ('other','{}')")
        self.assertEqual(before, self.observe())
        for sql, args in (
                ("INSERT INTO morgan_dispatch VALUES ('morgan','matched',?)",
                 (wire({'claim': {'scope': self.lease['fence']['scope']}}).decode(),)),
                ("INSERT INTO effects(id,issue,state,receipt) VALUES ('op',?,'verified','receipt')", (self.issue,)),
                ("INSERT INTO destination_results VALUES ('op','{}')", ()),
                ("INSERT INTO facts VALUES ('gemma-settlement:receipt','{}')", ()),
                ("INSERT INTO facts VALUES ('terminal',?)", (wire({'completion': self.lease}).decode(),)),
                ("INSERT INTO facts VALUES (?,?)", ('openrouter-free-leg:' + self.attempt + ':0',
                                                       wire({'fence': self.lease['fence']}).decode())),
                ("INSERT INTO authorizations VALUES ('fact','terminal','realm')", ())):
            with sqlite3.connect(self.path) as db:
                db.execute(sql, args)
            current = self.observe()
            self.assertNotEqual(before, current)
            before = current

    def test_retained_history_attempt_is_pinned(self):
        before = self.observe()
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO attempts VALUES (?,?)', ('unrelated-attempt', self.issue))
        self.assertNotEqual(self.observe(), before)

    def test_unresolved_effect_and_lease_generation_mismatch_refuse(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO effects(id,state) VALUES ('x','sending')")
        with self.assertRaisesRegex(Hold, 'unresolved_effect'):
            self.observe()
        with sqlite3.connect(self.path) as db:
            db.execute('DELETE FROM effects')
            db.execute('UPDATE claim_generations SET record=?', (wire(
                self.original | {'grant': self.original['grant'] | {'sessions': []}}).decode(),))
        with self.assertRaisesRegex(Hold, 'foo_held_authority_generation'):
            self.observe()

    def test_exclusion_and_active_epoch_required(self):
        self.locked = False
        with self.assertRaisesRegex(Hold, 'foo_held_authority_exclusion'):
            self.observe()
        self.locked = True
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE control SET epoch=?', (self.epoch + 1,))
        with self.assertRaisesRegex(Hold, 'foo_held_authority_realm'):
            self.observe()

    def test_successor_reader_excludes_the_exact_frozen_predecessor(self):
        frozen = self.observe()
        scope = self.lease['fence']['scope']
        with patch('uif.stokowski_foo_held_authority_readback.protected_record',
                   return_value=self.manifest), patch(
                   'uif.stokowski_foo_held_authority_readback._files',
                   side_effect=lambda path: (path.stat().st_ino, path.stat().st_mode)):
            read = bind_foo_successor_claims(
                enrollment_path=self.path.with_suffix('.json'), enrollment_sha256=digest(self.manifest),
                observe_authority=lambda _: self.owner, verify_installer_exclusion=lambda: True,
                original_claims=frozen, project_id=scope['key']['project_id'],
                repository_id=scope['repository_id'])
            self.assertEqual(read(), ())

    def test_active_same_scope_new_grant_requires_generation_and_live_authority(self):
        from copy import deepcopy
        frozen = self.observe()
        another = deepcopy(self.original)
        grant = another['grant']
        key = grant['scope']['key']
        key['issue_id'] = '00000000-0000-4000-8000-000000000033'
        fence = another['lease']['fence']
        fence['scope']['key'] = key
        another['request_id'] = '6'*64
        grant['attempt_ids'] = ['new-attempt']
        issue = key['workspace_id'] + ':' + key['issue_id']
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO claims VALUES (?,?,?,?)', (issue, 'new-attempt',
                       wire(another['lease']).decode(), 'active'))
            db.execute('INSERT INTO claim_generations VALUES (?,?,?)',
                       (issue, fence['generation'], wire(another).decode()))
            db.execute('INSERT INTO grants VALUES (?,?)', (issue, wire(grant).decode()))
        with patch('uif.stokowski_foo_held_authority_readback.protected_record',
                   return_value=self.manifest), patch(
                   'uif.stokowski_foo_held_authority_readback._files',
                   side_effect=lambda path: (path.stat().st_ino, path.stat().st_mode)):
            read = bind_foo_successor_claims(enrollment_path=self.path.with_suffix('.json'),
                enrollment_sha256=digest(self.manifest), observe_authority=lambda _:self.owner,
                verify_installer_exclusion=lambda:True, original_claims=frozen,
                project_id=key['project_id'], repository_id=grant['scope']['repository_id'])
            row, = read()
            self.assertEqual((row.project,row.issue_id,row.operation_id),('UIF',key['issue_id'],'new-attempt'))
            self.assertEqual(row.grant_sha256,digest(grant))
            self.assertEqual(row.fence_sha256,digest(fence))
            with sqlite3.connect(self.path) as db:
                db.execute('UPDATE grants SET body=?', ('{}',))
            with self.assertRaisesRegex(Hold,'claims_grant'):
                read()
            with sqlite3.connect(self.path) as db:
                db.execute('UPDATE claims SET state=? WHERE issue=?', ('released',self.issue))
            with self.assertRaisesRegex(Hold,'predecessor_changed'):
                read()
