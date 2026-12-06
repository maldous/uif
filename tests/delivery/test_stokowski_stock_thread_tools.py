"""Qualify closed, read-only stock tool evidence on the exact loaded thread."""
import asyncio
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, call

from test_stokowski_native_stock_permissions import FixtureRPC, _BINARY, _BUILD

from uif.stokowski_stock_thread_tools import (
    StockThreadToolEvidence, StockThreadToolPolicy, read_stock_thread_tools,
)


_THREAD = "00000000-0000-0000-0000-000000000001"
_WORKSPACE = "/prepared/workspace"
_POLICY = StockThreadToolPolicy(frozenset({"hooks", "plugins"}))


def _thread(**updates):
    return {"thread": {"id": _THREAD, "cwd": _WORKSPACE, "ephemeral": True, **updates}}


def _page(*items, cursor=None):
    return {"data": [{"name": name, "enabled": enabled} for name, enabled in items], "nextCursor": cursor}


def _hooks(**updates):
    return {"data": [{"cwd": _WORKSPACE, "errors": [], "warnings": [], "hooks": [], **updates}]}


class StockThreadToolsTests(IsolatedAsyncioTestCase):
    def test_policy_requires_supported_issuer_selection(self):
        self.assertEqual(_POLICY.thread_overrides(), {"features.hooks": False, "features.plugins": False})
        self.assertEqual(StockThreadToolPolicy(frozenset()).thread_overrides(), {"features.hooks": False})
        for value in ({"hooks"}, frozenset({"shell_tool"}), frozenset({None})):
            with self.subTest(value=value), self.assertRaises(ValueError):
                StockThreadToolPolicy(value)

    async def observe(self, *replies):
        rpc = AsyncMock()
        rpc.request.side_effect = replies
        evidence = await read_stock_thread_tools(rpc, thread_id=_THREAD, workspace=_WORKSPACE, policy=_POLICY)
        return evidence, rpc.request.await_args_list

    async def test_reads_complete_pages_and_closes_hook_metadata(self):
        result, requests = await self.observe(
            _thread(), _page(("hooks", False), ("shell_tool", True), cursor="opaque"),
            _page(("plugins", False)), _hooks(hooks=[{"enabled": False, "sourcePath": "/private"}]),
        )
        self.assertEqual(result, StockThreadToolEvidence(_THREAD, _WORKSPACE, _POLICY.disabled_features, 1))
        self.assertEqual(requests, [
            call("thread/read", {"threadId": _THREAD, "includeTurns": False}),
            call("experimentalFeature/list", {"threadId": _THREAD, "limit": 200}),
            call("experimentalFeature/list", {"threadId": _THREAD, "limit": 200, "cursor": "opaque"}),
            call("hooks/list", {"threadId": _THREAD}),
        ])

    async def test_refuses_wrong_or_lost_thread(self):
        for reply in (_thread(id="unknown"), _thread(cwd="/other"), _thread(ephemeral=False), {}):
            with self.subTest(reply=reply), self.assertRaisesRegex(ValueError, "scope"):
                await self.observe(reply)
        with self.assertRaises(TimeoutError):
            await self.observe(_thread(), TimeoutError())

    async def test_refuses_enabled_missing_duplicate_or_partial_feature_inventory(self):
        for pages in (
            [_page(("hooks", False))],
            [_page(("hooks", False), ("plugins", True))],
            [_page(("hooks", False), ("plugins", 0))],
            [_page(("hooks", False), cursor="a"), _page(("hooks", False))],
            [_page(("hooks", False), cursor="a"), _page(("plugins", False), cursor="a")],
            [_page(("hooks", False), ("plugins", False), cursor="a"),
             _page(cursor="b"), _page(cursor="c"), _page(cursor="d")],
        ):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                await self.observe(_thread(), *pages)

    async def test_refuses_unknown_enabled_or_unreliable_hook_inventory(self):
        for hooks in (
            _hooks(cwd="/other"), _hooks(errors=[{}]), _hooks(warnings=[{}]),
            _hooks(hooks=[{}]), _hooks(hooks=[{"enabled": True}]), {"data": []},
        ):
            with self.subTest(hooks=hooks), self.assertRaisesRegex(ValueError, "hook"):
                await self.observe(_thread(), _page(("hooks", False), ("plugins", False)), hooks)


@skipUnless(_BINARY, "requires pinned installed Foo Codex fixture")
class InstalledStockThreadToolsTests(IsolatedAsyncioTestCase):
    async def test_distinct_ephemeral_threads_do_not_share_tool_evidence(self):
        with open(_BINARY, "rb") as executable:
            self.assertEqual(hashlib.file_digest(executable, "sha256").hexdigest(), _BUILD)
        root = Path(self.enterContext(TemporaryDirectory(dir="/var/tmp")))
        home, first, second = (root / name for name in ("profile", "first", "second"))
        for path in (home, first, second):
            path.mkdir(mode=0o700)
        (home / "config.toml").write_text(
            'approval_policy="never"\nsandbox_mode="read-only"\n'
            '[permissions.uif-stock-writer.filesystem]\n":root"="read"\n'
            '":workspace_roots"="write"\n' + json.dumps(str(home)) + '="deny"\n'
        )
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/unshare", "-Urn", _BINARY, "app-server", "--strict-config", "--listen", "stdio://",
            cwd=first, env={"PATH": "/usr/bin:/bin", "HOME": str(home), "CODEX_HOME": str(home)},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            rpc = FixtureRPC(process)
            await rpc.request("initialize", {"clientInfo": {"name": "uif-tool-fixture", "version": "1"},
                                             "capabilities": {"experimentalApi": True}})
            await rpc.send({"method": "initialized"})
            policy = StockThreadToolPolicy(frozenset({
                "hooks", "plugins", "in_app_browser", "browser_use", "browser_use_external",
                "computer_use", "remote_plugin", "image_generation",
            }))
            thread_ids = []
            for workspace, overrides in ((first, policy.thread_overrides()), (second, {})):
                reply = await rpc.request("thread/start", {
                    "model": "gpt-6.2-sol", "modelProvider": "openai", "cwd": str(workspace),
                    "approvalPolicy": "never", "permissions": "uif-stock-writer",
                    "runtimeWorkspaceRoots": [str(workspace)], "ephemeral": True,
                    "config": overrides,
                })
                self.assertEqual(reply["thread"]["turns"], [])
                thread_ids.append(reply["thread"]["id"])
            self.assertNotEqual(*thread_ids)
            first_id, second_id = thread_ids
            evidence = await read_stock_thread_tools(rpc, thread_id=first_id, workspace=str(first), policy=policy)
            self.assertEqual(evidence, StockThreadToolEvidence(first_id, str(first), policy.disabled_features, 0))
            with self.assertRaisesRegex(ValueError, "not disabled"):
                await read_stock_thread_tools(rpc, thread_id=second_id, workspace=str(second), policy=policy)
            with self.assertRaisesRegex(ValueError, "scope changed"):
                await read_stock_thread_tools(rpc, thread_id=first_id, workspace=str(second), policy=policy)
            self.assertFalse((home / "auth.json").exists())
        finally:
            if process.returncode is None:
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 2)
            except TimeoutError:
                process.kill()
                await process.wait()
