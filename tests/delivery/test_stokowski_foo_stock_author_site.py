from dataclasses import replace
from types import SimpleNamespace as Row
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_foo_stock_author_site as site
from uif.provider_discovery import Adapter
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy


class StockAuthorSiteTest(TestCase):
    def setUp(self):
        self.route = ProviderRoute(
            "private-author", "codex", "codex", "fixture-model", "1"*64, "2"*64,
            "3"*64, "4"*64, "00000000-0000-4000-8000-000000000001",
            "00000000-0000-4000-8000-000000000002", "maldous/uif", frozenset({"author"}),
        )
        self.grant = AsyncMock()
        self.isolation = AsyncMock()
        self.reader = Mock()
        self.placement = Mock()
        self.sender = site.FooStockAuthorSender(
            "uif1359-stock-writer-fixture", self.route, object.__new__(StockCodexBinding),
            Mock(), Mock(), self.isolation, "fixture", 60,
            Adapter(self.route, AsyncMock(), Mock()), self.grant, StockThreadToolPolicy(frozenset()),
        )

    def build(self, sender=None):
        return site.build_enrolled_foo_stock_author_ports(
            composition=object(), installation_sha256="a"*64, release_sha256="b"*64,
            read_control_decision=self.reader, observe_workspace=self.placement,
            sender=self.sender if sender is None else sender,
        )

    def test_protected_sender_mount_uses_existing_ports_and_exact_terminal(self):
        with patch.object(site, "build_enrolled_foo_author_ports") as native, \
             patch.object(site, "prepare_foo_writer_release") as prepare:
            self.assertIs(self.build(), native.return_value)
            prepare.assert_not_called()
            args = native.call_args.kwargs
            self.assertIs(args["read_control_decision"], self.reader)
            self.assertIs(args["observe_workspace"], self.placement)
            candidate, pub = object(), object()
            self.assertIs(args["prepare_release"](candidate, pub), prepare.return_value.return_value)
            prepare.assert_called_once()
            self.assertIs(prepare.call_args.args[0], candidate)
            self.assertIs(prepare.call_args.kwargs["read_author_grant"], self.grant)
            self.assertIs(prepare.call_args.kwargs["verify_enrolled_policy"], self.isolation)
            prepare.return_value.assert_called_once_with(pub)
            scope = Row(workspace_id=self.route.workspace_id, project_id=self.route.project_id)
            admission = Row(assignment=Row(scope=Row(key=scope)))
            receipt = {"route_id": self.route.route_id, "client": self.route.client,
                       "model": self.route.model, "role": "author"}
            self.assertIs(args["resolve_terminal_route"](admission, receipt), self.route)
            self.assertIsNone(args["resolve_terminal_route"](admission, dict(receipt, role="assess")))
            scope.project_id = "other"
            self.assertIsNone(args["resolve_terminal_route"](admission, receipt))
            self.grant.assert_not_awaited()
            self.isolation.assert_not_awaited()

    def test_will_not_substitute_assessor_or_omit_tool_policy(self):
        with patch.object(site, "build_enrolled_foo_author_ports") as native:
            for sender in (replace(self.sender, thread_tool_policy=None),
                           replace(self.sender, route=replace(self.route, roles=frozenset({"assess"}))),
                           replace(self.sender, read_author_grant=None)):
                with self.assertRaises(ValueError):
                    self.build(sender)
            native.assert_not_called()

    def test_shared_author_ports_require_the_same_enrolled_account(self):
        from uif.stokowski_dynamic_roster import ProviderEnrollment
        from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts

        route = self.route
        enrollment = ProviderEnrollment(
            route.provider, route.client, route.client_build_sha256,
            route.account_sha256, route.credential_epoch_sha256,
            route.workspace_id, route.project_id, route.repository, route.roles)
        ports = site.stock_author_roster_ports(self.sender, enrollment=enrollment)
        self.assertIs(type(ports), FooAuthorSenderPorts)
        self.assertIs(ports.enrollment, enrollment)
        with self.assertRaises(ValueError):
            site.stock_author_roster_ports(
                self.sender, enrollment=replace(enrollment, account_sha256="f"*64))
        with self.assertRaises(ValueError):
            site.stock_author_roster_ports(
                self.sender, enrollment=replace(enrollment, roles=frozenset({"assess", "author"})))
        self.grant.assert_not_awaited()
        self.isolation.assert_not_awaited()


