from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_stock_launch_boundary as launch


class StockWriterLaunchBoundaryTests(TestCase):
    release = "uif1359-stock-writer-3d8cc41"

    def test_dropin_changes_only_the_fixed_launch_directory(self):
        self.assertEqual(
            launch.render_stock_writer_launch_dropin(self.release),
            b"[Service]\nWorkingDirectory=/opt/uif-stokowski/"
            b"uif1359-stock-writer-3d8cc41/stock-writer-cwd\n",
        )
        for invalid in ("../uif1359-stock", "uif1359-stock%p", "uif1359-stock\nUser=root", "uif1359-a b"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                launch.render_stock_writer_launch_dropin(invalid)

    def test_layout_refuses_mutable_ancestry_and_unexpected_metadata(self):
        with TemporaryDirectory() as temp, patch.object(launch, "_RELEASE_ROOT", Path(temp)):
            cwd = launch.stock_writer_launch_directory(self.release)
            cwd.mkdir(parents=True)
            for name in (".agents", ".aws", ".codex", ".git"):
                (cwd / name).mkdir()
            lstat = Path.lstat
            mutable = set()

            def fixture_stat(path):
                mode = lstat(path).st_mode
                permissions = 0o777 if path in mutable else 0o555
                return SimpleNamespace(st_mode=stat.S_IFMT(mode) | permissions, st_uid=0, st_gid=0)

            with patch.object(Path, "lstat", fixture_stat):
                self.assertEqual(launch.verify_stock_writer_launch_directory(self.release), cwd)
                mutable.add(cwd.parent)
                with self.assertRaisesRegex(ValueError, "unprotected ancestor"):
                    launch.verify_stock_writer_launch_directory(self.release)
                mutable.clear()
                (cwd / ".git" / "config").touch()
                with self.assertRaisesRegex(ValueError, "metadata must be empty"):
                    launch.verify_stock_writer_launch_directory(self.release)
                (cwd / ".git" / "config").unlink()
                (cwd / ".git").rmdir()
                (cwd / ".git").symlink_to(cwd / ".aws", target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "root-owned and read-only"):
                    launch.verify_stock_writer_launch_directory(self.release)
