"""Use the selected Foo Control socket for one exact terminal attestation."""
from dataclasses import asdict
from hashlib import sha256
import os
import socket
import struct

from .effect_authority import pinned_sha
from .handoff_store import decode, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline

SCHEMA = 'uif.foo-normal-terminal-attest/1'
_LIMIT = 65536


def _request(release, hint, terminal):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
            'foo_normal_terminal_locator')
    return wire({'schema': SCHEMA, 'release_sha256': release, 'hint': asdict(hint),
                 'expected_terminal_sha256': pinned_sha(terminal)})


def _reply(raw, result, terminal):
    require(type(result) is dict and set(result) == {'completion'}, 'foo_normal_terminal_reply')
    completion = result['completion']
    require(type(completion) is dict and set(completion) == {'fence', 'accepted', 'receipt_sha256'}
            and type(completion['fence']) is dict and completion['accepted'] is True
            and completion['receipt_sha256'] == terminal, 'foo_normal_terminal_receipt')
    return wire({'schema': SCHEMA, 'request_sha256': sha256(raw).hexdigest(), 'result': result})


def bind_foo_normal_terminal_ingress(*, native_uid, control_uid, release_sha256, attest):
    release = pinned_sha(release_sha256)
    require(type(native_uid) is int and type(control_uid) is int and min(native_uid, control_uid) > 0
            and native_uid != control_uid and callable(attest), 'foo_normal_terminal_ingress')

    def receive(peer, raw, record):
        require(os.geteuid() == control_uid and peer.family == socket.AF_UNIX
                and peer.type == socket.SOCK_STREAM, 'foo_normal_terminal_control_role')
        _peer_equals(peer, native_uid)
        require(type(record) is dict and set(record) == {'schema', 'release_sha256', 'hint',
                                                         'expected_terminal_sha256'}
                and type(record['hint']) is dict
                and set(record['hint']) == {'project', 'issue_id', 'scope_sha256'},
                'foo_normal_terminal_request')
        hint = OrdinaryAdmissionCandidate(**record['hint'])
        terminal = record['expected_terminal_sha256']
        require(raw == _request(release, hint, terminal), 'foo_normal_terminal_request')
        peer.sendall(_reply(raw, attest(hint, terminal), terminal))

    return receive


def bind_foo_native_normal_terminal_client(*, endpoint, native_uid, release_sha256,
                                           observe_control_process, timeout=60):
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(native_uid) is int and min(endpoint.uid, native_uid) > 0
            and endpoint.uid != native_uid and callable(observe_control_process) and type(timeout) is int and 1 <= timeout <= 600,
            'foo_normal_terminal_native_binding')

    def attest(hint, terminal):
        require(os.geteuid() == native_uid, 'foo_normal_terminal_native_role')
        raw = _request(release, hint, terminal)
        from .stokowski_foo_admission_publication_transport import ControlProcessIdentity

        before = observe_control_process()
        require(type(before) is ControlProcessIdentity, 'foo_normal_terminal_control_process')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(timeout)
            peer.connect(str(endpoint.path))
            pid, uid, _ = struct.unpack('iII', peer.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII')))
            require((pid, uid) == (before.pid, endpoint.uid), 'foo_normal_terminal_control_peer')
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            reply = _read_deadline(peer, timeout, limit=_LIMIT)
        require(observe_control_process() == before, 'foo_normal_terminal_control_changed')
        record = decode(reply, limit=_LIMIT)
        require(type(record) is dict and 'result' in record
                and reply == _reply(raw, record['result'], terminal), 'foo_normal_terminal_reply')
        return record['result']

    return attest