from dataclasses import replace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_writer_site as writer_fixtures
from uif.stokowski_dynamic_roster import QualifiedModelRoster
from uif.stokowski_foo_stock_author_site import (
    StockAuthorMetadata, build_private_stock_author_sender_ports, read_private_stock_author_metadata,
)
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy


MOD = "uif.stokowski_foo_stock_author_site"


class PrivateStockAuthorMetadataSiteTests(IsolatedAsyncioTestCase):
    def fixture(self):
        original = writer_fixtures.FooWriterSiteTests()
        original.setUp()
        base = replace(original.base, model_roster=QualifiedModelRoster(clock=lambda: 10))
        grant, terminal = AsyncMock(), Mock()
        options = {key: value for key, value in original.inputs.items() if key != "capture_authority"}
        options.update(read_author_grant=grant, read_terminal_route=terminal,
                       qualified_capabilities=frozenset({"author-general-coding"}),
                       thread_tool_policy=StockThreadToolPolicy(frozenset()))
        return original, base, grant, terminal, options

    async def test_real_writer_assembly_feeds_roster_without_calls_or_static_replacement(self):
        fixture, base, grant, terminal, options = self.fixture()
        ports = build_private_stock_author_sender_ports(**options)
        mounted = ports.prepare_release(base, Mock())
        self.assertIsNone(mounted.stock_author)
        self.assertEqual(mounted.observe_owner.routes, base.observe_owner.routes)
        self.assertEqual(mounted.discovery.adapters, base.discovery.adapters)
        grant.assert_not_called()
        fixture.inputs["verify_enrolled_policy"].assert_not_called()
        with patch(MOD + ".read_private_stock_author_metadata", new=AsyncMock(
            return_value=StockAuthorMetadata(fixture.route, 10, 30),
        )) as read:
            result = await mounted.discovery.diagnostics[-1].read()
        self.assertEqual(result, {"qualified_models": 1})
        read.assert_awaited_once()
        port = read.await_args.args[0]
        self.assertIs(port.stock, fixture.stock)
        self.assertIs(port.thread_tool_policy, options["thread_tool_policy"])
        self.assertIs(ports.read_terminal_route, terminal)
        grant.assert_not_awaited()

    async def test_missing_control_source_rejects_assembly_without_ambient_fallback(self):
        _, _, _, _, options = self.fixture()
        with self.assertRaisesRegex(ValueError, "original readers"):
            build_private_stock_author_sender_ports(**{**options, "read_author_grant": None})

    async def test_metadata_checks_both_account_and_login_sides_without_turn(self):
        fixture, base, _, _, options = self.fixture()
        ports = build_private_stock_author_sender_ports(**options)
        mounted = ports.prepare_release(base, Mock())
        captured = []
        async def capture(port, **_):
            captured.append(port)
            return None
        with patch(MOD + ".read_private_stock_author_metadata", new=capture):
            await mounted.discovery.diagnostics[-1].read()
        port = captured[0]
        fixture.stock._connection_error = ConnectionError
        connection = AsyncMock()
        fixture.stock._connect = Mock(return_value=AsyncMock())
        fixture.stock._connect.return_value.__aenter__.return_value = connection
        rpc = AsyncMock()
        with (patch(MOD + "._socket_identity", return_value=1),
              patch(MOD + "._binary_matches", return_value=True),
              patch(MOD + "._StockRPC", return_value=rpc),
              patch(MOD + "._verify_private_login", new_callable=AsyncMock) as login,
              patch(MOD + "._account", new_callable=AsyncMock) as account,
              patch(MOD + "._read_pages", new=AsyncMock(return_value={fixture.route.model}))):
            result = await read_private_stock_author_metadata(port, clock=lambda: 10)
        self.assertEqual(result, StockAuthorMetadata(fixture.route, 10, 40))
        self.assertEqual(login.await_count, 2)
        self.assertEqual(account.await_count, 2)
        self.assertTrue(all(call.kwargs == {"allowance": True} for call in account.await_args_list))
        self.assertEqual([call.args[0] for call in rpc.request.await_args_list], ["initialize"])
        self.assertEqual(rpc.request.await_args.args[1]["capabilities"], {"experimentalApi": True})
