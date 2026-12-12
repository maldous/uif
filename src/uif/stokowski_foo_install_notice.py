"""Locator-only Native handoff to the independently enrolled root installer.

Acknowledgment means the protected input is durable, never that installation or
probe execution finished. Repeating the exact notice reconciles a lost reply.
"""
import asyncio
from dataclasses import asdict, dataclass, replace
import os
import logging
import socket
import struct
import time
from types import SimpleNamespace

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from .stokowski_foo_retired_deployment_evidence import _canonical_identity
from .stokowski_normal_delivery_native import current_verified_delivery
from .stokowski_normal_delivery_transport import continuation_document
from .stokowski_normal_terminal_completion import continuation_fingerprint

SCHEMA = 'uif.foo-install-notice/1'
LIMIT = 65536


@dataclass(frozen=True)
class FooInstallNotice:
    locator: ProbeOriginalLocator
    current: OrdinaryAdmissionCandidate

    def __post_init__(self):
        require(type(self.locator) is ProbeOriginalLocator
                and type(self.current) is OrdinaryAdmissionCandidate and self.current.project == 'UIF',
                'foo_install_notice_locator')


def _request(notice):
    require(type(notice) is FooInstallNotice, 'foo_install_notice_type')
    return wire({'schema': SCHEMA, **asdict(notice)})


def _parse(raw):
    row = decode(raw, limit=LIMIT)
    require(type(row) is dict and set(row) == {'schema', 'locator', 'current'}
            and row['schema'] == SCHEMA, 'foo_install_notice_shape')
    require(type(row['locator']) is dict and set(row['locator']) == {'operation', 'continuation_sha256'}
            and type(row['current']) is dict
            and set(row['current']) == {'project', 'issue_id', 'scope_sha256'}, 'foo_install_notice_shape')
    notice = FooInstallNotice(ProbeOriginalLocator(**row['locator']), OrdinaryAdmissionCandidate(**row['current']))
    require(raw == _request(notice), 'foo_install_notice_encoding')
    return notice


def _exact(notice, original):
    proof, operation, canonical = original
    require(type(proof) is NormalDeliveryContinuation and proof.claim.project == 'UIF'
            and proof.claim.attempt_id == dict(proof.stage_attempts)['publish']
            and operation == notice.locator.operation
            and continuation_fingerprint(proof) == notice.locator.continuation_sha256,
            'foo_install_notice_original')
    b = proof.candidate.binding
    require((b.issue_id, b.scope_sha256) == (notice.current.issue_id, notice.current.scope_sha256)
            and proof.assignment.scope.key.issue_id == b.issue_id
            and proof.assignment.scope_sha256 == b.scope_sha256, 'foo_install_notice_current')
    identity = _canonical_identity(SimpleNamespace(issue_id=b.issue_id, scope_sha256=b.scope_sha256,
        repository=b.repo, candidate=b.candidate, run=b.run), canonical)
    require(identity['binding'] == asdict(b), 'foo_install_notice_canonical')
    return proof


