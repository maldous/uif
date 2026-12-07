import unittest
from tools.delivery import guarded_service_upgrade as g
from tools.delivery.retarget_retained_authority import retarget_authority, validate_runtime_authority


class RetargetAuthorityTest(unittest.TestCase):
    def test_new_stage_changes_only_bound_name(self):
        old = dict(schema="uif.stokowski-remote-authority/1", unit="stokowski-foo.service",
                   stage="uif1313-normal-prior", access_credential="/etc/uif/access.json",
                   coordinator_epoch=2, route=None)
        raw = g.encode(old)
        with self.assertRaisesRegex(ValueError, "candidate stage"):
            validate_runtime_authority(raw, "uif1313-normal-next")
        changed = retarget_authority(raw, expected_pin=g.digest(raw),
                                     previous_leaf=old["stage"], target_leaf="uif1313-normal-next")
        self.assertEqual(changed, g.encode(old | {"stage": "uif1313-normal-next"}))
