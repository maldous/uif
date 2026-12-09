import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from uif.native_model_adapter import Unavailable
from uif.openai_quota_admission import ApiRoute
from uif import stokowski_openai_metered_assess as metered


class MeteredModelSetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        state = Path(self.temp.name) / "state"
        state.mkdir(mode=0o700)
        self.instant = datetime(2026, 12, 9, 23, 59, 50, tzinfo=timezone.utc)
        self.store = metered.MeteredResponsesLedger(state, now=lambda: self.instant)
        self.route = ApiRoute("org", "project", "a" * 64, "gpt-6-luna", "responses.create")
        self.path = Path(self.temp.name) / "owner.sock"

        def effect(*args):
            self.fail("Readback must not request authorization or a credential")

        self.handler = metered.bind_metered_owner_connection(
            core_uid=os.getuid(), current_core_pid=os.getpid, resolve_admitted=effect,
            store=self.store, resolve_owner_credential=effect, enrolled_route=self.route,
        )
        self.server = await asyncio.start_unix_server(self.handler, self.path)
        self.addAsyncCleanup(self.server.wait_closed)
        self.addCleanup(self.server.close)

    def options(self, *, pid=os.getpid):
        return {"socket_path": self.path, "owner_uid": os.getuid(), "current_owner_pid": pid}

    async def test_complete_set_and_legacy_share_one_exact_cap_without_a_write(self):
        # A separately priced but unenrolled model has no owner sender.
        with patch.dict(metered.PRICE_BOUNDS, {"extra-priced": (1, 1, 1, 1)}):
            rows = await metered.read_metered_model_set(**self.options())
            singleton = await metered.read_metered_budget(**self.options())
        self.assertEqual(rows, (singleton,))
        self.assertEqual(singleton["models"], ["gpt-6-luna"])
        self.assertEqual(singleton["daily_limit_microusd"], 1_000_000)
        self.assertEqual(singleton["remaining_microusd"], 1_000_000)
        self.assertEqual(singleton["until"], self.instant.timestamp() + 10)
        self.assertTrue(singleton["usable"])
        with self.store._open() as db:
            self.assertEqual(db.execute("select count(*) from original").fetchone(), (0,))

    async def test_wrong_owner_process_is_refused(self):
        with self.assertRaises(Unavailable):
            await metered.read_metered_model_set(**self.options(pid=lambda: os.getpid() + 1))
