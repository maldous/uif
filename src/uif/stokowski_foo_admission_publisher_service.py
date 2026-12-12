"""Run the normal admission publisher on its independently enrolled socket."""
import asyncio
import os
import socket
from dataclasses import dataclass

from .handoff_store import Hold, require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.ordinary_workspace_transport import bind_native_workspace_read_client
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_admission_publisher_inbox import FooAdmissionPublisherInbox
from .stokowski_foo_normal_owner_package import bind_foo_normal_publisher_from_control


@dataclass(frozen=True)
class FooAdmissionPublisherService:
    endpoint: OwnerEndpoint
    inbox: FooAdmissionPublisherInbox


def bind_foo_admission_publisher_service(*, site, publisher_endpoint, control_endpoint, control_unit,
                                        native_workspace_endpoint, release_sha256, journal_root,
                                        admission_root):
    require(type(publisher_endpoint) is OwnerEndpoint and publisher_endpoint.uid == 0
            and type(control_endpoint) is OwnerEndpoint and control_endpoint.uid > 0
            and type(native_workspace_endpoint) is OwnerEndpoint and native_workspace_endpoint.uid > 0
            and control_endpoint.uid != native_workspace_endpoint.uid
            and len({publisher_endpoint.path, control_endpoint.path, native_workspace_endpoint.path}) == 3,
            "foo_admission_publisher_service_binding")
    observe = bind_native_workspace_read_client(endpoint=native_workspace_endpoint,
                                                 control_uid=0, release_sha256=release_sha256)

    def placement(hint, approved, admission):
        receipt = observe(hint, approved.checkout)
        require(type(receipt) is dict and receipt.get("workspace_receipt_sha256") == admission.placement_sha256,
                "foo_admission_publisher_service_placement")
        return receipt

    publisher = bind_foo_normal_publisher_from_control(site=site, admission_root=admission_root,
        native_uid=native_workspace_endpoint.uid, control_endpoint=control_endpoint,
        release_sha256=release_sha256, observe_control_process=bind_control_systemd_identity(control_unit),
        observe_native_placement=placement)
    inbox = FooAdmissionPublisherInbox(root=journal_root, publisher=publisher,
        control_uid=control_endpoint.uid, release_sha256=release_sha256)
    return FooAdmissionPublisherService(publisher_endpoint, inbox)


async def serve_foo_admission_publisher(service, listener, stop):
    """Use an already-open protected listener; do not create or replace sockets."""
    require(type(service) is FooAdmissionPublisherService and os.getresuid() == (0, 0, 0)
            and listener.family == socket.AF_UNIX and listener.type == socket.SOCK_STREAM
            and listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            and listener.getsockname() == str(service.endpoint.path)
            and isinstance(stop, asyncio.Event), "foo_admission_publisher_service_listener")
    listener.setblocking(False)
    loop = asyncio.get_running_loop()
    ingress = service.inbox.ingress()
    worker = asyncio.create_task(service.inbox.run(stop))
    halt = asyncio.create_task(stop.wait())
    try:
        while not stop.is_set():
            accepted = asyncio.create_task(loop.sock_accept(listener))
            try:
                done, _ = await asyncio.wait((accepted, halt, worker), return_when=asyncio.FIRST_COMPLETED)
                if worker in done:
                    await worker
                    break
                if accepted not in done:
                    break
                connection, _ = accepted.result()
                with connection:
                    if not stop.is_set():
                        try:
                            await asyncio.to_thread(ingress, connection)
                        except (Hold, OSError):
                            pass  # No ACK on an unverified notice.
            finally:
                if not accepted.done():
                    accepted.cancel()
                    await asyncio.gather(accepted, return_exceptions=True)
                elif not accepted.cancelled() and accepted.exception() is None:
                    accepted.result()[0].close()
    finally:
        stop.set()
        await asyncio.gather(halt, worker)
