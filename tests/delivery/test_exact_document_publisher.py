"""Focused publisher checks for native exact-document authorities."""

import hashlib
from pathlib import Path
import runpy
import unittest


MODULE = runpy.run_path(str(
    Path(__file__).resolve().parents[2] / "tools/delivery/protected-publisher/finish-document"
))
exact_document_declaration = MODULE["exact_document_declaration"]
exact_document_scope = MODULE["exact_document_scope"]
exact_uif_delta = MODULE["exact_uif_delta"]
verify_exact_document = MODULE["verify_exact_document"]


def digest(value):
    return hashlib.sha256(value).hexdigest()


class ExactDocumentPublisherTest(unittest.TestCase):
    path = "docs/guide.md"

    def authority(self, before=b"before\r\n", after=b"after\r\n", **extra):
        result = {
            "owner_id": "owner", "issue_id": "issue", "team_id": "team",
            "project_id": "project", "repository": "https://github.com/example/docs.git",
            "public": True, "ordinary_source": True,
            "description_sha256": digest(b"description"), "paths": [self.path],
            "exact_document": "v1:" + digest(before) + ":" + digest(after),
        }
        result.update(extra)
        return result

    def description(self, before=b"before\r\n", after=b"after\r\n"):
        return "Owner scope\r\nExact document v1: %s %s\r\n" % (digest(before), digest(after))

    def fake_git(self, blobs, modes=None):
        modes = modes or {}
        def git(*args):
            if args[0] == "ls-tree":
                revision, path = args[1], args[3]
                value = blobs[(revision, path)]
                mode = modes.get((revision, path), b"100644")
                return mode + b" blob " + hashlib.sha1(value).hexdigest().encode() + b"\t" + path.encode() + b"\n"
            if args[:2] == ("cat-file", "blob"):
                revision, path = args[2].split(":", 1)
                return blobs[(revision, path)]
            raise AssertionError(args)
        return git

    def test_canonical_crlf_marker_and_whole_file_hashes_are_required(self):
        before, after = b"before\r\n", b"after\r\n"
        auth = self.authority(before, after)
        verify_exact_document(auth, self.description(before, after),
                              self.fake_git({("base", self.path): before, ("head", self.path): after}),
                              "base", "head", frozenset({self.path}))

    def test_reserved_marker_rejects_malformed_duplicate_missing_or_mismatch(self):
        auth = self.authority()
        valid = self.description()
        bad = (
            "exact document v1: not-a-hash not-a-hash",
            valid + "Exact document v1: " + digest(b"x") + " " + digest(b"y") + "\n",
            "ordinary text only",
            "Exact document v1: " + digest(b"x") + " " + digest(b"y"),
        )
        for description in bad:
            with self.subTest(description=description), self.assertRaises(SystemExit):
                exact_document_declaration(auth, description)
        with self.assertRaises(SystemExit):
            exact_document_declaration({**auth, "exact_document": None}, valid)
        with self.assertRaises(SystemExit):
            exact_document_declaration({k: v for k, v in auth.items() if k != "exact_document"}, valid)

    def test_scope_rejects_roots_evidence_or_multiple_paths(self):
        for extra in ({"roots": ["docs"]}, {"evidence_only": True}, {"paths": [self.path, "docs/other.md"]}):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                exact_document_scope(self.authority(**extra))

    def test_refreshed_base_must_still_match_declared_before_file(self):
        before, after = b"before\n", b"after\n"
        with self.assertRaises(SystemExit):
            verify_exact_document(self.authority(before, after), self.description(before, after),
                                  self.fake_git({("refreshed", self.path): b"changed underneath\n",
                                                 ("head", self.path): after}),
                                  "refreshed", "head", frozenset({self.path}))

    def test_native_regular_mode_must_match_when_executable(self):
        before, after = b"before\n", b"after\n"
        auth = self.authority(before, after)
        blobs = {("base", self.path): before, ("head", self.path): after}
        verify_exact_document(auth, self.description(before, after),
                              self.fake_git(blobs, {("base", self.path): b"100755",
                                                    ("head", self.path): b"100755"}),
                              "base", "head", frozenset({self.path}))
        with self.assertRaises(SystemExit):
            verify_exact_document(auth, self.description(before, after),
                                  self.fake_git(blobs, {("base", self.path): b"100755"}),
                                  "base", "head", frozenset({self.path}))

    def test_exact_uif_delta_requires_marker_and_structured_path_scope(self):
        description = ("Delivery mode: implementation\nRequested tracked files: docs/guide.md\n"
                       + self.description().replace("Owner scope\r\n", ""))
        auth = self.authority(description_sha256=digest(description.encode()))
        binding = {"source_authority": auth}
        def git(*args):
            self.assertEqual(args[:2], ("diff", "--raw"))
            return ":100644 100644 deadbeef deadbeef M\0docs/guide.md\0"
        exact_uif_delta({"Description": description}, binding, git, "base", "head")
        for missing in (description.replace("Requested tracked files: docs/guide.md\n", ""),
                        description.replace("docs/guide.md", "docs/other.md")):
            with self.subTest(missing=missing), self.assertRaises(SystemExit):
                exact_uif_delta({"Description": missing},
                                {"source_authority": dict(auth, description_sha256=digest(missing.encode()))},
                                git, "base", "head")
