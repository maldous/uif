import asyncio
from dataclasses import replace
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from uif import stokowski_stock_launch_boundary as launch
from uif.stokowski_native_author_receipt import PreparedAuthorWorkspace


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


class StockWriterIsolationTests(IsolatedAsyncioTestCase):
    async def test_real_peer_cwd_requires_matching_policy_and_current_directory(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        release = StockWriterLaunchBoundaryTests.release
        self.enterContext(patch.object(launch, "_RELEASE_ROOT", root))
        cwd = launch.stock_writer_launch_directory(release)
        cwd.mkdir(parents=True)
        self.enterContext(patch.object(launch, "verify_stock_writer_launch_directory", return_value=cwd))
        workspace = root / "workspace"
        workspace.mkdir()
        info = workspace.stat()
        prepared = PreparedAuthorWorkspace(workspace, (info.st_dev, info.st_ino),
                                            None, None, None, "", (), 4096, True, True)
        sock_path = root / "fixture.sock"
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-S", "-B", "-c",
            "import socket, sys\n"
            "with socket.socket(socket.AF_UNIX) as listener:\n"
            "    listener.bind(sys.argv[1]); listener.listen()\n"
            "    print('ready', flush=True); sys.stdin.buffer.read()\n",
            str(sock_path), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )

        async def stop():
            if process.returncode is None:
                process.stdin.close()
                await asyncio.wait_for(process.wait(), 5)

        self.addAsyncCleanup(stop)
        self.assertEqual(await asyncio.wait_for(process.stdout.readline(), 5), b"ready\n")
        with socket.socket(socket.AF_UNIX) as connection:
            connection.connect(str(sock_path))
            peer, uid, _gid = struct.unpack("iII", connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
            ))
        self.assertEqual((peer, uid), (process.pid, os.getuid()))
        main_pid = peer
        policy = AsyncMock(return_value=True)
        isolated = launch.bind_stock_writer_isolation(release, owner_pid=lambda: main_pid,
                                                       verify_enrolled_policy=policy)
        self.assertTrue(await isolated(prepared, peer))
        policy.assert_awaited_once_with(prepared, peer)

        policy.reset_mock()
        main_pid = peer + 1
        self.assertFalse(await isolated(prepared, peer))
        main_pid = peer
        self.assertFalse(await isolated(replace(prepared, directory=(0, 0)), peer))
        policy.assert_not_awaited()
        policy.return_value = False
        self.assertFalse(await isolated(prepared, peer))

        async def replace_cwd(*_args):
            retired = cwd.with_name("old-cwd")
            cwd.rename(retired)
            cwd.mkdir()
            return True

        policy.side_effect = replace_cwd
        self.assertFalse(await isolated(prepared, peer))
        policy.reset_mock()
        self.assertFalse(await isolated(prepared, peer))
        cwd.with_name("old-cwd").rmdir()
        self.assertFalse(await isolated(prepared, peer))
        policy.assert_not_awaited()
