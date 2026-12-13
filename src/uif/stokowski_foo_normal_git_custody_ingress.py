"""Bounded receiver for the enrolled ordinary Git custody owner."""
from dataclasses import asdict
from hashlib import sha256
import os
import re
import socket
import struct
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import decode, require, wire
from .stokowski_github_publisher_runtime import RepositoryMetadataReceipt
from .stokowski_native_git_publisher import ProtectedGitPublicationRequest


SCHEMA = "uif.foo-normal-git-custody/1"
LIMIT = 4096


def custody_locator(*, release_sha256, issue_id, operation):
    """No workspace, principal, candidate or permissions are accepted on the wire."""
    try:
        canonical = str(UUID(issue_id))
    except (ValueError, AttributeError, TypeError):
        canonical = None
    require(type(issue_id) is str and issue_id == canonical and type(operation) is str
            and re.fullmatch(r"[0-9a-f]{32}", operation), "foo_git_custody_locator")
    return wire({"schema": SCHEMA, "release_sha256": pinned_sha(release_sha256),
                 "issue_id": issue_id, "operation": operation})


def bind_normal_git_custody_ingress(*, native_uid, native_pid, release_sha256, read_request, transfer):
    """Mount under the existing root custody role and its enrolled Native peer.

    The caller wires the actual protected owner reader and reconciled transfer.
    The request contains only a locator, never an alternate owner or target.
    """
    pin = pinned_sha(release_sha256)
    require(type(native_uid) is int and 0 < native_uid < 2**32 - 1
            and all(callable(port) for port in (native_pid, read_request, transfer)),
            "foo_git_custody_ingress_binding")

    async def receive(connection, raw):
        require(os.geteuid() == 0 and connection.family == socket.AF_UNIX
                and connection.type == socket.SOCK_STREAM, "foo_git_custody_receiver_identity")
        peer_pid, peer_uid, _ = struct.unpack("iII", connection.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII")))

        def check_peer():
            enrolled = native_pid()
            require(type(enrolled) is int and enrolled > 0
                    and (peer_pid, peer_uid) == (enrolled, native_uid),
                    "foo_git_custody_native_peer")

        check_peer()
        row = decode(raw, limit=LIMIT)
        require(type(row) is dict and row.keys() == {"schema", "release_sha256", "issue_id", "operation"}
                and raw == custody_locator(release_sha256=pin, issue_id=row["issue_id"],
                                           operation=row["operation"]), "foo_git_custody_request")
        request = await read_request(row["issue_id"], row["operation"])
        require(type(request) is ProtectedGitPublicationRequest
                and request.binding.issue_id == row["issue_id"] and request.operation == row["operation"],
                "foo_git_custody_owner_original")
        check_peer()
        receipt = await transfer(request)
        check_peer()
        require(type(receipt) is RepositoryMetadataReceipt and receipt.workspace == request.workspace,
                "foo_git_custody_owner_receipt")
        document = {**asdict(receipt), "workspace": str(receipt.workspace)}
        result = wire({"schema": SCHEMA, "request_sha256": sha256(raw).hexdigest(), "receipt": document})
        require(len(result) <= LIMIT, "foo_git_custody_reply_size")
        return result

    return receive


def _socket_custody(endpoint, native_gid):
    import stat

    parent, inode = endpoint.path.parent.lstat(), endpoint.path.lstat()
    require(stat.S_ISDIR(parent.st_mode) and stat.S_ISSOCK(inode.st_mode)
            and (parent.st_uid, parent.st_gid, stat.S_IMODE(parent.st_mode)) == (0, native_gid, 0o710)
            and (inode.st_uid, inode.st_gid, stat.S_IMODE(inode.st_mode)) == (0, native_gid, 0o660),
            "foo_git_custody_service_custody")
    return inode.st_dev, inode.st_ino


def _manager_socket(connection, socket_unit):
    import subprocess

    pid, uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII")))
    require((pid, uid) == (1, 0), "foo_git_custody_manager_peer")
    active = subprocess.check_output(("/usr/bin/systemctl", "is-active", socket_unit),
                                     text=True, timeout=5).strip()
    require(active == "active", "foo_git_custody_manager_socket")


def _active_receiver(service_unit):
    import subprocess

    pid = subprocess.check_output(("/usr/bin/systemctl", "show", service_unit,
        "-p", "MainPID", "--value"), text=True, timeout=5).strip()
    require(pid.isascii() and pid.isdigit() and int(pid) > 0, "foo_git_custody_active_receiver")


def bind_normal_git_custody_client(*, endpoint, native_uid, native_gid, socket_unit,
                                   service_unit, release_sha256):
    """Call the one enrolled custody owner, with no local fallback or resend."""
    import asyncio
    from dataclasses import fields
    from pathlib import Path

    from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline

    pin = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 0 and type(native_uid) is int
            and 0 < native_uid < 2**32 - 1 and type(native_gid) is int and native_gid > 0
            and type(socket_unit) is str and re.fullmatch(r"[a-z0-9][a-z0-9.-]*[.]socket", socket_unit)
            and service_unit == socket_unit.removesuffix(".socket") + ".service",
            "foo_git_custody_client_binding")

    def exchange(raw):
        listener = _socket_custody(endpoint, native_gid)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(25)
            peer.connect(str(endpoint.path))
            _manager_socket(peer, socket_unit)
            require(_socket_custody(endpoint, native_gid) == listener,
                    "foo_git_custody_socket_changed")
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            reply = _read_deadline(peer, 25, limit=LIMIT)
            _active_receiver(service_unit)
            require(_socket_custody(endpoint, native_gid) == listener,
                    "foo_git_custody_socket_changed")
            return reply

    async def transfer(request):
        require(os.geteuid() == native_uid and type(request) is ProtectedGitPublicationRequest
                and callable(request.assert_current), "foo_git_custody_client_identity")
        raw = custody_locator(release_sha256=pin, issue_id=request.binding.issue_id,
                              operation=request.operation)
        await request.assert_current()
        result = await asyncio.to_thread(exchange, raw)
        row = decode(result, limit=LIMIT)
        require(type(row) is dict and row.keys() == {"schema", "request_sha256", "receipt"}
                and row["schema"] == SCHEMA and row["request_sha256"] == sha256(raw).hexdigest()
                and result == wire(row), "foo_git_custody_client_original")
        record = row["receipt"]
        require(type(record) is dict and record.keys() == {f.name for f in fields(RepositoryMetadataReceipt)}
                and record["workspace"] == str(request.workspace)
                and record["publisher_uid"] == native_uid
                and record["exclusive_publisher"] is True
                and record["author_git_config_read_only"] is True
                and record["author_auth_config_read_only"] is True,
                "foo_git_custody_client_receipt")
        for name in ("publisher_identity_sha256", "config_sha256"):
            pinned_sha(record[name])
        await request.assert_current()
        return RepositoryMetadataReceipt(**{**record, "workspace": Path(record["workspace"])})

    return transfer


