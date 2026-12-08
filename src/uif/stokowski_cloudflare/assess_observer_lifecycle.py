"""Own the fixed retained Assess listeners for the lifetime of one Native owner."""
import asyncio
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import selectors
import socket
import stat
from threading import Thread

from ..handoff_store import require
from .assess_native_observer import bind_native_assess_ingress, bind_native_assess_original

DIRECTORY = Path('/run/uif-1348-7cf1f8ae/native')
CONTROL_ENDPOINT = DIRECTORY / 'assess-original-control.sock'
BROKER_ENDPOINT = DIRECTORY / 'assess-original-broker.sock'


@contextmanager
def _serve(endpoint, handler, mode):
    """Bind fresh; never replace a prior socket or clean up someone else's inode."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as bound, \
            selectors.DefaultSelector() as selector:
        bound.bind(str(endpoint))
        def identity():
            current = endpoint.lstat()
            return current.st_dev, current.st_ino
        original = identity()
        try:
            endpoint.chmod(mode)
            bound.listen(4)
            read_stop, stop = socket.socketpair()
            with read_stop, stop:
                selector.register(bound, selectors.EVENT_READ)
                selector.register(read_stop, selectors.EVENT_READ)

                def serve():
                    while True:
                        ready = selector.select()
                        if any(key.fileobj is read_stop for key, _ in ready):
                            return
                        with bound.accept()[0] as conn:
                            try:
                                # Handler owns the connection and authenticates
                                # the peer before consuming any bytes.
                                handler(conn)
                            except Exception:
                                # Failed checks disclose no intermediate state.
                                continue

                thread = Thread(target=serve, daemon=True,
                                name=f'native-assess-{endpoint.stem}')
                thread.start()
                try:
                    yield
                finally:
                    stop.sendall(b'x')
                    thread.join(6)
        finally:
            try:
                if identity() == original:
                    endpoint.unlink()
            except FileNotFoundError:
                pass


@contextmanager
def mount_native_assess_observers(*, composition, publication, owner,
                                 control_pid, broker_pid):
    """Call inside the active UIF owner's async lifecycle; no request at mount."""
    directory = DIRECTORY.lstat()
    parent = DIRECTORY.parent.lstat()
    require(os.geteuid() == 1000 and owner.project_name == 'UIF'
            and stat.S_ISDIR(directory.st_mode) and directory.st_uid == 1000
            and stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0
            and not stat.S_IMODE(directory.st_mode) & 0o027
            and not stat.S_IMODE(parent.st_mode) & 0o027,
            'native_assess_runtime_directory')
    loop = asyncio.get_running_loop()

    def resolve_issue(issue_id):
        async def fetch():
            client = owner._ensure_linear_client()
            issue = await client.fetch_issue(issue_id, owner.cfg.tracker.project_slug)
            return None if issue is None else (owner, issue)

        future = asyncio.run_coroutine_threadsafe(fetch(), loop)
        try:
            return future.result(4)
        except Exception:
            future.cancel()
            raise

    observe = bind_native_assess_original(composition=composition,
        publication=publication, resolve_issue=resolve_issue)
    with ExitStack() as stack:
        for endpoint, uid, pid, mode in (
            (CONTROL_ENDPOINT, 983, control_pid, 0o666),
            (BROKER_ENDPOINT, 0, broker_pid, 0o600),
        ):
            handler = bind_native_assess_ingress(caller_uid=uid, caller_pid=pid,
                endpoint=endpoint, observe=observe)
            stack.enter_context(_serve(endpoint, handler, mode))
        yield
