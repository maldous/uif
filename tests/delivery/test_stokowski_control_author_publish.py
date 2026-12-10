from contextlib import nullcontext
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import AuthorityIdentity, ClaimFence, Lease, Scope, SourcePin
from uif.handoff_store import decode, digest
from uif.native_model_adapter import TurnKey, Unavailable
from uif.provider_pool import ProviderRoute
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_control_author_original import bind_control_author_original_reader
from uif.stokowski_control_author_publish import (
    ControlAuthorPathDecision, NativePreparedAuthorObservation,
    bind_control_author_original_publish, native_author_claim_fingerprint,
)
from uif.stokowski_native_provider_runner import NativeStage

_MOD = "uif.stokowski_control_author_publish"


class TestControlAuthorPublish(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        workspace = self.root / "UIF-42"
        workspace.mkdir()
        info = workspace.stat()
        self.inode = info.st_dev, info.st_ino
        uuid = "00000000-0000-4000-8000-000000000042"
        workspace_id = "670a0a00-5534-469a-86d8-ed1077cd0000"
        project_id = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
        self.stage = NativeStage(uuid, "UIF-42", "investigate", "author", 3, 2,
                                 "5" * 64, "workspace-write", workspace)
        self.turn = TurnKey(uuid, "investigate", 3, 2, "6" * 32, "codex", "exact-model")
        self.route = ProviderRoute(
            "private", "codex", "codex", "exact-model", "1" * 64, "2" * 64, "3" * 64,
            "4" * 64, workspace_id, project_id, "maldous/uif", frozenset({"author"}),
        )
        authority = AuthorityIdentity("authority", "a" * 64, "b" * 64, "native-owner")
        scope = Scope("1447590493", LinearKey(workspace_id, project_id, uuid))
        source = SourcePin("maldous/uif", "develop", "a" * 40, "b" * 40, "c" * 40)
        fence = ClaimFence(scope, source, authority.session_id, 4, 1, "lease",
                           authority.authority_id, authority.deployment_sha256, authority.policy_sha256)
        self.claim = NativeClaim("UIF", "opaque-native-attempt", Lease(fence, 1050))
        self.grant = {
            "scope": asdict(scope), "source": asdict(source), "sessions": [authority.session_id],
            "attempt_ids": [self.claim.attempt_id], "valid_until": 1100, "allow_comments": False,
            "allow_uploads": False, "allow_provider": True, "review_of": {},
        }
        self.placement = NativePreparedAuthorObservation(self.stage, source.head, self.inode, True)
        self.decision = ControlAuthorPathDecision(
            self.stage, self.turn, self.route, digest(self.grant), native_author_claim_fingerprint(self.claim),
            self.inode, ("docs/owned.md",), True,
        )
        self.read_grant = AsyncMock(return_value=self.grant)
        self.read_paths = AsyncMock(return_value=self.decision)
        self.read_claim = AsyncMock(return_value=self.claim)
        self.verify = Mock(return_value=True)
        self.read_placement = AsyncMock(return_value=self.placement)
        self.clock = Mock(return_value=1000)
        self.publish = bind_control_author_original_publish(
            root=self.root, native_identity=authority, route=self.route, read_grant_original=self.read_grant,
            read_approved_paths=self.read_paths, read_native_claim=self.read_claim,
            verify_native_claim=self.verify, observe_prepared_workspace=self.read_placement, clock=self.clock,
        )

    async def run_publish(self, stage=None, turn=None):
        with patch(_MOD + ".os.getresuid", return_value=(0, 0, 0)):
            with patch(_MOD + "._protected_directory", return_value=nullcontext(10)):
                with patch(_MOD + "._publish_at") as target:
                    try:
                        return await self.publish(stage or self.stage, turn or self.turn), target
                    finally:
                        self.target = target

    async def test_authority_original_reads_back_via_actual_consumer(self):
        pin, target = await self.run_publish()
        fd, name, raw, uid = target.call_args.args
        self.assertEqual((fd, name, uid), (10, self.turn.invocation + ".json", 0))
        self.assertEqual(pin.original_sha256, sha256(raw).hexdigest())
        self.assertEqual(decode(raw)["approved_paths"], ["docs/owned.md"])
        self.read_claim.assert_awaited_with("UIF", self.claim.attempt_id, True)
        self.assertEqual(self.read_claim.await_count, 3)
        reader = bind_control_author_original_reader(
            root=self.root, route=self.route, read_control_pin=AsyncMock(return_value=pin),
            observe_current_claim=AsyncMock(return_value=pin.claim_sha256),
        )
        consumer = "uif.stokowski_control_author_original"
        with patch(consumer + "._protected_directory", return_value=nullcontext(11)):
            with patch(consumer + "._read_record_at", return_value=raw):
                self.assertEqual((await reader(self.stage, self.turn)).authority.approved_paths,
                                 self.decision.approved_paths)

    async def test_a_provider_grant_is_not_workspace_authorization(self):
        self.read_paths.return_value = None
        with self.assertRaises(Unavailable):
            await self.run_publish()
        self.target.assert_not_called()

    async def test_rejects_assess_grant_and_noncurrent_claim(self):
        self.read_grant.return_value = self.grant | {"fresh_assessment": {}}
        with self.assertRaises(Unavailable):
            await self.run_publish()
        self.target.assert_not_called()
        self.read_grant.return_value = self.grant
        self.verify.return_value = False
        with self.assertRaises(Unavailable):
            await self.run_publish()
        self.target.assert_not_called()

    async def test_rejects_incorrect_call_or_path_preimage(self):
        for key, changed in {
            "approved_paths": ("../outside",),
            "workspace_directory": (1, 1),
            "grant_sha256": "7" * 64,
            "turn": replace(self.turn, invocation="8" * 32),
            "claim_sha256": "9" * 64,
        }.items():
            with self.subTest(key=key):
                self.read_paths.return_value = replace(self.decision, **{key: changed})
                with self.assertRaises(Unavailable):
                    await self.run_publish()
                self.target.assert_not_called()

    async def test_claim_expiry_and_workspace_replacement_refuse_prewrite(self):
        self.clock.return_value = self.claim.lease.expires_at
        with self.assertRaises(Unavailable):
            await self.run_publish()
        self.target.assert_not_called()
        self.clock.return_value = 1000
        self.stage.workspace.rename(self.root / "incumbent")
        self.stage.workspace.mkdir()
        with self.assertRaises(Unavailable):
            await self.run_publish()
        self.target.assert_not_called()

    async def test_never_returns_pin_if_original_changes_after_publish(self):
        self.read_paths.side_effect = (self.decision, self.decision, None)
        with self.assertRaises(Unavailable):
            await self.run_publish()
        # Exact bytes may have been durably placed; no usable pin or replay.
        self.target.assert_called_once()

    async def test_non_enrolled_publisher_cannot_read_or_publish(self):
        with patch(_MOD + ".os.getresuid", return_value=(1000, 1000, 1000)):
            with self.assertRaises(Unavailable):
                await self.publish(self.stage, self.turn)
        self.read_grant.assert_not_awaited()
