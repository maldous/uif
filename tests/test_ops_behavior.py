"""Source tree and packaged behavior fingerprints use the same installed inputs."""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from uif import ops_behavior as subject


class BehaviorTests(unittest.TestCase):
    def test_zip_matches_source_despite_revision_and_omitted_docs(self):
        expected = {key: subject.behavior(key) for key in subject._SCOPES}
        self.assertEqual(len(set(expected.values())), len(expected))
        for digest in expected.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "test.pyz"
            with zipfile.ZipFile(app, "w") as package:
                for path in Path(subject.__file__).parent.glob("*.py"):
                    if path.name != "revision.py":
                        package.write(path, "uif/" + path.name)
                package.writestr("uif/revision.py", "SOURCE = {'commit': 'different'}")
                package.writestr(
                    "__main__.py",
                    (
                        "import json, sys\nfrom uif.ops_behavior import behavior\n"
                        "print(json.dumps({key: behavior(key) for key in sys.argv[1:]}))\n"
                    ),
                )
            output = subprocess.check_output(
                [sys.executable, "-I", "-B", str(app), *expected]
            )
            self.assertEqual(json.loads(output), expected)

    def test_scope_and_semantic_changes(self):
        baseline = {key: subject.behavior(key) for key in subject._SCOPES}
        source = Path(subject.__file__).parent
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(subject, "files", return_value=Path(tmp)),
        ):
            root = Path(tmp)
            for name in set().union(*subject._SCOPES.values()):
                path = root / (name + ".py")
                path.write_bytes((source / path.name).read_bytes())
            # A scheduler change affects intake only, not the preserved original
            # readback, inert requests, or current ordinary permission checks.
            path = root / "engine.py"
            original = path.read_text()
            path.write_text(
                original.replace(
                    "def tick(self, after_scan=None):",
                    "def tick(self, after_scan=None):\n        return",
                )
            )
            for criterion, digest in baseline.items():
                self.assertEqual(
                    subject.behavior(criterion) == digest, criterion != "D27"
                )
            path.write_text(original)
            changes = [
                (
                    "morgan-29-inert-correspondence",
                    "ops_remote",
                    'request_names = config.pop("request_tools", None)',
                    "request_names = None",
                ),
                (
                    "D27",
                    "ops_history",
                    "def sync(self, journal: Path)",
                    "def sync(self, journal: str)",
                ),
                (
                    "D27",
                    "ops_archive",
                    "class ArchiveRequests:",
                    "class ArchiveRequests:\n    version = 2",
                ),
                (
                    "morgan-29-inert-correspondence",
                    "ops_requests",
                    "get_request_status",
                    "changed",
                ),
                (
                    "morgan-29-inert-correspondence",
                    "ops_validation",
                    "synthetic-confirmation-only",
                    "changed",
                ),
                (
                    "morgan-29-inert-correspondence",
                    "ops_connector",
                    "origin == identity",
                    "origin != identity",
                ),
                (
                    "morgan-canceled-issue-readback",
                    "ops_core",
                    "rows[:100]",
                    "rows[:99]",
                ),
                (
                    "morgan-canceled-issue-readback",
                    "ops_remote",
                    '"stage", "attempt"',
                    '"stage", "tries"',
                ),
                (
                    "morgan-ordinary-read-only",
                    "ops_auth",
                    "return operation in scopes",
                    "return operation not in scopes",
                ),
            ]
            for criterion, module, old, new in changes:
                with self.subTest(criterion=criterion, module=module):
                    path = root / (module + ".py")
                    original = path.read_text()
                    path.write_text("# comment\n" + original)
                    self.assertEqual(subject.behavior(criterion), baseline[criterion])
                    self.assertIn(old, original)
                    path.write_text(original.replace(old, new))
                    self.assertNotEqual(
                        subject.behavior(criterion), baseline[criterion]
                    )
                    path.write_text(original)
            (root / "ops_core.py").write_text("class Core: pass")
            with self.assertRaisesRegex(ValueError, "ops_core"):
                subject.behavior("morgan-canceled-issue-readback")

    def test_unchanged_modules_need_no_new_parse(self):
        for key in subject._SCOPES:
            subject.behavior(key)
        with patch.object(
            subject.ast, "parse", side_effect=AssertionError("unexpected parse")
        ):
            for key in subject._SCOPES:
                subject.behavior(key)

    def test_refuse_unknown_missing_and_broken_inputs(self):
        for criterion in ("go-live", "", None, []):
            with self.assertRaises(ValueError):
                subject.behavior(criterion)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(subject, "files", return_value=Path(tmp)),
        ):
            path = Path(tmp) / "__init__.py"
            for source in (None, b"", b"if :", b"return 1"):
                if source is not None:
                    path.write_bytes(source)
                with self.assertRaisesRegex(ValueError, "__init__"):
                    subject.behavior("D27")
