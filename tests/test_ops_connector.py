import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from uif.engine import Hold
from uif.ops_connector import dependency_digest, load


class ConnectorTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pin = self.root / "pin"
        self.deps = dependency_digest({"site-packages/sdk.py": "sdk"})
        self.data = b"API_VERSION = 1\n"
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.source = self.root / self.sha / "connector.py"
        self.source.parent.mkdir(mode=0o700)
        self.source.write_bytes(self.data)
        self.source.chmod(0o400)
        self.record = dict(
            api=1, revision="c" * 40, sha256=self.sha, dependencies=self.deps
        )
        self.pin.write_text(json.dumps(self.record))
        self.pin.chmod(0o600)

    def test_checked_buffer(self):
        record, module = load(self.pin, self.root, self.deps)
        self.assertEqual(record, self.record)
        self.assertEqual(module.API_VERSION, 1)
        self.assertEqual(
            module.__loader__.get_code(module.__name__).co_filename, str(self.source)
        )

    def test_integrity(self):
        with self.assertRaises(Hold):
            load(self.pin, self.root, "wrong")
        self.source.chmod(0o600)
        self.source.write_bytes(b"raise AssertionError()")
        with self.assertRaises(Hold):
            load(self.pin, self.root, self.deps)
        self.source.unlink()
        self.source.symlink_to(self.pin)
        with self.assertRaises(OSError):
            load(self.pin, self.root, self.deps)

    def test_closed_pin(self):
        for change in (
            dict(api=True),
            dict(api=2),
            dict(path="/tmp"),
            dict(sha256="../other"),
            dict(revision="main"),
        ):
            self.pin.write_text(json.dumps(self.record | change))
            with self.assertRaises(Hold):
                load(self.pin, self.root, self.deps)

    def test_asset_change(self):
        self.assertEqual(
            self.deps,
            dependency_digest(
                {"site-packages/sdk.py": "sdk", "assets/index.html": "changed"}
            ),
        )
        self.assertNotEqual(
            self.deps, dependency_digest({"site-packages/sdk.py": "changed"})
        )
