from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from uif.handoff_store import Hold, decode, digest
from uif.stokowski_foo_successor_baseline import (
    bind_successor_baseline, render_successor_baseline,
)
from uif.stokowski_foo_successor_journal_inventory import _ROOTS, snapshot_bootstrap_inventory


class SuccessorBaselineTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.roots = {name: base / name for name in _ROOTS}
        for root in self.roots.values():
            root.mkdir()
        self.issue = str(uuid4())
        (self.roots["admissions"] / (self.issue + ".json")).write_bytes(b"original")
        self.workspace = base / "workspaces"
        (self.workspace / "UIF-7/.git/uif-original-effects").mkdir(parents=True)
        (self.workspace / "UIF-7/.git/uif-original-effects/original").write_bytes(b"marker")
        self.snapshot = snapshot_bootstrap_inventory(roots=self.roots, workspace_root=self.workspace)
        self.intent = SimpleNamespace(installation_sha256="1" * 64, operation_sha256="2" * 64)
        self.path = base / "owner/baseline.json"

    def record(self):
        return decode(render_successor_baseline(snapshot=self.snapshot, roots=self.roots,
                                                workspace_root=self.workspace, intent=self.intent))

    def test_canonical_renderer_and_pinned_reader_restore_exact_tuples(self):
        record = self.record()
        raw = render_successor_baseline(snapshot=self.snapshot, roots=self.roots,
                                        workspace_root=self.workspace, intent=self.intent)
        self.assertEqual(raw, render_successor_baseline(snapshot=self.snapshot, roots=self.roots,
                                                        workspace_root=self.workspace, intent=self.intent))
        self.assertEqual(record["original_admission_issue_ids"], [self.issue])
        with patch("uif.stokowski_foo_successor_baseline.protected_record", return_value=record):
            read = bind_successor_baseline(path=self.path, sha256=digest(record), roots=self.roots,
                                           workspace_root=self.workspace, intent=self.intent)
            baseline = read()
        self.assertEqual(baseline.snapshot(), self.snapshot)
        self.assertEqual(dict(baseline.roots), self.roots)
        self.assertEqual(baseline.workspace_root, self.workspace)
        self.assertEqual(baseline.original_admission_issue_ids, (self.issue,))

    def test_reader_refuses_changed_scope_or_snapshot(self):
        record = self.record()
        with patch("uif.stokowski_foo_successor_baseline.protected_record", return_value=record):
            read = bind_successor_baseline(path=self.path, sha256=digest(record), roots=self.roots,
                                           workspace_root=self.workspace, intent=self.intent)
            self.assertEqual(read().original_admission_issue_ids, (self.issue,))
            changed = dict(record, operation_sha256="3" * 64)
            with patch("uif.stokowski_foo_successor_baseline.protected_record", return_value=changed):
                with self.assertRaisesRegex(Hold, "pin"):
                    read()
        altered = self.record()
        altered["snapshot"] = dict(altered["snapshot"])
        altered["snapshot"]["roots"] = dict(altered["snapshot"]["roots"])
        altered["snapshot"]["roots"]["native"] = []
        with patch("uif.stokowski_foo_successor_baseline.protected_record", return_value=altered):
            read = bind_successor_baseline(path=self.path, sha256=digest(altered), roots=self.roots,
                                           workspace_root=self.workspace, intent=self.intent)
            with self.assertRaisesRegex(Hold, "entries"):
                read()
