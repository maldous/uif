"""Offline provider-independence checks over the production source contracts.

No test in this module opens a provider, Linear, authority or Morgan connection.
Provider selection remains advisory until the shared claim/effect authority accepts
the exact operation.  In particular, "alternate" means eligible work that has no
provider original yet; it never means moving an uncertain original to a new route.
"""

import asyncio
from dataclasses import replace
import unittest

try:
    import test_shared_issue_coordinator as authority_fixtures
except ModuleNotFoundError:
    from tests.delivery import test_shared_issue_coordinator as authority_fixtures
from uif.effect_authority import TerminalEffect
from uif.handoff_store import Hold
from uif.provider_discovery import Adapter, NormalProviderDiscovery, ProviderReadCooldown
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability, select_route
from uif.quota_handoff import LinearKey


WORKSPACE = "00000000-0000-0000-0000-000000000001"
PROJECT = "00000000-0000-0000-0000-000000000002"
ISSUE = "00000000-0000-0000-0000-000000000003"
NOW = 10_000
PIN = "a" * 64
KEY = LinearKey(WORKSPACE, PROJECT, ISSUE)
CODEX = ProviderRoute(
    "codex-included",
    "codex",
    "codex",
    "gpt-exact",
    "1" * 64,
    "2" * 64,
    "3" * 64,
    "4" * 64,
    WORKSPACE,
    PROJECT,
    "owner/repo",
    frozenset({"author", "review"}),
)
OPENROUTER_FREE = replace(
    CODEX,
    route_id="openrouter-free",
    provider="openrouter",
    client="opencode",
    model="vendor/exact-model:free",
    account_sha256="5" * 64,
    credential_epoch_sha256="6" * 64,
    adapter_route_sha256="7" * 64,
)
OPENROUTER_PAID = replace(
    OPENROUTER_FREE,
    route_id="openrouter-paid",
    model="vendor/exact-model",
    account_sha256="8" * 64,
)
REQUEST = PoolRequest(
    KEY,
    "owner/repo",
    "b" * 64,
    "c" * 64,
    "provider-independent-original",
    "ordinary-software",
    "author",
    "new",
    (CODEX.route_id, OPENROUTER_FREE.route_id, OPENROUTER_PAID.route_id),
)


def availability(route, request=REQUEST, classification="available"):
    available = classification == "available"
    return RouteAvailability(
        route,
        request,
        classification,
        NOW - 1,
        NOW + 30,
        PIN,
        route.provider in {"openrouter", "cloudflare", "openai-responses"},
        True,
        available,
    )


def choose(request=REQUEST, *, rows, pending=False, routes=None, order=None):
    return select_route(
        request,
        routes=(CODEX, OPENROUTER_FREE, OPENROUTER_PAID) if routes is None else routes,
        observations=rows,
        now=NOW,
        owner_paused=False,
        pending_original=pending,
        route_order=request.route_ids if order is None else order,
    )


class ProviderLifecycleConformanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_route_faults_are_isolated_and_recover_without_runtime_restart(self):
        """A qualified alternate may take only still-unstarted authorized work."""
        cooldown, unavailable = object(), object()
        tools = frozenset({"structured-report", "tool-calls"})
        state = {
            CODEX.route_id: cooldown,
            OPENROUTER_FREE.route_id: ("available", tools),
            OPENROUTER_PAID.route_id: ("available", tools),
        }
        reads = {route_id: 0 for route_id in state}

        def adapter(route):
            async def read():
                reads[route.route_id] += 1
                current = state[route.route_id]
                if current is cooldown:
                    raise ProviderReadCooldown(0)
                if current is unavailable:
                    raise RuntimeError("offline reader unavailable")
                return current

            def project(observed, request):
                classification, _ = observed
                return availability(route, request, classification)

            def capabilities(observed, _request):
                return observed[1]

            return Adapter(route, read, project, capabilities)

        discovery = NormalProviderDiscovery(
            tuple(map(adapter, (CODEX, OPENROUTER_FREE, OPENROUTER_PAID))),
            clock=lambda: NOW,
            interval=0.005,
            timeout=0.002,
        )

        async def until(predicate):
            async with asyncio.timeout(1):
                while not predicate():
                    await asyncio.sleep(0.001)

        def selected(request=REQUEST, *, pending=False):
            return discovery.select(
                request,
                owner_paused=False,
                pending_original=pending,
                required_capabilities=frozenset({"tool-calls"}),
                owner_priority=True,
            )

        async def normal_start():
            await until(lambda: dict(discovery.status()).get(CODEX.route_id) == "reader-throttled"
                        and discovery.observed(OPENROUTER_FREE.route_id) is not None)
            first = selected()
            self.assertEqual(first.route, OPENROUTER_FREE)
            self.assertEqual(first.observation.request, REQUEST)
            self.assertIn((CODEX.route_id, "evidence-missing"), first.rejected)

            # The configured paid model is visible but cannot become a fallback.
            only_paid = replace(REQUEST, route_ids=(OPENROUTER_PAID.route_id,))
            refused = selected(only_paid)
            self.assertIsNone(refused.route)
            self.assertEqual(refused.rejected,
                             ((OPENROUTER_PAID.route_id, "openrouter-free-model-required"),))

            # A fresh observation reopens one route in this same lifecycle.
            state[CODEX.route_id] = ("available", tools)
            state[OPENROUTER_FREE.route_id] = unavailable
            await until(lambda: discovery.observed(CODEX.route_id) == state[CODEX.route_id]
                        and dict(discovery.status())[OPENROUTER_FREE.route_id] == "reader-unavailable")
            self.assertEqual(selected().route, CODEX)

            # Unknown/exhausted evidence holds only those routes.  The paid row
            # remains ineligible even when every qualified route is unavailable.
            state[CODEX.route_id] = ("hard-quota", tools)
            await until(lambda: discovery.observed(CODEX.route_id) == state[CODEX.route_id])
            held = selected()
            self.assertIsNone(held.route)
            self.assertIn((CODEX.route_id, "hard-quota"), held.rejected)
            self.assertIn((OPENROUTER_PAID.route_id, "openrouter-free-model-required"), held.rejected)

            # Event-driven recovery of the free route needs no discovery restart.
            state[OPENROUTER_FREE.route_id] = ("available", tools)
            await until(lambda: discovery.observed(OPENROUTER_FREE.route_id)
                        == state[OPENROUTER_FREE.route_id])
            self.assertEqual(selected().route, OPENROUTER_FREE)
            self.assertIsNone(selected(pending=True).route)
            self.assertGreaterEqual(min(reads.values()), 2)

        self.assertFalse(discovery.active)
        await discovery.run(normal_start)
        self.assertFalse(discovery.active)
        self.assertIsNone(selected().route)


class ClaimAndEffectConformanceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = authority_fixtures.ExistingJournalTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_native_and_project_lane_offer_one_claim_and_one_unknown_provider_send(self):
        fixture = self.fixture
        lease = fixture.claim()

        # The registered project lane cannot turn the same Linear identity into
        # a second claim even with its own authenticated session and operation ID.
        cloud_offer = fixture.request(
            authority_fixtures.CLOUD,
            name="project-provider-independent-offer",
        )
        with self.assertRaisesRegex(Hold, "shared_issue_needs_reconciliation"):
            authority_fixtures.arun(fixture.b.claim(cloud_offer))
        with fixture.registry.store.transaction(readonly=True) as (_registration, state, _save):
            self.assertEqual(len(state["tasks"]), 1)
            self.assertEqual(next(iter(state["tasks"].values()))["shared_lease"],
                             authority_fixtures.asdict(lease))

        operation = fixture.operation(lease, REQUEST.operation_id)
        pending = authority_fixtures.arun(fixture.a.begin(operation))
        accepted = []

        def accept(intent):
            accepted.append(intent.pending.operation)

        def lose_reply(_intent):
            raise OSError("offline lost provider acknowledgement")

        with self.assertRaises(OSError):
            fixture.store_a.consume_once(
                authority_fixtures.NATIVE,
                pending,
                accept=accept,
                observe_receipt=lose_reply,
            )
        self.assertEqual(accepted, [operation])
        self.assertEqual(authority_fixtures.arun(
            fixture.a.observe_original(operation)).state, "unknown")

        # A healthy provider row is only advice.  The pending original and the
        # shared authority both refuse a new effect or cross-route replay.
        provider = choose(rows=(availability(CODEX),), pending=True)
        self.assertIsNone(provider.route)
        self.assertEqual(provider.hold, "original-operation-reconciliation-required")
        continuation = replace(
            REQUEST,
            intent="continuation",
            route_ids=(OPENROUTER_FREE.route_id,),
            original_route=OPENROUTER_FREE,
        )
        pinned = choose(
            continuation,
            rows=(availability(OPENROUTER_FREE, continuation, "unknown"),
                  availability(CODEX, continuation)),
        )
        self.assertIsNone(pinned.route)
        self.assertEqual(pinned.rejected, ((OPENROUTER_FREE.route_id, "unknown"),))
        with self.assertRaisesRegex(Hold, "shared_original_effect_uncertain"):
            authority_fixtures.arun(fixture.a.begin(
                fixture.operation(lease, "different-provider-original")))

        # The retained original does not stop a different, still-unclaimed issue
        # from using a separately healthy route.
        fresh = replace(
            REQUEST,
            key=replace(REQUEST.key, issue_id=authority_fixtures.OTHER),
            operation_id="independent-fresh-work",
            route_ids=(CODEX.route_id,),
        )
        self.assertEqual(choose(fresh, rows=(availability(CODEX, fresh),),
                                routes=(CODEX,)).route, CODEX)

        # Reconcile exactly the same operation.  Its original becomes a receipt,
        # never another dispatch permit, and the physical acceptance count stays one.
        receipt = authority_fixtures.PINS[5]
        fixture.terminals[(operation, receipt)] = TerminalEffect(
            operation, "verified", receipt)
        terminal = authority_fixtures.arun(fixture.a.reconcile(operation, receipt))
        self.assertEqual(terminal, TerminalEffect(operation, "verified", receipt))
        self.assertEqual(authority_fixtures.arun(fixture.a.begin(operation)), terminal)
        with self.assertRaisesRegex(Hold, "already_consumed"):
            fixture.store_a.consume_once(
                authority_fixtures.NATIVE,
                pending,
                accept=accept,
                observe_receipt=lambda _intent: receipt,
            )
        self.assertEqual(accepted, [operation])

    def test_healthy_provider_cannot_bypass_explicitly_stopped_claim_authority(self):
        fixture = self.fixture
        lease = fixture.claim()
        self.assertEqual(choose(rows=(availability(CODEX),)).route, CODEX)

        fixture.manage("set_stopped", stopped=True)
        with self.assertRaisesRegex(Hold, "shared_admission_stopped"):
            authority_fixtures.arun(fixture.a.begin(
                fixture.operation(lease, "provider-cannot-authorize-effect")))
        with fixture.registry.store.transaction(readonly=True) as (_registration, state, _save):
            task = state["tasks"][authority_fixtures.KEY.identity]
            self.assertEqual(task["operations"], {})


if __name__ == "__main__":
    unittest.main()
