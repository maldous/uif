"""Use isolated protected data and a pure Native-read fixture; no live effects."""
from dataclasses import asdict, replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_standing_source import (
    INITIAL_SCHEMA, MAINTENANCE_SCHEMA, SourceAuthority, bind_standing_source_selector,
)
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_source_maintenance import APPROVAL_SCHEMA, bind_source_maintenance


@skipUnless(os.geteuid() == 0, "requires isolated root-owned fixture")
class SourceMaintenanceTests(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory(dir="/var/lib")))
        self.source_root, self.publication, self.maintenance, self.approvals = (
            folder / n for n in ("source", "publication", "maintenance", "approvals"))
        for path in (self.source_root, self.publication, self.maintenance, self.approvals):
            path.mkdir(mode=0o700)
        self.project = "Example"
        self.authority = SourceAuthority("example/project")
        old = SourcePin(self.authority.repository, "develop", "a"*40, "a"*40, "b"*40)
        self.new = SourcePin(self.authority.repository, "develop", "c"*40, "c"*40, "d"*40)
        self.selected = self.source_root / (self.project + ".json")
        self.other = self.source_root / "Other.json"
        self.first = self.publication / "first-standing-source.original"
        self.first.write_bytes(b"preserved original")
        self.other.write_bytes(b"unrelated")
        self.before = dict(schema=INITIAL_SCHEMA, project=self.project, source=asdict(old))
        self.selected.write_bytes(wire(self.before))
        self.approval = self.approvals / "fixed.json"
        self.row = dict(schema=APPROVAL_SCHEMA, project=self.project,
            installation_sha256="a"*64, release_sha256="b"*64, operation="c"*64,
            predecessor_sha256=digest(self.before), source=asdict(self.new),
            bundle_sha256="d"*64, valid_until=100)
        self.approval.write_bytes(wire(self.row))
        self.seen = CurrentOrdinarySource(self.new, self.new.base, folder / "bundle", "d"*64)
        self.observe = Mock(return_value=self.seen)
        self.configuration = Mock(return_value=True)
        self.now = 50
        self.verify, self.apply = self.bind()

    def bind(self):
        return bind_source_maintenance(project=self.project, authority=self.authority,
            installation="a"*64, release="b"*64, source_root=self.source_root,
            publication_journal=self.publication, maintenance_journal=self.maintenance,
            approval_path=self.approval, approval_sha256=digest(self.row),
            verify_configuration=self.configuration, observe_source=self.observe,
            clock=lambda: self.now)

    def test_verify_only_then_effect_and_exact_readback_are_generic(self):
        self.assertEqual(self.verify()["status"], "verified_only")
        self.assertEqual(list(self.maintenance.iterdir()), [])
        self.assertEqual(protected_record(self.selected), self.before)
        first = self.apply()
        self.assertEqual(first["status"], "applied")
        self.assertEqual(protected_record(self.selected)["schema"], MAINTENANCE_SCHEMA)
        select = bind_standing_source_selector(source_root=self.source_root,
            authorities={self.project:self.authority}, observe_source=self.observe)
        self.assertEqual(select(self.project), self.seen)
        self.observe.return_value = replace(self.seen, bundle_sha256="e"*64)
        with self.assertRaisesRegex(Hold, "ordinary_standing_source_native_mismatch"):
            select(self.project)
        self.now = 150
        self.assertEqual(self.apply(), dict(status="already_applied", receipt=first["receipt"]))
        self.assertEqual(self.first.read_bytes(), b"preserved original")
        self.assertEqual(self.other.read_bytes(), b"unrelated")

    def test_wrong_approval_or_owner_has_no_effect(self):
        self.configuration.return_value = False
        with self.assertRaisesRegex(Hold, "maintenance_binding"):
            self.apply()
        self.configuration.return_value = True
        self.approval.write_bytes(wire(dict(self.row, project="Other")))
        with self.assertRaisesRegex(Hold, "maintenance_approval"):
            self.apply()
        self.assertEqual(protected_record(self.selected), self.before)
        self.assertEqual(list(self.maintenance.iterdir()), [])

    def test_moved_develop_between_intent_and_replace_cannot_apply(self):
        self.observe.side_effect = [self.seen, replace(self.seen,current_develop="e"*40)]
        with self.assertRaisesRegex(Hold, "maintenance_native_source"):
            self.apply()
        self.assertEqual(protected_record(self.selected), self.before)
        self.assertEqual([p.suffix for p in self.maintenance.iterdir()], [".intent"])
        self.observe.side_effect = None
        self.assertEqual(self.apply()["status"], "applied")

    def test_changed_predecessor_or_normal_publication_blocks_effect(self):
        self.selected.write_bytes(wire(dict(self.before, source=dict(self.before["source"], tree="e"*40))))
        with self.assertRaisesRegex(Hold, "maintenance_predecessor"):
            self.apply()
        self.selected.write_bytes(wire(self.before))
        (self.publication / "exact.publish-intent").write_bytes(b"normal intent")
        with self.assertRaisesRegex(Hold, "maintenance_publication_active"):
            self.apply()
        self.assertEqual(list(self.maintenance.iterdir()), [])

    def test_lost_ack_observes_same_original_without_replacement(self):
        from uif import stokowski_foo_source_maintenance as module
        with patch.object(module, "_retain_handoff_original", side_effect=OSError("lost ack")):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(self.verify()["status"], "effect_observed")
        self.assertEqual(self.apply()["status"], "applied")
        self.assertEqual(self.apply()["status"], "already_applied")

    def test_expiry_and_exact_target_without_intent_are_not_success(self):
        self.now = 100
        with self.assertRaisesRegex(Hold, "maintenance_expired"):
            self.apply()
        self.now = 50
        self.selected.write_bytes(wire(dict(schema=MAINTENANCE_SCHEMA, project=self.project,
            source=asdict(self.new), operation=self.row["operation"],
            approval_sha256=digest(self.row),bundle_sha256=self.row["bundle_sha256"])))
        with self.assertRaisesRegex(Hold, "maintenance_original"):
            self.apply()
