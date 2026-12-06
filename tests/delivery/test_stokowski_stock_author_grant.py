from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from uif.native_model_adapter import TurnKey, Unavailable
from uif.provider_pool import ProviderRoute
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_stock_author_grant import StockAuthorGrant, bind_stock_author_grant


class TestStockAuthorGrant(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name) / "UIF-42"
        self.workspace.mkdir()
        info = self.workspace.stat()
        self.route = ProviderRoute(
            "private-writer", "codex", "codex", "exact-writer-model", "1" * 64,
            "2" * 64, "3" * 64, "4" * 64, "workspace", "project", "maldous/uif",
            frozenset({"author"}),
        )
        self.stage = NativeStage("issue", "UIF-42", "investigate", "author", 3, 2,
                                 "5" * 64, "auto", self.workspace)
        self.turn = TurnKey("issue", "investigate", 3, 2, "6" * 32, "codex", self.route.model)
        self.current = AsyncMock()
        self.call = ModelCall(self.turn, self.stage, "private prompt", None, None, self.current)
        self.source = {
            "phase": "prepared", "issue_id": self.stage.issue_id,
            "scope_sha256": self.stage.scope_sha256, "run": self.stage.run,
            "selection": {"repo": self.route.repository, "ref": "refs/heads/develop", "commit": "7" * 40},
        }
        self.publication = SimpleNamespace(_read_working_source=Mock(return_value=self.source))
        self.authority = AuthorCaptureAuthority(
            "7" * 40, ("docs/owned.md",), self.turn.invocation, True, True, (info.st_dev, info.st_ino),
        )
        self.grant = StockAuthorGrant(self.stage, self.turn, self.route, self.authority)
        self.reader = AsyncMock(return_value=self.grant)
        self.capture = bind_stock_author_grant(self.route, self.publication, self.reader)

    async def test_returns_exact_grant_and_passes_only_stage_and_turn_to_reader(self):
        self.reader.assert_not_awaited()
        self.assertIs(await self.capture(self.call), self.authority)
        self.reader.assert_awaited_once_with(self.stage, self.turn)
        self.assertEqual(self.current.await_count, 2)
        self.assertEqual(self.publication._read_working_source.call_count, 2)

    async def test_refuses_absence_and_changed_original_bindings(self):
        variants = {
            "missing": None,
            "stage": replace(self.grant, stage=replace(self.stage, scope_sha256="8" * 64)),
            "attempt": replace(self.grant, turn=replace(self.turn, attempt=5)),
            "original": replace(self.grant, turn=replace(self.turn, invocation="8" * 32)),
            "route": replace(self.grant, route=replace(self.route, credential_epoch_sha256="8" * 64)),
        }
        for reason, grant in variants.items():
            with self.subTest(reason=reason):
                self.reader.return_value = grant
                with self.assertRaises(Unavailable):
                    await self.capture(self.call)

    async def test_refuses_invalid_existing_authority(self):
        for changed in (
            {"operation": "8" * 32}, {"source_base_commit": "8" * 40},
            {"workspace_directory": (0, 0)}, {"workspace_directory": None},
            {"workspace_exclusive": False}, {"sandbox_workspace_write": False},
            {"approved_paths": ()}, {"approved_paths": ("docs/../unauthorized",)},
            {"approved_paths": ("docs/A.md", "docs/a.md")},
            {"approved_paths": ("docs/b.md", "docs/a.md")},
            {"approved_paths": ("docs/owned.md", None)},
        ):
            with self.subTest(changed=changed):
                self.reader.return_value = replace(self.grant, authority=replace(self.authority, **changed))
                with self.assertRaises(Unavailable):
                    await self.capture(self.call)

    async def test_read_only_stage_and_stale_core_preflight_never_read_owner_grant(self):
        read_only = replace(self.call, stage=replace(self.stage, permission_mode="plan"))
        with self.assertRaises(Unavailable):
            await self.capture(read_only)
        self.source["phase"] = "selected"
        with self.assertRaises(Unavailable):
            await self.capture(self.call)
        self.reader.assert_not_awaited()

    async def test_current_claim_rechecked_after_awaited_read(self):
        self.current.side_effect = (None, Unavailable("claim lost"))
        with self.assertRaisesRegex(Unavailable, "claim lost"):
            await self.capture(self.call)
        self.reader.assert_awaited_once()

    async def test_authentication_error_is_pre_dispatch_and_redacted(self):
        self.reader.side_effect = PermissionError("private issuer detail")
        with self.assertRaisesRegex(Unavailable, "^Protected stock author grant could not be read$"):
            await self.capture(self.call)

    async def test_source_change_during_owner_read_refused(self):
        async def drift(stage, turn):
            self.source["selection"]["commit"] = "8" * 40
            return self.grant

        self.reader.side_effect = drift
        with self.assertRaises(Unavailable):
            await self.capture(self.call)

    async def test_replaced_checkout_during_owner_read_refused(self):
        async def drift(stage, turn):
            self.workspace.rename(self.workspace.with_name("old-checkout"))
            self.workspace.mkdir()
            return self.grant

        self.reader.side_effect = drift
        with self.assertRaises(Unavailable):
            await self.capture(self.call)

    async def test_does_not_cache_owner_grant_between_capture_checks(self):
        self.reader.side_effect = (self.grant, None)
        self.assertIs(await self.capture(self.call), self.authority)
        with self.assertRaises(Unavailable):
            await self.capture(self.call)
        self.assertEqual(self.reader.await_count, 2)
