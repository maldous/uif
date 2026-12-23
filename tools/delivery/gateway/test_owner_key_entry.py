import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("owner_entry", Path(__file__).with_name("owner_key_entry.py"))
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)

class OwnerEntryFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="uif-key-sterile-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)

    def test_exact_private_create_and_no_overwrite(self):
        key = "synthetic-fixture-not-a-provider-key"
        file = entry.write_new(self.root, "xkiro", key)
        info = file.stat()
        self.assertEqual(info.st_uid, os.geteuid())
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o400)
        self.assertEqual(info.st_nlink, 1)
        self.assertEqual(file.read_text(), key+"\n")  # synthetic fixture only
        with self.assertRaises(FileExistsError):
            entry.write_new(self.root, "xkiro", "another-synthetic-fixture")
        self.assertEqual(file.read_text(), key+"\n")

    def test_refuse_unapproved_invalid_and_symlink(self):
        for provider,key in [("other", "synthetic-fixture-not-a-key"), ("requesty","bad")]:
            with self.assertRaises(ValueError):
                entry.write_new(self.root, provider, key)
        self.assertEqual(list(self.root.iterdir()), [])
        target = self.root / "elsewhere"
        target.write_text("sentinel")
        (self.root / "requesty-delivery").symlink_to(target)
        with self.assertRaises(FileExistsError):
            entry.write_new(self.root, "requesty", "synthetic-fixture")
        self.assertEqual(target.read_text(),"sentinel")

    def test_exact_new_direct_owner_scope(self):
        for provider in ("groq", "zai", "bazaarlink"):
            file = entry.write_new(self.root, provider, "synthetic-new-provider-not-real")
            self.assertEqual(stat.S_IMODE(file.stat().st_mode),0o400)
            self.assertEqual(file.stat().st_nlink,1)
            with self.assertRaises(FileExistsError):
                entry.write_new(self.root,provider,"another-not-real-provider-key")
        with self.assertRaises(ValueError):
            entry.write_new(self.root,"zhipu","synthetic-not-real")

    def test_refuse_shared_directory(self):
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            entry.write_new(self.root,"requesty","synthetic-fixture-not-a-key")

if __name__ == "__main__":
    unittest.main()
