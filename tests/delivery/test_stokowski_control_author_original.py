from contextlib import nullcontext
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from uif.handoff_store import wire
from uif.native_model_adapter import TurnKey, Unavailable
from uif.provider_pool import ProviderRoute
from uif.stokowski_control_author_original import (
    ControlAuthorOriginalPin,
    bind_control_author_original_reader,
    _stage_record,
)
from uif.stokowski_native_provider_runner import NativeStage


class TestControlAuthorOriginal(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stage = NativeStage("issue", "UIF-42", "investigate", "author", 3, 2,
                                 "5" * 64, "workspace-write", self.root / "UIF-42")
        self.stage.workspace.mkdir()
        self.turn = TurnKey("issue", "investigate", 3, 2, "6" * 32, "codex", "exact-model")
        self.route = ProviderRoute(
            "private-writer", "codex", "codex", self.turn.model, "1" * 64,
            "2" * 64, "3" * 64, "4" * 64, "workspace", "project", "maldous/uif",
            frozenset({"author"}),
        )
        info = self.stage.workspace.stat()
        self.payload = {
            "schema": "uif.foo-control-author-original/1",
            "stage": {key: value for key, value in asdict(self.stage).items()
                      if key not in {"workspace", "required_capabilities", "managed"}}
                      | {"workspace": str(self.stage.workspace)},
            "turn": asdict(self.turn),
            "route": asdict(self.route) | {"roles": ["author"]},
            "claim_sha256": "a" * 64, "source_base_commit": "b" * 40,
            "approved_paths": ["docs/owned.md"], "workspace_directory": [info.st_dev, info.st_ino],
            "workspace_exclusive": True, "sandbox_workspace_write": True,
        }
        self.pin = AsyncMock()
        self.current = AsyncMock(return_value=self.payload["claim_sha256"])
        self.read = bind_control_author_original_reader(
            root=self.root, route=self.route, read_control_pin=self.pin,
            observe_current_claim=self.current,
        )
        self.mod = "uif.stokowski_control_author_original"

    async def read_row(self, *, raw=None, pin=None):
        raw = wire(self.payload) if raw is None else raw
        self.pin.return_value = (ControlAuthorOriginalPin(sha256(raw).hexdigest(), "a" * 64)
                                 if pin is None else pin)
        with patch(self.mod + "._protected_directory", return_value=nullcontext(10)) as directory:
            with patch(self.mod + "._read_record_at", return_value=raw) as reader:
                grant = await self.read(self.stage, self.turn)
        directory.assert_called_once_with(self.root, 0)
        reader.assert_called_once_with(10, self.turn.invocation + ".json", 0)
        return grant

    async def test_verifies_pinned_current_record_for_stock_consumer(self):
        grant = await self.read_row()
        self.assertEqual((grant.stage, grant.turn, grant.route), (self.stage, self.turn, self.route))
        self.assertEqual(grant.authority.approved_paths, ("docs/owned.md",))
        self.assertEqual(grant.authority.operation, self.turn.invocation)
        self.assertEqual(self.current.await_count, 2)

    def test_default_wire_stage_matches_retained_schema_exactly(self):
        self.assertEqual(wire(_stage_record(self.stage)), wire(self.payload["stage"]))
        self.assertNotIn("required_capabilities", _stage_record(self.stage))
        self.assertNotIn("managed", _stage_record(self.stage))

    async def test_custom_capabilities_bind_exact_original_and_refuse_scope_loss(self):
        self.stage = replace(self.stage, required_capabilities=frozenset({"tool-calls", "structured-report"}))
        self.payload["stage"] = _stage_record(self.stage)
        self.assertEqual(self.payload["stage"]["required_capabilities"], ["structured-report", "tool-calls"])
        await self.read_row()
        del self.payload["stage"]["required_capabilities"]
        with self.assertRaises(Unavailable):
            await self.read_row()

    async def test_unchanged_lease_required_before_and_after_observation(self):
        self.current.side_effect = ("a" * 64, "c" * 64)
        with self.assertRaises(Unavailable):
            await self.read_row()

    async def test_refuses_bad_pin_and_unbound_current_lease(self):
        with self.assertRaises(Unavailable):
            await self.read_row(pin=ControlAuthorOriginalPin("d" * 64, "a" * 64))
        self.current.return_value = None
        with self.assertRaises(Unavailable):
            await self.read_row()

    async def test_no_assess_read_or_other_role(self):
        for stage in (replace(self.stage, stage="assess"), replace(self.stage, permission_mode="plan")):
            with self.assertRaises(Unavailable):
                await self.read(stage, self.turn)
        self.pin.assert_not_awaited()

    async def test_rejects_changed_owner_fields_even_when_pinned(self):
        for key, changed in {
            "claim_sha256": "c" * 64,
            "turn": self.payload["turn"] | {"invocation": "c" * 32},
            "stage": self.payload["stage"] | {"run": True},
            "route": self.payload["route"] | {"credential_epoch_sha256": "c" * 64},
            "workspace_directory": [1, 1],
            "workspace_exclusive": 1,
            "sandbox_workspace_write": False,
            "approved_paths": ["docs/../outside"],
        }.items():
            with self.subTest(key=key):
                with self.assertRaises(Unavailable):
                    await self.read_row(raw=wire(self.payload | {key: changed}))

    async def test_refuses_duplicate_json_or_untrusted_custody(self):
        with self.assertRaises(Unavailable):
            await self.read_row(raw=b'{"schema":"one","schema":"two"}')
        self.pin.return_value = ControlAuthorOriginalPin(sha256(wire(self.payload)).hexdigest(), "a" * 64)
        # Nothing lives in a commissioned protected directory here.
        with self.assertRaises(Unavailable):
            await self.read(self.stage, self.turn)
