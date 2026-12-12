"""Native-only dashboard observation for the Unix-only SOURCE sandbox.

The existing workspace-read root port returns just a digest. It never takes
a shared retirement lock because SOURCE rechecks while holding exclusion.
"""
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import os
from pathlib import Path
import re
import socket

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_foo_retirement_fence import FILE_ENV, PIN_ENV

_SCHEMA = 'uif.foo-retirement-idle/1'


def _native_state(pid):
    # The same loopback listener and kernel ownership check as the Foo installer.
    def listener():
        sockets = set()
        for line in Path('/proc/net/tcp').read_bytes().splitlines()[1:]:
            fields = line.split()
            if fields[1] == b'0100007F:1075' and fields[3] == b'0A':
                sockets.add('socket:[' + fields[9].decode('ascii') + ']')
        require(len(sockets) == 1 and any(os.readlink(fd) in sockets for fd in
                (Path('/proc') / str(pid) / 'fd').iterdir() if fd.is_symlink()),
                'foo_retirement_native_listener')

    listener()
    connection = HTTPConnection('127.0.0.1', 4213, timeout=3)
    try:
        connection.request('GET', '/api/v1/state')
        response = connection.getresponse()
        require(response.status == 200, 'foo_retirement_native_status')
        state = decode(response.read(4 * 1024 * 1024 + 1), limit=4 * 1024 * 1024)
    finally:
        connection.close()
    listener()
    return state


def _paused_holds(state, issue, identifier):
    projects, pool = state['projects'], state['pool']
    names = sorted(p['name'] for p in projects)
    require('UIF' in names and len(names) == len(set(names))
            and all(p['paused'] is True and p['counts']['tracked_tasks'] == 0
                    and p['counts']['queued'] == 0 for p in projects)
            and state['queued'] == [] and pool['global_running'] == 0
            and sorted(p['name'] for p in pool['projects']) == names
            and all(p['paused'] is True and p['running'] == 0 for p in pool['projects']), 'foo_retirement_reservations')
    # Core reports pending Linear decisions separately from Pool reservations.
    # Bind every unrelated parked gate to the same independent clearance.
    gates = state['gates']
    require(type(gates) is list and type(state['counts']['gates']) is int
            and len(gates) == state['counts']['gates'], 'foo_retirement_reservations')
    counts = dict.fromkeys(names, 0)
    seen, labels = set(), set()
    for row in gates:
        require(type(row) is dict and set(row) == {
                    'issue_id', 'issue_identifier', 'project_name', 'gate_state', 'run'}
                and type(row['project_name']) is str and row['project_name'] in counts
                and type(row['issue_id']) is str and re.fullmatch(
                    r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', row['issue_id'])
                and type(row['issue_identifier']) is str
                and re.fullmatch(r'[A-Z][A-Z0-9]*-[1-9][0-9]*', row['issue_identifier'])
                and row['gate_state'] in ('deferred', 'delivery-exception')
                and type(row['run']) is int and row['run'] > 0
                and row['issue_id'] not in seen and row['issue_identifier'] not in labels,
                'foo_retirement_gate')
        require(row['issue_id'] != issue and row['issue_identifier'] != identifier,
                'foo_retirement_pending')
        seen.add(row['issue_id'])
        labels.add(row['issue_identifier'])
        counts[row['project_name']] += 1
    require(all(type(p['counts']['gates']) is int and p['counts']['gates'] == counts[p['name']]
                for p in projects), 'foo_retirement_reservations')
    running, retries = state['running'], state['retrying']
    require(type(running) is list and type(retries) is list
            and all(row['status'] == 'settling' for row in running)
            and all(row['issue_id'] != issue and row['issue_identifier'] != identifier
                    for row in running + retries), 'foo_retirement_pending')
    held = sorted([r['project_name'], r['issue_id'], r['issue_identifier'], r['session_id'],
                   r['status'], r['state_name']] for r in running)
    saved = sorted([r['project_name'], r['issue_id'], r['issue_identifier'], r['attempt'],
                    r['error']] for r in retries)
    result = dict(projects=names, settling=held, retries=saved)
    if gates:
        result['gates'] = sorted(gates, key=lambda row: row['issue_id'])
    return result


def _request(pid, installation, release, fence, issue, identifier, nonce):
    require(type(pid) is int and pid > 0 and type(issue) is str
            and re.fullmatch(r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}', issue)
            and type(identifier) is str and re.fullmatch(r'UIF-[1-9][0-9]{0,15}', identifier),
            'foo_retirement_readback_subject')
    return wire(dict(schema=_SCHEMA, native_pid=pid, installation_sha256=pinned_sha(installation), release_sha256=pinned_sha(release),
                     fence_sha256=pinned_sha(fence), issue_id=issue, issue_identifier=identifier,
                     nonce=pinned_sha(nonce)))


def _reply(request, holds):
    return wire(dict(schema=_SCHEMA, request_sha256=sha256(request).hexdigest(),
                     holds_sha256=pinned_sha(holds)))


def idle_response(raw, record, *, installation, release):
    """Called only after Native verifies its enrolled SOURCE peer UID and MainPID."""
    require(os.geteuid() > 0 and os.environ.get(FILE_ENV), 'foo_retirement_readback_role')
    issue, identifier = record.get('issue_id'), record.get('issue_identifier')
    pid = os.getpid()
    require(raw == _request(pid, installation, release, os.environ.get(PIN_ENV), issue, identifier,
                            record.get('nonce')), 'foo_retirement_readback_scope')
    try:
        holds = _paused_holds(_native_state(pid), issue, identifier)
    except (HTTPException, KeyError, TypeError) as error:
        raise Hold('foo_retirement_native_status') from error
    return _reply(raw, digest(holds))


def read_idle(*, endpoint, installation, native_pid, release_sha256, fence_sha256, issue, identifier):
    require(os.geteuid() == 0 and type(endpoint) is OwnerEndpoint and endpoint.uid > 0,
            'foo_retirement_readback_role')
    request = _request(native_pid, installation, release_sha256, fence_sha256, issue, identifier, os.urandom(32).hex())
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(4)
        sock.connect(str(endpoint.path))
        _peer_equals(sock, endpoint.uid, native_pid)
        sock.sendall(request)
        sock.shutdown(socket.SHUT_WR)
        raw = _read_deadline(sock, 4, limit=512)
    holds = decode(raw, limit=512).get('holds_sha256')
    require(raw == _reply(request, holds), 'foo_retirement_readback_reply')
    return holds
