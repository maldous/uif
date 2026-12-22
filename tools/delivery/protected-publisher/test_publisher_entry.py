import unittest

from publisher_entry import native_actor

BASE = "/user.slice/user-1000.slice/user@1000.service/app.slice/"


class TestNativePublisherEntry(unittest.TestCase):
    def test_exact_issue_unit_and_distribution_recovery(self):
        self.assertEqual(native_actor("0::"+BASE+"uif-publish@UIF-9.service\n",1000,"UIF-9"),
                         "uif-publish@UIF-9.service")
        self.assertEqual(native_actor("0::"+BASE+"app-uif-publish.slice/uif-publish@UIF-9.service\n",
                                      1000,"UIF-9"),"uif-publish@UIF-9.service")
        self.assertEqual(native_actor("0::"+BASE+"uif-publisher-recovery.service\n",1000,recovery=True),
                         "uif-publisher-recovery.service")

    def test_unrelated_stale_or_ambiguous_identity_is_not_authority(self):
        for suffix in ("uif-document.service","uif-publish@UIF-8.service",
                       "attacker.service/uif-publish@UIF-9.service",
                       "uif-publish@UIF-9.service/shell.scope","uif-publisher-recovery.service"):
            with self.subTest(suffix=suffix),self.assertRaises(RuntimeError):
                native_actor("0::"+BASE+suffix+"\n",1000,"UIF-9")
        with self.assertRaises(RuntimeError):
            native_actor("0::"+BASE+"uif-publish@UIF-9.service\n",1001,"UIF-9")
        with self.assertRaises(RuntimeError):
            native_actor("0::"+BASE+"uif-publisher-recovery.service\n",1000,"UIF-9",recovery=True)
