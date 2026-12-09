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