def bind_install_notice_owner_reader(*, composition, publication, owner_for):
    """Run on the owner loop; independently retrieve authenticated acceptance.

    The installer enrolls this reader through its authenticated owner transport;
    no evidence body from a Native request is accepted by the installer.
    """
    async def read(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
                'foo_install_notice_current')
        owner, loop = owner_for(hint)
        require(owner.project_name == 'UIF' and asyncio.get_running_loop() is loop,
                'foo_install_notice_owner_loop')

        async def current():
            pair = await asyncio.to_thread(current_verified_delivery, composition, hint.issue_id)
            require(pair is not None, 'foo_install_notice_claim')
            return replace(pair[0], claim=pair[1])

        proof = await current()
        b = proof.candidate.binding
        issue = await owner._ensure_linear_client().fetch_issue(hint.issue_id, owner.cfg.tracker.project_slug)
        require(issue is not None and issue.id == b.issue_id == hint.issue_id
                and issue.identifier == b.issue and publication.scope(issue) == b.scope_sha256 == hint.scope_sha256,
                'foo_install_notice_issue')
        stage = owner._states_for(issue).get('publish')
        require(stage is not None and type(stage.publication) is dict
                and stage.publication.get('role') == 'publish', 'foo_install_notice_stage')
        accepted = await asyncio.to_thread(publication.accepted, proof.workspace, issue, b.run,
                                           owner._delivery_authority(stage.publication))
        require(type(accepted) is dict and accepted.get('binding') == asdict(b)
                and accepted.get('acceptance_kind') is None, 'foo_install_notice_acceptance')
        comments = await owner._publication_comments(issue.id)
        intent = accepted.get('publication_intent')
        require(type(intent) is dict and publication.tracked_acceptance(accepted, comments) is True
                and publication.tracked_intent(accepted, comments) == intent, 'foo_install_notice_review_intent')
        canonical = await asyncio.to_thread(publication.canonical, proof.workspace, accepted)
        require(await current() == proof, 'foo_install_notice_changed')
        notice = FooInstallNotice(ProbeOriginalLocator(intent['operation'], continuation_fingerprint(proof)), hint)
        _exact(notice, (proof, intent['operation'], canonical))
        return proof, intent['operation'], canonical
    return read


def _peer(connection, uid, observe):
    identity = observe()
    require(type(identity) is ControlProcessIdentity, 'foo_install_notice_identity')
    pid, actual_uid, _ = struct.unpack('iII', connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII')))
    require((pid, actual_uid) == (identity.pid, uid), 'foo_install_notice_peer')
    return identity


def bind_install_notice_receiver(*, input_root, publisher_enrollment_sha256, native_uid,
                                 native_unit, installer_unit, read_owner_original):
    """Root only, create-only commit; read_owner_original is independently enrolled."""
    publisher = pinned_sha(publisher_enrollment_sha256)
    require(type(native_uid) is int and native_uid > 0 and callable(read_owner_original),
            'foo_install_notice_receiver_binding')
    native = bind_control_systemd_identity(native_unit)
    installer = bind_control_systemd_identity(installer_unit)

    async def receive(connection, raw):
        def authenticate():
            require(os.getresuid() == (0, 0, 0) and installer().pid == os.getpid(),
                    'foo_install_notice_installer')
            return _peer(connection, native_uid, native), installer()
        identities = authenticate()
        notice = _parse(raw)
        original = await read_owner_original(notice.current)
        proof = _exact(notice, original)
        canonical = wire(original[2])
        continuation = continuation_document(proof)
        payload = wire({'schema': 'uif.foo-protected-publish-probe-input/1',
            'publisher_enrollment_sha256': publisher, **asdict(notice.locator),
            'continuation': continuation})
        operation = notice.locator.operation
        publish_leaf = f'publish-{operation}.json'
        records = ((f'canonical-{operation}.json', canonical), (publish_leaf, payload))
        require(all(len(body) <= LIMIT for _, body in records), 'foo_install_notice_size')
        # Reobserve owner evidence before committing; never wait for install/drain.
        current = await read_owner_original(notice.current)
        require(current == original and wire(current[2]) == canonical
                and continuation_document(current[0]) == continuation and authenticate() == identities,
                'foo_install_notice_changed')

        with _handoff_directory(input_root) as fd:
            missing = []
            for name, body in records:
                try:
                    retained = _retained_handoff_bytes(fd, name, LIMIT)
                except FileNotFoundError:
                    missing.append((name, body))
                else:
                    require(retained == body, 'foo_install_notice_original_changed')

            # The discovery leaf is committed last. A crash can leave a
            # canonical original alone, which a same-notice retry can finish.
            # A legacy discovery leaf can also acquire its missing sidecar
            # after the same authenticated owner read and exact byte comparison.
            for name, body in missing:
                if name == publish_leaf:
                    # Also persist a canonical leaf found after a lost fsync.
                    os.fsync(fd)
                try:
                    _publish_private_original(fd, name, body, prefix='.publish-input-')
                except FileExistsError:
                    pass
                require(_retained_handoff_bytes(fd, name, LIMIT) == body,
                        'foo_install_notice_original_changed')
            require(all(_retained_handoff_bytes(fd, name, LIMIT) == body for name, body in records),
                    'foo_install_notice_original_changed')
            os.fsync(fd)
        require(authenticate() == identities, 'foo_install_notice_changed')
        return wire({'schema': SCHEMA, 'request_sha256': digest(decode(raw)),
                     'input_sha256': digest(decode(payload))})
    return receive


def bind_install_notice_client(*, endpoint, native_uid, native_unit, installer_unit, read_owner_original,
                               publisher_enrollment_sha256, timeout=10):
    """Protected launcher callback for FooPublicationOnlyPorts.submit_install_notice."""
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 0 and type(native_uid) is int
            and native_uid > 0 and callable(read_owner_original) and type(timeout) is int
            and 1 <= timeout <= 30, 'foo_install_notice_client_binding')
    publisher = pinned_sha(publisher_enrollment_sha256)
    native = bind_control_systemd_identity(native_unit)
    installer = bind_control_systemd_identity(installer_unit)

    def exchange(raw):
        require(os.getresuid() == (native_uid, native_uid, native_uid)
                and native().pid == os.getpid(), 'foo_install_notice_native')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            identity = _peer(connection, 0, installer)
            connection.sendall(raw)
            connection.shutdown(socket.SHUT_WR)
            reply = _read_deadline(connection, timeout, limit=LIMIT)
            require(_peer(connection, 0, installer) == identity, 'foo_install_notice_changed')
            return reply

    async def submit(hint, expected):
        original = await read_owner_original(hint)
        proof, operation, _ = original
        notice = FooInstallNotice(ProbeOriginalLocator(operation, continuation_fingerprint(proof)), hint)
        require(_exact(notice, original) == expected, 'foo_install_notice_changed')
        raw = _request(notice)
        reply = await asyncio.to_thread(exchange, raw)
        row = decode(reply, limit=LIMIT)
        require(type(row) is dict and set(row) == {'schema', 'request_sha256', 'input_sha256'}
                and row['schema'] == SCHEMA and row['request_sha256'] == digest(decode(raw))
                and reply == wire(row), 'foo_install_notice_reply')
        expected_input = {'schema': 'uif.foo-protected-publish-probe-input/1',
            'publisher_enrollment_sha256': publisher, **asdict(notice.locator),
            'continuation': continuation_document(proof)}
        require(row['input_sha256'] == digest(expected_input), 'foo_install_notice_input_pin')
        require(await read_owner_original(hint) == original, 'foo_install_notice_changed')
        return row
    return submit


