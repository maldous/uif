"""Run one enrolled Foo measurement role in its own systemd RuntimeDirectory.

The feed owns the sequenced event socket. Accounting owns ingest and snapshot
sockets. Systemd removes the private runtime directories after the owners exit.
This program never replaces a listener or provisions an identity.
"""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import signal
import socket
import stat
import sys
from threading import Event, Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from uif.handoff_store import require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_accounting_owner import bind_foo_accounting_owner
from uif.stokowski_foo_effect_feed import read_stream_profile, serve_feed


def listen(stack, name, kind):
    path = Path(name)
    require(path.is_absolute() and path.parent.parent == Path("/run")
            and path.parent.resolve(strict=True) == path.parent and ".." not in path.parts,
            "effect_role_socket_path")
    directory = path.parent.lstat()
    require(stat.S_ISDIR(directory.st_mode) and directory.st_uid == os.geteuid()
            and directory.st_gid == os.getegid() and stat.S_IMODE(directory.st_mode) == 0o750,
            "effect_role_directory")
    server = stack.enter_context(socket.socket(socket.AF_UNIX, kind))
    server.bind(str(path))
    os.chmod(path, 0o660)
    node = path.lstat()
    require(stat.S_ISSOCK(node.st_mode) and node.st_uid == os.geteuid()
            and node.st_gid == os.getegid() and stat.S_IMODE(node.st_mode) == 0o660,
            "effect_role_socket")
    server.listen(8)
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("feed", "accounting"))
    for key in ("stream", "enrollment", "feed"):
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    reference = dict(path=str(args.stream), sha256=args.stream_sha256)
    row = read_stream_profile(reference)
    service = bind_foo_accounting_owner(enrollment_path=args.enrollment,
        enrollment_sha256=args.enrollment_sha256, feed_path=args.feed, feed_sha256=args.feed_sha256)
    enrollment, feed = protected_record(args.enrollment), protected_record(args.feed)
    require(row["accounting"] == dict(unit=enrollment["unit"], uid=enrollment["uid"])
            and row["feed"] == dict(unit=feed["unit"], uid=feed["uid"])
            and row["probe"] == dict(unit=feed["probe_unit"], uid=feed["probe_uid"])
            and row["native"]["unit"] == enrollment["destination_unit"]
            and len({row["ingest"], enrollment["socket"], row["socket"]}) == 3,
            "effect_role_scope")
    if args.check:
        return
    identity = service.owner if args.role == "accounting" else service.feed
    selected = identity()
    require(os.geteuid() == row[args.role]["uid"] and selected.pid == os.getpid()
            and selected.invocation == os.environ.get("INVOCATION_ID"), "effect_role_identity")
    stopped = Event()
    def request_stop(*_):
        stopped.set()
        # A snapshot may be waiting on Feed progress. The signal is an
        # independent cancellation event, so wake it to refuse—not to infer
        # coverage from idleness or a peer half-close.
        service.cancel_waiters()
    signal.signal(signal.SIGTERM, request_stop)
    os.umask(0o117)
    with ExitStack() as stack:
        if args.role == "feed":
            listener = listen(stack, row["socket"], socket.SOCK_SEQPACKET)
            serve_feed(reference, listener, stopped)
            return
        ingest = listen(stack, row["ingest"], socket.SOCK_STREAM)
        snapshot = listen(stack, enrollment["socket"], socket.SOCK_STREAM)
        def receive():
            try:
                service.serve(ingest, ingest=True, stopped=stopped)
            finally:
                request_stop()
        worker = Thread(target=receive, daemon=True)
        worker.start()
        try:
            service.serve(snapshot, stopped=stopped)
        finally:
            stopped.set()
            worker.join(6)


if __name__ == "__main__":
    main()
