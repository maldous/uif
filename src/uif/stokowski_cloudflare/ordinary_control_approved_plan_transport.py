"""Native read-only access to the exact Control snapshot plan on completion.sock."""

from dataclasses import asdict
from hashlib import sha256
import os
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import decode, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import ApprovedOrdinaryAdmission
from .ordinary_control_inputs import _plan
from .ordinary_owner_dispatch import mount_completion_intake
from .ordinary_owner_transport import (
    OwnerEndpoint, _ACK, _ADMISSION, _COMPLETION, _hint, _packet,
    _peer_equals, _read_deadline, _uid,
)
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning

_SCHEMA = 'uif.ordinary-approved-plan-read/1'
_LIMIT = 16_384


def _request(release, hint):
    require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_approved_plan_hint')
    return wire({'schema': _SCHEMA, 'release_sha256': release,
                 'hint': decode(_packet(_ADMISSION, release, hint), limit=_LIMIT)})


def _entry(value):
    if value is None:
        return None
    require(type(value) is ApprovedOrdinaryAdmission, 'ordinary_approved_plan_entry')
    raw = {**asdict(value), 'workspace_root': str(value.workspace_root)}
    # Reuse the canonical protected-plan parser, including its exact wire check.
    return raw


def _reply(request, entry):
    raw = wire({'schema': _SCHEMA, 'request_sha256': sha256(request).hexdigest(),
                'entry': _entry(entry)})
    require(len(raw) <= _LIMIT, 'ordinary_approved_plan_size')
    return raw


def bind_control_approved_plan_completion_ingress(*, control_uid, native_uid, release_sha256,
                                                  root, projects, transport, control_identity,
                                                  installation_sha256, read_approved,
                                                  resolve_reviewed, timeout=5):
    """Serve completion notices and snapshot-plan reads on distinct schemas.

    A plan read only returns an already-selected snapshot entry.  It neither
    invokes the writer nor changes the approval snapshot; a missing entry is a
    genuine ``None`` response.
    """
    release = pinned_sha(release_sha256)
    require(_uid(control_uid) != _uid(native_uid) and callable(read_approved)
            and callable(resolve_reviewed) and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_approved_plan_binding')
    receive_completion = mount_completion_intake(
        root=root, transport=transport, control_identity=control_identity,
        installation_sha256=installation_sha256, projects=projects,
        resolve_reviewed=resolve_reviewed)

    def serve(connection):
        with connection:
            require(os.geteuid() == control_uid and connection.family == socket.AF_UNIX
                    and connection.type == socket.SOCK_STREAM, 'ordinary_approved_plan_role')
            _peer_equals(connection, native_uid)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
            record = decode(raw, limit=_LIMIT)
            if type(record) is dict and record.get('schema') == _SCHEMA:
                require(set(record) == {'schema', 'release_sha256', 'hint'}
                        and record['release_sha256'] == release,
                        'ordinary_approved_plan_request')
                hint = _hint(wire(record['hint']), _ADMISSION, release)
                require(raw == _request(release, hint), 'ordinary_approved_plan_request')
                entry = read_approved(hint)
                if entry is not None:
                    parsed = _plan(_entry(entry))
                    require(parsed == entry and (parsed.plan.project,
                        parsed.plan.attempt.scope.key.issue_id, parsed.plan.attempt.scope_sha256) ==
                        (hint.project, hint.issue_id, hint.scope_sha256),
                        'ordinary_approved_plan_entry')
                connection.sendall(_reply(raw, entry))
                return
            signal = _hint(raw, _COMPLETION, release)
            receive_completion(signal)
            connection.sendall(_ACK)

    return serve


def bind_control_approved_plan_client(*, endpoint, native_uid, release_sha256, timeout=5):
    """Read one canonical approved plan from Control; ``None`` stays empty."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(native_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_approved_plan_binding')

    def read(hint):
        require(os.geteuid() == native_uid and type(hint) is OrdinaryAdmissionCandidate,
                'ordinary_approved_plan_role')
        sent = _request(release, hint)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection, endpoint.uid)
            connection.sendall(sent)
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        reply = decode(raw, limit=_LIMIT)
        require(type(reply) is dict and set(reply) == {'schema', 'request_sha256', 'entry'}
                and reply['schema'] == _SCHEMA
                and reply['request_sha256'] == sha256(sent).hexdigest(),
                'ordinary_approved_plan_reply')
        entry = reply['entry']
        if entry is None:
            require(raw == _reply(sent, None), 'ordinary_approved_plan_reply')
            return None
        parsed = _plan(entry)
        require(parsed.plan.project == hint.project
                and (parsed.plan.attempt.scope.key.issue_id, parsed.plan.attempt.scope_sha256) ==
                (hint.issue_id, hint.scope_sha256)
                and raw == _reply(sent, parsed), 'ordinary_approved_plan_reply')
        return parsed

    return read
