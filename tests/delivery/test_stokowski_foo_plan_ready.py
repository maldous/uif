import asyncio
from dataclasses import replace
import unittest
from uif.stokowski_foo_plan_ready import Notice, ReadyWake, Selection

class Journal:
    def __init__(self):
        self.keys=set()
        self.fail=False
    def delivered(self,key):
        return key in self.keys
    def ack(self,key):
        if self.fail:
            raise IOError("simulated crash before durable acknowledgment")
        self.keys.add(key)

class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sel=Selection("a"*64,"project","unique-issue","b"*64,"c"*64,"d"*64,"e"*64)
        self.notice=Notice("f"*64,self.sel)
        self.journal=Journal()
        self.calls=[]
        self.paused=False
        self.source=self.sel.source
        self.current=self.sel
        self.accept=True
        self.make()
    def make(self):
        async def selected(*_):
            return self.current
        async def released(*_):
            return self.source
        def wake(project):
            if self.accept:
                self.calls.append(project)
                return True
            return False
        self.worker=ReadyWake(selected,released,lambda:not self.paused,wake,self.journal)
    async def test_both_orderings_wait_then_deliver(self):
        self.current=None # release first
        self.assertFalse(await self.worker.consume(self.notice))
        self.current=self.sel
        self.assertTrue(await self.worker.consume(self.notice))
        self.assertTrue(await self.worker.consume(self.notice))
        self.assertEqual(self.calls,["project"])
        newer=replace(self.notice,release_operation="1"*64)
        self.source=None # metadata first
        self.assertFalse(await self.worker.consume(newer))
        self.source=self.sel.source
        self.assertTrue(await self.worker.consume(newer))
        self.assertEqual(len(self.calls),2)
    async def test_changed_stage_source_or_scope_is_not_authority(self):
        for field in ("scope","source","stages","writable","installation"):
            self.current=replace(self.sel,**{field:"1"*64})
            self.assertFalse(await self.worker.consume(self.notice))
        self.assertEqual(self.calls,[])
    async def test_pause_and_no_acceptance_keep_pending(self):
        self.paused=True
        self.assertFalse(await self.worker.consume(self.notice))
        self.paused=False
        self.accept=False
        self.assertFalse(await self.worker.consume(self.notice))
        self.accept=True
        self.assertTrue(await self.worker.consume(self.notice))
        self.assertEqual(len(self.calls),1)
    async def test_lost_ack_retries_safe_scan_then_restart_dedupes(self):
        self.journal.fail=True
        with self.assertRaises(IOError):
            await self.worker.consume(self.notice)
        self.journal.fail=False
        self.make()
        self.assertTrue(await self.worker.consume(self.notice))
        self.make()
        self.assertTrue(await self.worker.consume(self.notice))
        self.assertEqual(len(self.calls),2)
    async def test_concurrent_duplicates_request_one_scan(self):
        result=await asyncio.gather(*(self.worker.consume(self.notice) for _ in range(10)))
        self.assertTrue(all(result))
        self.assertEqual(len(self.calls),1)
    async def test_actual_native_ack_survives_new_instance(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from uif.stokowski_foo_plan_ready import NativeAckJournal
        with TemporaryDirectory() as root:
            self.journal=NativeAckJournal(Path(root))
            self.make()
            self.assertTrue(await self.worker.consume(self.notice))
            self.journal=NativeAckJournal(Path(root))
            self.make()
            self.assertTrue(await self.worker.consume(self.notice))
            self.assertEqual(len(self.calls),1)
