from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4
import asyncio
from datetime import datetime, timezone
import os

from uif.effect_authority import SourcePin
from uif.handoff_store import digest
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.native_composition import NativeComposition, _handoff_directory
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_plan_ready_binding import (
    bind_foo_enrolled_plan_ready_callback, bind_foo_enrolled_plan_ready_native,
)
from uif.stokowski_foo_plan_ready_outbox import ProtectedOutbox
from uif.stokowski_foo_refill import FooReleaseRefill, RefillSourceReceipt, ReleasedPublication


class TestBinding(IsolatedAsyncioTestCase):
    async def test_explicit_metadata_callback_and_current_native_replay(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = FooNormalOwnerConfiguration(
                "a"*64, "b"*64, *(home/name for name in
                ("work", "heads", "plans", "stage", "admitted", "journal")),
                *(OwnerEndpoint(home/name, uid) for name,uid in
                (("publish.sock",0),("control.sock",201),("native.sock",202))),
                "control.service",
            )
            stage, head, scope, terminal = (c*64 for c in "cdef")
            hint = OrdinaryAdmissionCandidate("UIF", str(uuid4()), scope)
            source = SourcePin("owner/repo", "develop", "1"*40, "1"*40, "3"*40)
            witness = ReleasedPublication("UIF", source.repository, terminal, "2"*64)
            receipt = RefillSourceReceipt(witness.operation, source, witness.release_sha256)
            grant = {"grant": {"authorization": 1}}
            plan = NS(checkout=NS(plan=NS(attempt=NS(source=source))), grant=NS(body=lambda:grant, valid_until=1100))
            writable = NS(read_envelope_pin=lambda _:head, read_plan=lambda _:plan)
            stage_state = None
            current_receipt = None
            wake = False
            calls = []
            async def observe_release(_): return witness
            async def observe_receipt(_): return current_receipt
            async def select_current(_): return CurrentOrdinarySource(source, source.base, home/"bundle", "4"*64)
            ports = FooReleaseRefill(NS(clock=lambda:datetime.fromtimestamp(1000, timezone.utc)), None, observe_receipt, None, select_current,
                                     None, None, None, True)
            metadata = home/"outbox"; metadata.mkdir(mode=0o700)
            acks = home/"ack"; acks.mkdir(mode=0o700)
            @contextmanager
            def detached(path, uid):
                assert uid == os.geteuid()
                with _handoff_directory(path) as fd:
                    yield fd
            outbox = ProtectedOutbox(metadata, enrolled_uid=os.geteuid(), directory=detached)
            loop = asyncio.get_running_loop()
            owner = NS(project_name="UIF", pool=NS(is_paused=lambda _:False),
                       _uif_request_refill=lambda: calls.append("wake") or wake)
            native = NS(ordinary_native_broker=lambda:NS(_owner=lambda _:(owner,loop)))
            native.install_normal_plan_ready_replay = lambda *args: (
                NativeComposition.install_normal_plan_ready_replay(native,*args))
            module = "uif.stokowski_foo_plan_ready_binding."
            with (
                patch(module+"select_foo_writable_policy", return_value=writable),
                patch(module+"bind_foo_stage_policy_head", return_value=lambda _:stage_state),
                patch(module+"read_normal_delivery_stage_entry",
                      return_value={"author_grant_sha256":digest(grant["grant"])}),
                patch(module+"bind_publication_release_observer", return_value=observe_release),
            ):
                common = dict(config=config, observe_source=lambda _:None, project="UIF",
                              repository=source.repository, ports=ports, outbox=outbox)
                adopt = bind_foo_enrolled_plan_ready_callback(**common)
                self.assertFalse(hasattr(native,"_foo_plan_ready_replay"))
                bridge = bind_foo_enrolled_plan_ready_native(composition=native, ack_root=acks, **common)
                self.assertIsNone(await adopt(terminal,hint))
                stage_state = stage
                self.assertIsNone(await adopt(terminal,hint))
                current_receipt = receipt
                plan.grant.valid_until = 999
                self.assertIsNone(await adopt(terminal,hint))
                plan.grant.valid_until = 1100
                original = await adopt(terminal,hint)
                self.assertIsNotNone(original)
                self.assertEqual(0,await bridge.reconcile(NS()))
                self.assertEqual(0,await bridge.reconcile(owner))
                self.assertEqual([],list(acks.iterdir()))
                wake = True
                self.assertEqual(1,await bridge.reconcile(owner))
                self.assertEqual(1,len(list(acks.iterdir())))
                self.assertEqual(1,await bridge.reconcile(owner))
                self.assertEqual(["wake","wake"],calls)
