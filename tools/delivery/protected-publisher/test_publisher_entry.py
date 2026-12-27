import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import publisher_entry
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

    def test_local_validation_modules_are_custody_checked_without_effect(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            installed = home / ".local/share/uif/stock-1348/publish-next"
            installed.mkdir(parents=True)
            names = ("offmenu_local_review.py", "offmenu_local_runner.py",
                     "offmenu_local_source.py", "offmenu_local_validation.py",
                     "unknown_adapter.py", "unknown-bridge.mjs", "unknown-policy.json")
            for name in names:
                (installed / name).write_text("fixture\n")
            checked = []
            check = publisher_entry.private_owned
            def reject_link(path, uid, **kwargs):
                if path.name == "new_adapter.py":
                    check(path, uid, **kwargs)
            class Authority:
                def __init__(self, *_): pass
            class Receiver:
                def __init__(self, *_a, **_kw): pass
            fake = {"Authority": Authority, "EnrolledInvocationReceiver": Receiver}
            with patch.object(publisher_entry.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(home))), \
                 patch.object(publisher_entry, "native_actor", return_value="uif-publish@UIF-9.service"), \
                 patch.object(publisher_entry, "private_owned", side_effect=lambda path, *_a, **_kw: checked.append(Path(path).name)), \
                 patch.object(publisher_entry.runpy, "run_path", return_value=fake):
                receiver = publisher_entry.enrolled_receiver(installed, "UIF-9")
                with patch.object(publisher_entry, "private_owned", side_effect=reject_link), \
                     patch.object(publisher_entry.runpy, "run_path") as loader:
                    (installed / "new_adapter.py").symlink_to("missing.py")
                    with self.assertRaises(RuntimeError):
                        publisher_entry.enrolled_receiver(installed, "UIF-9")
                    loader.assert_not_called()
            self.assertIsInstance(receiver, Receiver)
            self.assertTrue(set(names) <= set(checked))
            self.assertFalse((installed / "pr-receipts").exists())
