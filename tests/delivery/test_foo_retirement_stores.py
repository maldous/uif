"""Detached SQLite fixtures; no enrolled paths or authority calls."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_retirement_stores as stores
from uif.handoff_store import Hold


ISSUE = '80590884-81e4-4718-b572-7346a0790d20'
OTHER = '8da78f58-e7a1-4637-9313-a7c4c54996b4'
INSTALLATION = 'a' * 64


class RetirementStoresTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.databases = {role: self.root / (role + '.sqlite') for role in ('candidate', 'standby')}
        for role, path in self.databases.items():
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE installation(singleton INTEGER, realm TEXT, anchor TEXT)')
                db.execute('INSERT INTO installation VALUES(1,?,?)', (INSTALLATION, 'anchor'))
                db.execute('CREATE TABLE control(singleton INTEGER, epoch INTEGER, stopped INTEGER)')
                db.execute('INSERT INTO control VALUES(1,?,?)', (4 if role == 'candidate' else 2,
                                                              0 if role == 'candidate' else 1))
                for table in stores._ISSUE_TABLES | (stores._NORMAL if role == 'candidate' else set()):
                    db.execute('CREATE TABLE ' + table + '(issue TEXT, payload TEXT)')
        # Fixture custody remains separately testable; this stand-in omits only
        # root ownership/mode requirements unavailable to an ordinary test UID.
        def fixture_custody(path, *, directory=False):
            self.assertEqual(path.resolve(strict=True), path)
            info = path.lstat()
            # Parallel fixtures create unrelated sibling directories in /tmp.
            # Only the isolated tree has a meaningful link count here.
            links = info.st_nlink if path.is_relative_to(self.root) else None
            return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode, links)
        self.enterContext(patch.object(stores, '_custody', side_effect=fixture_custody))

    def verify(self, **changes):
        arguments = dict(databases=self.databases, issue_id=ISSUE, installation=INSTALLATION, epoch=4)
        return stores.verify_retirement_stores(**(arguments | changes))

    def execute(self, sql, parameters=(), role='candidate'):
        with sqlite3.connect(self.databases[role]) as db:
            db.execute(sql, parameters)

    def test_legacy_store_checks_indirect_bindings(self):
        for role in self.databases:
            self.execute('CREATE TABLE _cf_KV(key TEXT PRIMARY KEY, value BLOB)', role=role)
            self.execute('INSERT INTO _cf_KV VALUES(?,?)', ('fixture', OTHER.encode()), role)
        self.assertTrue(self.verify())
        self.execute('UPDATE _cf_KV SET value=?', (ISSUE.encode(),), 'standby')
        with self.assertRaisesRegex(Hold, 'subject_present'):
            self.verify()

    def test_empty_pair_and_older_standby_accept_without_changing_bytes(self):
        before = {role: path.read_bytes() for role, path in self.databases.items()}
        self.assertTrue(self.verify())
        self.assertEqual(before, {role: path.read_bytes() for role, path in self.databases.items()})
        self.assertFalse(list(self.root.glob('*-journal')))
        self.assertFalse(list(self.root.glob('*-wal')))
        self.assertFalse(list(self.root.glob('*-shm')))

    def test_each_issue_table_in_both_stores_refuses_bare_and_workspace_keys(self):
        for role in self.databases:
            tables = stores._ISSUE_TABLES | (stores._NORMAL if role == 'candidate' else set())
            for table in tables:
                for key in (ISSUE, OTHER + ':' + ISSUE):
                    with self.subTest(role=role, table=table, key=key):
                        self.execute('INSERT INTO ' + table + ' VALUES(?,?)', (key, '{}'), role)
                        with self.assertRaisesRegex(Hold, 'subject_present'):
                            self.verify()
                        self.execute('DELETE FROM ' + table, role=role)

    def test_independent_issue_does_not_hold(self):
        for role in self.databases:
            self.execute('INSERT INTO claims VALUES(?,?)', (OTHER, '{}'), role)
        self.assertTrue(self.verify())

    def test_indirect_subject_binding_holds(self):
        self.execute('CREATE TABLE recovery_entries(fence TEXT, attempt TEXT, original TEXT, permit_sha TEXT)')
        self.execute('INSERT INTO recovery_entries VALUES(?,?,?,NULL)', ('fence', 'a', '{"issue":"' + ISSUE + '"}'))
        with self.assertRaisesRegex(Hold, 'subject_present'):
            self.verify()

    def test_unknown_subject_bearing_table_holds_even_when_empty(self):
        self.execute('CREATE TABLE future_reservations(subject TEXT)')
        with self.assertRaisesRegex(Hold, 'schema'):
            self.verify()

    def test_sqlite_prefix_wildcard_cannot_hide_unknown_table(self):
        self.execute('CREATE TABLE sqliteXsubjects(issue TEXT)')
        with self.assertRaisesRegex(Hold, 'schema'):
            self.verify()

    def test_missing_required_table_holds(self):
        self.execute('DROP TABLE effects', role='standby')
        with self.assertRaisesRegex(Hold, 'schema'):
            self.verify()

    def test_normal_delivery_extension_must_be_complete(self):
        self.execute('CREATE TABLE normal_deliveries(issue TEXT)', role='standby')
        with self.assertRaisesRegex(Hold, 'normal_schema'):
            self.verify()
        self.execute('CREATE TABLE normal_delivery_receipts(issue TEXT)', role='standby')
        self.assertTrue(self.verify())
        self.execute('DROP TABLE normal_deliveries')
        with self.assertRaisesRegex(Hold, 'normal_schema'):
            self.verify()

    def test_realm_epoch_and_stopped_candidate_holds(self):
        cases = [('candidate', 'UPDATE control SET epoch=3'),
                 ('candidate', 'UPDATE control SET stopped=1'),
                 ('standby', 'UPDATE control SET epoch=5'),
                 ('standby', "UPDATE installation SET realm='wrong'")]
        for role, sql in cases:
            with self.subTest(role=role, sql=sql):
                original = self.databases[role].read_bytes()
                self.execute(sql, role=role)
                with self.assertRaises(Hold):
                    self.verify()
                self.databases[role].write_bytes(original)

    def test_duplicate_installation_rows_hold(self):
        self.execute('INSERT INTO installation VALUES(2,?,?)', (INSTALLATION, 'anchor'))
        with self.assertRaisesRegex(Hold, 'installation'):
            self.verify()

    def test_wal_committed_row_is_visible_without_checkpoint(self):
        db = sqlite3.connect(self.databases['candidate'])
        self.addCleanup(db.close)
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA wal_autocheckpoint=0')
        db.execute('INSERT INTO effects VALUES(?,?)', (ISSUE, '{}'))
        db.commit()
        path = self.databases['candidate']
        before = {p: p.read_bytes() for p in (path, Path(str(path) + '-wal'))}
        with self.assertRaisesRegex(Hold, 'subject_present'):
            self.verify()
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_wal_header_without_sidecars_holds_without_creating_them(self):
        path = self.databases['candidate']
        with sqlite3.connect(path) as db:
            db.execute('PRAGMA journal_mode=WAL')
        db.close()
        self.assertEqual(path.read_bytes()[18:20], b'\x02\x02')
        self.assertFalse(Path(str(path) + '-wal').exists())
        with self.assertRaises(Hold):
            self.verify()
        self.assertFalse(Path(str(path) + '-wal').exists())
        self.assertFalse(Path(str(path) + '-shm').exists())

    def test_missing_store_does_not_create_it(self):
        path = self.databases['standby']
        path.unlink()
        with self.assertRaises(Hold):
            self.verify()
        self.assertFalse(path.exists())

    def test_same_store_cannot_be_both_enrollments(self):
        with self.assertRaisesRegex(Hold, 'alias'):
            self.verify(databases=dict.fromkeys(('candidate', 'standby'), self.databases['candidate']))

    def test_views_and_missing_issue_columns_hold(self):
        self.execute('CREATE VIEW deceptive AS SELECT * FROM claims')
        with self.assertRaisesRegex(Hold, 'schema'):
            self.verify()
        self.execute('DROP VIEW deceptive')
        self.execute('ALTER TABLE claims RENAME COLUMN issue TO subject')
        with self.assertRaisesRegex(Hold, 'issue_schema'):
            self.verify()

    def test_query_only_is_enabled_at_consuming_read(self):
        original = stores._verify
        def check(db, **arguments):
            self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (1,))
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('DELETE FROM claims')
            return original(db, **arguments)
        with patch.object(stores, '_verify', side_effect=check):
            self.assertTrue(self.verify())

    def test_custody_change_after_query_holds(self):
        original = stores._verify
        def check(db, **arguments):
            original(db, **arguments)
            if arguments['role'] == 'candidate':
                self.databases['candidate'].chmod(0o400)
        with patch.object(stores, '_verify', side_effect=check):
            with self.assertRaisesRegex(Hold, 'changed'):
                self.verify()

    def test_inputs_are_closed(self):
        for changes in ({'epoch': True}, {'issue_id': 'UIF-1393'}, {'installation': 'wrong'},
                        {'databases': {'candidate': self.databases['candidate']}}):
            with self.subTest(changes=changes), self.assertRaises(Hold):
                self.verify(**changes)


class ProtectedCustodyTests(TestCase):
    def test_unprivileged_file_or_symlink_is_refused(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'database'
            path.touch(mode=0o666)
            path.chmod(0o666)
            with self.assertRaises(Hold):
                stores._custody(path)
            alias = path.with_name('alias')
            alias.symlink_to(path)
            with self.assertRaisesRegex(Hold, 'alias'):
                stores._custody(alias)
