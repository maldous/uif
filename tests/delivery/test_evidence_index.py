import fcntl
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

from uif.evidence_index import Entry, EvidenceIndex, EvidenceIndexError, Manifest, Scope


class EvidenceIndexTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.scope = Scope("core", "maldous/uif", ("docs/operations", "receipts/core"),
                           ("https://linear.app/maldous/issue",))
        self.index = EvidenceIndex(self.directory, (self.scope,))
        self.original = self.entry("docs/operations/a.md", "f", "https://linear.app/maldous/issue/UIF-1362")
        self.receipt = self.entry("receipts/core/original.json", "e", "receipts/core/receipt.json")

    @staticmethod
    def entry(path, character, locator=None):
        return Entry(path, "UIF-1362", "608b2ff3-52d8-4605-b125-7c5b39116293", character * 64, locator)

    @staticmethod
    def at(second):
        return f"2026-12-03T22:14:{second:02}Z"

    def apply(self, second, *, base=None, upserts=(), deletions=(), complete=False, revision="a"):
        return self.index.apply(Manifest(
            "core", revision * 40, self.at(second), "native-manifest", complete, base, upserts, deletions,
        ))

    def baseline(self):
        return self.apply(1, upserts=(self.original, self.receipt), complete=True)

    def test_exact_origin_indexes(self):
        self.baseline()
        with sqlite3.connect(self.directory / "evidence.sqlite3") as db:
            for name, columns in (
                ("by_run", ["provenance", "scope", "identity"]),
                ("by_revision", ["revision", "scope", "identity"]),
                ("by_snapshot", ["snapshot", "scope", "path"]),
                ("by_locator", ["scope", "locator", "path"]),
                ("history_locator", ["scope", "locator", "path", "sequence"]),
            ):
                rows = db.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno", (name,))
                self.assertEqual([row[0] for row in rows], columns, name)

    def test_lookup_with_status_receipt_key(self):
        lookup = self.index.lookup_with_status
        # receipt.path alone should find the receipt
        self.baseline()
        receipt_key = self.receipt.path
        status, hits = lookup("core", receipt_key=receipt_key)
        self.assertEqual(status, self.index.status("core"))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].path, receipt_key)
        # a different digest combined with that key should miss
        bad_sha = "d" * 64
        status2, hits2 = lookup("core", receipt_key=receipt_key, sha256=bad_sha)
        self.assertEqual(status2, self.index.status("core"))
        self.assertEqual(len(hits2), 0)
        # an out-of-scope key should be rejected
        out_of_scope = "other/path.json"
        with self.assertRaises(EvidenceIndexError):
            lookup("core", receipt_key=out_of_scope)

    def test_lookup_with_status(self):
        lookup = self.index.lookup_with_status
        self.assertEqual(lookup("core", issue="UIF-1362"), (None, ()))
        self.baseline()
        other = EvidenceIndex(self.directory, (Scope("other", "maldous/uif", ("receipts/other",)),))
        self.assertEqual(other.lookup_with_status("other", issue="UIF-1362"), (None, ()))
        current = self.index.status("core")
        self.assertEqual(lookup("core", sha256="c" * 64), (current, ()))
        key = dict(issue_uuid=self.receipt.issue_uuid, sha256=self.receipt.sha256)
        self.assertEqual(lookup("core", **key), (current, self.index.lookup("core", **key)))
        held = self.index.note_unavailable("core", state="partial", observed_at=self.at(2),
                                          provenance="source-readback")
        self.assertEqual(lookup("core", **key), (held, ()))
        with self.assertRaises(EvidenceIndexError):
            lookup("core")

    def test_lookup_by_originating_run(self):
        first = self.baseline()
        self.index.apply(Manifest("core", "b" * 40, self.at(2), "run-2",
                                  base=first.snapshot, upserts=(self.entry(self.original.path, "c"),)))
        lookup = self.index.lookup_with_status
        status, hits = lookup("core", provenance="native-manifest", limit=1)
        self.assertEqual(status.provenance, "run-2")
        self.assertEqual([hit.path for hit in hits], [self.receipt.path])
        self.assertEqual(lookup("core", sha256=self.receipt.sha256, provenance="run-2"), (status, ()))
        with self.assertRaises(EvidenceIndexError):
            lookup("core", provenance="invalid run")
        _, retained = lookup("core", source_revision="a" * 40)
        self.assertEqual([hit.path for hit in retained], [self.receipt.path])
        self.assertEqual(lookup("core", sha256=self.receipt.sha256, source_revision="b" * 40), (status, ()))
        with self.assertRaises(EvidenceIndexError):
            lookup("core", source_revision="a")

    def test_explicit_delta_and_restart(self):
        self.assertIsNone(self.index.status("core"))
        first = self.baseline()
        self.assertEqual((first.added, first.changed, first.deleted), (2, 0, 0))
        updated = self.entry(self.original.path, "b", self.original.original_locator)
        new = self.entry("docs/operations/c.md", "c")
        second = self.apply(2, base=first.snapshot, revision="b", upserts=(updated, new))
        self.assertEqual((second.added, second.changed, second.deleted), (1, 1, 0))
        third = self.apply(3, base=second.snapshot, revision="c", deletions=(new.path,))
        self.index = EvidenceIndex(self.directory, (self.scope,))
        self.assertEqual(self.index.status("core").snapshot, third.snapshot)
        hits = self.index.lookup("core", issue="UIF-1362")
        self.assertEqual([hit.source_revision for hit in hits], ["b" * 40, "a" * 40])
        self.assertEqual(hits[0].original_locator, self.original.original_locator)
        self.assertEqual(hits[1].original_locator, self.receipt.original_locator)
        self.assertEqual(hits[1].observed_at, "2026-12-03T22:14:01.000000Z")
        self.assertEqual(self.index.lookup("core", issue_uuid=hits[1].issue_uuid, sha256="e" * 64), (hits[1],))
        self.assertEqual(self.index.lookup("core", sha256="c" * 64), ())

    def test_complete_manifest_only_reconciles_named_scope(self):
        second_scope = Scope("subsystem", "maldous/uif", ("receipts/core",))
        self.index = EvidenceIndex(self.directory, (self.scope, second_scope))
        self.index.apply(Manifest("subsystem", "d" * 40, self.at(1), "other-manifest", True,
                                  upserts=(self.receipt,)))
        first = self.baseline()
        result = self.apply(2, base=first.snapshot, upserts=(self.original,), revision="b", complete=True)
        self.assertEqual((result.deleted, result.reused), (1, 1))
        self.assertEqual(self.index.lookup("core", sha256=self.receipt.sha256), ())
        self.assertEqual(len(self.index.lookup("subsystem", sha256=self.receipt.sha256)), 1)

    def test_exact_repeat_keeps_identity_without_opening_locators(self):
        first = self.baseline()
        result = self.apply(1, upserts=(self.receipt, self.original), complete=True)
        self.assertEqual((result.snapshot, result.added, result.changed, result.reused),
                         (first.snapshot, 0, 0, 2))
        self.assertFalse((self.directory / "receipts").exists())

    def test_transaction_rollback_and_stale_base(self):
        first = self.baseline()
        with self.assertRaisesRegex(EvidenceIndexError, "names no current evidence"):
            self.apply(2, base=first.snapshot, revision="b",
                       deletions=(self.original.path, "docs/operations/z-missing.md"))
        self.assertEqual(self.index.status("core").snapshot, first.snapshot)
        self.assertEqual(len(self.index.lookup("core", issue="UIF-1362")), 2)
        with sqlite3.connect(self.directory / "evidence.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0], 1)
        with self.assertRaisesRegex(EvidenceIndexError, "current approved base"):
            self.apply(2, base="d" * 64, upserts=(self.receipt,))

    def test_partial_missing_and_stale_keep_last_good(self):
        first = self.baseline()
        for second, state in enumerate(("partial", "missing", "stale"), 2):
            result = self.index.note_unavailable("core", state=state, observed_at=self.at(second),
                                                 provenance="source-readback")
            self.assertEqual(result.snapshot, first.snapshot)
            self.assertEqual(self.index.lookup("core", sha256=self.receipt.sha256), ())
            hit, = self.index.lookup("core", sha256=self.receipt.sha256, forensic=True)
            self.assertEqual((hit.freshness, hit.provenance), (state, "native-manifest"))
        with self.assertRaisesRegex(EvidenceIndexError, "older"):
            self.apply(2, base=first.snapshot)
        self.assertEqual(self.apply(5, base=first.snapshot).state, "observed")

    def test_delayed_duplicate_events_cannot_release_hold(self):
        last_accepted = Manifest("core", "a" * 40, self.at(1), "native-manifest", True,
                                upserts=(self.original, self.receipt))
        first = self.index.apply(last_accepted)
        held = self.index.note_unavailable("core", state="partial", observed_at=self.at(2),
                                           provenance="source-readback")
        self.assertEqual(held.snapshot, first.snapshot)
        self.index = EvidenceIndex(self.directory, (self.scope,))

        duplicate = self.index.apply(last_accepted)
        self.assertEqual((duplicate.snapshot, duplicate.state), (first.snapshot, "partial"))
        self.assertEqual(self.index.lookup("core", sha256=self.receipt.sha256), ())
        forensic_hit, = self.index.lookup("core", sha256=self.receipt.sha256, forensic=True)
        self.assertEqual((forensic_hit.freshness, forensic_hit.provenance, forensic_hit.snapshot),
                         ("partial", "native-manifest", first.snapshot))

        updated = self.entry(self.original.path, "b", self.original.original_locator)
        current = self.apply(3, base=first.snapshot, revision="b", upserts=(updated,))
        self.assertEqual(current.state, "observed")
        current_hit, = self.index.lookup("core", sha256=updated.sha256)
        self.assertEqual((current_hit.path, current_hit.source_revision), (updated.path, "b" * 40))

        with self.assertRaisesRegex(EvidenceIndexError, "current approved base"):
            self.apply(4, complete=True, upserts=(self.original, self.receipt))
        self.assertEqual((self.index.status("core").snapshot, self.index.status("core").state),
                         (current.snapshot, "observed"))
        self.assertEqual(self.index.lookup("core", sha256=self.original.sha256), ())
        recovered_hit, = self.index.lookup("core", sha256=updated.sha256)
        self.assertEqual((recovered_hit.path, recovered_hit.source_revision), (updated.path, "b" * 40))

    def test_bad_first_manifest_does_not_poison_empty_index(self):
        with self.assertRaisesRegex(EvidenceIndexError, "current approved base"):
            self.apply(1, base="d" * 64, upserts=(self.receipt,))
        self.assertIsNone(self.index.status("core"))
        self.assertEqual(self.baseline().added, 2)

    def test_missing_first_observation_never_creates_evidence(self):
        state = self.index.note_unavailable("core", state="missing", observed_at=self.at(1),
                                            provenance="source-readback")
        self.assertIsNone(state.snapshot)
        self.assertEqual(self.index.lookup("core", sha256=self.receipt.sha256), ())
        self.assertEqual(self.apply(2, complete=True, upserts=(self.receipt,)).added, 1)

    def test_rejects_out_of_scope_paths_and_unsafe_locators(self):
        for path, locator in (
            ("docs/operations/../private.md", None),
            ("docs/operations-other/private.md", None),
            ("/docs/operations/absolute.md", None),
            ("docs/operations/a.md", "https://linear.app/maldous/issue/UIF-1362?signature=example"),
            ("docs/operations/a.md", "https://linear.app/not-maldous/issue/UIF-1362"),
            ("docs/operations/a.md", "https://someone@linear.app/maldous/issue/UIF-1362"),
            ("docs/operations/a.md", "https://linear.app/maldous/issue/../unsafe"),
            ("docs/operations/a.md", "receipts/another-project/unsafe.json"),
        ):
            with self.subTest(path=path, locator=locator):
                with self.assertRaises(EvidenceIndexError):
                    self.apply(1, upserts=(self.entry(path, "a", locator),), complete=True)
        self.assertIsNone(self.index.status("core"))
        self.baseline()
        with self.assertRaisesRegex(EvidenceIndexError, "stored binding"):
            EvidenceIndex(self.directory, (Scope("core", "maldous/uif", ("docs",)),)).lookup(
                "core", issue="UIF-1362",
            )

    def test_private_index_lock_and_symlink_refusal(self):
        first = self.baseline()
        fd = os.open(self.directory / "writer.lock", os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.index.status("core").snapshot, first.snapshot)
            with self.assertRaisesRegex(EvidenceIndexError, "already has a writer"):
                self.apply(2, base=first.snapshot)
        finally:
            os.close(fd)
        alias = self.directory / "alias"
        alias.symlink_to(self.directory)
        with self.assertRaisesRegex(EvidenceIndexError, "symlinks"):
            EvidenceIndex(alias, (self.scope,))
        db = self.directory / "evidence.sqlite3"
        moved = self.directory / "original.sqlite3"
        db.rename(moved)
        db.symlink_to(moved)
        with self.assertRaises(EvidenceIndexError):
            self.index.lookup("core", issue="UIF-1362")

    def test_point_in_time_versions_and_deleted_paths_survive_restart(self):
        first = self.baseline()
        changed = self.entry(self.original.path, "b", self.original.original_locator)
        second = self.apply(2, base=first.snapshot, revision="b", upserts=(changed,))
        third = self.apply(3, base=second.snapshot, revision="c", deletions=(self.original.path,))
        fourth = self.apply(4, base=third.snapshot, revision="d", upserts=(self.original,))
        self.index = EvidenceIndex(self.directory, (self.scope,))

        with self.assertRaisesRegex(EvidenceIndexError, "forensic"):
            self.index.lookup("core", issue="UIF-1362", snapshot=first.snapshot)
        self.assertEqual(self.index.lookup("core", sha256=self.original.sha256, forensic=True,
                                           snapshot=third.snapshot), ())
        for point, sha, source in ((first, "f", "a"), (second, "b", "b"), (fourth, "f", "d")):
            with self.subTest(point=point.snapshot):
                hit, = self.index.lookup("core", sha256=sha * 64, forensic=True, snapshot=point.snapshot)
                self.assertEqual((hit.snapshot, hit.snapshot_revision), (point.snapshot, point.revision))
                self.assertEqual((hit.source_revision, hit.freshness), (source * 40, "historical"))
        current, = self.index.lookup("core", sha256=self.receipt.sha256)
        self.assertEqual((current.snapshot, current.snapshot_revision), (fourth.snapshot, fourth.revision))
        self.assertEqual(current.source_revision, first.revision)
        with self.assertRaisesRegex(EvidenceIndexError, "Unknown exact evidence snapshot"):
            self.index.lookup("core", issue="UIF-1362", snapshot="9" * 64, forensic=True)
        with sqlite3.connect(self.directory / "evidence.sqlite3") as db:
            # Two initial entries and three path changes. Unchanged entries are not copied.
            self.assertEqual(db.execute("SELECT count(*) FROM entry_versions").fetchone()[0], 5)

    def test_lookup_by_originating_run_historical(self):
        first = self.baseline()
        second = self.index.apply(Manifest(
            "core", "b" * 40, self.at(2), "run-2", base=first.snapshot,
            upserts=(self.entry(self.original.path, "c"),),
        ))

        def paths(point, revision="a", run="native-manifest"):
            hits = self.index.lookup("core", forensic=True, snapshot=point.snapshot,
                                     provenance=run, source_revision=revision * 40)
            return {hit.path for hit in hits}

        self.assertEqual(paths(first), {self.original.path, self.receipt.path})
        self.assertEqual(paths(second), {self.receipt.path})
        self.assertEqual(paths(second, "b", "run-2"), {self.original.path})
        self.assertEqual(paths(second, "b"), set())
        self.assertEqual(paths(second, "a", "run-2"), set())
        with self.assertRaises(EvidenceIndexError):
            self.index.lookup("core", forensic=True, snapshot=first.snapshot, source_revision="a")

    def test_killed_writer_hot_journal_permission_and_recovery(self):
        entries = tuple(self.entry(f"receipts/core/{n:03}.json", "e") for n in range(128))
        initial = self.apply(1, upserts=entries, complete=True)
        program = """
import os
import sys
from uif.evidence_index import EvidenceIndex, Scope
scope = Scope("core", "maldous/uif", ("docs/operations", "receipts/core"),
              ("https://linear.app/maldous/issue",))
index = EvidenceIndex(sys.argv[1], (scope,))
with index._connect(write=True) as db:
    db.execute("PRAGMA cache_size=5")
    db.execute("PRAGMA cache_spill=ON")
    db.execute("UPDATE entries SET sha256=?,locator=?", ("b" * 64, "x" * 1000))
    os._exit(37)
"""
        child = subprocess.run([sys.executable, "-c", program, str(self.directory)],
                               check=False, capture_output=True, timeout=8)
        self.assertEqual(child.returncode, 37, child.stderr.decode())
        journal = self.directory / "evidence.sqlite3-journal"
        self.assertTrue(journal.is_file())
        self.assertEqual(stat.S_IMODE(journal.stat().st_mode), 0o600)
        with journal.open("rb") as handle:
            self.assertEqual(handle.read(8), bytes.fromhex("d9d505f920a163d7"))

        with self.assertRaisesRegex(EvidenceIndexError, "SQLite evidence index unavailable"):
            self.index.lookup("core", sha256="e" * 64)
        journal.chmod(0o644)
        with self.assertRaisesRegex(EvidenceIndexError, "sidecar"):
            self.apply(2, base=initial.snapshot)
        journal.chmod(0o600)

        accepted = self.apply(2, base=initial.snapshot)
        self.assertFalse(journal.exists())
        self.assertEqual(self.index.status("core").snapshot, accepted.snapshot)
        self.assertEqual(self.index.lookup("core", sha256="b" * 64), ())
        self.assertEqual(len(self.index.lookup("core", sha256="e" * 64, limit=100)), 100)

    def test_refuses_broad_directory_and_hardlinked_database(self):
        self.directory.chmod(0o755)
        with self.assertRaisesRegex(EvidenceIndexError, "0700"):
            EvidenceIndex(self.directory, (self.scope,))
        self.directory.chmod(0o700)
        self.baseline()
        (self.directory / "db-copy").hardlink_to(self.directory / "evidence.sqlite3")
        with self.assertRaisesRegex(EvidenceIndexError, "singly linked"):
            self.index.lookup("core", issue="UIF-1362")

    def test_lookup_by_original_locator(self):
        self.baseline()
        lookup_with_status = self.index.lookup_with_status
        status, hits = lookup_with_status("core", original_locator="https://linear.app/maldous/issue/UIF-1362")
        self.assertEqual(status, self.index.status("core"))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].path, self.original.path)
        self.assertEqual(hits[0].original_locator, "https://linear.app/maldous/issue/UIF-1362")
        # relative locator selector
        status, hits = lookup_with_status("core", original_locator="receipts/core/receipt.json")
        self.assertEqual([hit.path for hit in hits], [self.receipt.path])
        # exact stored column only: a path is never a stored locator
        _, hits = lookup_with_status("core", original_locator=self.original.path)
        self.assertEqual(hits, ())
        # miss for an unstored locator
        _, hits = lookup_with_status("core", original_locator="https://linear.app/maldous/issue/UIF-9999")
        self.assertEqual(hits, ())
        # intersection with an existing filter
        status, hits = lookup_with_status("core", original_locator="https://linear.app/maldous/issue/UIF-1362",
                                           sha256=self.receipt.sha256)
        self.assertEqual(hits, ())
        status, hits = lookup_with_status("core", original_locator="https://linear.app/maldous/issue/UIF-1362",
                                           sha256=self.original.sha256)
        self.assertEqual([hit.path for hit in hits], [self.original.path])

    def test_lookup_by_original_locator_scope_rejection(self):
        self.baseline()
        for locator in (
            "https://linear.app/not-maldous/issue/UIF-1362",
            "other/path.json",
            "docs",
            "https://linear.app/maldous/issue/../unsafe",
        ):
            with self.subTest(locator=locator):
                with self.assertRaises(EvidenceIndexError):
                    self.index.lookup("core", original_locator=locator)
                with self.assertRaises(EvidenceIndexError):
                    self.index.lookup_with_status("core", original_locator=locator)

    def test_lookup_by_original_locator_held_and_missing_evidence(self):
        self.baseline()
        self.index.note_unavailable("core", state="missing", observed_at=self.at(2), provenance="source-readback")
        url = "https://linear.app/maldous/issue/UIF-1362"
        # held evidence is only visible with forensic authorization
        hit, = self.index.lookup("core", original_locator=url, forensic=True)
        self.assertEqual(hit.path, self.original.path)
        self.assertEqual(hit.freshness, "missing")
        # without forensic the held entry is excluded
        self.assertEqual(self.index.lookup("core", original_locator=url), ())
        # held for receipt too
        hit, = self.index.lookup("core", original_locator="receipts/core/receipt.json", forensic=True)
        self.assertEqual(hit.path, self.receipt.path)
        # a locator that was never stored is a miss even with forensic
        self.assertEqual(self.index.lookup("core", original_locator="https://linear.app/maldous/issue/UIF-9999", forensic=True), ())
        # status view reports missing with no hits
        status, hits = self.index.lookup_with_status("core", original_locator=url)
        self.assertEqual(status.state, "missing")
        self.assertEqual(hits, ())

    def test_lookup_by_original_locator_historical(self):
        first = self.baseline()
        url = "https://linear.app/maldous/issue/UIF-1362"
        hit, = self.index.lookup("core", original_locator=url, forensic=True, snapshot=first.snapshot)
        self.assertEqual(hit.path, self.original.path)
        self.assertEqual(hit.freshness, "historical")
        # unstored locator at that point is a miss
        self.assertEqual(self.index.lookup("core", original_locator="https://linear.app/maldous/issue/UIF-9999",
                                             forensic=True, snapshot=first.snapshot), ())
        # intersection with an existing filter in historical mode
        hit, = self.index.lookup("core", original_locator=url, forensic=True, snapshot=first.snapshot,
                                 sha256=self.original.sha256)
        self.assertEqual(hit.path, self.original.path)
        self.assertEqual(self.index.lookup("core", original_locator=url, forensic=True, snapshot=first.snapshot,
                                           sha256=self.receipt.sha256), ())

    def test_lookup_by_original_locator_tracks_stored_locator(self):
        first = self.baseline()
        updated = self.entry(self.original.path, "c", "https://linear.app/maldous/issue/UIF-9999")
        second = self.apply(2, base=first.snapshot, upserts=(updated,))
        self.assertEqual(self.index.lookup("core", original_locator="https://linear.app/maldous/issue/UIF-1362"), ())
        hits = self.index.lookup("core", original_locator="https://linear.app/maldous/issue/UIF-9999")
        self.assertEqual([hit.path for hit in hits], [self.original.path])

    def test_lookup_by_original_locator_no_side_effects(self):
        # ensure no paths are opened or fetched for the original_locator selector
        self.baseline()
        self.assertFalse((self.directory / "receipts").exists())
        # lookup with https locator should not create any directories
        self.index.lookup("core", original_locator="https://linear.app/maldous/issue/UIF-1362")
        self.assertFalse((self.directory / "receipts").exists())
        # lookup with relative locator should not create directories
        self.index.lookup("core", original_locator="receipts/core/receipt.json")
        self.assertFalse((self.directory / "receipts").exists())

    def test_receipt_key_at_correction_and_deletion_snapshots(self):
        first = self.baseline()
        key = self.receipt.path
        corrected = self.entry(key, "b", self.receipt.original_locator)
        second = self.apply(2, base=first.snapshot, revision="b", upserts=(corrected,))
        third = self.apply(3, base=second.snapshot, revision="c", deletions=(key,))

        def at(point, **selectors):
            return self.index.lookup("core", receipt_key=key, forensic=True,
                                     snapshot=point.snapshot, **selectors)

        original, = at(first, original_locator=self.receipt.original_locator)
        self.assertEqual((original.path, original.sha256), (key, self.receipt.sha256))
        updated, = at(second)
        self.assertEqual((updated.sha256, updated.freshness), (corrected.sha256, "historical"))
        self.assertEqual(at(second, sha256=self.receipt.sha256), ())
        self.assertEqual(at(third), ())
        self.assertEqual(self.index.lookup("core", receipt_key=key), ())
        with self.assertRaises(EvidenceIndexError):
            self.index.lookup("core", receipt_key=key, snapshot=first.snapshot)
        with self.assertRaises(EvidenceIndexError):
            self.index.lookup("core", receipt_key="other/path.json", forensic=True,
                              snapshot=first.snapshot)
