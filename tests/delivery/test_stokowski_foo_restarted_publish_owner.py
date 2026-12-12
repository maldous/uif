import asyncio
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_restarted_publish_readback as fixture_module
from uif.handoff_store import Hold, wire
import uif.stokowski_foo_restarted_publish_owner as mod


class RestartedOwnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f = fixture_module.ReadbackTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f = f
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.directory / "workspace"
        self.workspace.mkdir()
        self.journal = self.workspace / ".stokowski"
        self.journal.mkdir()
        self.leaf = self.journal / "settlement.json"
        self.leaf.write_bytes(wire(f.record))
        info = self.workspace.stat()
        self.identity = (info.st_dev, info.st_ino)

    def test_reads_exact_settlement_without_modifying_it(self):
        expected = self.leaf.read_bytes()
        self.assertEqual(mod.read_restarted_publish_settlement(self.workspace, self.identity, os.geteuid()), expected)
        self.assertEqual(sha256(self.leaf.read_bytes()).hexdigest(), self.f.expected.checkpoint_sha256)

    def test_refuses_wrong_inode_or_symlink(self):
        with self.assertRaises(Hold):
            mod.read_restarted_publish_settlement(self.workspace, (0, 0), os.geteuid())
        saved = self.directory / "redirect.json"
        self.leaf.rename(saved)
        self.leaf.symlink_to(saved)
        with self.assertRaises(OSError):
            mod.read_restarted_publish_settlement(self.workspace, self.identity, os.geteuid())

    async def test_registered_owner_adapter_refuses_cold_map_without_restoring(self):
        f = self.f
        attempt = NS(state_name="publish", settlement_record=f.record)
        owner = NS(project_name="UIF", running={f.expected.issue_id: attempt})
        broker = Mock()
        broker._owner.return_value = (owner, asyncio.get_running_loop())
        composition = NS(ordinary_native_broker=lambda: broker)
        with patch.object(mod, "bind_restarted_publish_ingress", side_effect=lambda **kw: kw["read_verified"]),              patch.object(mod, "current_verified_delivery", return_value=None),              patch.object(mod, "read_restarted_publish_settlement") as read:
            verify = mod.bind_foo_restarted_publish_owner(composition=composition,
                native_uid=1000, installation_sha256="a"*64, installer_uid=0,
                observe_native=f.native, observe_installer=Mock(return_value=f.old))
            with self.assertRaisesRegex(Hold, "continuation_absent"):
                await asyncio.to_thread(verify, f.expected)
            read.assert_not_called()

    async def test_registered_owner_compares_in_memory_state_after_verified_read(self):
        f = self.f
        from datetime import datetime, timezone
        attempt = NS(state_name="publish", settlement_record=f.record)
        owner = NS(project_name="UIF", running={f.expected.issue_id: attempt})
        broker = Mock()
        broker._owner.return_value = (owner, asyncio.get_running_loop())
        composition = NS(ordinary_native_broker=lambda: broker,
                         remote=NS(clock=lambda: datetime.fromtimestamp(f.clock.return_value, timezone.utc)))
        with patch.object(mod, "bind_restarted_publish_ingress", side_effect=lambda **kw: kw["read_verified"]),              patch.object(mod, "current_verified_delivery", return_value=(f.proof,f.claim)),              patch.object(mod, "read_restarted_publish_settlement", return_value=wire(f.record)):
            verify = mod.bind_foo_restarted_publish_owner(composition=composition,
                native_uid=1000, installation_sha256="a"*64, installer_uid=0,
                observe_native=f.native, observe_installer=Mock(return_value=f.old))
            self.assertEqual(await asyncio.to_thread(verify, f.expected),f.claim)
            attempt.settlement_record = {**f.record,"status":"drift"}
            with self.assertRaisesRegex(Hold,"owner_changed"):
                await asyncio.to_thread(verify, f.expected)
