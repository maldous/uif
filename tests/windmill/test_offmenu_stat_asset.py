"""Synthetic descriptors only. Never open the user's retained repository."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[2] / 'tools/windmill/offmenu_stat_asset.py'
spec = importlib.util.spec_from_file_location('offmenu_stat_asset_fixture', MODULE)
api = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api
spec.loader.exec_module(api)


class MetadataBoundary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name, 'synthetic-file')
        self.file.write_bytes(b'authored synthetic bytes')
        self.s = self.file.stat()
        self.pin = api.ExpectedFile(self.s.st_dev, self.s.st_ino, self.s.st_size,
                                    self.s.st_mtime_ns, self.s.st_ctime_ns)
        # Simulate the designated owner when running this suite as another uid.
        self.enterContext(patch.object(api, 'NORMAL_FOO_USER', os.getuid()))

    def handle(self, path, flags=os.O_PATH | os.O_NOFOLLOW):
        fd = os.open(path, flags)
        self.addCleanup(os.close, fd)
        return fd

    def test_live_metadata_only_and_no_body_access(self):
        fd = self.handle(self.file)
        with self.assertRaises(OSError):
            os.read(fd, 1)  # Kernel denies body access on the synthetic O_PATH FD.
        with patch('os.read', side_effect=AssertionError('body read')), \
                patch('builtins.open', side_effect=AssertionError('path open')), \
                patch('os.open', side_effect=AssertionError('path reopen')), \
                patch('os.fstat', wraps=os.fstat) as fstat:
            self.assertEqual(api.compare_open_file(fd, self.pin), 'metadata-match-only')
            fstat.assert_called_once_with(fd)

    def test_different_replaced_or_unpinned_object_is_not_a_match(self):
        fd = self.handle(self.file)
        for attr in ('device', 'inode', 'size', 'mtime_ns', 'ctime_ns'):
            with self.subTest(attr=attr):
                self.assertEqual(api.compare_open_file(fd, replace(self.pin, **{attr:getattr(self.pin,attr)+1})), 'metadata-mismatch')
        self.assertEqual(api.compare_open_file(fd, replace(self.pin,inode=True)), 'binding-refused')

    def test_no_broader_fd_directory_symlink_hardlink_or_other_owner(self):
        self.assertEqual(api.compare_open_file(self.handle(self.file,os.O_RDONLY),self.pin), 'readable-handle-refused')
        self.assertEqual(api.compare_open_file(self.handle(self.tmp.name),self.pin), 'type-owner-or-alias-refused')
        link=Path(self.tmp.name,'synthetic-link');link.symlink_to(self.file)
        self.assertEqual(api.compare_open_file(self.handle(link),self.pin), 'type-owner-or-alias-refused')
        fd=self.handle(self.file)
        os.link(self.file,Path(self.tmp.name,'synthetic-second-link'))
        self.assertEqual(api.compare_open_file(fd,self.pin), 'type-owner-or-alias-refused')

    def test_real_and_effective_identity_required_before_descriptor_operation(self):
        fd=self.handle(self.file)
        for get_id in ('getuid','geteuid'):
            with patch.object(api.os,get_id,return_value=api.NORMAL_FOO_USER+1), patch('os.fstat',side_effect=AssertionError('unexpected read')):
                self.assertEqual(api.compare_open_file(fd,self.pin),'worker-identity-refused')
        with patch.object(api.os,'fstat',return_value=type('OtherFile',(),{'st_mode':self.s.st_mode,'st_uid':api.NORMAL_FOO_USER+1,'st_nlink':1})()):
            self.assertEqual(api.compare_open_file(fd,self.pin),'type-owner-or-alias-refused')
