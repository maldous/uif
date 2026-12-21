"""Exercise the isolated CLI against a temporary private metadata index."""
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from uif.evidence_index import Entry, EvidenceIndex, Manifest, Scope

CLI = Path(__file__).resolve().parents[2] / "tools/delivery/evidence_lookup.py"


class EvidenceLookupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        directory = self.home / "index"
        directory.mkdir(mode=0o700)
        scope = Scope("core", "maldous/uif", ("receipts",))
        self.index = EvidenceIndex(directory, (scope,))
        self.config = self.home / ".config/uif/evidence-lookup.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps(dict(directory=str(directory), scope=scope.name,
                                                repository=scope.repository, path_prefixes=scope.path_prefixes)))
        self.config.chmod(0o600)
        self.entry = Entry("receipts/a.json", "UIF-9", "11111111-1111-4111-8111-111111111111",
                           "a" * 64, "receipts/a.json")

    def baseline(self):
        return self.index.apply(Manifest("core", "b" * 40, "2026-12-20T00:00:00Z", "git",
                                         complete=True, upserts=(self.entry,)))

    def query(self, *args, code=0):
        run = subprocess.run([sys.executable, "-I", str(CLI), *args], cwd=self.home,
                             env={"HOME": str(self.home)}, capture_output=True, timeout=10)
        self.assertEqual(run.stderr, b"")
        self.assertEqual(run.returncode, code)
        return json.loads(run.stdout)

    def test_observed_hit(self):
        first = self.baseline()
        result = self.query("--issue", self.entry.issue, "--issue-uuid", self.entry.issue_uuid,
                            "--sha256", self.entry.sha256)
        self.assertEqual(result["state"], "hit")
        self.assertEqual(result["snapshot"], first.snapshot)
        self.assertEqual(result["freshness"], "observed")
        self.assertFalse(result["truncated"])
        self.assertEqual(result["hits"], [asdict(self.index.lookup("core", issue=self.entry.issue)[0])])

    def test_issue_lookup_paginates_at_fifty_and_receipt_key_selects_omitted_hit(self):
        issue = "UIF-1563"
        uuid = self.entry.issue_uuid

        def entries(count):
            return tuple(
                Entry(f"receipts/uif1563_{number:03d}.json", issue, uuid, f"{number + 1:064x}")
                for number in range(count)
            )

        first_fifty = entries(50)
        expected_first_fifty = [entry.path for entry in first_fifty]
        first = self.index.apply(Manifest("core", "d" * 40, "2026-12-20T00:02:00Z", "git",
                                          complete=True, upserts=first_fifty))
        result = self.query("--issue", issue)
        self.assertEqual(result["snapshot"], first.snapshot)
        self.assertFalse(result["truncated"])
        self.assertEqual([hit["path"] for hit in result["hits"]], expected_first_fifty)

        fifty_one = entries(51)
        omitted = fifty_one[-1]
        later = self.index.apply(Manifest("core", "e" * 40, "2026-12-20T00:03:00Z", "git",
                                          complete=True, base=first.snapshot, upserts=fifty_one))
        result = self.query("--issue", issue)
        self.assertEqual(result["snapshot"], later.snapshot)
        self.assertTrue(result["truncated"])
        self.assertEqual([hit["path"] for hit in result["hits"]], expected_first_fifty)

        exact = self.query("--receipt-key", omitted.path)
        self.assertEqual(exact["state"], "hit")
        self.assertEqual(exact["snapshot"], later.snapshot)
        self.assertFalse(exact["truncated"])
        self.assertEqual([hit["path"] for hit in exact["hits"]], [omitted.path])

    def test_reader_matches_configured_locator_roots_without_fetching(self):
        root = "https://receipts.invalid/uif"
        scope = Scope("hosted", "maldous/uif", ("receipts",), (root,))
        settings = json.loads(self.config.read_text())
        settings.update(scope=scope.name, locator_roots=[root])
        self.config.write_text(json.dumps(settings))
        index = EvidenceIndex(Path(settings["directory"]), (scope,))
        entry = Entry(self.entry.path, self.entry.issue, self.entry.issue_uuid,
                      self.entry.sha256, root + "/original")
        index.apply(Manifest(scope.name, "b" * 40, "2026-12-20T00:00:00Z",
                             "git", complete=True, upserts=(entry,)))
        result = self.query("--issue", entry.issue)
        self.assertEqual(result["hits"][0]["original_locator"], root + "/original")
        self.assertEqual(self.query("--original-locator", entry.original_locator), result)
        mismatch = self.query("--original-locator", entry.original_locator, "--sha256", "c" * 64)
        self.assertEqual(mismatch["state"], "miss")
        denied = self.query("--original-locator", "https://receipts.invalid/other", code=1)
        self.assertEqual(denied["state"], "unavailable")
        settings["locator_roots"] = [root + "/other"]
        self.config.write_text(json.dumps(settings))
        self.assertEqual(self.query("--issue", entry.issue, code=1)["state"], "unavailable")

    def test_origin_selectors(self):
        self.baseline()
        self.assertEqual(self.query("--source-revision", "b" * 40)["state"], "hit")
        self.assertEqual(self.query("--run", "git", "--sha256", self.entry.sha256)["state"], "hit")
        self.assertEqual(self.query("--run", "git", "--source-revision", "c" * 40)["state"], "miss")

    def test_origin_round_trip_after_scope_advance(self):
        first = self.baseline()
        later = self.index.apply(Manifest("core", "c" * 40, "2026-12-20T00:01:00Z",
                                          "next-run", base=first.snapshot))
        result = self.query("--receipt-key", self.entry.path)
        hit, = result["hits"]
        self.assertNotEqual(first.snapshot, later.snapshot)
        self.assertEqual(result["snapshot"], later.snapshot)
        self.assertEqual((hit["provenance"], hit["source_revision"]), ("git", "b" * 40))
        reverse = self.query("--run", hit["provenance"], "--source-revision", hit["source_revision"])
        self.assertEqual(reverse["snapshot"], later.snapshot)
        self.assertFalse(reverse["truncated"])
        self.assertEqual([row["path"] for row in reverse["hits"]], [self.entry.path])

    def test_receipt_key(self):
        self.baseline()
        key = ("--receipt-key", self.entry.path)
        self.assertEqual(self.query(*key)["hits"][0]["path"], self.entry.path)
        self.assertEqual(self.query(*key, "--issue", "UIF-10")["state"], "miss")
        self.assertEqual(self.query("--receipt-key", "other/a.json", code=1)["state"], "unavailable")
        conflict = subprocess.run([sys.executable, "-I", str(CLI), *key, "--pr", "42"],
                                  cwd=self.home, env={"HOME": str(self.home)}, capture_output=True, timeout=10)
        self.assertEqual(conflict.returncode, 2)
        self.assertEqual(conflict.stdout, b"")

    def test_publication_number(self):
        self.entry = Entry("receipts/42.json", self.entry.issue, self.entry.issue_uuid, self.entry.sha256)
        self.baseline()
        self.assertEqual(self.query("--pr", "42")["hits"][0]["path"], self.entry.path)
        self.assertEqual(self.query("--pr", "42", "--issue", "UIF-10")["state"], "miss")
        self.assertEqual(self.query("--pr", "../42", code=1)["state"], "unavailable")

    def test_observed_miss(self):
        self.baseline()
        result = self.query("--issue", self.entry.issue, "--sha256", "c" * 64)
        self.assertEqual(result["state"], "miss")
        self.assertEqual(result["hits"], [])

    def test_held(self):
        first = self.baseline()
        self.index.note_unavailable("core", state="stale", observed_at="2026-12-20T00:01:00Z",
                                    provenance="source")
        result = self.query("--issue-uuid", self.entry.issue_uuid, code=1)
        self.assertEqual(result, dict(state="held", freshness="stale", snapshot=first.snapshot,
                                      hits=[], truncated=False))

    def test_unavailable(self):
        unavailable = dict(state="unavailable", freshness=None, snapshot=None, hits=[], truncated=False)
        self.assertEqual(self.query("--sha256", self.entry.sha256, code=1), unavailable)
        self.assertFalse((self.home / "index/evidence.sqlite3").exists())
        self.baseline()
        self.config.chmod(0o644)
        self.assertEqual(self.query("--sha256", self.entry.sha256, code=1), unavailable)

    def test_joint_pr_and_check_receipt(self):
        """Regression: publisher indexes PR receipt and check receipt in one manifest."""
        issue = self.entry.issue
        issue_uuid = self.entry.issue_uuid
        pr_entry = Entry("receipts/42.json", issue, issue_uuid, "a" * 64)
        check_entry = Entry("receipts/42.checks.json", issue, issue_uuid, "b" * 64)
        applied = self.index.apply(
            Manifest("core", "c" * 40, "2026-12-20T00:00:00Z", "git",
                       complete=True, upserts=(pr_entry, check_entry))
        )
        # --run returns both paths independently of order
        run = self.query("--run", "git")
        self.assertEqual(run["state"], "hit")
        hit_paths = sorted(hit["path"] for hit in run["hits"])
        self.assertEqual(hit_paths, ["receipts/42.checks.json", "receipts/42.json"])
        # Two distinct SHA-256 values are present
        run_shas = {hit["sha256"] for hit in run["hits"]}
        self.assertEqual(len(run_shas), 2)
        # --pr selects only the PR receipt
        pr_result = self.query("--pr", "42")
        self.assertEqual([h["path"] for h in pr_result["hits"]], ["receipts/42.json"])
        # --receipt-key selects only the check receipt
        check_result = self.query("--receipt-key", "receipts/42.checks.json")
        self.assertEqual([h["path"] for h in check_result["hits"]], ["receipts/42.checks.json"])
        # All three lookups refer to the same snapshot
        self.assertEqual(applied.snapshot, run["snapshot"])
        self.assertEqual(applied.snapshot, pr_result["snapshot"])
        self.assertEqual(applied.snapshot, check_result["snapshot"])