async def serve_install_notices(*, listener, endpoint, stop, receive):
    """Mount a root service-created Unix listener (not a PID-1 socket activation fd).

    The protected launcher owns pathname custody and lifecycle. SO_PEERCRED on
    this listener must resolve to the enrolled installer process in both peers.
    """
    from .stokowski_foo_normal_git_custody_ingress import serve_normal_git_custody
    await serve_normal_git_custody(listener=listener, endpoint=endpoint, stop=stop, receive=receive)


_READ = 'uif.foo-native-published-original/1'


def _query(installation, hint):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
            'foo_install_notice_current')
    return {'schema': _READ, 'installation_sha256': pinned_sha(installation), 'current': asdict(hint)}


def _reply(request, original):
    proof, operation, canonical = original
    hint = OrdinaryAdmissionCandidate(**request['current'])
    notice = FooInstallNotice(ProbeOriginalLocator(operation, continuation_fingerprint(proof)), hint)
    require(_exact(notice, original).installation_sha256 == request['installation_sha256'],
            'foo_install_notice_installation')
    payload = wire({'schema': _READ, 'request_sha256': digest(request), 'operation': operation,
                    'continuation': continuation_document(proof), 'canonical': canonical})
    require(len(payload) <= LIMIT, 'foo_install_notice_size')
    return payload


