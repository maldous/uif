import asyncio
from contextlib import contextmanager
from dataclasses import replace
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif import stokowski_foo_core_review_site as site
from uif.handoff_store import Hold
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class FooCoreReviewSiteTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.route = ProviderRoute("guarded", "codex", "codex", "included-review", "1"*64, "2"*64,
                                   "3"*64, "4"*64, "workspace", "project", "maldous/uif", frozenset({"review"}))
        self.reader = Adapter(self.route, AsyncMock(return_value="quota proof"), Mock(return_value="projected"))
        self.other = Adapter(replace(self.route, route_id="other", roles=frozenset({"assess"})),
                             AsyncMock(return_value="other quota proof"), Mock())
        self.discovery = NormalProviderDiscovery((self.reader, self.other), clock=lambda: 1, interval=1, timeout=1)
        owner = OrdinaryRouteOwner(Path("/work/uif"), "workspace", "project", "maldous/uif", "0"*40,
                                   (self.route, self.other.route))
        self.base = MixedRoutingRelease(self.discovery, owner)
        self.endpoint = OwnerEndpoint(Path("/run/disposable-core/review-pool.sock"), 1000)
        self.port = SimpleNamespace(route=self.route, profile_sha256="5"*64, core_pool_owner=Mock())
        self.port_builder = self.enterContext(patch.object(site, "bind_foo_core_review_port", return_value=self.port))
        self.ingress = self.enterContext(patch.object(site, "bind_current_native_pool_review_ingress"))
        self.routes = self.enterContext(patch.object(site, "bind_mixed_routing"))
        self.routes.return_value = Mock()

    def bind(self, endpoint=None):
        return site.bind_foo_core_review_site(
            self.base, config={}, stock=object(), projects=("UIF",), route=self.route,
            release_sha256="6"*64, pool_endpoint=endpoint or self.endpoint,
        )

    async def test_one_owner_serves_only_during_uif_and_preserves_other_routes(self):
        temporary = Path(self.enterContext(TemporaryDirectory())) / "pool.sock"
        opened = []
        @contextmanager
        def listen(**binding):
            opened.append(binding)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(temporary))
                server.listen(1)
                yield server

        self.enterContext(patch.object(site, "open_enrolled_listener", side_effect=listen))
        self.enterContext(patch.object(site, "installed_core_main_pid", return_value=os.getpid()))
        async def receive(connection):
            await asyncio.get_running_loop().sock_sendall(connection, b"observed")

        self.ingress.return_value = receive
        install = self.bind()
        coupled = self.routes.call_args.args[0]
        reader, other = coupled.discovery.adapters
        test = self

        class Owner:
            def __init__(self, project): self.project_name = project

            async def start(self):
                if self.project_name != "UIF":
                    test.assertIsNone(await reader.read())
                    return "other"
                test.assertEqual(await reader.read(), "quota proof")
                test.assertEqual(reader.project("quota proof", "request"), "projected")
                loop = asyncio.get_running_loop()
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as caller:
                    caller.setblocking(False)
                    await loop.sock_connect(caller, str(temporary))
                    test.assertEqual(await asyncio.wait_for(loop.sock_recv(caller, 32), timeout=2), b"observed")
                return "done"

        self.assertIs(other, self.other)
        self.assertIs(coupled.guarded_review, self.port)
        self.assertIs(self.ingress.call_args.kwargs["core_owner"], self.port.core_pool_owner)
        self.assertIsNone(await reader.read())
        self.assertIsNone(reader.project("old evidence", "request"))
        install(SimpleNamespace(Orchestrator=Owner), object())
        self.assertEqual(opened, [])
        self.assertEqual(await Owner("OffMenu").start(), "other")
        self.assertEqual(opened, [])
        self.assertEqual(await Owner("UIF").start(), "done")
        self.assertEqual(opened, [dict(endpoint=self.endpoint, group_id=1000, approved_peer_uid=879)])
        self.port.core_pool_owner.close_core_review_fences.assert_called_once_with()
        self.assertIsNone(await reader.read())
        self.assertIsNone(reader.project("old evidence", "request"))
        self.assertEqual(await other.read(), "other quota proof")

    async def test_unusable_enrollment_preserves_existing_poll(self):
        install = self.bind()
        reader, other = self.routes.call_args.args[0].discovery.adapters
        class Owner:
            project_name = "UIF"
            async def start(self):
                return await reader.read(), await other.read()

        install(SimpleNamespace(Orchestrator=Owner), object())
        with patch.object(site, "installed_core_main_pid", return_value=0), \
             patch.object(site, "open_enrolled_listener") as listen, self.assertLogs(site.logger):
            self.assertEqual(await Owner().start(), (None, "other quota proof"))
            listen.assert_not_called()
        with patch.object(site, "installed_core_main_pid", return_value=os.getpid()), \
             patch.object(site, "open_enrolled_listener", side_effect=PermissionError), self.assertLogs(site.logger):
            self.assertEqual(await Owner().start(), (None, "other quota proof"))

    def test_rejects_conflicting_or_historical_endpoint_before_composition(self):
        for endpoint in (
            OwnerEndpoint(Path("/run/uif-1353-review-recovery/native/review-pool.sock"), 1000),
            OwnerEndpoint(Path("/run/uif-1348-7cf1f8ae/native/review-pool.sock"), 1000),
            OwnerEndpoint(Path("/run/uif-native-guarded-review/reviewer.sock"), 883),
            OwnerEndpoint(Path("/tmp/disposable/review-pool.sock"), 1000),
        ):
            with self.subTest(endpoint=endpoint), self.assertRaises(Hold):
                self.bind(endpoint)
        self.port_builder.assert_not_called()
        self.ingress.assert_not_called()
