import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_ops_sources import commit


class MorganInputsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "source"
        self.source.mkdir()
        commit(self.source, "init", "-q")
        commit(self.source, "config", "user.name", "Fixture")
        commit(self.source, "config", "user.email", "fixture@example.invalid")
        commit(self.source, "remote", "add", "origin", "https://github.com/maldous/uif.git")
        (self.source / "docs").mkdir()
        (self.source / "docs/example").write_text("fixture")
        commit(self.source, "add", ".")
        commit(self.source, "commit", "-qm", "example")
        self.revision = commit(self.source, "rev-parse", "HEAD")
        self.settings = dict(
            release=self.revision, expires=(datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
            git=dict(checkout=str(self.source), paths=["docs/"], revisions=[self.revision]),
        )
        self.path = self.root / "sources.json"
        self.path.touch(mode=0o600)
        self.enterContext(patch("sys.path", sys.path.copy()))
        self.check = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                         "tools/operations/check_morgan_inputs.py"))

    def test_exact_revision_unavailable_and_unchanged_grant(self):
        for expected in ([], ["b" * 40]):
            self.settings["git"]["revisions"] = [self.revision, *expected]
            preimage = json.dumps(self.settings)
            self.path.write_text(preimage)
            result = self.check["git_inputs"](self.root, self.revision)
            self.assertEqual(result["unavailable"], expected)
            self.assertEqual(result["checked"], 1 + len(expected))
            self.assertEqual(self.path.read_text(), preimage)
        self.assertEqual(commit(self.source, "status", "--porcelain"), "")

    def test_stale_grant_and_wrong_repository(self):
        self.path.write_text(json.dumps(self.settings))
        with self.assertRaises(RuntimeError):
            self.check["git_inputs"](self.root, "b" * 40)
        commit(self.source, "remote", "set-url", "origin", "https://github.com/example/product")
        self.assertEqual(self.check["git_inputs"](self.root, self.revision)["state"], "unavailable")

    def test_equal_body_in_another_checkout_is_not_adoption(self):
        skill = self.check["ROOT"] / self.check["SKILL"]
        copy = self.root / "SKILL.md"
        copy.write_bytes(skill.read_bytes())
        self.assertNotEqual(copy.resolve(), skill.resolve())
        self.assertFalse(self.check["selected_skill"](copy))
        copy.unlink()
        copy.symlink_to(skill)
        self.assertTrue(self.check["selected_skill"](copy))