def bind_install_original_reader(*, config, native_unit, installer_unit, timeout=12):
    """Root installer reads from the existing enrolled Native workspace socket."""
    from .stokowski_normal_delivery_transport import parse_continuation

    endpoint = config.native_workspace_endpoint
    require(type(endpoint) is OwnerEndpoint and endpoint.uid > 0 and native_unit != installer_unit
            and type(timeout) is int and 1 <= timeout <= 15, 'foo_install_notice_endpoint')
    native = bind_control_systemd_identity(native_unit)
    installer = bind_control_systemd_identity(installer_unit)

    def exchange(hint):
        principal = installer()
        require(os.getresuid() == (0, 0, 0) and principal.pid == os.getpid(),
                'foo_install_notice_installer')
        request = _query(config.installation_sha256, hint)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(str(endpoint.path))
            peer = _peer(conn, endpoint.uid, native)
            conn.sendall(wire(request))
            conn.shutdown(socket.SHUT_WR)
            raw = _read_deadline(conn, timeout, limit=LIMIT)
            require(_peer(conn, endpoint.uid, native) == peer and installer() == principal,
                    'foo_install_notice_changed')
        row = decode(raw, limit=LIMIT)
        require(type(row) is dict and set(row) == {'schema', 'request_sha256', 'operation',
                'continuation', 'canonical'}, 'foo_install_notice_reply')
        original = parse_continuation(row['continuation']), row['operation'], row['canonical']
        require(raw == _reply(request, original), 'foo_install_notice_reply')
        return original

    async def read(hint):
        return await asyncio.to_thread(exchange, hint)

    return read


def bind_install_original_ingress(*, config, native_unit, installer_unit, owner_for, read_owner_original):
    """Read-only reciprocal route on the workspace listener thread."""
    require(native_unit != installer_unit and callable(owner_for) and callable(read_owner_original),
            'foo_install_notice_ingress')
    native = bind_control_systemd_identity(native_unit)
    installer = bind_control_systemd_identity(installer_unit)
    uid = config.native_workspace_endpoint.uid

    def receive(conn, raw, record):
        if type(record) is not dict or record.get('schema') != _READ:
            return False
        with conn:
            selected = native()
            require(uid > 0 and os.getresuid() == (uid,)*3 and selected.pid == os.getpid()
                    and conn.family == socket.AF_UNIX and conn.type == socket.SOCK_STREAM,
                    'foo_install_notice_native')
            caller = _peer(conn, 0, installer)
            current = record.get('current')
            require(type(current) is dict and set(current) == {'project', 'issue_id', 'scope_sha256'},
                    'foo_install_notice_current')
            hint = OrdinaryAdmissionCandidate(**current)
            query = _query(config.installation_sha256, hint)
            require(raw == wire(query), 'foo_install_notice_encoding')
            owner, loop = owner_for(hint)
            require(loop.is_running() and not loop.is_closed(), 'foo_install_notice_owner_loop')
            pending = asyncio.run_coroutine_threadsafe(read_owner_original(hint), loop)
            try:
                response = _reply(query, pending.result(timeout=10))
            except TimeoutError:
                pending.cancel()
                raise
            require(native() == selected and _peer(conn, 0, installer) == caller
                    and owner_for(hint) == (owner, loop), 'foo_install_notice_changed')
            conn.settimeout(2)
            conn.sendall(response)
        return True

    return receive


async def wait_for_install_readiness(locator, proof, *, ready, source, stop, timeout=30):
    """Recheck only a read-only readiness observation, never execute in this loop."""
    require(type(timeout) is int and 0 < timeout <= 60, 'foo_install_notice_timeout')
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not stop.is_set():
        require(source(locator) == proof, 'foo_install_notice_changed')
        remaining = min(end - loop.time(), proof.claim.lease.expires_at - time.time())
        if remaining <= 0:
            return False
        try:
            observed = await asyncio.wait_for(ready(locator, proof), timeout=remaining)
        except TimeoutError:
            return False
        require(type(observed) is bool, 'foo_install_notice_readiness')
        if observed:
            return not stop.is_set() and loop.time() < end
        try:
            await asyncio.wait_for(stop.wait(), timeout=min(0.25, remaining))
        except TimeoutError:
            pass
    return False


