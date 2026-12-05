from dataclasses import replace
from pathlib import Path
import stat
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from uif import stokowski_foo_writer_site as site
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_native_stock_author import StockNativeAuthorPort
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class FooWriterSiteTests(TestCase):
    release = "uif1359-stock-writer-fixture"

    def setUp(self):
        self.route = ProviderRoute(
            "stock-author", "codex", "codex", "fixture-model", "1" * 64, "2" * 64,
            "3" * 64, "4" * 64, "00000000-0000-4000-8000-000000000001",
            "00000000-0000-4000-8000-000000000002", "maldous/uif", frozenset({"author"}),
        )
        assessment = replace(self.route, route_id="existing-assessment", roles=frozenset({"assess"}))
        self.assessment_adapter = Adapter(assessment, AsyncMock(), lambda *_: None)
        owner = OrdinaryRouteOwner(
            site._NATIVE_ROOT, self.route.workspace_id, self.route.project_id,
            self.route.repository, "a" * 40, (assessment,), frozenset({"author", "publish"}),
        )
        discovery = NormalProviderDiscovery((self.assessment_adapter,), clock=lambda: 10, interval=30, timeout=5)
        self.base = MixedRoutingRelease(discovery, owner)
        self.author_adapter = Adapter(self.route, AsyncMock(), lambda *_: None)
        # This fixture checks installation wiring only. The production
        # binding constructor and socket transport are covered separately.
        self.stock = object.__new__(StockCodexBinding)
        self.stock.route = StockCodexRoute(model=self.route.model, user_id="fixture-user", plan_type="pro")
        self.stock.socket_path = f"/run/{self.release}/app.sock"
        self.inputs = {
            "release": self.release, "route": self.route, "stock": self.stock,
            "owner_pid": lambda: 1, "credential_epoch": lambda: self.route.credential_epoch_sha256,
            "verify_enrolled_policy": AsyncMock(), "capture_authority": AsyncMock(),
            "limit_id": "fixture", "max_turn_seconds": 60,
        }

    def test_installer_composes_enrolled_author_and_preserves_existing_routes(self):
        installer = site.bind_foo_writer_site(self.base, author_adapter=self.author_adapter, **self.inputs)
        orchestrator, publication = object(), object()
        with patch("uif.stokowski_mixed_routing.install_provider_roster") as roster, patch(
            "uif.stokowski_mixed_routing.install_prepared_author"
        ), patch.object(site, "bind_stock_native_author", wraps=site.bind_stock_native_author) as writer:
            installer(orchestrator, publication)
        owner, actual_publication = writer.call_args.args
        self.assertIs(actual_publication, publication)
        self.assertEqual(owner.routes, (*self.base.observe_owner.routes, self.route))
        self.assertEqual(owner.native_roles, frozenset({"publish"}))
        actual_orchestrator, actual_publication, discovery, *_ = roster.call_args.args
        self.assertIs(actual_orchestrator, orchestrator)
        self.assertIs(actual_publication, publication)
        self.assertEqual(discovery.adapters, (self.assessment_adapter, self.author_adapter))
        self.assertIsNone(self.base.stock_author)
        self.inputs["verify_enrolled_policy"].assert_not_awaited()
        self.inputs["capture_authority"].assert_not_awaited()

    def test_no_ambient_listener_or_unenrolled_writer(self):
        with self.assertRaisesRegex(ValueError, "enrolled author discovery"):
            site.bind_foo_writer_site(self.base, **self.inputs)
        self.stock.socket_path = "/run/uif-stokowski-stock-codex/app.sock"
        with self.assertRaisesRegex(ValueError, "private candidate"):
            site.bind_foo_writer_site(self.base, author_adapter=self.author_adapter, **self.inputs)

    def test_pre_enrolled_writer_can_bind_without_replacing_owner(self):
        owner = replace(self.base.observe_owner, routes=(*self.base.observe_owner.routes, self.route),
                        native_roles=frozenset({"publish"}))
        base = replace(self.base, observe_owner=owner, discovery=NormalProviderDiscovery(
            (self.assessment_adapter, self.author_adapter), clock=lambda: 10, interval=30, timeout=5,
        ))
        install = site.bind_foo_writer_site(base, **self.inputs)
        with patch.object(site, "bind_mixed_routing") as mixed:
            install(object(), object())
        prepared = mixed.call_args.args[0]
        self.assertIs(prepared.observe_owner, owner)
        self.assertIs(prepared.discovery, base.discovery)
        self.assertIsInstance(prepared.stock_author, StockNativeAuthorPort)

    def test_candidate_listener_parent_allows_root_management_without_replacement(self):
        listener = Path("/run") / self.release / "app.sock"
        runtime = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_gid=0, st_dev=1, st_ino=1)
        parent = SimpleNamespace(st_mode=stat.S_IFDIR | 0o750, st_uid=0, st_gid=0, st_dev=1, st_ino=2)
        endpoint = SimpleNamespace(st_mode=stat.S_IFSOCK | 0o660, st_uid=1000, st_gid=1000, st_dev=1, st_ino=3)
        metadata = {listener.parent.parent: runtime, listener.parent: parent, listener: endpoint}
        with patch.object(Path, "lstat", side_effect=metadata.__getitem__, autospec=True):
            self.assertEqual(site._private_socket_identity(listener), (1, 1, 1, 2, 1, 3))
            parent.st_mode |= 0o001
            endpoint.st_mode |= 0o002
            self.assertIsNone(site._private_socket_identity(listener))
            endpoint.st_mode &= ~0o002
            parent.st_mode |= 0o020
            self.assertIsNone(site._private_socket_identity(listener))
            parent.st_mode = stat.S_IFLNK | 0o750
            self.assertIsNone(site._private_socket_identity(listener))
