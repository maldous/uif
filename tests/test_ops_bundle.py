import hashlib
import importlib.util
import os
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from uif import ops_bundle

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "operations_bundle_tool", ROOT / "tools" / "operations" / "bundle.py"
)
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)

REV = "a" * 40


class BundleTests(unittest.TestCase):
    def setUp(self):
        try:
            ops_bundle.check_platform()
        except ValueError as exc:
            self.skipTest(str(exc))
        slot = TemporaryDirectory()
        self.addCleanup(slot.cleanup)
        self.root = Path(slot.name)
        self.assets = self.root / "dist"
        (self.assets / "assets").mkdir(parents=True)
        (self.assets / "index.html").write_text(
            '<meta name="uif-operations-private" content="1">'
        )
        (self.assets / "assets" / "index-abcd1234.js").write_text("export default 1;")

    def make_zip(self, name="ops.zip", revision=REV):
        def dependencies(_wheelhouse, site):
            package = site / "dotted" / "package"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("VALUE = 1\n")

        archive = self.root / name
        with patch.object(tool, "_dependencies", dependencies):
            digest = tool.build(archive, revision, self.assets, self.root)
        return archive, digest

    def test_deterministic_install_and_rollback(self):
        first, digest = self.make_zip()
        duplicate, duplicate_digest = self.make_zip("copy.zip")
        self.assertEqual(digest, duplicate_digest)
        self.assertEqual(first.read_bytes(), duplicate.read_bytes())

        previous = self.root / "previous"
        tool.install(first, previous, REV, digest)
        paths = list(sys.path)
        site, assets = ops_bundle.verify(previous, REV, digest)
        self.assertEqual(paths, sys.path)
        self.assertEqual(site, previous / "site-packages")
        self.assertEqual(assets, previous / "assets")

        with self.assertRaises(FileExistsError):
            tool.install(first, previous, REV, digest)
        wrong = self.root / "wrong"
        with self.assertRaises(ValueError):
            tool.install(first, wrong, "b" * 40, digest)
        self.assertFalse(wrong.exists())
        self.assertEqual((site, assets), ops_bundle.verify(previous, REV, digest))

    def test_verify_rejects_modified_missing_extra_and_linked_files(self):
        archive, digest = self.make_zip()
        directory = self.root / "installed"
        tool.install(archive, directory, REV, digest)
        asset = directory / "assets" / "index.html"
        good_html = asset.read_bytes()

        asset.chmod(0o600)
        asset.write_bytes(b"x" * len(good_html))
        with self.assertRaises(ValueError):
            ops_bundle.verify(directory, REV, digest)
        asset.unlink()
        with self.assertRaises(ValueError):
            ops_bundle.verify(directory, REV, digest)
        asset.write_bytes(good_html)
        asset.chmod(0o400)
        unexpected = directory / "extra"
        unexpected.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            ops_bundle.verify(directory, REV, digest)
        unexpected.rmdir()

        copy = self.root / "linked"
        os.link(asset, copy)
        with self.assertRaises(ValueError):
            ops_bundle.verify(directory, REV, digest)
        asset.unlink()
        asset.symlink_to(copy)
        with self.assertRaises(ValueError):
            ops_bundle.verify(directory, REV, digest)

    def test_manifest_and_directories_must_be_private(self):
        archive, digest = self.make_zip()
        directory = self.root / "installed"
        tool.install(archive, directory, REV, digest)
        manifest = directory / ops_bundle.MANIFEST
        for path, invalid, restore in (
            (directory, 0o755, 0o700),
            (directory / "site-packages" / "dotted", 0o750, 0o700),
            (manifest, 0o644, 0o400),
        ):
            with self.subTest(path=path):
                path.chmod(invalid)
                with self.assertRaises(ValueError):
                    ops_bundle.verify(directory, REV, digest)
                path.chmod(restore)
        with self.assertRaises(ValueError):
            ops_bundle.verify(directory, REV, "b" * 64)
        self.assertEqual(hashlib.sha256(manifest.read_bytes()).hexdigest(), digest)

    def test_archive_tamper_and_traversal_preserve_previous_install(self):
        archive, digest = self.make_zip()
        previous = self.root / "previous"
        tool.install(archive, previous, REV, digest)
        bad = self.root / "bad.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(bad, "x") as target:
            for entry in source.infolist():
                data = source.read(entry)
                if entry.filename == "assets/index.html":
                    data = b"x" * len(data)
                target.writestr(entry, data)
        bad.chmod(0o600)
        attempted = self.root / "attempted"
        with self.assertRaises(ValueError):
            tool.install(bad, attempted, REV, digest)
        self.assertFalse(attempted.exists())

        with zipfile.ZipFile(bad, "a") as target:
            entry = zipfile.ZipInfo("../escape")
            entry.create_system = 3
            entry.external_attr = 0o100400 << 16
            target.writestr(entry, b"escape")
        with self.assertRaises(ValueError):
            tool.install(bad, attempted, REV, digest)
        self.assertFalse(attempted.exists())
        self.assertFalse((self.root / "escape").exists())
        ops_bundle.verify(previous, REV, digest)

    def test_build_rejects_public_or_non_asset_input(self):
        (self.assets / "index.html").write_text("<title>Public</title>")
        with self.assertRaises(ValueError):
            self.make_zip()
        self.assertFalse((self.root / "ops.zip").exists())
        (self.assets / "index.html").write_text('<meta name="uif-operations-private">')
        (self.assets / "assets" / "index-abcd1234.js.map").write_text("{}")
        with self.assertRaises(ValueError):
            self.make_zip()
        self.assertFalse((self.root / "ops.zip").exists())


if __name__ == "__main__":
    unittest.main()
