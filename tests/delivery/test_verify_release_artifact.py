"""Credential-free checks; fixtures are generated locally and never executable."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "tools/delivery/verify_release_artifact.py"
spec = importlib.util.spec_from_file_location("release_artifact", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class IdentityCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.repo = cls.root / "source"
        cls.repo.mkdir()

        def git(*a):
            return subprocess.check_output(["git", "-C", str(cls.repo), *a], text=True).strip()

        git("init", "-q")
        (cls.repo / "source.txt").write_text("source, not the binary")
        git("add", "source.txt")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "synthetic")
        cls.commit = git("rev-parse", "HEAD")
        cls.tree = git("rev-parse", "HEAD^{tree}")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir=self.root)
        self.art = Path(self.scratch.name)
        self.addCleanup(self.scratch.cleanup)
        self.binary = b"synthetic, not executable"
        (self.art / "external.bin").write_bytes(self.binary)
        self.evidence = {
            "schema": mod.SCHEMA, "source_commit": self.commit, "source_tree": self.tree,
            "artifact": {
                "name": "external.bin", "supplier": "Synthetic",
                "version": "fixture-v1", "sha256": hashlib.sha256(self.binary).hexdigest(),
                "provenance_reference": "https://example.invalid/releases/fixture-v1",
            },
        }

    def check(self, expect="blocked", commit=None, repo=None, name="external.bin"):
        r = mod.verify(repo or self.repo, commit or self.commit, self.tree, name,
                       self.art, self.evidence)
        self.assertEqual(r["status"], expect, r["errors"])
        self.assertFalse(r["deployment_authorized"])
        self.assertFalse(r["provenance_authenticity_verified"])
        self.assertFalse(r["rebuild_or_install_verified"])
        return r

    def test_exact_git_and_external_bytes(self):
        self.check("identity-matched")

    def test_unavailable_source(self):
        self.assertIn("local source identity is unavailable", self.check(
            repo=self.art / "missing")["errors"])

    def test_wrong_source_commit(self):
        self.assertIn("checkout commit mismatch", self.check(commit="1" * 40)["errors"])

    def test_unbound_expected_tree(self):
        self.evidence["source_tree"] = "2" * 40
        self.assertIn("release provenance is not bound to the expected source", self.check()["errors"])

    def test_missing_external_file_even_with_exact_git(self):
        (self.art / "external.bin").unlink()
        self.check()

    def test_wrong_external_bytes_even_with_exact_git(self):
        (self.art / "external.bin").write_bytes(b"modified synthetic bytes")
        self.assertIn("external artifact SHA-256 mismatch", self.check()["errors"])

    def test_no_checksum(self):
        del self.evidence["artifact"]["sha256"]
        self.assertIn("an exact external artifact SHA-256 is required", self.check()["errors"])

    def test_no_reference(self):
        del self.evidence["artifact"]["provenance_reference"]
        self.check()

    def test_reference_has_credentials(self):
        self.evidence["artifact"]["provenance_reference"] = "https://fixture@example.invalid/v1"
        self.check()

    def test_missing_supplier(self):
        del self.evidence["artifact"]["supplier"]
        self.check()

    def test_symlink_is_refused(self):
        (self.art / "external.bin").unlink()
        (self.art / "delegate.bin").write_bytes(self.binary)
        (self.art / "external.bin").symlink_to(self.art / "delegate.bin")
        self.check()

    def test_lexical_escape_is_refused(self):
        self.evidence["artifact"]["name"] = "../external.bin"
        self.check(name="../external.bin")

    def test_cli_reports_blocked_and_nonzero_for_missing_evidence(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(self.repo),
                            "--commit", self.commit, "--tree", self.tree, "--artifact-name",
                            "external.bin", "--artifact-root", str(self.art), "--evidence",
                            str(self.art / "missing")], text=True, capture_output=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "blocked")

    def test_malformed_authority_ports_are_refused(self):
        for port in ("word", "65536", "", "0"):
            with self.subTest(port=port):
                self.evidence["artifact"]["provenance_reference"] = (
                    f"https://example.invalid:{port}/releases/fixture-v1"
                )
                self.check()

    def test_valid_explicit_port_is_accepted(self):
        self.evidence["artifact"]["provenance_reference"] = (
            "https://example.invalid:8443/releases/fixture-v1"
        )
        self.check("identity-matched")

    def test_duplicate_evidence_keys_fail_cli_at_any_depth(self):
        encoded = json.dumps(self.evidence)
        cases = (
            encoded.replace('"schema":', '"schema": "ignored", "schema":', 1),
            encoded.replace('"sha256":', '"sha256": "ignored", "sha256":', 1),
        )
        for raw in cases:
            with self.subTest(raw=raw):
                fp = self.art / "provenance.json"
                fp.write_text(raw, encoding="utf-8")
                p = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(self.repo),
                                    "--commit", self.commit, "--tree", self.tree,
                                    "--artifact-name", "external.bin", "--artifact-root",
                                    str(self.art), "--evidence", str(fp)],
                                   text=True, capture_output=True)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertEqual(json.loads(p.stdout)["status"], "blocked")

    def test_nonstandard_json_constants_fail_even_under_optional_metadata(self):
        encoded = json.dumps(self.evidence)
        evidence_file = self.art / "provenance.json"
        cmd = [sys.executable, str(SCRIPT), "--repo", str(self.repo),
               "--commit", self.commit, "--tree", self.tree,
               "--artifact-name", "external.bin", "--artifact-root", str(self.art),
               "--evidence", str(evidence_file)]
        for token, expected_code in (("NaN", 1), ("Infinity", 1), ("-Infinity", 1),
                                     ("1.25", 0)):
            with self.subTest(token=token):
                raw = encoded[:-1] + ', "optional": {"measurement": ' + token + '}}'
                evidence_file.write_text(raw, encoding="utf-8")
                result = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(result.returncode, expected_code, result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"],
                                 "blocked" if expected_code else "identity-matched")
