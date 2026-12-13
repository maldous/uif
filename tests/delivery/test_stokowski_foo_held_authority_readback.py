from dataclasses import asdict
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_control_stopped_author as stopped
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_authority_readback import bind_foo_held_authority_readback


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
                CREATE TABLE effects(id, state);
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
        expected = digest(dict(issue=self.issue, attempt=self.attempt, state='active',
                               lease=self.lease, generation=self.original))
        self.assertEqual(self.observe(), ((digest(self.lease['fence']), expected),))
        self.assertEqual(self.path.read_bytes(), before)

    def test_unresolved_effect_and_lease_generation_mismatch_refuse(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO effects VALUES ('x','sending')")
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
