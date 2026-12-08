from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.provider_pool import PoolSelection, ProviderRoute
from uif.stokowski_dynamic_openrouter_author import bind_dynamic_openrouter_author
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint
from uif.stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from uif.stokowski_trial_foo_site import (
    OrdinaryAuthorOwner, OrdinaryAuthorReceiverFactory, select_ordinary_foo_site,
)
from uif.stokowski_trial_openrouter_readback import KEY_SHA256
from uif.stokowski_trial_original import ORDINARY_FIELD
from uif.stokowski_uif1359_composition import OpenRouterAuthorPort


ISSUE = "00000000-0000-4000-8000-000000000004"
IDENTIFIER = "UIF-1359"
SCOPE = "b" * 64
WORKSPACE = Path("/var/lib/uif-stokowski/native-core-workspaces/uif") / IDENTIFIER


class DynamicOpenRouterAuthorTests(unittest.IsolatedAsyncioTestCase):
    def routes(self):
        return tuple(
            ProviderRoute(
                suffix, "openrouter", "opencode", f"vendor/model-{suffix}:free",
                "1" * 64, "2" * 64, KEY_SHA256, "3" * 64,
                "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
                "maldous/uif", frozenset({"author"}),
            )
            for suffix in ("20261201", "20261205")
        )

    @staticmethod
    def scope(route):
        return OrdinaryCoreAuthorScope(WORKSPACE, ISSUE, IDENTIFIER, SCOPE, route.route_id,
                                       ("src/file.py",), 1000, route)

    @staticmethod
    def offer(route):
        return ExactOpenRouterOffer(route.model, route.model.removesuffix(":free"), "Vendor", "vendor",
                                    "endpoint", "author", "e" * 64, 20.0, 30.0)

    def intent(self, route):
        return dict(role="author", route_id=route.route_id, client=route.client, model=route.model,
                    invocation="1" * 32, selected_route={**asdict(route), "roles": ["author"]},
                    openrouter_offer=asdict(self.offer(route)))

    def test_receiver_uses_retained_full_route_for_each_model_not_ambient_selection(self):
        a, b = self.routes()
        oa, ob = (OrdinaryAuthorOwner(self.scope(route), Mock()) for route in (a, b))
        endpoint = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / ISSUE / "owner.sock",
                                          0, 1000, ISSUE, SCOPE)
        resolver = Mock(side_effect=lambda route, offer: {a: oa, b: ob}[route])
        factory = OrdinaryAuthorReceiverFactory(
            endpoint, WORKSPACE, Path("/var/lib/uif-ordinary-author") / ISSUE / "receipts", resolver,
        )
        prefix = "uif.stokowski_trial_foo_site"
        with (patch(prefix + ".os.geteuid", return_value=0),
              patch(prefix + "._protected_directory"),
              patch(prefix + ".read_settlement") as read):
            for route, owner in ((a, oa), (b, ob)):
                read.return_value = {ORDINARY_FIELD: dict(
                    issue_id=ISSUE, identifier=IDENTIFIER, workspace=str(WORKSPACE),
                    scope=SCOPE, disposition="unresolved", intent=self.intent(route),
                )}
                self.assertIs(select_ordinary_foo_site(factory, object()).ordinary_owner, owner)
                resolver.assert_called_with(route, self.offer(route))
            resolver.return_value = oa
            resolver.side_effect = None
            with self.assertRaises(UnconfirmedTurn):
                select_ordinary_foo_site(factory, object())
            read.return_value[ORDINARY_FIELD]["scope"] = "f" * 64
            resolver.reset_mock()
            with self.assertRaises(UnconfirmedTurn):
                select_ordinary_foo_site(factory, object())
            resolver.assert_not_called()

    async def test_dynamic_sender_retains_exact_core_original_before_receiver(self):
        a, b = self.routes()
        staged = NativeStage(ISSUE, IDENTIFIER, "investigate", "author", 1, 0, SCOPE,
                             "workspace-write", WORKSPACE)
        ports = {route: OpenRouterAuthorPort(
            route, SimpleNamespace(upstream="vendor"), None, None, "", "", None, None, 64,
            route.model, route.model, {},
        ) for route in (a, b)}
        resolve = AsyncMock(side_effect=lambda stage, route, offer: (self.scope(route), ports[route]))

        class Core:
            project_name = "UIF"

            def _settlement_path(self, issue):
                return WORKSPACE

            def _save_settlement(self, issue, record):
                return record

        issue = SimpleNamespace(id=ISSUE, identifier=IDENTIFIER)
        prefix = "uif.stokowski_dynamic_openrouter_author"
        with (
            patch(prefix + ".bind_ordinary_author_port", side_effect=lambda port, *_: port) as bind,
            patch(prefix + ".reserve_openrouter_author_sender", new_callable=AsyncMock) as reserve_sender,
            patch("uif.stokowski_trial_original.read_settlement", return_value={}) as read,
        ):
            reserve = bind_dynamic_openrouter_author(SimpleNamespace(Orchestrator=Core), object(), resolve)
            for route in (a, b):
                choice = PoolSelection(route, SimpleNamespace(openrouter_offer=self.offer(route)), None)
                self.assertIsNotNone(await reserve(staged, choice))
                resolve.assert_awaited_with(staged, route, self.offer(route))
                self.assertEqual(bind.call_args.args[1].route, route)
                record = dict(state="investigate", issue_id=ISSUE, scope_sha256=SCOPE,
                              identifier=IDENTIFIER, run=1, attempt=0, provider_intent=self.intent(route))
                self.assertEqual(Core()._save_settlement(issue, record)[ORDINARY_FIELD]["intent"], self.intent(route))
            prior = dict(record[ORDINARY_FIELD])
            read.return_value = {ORDINARY_FIELD: prior}
            record = dict(record, provider_intent=dict(self.intent(b), invocation="2" * 32))
            with self.assertRaises(Unavailable):
                Core()._save_settlement(issue, record)
            self.assertEqual(reserve_sender.await_count, 2)