async def serve_normal_git_custody(*, listener, endpoint, stop, receive):
    """Serve exactly one inherited listener; never bind or unlink its pathname."""
    import asyncio
    from .handoff_store import Hold
    from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline

    require(os.getresuid() == (0, 0, 0) and type(endpoint) is OwnerEndpoint and endpoint.uid == 0
            and listener.family == socket.AF_UNIX and listener.type == socket.SOCK_STREAM
            and listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            and listener.getsockname() == str(endpoint.path)
            and isinstance(stop, asyncio.Event) and callable(receive),
            "foo_git_custody_service_listener")
    listener.setblocking(False)
    loop = asyncio.get_running_loop()
    halted = asyncio.create_task(stop.wait())
    try:
        while not stop.is_set():
            accepted = asyncio.create_task(loop.sock_accept(listener))
            try:
                done, _ = await asyncio.wait((accepted, halted), return_when=asyncio.FIRST_COMPLETED)
                if accepted not in done:
                    break
                connection, _ = accepted.result()
                with connection:
                    if not stop.is_set():
                        try:
                            connection.setblocking(True)
                            raw = await asyncio.to_thread(_read_deadline, connection, 15, limit=LIMIT)
                            from .stokowski_foo_writer_barrier import guard_send
                            with guard_send():
                                reply = await receive(connection, raw)
                            require(type(reply) is bytes and len(reply) <= LIMIT,
                                    "foo_git_custody_service_reply")
                            await asyncio.to_thread(connection.sendall, reply)
                        except (Hold, OSError):
                            pass  # An unverified outcome is never a success reply.
            finally:
                if not accepted.done():
                    accepted.cancel()
                    await asyncio.gather(accepted, return_exceptions=True)
                elif not accepted.cancelled() and accepted.exception() is None:
                    accepted.result()[0].close()
    finally:
        halted.cancel()
        await asyncio.gather(halted, return_exceptions=True)


async def run_normal_git_custody(*, endpoint, native_gid, receive):
    """Adopt systemd's protected socket using only pinned owner configuration."""
    import asyncio
    import signal
    from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint

    require(os.getresuid() == (0, 0, 0)
            and os.environ.get("LISTEN_PID") == str(os.getpid())
            and os.environ.get("LISTEN_FDS") == "1"
            and type(endpoint) is OwnerEndpoint and endpoint.uid == 0
            and type(native_gid) is int and native_gid > 0,
            "foo_git_custody_service_activation")
    _socket_custody(endpoint, native_gid)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    registered = []
    with socket.socket(fileno=3) as listener:
        try:
            for signum in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(signum, stop.set)
                registered.append(signum)
            await serve_normal_git_custody(listener=listener, endpoint=endpoint, stop=stop, receive=receive)
        finally:
            for signum in registered:
                loop.remove_signal_handler(signum)
