from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock

from uif.handoff_store import Hold
from uif.stokowski_foo_enrolled_workspace_freeze import (
    EnrolledWriterWorkspace, WorkspaceFreezeReadback, bind_foo_enrolled_workspace_freeze,
)
from uif.stokowski_foo_normal_git_custody import NormalGitCustodyOriginal
from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt


class EnrolledFreeze(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())) / 'journal'
        workspace = Path('/workspace/UIF-1')
        self.original = NormalGitCustodyOriginal(workspace, (1,2), 'issue', 'a'*64,
            'publish', 'b'*32, 'c'*64, 'd'*64)
        self.writer = EnrolledWriterWorkspace('d'*64, workspace, (1,2), 'writer-incarnation', 41, 42, True, True)
        self.receipt = RepositoryMetadataReceipt(workspace, 1000, 'a'*64, 1, 2, 3, 4, 'b'*64, True, True, True)
        self.read_writer = AsyncMock(return_value=self.writer)
        self.read = AsyncMock(return_value=None)
        self.effect = AsyncMock()
        self.observe, self.freeze = bind_foo_enrolled_workspace_freeze(journal_root=root,
            observe_writer=self.read_writer, freeze_existing_writer=self.effect, read_barrier=self.read)

    async def test_lost_result_is_observed_without_repeating_the_freeze(self):
        self.effect.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await self.freeze(self.original)
        self.assertIsNone(await self.freeze(self.original))
        self.read.return_value = WorkspaceFreezeReadback(self.writer, True, True, 10, self.receipt)
        self.assertEqual(await self.observe(self.original), self.receipt)
        self.effect.assert_awaited_once()

    async def test_same_namespace_and_busy_writer_refuse_without_effect(self):
        self.read_writer.return_value = replace(self.writer, publisher_namespace=self.writer.writer_namespace)
        with self.assertRaisesRegex(Hold, 'writer'):
            await self.freeze(self.original)
        self.read_writer.return_value = replace(self.writer, quiescent=False)
        with self.assertRaisesRegex(Hold, 'quiescent'):
            await self.freeze(self.original)
        self.effect.assert_not_called()

    async def test_writer_restart_never_inherits_old_transfer_receipt(self):
        await self.freeze(self.original)
        self.read_writer.return_value = replace(self.writer, writer_invocation='another-incarnation')
        with self.assertRaisesRegex(Hold, 'original_changed'):
            await self.observe(self.original)
