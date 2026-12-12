from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_foo_refill import ReleasedTerminal
from uif.stokowski_foo_source_refresh import bind_foo_source_refresh_owner
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal, NativeTerminalReceipt


class FooSourceRefreshTest(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.root = directory / "originals"
        terminal = NativeTerminalOriginal("UIF", "first", "UIF-1", 1, "a"*64,
            "maldous/uif", "b"*40, "c"*32, "d"*64, "e"*64, "comment", "Done")
        self.witness = ReleasedTerminal(terminal, NativeTerminalReceipt(
            terminal.operation, digest(asdict(terminal)), "applied", "f"*64), "1"*64)
        pin = SourcePin("maldous/uif", "develop", "2"*40, "2"*40, "3"*40)
        self.current = CurrentOrdinarySource(pin, pin.base, directory / "approved.bundle", "4"*64)
        self.approved = AsyncMock(return_value=self.current)
        self.select = AsyncMock(return_value=self.current)
        self.read = AsyncMock(return_value=None)
        self.publish = AsyncMock()

    def bind(self, *, resume=None):
        return bind_foo_source_refresh_owner(project="UIF", repository="maldous/uif",
            journal_root=self.root, read_approved_source=self.approved, publish=self.publish,
            read_publication_original=self.read, select_standing_source=self.select,
            resume_local_publication=resume)

    async def test_restart_after_lost_reply_reads_same_original_instead_of_publishing_again(self):
        async def lost(expected, approved):
            self.assertEqual(approved, self.current)
            self.assertTrue((self.root / (expected.operation + ".source-intent")).is_file())
            self.read.return_value = expected
            raise TimeoutError

        self.publish.side_effect = lost
        refresh, observe = self.bind()
        self.assertIsNone(await observe(self.witness.operation))
        self.read.assert_not_called()
        with self.assertRaises(TimeoutError):
            await refresh(self.witness)
        refresh, observe = self.bind()
        expected = await refresh(self.witness)
        self.assertEqual(expected.source, self.current.source)
        self.assertEqual(await observe(self.witness.operation), expected)
        self.approved.assert_awaited_once()
        self.publish.assert_awaited_once()

    async def test_ack_without_matching_readback_does_not_supply_refill_receipt(self):
        refresh, observe = self.bind()
        self.assertIsNone(await refresh(self.witness))
        self.assertIsNone(await refresh(self.witness))
        self.publish.assert_awaited_once()
        expected = self.publish.await_args.args[0]
        self.read.return_value = replace(expected, release_sha256="6"*64)
        with self.assertRaisesRegex(Hold, "publication_changed"):
            await observe(self.witness.operation)
        self.read.return_value = expected
        self.select.return_value = replace(self.current, current_develop="7"*40)
        with self.assertRaisesRegex(Hold, "current_changed"):
            await observe(self.witness.operation)

    async def test_restart_resumes_only_the_pinned_local_source(self):
        self.publish.side_effect = OSError("crash before local publication")
        refresh, _ = self.bind()
        with self.assertRaises(OSError):
            await refresh(self.witness)
        expected = self.publish.await_args.args[0]

        async def complete(intent, approved):
            self.assertEqual(intent, expected)
            self.assertEqual(approved, self.current)
            self.read.return_value = intent

        resume = AsyncMock(side_effect=complete)
        refresh, observe = self.bind(resume=resume)
        changed = replace(self.current.source, head="8"*40, base="8"*40)
        self.approved.return_value = replace(self.current, source=changed, current_develop=changed.base)
        with self.assertRaisesRegex(Hold, "approval_changed"):
            await refresh(self.witness)
        resume.assert_not_awaited()

        self.approved.return_value = self.current
        self.assertEqual(await refresh(self.witness), expected)
        self.assertEqual(await observe(self.witness.operation), expected)
        self.assertEqual(await refresh(self.witness), expected)
        resume.assert_awaited_once_with(expected, self.current)
        self.publish.assert_awaited_once()

    async def test_stale_source_does_not_reserve_any_effect(self):
        refresh, _ = self.bind()
        self.approved.return_value = replace(self.current, current_develop="7"*40)
        with self.assertRaisesRegex(Hold, "not_current"):
            await refresh(self.witness)
        self.assertFalse(self.root.exists())
        self.publish.assert_not_called()
