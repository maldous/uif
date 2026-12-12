from dataclasses import asdict
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority, bind_standing_source_selector
from uif.stokowski_foo_refill import RefillSourceReceipt
import uif.stokowski_foo_standing_source_publish as publisher_module
from uif.stokowski_foo_standing_source_publish import bind_standing_source_publisher


@unittest.skipUnless(os.geteuid() == 0, "protected standing-source fixture requires root custody")
class StandingSourcePublishTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir="/var/lib")))
        self.root = root / "selected"
        self.root.mkdir(mode=0o700)
        self.journal = root / "journal"
        self.path = self.root / "UIF.json"
        self.authority = SourceAuthority("maldous/uif")
        old = SourcePin("maldous/uif", "develop", "1"*40, "1"*40, "2"*40)
        self.previous = dict(schema="uif.ordinary-standing-source/1", project="UIF", source=asdict(old))
        self.path.write_bytes(wire(self.previous))
        self.path.chmod(0o440)
        source = SourcePin("maldous/uif", "develop", "3"*40, "3"*40, "4"*40)
        self.approved = CurrentOrdinarySource(source, source.base, root / "bundle", "5"*64)
        self.receipt = RefillSourceReceipt("6"*64, source, "7"*64)
        self.verify = Mock(return_value=True)
        self.publish, self.observe = self.bind()

    def bind(self):
        return bind_standing_source_publisher(project="UIF", authority=self.authority,
            source_root=self.root, journal_root=self.journal, verify_current=self.verify)

    def test_original_remains_observable_after_lost_ack_and_selector_reads_new_head(self):
        original = publisher_module._retain_handoff_original
        with patch.object(publisher_module, "_retain_handoff_original", wraps=original) as retain:
            def crash(directory, name, raw, limit):
                if name.endswith(".published"):
                    raise OSError("crash after rename")
                return original(directory, name, raw, limit)
            retain.side_effect = crash
            with self.assertRaises(OSError):
                self.publish(self.receipt, self.approved, expected_predecessor=digest(self.previous))
        read = bind_standing_source_selector(source_root=self.root, authorities={"UIF": self.authority},
            observe_source=lambda pin: self.approved if pin == self.approved.source else None)
        self.assertEqual(read("UIF"), self.approved)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o440)
        before = self.path.stat().st_ino
        publish, observe = self.bind()
        self.assertEqual(observe(self.receipt.operation), self.receipt)
        self.assertEqual(publish(self.receipt, self.approved, expected_predecessor=digest(self.previous)),
                         self.receipt)
        self.assertEqual(before, self.path.stat().st_ino)
        self.verify.assert_called_once_with(self.approved)

    def test_wrong_predecessor_or_stale_git_ref_does_not_change_selected_source(self):
        with self.assertRaises(Hold):
            self.publish(self.receipt, self.approved, expected_predecessor="9"*64)
        self.verify.assert_not_called()
        self.verify.return_value = False
        with self.assertRaises(Hold):
            self.publish(self.receipt, self.approved, expected_predecessor=digest(self.previous))
        self.assertEqual(self.path.read_bytes(), wire(self.previous))
        self.assertIsNone(self.observe(self.receipt.operation))

    def test_restart_before_replace_requires_unchanged_predecessor_and_current_source(self):
        predecessor = digest(self.previous)
        with patch.object(publisher_module.os, "replace", side_effect=OSError("crash before replace")):
            with self.assertRaises(OSError):
                self.publish(self.receipt, self.approved, expected_predecessor=predecessor)
        self.assertEqual(self.path.read_bytes(), wire(self.previous))
        intent = self.journal / (self.receipt.operation + ".publish-intent")
        original = intent.read_bytes()
        publish, observe = self.bind()
        self.assertIsNone(observe(self.receipt.operation))

        self.verify.return_value = False
        with self.assertRaisesRegex(Hold, "publisher_changed"):
            publish(self.receipt, self.approved, expected_predecessor=predecessor)
        self.verify.return_value = True
        successor = SourcePin("maldous/uif", "develop", "8"*40, "8"*40, "9"*40)
        next_receipt = RefillSourceReceipt("a"*64, successor, "b"*64)
        next_approved = CurrentOrdinarySource(successor, successor.base, self.approved.bundle,
                                             self.approved.bundle_sha256)
        self.assertEqual(publish(next_receipt, next_approved, expected_predecessor=predecessor), next_receipt)
        with self.assertRaisesRegex(Hold, "publisher_changed"):
            publish(self.receipt, self.approved, expected_predecessor=predecessor)
        self.assertEqual(intent.read_bytes(), original)
        self.assertIsNone(observe(self.receipt.operation))

    def test_restart_before_replace_finishes_the_existing_intent(self):
        predecessor = digest(self.previous)
        with patch.object(publisher_module.os, "replace", side_effect=OSError("crash before replace")):
            with self.assertRaises(OSError):
                self.publish(self.receipt, self.approved, expected_predecessor=predecessor)
        publish, observe = self.bind()
        self.assertIsNone(observe(self.receipt.operation))
        self.assertEqual(publish(self.receipt, self.approved, expected_predecessor=predecessor), self.receipt)
        self.assertEqual(observe(self.receipt.operation), self.receipt)
