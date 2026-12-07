import unittest

from tools.delivery.plan_retained_unit_configuration import (
    DROPINS, FINAL, NORMAL, UNIT_FILE, plan_unit_configuration,
)

STAGE = "/opt/uif-stokowski/uif1313-normal-test"
OLD = DROPINS + "/99-zzzz-existing.conf"
NEW = ("[Service]\nExecStart=\n"
       f"ExecStart={STAGE}/venv/bin/python3.12 -I -S -B {STAGE}/launch.py\n").encode()


class RetainedUnitPlanTest(unittest.TestCase):
    def setUp(self):
        self.current = {UNIT_FILE: (0o644, b"[Unit]\n"), NORMAL: (0o444, b"old normal\n"),
                        OLD: (0o644, b"old late override\n")}

    def test_candidate_wins_and_old_override_remains_in_rollback(self):
        out = plan_unit_configuration(self.current, approved_dropin=NEW, stage=STAGE)
        self.assertEqual(out["rollback"], self.current)
        self.assertEqual(out["candidate"][OLD], self.current[OLD])
        self.assertEqual(out["candidate"][max(out["candidate"])],
                         (0o444, NEW.rstrip() + b"\n\n[Service]\nRestart=no\n"))
        self.assertNotEqual(out["prior_configuration_sha256"], out["target_configuration_sha256"])

    def test_foreign_or_later_file_is_not_dropped(self):
        for path in (DROPINS + "/zzz-outside.conf", "/run/systemd/system/other.conf", FINAL):
            with self.assertRaises(ValueError):
                plan_unit_configuration({**self.current, path: (0o644, b"extra")},
                                        approved_dropin=NEW, stage=STAGE)

    def test_candidate_differs_from_the_pinned_entrypoint(self):
        with self.assertRaisesRegex(ValueError, "entrypoint"):
            plan_unit_configuration(self.current, approved_dropin=NEW.replace(b" -I ", b" "),
                                    stage=STAGE)

    def test_carry_existing_checkpoint_override_only_by_exact_preimage(self):
        from hashlib import sha256
        raw = b"previous known checkpoint override"
        live = self.current | {FINAL: (0o444, raw)}
        with self.assertRaises(ValueError):
            plan_unit_configuration(live, approved_dropin=NEW, stage=STAGE)
        accepted = plan_unit_configuration(live, approved_dropin=NEW, stage=STAGE,
                                           owned_final_sha256=sha256(raw).hexdigest())
        self.assertEqual(accepted["rollback"][FINAL], (0o444, raw))
