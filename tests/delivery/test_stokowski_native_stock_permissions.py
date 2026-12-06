"""No-turn qualification with the installed stock writer and a disposable home."""
import asyncio
import hashlib
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless

from uif.stokowski_stock_thread_tools import (
    StockThreadToolPolicy, _read_thread_features, verify_stock_start_requirements,
)
from uif.stokowski_native_stock_author import _start_writer_thread, _writer_policy_version


_BINARY = os.environ.get("UIF_STOCK_CODEX_PERMISSION_FIXTURE")
_BUILD = "b76a027d6b210f9a8da7aaf321dd235c700f0ef7a794d4a5314b9af6c134f0f0"


class FixtureRPC:
    def __init__(self, process):
        self.process = process
        self.next_id = 0

    async def send(self, message):
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        await self.process.stdin.drain()

    async def request(self, method, params):
        self.next_id += 1
        await self.send({"id": self.next_id, "method": method, "params": params})
        while True:
            line = await asyncio.wait_for(self.process.stdout.readline(), 10)
            reply = json.loads(line)
            if reply.get("id") == self.next_id:
                return reply["result"]


@skipUnless(_BINARY, "requires pinned installed Foo Codex fixture")
class InstalledWriterPermissions(IsolatedAsyncioTestCase):
    async def test_native_thread_and_disposable_command_use_enrolled_workspace_profile(self):
        with open(_BINARY, "rb") as executable:
            self.assertEqual(hashlib.file_digest(executable, "sha256").hexdigest(), _BUILD)
        root = Path(self.enterContext(TemporaryDirectory(dir="/var/tmp")))
        home, checkout, sibling = (root / name for name in ("profile", "checkout", "sibling"))
        for path in (home, checkout, sibling):
            path.mkdir(mode=0o700)
            (path / "marker").touch(mode=0o600)
        subprocess.run(["git", "init", "-q", "--template=", str(checkout)], check=True,
                       env={"HOME": str(home), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1"})
        (checkout / ".codex").mkdir()
        (checkout / ".codex/config.toml").write_text("[features]\nsleep_tool=true\n")
        (home / "config.toml").write_text(
            'approval_policy="never"\nsandbox_mode="read-only"\n'
            '[features]\nsleep_tool=false\n'
            '[permissions.uif-stock-writer.filesystem]\n":root"="read"\n'
            '":workspace_roots"="write"\n' + json.dumps(str(home)) + '="deny"\n'
        )
        env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "CODEX_HOME": str(home),
               "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}
        process = await asyncio.create_subprocess_exec(
            _BINARY, "app-server", "--strict-config", "--listen", "stdio://",
            cwd=checkout, env=env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            rpc = FixtureRPC(process)
            await rpc.request("initialize", {"clientInfo": {"name": "uif-fixture", "version": "1"},
                                             "capabilities": {"experimentalApi": True}})
            await rpc.send({"method": "initialized"})
            version = await _writer_policy_version(rpc, str(checkout), home)
            home_bytes = (home / "config.toml").read_bytes()
            policy = StockThreadToolPolicy(frozenset({"hooks"}))
            await verify_stock_start_requirements(rpc, policy)
            thread_id = await _start_writer_thread(rpc, str(checkout), "gpt-6.2-sol", policy)
            features = await _read_thread_features(rpc, thread_id)
            self.assertIs(features["sleep_tool"], False)
            self.assertEqual((home / "config.toml").read_bytes(), home_bytes)
            # command/exec is a separate no-turn exercise of the same named profile.
            result = await rpc.request("command/exec", {
                "cwd": str(checkout), "permissionProfile": "uif-stock-writer",
                "command": ["/usr/bin/python3", "-I", "-c",
                            "import os,sys; print(os.access('marker',os.W_OK),"
                            "os.access(sys.argv[1],os.W_OK),os.access(sys.argv[2],os.R_OK))",
                            str(sibling / "marker"), str(home / "marker")],
            })
            self.assertEqual((result["exitCode"], result["stdout"].strip()), (0, "True False False"))
            self.assertEqual(await _writer_policy_version(rpc, str(checkout), home), version)
        finally:
            if process.returncode is None:
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 2)
            except TimeoutError:
                process.kill()
                await process.wait()
