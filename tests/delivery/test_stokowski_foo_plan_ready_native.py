import ast
import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

from uif.stokowski_foo_plan_ready_native import EnrolledReplayBridge

class Owner:
    project_name="ui-demo"
    def __init__(self):
        self.paused=False
        self.pool=NS(is_paused=lambda name:self.paused)

# Compile the actual candidate repository closure in isolation, not an
# independently rewritten fake wake. Only scheduler context is substituted.
node=next(n for n in ast.walk(ast.parse((Path(__file__).resolve().parents[2] / "src/uif/stokowski_cloudflare/launcher.py").read_text()))
          if isinstance(n,ast.FunctionDef) and n.name=="request_refill")
actual=compile(ast.Module(body=[node],type_ignores=[]),"launcher.checked.py","exec")

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.loop=asyncio.get_running_loop()
        self.owner=Owner()
        self.registered=self.owner
        self.started=asyncio.Event()
        self.unblock=asyncio.Event()
        self.ticks=0
        self.drains=0
        async def tick(owner):
            self.assertIs(owner,self.owner)
            self.ticks+=1
            self.started.set()
            await self.unblock.wait()
        self.ctx={"asyncio":asyncio,"logger":logging.getLogger("test"),"tick":tick,
                  "refill_tasks":{},"refill_requested":set(),"stopping_owners":set()}
        exec(actual,self.ctx)
        self.owner._uif_request_refill=lambda: self.ctx["request_refill"](self.owner)
        def resolve(project):
            assert project=="ui-demo"
            if self.registered is None:
                raise KeyError(project)
            return self.registered,self.loop
        assembly=NS(ordinary_native_broker=lambda:NS(_owner=resolve))
        async def drain():
            self.drains+=1
            return 1
        self.bridge=EnrolledReplayBridge(assembly,"ui-demo",NS(reconcile=drain))

    async def asyncTearDown(self):
        self.unblock.set()
        await asyncio.gather(*list(self.ctx["refill_tasks"].values()),return_exceptions=True)

    async def test_true_queued_first_and_one_coalesced_tick_during_inflight_scan(self):
        self.assertIs(self.bridge.request_wake("ui-demo"),True)
        await self.started.wait()
        task=self.ctx["refill_tasks"][self.owner]
        for _ in range(10):
            self.assertIs(self.bridge.request_wake("ui-demo"),True)
            self.assertIs(self.ctx["refill_tasks"][self.owner],task)
        self.unblock.set()
        await task
        self.assertEqual(2,self.ticks)

    async def test_removed_registration_paused_and_stopped_return_false(self):
        self.registered=None
        self.assertIs(self.bridge.request_wake("ui-demo"),False)
        self.registered=self.owner
        self.owner.paused=True
        self.assertIs(self.bridge.request_wake("ui-demo"),False)
        self.owner.paused=False
        self.ctx["stopping_owners"].add(self.owner)
        self.assertIs(self.bridge.request_wake("ui-demo"),False)
        self.assertEqual({},self.ctx["refill_tasks"])

    async def test_very_old_wake_without_affirmative_return_is_not_acked(self):
        self.owner._uif_request_refill=lambda:None
        self.assertIs(self.bridge.request_wake("ui-demo"),False)

    async def test_reconcile_only_registered_owner_loop_project(self):
        self.assertEqual(0,await self.bridge.reconcile(Owner()))
        self.assertIs(self.bridge.request_wake("other"),False)
        self.assertEqual(1,await self.bridge.reconcile(self.owner))
        self.assertEqual(1,self.drains)

    async def test_protected_outbox_replay_uses_affirmative_coalesced_scan_and_durable_ack(self):
        from contextlib import contextmanager
        import os
        from tempfile import TemporaryDirectory
        from uif.stokowski_foo_plan_ready_outbox import PlanReadyPublisher, PlanReadyReplay, ProtectedOutbox
        from uif.stokowski_foo_plan_ready import NativeAckJournal, ReadyWake, Selection
        from uif.stokowski_cloudflare.native_composition import _handoff_directory
        with TemporaryDirectory() as root:
            base=Path(root)
            private=base/"native"; private.mkdir(mode=0o700)
            public=base/"metadata"; public.mkdir(mode=0o700)
            @contextmanager
            def detached_dir(path,uid):
                assert uid==os.geteuid()
                with _handoff_directory(path) as fd: yield fd
            store=ProtectedOutbox(public,enrolled_uid=os.geteuid(),directory=detached_dir)
            journal=NativeAckJournal(private)
            sel=Selection("a"*64,"ui-demo","issue","b"*64,"c"*64,"d"*64,"e"*64)
            async def selected(*_):return sel
            async def released(*_):return sel.source
            publisher=PlanReadyPublisher(selected,released,store)
            notice=await publisher.publish("f"*64,sel.installation,sel.project,sel.issue,sel.scope)
            consumer=ReadyWake(selected,released,self.bridge.can_wake,self.bridge.request_wake,journal)
            self.bridge.replay=PlanReadyReplay(store,consumer)
            self.ctx["stopping_owners"].add(self.owner)
            self.assertEqual(0,await self.bridge.reconcile(self.owner))
            self.assertFalse(journal.delivered(notice.operation))
            self.ctx["stopping_owners"].remove(self.owner)
            self.assertTrue(self.bridge.request_wake("ui-demo"))
            await self.started.wait()
            first=self.ctx["refill_tasks"][self.owner]
            self.assertEqual(1,await self.bridge.reconcile(self.owner))
            self.assertIs(self.ctx["refill_tasks"][self.owner],first)
            self.assertTrue(journal.delivered(notice.operation))
            self.bridge.replay=PlanReadyReplay(store,consumer)
            await self.bridge.reconcile(self.owner)
            self.unblock.set()
            await first
            self.assertEqual(2,self.ticks)
