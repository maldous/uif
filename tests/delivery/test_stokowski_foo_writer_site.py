import asyncio
from dataclasses import replace
import hashlib
from pathlib import Path
import stat
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_foo_core_review_site as review_site
from uif import stokowski_foo_writer_site as site
from uif import stokowski_mixed_routing as mixed
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_native_guarded_review import GuardedNativeReviewPort
from uif.stokowski_native_stock_assessment import bind_stock_native_assessment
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

    def test_assessment_site_mounts_existing_roster_and_enrolled_author_once(self):
        orchestrator, publication = object(), object()
        with patch.object(site, "bind_mixed_routing", wraps=mixed.bind_mixed_routing) as mixed_binding, patch(
            "uif.stokowski_mixed_routing.install_provider_roster"
        ) as roster, patch("uif.stokowski_mixed_routing.install_prepared_author"):
            authored = site.install_foo_writer_on_roster(
                self.base, orchestrator, publication,
                writer_inputs={**self.inputs, "author_adapter": self.author_adapter},
            )
        mixed_binding.assert_called_once_with(authored)
        roster.assert_called_once()
        self.assertEqual(roster.call_args.args[2].adapters, (self.assessment_adapter, self.author_adapter))
        self.assertIs(roster.call_args.args[0], orchestrator)
        self.assertIs(roster.call_args.args[1], publication)
        self.assertIsNone(self.base.stock_author)
        self.assertIsInstance(authored.stock_author, StockNativeAuthorPort)

    def test_assessment_site_does_not_fall_back_after_invalid_writer_inputs(self):
        orchestrator, publication = object(), object()
        with patch.object(site, "bind_mixed_routing") as mixed_binding:
            with self.assertRaisesRegex(ValueError, "enrolled author discovery"):
                site.install_foo_writer_on_roster(
                    self.base, orchestrator, publication, writer_inputs=self.inputs,
                )
            mixed_binding.assert_not_called()
            self.assertIs(site.install_foo_writer_on_roster(self.base, orchestrator, publication), self.base)
        mixed_binding.assert_called_once_with(self.base)
        mixed_binding.return_value.assert_called_once_with(orchestrator, publication)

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

    def test_writer_finalizer_and_current_review_share_one_native_installation(self):
        review_route = replace(self.route, route_id="guarded-review", model="review-model",
                               account_sha256="e" * 64, roles=frozenset({"review"}))
        review_adapter = Adapter(review_route, AsyncMock(), Mock())
        assessment_route = replace(self.route, route_id="stock-assessment", roles=frozenset({"assess"}))
        owner = replace(self.base.observe_owner,
                        routes=(*self.base.observe_owner.routes, review_route, assessment_route))
        assessment_stock = object.__new__(StockCodexBinding)
        assessment_stock.route = self.stock.route
        assessment_stock.socket_path = "/run/fixture-stock-assessment/app.sock"
        assessment = bind_stock_native_assessment(
            owner, route=assessment_route, stock=assessment_stock, owner_pid=lambda: 2,
            credential_epoch=Mock(), assert_isolated=AsyncMock(), limit_id="fixture", max_turn_seconds=30,
        )
        base = replace(self.base, observe_owner=owner, stock_assessment=assessment,
                       discovery=NormalProviderDiscovery((self.assessment_adapter, review_adapter),
                                                         clock=lambda: 10, interval=30, timeout=5))
        finalize = site.prepare_foo_writer_release(base, author_adapter=self.author_adapter, **self.inputs)
        publication = object()
        authored = finalize(publication)
        self.assertIsNone(base.stock_author)
        self.assertIsInstance(authored.stock_author, StockNativeAuthorPort)
        self.assertEqual(authored.observe_owner.routes, (*owner.routes, self.route))
        self.assertEqual(authored.observe_owner.native_roles, frozenset({"publish"}))
        self.assertIs(authored.stock_assessment.owner, authored.observe_owner)
        self.assertIs(assessment.owner, owner)

        async def native(*args):
            return None

        class Core:
            start = _run_worker = _prepare_working_source = _resume_settlement = native
            _new_settlement = dict

        class MultiCore:
            start = native

        orchestrator = SimpleNamespace(Orchestrator=Core, MultiOrchestrator=MultiCore, run_turn=native)
        port = GuardedNativeReviewPort(review_route, "f" * 64, AsyncMock(), AsyncMock(), core_pool_owner=Mock())
        endpoint = OwnerEndpoint(Path("/run/fixture-current-native/review-pool.sock"), 1000)
        with patch.object(review_site, "bind_foo_core_review_port", return_value=port) as port_builder, \
             patch.object(review_site, "bind_current_native_pool_review_ingress") as ingress, \
             patch.object(review_site, "bind_mixed_routing", wraps=mixed.bind_mixed_routing) as mixed_binding, \
             patch.object(mixed, "install_provider_roster", wraps=mixed.install_provider_roster) as roster, \
             patch.object(mixed, "install_prepared_author", wraps=mixed.install_prepared_author) as prepared, \
             patch.object(mixed, "install_guarded_review_recovery", wraps=mixed.install_guarded_review_recovery) as recover:
            install = review_site.bind_foo_core_review_site(
                authored, config={}, stock=assessment_stock, projects=("UIF",), route=review_route,
                release_sha256="1" * 64, pool_endpoint=endpoint,
            )
            self.assertIs(orchestrator.run_turn, native)
            install(orchestrator, publication)
            port_builder.assert_called_once()
            self.assertIs(ingress.call_args.kwargs["core_owner"], port.core_pool_owner)
            mixed_binding.assert_called_once()
            final = mixed_binding.call_args.args[0]
            self.assertIs(final.stock_author, authored.stock_author)
            self.assertIs(final.guarded_review, port)
            self.assertIs(final.observe_owner, authored.observe_owner)
            self.assertIs(final.stock_assessment.owner, final.observe_owner)
            roster.assert_called_once()
            discovery = roster.call_args.args[2]
            self.assertEqual(tuple(adapter.route for adapter in discovery.adapters),
                             (self.assessment_adapter.route, review_route, self.route, assessment_route))
            self.assertIs(discovery.adapters[0], self.assessment_adapter)
            self.assertIs(discovery.adapters[2], self.author_adapter)
            prepared.assert_called_once()
            recover.assert_called_once_with(orchestrator, publication, port)
            self.assertIs(Core.start.__wrapped__, native)
            self.assertIs(MultiCore.start.__wrapped__, native)
            self.assertIs(Core._run_worker.__wrapped__, native)
            self.assertIs(Core._resume_settlement.__wrapped__, native)
            self.assertIs(orchestrator.run_turn.__wrapped__.__wrapped__, native)
            with self.assertRaisesRegex(ValueError, "Expected the separately enrolled Foo stock writer"):
                site.prepare_foo_writer_release(authored, author_adapter=self.author_adapter, **self.inputs)
        self.inputs["verify_enrolled_policy"].assert_not_awaited()
        self.inputs["capture_authority"].assert_not_awaited()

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

    def native_alias_fixture(self):
        listener = Path("/run") / self.release / "app.sock"
        daemon = Path("/tmp/codex-daemon-1000")
        target = daemon / hashlib.sha256(str(listener).encode()).hexdigest()

        def metadata(mode, uid, inode):
            return SimpleNamespace(st_mode=mode, st_uid=uid, st_gid=uid, st_dev=1, st_ino=inode)

        entries = {
            Path("/run"): metadata(stat.S_IFDIR | 0o755, 0, 1),
            listener.parent: metadata(stat.S_IFDIR | 0o750, 0, 2),
            listener: metadata(stat.S_IFLNK | 0o777, 1000, 3),
            Path("/tmp"): metadata(stat.S_IFDIR | 0o1777, 0, 4),
            daemon: metadata(stat.S_IFDIR | 0o700, 1000, 5),
            target: metadata(stat.S_IFSOCK | 0o600, 1000, 6),
        }
        return listener, target, entries

    def test_native_codex_alias_authenticates_both_endpoints(self):
        listener, target, entries = self.native_alias_fixture()
        with patch.object(Path, "lstat", side_effect=entries.__getitem__, autospec=True), patch.object(
            site.os, "readlink", return_value=str(target)
        ):
            identity = site._private_socket_identity(listener)
            self.assertEqual(identity, (1, 1, 1, 2, 1, 3, 1, 4, 1, 5, 1, 6))
            entries[listener].st_ino += 10
            self.assertNotEqual(site._private_socket_identity(listener), identity)
            entries[listener].st_ino -= 10
            entries[target].st_ino += 10
            self.assertNotEqual(site._private_socket_identity(listener), identity)

    def test_native_alias_rejects_arbitrary_and_cross_account_targets(self):
        listener, target, entries = self.native_alias_fixture()
        for other in ("/tmp/arbitrary.sock", str(target).replace("1000", "1001"),
                      str(target.parent / ("f" * 64)), "../" + target.name):
            with self.subTest(target=other), patch.object(
                Path, "lstat", side_effect=entries.__getitem__, autospec=True
            ), patch.object(site.os, "readlink", return_value=other):
                self.assertIsNone(site._private_socket_identity(listener))

    def test_native_alias_rejects_unprotected_or_foreign_metadata(self):
        listener, target, _ = self.native_alias_fixture()
        cases = (
            (listener, "st_uid", 0),
            (listener.parent, "st_mode", stat.S_IFDIR | 0o777),
            (listener.parent, "st_mode", stat.S_IFLNK | 0o750),
            (Path("/run"), "st_mode", stat.S_IFLNK | 0o755),
            (Path("/tmp"), "st_mode", stat.S_IFDIR | 0o777),
            (Path("/tmp"), "st_mode", stat.S_IFLNK | 0o1777),
            (Path("/tmp"), "st_uid", 1000),
            (target.parent, "st_uid", 1001),
            (target.parent, "st_mode", stat.S_IFDIR | 0o750),
            (target.parent, "st_mode", stat.S_IFLNK | 0o700),
            (target, "st_uid", 0),
            (target, "st_mode", stat.S_IFSOCK | 0o660),
            (target, "st_mode", stat.S_IFLNK | 0o600),
        )
        for path, field, value in cases:
            _, _, entries = self.native_alias_fixture()
            setattr(entries[path], field, value)
            with self.subTest(path=path, field=field, value=value), patch.object(
                Path, "lstat", side_effect=entries.__getitem__, autospec=True
            ), patch.object(site.os, "readlink", return_value=str(target)):
                self.assertIsNone(site._private_socket_identity(listener))

    def test_native_alias_rejects_invisible_target(self):
        listener, target, entries = self.native_alias_fixture()

        def lstat(path):
            if path == target:
                raise FileNotFoundError(path)
            return entries[path]

        with patch.object(Path, "lstat", side_effect=lstat, autospec=True), patch.object(
            site.os, "readlink", return_value=str(target)
        ):
            self.assertIsNone(site._private_socket_identity(listener))

    def test_native_alias_policy_recheck_accepts_only_unchanged_endpoints(self):
        for replaced in (None, "alias", "target"):
            listener, target, entries = self.native_alias_fixture()

            async def verify(*_):
                if replaced is not None:
                    entries[listener if replaced == "alias" else target].st_ino += 10
                return True

            self.inputs["verify_enrolled_policy"] = AsyncMock(side_effect=verify)
            with patch.object(site, "bind_stock_writer_isolation") as isolation:
                site.bind_foo_writer_site(self.base, author_adapter=self.author_adapter, **self.inputs)
            current_policy = isolation.call_args.kwargs["verify_enrolled_policy"]
            with self.subTest(replaced=replaced), patch.object(
                Path, "lstat", side_effect=entries.__getitem__, autospec=True
            ), patch.object(site.os, "readlink", return_value=str(target)):
                self.assertEqual(asyncio.run(current_policy(object(), 123)), replaced is None)
            self.inputs["verify_enrolled_policy"].assert_awaited_once()
