from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest

from uif.stokowski_foo_plan_ready import NativeAckJournal, ReadyWake, Selection, Notice
from uif.stokowski_foo_plan_ready_outbox import PlanReadyPublisher, PlanReadyReplay, ProtectedOutbox

class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name)
        ack=base/"native"; ack.mkdir(mode=0o700)
        self.box=base/"metadata"; self.box.mkdir(mode=0o700)
        @contextmanager
        def detached_directory(path,uid):
            from uif.stokowski_cloudflare.native_composition import _handoff_directory
            assert uid==os.geteuid()
            with _handoff_directory(path) as fd:
                yield fd
        self.outbox=ProtectedOutbox(self.box,enrolled_uid=os.geteuid(),directory=detached_directory)
        self.acks=NativeAckJournal(ack)
        self.sel=Selection("a"*64,"project","issue","b"*64,"c"*64,"d"*64,"e"*64)
        self.release="f"*64
        self.selected_value=self.sel
        self.source=self.sel.source
        self.paused=False
        self.wakes=[]
        self.selected_calls=0
        self.change_on=None
        async def selected(*_):
            self.selected_calls += 1
            if self.selected_calls==self.change_on:
                self.selected_value=replace(self.sel,stages="7"*64)
            return self.selected_value
        async def released(*_):return self.source
        self.owner=PlanReadyPublisher(selected,released,self.outbox)
        def wake(project):
            self.wakes.append(project)
            return True
        self.consumer=ReadyWake(selected,released,lambda:not self.paused,wake,self.acks)

    def call(self):
        s=self.sel
        return self.owner.publish(self.release,s.installation,s.project,s.issue,s.scope)

    async def test_inbox_absence_and_release_refresh_can_arrive_in_either_order(self):
        self.selected_value=None
        self.assertIsNone(await self.call())
        self.selected_value=self.sel
        self.source=None
        self.assertIsNone(await self.call())
        self.assertEqual(self.outbox.names(),())
        self.source=self.sel.source
        self.assertIsNotNone(await self.call())

    async def test_deterministic_create_only_and_replay_ack_across_restart(self):
        one=await self.call()
        leaf=self.box/(one.operation+".notice")
        identity=leaf.stat().st_ino
        self.assertEqual(one,await self.call())
        self.assertEqual(identity,leaf.stat().st_ino)
        self.assertEqual(1,await PlanReadyReplay(self.outbox,self.consumer).reconcile())
        self.assertTrue(self.acks.delivered(one.operation))
        self.assertEqual(1,await PlanReadyReplay(self.outbox,self.consumer).reconcile())
        self.assertEqual(["project"],self.wakes)

    async def test_changed_selection_during_publish_never_emits(self):
        self.change_on=3
        self.assertIsNone(await self.call())
        self.assertEqual((),self.outbox.names())

    async def test_wrong_source_or_installation_does_not_publish(self):
        self.source="7"*64
        self.assertIsNone(await self.call())
        self.source=self.sel.source
        self.selected_value=replace(self.sel,installation="8"*64)
        with self.assertRaises(ValueError):await self.call()
        self.assertEqual((),self.outbox.names())

    async def test_paused_and_stale_commit_replay_never_acks(self):
        notice=await self.call()
        replay=PlanReadyReplay(self.outbox,self.consumer)
        self.paused=True
        self.assertEqual(0,await replay.reconcile())
        self.paused=False
        self.selected_value=replace(self.sel,writable="7"*64)
        self.assertEqual(0,await replay.reconcile())
        self.assertFalse(self.acks.delivered(notice.operation))
        self.assertEqual([],self.wakes)

    async def test_bounded_replay_skips_forged_leaves_and_keeps_moving(self):
        await self.call()
        malformed=self.box/("0"*64+".notice")
        malformed.write_text('{"schema":"forged"}')
        malformed.chmod(0o444)
        replay=PlanReadyReplay(self.outbox,self.consumer,batch=1)
        self.assertEqual(0,await replay.reconcile())
        self.assertEqual(1,await replay.reconcile())
        self.assertEqual(["project"],self.wakes)
