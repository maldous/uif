from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.handoff_store import digest
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_dynamic_roster import QualifiedModelRoster
from uif.stokowski_foo_openai_assess_feed import mount_openai_assess_owner
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class OwnerFeedTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 10
        clock = lambda: self.now
        self.roster = QualifiedModelRoster(clock=clock)
        self.release = MixedRoutingRelease(NormalProviderDiscovery((), clock=clock, interval=30, timeout=10),
            OrdinaryRouteOwner(Path("/tmp/test"), "workspace", "project", "maldous/uif",
                "a"*40, ()))
        self.touch = AsyncMock()
        self.credential = "a"*64
        self.build = "b"*64
        self.price = "c"*64
        self.read = AsyncMock()
        self.scope = frozenset({"prior", "second"})

    def status(self, model="prior", **changes):
        return {"model": model, "at": self.now, "until":self.now+20, "usable":True,
                "daily_limit_microusd":1_000_000, "remaining_microusd":100,
                "policy":"foo-openai-assess-usd1-utc-day/1", "utc_day":"2026-12-09",
                "observed_at":"observed", "credential_epoch": self.credential,
                "price_evidence_sha256": self.price, **changes}

    def compose(self, release, models):
        self.assertEqual(len(models), 1)
        model, = models
        route = ProviderRoute("openai-capped-assess-"+sha256(model.encode()).hexdigest()[:16],
                              "openai-responses-capped", "responses", model, self.build,
                              digest({"organization":"exact-org"}), self.credential, "d"*64,
                              "workspace", "project", "maldous/uif", frozenset({"assess"}))
        return replace(release, discovery=NormalProviderDiscovery(
            (Adapter(route, self.touch, lambda a, b: None),), clock=release.discovery.clock, interval=30, timeout=10),
            hosted=((route, self.touch),))

    def mount(self):
        return mount_openai_assess_owner(self.release, roster=self.roster, compose_capped=self.compose,
                  read_owner=self.read, price_upper=lambda model, tokens:99, price_digest=self.price,
                  model_scope=self.scope, organization="exact-org", credential_epoch=self.credential,
                  owner_sha=self.build, max_output_tokens=8192).discovery.diagnostics[-1]

    def snapshot(self):
        return {entry[1].route.model for entry in self.roster._current().values()}

    async def test_existing_single_then_dynamic_shared_ledger_models(self):
        reader = self.mount()
        for status, expected in (
            (self.status(), {"prior"}),
            ((self.status(), self.status("second")), {"prior", "second"}),
            ((self.status("second"),), {"second"}),
            ((), set()),
        ):
            self.now += 1
            self.read.return_value = status
            self.assertEqual(await reader.read(), {"qualified_models": len(expected)})
            self.assertEqual(self.snapshot(), expected)
        self.touch.assert_not_called()

    async def test_unknown_and_wrong_policy_cannot_renew(self):
        reader = self.mount()
        self.read.return_value = self.status()
        self.assertEqual(await reader.read(), {"qualified_models": 1})
        for status in (self.status("unknown"), self.status(daily_limit_microusd=2_000_000),
                       self.status(credential_epoch="z"*64), self.status(price_evidence_sha256="z"*64),
                       (self.status(), self.status("second", remaining_microusd=1000)),
                       (self.status(), self.status())):
            self.now += 1
            self.read.return_value = status
            self.assertIsNone(await reader.read())
        self.now = 31
        self.assertEqual(self.snapshot(), set())
        self.touch.assert_not_called()

    async def test_budget_below_the_full_request_withdraws(self):
        reader = self.mount()
        self.read.return_value = self.status()
        await reader.read()
        self.now += 1
        self.read.return_value = self.status(remaining_microusd=98)
        self.assertEqual(await reader.read(), {"qualified_models": 0})
        self.assertEqual(self.snapshot(), set())
        self.touch.assert_not_called()
