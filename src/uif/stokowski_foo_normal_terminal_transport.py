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
PUBLICATION_ATTEST_SCHEMA = 'uif.foo-normal-publication-attest/1'
_LIMIT = 65536


def _request(release, hint, terminal, *, publication_only=False):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
            'foo_normal_terminal_locator')
    return wire({'schema': PUBLICATION_ATTEST_SCHEMA if publication_only else SCHEMA,
                 'release_sha256': release, 'hint': asdict(hint),
                 ('expected_publication_sha256' if publication_only else 'expected_terminal_sha256'): pinned_sha(terminal)})


def _reply(raw, result, terminal, *, publication_only=False):
    require(type(result) is dict and set(result) == {'completion'}, 'foo_normal_terminal_reply')
    completion = result['completion']
    require(type(completion) is dict and set(completion) == {'fence', 'accepted', 'receipt_sha256'}
            and type(completion['fence']) is dict and completion['accepted'] is True
            and completion['receipt_sha256'] == terminal, 'foo_normal_terminal_receipt')
    return wire({'schema': PUBLICATION_ATTEST_SCHEMA if publication_only else SCHEMA,
                 'request_sha256': sha256(raw).hexdigest(), 'result': result})


def bind_foo_normal_terminal_ingress(*, native_uid, control_uid, release_sha256, attest, publication_only=False):
    release = pinned_sha(release_sha256)
    require(type(native_uid) is int and type(control_uid) is int and min(native_uid, control_uid) > 0
            and native_uid != control_uid and callable(attest), 'foo_normal_terminal_ingress')

    key = 'expected_publication_sha256' if publication_only else 'expected_terminal_sha256'

    def receive(peer, raw, record):
        require(os.geteuid() == control_uid and peer.family == socket.AF_UNIX
                and peer.type == socket.SOCK_STREAM, 'foo_normal_terminal_control_role')
        _peer_equals(peer, native_uid)
        require(type(record) is dict and set(record) == {'schema', 'release_sha256', 'hint',
                                                         key}
                and type(record['hint']) is dict
                and set(record['hint']) == {'project', 'issue_id', 'scope_sha256'},
                'foo_normal_terminal_request')
        hint = OrdinaryAdmissionCandidate(**record['hint'])
        terminal = record[key]
        require(raw == _request(release, hint, terminal, publication_only=publication_only),
                'foo_normal_terminal_request')
        peer.sendall(_reply(raw, attest(hint, terminal), terminal, publication_only=publication_only))

    return receive


def bind_foo_native_normal_terminal_client(*, endpoint, native_uid, release_sha256,
                                           observe_control_process, timeout=60, publication_only=False):
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(native_uid) is int and min(endpoint.uid, native_uid) > 0
            and endpoint.uid != native_uid and callable(observe_control_process) and type(timeout) is int and 1 <= timeout <= 600,
            'foo_normal_terminal_native_binding')

    def attest(hint, terminal):
        require(os.geteuid() == native_uid, 'foo_normal_terminal_native_role')
        raw = _request(release, hint, terminal, publication_only=publication_only)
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
                and reply == _reply(raw, record['result'], terminal, publication_only=publication_only), 'foo_normal_terminal_reply')
        return record['result']

    return attest


READ_SCHEMA = 'uif.foo-native-normal-terminal-read/1'
PUBLICATION_READ_SCHEMA = 'uif.foo-native-normal-publication-read/1'


def _read_request(release, hint, fingerprint, *, publication_only=False):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
            'foo_normal_terminal_locator')
    return wire({'schema': PUBLICATION_READ_SCHEMA if publication_only else READ_SCHEMA,
                 'release_sha256': release, 'hint': asdict(hint),
                 'continuation_sha256': pinned_sha(fingerprint)})


def _retired_reply(raw, document, fingerprint, *, publication_only=False):
    from .stokowski_normal_terminal_completion import parse_normal_terminal_completion

    if publication_only:
        from .stokowski_foo_publication_completion import SCHEMA as PUBLICATION_SCHEMA
        require(type(document) is dict and document.get('schema') == PUBLICATION_SCHEMA,
                'foo_normal_publication_read_shape')
        value = document
    else:
        value = parse_normal_terminal_completion(document)
    require(value['continuation_sha256'] == fingerprint, 'foo_normal_terminal_read_original')
    response = wire({'schema': PUBLICATION_READ_SCHEMA if publication_only else READ_SCHEMA,
                     'request_sha256': sha256(raw).hexdigest(),
                     ('publication' if publication_only else 'terminal'): value})
    require(len(response) <= _LIMIT, 'foo_normal_terminal_read_size')
    return response


def bind_foo_native_retired_terminal_ingress(*, native_uid, control_uid, release_sha256, observe, prior, publication_only=False):
    """Expose one independently captured original, without calling back into Control."""
    release = pinned_sha(release_sha256)
    require(type(native_uid) is int and type(control_uid) is int and min(native_uid, control_uid) > 0
            and native_uid != control_uid and callable(observe) and callable(prior),
            'foo_normal_terminal_read_ingress')

    def receive(peer, raw, record):
        if type(record) is not dict or record.get('schema') != (PUBLICATION_READ_SCHEMA if publication_only else READ_SCHEMA):
            return prior(peer, raw, record)
        require(os.geteuid() == native_uid and peer.family == socket.AF_UNIX
                and peer.type == socket.SOCK_STREAM, 'foo_normal_terminal_read_native_role')
        _peer_equals(peer, control_uid)
        require(set(record) == {'schema', 'release_sha256', 'hint', 'continuation_sha256'}
                and type(record['hint']) is dict
                and set(record['hint']) == {'project', 'issue_id', 'scope_sha256'},
                'foo_normal_terminal_read_request')
        hint = OrdinaryAdmissionCandidate(**record['hint'])
        fingerprint = record['continuation_sha256']
        require(raw == _read_request(release, hint, fingerprint, publication_only=publication_only), 'foo_normal_terminal_read_request')
        peer.sendall(_retired_reply(raw, observe(hint), fingerprint, publication_only=publication_only))
        return True

    return receive


def bind_foo_control_retired_terminal_reader(*, endpoint, control_uid, release_sha256, timeout=60, publication_only=False):
    """Control reads Native evidence independently before its own attestation."""
    from .stokowski_normal_terminal_completion import continuation_fingerprint, validate_normal_terminal_completion

    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(control_uid) is int
            and min(endpoint.uid, control_uid) > 0 and endpoint.uid != control_uid
            and type(timeout) is int and 1 <= timeout <= 600, 'foo_normal_terminal_read_control_binding')

    def read(hint, proof):
        require(os.geteuid() == control_uid, 'foo_normal_terminal_read_control_role')
        fingerprint = continuation_fingerprint(proof)
        raw = _read_request(release, hint, fingerprint, publication_only=publication_only)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(timeout)
            peer.connect(str(endpoint.path))
            _peer_equals(peer, endpoint.uid)
            peer.sendall(raw)
            peer.shutdown(socket.SHUT_WR)
            response = _read_deadline(peer, timeout, limit=_LIMIT)
        record = decode(response, limit=_LIMIT)
        key = 'publication' if publication_only else 'terminal'
        require(type(record) is dict and key in record
                and response == _retired_reply(raw, record[key], fingerprint, publication_only=publication_only),
                'foo_normal_terminal_read_reply')
        if publication_only:
            from .stokowski_foo_publication_completion import validate_publication_completion
            return validate_publication_completion(record[key], proof)
        return validate_normal_terminal_completion(record[key], proof)

    return read
