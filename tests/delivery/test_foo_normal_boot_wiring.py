import unittest

from render_foo_normal_boot_wiring import PEERS, PROTECTED_PEERS, render
from uif.stokowski_author_scope_amendment import amendment_reconstruction
from uif.stokowski_retained_author_result import retained_reconstruction


class FooNormalBootWiringTest(unittest.TestCase):
    def test_static_peers_are_started_by_the_normal_role_dependencies(self):
        unit = b"[Unit]\nDescription=socket\n[Socket]\nSocketMode=0660\n"
        rows = render(dict.fromkeys(PROTECTED_PEERS, unit), 789)
        native = rows["etc/systemd/system/stokowski-foo.service.d/zzzz-normal-peer-sockets.conf"]
        self.assertEqual(native, ("[Unit]\nWants=" + " ".join(PEERS) + "\nAfter=" +
                                  " ".join(PEERS) + "\n").encode())
        control = rows["etc/systemd/system/uif1348-control.service.d/70-normal-peer-sockets.conf"]
        self.assertIn(b"Wants=uif-normal-admission-publisher.socket\n", control)
        tmp = rows["etc/tmpfiles.d/uif-normal-owner-sockets.conf"]
        self.assertEqual(tmp.count(b"0710 0 789 -"), 2)
        for peer in PROTECTED_PEERS:
            updated = rows["etc/systemd/system/" + peer]
            self.assertIn(b"After=systemd-tmpfiles-setup.service\n", updated)
            self.assertTrue(updated.endswith(b"[Socket]\nSocketMode=0660\n"))

    def test_invalid_boot_inputs_refuse_before_render(self):
        with self.assertRaises(ValueError):
            render({}, 789)
        with self.assertRaises(ValueError):
            render(dict.fromkeys(PROTECTED_PEERS, b"[Unit]\n"), 0)
        with self.assertRaises(ValueError):
            render(dict.fromkeys(PROTECTED_PEERS, b"[Socket]\n"), 789)

    def test_retained_control_recovery_helpers_are_in_the_source_closure(self):
        self.assertTrue(callable(amendment_reconstruction))
        self.assertTrue(callable(retained_reconstruction))
