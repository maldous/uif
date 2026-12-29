"""Tests for the tracked binding guard using synthetic identities."""
import importlib.util
import os
from unittest.mock import patch
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

spec = importlib.util.spec_from_file_location(
    "check_bindings", Path(__file__).resolve().parents[1] / "tools/check_bindings.py"
)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class BindingTests(unittest.TestCase):
    def test_detects_concrete_values(self):
        identity = str(uuid.uuid4())
        key = "".join(("DEMO", "-", str(731)))
        url = "https://" + "linear.app/" + "example-workspace/issue/" + key
        self.assertTrue(guard.inspect(key, "readme"))
        self.assertTrue(guard.inspect(url, "readme"))
        self.assertTrue(guard.inspect('linear_project_id = "' + identity + '"', "config"))
        self.assertTrue(guard.inspect('linear_project_slug = "' + "sample-slug" + '"', "config"))

    def test_allows_generic_and_unrelated_values(self):
        text = 'https://linear.app/docs/github\nissue_id = os.environ["ISSUE_ID"]\nUTF-8 SHA-256 ISO-8601 HTTP-429 FIG-1 CVE-2026 RFC-9110'
        self.assertEqual(guard.inspect(text, "example"), [])

    def test_rejects_uuid_variants_anywhere(self):
        raw = str(uuid.uuid4()).upper()
        digits = "".join(str(i % 10) for i in range(32))
        for value in (raw, "{" + raw + "}", uuid.UUID(raw).hex, digits,
                      str(uuid.UUID(int=0))):
            with self.subTest(value=value):
                self.assertTrue(guard.inspect(value, "ordinary"))
                self.assertTrue(guard.inspect("path_" + value, "ordinary"))

    def test_rejects_keys_in_filenames_and_legacy_spellings(self):
        prefix = "".join(("u", "i", "f"))
        for suffix in ("-001", "_001", "001", "-0"):
            with self.subTest(suffix=suffix):
                self.assertTrue(guard.inspect(prefix + suffix + "-work", "file"))
        self.assertTrue(guard.inspect("notes_" + "DEMO" + "_42_report", "file"))
        self.assertFalse(guard.inspect("UTF-8 SHA-256 ISO-8601 HTTP-429 FIG-1", "file"))

    def test_checks_tracked_names_and_content_only(self):
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with patch.dict(os.environ, clean_env, clear=True), tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            key = "".join(("DEMO", "-", str(731)))
            (root / key).write_text("ordinary")
            (root / "untracked").write_text(key)
            subprocess.run(["git", "add", "--", key], cwd=root, check=True)
            findings = guard.check(root)
            self.assertEqual(len(findings), 1)
            self.assertIn("concrete issue key", findings[0])
