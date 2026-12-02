import asyncio
from dataclasses import replace
import unittest

from uif.effect_authority import AuthorityIdentity, ClaimFence, Scope, SourcePin
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
from uif.stokowski_cloudflare.ordinary_settlement_events import (
    CurrentNativeSettlement, NativeSettlementEventLoop,
)


OWNER = object()
IDENTITY = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'native')
FENCE = ClaimFence(Scope('repository', LinearKey('11111111-1111-1111-1111-111111111111',
    '22222222-2222-2222-2222-222222222222', '33333333-3333-3333-3333-333333333333')),
    SourcePin('maldous/uif', 'develop', 'a' * 40, 'b' * 40, 'c' * 40), 'native', 2, 1,
    'lease', IDENTITY.authority_id, IDENTITY.deployment_sha256, IDENTITY.policy_sha256)
SIGNAL = OrdinaryCompletionSignal('UIF', FENCE, 'attempt', 'c' * 64, 'd' * 64,
                                  'e' * 64, 1, 'f' * 64)


class NativeSettlementEventLoopTest(unittest.IsolatedAsyncioTestCase):
    def build(self, *, observe=None, resolve=None, holds=None):
        observed = []
        if observe is None:
            def observe(owner, signal):
                observed.append((owner, signal))
                return CurrentNativeSettlement(owner, signal)
        if resolve is None:
            resolve = lambda current: observed.append(('resolve', current))
        events = NativeSettlementEventLoop(loop=asyncio.get_running_loop(), owner=OWNER,
            signal=SIGNAL, observe_current=observe, resolve=resolve,
            on_hold=(holds.append if holds is not None else None))
        return events, observed

    async def test_duplicate_wakes_before_run_coalesce_to_one_resolution(self):
        events, observed = self.build()
        self.assertTrue(events.wake(SIGNAL))
        self.assertTrue(events.wake(SIGNAL))
        await events.wait_idle()
        self.assertEqual([entry[0] for entry in observed], [OWNER, 'resolve'])

    async def test_wake_during_active_resolution_queues_exactly_one_rerun(self):
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def resolve(current):
            calls.append(current)
            if len(calls) == 1:
                entered.set()
                await release.wait()

        events, _ = self.build(resolve=resolve)
        self.assertTrue(events.wake(SIGNAL))
        await entered.wait()
        self.assertTrue(events.wake(SIGNAL))
        self.assertTrue(events.wake(SIGNAL))
        release.set()
        await events.wait_idle()
        self.assertEqual(calls, [CurrentNativeSettlement(OWNER, SIGNAL)] * 2)

    async def test_foreign_or_changed_signal_is_refused_without_read_or_resolution(self):
        events, observed = self.build()
        self.assertFalse(events.wake(replace(SIGNAL, attempt_id='other-attempt')))
        self.assertFalse(events.wake(replace(SIGNAL, run=2)))
        await asyncio.sleep(0)
        self.assertEqual(observed, [])

    async def test_current_read_must_prove_exact_pinned_owner_and_signal(self):
        holds, resolved = [], []

        def observe(_owner, _signal):
            return CurrentNativeSettlement(object(), SIGNAL)

        events, _ = self.build(observe=observe, resolve=resolved.append, holds=holds)
        self.assertTrue(events.wake(SIGNAL))
        await events.wait_idle()
        self.assertEqual(resolved, [])
        self.assertEqual(len(holds), 1)

    async def test_resolver_receives_only_validated_current_notice(self):
        resolved = []
        events, _ = self.build(resolve=resolved.append)
        self.assertTrue(events.wake(SIGNAL))
        await events.wait_idle()
        self.assertEqual(resolved, [CurrentNativeSettlement(OWNER, SIGNAL)])

    async def test_close_drops_pending_rerun_without_cancelling_active_resolution(self):
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def resolve(current):
            calls.append(current)
            entered.set()
            await release.wait()

        events, _ = self.build(resolve=resolve)
        self.assertTrue(events.wake(SIGNAL))
        await entered.wait()
        self.assertTrue(events.wake(SIGNAL))
        events.close()
        self.assertFalse(events.wake(SIGNAL))
        release.set()
        await events.wait_idle()
        self.assertEqual(calls, [CurrentNativeSettlement(OWNER, SIGNAL)])
