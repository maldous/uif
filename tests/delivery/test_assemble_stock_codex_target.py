"""Synthetic checks for the stock Codex candidate assembler; no owner inputs."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).parents[2] / 'tools/delivery'))
import assemble_stock_codex_target as target


def sample_zip(name='stock/__init__.py', record=True):
    data = BytesIO()
    with ZipFile(data, 'w') as archive:
        archive.writestr(name, b'fixture')
        if record:
            archive.writestr('stock-1.dist-info/RECORD', b'fixture record')
    return data.getvalue()


class StockCandidateAssemblyTest(unittest.TestCase):
    def test_wheel_uses_one_pinned_snapshot(self):
        raw = sample_zip()
        filepath = Mock()
        filepath.read_bytes.side_effect = (raw, sample_zip('unexpected/__init__.py'))
        actual = target.wheel_members(filepath, sha256(raw).hexdigest(), 'stock', 'stock-1.dist-info')
        self.assertEqual(actual[target.SITE_ROOT + 'stock/__init__.py'], (b'fixture', 0o444))
        filepath.read_bytes.assert_called_once_with()

    def test_wrong_pin_or_unexpected_archive_member_refuses(self):
        filepath = Mock()
        raw = sample_zip('unexpected/__init__.py')
        filepath.read_bytes.return_value = raw
        with self.assertRaisesRegex(ValueError, 'retained pin'):
            target.wheel_members(filepath, '0' * 64, 'stock', 'stock-1.dist-info')
        with self.assertRaisesRegex(ValueError, 'Unexpected member'):
            target.wheel_members(filepath, sha256(raw).hexdigest(), 'stock', 'stock-1.dist-info')

    def test_missing_record_refuses(self):
        raw = sample_zip(record=False)
        filepath = Mock()
        filepath.read_bytes.return_value = raw
        with self.assertRaisesRegex(ValueError, 'Missing wheel record'):
            target.wheel_members(filepath, sha256(raw).hexdigest(), 'stock', 'stock-1.dist-info')

    def test_only_the_unfilled_template_is_tracked(self):
        path = Path(__file__).parents[2] / 'docs/examples/managed_codex_owner.py'
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), target.OWNER_TEMPLATE_PIN)
