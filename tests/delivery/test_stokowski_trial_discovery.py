from pathlib import Path
from types import SimpleNamespace as Record
import unittest
from unittest.mock import AsyncMock, patch

from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_trial_discovery import bind_trial_discovery


class TrialDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_readiness_cannot_replace_enrolled_evidence(self):
        roles = ("author", "review", "publish")
        routes = [
            ProviderRoute(role, role, role, role, *("a" * 64,) * 4,
                          "workspace", "project", "maldous/uif", frozenset({role}))
            for role in roles
        ]
        readers = [AsyncMock(return_value=object()) for role in roles]
        adapters = tuple(Adapter(route, reader, lambda *_: None)
                         for route, reader in zip(routes, readers))
        release = Record(
            discovery=NormalProviderDiscovery(adapters, clock=lambda: 0, interval=2, timeout=1),
            author_endpoint=Record(path=Path("/nonexistent-socket"), owner_uid=0, client_uid=1000),
            github=object(),
            ports=Record(author=Record(route=routes[0]), reviewer=Record(route=routes[1], sender=Record(host="", port=0, role="review")),
                         publisher=Record(route=routes[2])),
        )
        credential = AsyncMock(return_value=False)
        discovery = bind_trial_discovery(release, credential)
        prefix = "uif.stokowski_trial_discovery."
        with (
            patch(prefix + "os.geteuid", return_value=1000),
            patch(prefix + "_protected_path", return_value=True),
            patch(prefix + "_reviewer_active", return_value=False) as review,
            patch(prefix + "_valid_binding", return_value=False) as publish,
        ):
            for adapter in discovery.adapters:
                self.assertIsNone(await adapter.read())
            for reader in readers:
                reader.assert_not_awaited()
            credential.return_value = True
            review.return_value = publish.return_value = True
            for adapter, reader in zip(discovery.adapters, readers):
                self.assertIs(await adapter.read(), reader.return_value)
                reader.assert_awaited_once()
        release.discovery = NormalProviderDiscovery((), clock=lambda: 0, interval=2, timeout=1)
        discovery = bind_trial_discovery(release, None)
        self.assertEqual(tuple(adapter.route for adapter in discovery.adapters), tuple(routes))
        for adapter in discovery.adapters:
            self.assertIsNone(await adapter.read())
            self.assertIsNone(adapter.project(None, object()))
            self.assertFalse(adapter.capabilities(None, object()))

    def test_account_evidence_denies_stale_paid_wrong_identity_and_missing(self):
        from uif.stokowski_trial_openrouter_readback import MODEL, eligible

        row = dict(model=MODEL, observed_at=100, same_key=True, zero_cap=True,
                   byok_in_cap=True, headroom=True, prompt_zero=True,
                   completion_zero=True, request_price="unreported")
        self.assertTrue(eligible(row, 189))
        self.assertFalse(eligible(row, 190))
        self.assertFalse(eligible(row, 99))
        self.assertFalse(eligible(None, 101))
        for field, value in (
            ("model", "other"), ("same_key", False), ("zero_cap", False),
            ("byok_in_cap", False), ("headroom", False), ("prompt_zero", False),
            ("request_price", "nonzero"),
        ):
            self.assertFalse(eligible({**row, field: value}, 101), field)

    def test_qwen_active_without_enough_lifetime_is_unavailable(self):
        from uif.stokowski_llamacpp_sender import LlamaCppSender
        from uif.stokowski_trial_discovery import _reviewer_active

        sender = LlamaCppSender("127.0.0.1", 18969, "qwen3:8b", "review", 2048, 60)
        properties = "ActiveState=active\nActiveEnterTimestampMonotonic=1000000000\nRuntimeMaxUSec=5min\n"
        prefix = "uif.stokowski_trial_discovery."
        with (
            patch(prefix + "subprocess.run", return_value=Record(stdout=properties)),
            patch(prefix + "time.monotonic", return_value=1100) as clock,
        ):
            self.assertTrue(_reviewer_active(sender))
            clock.return_value = 1270
            self.assertFalse(_reviewer_active(sender))