async def run_install_notice_owner(*, config, native_unit, installer_unit, endpoint, native_gid,
        input_root, publisher_enrollment_sha256, stop, execute, ready):
    """Run the enrolled installer and reconcile its private, create-only inbox.

    Only the pinned launcher supplies execute (bind_foo_install_execution)
    and the current worker/claim readiness reader. The service never authorizes
    requests from files alone. A stopped or unresolved consumer leaves every
    original intact for the same-operation reader. No background apply retry.
    """
    import re
    from .stokowski_foo_process_listener import owner_listener
    from .stokowski_foo_independent_probe_owner import bind_protected_probe_original_reader

    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 0
            and endpoint.path != config.native_workspace_endpoint.path
            and callable(execute) and callable(ready) and isinstance(stop, asyncio.Event),
            'foo_install_notice_service')
    installer = bind_control_systemd_identity(installer_unit)
    principal = installer()
    require(principal.pid == os.getpid() and os.getresuid() == (0, 0, 0),
            'foo_install_notice_installer')
    units = dict(native_unit=native_unit, installer_unit=installer_unit)
    roots = dict(input_root=input_root, publisher_enrollment_sha256=publisher_enrollment_sha256)
    source = bind_protected_probe_original_reader(**roots)
    receive = bind_install_notice_receiver(**units, **roots, native_uid=config.native_workspace_endpoint.uid,
        read_owner_original=bind_install_original_reader(config=config, **units))
    queue, pending, completed = asyncio.Queue(), set(), set()

    def enqueue(locator):
        if locator not in pending and locator not in completed:
            pending.add(locator)
            queue.put_nowait(locator)

    async def accept(conn, raw):
        reply = await receive(conn, raw)
        enqueue(_parse(raw).locator)
        return reply

    async def consume():
        while not stop.is_set():
            locator = await queue.get()
            requeued = False
            try:
                proof = source(locator)
                # Readiness must check the exact current lease, reviewed
                # preparation and that the settlement task has returned.
                if await wait_for_install_readiness(locator, proof, ready=ready, source=source, stop=stop):
                    require(installer() == principal and source(locator) == proof,
                            'foo_install_notice_changed')
                    await asyncio.to_thread(execute, locator)
                    completed.add(locator)
                elif not stop.is_set() and proof.claim.lease.expires_at > time.time():
                    # Only readiness is retried. No execution has been attempted.
                    queue.put_nowait(locator)
                    requeued = True
            except Exception:
                # Retain every original. A subsequent notice/restart can only
                # reconcile through the enrolled same-operation transaction;
                # this worker never automatically retries an uncertain effect.
                logging.getLogger(__name__).error('Install locator held: %s', locator.operation)
            finally:
                if not requeued:
                    pending.remove(locator)
                queue.task_done()

    with owner_listener(endpoint, native_gid) as listener:
        with _handoff_directory(input_root) as fd:
            for name in sorted(os.listdir(fd)):
                match = re.fullmatch(r'publish-([0-9a-f]{32})[.]json', name)
                if match:
                    try:
                        row = decode(_retained_handoff_bytes(fd, name, LIMIT), limit=LIMIT)
                        locator = ProbeOriginalLocator(match[1], row['continuation_sha256'])
                        enqueue(locator)
                    except Exception:
                        logging.getLogger(__name__).error('Retained install notice held: %s', name)
        worker = asyncio.create_task(consume())
        serving = asyncio.create_task(serve_install_notices(listener=listener, endpoint=endpoint,
                                                          stop=stop, receive=accept))
        try:
            done, _ = await asyncio.wait((worker, serving), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            stop.set()
            await asyncio.gather(serving, return_exceptions=True)
            if not worker.done() and not pending:
                worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
