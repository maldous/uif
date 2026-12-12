import asyncio
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, patch

from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_admission_publisher_service import (
    FooAdmissionPublisherService, bind_foo_admission_publisher_service, serve_foo_admission_publisher,
)

MODULE = "uif.stokowski_foo_admission_publisher_service"


class FooAdmissionPublisherServiceBindingTest(TestCase):
    def test_builds_root_placement_read_and_exact_control_observer(self):
        approved = NS(checkout=object())
        result = {"workspace_receipt_sha256": "f"*64}
        endpoint = OwnerEndpoint(Path("/run/native/workspace-read.sock"), 1000)
        with patch(MODULE + ".bind_native_workspace_read_client", return_value=Mock(return_value=result)) as native,              patch(MODULE + ".bind_control_systemd_identity") as process,              patch(MODULE + ".bind_foo_normal_publisher_from_control") as bind,              patch(MODULE + ".FooAdmissionPublisherInbox") as inbox:
            service = bind_foo_admission_publisher_service(site={}, admission_root=Path("/protected/leaves"),
                journal_root=Path("/protected/inbox"), publisher_endpoint=OwnerEndpoint(Path("/run/root/inbox.sock"), 0),
                control_endpoint=OwnerEndpoint(Path("/run/control/completion.sock"), 983),
                control_unit="uif-control.service", native_workspace_endpoint=endpoint, release_sha256="a"*64)
            self.assertIs(service.inbox, inbox.return_value)
            native.assert_called_once_with(endpoint=endpoint, control_uid=0, release_sha256="a"*64)
            process.assert_called_once_with("uif-control.service")
            kwargs = bind.call_args.kwargs
            self.assertIs(kwargs["observe_control_process"], process.return_value)
            self.assertEqual(kwargs["observe_native_placement"](object(), approved,
                NS(placement_sha256="f"*64)), result)
            self.assertEqual(native.return_value.call_args.args[1], approved.checkout)


class FooAdmissionPublisherServiceLoopTest(IsolatedAsyncioTestCase):
    async def test_serves_only_its_enrolled_listener_and_stops(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        path = folder / "inbox.sock"
        listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        listener.bind(str(path))
        listener.listen(1)
        handled = Mock()
        started = asyncio.Event()

        async def run(stop):
            started.set()
            await stop.wait()

        def ingress(connection):
            handled(connection.recv(128))
            connection.sendall(b"ack")

        inbox = NS(ingress=lambda: ingress, run=run)
        service = FooAdmissionPublisherService(OwnerEndpoint(path, 0), inbox)
        stop = asyncio.Event()

        def client():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(1)
                sock.connect(str(path))
                sock.sendall(b"fixture notice")
                return sock.recv(128)

        with patch(MODULE + ".os", NS(getresuid=lambda: (0, 0, 0))):
            task = asyncio.create_task(serve_foo_admission_publisher(service, listener, stop))
            try:
                await asyncio.wait_for(started.wait(), 1)
                self.assertEqual(await asyncio.to_thread(client), b"ack")
            finally:
                stop.set()
                await asyncio.wait_for(task, 1)
        handled.assert_called_once_with(b"fixture notice")
