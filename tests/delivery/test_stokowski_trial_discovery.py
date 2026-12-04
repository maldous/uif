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
            author_endpoint=Record(path=None, owner_uid=0, client_uid=1000),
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
