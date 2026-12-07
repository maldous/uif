import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.delivery.apply_retained_unit_configuration import UnitDiskCustody
from tools.delivery.plan_retained_unit_configuration import DROPINS, FINAL, NORMAL, UNIT_FILE, plan_unit_configuration
from test_plan_retained_unit_configuration import NEW, OLD, STAGE


class UnitFileCutoverTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.held = (self.root / "retained-original")
        self.held.write_bytes(b"protected original")
        (self.root / DROPINS.lstrip("/")).mkdir(parents=True)
        for directory in (self.root / "etc").rglob("*"):
            directory.chmod(0o755)
        (self.root / "etc").chmod(0o755)
        self.custody = UnitDiskCustody(lambda: True, root=self.root, uid=os.getuid())
        for absolute in (UNIT_FILE, NORMAL, OLD):
            (self.root / absolute.lstrip("/")).write_text("[Service]\n")
            (self.root / absolute.lstrip("/")).chmod(0o644)
        self.plan = plan_unit_configuration(self.custody.snapshot(), approved_dropin=NEW, stage=STAGE)
        self.pins = dict(prior_pin=self.plan["prior_configuration_sha256"],
                         target_pin=self.plan["target_configuration_sha256"])

    def test_disk_cutover_and_rollback_preserve_older_override(self):
        self.assertEqual(self.custody.apply(self.plan, **self.pins), self.pins["target_pin"])
        self.assertEqual(self.custody.snapshot(), self.plan["candidate"])
        self.assertEqual(self.custody.apply(self.plan, rollback=True, **self.pins), self.pins["prior_pin"])
        self.assertEqual(self.custody.snapshot(), self.plan["rollback"])
        self.assertEqual(self.held.read_bytes(), b"protected original")

    def test_second_write_failure_rolls_back_exact_intermediate(self):
        effect = self.custody._effect
        def interrupted(leaf, *args):
            if leaf == FINAL:
                raise OSError("interrupted")
            effect(leaf, *args)
        with patch.object(self.custody, "_effect", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.custody.apply(self.plan, **self.pins)
        self.assertEqual(self.custody.snapshot()[NORMAL], self.plan["candidate"][NORMAL])
        self.custody.apply(self.plan, rollback=True, **self.pins)
        self.assertEqual(self.custody.snapshot(), self.plan["rollback"])

    def test_refuses_foreign_edit_and_symlink_in_unit_tree(self):
        old = self.root / OLD.lstrip("/")
        old.write_bytes(b"foreign change")
        with self.assertRaisesRegex(ValueError, "foreign unit"):
            self.custody.apply(self.plan, **self.pins)
        old.unlink()
        old.symlink_to(self.held)
        with self.assertRaises(OSError):
            self.custody.apply(self.plan, **self.pins)
        self.assertEqual(self.held.read_bytes(), b"protected original")

    def test_successor_restores_exact_old_retained_final(self):
        from hashlib import sha256
        p = self.root / FINAL.lstrip("/")
        old_final = b"[Service]\nExecStart=\nRestart=no\n"
        p.write_bytes(old_final); p.chmod(0o444)
        old_files = self.custody.snapshot()
        plan = plan_unit_configuration(old_files, approved_dropin=NEW, stage=STAGE,
                                       owned_final_sha256=sha256(old_final).hexdigest())
        pins = dict(prior_pin=plan["prior_configuration_sha256"], target_pin=plan["target_configuration_sha256"])
        self.custody.apply(plan, **pins)
        self.assertNotEqual(p.read_bytes(), old_final)
        self.custody.apply(plan, rollback=True, **pins)
        self.assertEqual(self.custody.snapshot(), old_files)
